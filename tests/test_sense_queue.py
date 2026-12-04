import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from solbreaker import client_ui
from solbreaker.base import BaseEndpoint, ClientSession
from solbreaker.native_rooms import room_comment, room_options
from solbreaker.profile import SENSE_DESCRIPTION, SENSE_TITLE, account_snapshot
from solbreaker.rooms import Room
from solbreaker.training_config import PROVING_GROUND_ID, SENSE_MODE, SENSE_QUEUE


class SenseQueueTests(unittest.TestCase):
    def test_native_loading_card_preserves_lowercase_title_and_scopes_visibility(self):
        labels = client_ui.BATTLE_LOADING_STRINGS
        self.assertEqual(labels[client_ui.STRINGS_EN]['Local/BattleLoading/Sense'], 'sense leakage')
        self.assertEqual(labels[client_ui.STRINGS_RU]['Local/BattleLoading/Sense'], 'утечка смысла')
        styles = {'StyleSheets': []}
        client_ui._battle_loading_styles(styles)
        selectors = [selector for rule in styles['StyleSheets'] if rule['properties'].get('visible')
                     for selector in rule['selectors'] if selector.endswith('#solbreaker-loading-virtual')]
        self.assertEqual(selectors, ['.virtual * #solbreaker-loading-virtual'])

    def test_native_selection_and_room_settings(self):
        state = {'revision': 1, 'credits': 0}
        inv = {'descriptor': '01', 'shells': []}
        modes = account_snapshot(None, None, state, inv, proving_ground=True)['cache']['gameModes']
        self.assertEqual((modes[SENSE_QUEUE]['titleString'], modes[SENSE_QUEUE]['description']),
                         (SENSE_TITLE, SENSE_DESCRIPTION))
        _, counts, mode, settings = room_options('[mode sense_watch] [bots 8:9] [notes] FFA')
        room = Room('aa', 1, map_id=PROVING_GROUND_ID, battle_mode=mode, battle_settings=settings,
                    bot_counts=counts)
        room.apply_map_rules()
        self.assertEqual(room.battle_mode, SENSE_MODE)
        self.assertEqual((room.team_capacity, room.battle_capacity), (6, 12))
        self.assertEqual(room.active_bot_counts, (6, 6))
        self.assertTrue(room.battle_settings.sense_autopilot)
        self.assertEqual(room.battle_settings.minutes, 10)
        self.assertTrue(room_comment(room).startswith('[mode sense_watch]'))

    def test_native_queue_matches_tier_and_fills_empty_seats(self):
        base = BaseEndpoint.__new__(BaseEndpoint)
        base.map_catalog = {PROVING_GROUND_ID: 'solbreaker_proving_ground'}
        base.progression = None
        base.rooms = Mock()
        base.send = Mock()
        base.start_shared = Mock()
        base.clients = {i: ClientSession(b'', i, account_id=i) for i in (1, 2, 3)}
        with patch('asyncio.get_running_loop') as loop:
            loop.return_value.call_later.side_effect = [Mock(when=lambda t=t: t) for t in (1, 2, 3)]
            for ident, tier in enumerate((5, 6, 5), 1):
                base.definition = SimpleNamespace(tier=tier)
                base.start_battle(ident, base.clients[ident], game_mode=SENSE_QUEUE)
            self.assertEqual(loop.return_value.call_later.call_count, 3)
        base._match_sense(5)
        call = base.start_shared.call_args
        self.assertEqual(call.args, ([1, 3], [1, 2], PROVING_GROUND_ID))
        self.assertEqual(call.kwargs['room_mode'], SENSE_MODE)
        self.assertEqual(call.kwargs['bot_counts'], (5, 5))
        self.assertTrue(base.clients[2].queue_pending)
        self.assertEqual(base.clients[2].phase, 'battle_queue')

    def test_native_queue_picks_random_non_5v5_map_for_first_round(self):
        base = BaseEndpoint.__new__(BaseEndpoint)
        base.map_catalog = {
            6: 'rudniki',
            44: 'desert_train_02',
            60: 'rudniki_01',
            61: 'rudniki_02',
            70: 'moon',
            PROVING_GROUND_ID: 'solbreaker_proving_ground',
        }
        base.progression = None
        base.rooms = Mock()
        base.send = Mock()
        base.start_shared = Mock()
        base.clients = {1: ClientSession(b'', 1, account_id=1)}
        with patch('asyncio.get_running_loop') as loop:
            loop.return_value.call_later.return_value = Mock(when=lambda: 1)
            base.definition = SimpleNamespace(tier=8)
            base.start_battle(1, base.clients[1], game_mode=SENSE_QUEUE)
        with patch('secrets.choice', return_value=70) as pick:
            base._match_sense(8)
        pick.assert_called_once_with([6, 70, PROVING_GROUND_ID])
        self.assertEqual(base.start_shared.call_args.args, ([1], [1], 70))

    def test_native_queue_with_sessions_does_not_force_proving_ground(self):
        base = BaseEndpoint.__new__(BaseEndpoint)
        base.map_catalog = {1: 'karelia', 2: 'desert_train', 6: 'rudniki'}
        base.sense_sessions = Mock(available=True, membership={})
        base.sense_sessions.available_seats.return_value = 12
        base.progression = None
        base.rooms = Mock()
        base.send = Mock()
        base.clients = {1: ClientSession(b'', 1, account_id=1)}
        with patch('asyncio.get_running_loop') as loop:
            loop.return_value.call_later.return_value = Mock(when=lambda: 1)
            base.definition = SimpleNamespace(tier=6)
            base.start_battle(1, base.clients[1], game_mode=SENSE_QUEUE)
        base._match_sense(6)
        base.sense_sessions.start_queue.assert_called_once_with(6, [(1, base.clients[1])])
