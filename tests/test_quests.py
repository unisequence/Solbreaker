"""Daily journal persistence, both battle settlements and pinned 11.22 wire shapes."""
from contextlib import closing
from dataclasses import asdict, replace
from pathlib import Path
import pickle
import sqlite3
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zlib

from solbreaker import account, quests
from solbreaker.arena_owner import SettlementData, SettlementRecord
from solbreaker.arena_owner_settlement import commit
from solbreaker.base import BaseEndpoint, ClientSession
from solbreaker.battle_rewards import calculate_rewards
from solbreaker.catalog import SHOP_REVISION
from solbreaker.containers import CHESTS, JOURNAL_POINTS, MYSTERY_ITEMS, storage_catalog
from solbreaker.entities import BattleResult
from solbreaker.mercury import read_blob
from solbreaker.progression import ProgressionService
from solbreaker.quests import JOURNAL_CHESTS, Quest
from solbreaker.storage import AccountStore


def vehicle(tier):
    # Minimal 15-byte descriptor accepted by GarageStore.
    return dict(type_cd=(tier << 8) | 1, tier=tier,
                inventory=dict(descriptor=(bytes([1, tier]) + bytes(13)).hex(), shells=[10, 4]))


def unpack_delta(packet):
    assert packet[0] == 59 + 40
    payload, end = read_blob(packet, 3)
    assert end == 3 + struct.unpack_from('<H', packet, 1)[0]
    assert payload.startswith(b'\x80\x02')
    return pickle.loads(payload, encoding='latin1'), packet[end:]


class QuestTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = self.enterContext(closing(AccountStore(self.root)))
        self.store.save_inventory(1, vehicle(1)['inventory'])
        self.progression = ProgressionService(self.store, self.root)
        self.progression._catalog_meta = tuple(vehicle(tier) for tier in range(1, 12))
        self.garage = self.progression.garage
        self.garage.ensure(1)
        self.service = self.progression.quests
        self.progression.prepare = self.garage.snapshot
        self.progression.battle_ammunition = Mock(return_value=None)
        self.endpoint = BaseEndpoint.__new__(BaseEndpoint)
        self.endpoint.server = SimpleNamespace(
            accounts=SimpleNamespace(store=self.store, get=self.store.get),
            manifest={'game': self.root}, event=Mock())
        self.endpoint.clients = {}
        self.endpoint.progression = self.progression
        self.client = ClientSession(key=b'', session=1, account_created=True,
                                    account_revision=self.store.get(1).progress['revision'])
        self.day = self.enterContext(patch('solbreaker.quests.utc_day', return_value=20003))  # Monday

    def add_tank(self, tier):
        tank = vehicle(tier)
        self.garage.grant_vehicle(1, tank['type_cd'], tank['inventory'])

    def board(self, *tasks):
        board = self.service.current(1)
        if tasks:
            board = replace(board, tasks=tasks)
            with self.store.db:
                quests._save(self.store.db, 1, board)
        return board

    def test_highest_owned_tier_and_promotion_preserve_todays_tasks(self):
        low = self.board()
        self.assertEqual((low.tier, low.level), (1, 1))
        self.assertEqual(len({t.kind for t in low.tasks}), 3)
        self.assertEqual(low, self.board())
        self.add_tank(5)
        promoted = self.service.current(1, check_level=True)
        self.assertEqual((promoted.level, promoted.highest_tier), (2, 5))
        self.assertEqual(promoted.tasks, low.tasks)
        self.assertEqual(promoted.generation, low.generation)
        self.add_tank(10)
        self.day.return_value += 1
        high = self.board()
        self.assertEqual(self.garage.snapshot(1)['selected_id'], 1)
        self.assertEqual(high.tier, 10)
        self.assertNotEqual(high.ident(1), low.ident(1))
        for i, t in enumerate(high.tasks):
            self.assertEqual(t.target, quests.targets(10)[t.kind][i])
        self.assertLess(max(quests.targets(3)['damage']), 2000)
        self.assertGreater(max(quests.targets(10)['damage']), max(quests.targets(3)['damage']))
        for tier in range(1, 12):
            self.assertTrue(25 <= quests.reward_for(3, tier).gold <= 100)
            for column in quests.targets(tier).values():
                self.assertTrue(0 < column[0] < column[1] < column[2])

    def test_all_objectives_only_use_own_vehicle_and_peak_is_not_sum(self):
        data = self.board(Quest('damage', 400), Quest('kills', 3), Quest('single_damage', 250))
        report = dict(vehicle_id=3, vehicles=[dict(entity_id=9, kills=7, health=55),
                                              dict(entity_id=3, kills=1, health=0)])
        data = data.advance(dict(won=True, damage=150), report)
        data = data.advance(dict(won=False, damage=130), report)
        self.assertEqual([q.progress for q in data.tasks], [280, 2, 150])
        data = data.advance(dict(won=True, damage=600), report)
        self.assertEqual([q.progress for q in data.tasks], [400, 3, 250])
        self.assertEqual(data.advance(dict(won=True, damage=300), report).weekly_points, 3)
        data = self.board(Quest('wins', 3), Quest('survive', 2), Quest('kills', 5))
        data = data.advance(dict(won=True, damage=0), report)
        report['vehicles'][1]['health'] = 1
        data = data.advance(dict(won=False, damage=0), report)
        data = data.advance(dict(won=True, damage=0), report)
        self.assertEqual([q.progress for q in data.tasks], [2, 1, 3])

    def result(self, number):
        award = calculate_rewards(won=True, damage=75, kills=1, survived=True)
        battle = BattleResult(f'battle-{number}', 1, True, 2, 1, 75, 'win', 1, award)
        report = dict(account_id=1, unique_id=number, inventory_id=1, vehicle_id=4,
                      credits=award.credits, free_xp=award.free_xp, vehicle_xp=award.vehicle_xp,
                      vehicles=[dict(entity_id=4, economy=asdict(award), credits=award.credits,
                                     kills=1, health=80)])
        row = SettlementRecord(battle, report, bytes.fromhex(vehicle(1)['inventory']['descriptor']),
                               (10, 4), ((10, 4),), 10, 4)
        return SettlementData(battle.result_id, (battle,), (row,))

    def local_settle(self, data):
        own = SimpleNamespace(definition=SimpleNamespace(tier=1), kills=1, damage=75)
        arena = SimpleNamespace(results=lambda: data.results, result_id=data.arena_id,
                                unique_id=data.records[0].report['unique_id'],
                                recorded_accounts=set(), reports={}, step_count=10, dropped_time=0,
                                vehicle_for=lambda _: own)
        with patch('solbreaker.results.snapshot', return_value=data.records[0].report):
            self.endpoint._flush_arena_results(arena, ())
        self.assertIn(1, arena.recorded_accounts)

    def test_both_settlements_and_cross_path_replays(self):
        self.board(Quest('damage', 300), Quest('kills', 3), Quest('survive', 3))
        first, second = self.result(201), self.result(202)
        self.local_settle(first)
        self.local_settle(first)
        commit(self.endpoint, first)
        self.assertEqual([t.progress for t in self.board().tasks], [75, 1, 1])
        commit(self.endpoint, second)
        commit(self.endpoint, second)
        self.local_settle(second)
        self.assertEqual([t.progress for t in self.board().tasks], [150, 2, 2])
        self.assertEqual(self.store.get(1).progress['battles'], 2)

    def test_progress_failure_rolls_back_result_and_retries_once(self):
        self.board(Quest('damage', 300), Quest('kills', 3), Quest('wins', 3))
        data = self.result(301)
        with patch('solbreaker.quests._save', side_effect=sqlite3.OperationalError('busy')):
            with self.assertRaises(sqlite3.OperationalError):
                commit(self.endpoint, data)
        self.assertEqual(self.store.get(1).progress['battles'], 0)
        self.assertIsNone(self.store.battle_report(1, 301))
        commit(self.endpoint, data)
        self.assertEqual(self.board().tasks[0].progress, 75)

    def all_ready(self):
        board = self.board(Quest('wins', 1), Quest('kills', 2), Quest('single_damage', 250))
        board = board.advance(dict(won=True, damage=350),
                              dict(vehicle_id=2, vehicles=[dict(entity_id=2, kills=2, health=7)]))
        with self.store.db:
            quests._save(self.store.db, 1, board)
        self.client.journal = board
        self.client.account_revision = self.store.get(1).progress['revision']
        return board

    def test_rewards_and_daily_chest_survive_reopen(self):
        board = self.all_ready()
        before = self.store.get(1).progress
        initial_free = self.garage.snapshot(1)['free_xp']
        for slot in (3, 1, 2):
            self.service.claim(1, args=board.claim_args(slot))
            with self.assertRaises(ValueError):
                self.service.claim(1, args=board.claim_args(slot))
        after = self.store.get(1).progress
        self.assertEqual(after['credits'] - before['credits'], 7500)
        self.assertEqual(after['gold'] - before['gold'], 25)
        state = self.service.claim(1, period='daily')
        self.assertEqual(state['mystery_items'], dict(
            xp_booster=2, credit_booster=2, common_xp_booster=3, common_credit_booster=3))
        self.assertEqual(state['free_xp'] - initial_free, 500)
        self.assertEqual(state['containers'], {})
        with closing(AccountStore(self.root)) as reopened:
            restored = ProgressionService(reopened, self.root)
            restored._catalog_meta = self.progression._catalog_meta
            service = restored.quests
            self.assertTrue(service.current(1).daily_claimed)
            with self.assertRaises(ValueError):
                service.claim(1, period='daily')
            self.assertEqual(service.garage.containers(1), {})
            self.assertEqual(service.current(1), self.board())

    def test_no_partial_payment_if_storage_fails(self):
        self.add_tank(5)
        board = self.all_ready()
        with patch.object(self.garage, '_add_container', side_effect=ValueError('full')):
            with self.assertRaisesRegex(ValueError, 'full'):
                self.service.claim(1, period='daily')
        self.assertEqual(self.board(), board)
        self.assertFalse(self.garage.containers(1))
        self.service.claim(1, period='daily')
        self.assertTrue(self.board().daily_claimed)

    def test_midnight_and_monday_reset_and_weekly_claim(self):
        self.add_tank(8)
        for day in range(4):
            self.day.return_value = 20003 + day
            current = self.board()
            self.assertFalse(current.completed or current.daily_claimed)
            self.assertEqual(current.weekly_points, day * 3)
            self.assertTrue(all(not task.progress and not task.claimed for task in current.tasks))
            if day:
                with self.assertRaises(ValueError):
                    self.service.claim(1, args=old.claim_args(1))
            old = self.all_ready()
            self.service.claim(1, period='daily')
            if day < 3:
                with self.assertRaises(ValueError):
                    self.service.claim(1, period='weekly')
        self.service.claim(1, period='weekly')
        self.assertEqual(self.garage.containers(1), {'collect_all': 4, 'mystic_1': 1})
        self.day.return_value += 1
        self.assertTrue(self.board().weekly_claimed)
        with self.assertRaises(ValueError):
            self.service.claim(1, period='weekly')
        self.day.return_value = 20010
        self.assertEqual(self.board().weekly_points, 0)
        self.assertFalse(self.board().weekly_claimed)

    def test_reset_to_starter_is_atomic_invalidates_old_buttons_and_resets_week(self):
        self.add_tank(10)
        before = self.all_ready()
        self.assertEqual(before.level, 2)
        self.service.claim(1, period='daily')
        self.garage.reset_to_starter(1, vehicle(1))
        current = self.board()
        self.assertEqual((current.day, current.tier, current.level), (before.day, 1, 1))
        self.assertNotEqual(before.ident(1), current.ident(1))
        self.assertFalse(current.completed or current.daily_claimed or current.weekly_points)
        self.assertFalse(self.garage.containers(1))
        for i, t in enumerate(current.tasks):
            self.assertEqual(t.target, quests.targets(1)[t.kind][i])
        self.all_ready()
        with self.assertRaises(ValueError):
            self.service.claim(1, args=before.claim_args(1))

    def test_new_account_has_independent_progress_and_claims(self):
        self.all_ready()
        other = self.store.complete_registration('other@example.test', 'Other', b'salt', b'hash').id
        self.store.save_inventory(other, vehicle(3)['inventory'])
        self.garage.ensure(other)
        self.assertEqual(self.service.current(other).tier, 3)
        self.assertFalse(self.service.current(other).completed)
        with self.assertRaises(ValueError):
            self.service.claim(other, period='daily')
        self.service.claim(1, period='daily')
        self.assertFalse(self.garage.containers(other))

    def test_promotion_and_reset_deltas_preserve_pending_badges(self):
        low = self.all_ready()
        self.add_tank(5)
        with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
            packet = self.endpoint.progression_update(self.client, vehicle_ids=(2,), include_unlocks=True)
        delta, tail = unpack_delta(packet)
        self.assertEqual(tail, b'')
        self.assertEqual(delta['questSystem'], {'journalLevel': dict(current=2, maxVehLevel=5)})
        self.assertEqual(delta['dailyBonus']['weeklyChests'], {0: (0x80effe, False)})
        self.assertEqual(delta['inventory'][14][JOURNAL_POINTS['weekly'].id], 3)
        self.assertEqual(self.client.journal.tasks, low.tasks)
        self.assertNotIn('questsDeclarations', delta.get('cache', {}))

        self.garage.reset_to_starter(1, vehicle(1))
        with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
            packet = self.endpoint.progression_update(self.client, vehicle_ids=(1,), removed=(2,),
                                                      include_unlocks=True, include_storage=True)
        delta, tail = unpack_delta(packet)
        self.assertEqual(delta['questSystem']['journalLevel'], dict(current=1, maxVehLevel=1))
        self.assertEqual(len(delta['cache']['questsDeclarations']), 3)
        self.assertNotIn(low.ident(1), delta['cache']['questsDeclarations'])
        self.assertFalse(delta['dailyBonus']['weeklyChests'])
        self.assertIsNone(delta['inventory'][14][JOURNAL_POINTS['weekly'].id])
        self.assertIsNone(delta['inventory'][14][JOURNAL_POINTS['daily'].id])

    def test_weekly_command_and_daily_badge_are_independent(self):
        self.add_tank(5)
        board = replace(self.all_ready(), weekly_points=12)
        with self.store.db:
            quests._save(self.store.db, 1, board)
        self.client.journal = board
        packet = bytes.fromhex('ed0086000000000000000000ef80000000000000')
        delta, ack = unpack_delta(self.endpoint.open_container(self.client, 140, packet, 237))
        self.assertEqual(delta['dailyBonus']['weeklyChests'], {0: (0x80effe, True)})
        self.assertEqual(delta['dailyBonus']['dailyChests'], {0: (0x80eefe, False)})
        self.assertEqual(struct.unpack_from('<Hh', ack, 3), (237, 0))
        self.assertNotIn('questSystem', delta)
        self.assertFalse(self.garage.containers(1))
        retry = struct.pack('<H', 238) + packet[2:]
        failed = self.endpoint.open_container(self.client, 140, retry, 238)
        self.assertEqual(struct.unpack_from('<Hh', failed, 3), (238, -1))
        self.assertFalse(self.garage.containers(1))

    def test_milestones_in_both_native_catalog_resources(self):
        storage = storage_catalog('http://127.0.0.1', self.root, ())
        milestones = quests.journal_catalog(storage)
        self.assertFalse(storage.keys() & milestones.keys())
        self.endpoint.progression_catalog = dict(rev=SHOP_REVISION, items={}, stuffDiff=storage | milestones)
        for command in (300, 312):
            packet = self.endpoint.research_response(202, command)
            start = len(account.command_response(202, 1))
            self.assertEqual(struct.unpack_from('<BHHB', packet, start), (52, 3, 202, 0))
            kind, size, request, part, last = struct.unpack_from('<BHHBB', packet, start + 6)
            self.assertEqual((kind, size, request, part, last), (53, len(packet) - start - 9, 202, 0, 1))
            payload = zlib.decompress(packet[start + 13:])
            self.assertTrue(payload.startswith(b'\x80\x02'))
            decoded = pickle.loads(payload, encoding='latin1')
            catalog = decoded['stuffDiff'] if command == 300 else decoded
            for period, ident, target, prize in (('daily', 33006, 3, 'collect_all'),
                                                 ('weekly', 33007, 12, 'mystic_1')):
                info, props = catalog[ident]
                self.assertFalse(info['visibleInStorage'] or info['visibleInShop'])
                self.assertNotIn('dailyBonusChestSlot', info)
                price = {JOURNAL_POINTS[period].name: float(target)}
                self.assertEqual(info['buyPrices'], price)
                self.assertEqual(props['chest.requiredKeys'], price)
                self.assertEqual(props['chest.dropContents'],
                                 catalog[CHESTS[prize].id][1]['chest.dropContents'])
                self.assertTrue(catalog[CHESTS[prize].id][0]['visibleInStorage'])

    def test_native_login_and_claim_packets(self):
        board = self.all_ready()
        self.endpoint.send = Mock()
        self.endpoint.choosing_training_tank = Mock(return_value=False)
        self.endpoint.garage_bot_rules = Mock(return_value=None)
        self.endpoint.locked_vehicle_ids = Mock(return_value=set())
        self.client.account_revision = None
        with patch('solbreaker.camouflage.unlocked_paints', return_value={}), \
             patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
            self.endpoint._send_account_sync(('localhost', 0), self.client, 222, 0,
                                             None, self.garage.snapshot(1))
        packet = self.endpoint.send.call_args.args[2]
        self.assertEqual(struct.unpack_from('<BBHHh', packet), (19, 97, len(packet)-4, 222, 0))
        self.assertEqual(packet[8], 0)
        payload, end = read_blob(packet, 9)
        self.assertEqual(end, len(packet))
        self.assertTrue(payload.startswith(b'\x80\x02'))
        sync = pickle.loads(payload, encoding='latin1')
        self.assertIn('gameModes', sync['cache'])
        self.assertIn('timeouts', sync['dailyBonus'])
        self.assertEqual(sync['dailyBonus']['dailyChests'], {0: (0x80eefe, False)})
        self.assertEqual(sync['inventory'][14][JOURNAL_POINTS['daily'].id], 3)
        self.assertEqual(sync['taskJournalData', '_r']['currencies']['daily'], 'solbreaker_daily_points')
        slots = sync['questSystem']['subSystem']['regular']['journal']['slots']
        self.assertEqual(set(slots), {'1', '2', '3'})
        slot = slots['2']
        self.assertEqual(slot['questProgress'], {'progress': {2: 2}})
        self.assertEqual(slot['questBonuses'], [{'questId': board.ident(2), 'type': 'main'}])
        declaration = sync['cache']['questsDeclarations'][slot['questId']]
        self.assertEqual(declaration['tag'], 'journal')
        self.assertEqual(declaration['requirements'], {'kills': 2})
        self.assertEqual(declaration['bonus'], [dict(id='main', type='main',
                         bonus={'freeXP': 150, 'uniqueBoosterForXp': 2})])
        # Exact byte structure captured on the pinned client. Variable part
        # is the server-defined quest id, with one packed string and no ints.
        path = b'regular/journal/slots/2/' + board.ident(2).encode()
        raw = bytes.fromhex('ec008f2b0001') + bytes([len(path)]) + path
        self.assertEqual(account.command_header(14, raw), (236, 11151))
        delta, ack = unpack_delta(self.endpoint.open_container(self.client, 149, raw, 236))
        self.assertEqual(ack, account.command_response(236, 0))
        self.assertEqual(delta['prevRev'], sync['rev'])
        self.assertEqual(delta['rev'], sync['rev'] + 1)
        self.assertEqual(delta['stats']['freeXP'], sync['stats']['freeXP'] + 150)
        self.assertEqual(delta['inventory'][14][MYSTERY_ITEMS['xp_booster'].id], 2)
        changed = delta['questSystem']['subSystem']['regular']['journal']['slots']
        self.assertEqual(set(changed), {'2'})
        self.assertEqual(changed['2']['questBonuses'], [])
        self.assertEqual(self.endpoint.open_container(self.client, 149, raw, 236), ack)
        self.assertEqual(self.garage.snapshot(1)['free_xp'], sync['stats']['freeXP'] + 150)

        chest = bytes.fromhex('ed0086000000000000000000ee80000000000000')
        self.assertEqual(account.command_header(5, chest), (237, 134))
        delta, ack = unpack_delta(self.endpoint.open_container(self.client, 140, chest, 237))
        self.assertEqual(delta['dailyBonus']['dailyChests'], {0: (0x80eefe, True)})
        self.assertEqual(delta['inventory'][14][MYSTERY_ITEMS['common_xp_booster'].id], 3)
        self.assertEqual(delta['inventory'][14][MYSTERY_ITEMS['common_credit_booster'].id], 3)
        self.assertEqual(struct.unpack_from('<Hh', ack, 3), (237, 0))
        self.assertEqual(self.endpoint.open_container(self.client, 140, chest, 237), ack)
        self.assertFalse(self.garage.containers(1))

    def test_reject_early_malformed_wrong_method_and_stale_claims(self):
        first = self.board()
        header = struct.pack('<HH', 41, 11151)
        good = header + first.claim_args(1)
        chest = struct.pack('<HHqq', 41, 134, 0, JOURNAL_CHESTS['daily'].id)
        for method, raw in ((149, good), (140, chest)):
            result = self.endpoint.open_container(self.client, method, raw, 41)
            self.assertEqual(struct.unpack_from('<Hh', result, 3), (41, -1))
        self.all_ready()
        for method, raw in ((149, good[:-1]), (149, good + b'!'), (148, good),
                            (149, good.replace(b'slots/1/', b'slots/2/')),
                            (140, chest[:4]+b'\1'+chest[5:]), (149, chest)):
            result = self.endpoint.open_container(self.client, method, raw, 41)
            self.assertEqual(struct.unpack_from('<Hh', result, 3), (41, -1))
        self.client.phase = 'battle'
        result = self.endpoint.open_container(self.client, 149, good, 41)
        self.assertEqual(struct.unpack_from('<Hh', result, 3), (41, -1))
        self.assertFalse(any(t.claimed for t in self.board().tasks))
        self.assertEqual(self.garage.containers(1), {})

    def test_retry_after_midnight_cannot_count_toward_new_goals(self):
        first = self.result(401)
        self.local_settle(first)
        old = self.all_ready()
        self.day.return_value += 1
        with self.assertRaises(ValueError):
            self.service.claim(1, args=old.claim_args(2))
        with self.assertRaises(ValueError):
            self.service.claim(1, period='daily')
        fresh = self.board(Quest('damage', 200), Quest('wins', 2), Quest('kills', 3))
        commit(self.endpoint, first)
        self.local_settle(first)
        self.assertEqual(self.board(), fresh)
        commit(self.endpoint, self.result(402))
        self.assertEqual([task.progress for task in self.board().tasks], [75, 1, 1])

    def test_idle_utc_rollover_and_pending_report_update(self):
        old = self.all_ready()
        self.endpoint.send = Mock()
        self.day.return_value += 1
        self.endpoint.sync_reports(('localhost', 0), self.client, 2.)
        packet = self.endpoint.send.call_args.args[2]
        delta, tail = unpack_delta(packet[1:])
        self.assertEqual((packet[0], tail), (19, b''))
        self.assertNotEqual(self.board().ident(1), old.ident(1))
        self.assertEqual(len(delta['cache']['questsDeclarations']), 3)
        self.assertIsNone(delta['inventory'][14][JOURNAL_POINTS['daily'].id])
        self.endpoint.send.reset_mock()
        with patch.object(self.service, 'current', wraps=self.service.current) as lookup:
            self.endpoint.sync_reports(('localhost', 0), self.client, 4.)
            lookup.assert_not_called()
        self.endpoint.send.assert_not_called()
        commit(self.endpoint, self.result(303))
        with patch('solbreaker.results.account_notification', return_value=b'report'):
            self.endpoint.sync_reports(('localhost', 0), self.client, 6.)
        packet = self.endpoint.send.call_args.args[2]
        delta, tail = unpack_delta(packet[1:])
        self.assertEqual(tail, b'report')
        self.assertIn('subSystem', delta['questSystem'])
        self.assertEqual(self.client.journal, self.board())

    def test_expanded_quest_kinds_streak_class_and_antirepeat(self):
        board = self.board(
            Quest('win_streak', 2),
            Quest('bonus_x2', 1),
            Quest('win_heavy', 1),
        )
        # 1st win on a medium tank with daily x2: streak=1, bonus_x2=1 (done), win_heavy=0.
        rep = dict(vehicle_id=2, vehicles=[dict(entity_id=2, kills=3, health=100, economy={'base_xp': 600})])
        board = board.advance(dict(won=True, damage=500), rep, vehicle_class='mediumTank', daily_x2=True)
        self.assertEqual([t.progress for t in board.tasks], [1, 1, 0])
        # Loss resets incomplete win_streak to 0, keeps completed bonus_x2.
        board = board.advance(dict(won=False, damage=400), rep, vehicle_class='heavyTank', daily_x2=False)
        self.assertEqual([t.progress for t in board.tasks], [0, 1, 0])
        # Two consecutive wins on heavyTank complete both win_streak and win_heavy.
        board = board.advance(dict(won=True, damage=700), rep, vehicle_class='heavyTank', daily_x2=False)
        board = board.advance(dict(won=True, damage=700), rep, vehicle_class='heavyTank', daily_x2=False)
        self.assertEqual([t.progress for t in board.tasks], [2, 1, 1])
        # Subsequent loss never un-completes win_streak.
        board = board.advance(dict(won=False, damage=100), rep, vehicle_class='heavyTank', daily_x2=False)
        self.assertTrue(board.tasks[0].complete)

        # Single-battle kills, XP, and play_battles all produce valid native declarations.
        for kind in quests.KINDS:
            q = Quest(kind, quests.targets(5)[kind][0])
            decl = q.declaration(f'sb_test_{kind}', quests.reward_for(1, 5))
            self.assertTrue(decl['name_key'].startswith('missionJournal/'))
            self.assertEqual(len(decl['requirements']), 1)

        # Anti-repeat: next day avoids repeating yesterday's kinds.
        day1 = quests._generate(1, 20010, 5, None, owned_classes=('lightTank', 'heavyTank'))
        day2 = quests._generate(1, 20011, 5, day1, owned_classes=('lightTank', 'heavyTank'))
        self.assertFalse({t.kind for t in day1.tasks} & {t.kind for t in day2.tasks})


if __name__ == '__main__':
    unittest.main()
