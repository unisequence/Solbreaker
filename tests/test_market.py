"""Tests for local WebMarket (GGM API), Null's-style packs, starter mode, and containers."""
from io import BytesIO
import json
from pathlib import Path
import pickle
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from solbreaker import black_boxes as black, client_ui
from solbreaker.auth import LocalAccounts
from solbreaker.base import BaseEndpoint, ClientSession
from solbreaker.catalog import synchronized_catalog
from solbreaker.containers import (BLACK_BOXES, CHESTS, CHEST_KINDS, CHARMS, CHARM_TRACKS, RECEIPT, STORAGE_CHESTS,
                                    MYSTERY_ITEMS, PROJEKT_SKIN, TANK_CERTIFICATES, XP_CERTIFICATES,
                                    opening_reward,
                                    storage_catalog, storage_labels)
from solbreaker.daily_chests import DAILY_CHESTS, DAILY_IDS, daily_state, daily_tables
from solbreaker.dvpl import decode as unpack_dvpl, encode as pack_dvpl
from solbreaker.garage import GarageReward, GarageStore, MAX_INT
from solbreaker.market import (MYSTERY_OFFERS, _PRODUCTS_BY_ACTION, _localization,
                               build_batch_payload, market_response)
from solbreaker.mercury import packed_blob, read_blob
from solbreaker.mystery import DAY, MYSTERY_DRAWS, PROJEKT_CAMO, PROJEKT_CD, prize_chances
from solbreaker.profile import account_snapshot, account_vehicle_delta
from solbreaker.progression import ProgressionService, _container_pools, vehicle_compensation


def _fake_descriptor(nation: int, type_id: int) -> str:
    # 15-byte descriptor header: byte0 = (nation << 4) | 1, byte1 = type_id & 0xff, ...
    return struct.pack('<BBHBHHHHH', (nation << 4) | 1, type_id & 0xFF, 0, 1, 0, 1, 1, 1, 1).hex()


def _fake_catalog_entry(key: str, nation: int, type_id: int, tier: int) -> dict:
    type_cd = ((type_id & 0xFF) << 8) | ((nation & 0x0F) << 4) | 1
    return {
        'key': key,
        'tier': tier,
        'type_cd': type_cd,
        'inventory': {'descriptor': _fake_descriptor(nation, type_id), 'shells': [101, 20]},
        'configuration': {'chassis': 1, 'turret': 1, 'gun': 1, 'engine': 1, 'radio': 1},
        'researched': [type_cd],
    }


class MarketAndProgressionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        private = self.root / 'private'
        private.mkdir()
        self.accounts = LocalAccounts(private, 'http://127.0.0.1', autocreate=False)
        self.addCleanup(self.accounts.close)
        self.account = self.accounts.store.authenticate('player@example.test', 'password', autocreate=True)
        self.account_id = self.account.id
        self.access = self.accounts.issue(self.accounts.access, self.account_id)
        status, token_resp = market_response(
            self.accounts, 'POST', '/market/api/v1/oauth/token/',
            json.dumps({'token': self.access}).encode(), {},
        )
        self.assertEqual(status, 200)
        self.auth_headers = {'authorization': f"Bearer {token_resp['id_token']}"}

        # A small real subset of the two certificate pools. The other
        # descriptors are synthetic and must not enter either draw.
        sample = {4: 12321, 5: 33, 6: 625, 7: 1649, 8: 2945, 9: 12545, 10: 10113}
        self.drops = {}
        for tier in range(1, 11):
            cd = sample.get(tier, ((tier + 40) << 8) | 33)
            entry = _fake_catalog_entry(f'usa/Rare{tier}', (cd >> 4) & 15, cd >> 8, tier)
            self.drops[tier] = dict(entry, premium=True, collectible=tier in (1, 2, 3, 9, 10),
                                    sell_gold={1: 10, 2: 25, 3: 50}.get(tier))
        self.projekt = dict(_fake_catalog_entry('germany/G162_Project_Kpz_07P_E', 1, 107, 9),
                            premium=True, collectible=True)
        self.catalog = (
            _fake_catalog_entry('ussr/R11_MS-1', 0, 1, 1),
            _fake_catalog_entry('germany/G12_Ltraktor', 1, 2, 1),
            _fake_catalog_entry('ussr/R04_T-34', 0, 10, 5),
            _fake_catalog_entry('usa/A63_M46_Patton', 2, 20, 9),
            _fake_catalog_entry('germany/G42_Maus', 1, 30, 10),
            *self.drops.values(), self.projekt,
        )
        self.garage = GarageStore(self.accounts.store)
        # Initialize account inventory + garage with full catalog
        starter = self.catalog[0]
        with self.accounts.store.db:
            self.accounts.store.db.execute(
                'UPDATE accounts SET inventory=?, progress=? WHERE id=?',
                (
                    json.dumps(starter['inventory']),
                    json.dumps({'revision': 1, 'credits': 1_000_000, 'gold': 50_000}),
                    self.account_id,
                ),
            )
        self.garage.ensure(self.account_id, researched=starter['researched'])
        self.garage.provision_catalog(self.account_id, self.catalog)

        self.progression = ProgressionService.__new__(ProgressionService)
        self.progression.store = self.accounts.store
        self.progression.garage = self.garage
        self.progression.game = self.root
        self.progression.grant_all = True
        self.progression._catalog = self.catalog
        self.progression._provisioned_accounts = {self.account_id}
        self.progression._reconciled_accounts = {self.account_id}
        self.progression._load_catalog = lambda: self.catalog
        self.progression._catalog_with_meta = lambda: self.catalog

        self.events = []
        self.push_calls = []
        self.base = SimpleNamespace(
            progression=self.progression,
            push_market_update=lambda aid, **kw: self.push_calls.append((aid, kw)),
            server=SimpleNamespace(event=lambda name, **kw: self.events.append((name, kw))),
        )

    def api(self, path, body=None, *, headers=None):
        return market_response(
            self.accounts, 'POST' if body is not None else 'GET', '/market/api/v1/' + path,
            json.dumps(body).encode() if body is not None else b'',
            self.auth_headers if headers is None else headers, base=self.base)

    def buy(self, product_id):
        return self.api('purchases/', {'market_product_id': product_id})

    def _client(self):
        endpoint = BaseEndpoint.__new__(BaseEndpoint)
        endpoint.progression = self.progression
        endpoint.server = SimpleNamespace(accounts=self.accounts, manifest={'game': self.root},
                                          event=self.base.server.event)
        client = ClientSession(key=b'', session=1, account_id=self.account_id, account_created=True,
                               account_revision=self._progress()['revision'])
        return endpoint, client

    @staticmethod
    def _open_request(kind, request_id):
        return struct.pack('<HHBB', request_id, 126, 0, 1) + packed_blob(STORAGE_CHESTS[kind].name.encode())

    def _read_open(self, packet, request_id):
        msg, size = struct.unpack_from('<BH', packet)
        self.assertEqual(msg, 59 + 40)
        data, end = read_blob(packet, 3)
        self.assertEqual(end, size + 3)
        response = packet[end:]
        self.assertEqual(struct.unpack_from('<BHHh', response), (59 + 38, len(response)-3, request_id, 0))
        message, pos = read_blob(response, 7)
        self.assertEqual(message, b'')
        reward, pos = read_blob(response, pos)
        self.assertEqual(pos, len(response))
        # Native descriptors are Python 2 byte strings, including non-ASCII nations.
        return pickle.loads(data, encoding='latin1'), pickle.loads(reward), response

    def test_daily_native_claim_replay_paid_and_relogin(self):
        endpoint, client = self._client()
        now = 1_800_000_000
        req = struct.pack('<HHqq', 100, 134, 1, 80)
        with patch('solbreaker.daily_chests.time.time', return_value=now), \
                patch('solbreaker.progression.random.SystemRandom') as rng:
            rng.return_value.random.side_effect = (.001, .02, .005, .035)
            packet = endpoint.open_container(client, 140, req, 100)
            update, prize, receipt = self._read_open(packet, 100)
            self.assertEqual(prize, {'gold': 35, 'stuff': {XP_CERTIFICATES['common'].name: 1}})
            daily = update['dailyBonus']
            self.assertEqual(daily['timeouts'], [now+420, 0, 0])
            self.assertEqual(daily['freeExecutionsLeft'], [2, -1, -1])
            self.assertEqual(update['stats']['credits'], 1_000_000)
            self.assertEqual(endpoint.open_container(client, 140, req, 100), receipt)
            for ident, flag in ((100, 0), (101, 1)):
                stale = struct.pack('<HHqq', ident, 134, flag, 80)
                response = endpoint.open_container(client, 140, stale, ident)
                self.assertEqual(struct.unpack_from('<Hh', response, 3), (ident, -1))
            self.assertEqual(rng.return_value.random.call_count, 2)
            paid = struct.pack('<HHqq', 102, 134, 0, 80)
            packet = endpoint.open_container(client, 140, paid, 102)
            update, prize, receipt = self._read_open(packet, 102)
            self.assertEqual(prize, {'gold': 110, 'stuff': {XP_CERTIFICATES['rare'].name: 1}})
            self.assertEqual(update['dailyBonus'], daily)
            self.assertEqual(update['stats']['credits'], 935_000)
            self.assertEqual(update['stats']['gold'], 50_145)
            self.assertEqual(endpoint.open_container(client, 140, paid, 102), receipt)
            state = GarageStore(self.accounts.store).snapshot(self.account_id)
            self.assertEqual(state['xp_certificates'], {'common': 1, 'rare': 1})
            self.assertEqual(state['containers'], {})
            with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
                snapshot = account_snapshot(None, self.root, self._progress(), garage=state)
            self.assertEqual(snapshot['dailyBonus'], daily)
        opened = [row for event, row in self.events if event == 'container_opened']
        self.assertEqual([(o['free'], o['cost']) for o in opened], [(True, 0), (False, 65_000)])

    def test_daily_rejects_bad_wire_requests_and_paid_instead_of_free(self):
        endpoint, client = self._client()
        before = self._progress()
        valid = struct.pack('<HHqq', 91, 134, 1, 80)
        cases = [(149, valid), (140, valid[:-1]), (140, valid+b'\x00')]
        for flag, chest in ((2, 80), (-1, 81), (0, 82), (1, 3001), (1, -1)):
            cases.append((140, struct.pack('<HHqq', 91, 134, flag, chest)))
        for kind, body in cases:
            packet = endpoint.open_container(client, kind, body, 91)
            self.assertEqual(struct.unpack_from('<Hh', packet, 3), (91, -1))
        client.arena_id = 1
        packet = endpoint.open_container(client, 140, valid, 91)
        self.assertEqual(struct.unpack_from('<Hh', packet, 3), (91, -1))
        self.assertEqual(client.chest_receipts, {})
        self.assertEqual(self._progress(), before)

    def test_daily_free_schedule_separates_accounts_and_survives_starter_reset(self):
        other = self.accounts.store.authenticate('other@example.test', 'password', autocreate=True)
        with self.accounts.store.db:
            self.accounts.store.db.execute('UPDATE accounts SET inventory=? WHERE id=?',
                                           (json.dumps(self.catalog[0]['inventory']), other.id))
        self.garage.ensure(other.id)
        midnight = 21_000 * 86400
        roll = Mock()
        roll.random.return_value = .5

        def claim(kind='daily_small', account=None):
            return self.progression.open_daily(account or self.account_id, kind, free=True, rng=roll)

        with patch('solbreaker.daily_chests.time.time', return_value=midnight) as clock:
            for kind in DAILY_CHESTS:
                claim(kind)
            times = [midnight+420, midnight+60*3600, midnight+156*3600]
            self.assertEqual(daily_state(self._progress())['timeouts'], times)
            claim(account=other.id)
            self.assertEqual(daily_state(self.accounts.store.get(other.id).progress)['timeouts'],
                             [times[0], 0, 0])
            self.progression.reset_account(self.account_id)
            clock.return_value = midnight+419
            with self.assertRaises(ValueError):
                claim()
            clock.return_value += 1
            claim()
            self.assertEqual(daily_state(self._progress())['freeExecutionsLeft'][0], 1)
            clock.return_value += 420
            claim()
            self.assertEqual(daily_state(self._progress())['timeouts'][0], midnight+86400)
            clock.return_value = midnight+86399
            with self.assertRaises(ValueError):
                claim()
            clock.return_value += 1
            claim()
            self.assertEqual(daily_state(self._progress())['freeExecutionsLeft'][0], 2)
            for kind, expiry in zip(('daily_big', 'daily_huge'), times[1:]):
                clock.return_value = expiry-1
                with self.assertRaises(ValueError):
                    claim(kind)
                clock.return_value += 1
                claim(kind)

    def test_daily_reward_overflow_and_insufficient_funds_roll_back_both_tenders(self):
        roll = Mock()
        roll.random.return_value = .5
        with patch('solbreaker.daily_chests.time.time', return_value=1_800_000_000):
            self.garage.grant_bundle(self.account_id, lambda advance: GarageReward(
                mystery_items={'common_xp_booster': MAX_INT}))
            before = self._progress()
            roll.random.side_effect = (.4, .9)
            with self.assertRaisesRegex(ValueError, 'count'):
                self.progression.open_daily(self.account_id, 'daily_small', free=True, rng=roll)
            self.assertEqual(self._progress(), before)
            roll.random.side_effect = None
            roll.random.return_value = .7
            for kind in DAILY_CHESTS:
                self.progression.open_daily(self.account_id, kind, free=True, rng=roll)
            before = self._progress()
            roll.random.side_effect = (.4, .9)
            with self.assertRaisesRegex(ValueError, 'count'):
                self.progression.open_daily(self.account_id, 'daily_small', free=False, rng=roll)
            self.assertEqual(self._progress(), before)
            self.garage.spend_currency(self.account_id, gold=50_000, credits=1_000_000)
            before = self._progress()
            roll.reset_mock()
            for kind in DAILY_CHESTS:
                with self.assertRaisesRegex(ValueError, 'Not enough'):
                    self.progression.open_daily(self.account_id, kind, free=False, rng=roll)
            roll.random.assert_not_called()
            self.assertEqual(self._progress(), before)

    def test_daily_preview_matches_draws_duplicate_values_and_paid_prices(self):
        vehicles = {5: (54545, 51713), 6: (64337, 53841), 7: (52513, 11809, 55297),
                    8: (54289, 13345, 9217)}
        self.catalog += tuple(dict(_fake_catalog_entry(f'nation/Tank{cd}', (cd >> 4) & 15, cd >> 8, tier),
                                   premium=True) for tier, cds in vehicles.items() for cd in cds)
        catalog = storage_catalog(self.accounts.origin, self.root, self.catalog)
        eligible = _container_pools(self.catalog)['by_cd']
        expected = [(80, 10_000, 0), (81, 10_020, 2), (82, 10_070, 8)]
        for ident, total, count in expected:
            main, bonus = daily_tables(DAILY_IDS[ident], eligible)
            self.assertAlmostEqual(sum(weight for _, weight in main), total)
            self.assertAlmostEqual(sum(weight for _, weight in bonus), total)
            preview = catalog[ident][1]['chest.dropContents']['general']
            self.assertEqual(len(preview['vehicles']), count)
            for (key, amount), weight in main:
                if isinstance(key, int):
                    row, = preview['vehicles'][key]
                    self.assertEqual(row['compensation'], {'credits': amount})
                    chance = row['chance']
                else:
                    item = MYSTERY_ITEMS.get(key) or XP_CERTIFICATES.get(key)
                    chance = preview['stuff'][item.name if item else key][amount]
                self.assertAlmostEqual(chance, weight/total)
            for grade, weight in (('common', 300), ('rare', 100)):
                self.assertAlmostEqual(preview['stuff'][XP_CERTIFICATES[grade].name][1], weight/total)

        with patch('solbreaker.daily_chests.time.time', return_value=1_800_000_000):
            for kind, cd, draw, price, refund in (('daily_big', 54545, .9988, 300, 500_000),
                                                   ('daily_huge', 54289, .99325, 600, 1_500_000)):
                rng = Mock()
                rng.random.side_effect = (draw, .5, draw, .5)
                before = self._progress()
                first = self.progression.open_daily(self.account_id, kind, free=True, rng=rng)
                self.assertEqual(list(first['vehicle_cds']), [cd])
                duplicate = self.progression.open_daily(self.account_id, kind, free=False, rng=rng)
                self.assertEqual(duplicate['duplicates'], {cd: {'credits': refund}})
                self.assertEqual(self._progress()['gold'], before['gold']-price)
                self.assertEqual(self._progress()['credits'], before['credits']+refund)

    def test_daily_fallback_art_and_localized_card_urls_use_configured_origin(self):
        import yaml
        from PIL import Image
        from solbreaker.localization import additional_labels
        origin = 'http://127.0.0.1:39163'
        catalog = storage_catalog(origin, self.root, self.catalog)
        labels = yaml.safe_load(additional_labels('ru_RU', origin=origin, game=self.root))
        for chest in DAILY_CHESTS.values():
            info, props = catalog[chest.id]
            card = labels['Local/Shop/Daily/' + chest.name]
            self.assertEqual(labels[info['titleString']], chest.ru)
            self.assertIn('Бесплатно', labels[info['obtainingMethods']])
            self.assertEqual(info['buyPrices'], {chest.currency: chest.price})
            for url, size in ((card, (300, 420)), (info['iconUrl'], (384, 384)),
                              (props['chest.background.gfx'], (600, 331))):
                self.assertTrue(url.startswith(origin + '/market/art/'))
                code, data = market_response(self.accounts, 'GET', urlsplit(url).path, b'', {}, base=self.base)
                self.assertEqual(code, 200)
                with Image.open(BytesIO(data)) as image:
                    self.assertEqual((image.format, image.size), ('PNG', size))
                    image.verify()

    def test_native_storage_catalog_local_assets_labels_and_drop_preview(self):
        from solbreaker.account import resource_response
        catalog = storage_catalog(self.accounts.origin, self.root, self.catalog)
        self.assertEqual(sum(row['visibleInStorage'] for row, _ in catalog.values()), 55)
        self.assertTrue(set(catalog).isdisjoint(synchronized_catalog(312)))
        self.assertLess(len(resource_response(12, catalog)), 60000)
        for ident, (item, props) in catalog.items():
            self.assertEqual(item['id'], ident)
            if not item['visibleInStorage']:
                self.assertEqual(item['visibleInShop'], ident == PROJEKT_SKIN.id)
                continue
            for lang in ('ru', 'en'):
                labels = storage_labels(lang)
                self.assertTrue(labels[item['titleString']])
                self.assertTrue(labels[item['descriptionString']])
            if item['type'] == 'certificate_freeXP':
                self.assertEqual((item['tabId'], item['icon']), ('certificates', 'CertificateFreeExp'))
                certificate = XP_CERTIFICATES[item['grade']]
                self.assertEqual(props['certificate.freeXP'], str(certificate.xp))
                if certificate.upgrade:
                    self.assertEqual(props['part_for_fusion.required'], '10')
                    self.assertEqual(props['part_for_fusion.reward'], XP_CERTIFICATES[certificate.upgrade].name)
                else:
                    self.assertNotIn('part_for_fusion.required', props)
                continue
            if item['type'] == 'booster':
                self.assertEqual(item['tabId'], 'other')
                self.assertIn(props['booster.boosterSlot'], ('0', '1', '2', '3', '4'))
                self.assertTrue(item['icon'].startswith('boosters/booster_'))
                continue
            if item['type'] in ('player_avatar', 'profile_background'):
                self.assertIn(item['tabId'], ('avatars', 'certificates'))
                self.assertNotIn('https://', str(props))
            else:
                self.assertEqual(item['tabId'], 'chests')
            if ident in (10342, 10341, 6644):
                self.assertEqual(item['icon'], 'TankCertificate_1')
                self.assertNotIn('iconUrl', item)
            else:
                self.assertTrue(item['iconUrl'].startswith(self.accounts.origin + '/market/art/'))
            if item['type'] in ('resource', 'player_avatar', 'profile_background'):
                url = urlsplit(item['iconUrl']).path
                status, image = market_response(self.accounts, 'GET', url, b'', {})
                self.assertEqual(status, 200)
                self.assertTrue(image.startswith(b'\x89PNG'))
                continue
            if ident in DAILY_IDS:
                chest = DAILY_CHESTS[DAILY_IDS[ident]]
                self.assertEqual(item['prototype'], 'dailyBonusChest')
                self.assertEqual(item['buyPrices'], {chest.currency: chest.price})
                self.assertEqual(item['dailyBonusChestSlot'], ident - 80)
                self.assertNotIn(item['name'], CHEST_KINDS)
                continue
            self.assertIn(item['name'], CHEST_KINDS)
            self.assertEqual(props['chest.isAutoOpen'], 'false')
            general = props['chest.dropContents']['general']
            self.assertLessEqual(set(general['vehicles']), {PROJEKT_CD, *(t['type_cd'] for t in self.drops.values())})
            kind = CHEST_KINDS[item['name']]
            if kind in ('mega', 'collect_all', 'old_school', 'black_box', 'snow_globe'):
                self.assertFalse(item['visibleInShop'], 'Single purchases must stay closed in Storage')
            else:
                self.assertTrue(item['visibleInShop'])
            if kind not in CHARM_TRACKS:
                self.assertEqual(item['code']['default'], 'stuff_chest')
                self.assertNotIn('backToSchoolChest.requiredStuff', props)
                continue
            self.assertEqual(item['prototype'], 'backToSchoolChest')
            self.assertEqual(item['code']['default'], 'back_to_school_chest')
            track, target = CHARM_TRACKS[kind]
            self.assertEqual(props['backToSchoolChest.requiredStuff'], {CHARMS[track].name: target})
            bonus = props['backToSchoolChest.bonusDropContents']['general']
            if kind in ('mega', 'collect_all'):
                self.assertEqual(bonus['stuff'], {})
                self.assertEqual(set(bonus['vehicles']), set(general['vehicles']))
                self.assertAlmostEqual(sum(r[0]['chance'] for r in bonus['vehicles'].values()), 1)
                self.assertAlmostEqual(sum(r[0]['chance'] for r in general['vehicles'].values()), .05)
            elif track == black.TRACK:
                self.assertEqual(target, 33)
                self.assertEqual(bonus['stuff'], {'chest_boss_certificate': {1: 1.}})
                self.assertEqual(general['stuff'][track], {1: 1.})
            else:
                child = {'mystic_1': 'mystic_2', 'mystic_2': 'mystic_3', 'mystic_3': 'mystic_grand'}[kind]
                self.assertEqual(bonus['stuff'], {CHESTS[child].name: {1: 1.}})
                self.assertEqual(general['stuff']['commonCertificateForFreeXP'], {2: 1.})
        snow = catalog[11844][1]
        self.assertIn('chestball', snow['chest.overrides.scene'])
        vehicles = snow['chest.dropContents']['general']['vehicles']
        self.assertEqual(len(vehicles), 5)
        self.assertEqual(vehicles[self.drops[8]['type_cd']], [dict(chance=.45, compensation=dict(credits=1_500_000))])
        self.assertAlmostEqual(sum(v[0]['chance'] for v in vehicles.values()), 1)

    def test_mystery_preview_separates_direct_tank_and_uniform_certificate(self):
        catalog = storage_catalog(self.accounts.origin, self.root, self.catalog)
        for ident, odds in ((10288, .05), (10380, .10), (8556, .15), (8555, 1.0)):
            preview = catalog[ident][1]['chest.dropContents']['general']
            projekt = {10288: .0005, 10380: .005, 8556: .05, 8555: 1.0}[ident]
            self.assertEqual(preview['vehicles'], {PROJEKT_CD: [dict(chance=projekt, compensation=dict(gold=5000))]})
            self.assertEqual(preview['stuff'][PROJEKT_SKIN.name], {1: projekt})
            name = 'Mystery_Box_token_Grand_2025' if ident == 8555 else 'Mystery_Box_token_V5'
            self.assertEqual(preview['stuff'][name], {1: odds})
        for kind, cert in TANK_CERTIFICATES.items():
            row, props = catalog[cert.id]
            self.assertEqual((row['type'], row['prototype'], row['tabId']), ('chest', 'chest', 'chests'))
            self.assertEqual(row['openable'], '#common:DialogButton/Open')
            self.assertTrue(row['visibleInShop'])
            self.assertNotIn('combineable', row)
            self.assertEqual(props['chest.requiredKeys'], {})
            preview = props['chest.dropContents']['general']
            self.assertFalse(preview['stuff'])
            cars = preview['vehicles']
            if kind == black.CERTIFICATE:
                self.assertEqual(cars, {2945: [dict(chance=1., compensation={'credits': 1_500_000})]})
                continue
            ids = {1649, 2945, 12545, 10113}
            if kind == 'mystery_certificate':
                ids.update((33, 625))
            self.assertEqual(set(cars), ids)
            for cd in ids:
                self.assertAlmostEqual(cars[cd][0]['chance'], 1 / len(ids))
            self.assertEqual(cars[10113][0]['compensation'], {'gold': 7500})
        for kind in MYSTERY_DRAWS:
            product = _PRODUCTS_BY_ACTION['container:' + kind]
            self.assertIn('отдельно', _localization(product, 'ru', {})['full_description'])
            self.assertIn('separately', _localization(product, 'en', {})['full_description'])

    def test_certificate_pools_exclude_unlisted_vehicles_wrong_tiers_and_tech_tree(self):
        from solbreaker.mystery import _MYSTERY, _GRAND
        self.assertEqual(len(_MYSTERY), 214)
        self.assertEqual(len(_GRAND), 37)
        self.assertEqual(len(black.VEHICLES), 10)
        self.assertNotIn(PROJEKT_CD, _MYSTERY | _GRAND)
        bad = (dict(self.drops[8], premium=False), dict(self.drops[5], tier=4),
               dict(self.drops[9], tier=11), dict(self.drops[10], type_cd=65521))
        pools = _container_pools(bad)
        before = self._progress().copy()
        self.progression._catalog_with_meta = lambda: bad
        for kind, item in TANK_CERTIFICATES.items():
            self.assertFalse(pools[kind])
            with self.assertRaisesRegex(ValueError, 'Unknown container'):
                self.progression.buy_container(self.account_id, kind, price_gold=0)
            self.assertNotIn(self.buy(item.id)[0], (200, 202))
        for sku, _, _ in MYSTERY_OFFERS:
            self.assertEqual(self.buy(sku)[1]['error'], 'reward_unavailable')
        self.assertEqual(self._progress(), before)
        self.assertFalse(self.push_calls)

    def test_mystery_slider_quantities_discounts_and_earned_only_boxes(self):
        data = self.api('batch/')[1]['data']
        ids = {p['id']: p for p in data['products']}
        slider, = (c for c in data['categories'] if c['id'] == 1101)
        self.assertEqual(len(slider['children']), 6)
        name = CHESTS['mystic_1'].name
        for item, amount, sale in zip(slider['children'], (2, 5, 10, 20, 25, 35),
                                      ('0.5', '0.4', '0.3', '0.25', '0.2', None), strict=True):
            product = ids[item['id']]
            self.assertEqual(product['stuff']['add'], {
                name: dict(name=name, type='stuff', amount=amount, attributes={})})
            self.assertEqual(product['attributes'].get('sale'), sale)
            self.assertEqual(product['attributes']['no_art'], 'true')
            self.assertEqual(product['rules'], {})
        before = self._progress().copy()
        for kind in ('mystic_2', 'mystic_3', 'mystic_grand'):
            sku = _PRODUCTS_BY_ACTION['container:' + kind]['id']
            self.assertNotIn(sku, ids)
            for key in ('market_product_id', 'product_id', 'offer_id'):
                self.assertEqual(self.api('purchases/', {key: sku}), (404, {'error': 'product_not_found'}))
            with self.assertRaisesRegex(ValueError, 'not available'):
                self.progression.buy_container(self.account_id, kind, price_gold=0)
        self.assertNotIn(3130, ids)
        self.assertEqual(self._progress(), before)
        self.assertEqual(self.garage.containers(self.account_id), {})
        self.assertEqual(self.push_calls, [])

    def test_mystery_sku_sets_total_charge_and_quantity_and_rolls_back_on_overflow(self):
        before = self._progress().copy()
        status, _ = self.api('purchases/', dict(market_product_id=3105, quantity=3000, price_gold=1))
        self.assertEqual(status, 202)
        self.assertEqual(self.garage.containers(self.account_id), {'mystic_1': 5})
        self.assertEqual(self._progress()['gold'], before['gold'] - 1500)
        self.garage.store_container(self.account_id, 'mystic_1', price_gold=0, quantity=MAX_INT-6)
        before = self._progress().copy()
        self.assertEqual(self.buy(3001), (400, {'error': 'reward_unavailable'}))
        self.assertEqual(self.garage.containers(self.account_id), {'mystic_1': MAX_INT-1})
        self.assertEqual(self._progress(), before)
        self.assertEqual(len(self.push_calls), 1)
        self.assertEqual(len(self.api('notifications/')[1]['data']['notifications']), 1)

    def test_container_sliders_are_fixed_orders_at_the_unit_price(self):
        data = self.api('batch/')[1]['data']
        products = {p['id']: p for p in data['products']}
        labels = {lang: storage_labels(lang) for lang in ('ru', 'en')}
        sliders = {c['id']: c for c in data['categories'] if c['type'] == 'slider'}
        sizes = (1, 2, 5, 10, 20, 25, 35)
        self.progression.grant_resources(self.account_id, gold=4_000_000)
        orders = set()
        with patch('solbreaker.progression.random.SystemRandom') as rng:
            for slider, kind, unit in ((1103, 'collect_all', 1500), (1104, 'mega', 3000),
                                       (1106, 'black_box', 500), (1107, 'snow_globe', 25_000),
                                       (1105, 'old_school', 1000)):
                total = 0
                name = CHESTS[kind].name
                for item, amount in zip(sliders[slider]['children'], sizes, strict=True):
                    with self.subTest(kind=kind, amount=amount):
                        sku = item['id']
                        product = products[sku]
                        price = unit * amount
                        self.assertEqual(product['stuff']['add'], {
                            name: dict(name=name, type='stuff', amount=amount, attributes={})})
                        self.assertEqual(product['stuff']['deduct']['gold']['amount'], price)
                        self.assertNotIn('sale', product['attributes'])
                        self.assertEqual(product['rules'], {})
                        for lang, values in labels.items():
                            title = values[f'Local/Shop/Name/{sku}']
                            self.assertEqual(values[f'Local/Shop/Quantity/{sku}'], f'×{amount}')
                            self.assertEqual(product['localizations'][lang]['name'],
                                             title if amount == 1 else f'{title} ×{amount}')
                        before = self._progress()['gold']
                        status, body = self.api('purchases/', dict(market_product_id=sku, quantity=99, price_gold=1))
                        self.assertEqual(status, 202)
                        order = body['data']
                        self.assertEqual((order['market_product_id'], order['status']), (sku, 'COMPLETED'))
                        self.assertIn(f'×{amount}.', order['summary'])
                        self.assertEqual(self.api(f"purchases/{order['id']}/")[1]['data'], order)
                        orders.add(order['id'])
                        self.assertEqual(self.events[-1][1]['price_gold'], price)
                        self.assertEqual(self.push_calls[-1][1]['reward'], dict(stuff={name: amount}))
                        self.assertEqual(self._progress()['gold'], before - price)
                        total += amount
                        self.assertEqual(self.garage.containers(self.account_id)[kind], total)
            rng.assert_not_called()
        self.assertEqual((len(orders), len(self.push_calls)), (35, 35))
        self.assertEqual(self.garage.container_charms(self.account_id), {})

    def test_pack_rejection_does_not_grant_partial_purchase(self):
        self.progression.reset_account(self.account_id)
        before = self._progress().copy()
        for sku in (3330, 3600, 3630, 3701, 3205, 3805, 3905):
            self.assertEqual(self.buy(sku), (404, {'error': 'product_not_found'}))
        status, response = self.buy(3705)
        self.assertEqual((status, response['error_code']), (400, 'NOT_ENOUGH_MONEY'))
        self.assertEqual(self._progress(), before)
        self.assertFalse(self.garage.containers(self.account_id))
        self.assertFalse(self.push_calls)
        self.assertFalse(self.api('notifications/')[1]['data']['notifications'])
        for count in (2, 4):
            self.assertEqual(self.buy(3702)[0], 202)
            self.assertEqual(self.garage.containers(self.account_id), {'snow_globe': count})
        self.assertEqual(self._progress()['gold'], 0)
        self.assertEqual(len(self.api('notifications/')[1]['data']['notifications']), 2)

    def test_storage_order_is_paid_once_and_survives_reopen(self):
        self.progression.reset_account(self.account_id)
        before = self._progress().copy()
        with patch('solbreaker.progression.random.SystemRandom') as rng:
            for _ in range(2):
                for sku, quantity, price in MYSTERY_OFFERS:
                    status, order = self.buy(sku)
                    self.assertEqual(status, 202)
                    self.assertEqual(order['data']['status'], 'COMPLETED')
                    self.assertIn(f'×{quantity}.', order['data']['summary'])
                    self.assertEqual(self.events[-1][1]['price_gold'], price)
                    self.assertEqual(self.push_calls[-1][1]['reward'], dict(stuff={'mystery_box_lvl1_2025': quantity}))
            rng.assert_not_called()
        self.assertEqual(self._progress()['gold'], before['gold'] - 81_000)
        state = GarageStore(self.accounts.store).snapshot(self.account_id)
        self.assertEqual(state['containers'], {'mystic_1': 194})
        self.assertEqual(state['container_charms'], {})
        self.assertEqual(len(state['vehicles']), 1)
        with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
            profile = account_snapshot(None, self.root, self._progress(), garage=state)
        self.assertEqual(profile['inventory'][14], {10288: 194})
        currencies = profile['taskJournalData', '_r']['currencies']
        self.assertEqual(set(currencies), {'daily', 'weekly'})
        descriptions = storage_catalog(self.accounts.origin, self.root, self.catalog)
        self.assertEqual(set(currencies.values()) | {s.name for s in RECEIPT.values()} | {PROJEKT_SKIN.name},
                         {row['name'] for row, _ in descriptions.values() if not row['visibleInStorage']})
        other = self.accounts.store.authenticate('other@example.test', 'password', autocreate=True)
        self.assertEqual(self.garage.containers(other.id), {})

    def test_native_312_and_300_include_the_same_descriptions_and_scene_choices(self):
        from solbreaker.account import resource_response
        from solbreaker.catalog import SHOP_REVISION
        endpoint, _ = self._client()
        entries = storage_catalog(self.accounts.origin, self.root, self.catalog)
        self.assertEqual(sorted(row['dailyBonusChestSlot'] for row, _ in entries.values()
                                if 'dailyBonusChestSlot' in row), [0, 1, 2])
        endpoint.progression_catalog = dict(rev=SHOP_REVISION, items={}, stuffDiff=entries)
        self.assertEqual(endpoint.research_response(202, 312), resource_response(202, entries))
        self.assertEqual(endpoint.research_response(203, 300), resource_response(203, endpoint.progression_catalog))
        for kind, item in STORAGE_CHESTS.items():
            props = entries[item.id][1]
            self.assertNotIn('chest.overrides.fashion', props)
            if kind == 'snow_globe':
                self.assertEqual(props['chest.overrides.scene'], '~res:/3d/Maps/chestball/chestball.sc2')
            else:
                self.assertNotIn('chest.overrides.scene', props)
        self.assertNotIn(CHESTS['mega'].id, synchronized_catalog(312))

    def test_compensation_uses_current_tier_and_category_across_certificates(self):
        specs = storage_catalog(self.accounts.origin, self.root, self.catalog)
        for kind, amount in (('collect_all', 1_500_000), ('mega', 1_500_000), ('snow_globe', 1_500_000),
                             ('grand_certificate', 1_500_000), ('mystery_certificate', 1_500_000)):
            props = specs[STORAGE_CHESTS[kind].id][1]
            for field in ('chest.dropContents', 'backToSchoolChest.bonusDropContents'):
                if field in props:
                    self.assertEqual(props[field]['general']['vehicles'][2945][0]['compensation'],
                                     {'credits': amount}, (kind, field))
        # KpfPz 70 has the current Tier X compensation in V5.
        collector = dict(self.drops[10], type_cd=11281)
        self.assertEqual(vehicle_compensation('mystery_certificate', collector), {'gold': 7_500})
        self.assertEqual(vehicle_compensation('collect_all', collector), {'gold': 7_500})
        self.assertEqual(vehicle_compensation('mega', dict(self.drops[8], collectible=True)), {'gold': 3_750})
        self.assertEqual(vehicle_compensation('old_school', self.drops[2]), {'gold': 25})

    def test_mixed_duplicate_accounting_is_independent_of_stored_boxes(self):
        before = self._progress().copy()
        reward = GarageReward(gold=250, boxes={'collect_all': 3}, vehicles=[
            (self.drops[5], {'credits': 500_000}), (self.drops[10], {'gold': 7500}),
            (self.drops[5], {'credits': 500_000})])
        _, added = self.garage.grant_bundle(self.account_id, lambda _: reward)
        self.assertEqual(reward.settled_amounts(added),
                         (7750, 1_000_000, {33: {'credits': 1_000_000}, 10113: {'gold': 7500}}))
        self.assertEqual(self.garage.containers(self.account_id), {'collect_all': 3})
        self.assertEqual(self._progress()['gold'], before['gold'] + 7750)
        self.assertEqual(self._progress()['credits'], before['credits'] + 1_000_000)
        self.assertEqual(self._progress()['revision'], before['revision'] + 1)

    def test_invalid_refund_rolls_back_container_charm_and_currency_changes(self):
        self.assertEqual(self.buy(3004)[0], 202)
        before = self.garage.snapshot(self.account_id)
        balances = self._progress().copy()
        for bad in ({}, {'credits': -10}, {'gold': True}, {'freeXP': 1}, {'credits': 1, 'gold': 1}):
            def award(advance):
                advance('mega', 10)
                return GarageReward(gold=250, vehicles=[(self.drops[8], bad)])
            with self.assertRaises(ValueError):
                self.garage.grant_bundle(self.account_id, award, consume='mega')
            self.assertEqual(self.garage.snapshot(self.account_id), before)
            self.assertEqual(self._progress(), balances)

    def test_opening_receipt_contains_the_boxes_and_no_auto_open_captions(self):
        for sku in (3006, 3004, 3001):
            self.assertEqual(self.buy(sku)[0], 202)
        endpoint, client = self._client()
        debited = self._progress()['gold']

        def open_one(key, request_id, draws):
            req = self._open_request(key, request_id)
            with patch('solbreaker.progression.random.SystemRandom') as rng:
                rng.return_value.random.side_effect = draws
                rng.return_value.choice.side_effect = lambda seq: seq[0]
                reply = endpoint.open_container(client, 149, req, request_id)
            update, reward, _ = self._read_open(reply, request_id)
            return {k: update['inventory'][14][item.id] for k, item in RECEIPT.items()}, reward

        details, prize = open_one('black_box', 321, (0, .1, .2))
        self.assertTrue(all(v is None for v in details.values()))
        self.assertEqual(prize, dict(gold=100, freeXP=755,
                                     stuff={'rareStaticBoosterForGold': 2, 'Chest_boss_03_2023': 1}))
        self.assertEqual(self.garage.containers(self.account_id)['black_box_3'], 1)
        self.assertEqual(self._progress()['gold'], debited + prize['gold'])
        details, prize = open_one('mega', 322, (.05, .1, 106.5/780, 0))
        self.assertEqual(details, dict(compensation=None, compensation_credits=None))
        self.assertEqual(prize['stuff'], {'prx_chest_transformer': 1, 'commonCertificateForFreeXP': 11,
                                            'All_prem_tanks_chest_v4': 2})
        self.assertEqual(self.garage.container_charms(self.account_id), {'mega': 1})
        details, _ = open_one('mystic_1', 323, (.99,)*4)
        self.assertTrue(all(v is None for v in details.values()))
        self.assertNotIn('opening', self.garage.snapshot(self.account_id))

    def test_chest_binding_is_repeatable_and_keeps_stock_scene_and_description(self):
        import yaml
        source = self.root / 'ChestUsageContent.yaml.dvpl'
        root = dict(name='ChestUsageContent',
                    components=dict(UIDataLocalVarsComponent=dict(data=[['int', 'playIndex', '-1']])),
                    children=[dict(name='Description', bindings=[['UITextComponent.text', 'localize(descriptionText)']]),
                              dict(name='Rewards', dataContainer='model.rewardDatas')])
        doc = dict(Header={'version': 161}, Prototypes=[root], Slots=[
            dict(name='Progress', args={'text': 'localize(model.params.contentDescription, {})'})])
        source.write_bytes(pack_dvpl(yaml.safe_dump(doc).encode()))
        patched = client_ui.patched_resource(source, client_ui.CHEST_CONTENT)
        caption = yaml.safe_load(unpack_dvpl(patched))['Slots'][0]['args']['text']
        self.assertIn('Local/Storage/Guaranteed', caption)
        self.assertIn('localize(model.params.contentDescription', caption)
        content = yaml.safe_load(unpack_dvpl(patched))['Prototypes'][0]
        self.assertEqual(content['children'][1], root['children'][1])
        self.assertIn('localize(descriptionText)', content['children'][0]['bindings'][1][1])
        self.assertEqual(content['components']['UIDataLocalVarsComponent']['data'], [['int', 'playIndex', '-1']])
        variables = content['components']['UIDataLocalBindingsComponent']['data']
        for item in RECEIPT.values():
            self.assertIn(item.name, str(variables))
        source.write_bytes(patched)
        self.assertEqual(client_ui.patched_resource(source, client_ui.CHEST_CONTENT), patched)
        # v82 has only a gold binding. Updating a self-contained lab must
        # regenerate the caption, including the new credit amount, exactly once.
        variables[:] = [row for row in variables if row[1] not in ('duplicateCredits', 'duplicateText')]
        variables[-1][-1] = 'str1000Separated(duplicateGold)'
        doc['Prototypes'] = [content]
        source.write_bytes(pack_dvpl(yaml.safe_dump(doc).encode()))
        upgraded = client_ui.patched_resource(source, client_ui.CHEST_CONTENT)
        self.assertEqual(yaml.safe_load(unpack_dvpl(upgraded)), yaml.safe_load(unpack_dvpl(patched)))
        # A self-contained v80 lab has no original resource to reload.
        content['components']['UIDataLocalVarsComponent']['data'].extend(variables)
        variables.clear()
        doc['Prototypes'] = [content]
        source.write_bytes(pack_dvpl(yaml.safe_dump(doc).encode()))
        upgraded = client_ui.patched_resource(source, client_ui.CHEST_CONTENT)
        self.assertEqual(yaml.safe_load(unpack_dvpl(upgraded)), yaml.safe_load(unpack_dvpl(patched)))

    def test_126_grand_box_then_certificate_then_compensation_and_receipt_replay(self):
        self.progression.reset_account(self.account_id)
        self.garage.store_container(self.account_id, 'mystic_grand', price_gold=0, quantity=2)
        endpoint, client = self._client()
        before = self._progress().copy()
        first = self._open_request('mystic_grand', 234)
        self.assertEqual(first, b'\xea\x00~\x00\x00\x01\x16Mystery_Box_grand_2024')
        with patch('solbreaker.progression.random.SystemRandom') as rng, \
                patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
            rng.return_value.random.side_effect = (.32, 0, .35, 0, .3, .3)
            reply = endpoint.open_container(client, 149, first, 234)
            update, reward, receipt = self._read_open(reply, 234)
            self.assertEqual(update['inventory'][14][8555], 1)
            self.assertEqual(update['inventory'][14][10341], 1)
            camo, = update['inventory'][1]['camos'].values()
            self.assertEqual(camo[:3], [PROJEKT_CAMO] * 3)
            project, = [v for v in self.garage.snapshot(self.account_id)['vehicles'] if v['type_cd'] == PROJEKT_CD]
            self.assertEqual(project['loadout']['unlocked'], 511)
            self.assertEqual(reward, {'stuff': {'Mystery_Box_token_Grand_2025': 1}, 'freeXP': 100_000,
                                      'vehicles': {PROJEKT_CD: PROJEKT_CD}})
            self.assertEqual(endpoint.open_container(client, 149, first, 234), receipt)
            self.assertEqual(self._progress()['revision'], before['revision'] + 1)
            self.assertEqual(self._progress()['gold'], before['gold'])
            self.assertEqual(self.garage.containers(self.account_id), {'mystic_grand': 1, 'grand_certificate': 1})
            req = self._open_request('mystic_grand', 235)
            update, reward, _ = self._read_open(endpoint.open_container(client, 149, req, 235), 235)
            self.assertIsNone(update['inventory'][14][8555])
            self.assertEqual(update['inventory'][14][10341], 2)
            self.assertNotIn(1, update['inventory'])
            self.assertEqual(reward['compensations']['vehicles'], {PROJEKT_CD: {'gold': 5000}})
            self.assertEqual(reward['gold'], 5000)
            self.assertEqual(self.garage.containers(self.account_id), {'grand_certificate': 2})
            self.assertEqual(rng.return_value.random.call_count, 4)
            cd = self.drops[8]['type_cd']
            req = self._open_request('grand_certificate', 236)
            update, reward, receipt = self._read_open(endpoint.open_container(client, 149, req, 236), 236)
            self.assertEqual(len(update['inventory'][1]['serialized']), 1)
            self.assertEqual(reward, {'vehicles': {cd: cd}})
            self.assertEqual(update['inventory'][14][10341], 1)
            self.assertEqual(endpoint.open_container(client, 149, req, 236), receipt)
            req = self._open_request('grand_certificate', 237)
            update, reward, receipt = self._read_open(endpoint.open_container(client, 149, req, 237), 237)
            self.assertEqual(reward, {'credits': 1_500_000,
                                      'compensations': {'vehicles': {cd: {'credits': 1_500_000}}}})
            self.assertIsNone(update['inventory'][14][RECEIPT['compensation'].id])
            self.assertEqual(update['inventory'][14][RECEIPT['compensation_credits'].id], 1_500_000)
            self.assertIsNone(update['inventory'][14][10341])
            self.assertNotIn(1, update['inventory'])
            self.assertEqual(endpoint.open_container(client, 149, req, 237), receipt)
            self.assertEqual(self._progress()['gold'], before['gold'] + 5000)
            self.assertEqual(self._progress()['credits'], before['credits'] + 1_500_000)
            self.assertEqual(rng.return_value.random.call_count, 6)
        self.assertEqual(self.garage.containers(self.account_id), {})
        self.assertEqual(self._progress()['revision'], before['revision'] + 4)
        self.assertEqual(len(self.garage.snapshot(self.account_id)['vehicles']), 3)

    def test_126_rejects_bad_requests_unknown_stuff_missing_stock_and_wrong_phase(self):
        self.assertEqual(self.buy(3001)[0], 202)
        endpoint, client = self._client()
        before = self.garage.snapshot(self.account_id)
        req = self._open_request('mystic_1', 231)
        for method, bad in ((140, req), (149, req[:-1]), (149, req+b'x'), (149, req[:5]+b'\x02'+req[6:]),
                            (149, req[:6]+b'\xff'+req[6:7]+b'\x00\x00'+req[7:]),
                            (149, req[:6]+packed_blob(b'\xff')), (149, req[:6]+packed_blob(b'fake')),
                            (149, self._open_request('snow_globe', 231))):
            reply = endpoint.open_container(client, method, bad, 231)
            self.assertEqual(struct.unpack_from('<Hh', reply, 3), (231, -1))
        client.phase = 'arena'
        reply = endpoint.open_container(client, 149, req, 231)
        self.assertEqual(struct.unpack_from('<Hh', reply, 3), (231, -1))
        self.assertEqual(self.garage.snapshot(self.account_id), before)
        self.assertEqual(client.chest_receipts, {})

    def test_126_tracks_progress_grants_certificates_and_reset_clears_all_storage(self):
        self.assertEqual(self.buy(3001)[0], 202)
        self.garage.store_container(self.account_id, 'mystic_2', price_gold=0)
        endpoint, client = self._client()
        req = self._open_request('mystic_1', 240)
        with patch('solbreaker.progression.random.SystemRandom') as rng:
            rng.return_value.random.return_value = .99
            update, reward, _ = self._read_open(endpoint.open_container(client, 149, req, 240), 240)
        self.assertEqual(reward, dict(stuff={'prx_mystery_box_lvl2': 1, 'commonCertificateForFreeXP': 2,
                                             'avatar_catcher_legendary': 1}))
        self.assertEqual(update['inventory'][14][2110], 1)
        counts = update['inventory'][14]
        self.assertEqual((counts[10288], counts[6614], counts[10380]), (1, 1, 1))
        self.assertEqual(counts[358], 2)
        collision = endpoint.open_container(client, 149, self._open_request('mystic_2', 240), 240)
        self.assertEqual(struct.unpack_from('<Hh', collision, 3), (240, -1))
        self.assertEqual(self.buy(2003)[0], 202)
        reset = self.garage.snapshot(self.account_id)
        self.assertEqual((reset['containers'], reset['container_charms']), ({}, {}))
        self.assertEqual(reset['xp_certificates'], {})
        self.assertEqual(reset['mystery_items'], {})
        delta = account_vehicle_delta(1, self.root, self._progress(), reset,
                                      inventory=False, include_storage=True)
        self.assertEqual(delta['inventory'][14],
                         {i.id: None for i in (*STORAGE_CHESTS.values(), *CHARMS.values(), *RECEIPT.values(),
                                               *XP_CERTIFICATES.values(), *MYSTERY_ITEMS.values())})

    def test_126_progress_checks_track_and_grants_one_stored_box_even_on_replay(self):
        self.assertEqual(self.buy(3001)[0], 202)
        with self.accounts.store.db as db:
            db.execute('INSERT INTO garage_container_charms VALUES (?,?,?)',
                       (self.account_id, 'prx_mystery_box_lvl2', 14))
        endpoint, client = self._client()
        # Captured back_to_school_chest request, two int64s and three strings.
        req = (b'\xec\x00~\x00\x02' + bytes(16) +
               b'\x03\x15mystery_box_lvl1_2025\x07default\x14prx_mystery_box_lvl2')
        before = self.garage.snapshot(self.account_id)
        for bad in (req[:-1]+b'3', req.replace(b'default', b'combine'), req[:5]+b'\x01'+req[6:],
                    req[:21]+b'\x02'+req[22:], req[:-1], req+b'\0'):
            response = endpoint.open_container(client, 149, bad, 236)
            self.assertEqual(struct.unpack_from('<Hh', response, 3), (236, -1))
        self.assertEqual(self.garage.snapshot(self.account_id), before)
        with patch('solbreaker.progression.random.SystemRandom') as rng:
            rng.return_value.random.return_value = .99
            packet = endpoint.open_container(client, 149, req, 236)
            update, reward, receipt = self._read_open(packet, 236)
            self.assertEqual(endpoint.open_container(client, 149, req, 236), receipt)
            self.assertEqual(rng.return_value.random.call_count, 2)
        self.assertEqual(reward, {'stuff': {'commonCertificateForFreeXP': 2, 'prx_mystery_box_lvl2': 1,
                                             'avatar_catcher_legendary': 1, 'mystery_Box_lvl2_2025': 1}})
        items = update['inventory'][14]
        self.assertEqual((items[6614], items[6615], items[358], items[10288], items[10380]),
                         (None, None, 2, 1, 1))
        self.assertEqual(self.events[-1][1]['charms'], {'prx_mystery_box_lvl2': 1})
        self.assertEqual(self.events[-1][1]['boxes'], {'mystic_2': 1})
        state = GarageStore(self.accounts.store).snapshot(self.account_id)
        with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
            self.assertEqual(account_snapshot(None, self.root, self._progress(), garage=state)['inventory'][14],
                             {358: 2, 2110: 1, 10288: 1, 10380: 1})

    def test_126_stored_mystery_certificate_checks_ownership_only_at_redemption(self):
        self.progression.reset_account(self.account_id)
        self.assertEqual(self.buy(3001)[0], 202)
        endpoint, client = self._client()
        req = (b'\xec\x00~\x00\x02' + bytes(16) +
               b'\x03\x15mystery_box_lvl1_2025\x07default\x14prx_mystery_box_lvl2')
        with patch('solbreaker.progression.random.SystemRandom') as rng:
            rng.return_value.random.side_effect = (.0499,)
            update, reward, receipt = self._read_open(endpoint.open_container(client, 149, req, 236), 236)
            self.assertEqual(endpoint.open_container(client, 149, req, 236), receipt)
            rng.return_value.choice.assert_not_called()
        self.assertEqual(reward, {'stuff': {'commonCertificateForFreeXP': 2, 'prx_mystery_box_lvl2': 1,
                                            'Mystery_Box_token_V5': 1}})
        self.assertNotIn(1, update['inventory'])
        self.assertEqual(update['inventory'][14][10342], 1)
        state = GarageStore(self.accounts.store).snapshot(self.account_id)
        self.assertEqual(len(state['vehicles']), 1)
        self.assertEqual(state['containers'], {'mystery_certificate': 1, 'mystic_1': 1})
        other = self.accounts.store.authenticate('other@example.test', 'password', autocreate=True)
        self.assertEqual(self.garage.containers(other.id), {})
        with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
            profile = account_snapshot(None, self.root, self._progress(), garage=state)
        self.assertEqual(profile['inventory'][14], {10342: 1, 6614: 1, 358: 2, 10288: 1})
        # A vehicle obtained between the two actions must pay compensation.
        self.progression.unlock_all_vehicles(self.account_id)
        before = self._progress().copy()
        endpoint, client = self._client()
        redeem = self._open_request('mystery_certificate', 237)
        with patch('solbreaker.progression.random.SystemRandom') as rng:
            rng.return_value.random.return_value = 0
            update, reward, receipt = self._read_open(endpoint.open_container(client, 149, redeem, 237), 237)
            self.assertEqual(endpoint.open_container(client, 149, redeem, 237), receipt)
            bad = self._open_request('mystery_certificate', 238)
            self.assertEqual(struct.unpack_from('<Hh', endpoint.open_container(client, 149, bad, 238), 3), (238, -1))
            rng.return_value.random.assert_called_once()
        self.assertNotIn(1, update['inventory'])
        self.assertIsNone(update['inventory'][14][10342])
        self.assertEqual(reward, {'credits': 500_000,
                                  'compensations': {'vehicles': {33: {'credits': 500_000}}}})
        self.assertEqual(self._progress()['gold'], before['gold'])
        self.assertEqual(self._progress()['credits'], before['credits'] + 500_000)
        self.assertEqual(self._progress()['revision'], before['revision'] + 1)
        self.assertEqual(self.garage.xp_certificates(self.account_id), {'common': 2})
        self.assertEqual(self.garage.container_charms(self.account_id), {'prx_mystery_box_lvl2': 1})

    def test_vehicle_certificate_overflow_and_missing_pool_rollback_then_reset(self):
        grant = GarageReward(tank_certificates={'mystery_certificate': MAX_INT, 'grand_certificate': 1,
                                                black.CERTIFICATE: 1})
        self.garage.grant_bundle(self.account_id, lambda _: grant)
        self.garage.store_container(self.account_id, 'mystic_3', price_gold=0)
        before, progress = self.garage.snapshot(self.account_id), self._progress().copy()
        rng = Mock()
        rng.random.side_effect = (0, .99, .99, .99)
        with self.assertRaisesRegex(ValueError, 'count'):
            self.progression.roll_container(self.account_id, 'mystic_3', rng=rng)
        self.progression._catalog_with_meta = lambda: self.catalog[:4]
        for name in TANK_CERTIFICATES:
            with self.assertRaisesRegex(ValueError, 'No eligible'):
                self.progression.roll_container(self.account_id, name, rng=rng)
        self.assertEqual(self.garage.snapshot(self.account_id), before)
        self.assertEqual(self._progress(), progress)
        self.progression.reset_account(self.account_id)
        self.assertEqual(self.garage.containers(self.account_id), {})

    def test_126_certificate_combine_use_and_replay_are_single_transactions(self):
        for _ in range(5):
            self._open_existing('mystic_1', .99, .99)
        endpoint, client = self._client()
        before = self.garage.snapshot(self.account_id)
        revision = self._progress()['revision']
        self.assertEqual(before['xp_certificates'], {'common': 10})
        combine = b'\xef\x00~\x00\x00\x02\x1acommonCertificateForFreeXP\x07combine'
        use = b'\xf0\x00~\x00\x00\x02\x18rareCertificateForFreeXP\x03use'
        update, reward, receipt = self._read_open(endpoint.open_container(client, 149, combine, 239), 239)
        self.assertEqual(reward, dict(stuff={'rareCertificateForFreeXP': 1}))
        self.assertEqual((update['inventory'][14][358], update['inventory'][14][359]), (None, 1))
        self.assertEqual(endpoint.open_container(client, 149, combine, 239), receipt)
        self.assertEqual(self.events[-1][0], 'certificate_combined')
        for ident, req in ((239, combine[:2]+use[2:]), (240, use[:2]+combine[2:]), (240, use+b'x'),
                           (240, use.replace(b'use', b'bad'))):
            response = endpoint.open_container(client, 149, req, ident)
            self.assertEqual(struct.unpack_from('<Hh', response, 3), (ident, -1))
        self.assertEqual(self._progress()['revision'], revision+1)
        self.assertEqual(self.garage.snapshot(self.account_id)['free_xp'], before['free_xp'])
        update, reward, receipt = self._read_open(endpoint.open_container(client, 149, use, 240), 240)
        self.assertEqual(reward, dict(freeXP=2300))
        self.assertEqual(endpoint.open_container(client, 149, use, 240), receipt)
        self.assertEqual(self.events[-1][0], 'certificate_used')
        self.assertEqual(update['stats']['freeXP'], before['free_xp']+2300)
        self.assertIsNone(update['inventory'][14][359])
        self.assertEqual(self._progress()['revision'], revision+2)
        state = self.garage.snapshot(self.account_id)
        self.assertEqual(state, dict(before, xp_certificates={}, free_xp=before['free_xp']+2300))

    def test_126_fusion_uses_all_complete_groups_once_and_preserves_leftovers(self):
        self.garage.grant_bundle(self.account_id, lambda _: GarageReward(xp_certificates={'common': 29, 'rare': 5}))
        endpoint, client = self._client()
        req = b'\xef\x00~\x00\x00\x02\x1acommonCertificateForFreeXP\x07combine'
        revision = self._progress()['revision']
        update, reward, receipt = self._read_open(endpoint.open_container(client, 149, req, 239), 239)
        self.assertEqual((update['inventory'][14][358], update['inventory'][14][359]), (9, 7))
        self.assertEqual(reward, dict(stuff={'rareCertificateForFreeXP': 2}))
        self.assertEqual(endpoint.open_container(client, 149, req, 239), receipt)
        self.assertEqual(self.garage.xp_certificates(self.account_id), {'common': 9, 'rare': 7})
        self.assertEqual(self._progress()['revision'], revision+1)

    def test_certificate_grades_boundaries_isolation_and_failed_open_restore_inventory(self):
        garage = self.garage
        account = self.account_id
        other = self.accounts.store.authenticate('second@example.test', 'password', autocreate=True)
        garage.grant_bundle(account, lambda _: GarageReward(xp_certificates={'common': 1000}))
        self.assertEqual(garage.xp_certificates(other.id), {})
        for grade, number, upgrade in (('common', 100, 'rare'), ('rare', 10, 'unique'), ('unique', 1, 'legendary')):
            _, issued = garage.use_certificate(account, grade, combine=True)
            self.assertEqual(issued, number)
            self.assertEqual(garage.xp_certificates(account), {upgrade: number})
        with self.assertRaises(ValueError):
            garage.use_certificate(account, 'legendary', combine=True)
        start = garage.snapshot(account)['free_xp']
        state, issued = garage.use_certificate(account, 'legendary')
        self.assertEqual((state['free_xp'], issued), (start+350_000, 1))
        garage.grant_bundle(account, lambda _: GarageReward(xp_certificates={'common': MAX_INT}, free_xp=MAX_INT))
        self.assertEqual(self.buy(3001)[0], 202)
        before, revision = garage.snapshot(account), self._progress()['revision']
        with self.assertRaisesRegex(ValueError, 'limit'):
            garage.use_certificate(account, 'common')
        rng = Mock()
        rng.random.return_value = .99
        with self.assertRaisesRegex(ValueError, 'count'):
            self.progression.roll_container(account, 'mystic_1', rng=rng)
        self.assertEqual(garage.snapshot(account), before)
        self.assertEqual(self._progress()['revision'], revision)

    def test_batch_returns_localized_sections_and_products(self):
        status_ru, ru = market_response(
            self.accounts, 'GET', '/market/api/v1/batch/', b'', self.auth_headers,
            query={'lang': ['ru']}, base=self.base,
        )
        self.assertEqual(status_ru, 200)
        cats_ru = {c['id']: c for c in ru['data']['categories']}
        self.assertIn(1001, cats_ru)
        self.assertIn(1002, cats_ru)
        self.assertIn('Быстрый старт', cats_ru[1001]['name'])
        self.assertEqual([c['id'] for c in cats_ru[1001]['children']], [2001, 2002, 2003])
        containers = [3003, 3004, 3006, 3007, 3005]
        sliders = [1101, 1103, 1104, 1106, 1107, 1105]
        self.assertEqual(cats_ru[1002]['children'], [dict(type='category', id=i) for i in sliders])
        self.assertTrue(all(cats_ru[i]['type'] == 'slider' for i in sliders))
        self.assertEqual([cats_ru[i]['children'][0]['id'] for i in sliders], [3001, *containers])
        offers = [3001, 3105, 3110, 3120, 3125, 3135]
        self.assertEqual([c['id'] for c in cats_ru[1101]['children']], offers)
        product_ids = [child['id'] for i in [1001, 1003, *sliders] for child in cats_ru[i]['children']]
        self.assertEqual(len(product_ids), 47)
        self.assertEqual([c['id'] for c in cats_ru[1003]['children']], [2101, 2102, 2103])
        self.assertEqual(len(set(product_ids)), len(product_ids))
        self.assertCountEqual([p['id'] for p in ru['data']['products']], product_ids)
        prices = {p['id']: p['stuff']['deduct']['gold']['amount'] for p in ru['data']['products']}
        self.assertEqual([prices[sku] for sku in containers], [1500, 3000, 500, 25_000, 1000])
        self.assertEqual([prices[sku] for sku in offers], [500, 1500, 3500, 7500, 10000, 17500])
        self.assertIn('ru', ru['data']['products'][0]['localizations'])
        self.assertIn('name', ru['data']['products'][0]['localizations']['ru'])
        self.assertIsInstance(cats_ru[1001]['rules'], dict)
        self.assertIsInstance(ru['data']['products'][0]['rules'], dict)
        self.assertIsInstance(ru['data']['products'][0]['stuff']['deduct'], dict)
        self.assertIsInstance(ru['data']['products'][0]['stuff']['add'], dict)

        en = build_batch_payload('en')
        cats_en = {c['id']: c for c in en['data']['categories']}
        self.assertIn('Quick Start', cats_en[1001]['name'])
        self.assertEqual({p['id'] for p in en['data']['products']},
                         set(product_ids))

    def test_native_shop_configuration_art_and_currency_schema(self):
        chests = synchronized_catalog(300)['stuffDiff']
        self.assertEqual(chests, synchronized_catalog(312))
        self.assertEqual({row['dailyBonusChestSlot'] for row, _ in chests.values()}, {0, 1, 2})
        self.assertTrue(all(not row['visibleInShop'] for row, _ in chests.values()))
        _, response = self.api('batch/')
        urls = []
        for section in response['data']['categories']:
            self.assertEqual(section['localizations']['ru']['name'], section['name'])
            if section['type'] == 'section':
                urls.append(section['assets']['icon'])
        for item in response['data']['products']:
            content = item['assets']['content']
            if item['id'] < 3000:
                self.assertTrue(content.startswith('~res:/Gfx/'))
            elif 'no_art' in item['attributes']:
                self.assertEqual(content, '')
                urls.append(storage_catalog(self.accounts.origin, self.root, self.catalog)[10288][0]['iconUrl'])
            else:
                base, = (p for p in response['data']['products']
                         if 3001 <= p['id'] <= 3007 and p['stuff']['add'].keys() == item['stuff']['add'].keys())
                self.assertTrue(content.endswith(f"/{base['id']}-icon.png"))
                self.assertEqual(item['assets'], base['assets'])
                urls.append(content)
            urls.extend(item['assets'][key] for key in ('Card 1x', 'background'))
            self.assertGreater(item['stuff']['deduct']['gold']['amount'], 0)
            for operation, bundle in item['stuff'].items():
                for key, entry in bundle.items():
                    kind = 'stuff' if operation == 'add' and item['id'] >= 3000 else 'currency'
                    self.assertEqual((entry['type'], entry['name']), (kind, key))
        self.assertEqual(len(set(urls)), 33)
        for url in set(urls):
            self.assertTrue(url.startswith(self.accounts.origin + '/market/art/'))
            status, data = market_response(self.accounts, 'GET', urlsplit(url).path, b'', {})
            self.assertEqual(status, 200)
            self.assertTrue(data.startswith(b'\x89PNG\r\n\x1a\n'))
            self.assertEqual(data[-8:-4], b'IEND')
            if url.endswith('-icon.png'):
                width, height, depth, kind = struct.unpack_from('>IIBB', data, 16)
                self.assertIn(width, (384, 512))
                self.assertEqual((height, depth, kind), (width, 8, 6))  # RGBA
                self.assertEqual(market_response(self.accounts, 'HEAD', urlsplit(url).path, b'', {}),
                                 (200, data))
        path = urlsplit(urls[0]).path.replace('1001.png', '2001-icon.png')
        self.assertEqual(market_response(self.accounts, 'GET', path, b'', {})[0], 404)

    def test_tank_certificate_pack_is_optional_and_its_url_tracks_content(self):
        from PIL import Image
        folder = self.root / 'Data/SolbreakerShop'
        folder.mkdir(parents=True)

        def image(ident):
            return storage_catalog(self.accounts.origin, self.root, self.catalog)[ident][0]

        def fetch(path):
            return market_response(self.accounts, 'GET', path, b'', {}, base=self.base)

        for item in TANK_CERTIFICATES.values():
            override = folder / f'{item.id}.png'
            self.assertEqual(image(item.id)['icon'], 'TankCertificate_1')
            Image.new('RGBA', (96, 116), 'orange').save(override)
            row = image(item.id)
            self.assertNotIn('icon', row)
            self.assertEqual(row['iconUrl'], row['iconUrlGfx2'])
            url = urlsplit(row['iconUrl'])
            self.assertEqual(url.hostname, '127.0.0.1')
            self.assertEqual(fetch(url.path), (200, override.read_bytes()))
            self.assertEqual(fetch(url.path.replace(str(item.id), '50000', 1))[0], 404)
            Image.new('RGBA', (96, 116), 'blue').save(override)
            self.assertNotEqual(row['iconUrl'], image(item.id)['iconUrl'])
            self.assertEqual(fetch(url.path)[0], 404)
            override.write_bytes(b'bad image')
            self.assertEqual(image(item.id)['icon'], 'TankCertificate_1')
            override.unlink()

    def test_local_art_is_opt_in_pinned_and_cannot_traverse_or_shadow_a_pack(self):
        from hashlib import sha256
        from PIL import Image
        from solbreaker.market_art import override_icon
        lab = self.root / 'offline'
        cache = self.root / 'image_cache'
        game = lab / 'client'
        self.base.game = game
        cache.mkdir()
        (lab / 'private').mkdir(parents=True)
        index = lab / 'private/market-art.json'
        art = cache / '1234.png'
        Image.new('RGBA', (120, 110), 'aqua').save(art)
        self.assertIsNone(override_icon(game, 10341))
        entry = {'file': art.name, 'sha256': sha256(art.read_bytes()).hexdigest()}
        manifest = {'directory': str(cache), 'icons': {'10341': entry}}
        index.write_text(json.dumps(manifest))
        self.assertEqual(override_icon(game, 10341), art.read_bytes())
        row = storage_catalog(self.accounts.origin, game, self.catalog)[10341][0]
        self.assertNotIn(str(cache), str(row))
        path = urlsplit(row['iconUrl']).path
        self.assertEqual(market_response(self.accounts, 'GET', path, b'', {}, base=self.base), (200, art.read_bytes()))
        folder = game / 'Data/SolbreakerShop'
        folder.mkdir(parents=True)
        Image.new('RGBA', (30, 30), 'yellow').save(folder/'10341.png')
        self.assertEqual(override_icon(game, 10341), (folder/'10341.png').read_bytes())
        (folder/'10341.png').unlink()
        entry['file'] = '../image_cache/' + art.name
        index.write_text(json.dumps(manifest))
        self.assertIsNone(override_icon(game, 10341))
        entry['file'] = art.name
        index.write_text(json.dumps(manifest))
        Image.new('RGBA', (120, 110), 'blue').save(art)
        self.assertIsNone(override_icon(game, 10341))
        self.assertEqual(market_response(self.accounts, 'GET', path, b'', {}, base=self.base)[0], 404)
        for payload in ('{}', '[null]', 'invalid', ' ' * 32769):
            index.write_text(payload)
            self.assertIsNone(override_icon(game, 10341))

    def test_black_box_storage_art_and_shop_art_can_be_installed_separately(self):
        from solbreaker.market_art import container_icon, override_icon
        folder = self.root / 'Data/SolbreakerShop'
        folder.mkdir(parents=True)
        first = folder / '10292.png'
        sku = folder / '3006.png'
        first.write_bytes(container_icon(3006))
        self.assertEqual(override_icon(self.root, 3006), first.read_bytes())
        sku.write_bytes(container_icon(3001))
        self.assertEqual(override_icon(self.root, 3006), sku.read_bytes())
        self.assertEqual(override_icon(self.root, 10292), first.read_bytes())
        sku.unlink()
        self.assertEqual(override_icon(self.root, 3006), first.read_bytes())

    def test_black_certificate_and_charm_have_distinct_pinned_local_icons(self):
        from hashlib import sha256
        from solbreaker.market_art import container_icon
        game = self.root / 'client'
        self.base.game = game
        cache = self.root / 'image_cache'
        cache.mkdir()
        icons = {}
        for ident, sku in ((6643, 3001), (6644, 3006)):
            image = cache / f'{ident}.png'
            image.write_bytes(container_icon(sku))
            icons[str(ident)] = dict(file=image.name, sha256=sha256(image.read_bytes()).hexdigest())
        index = self.root / 'private/market-art.json'
        index.write_text(json.dumps(dict(directory=str(cache), icons=icons)))
        catalog = storage_catalog(self.accounts.origin, game, self.catalog)

        def asset(ident):
            path = urlsplit(catalog[ident][0]['iconUrl']).path
            return market_response(self.accounts, 'GET', path, b'', {}, base=self.base)

        self.assertEqual(CHARMS[black.TRACK].id, 6643)
        self.assertEqual(TANK_CERTIFICATES[black.CERTIFICATE].id, 6644)
        self.assertEqual(asset(6643), (200, container_icon(3001)))
        self.assertEqual(asset(6644), (200, container_icon(3006)))
        (cache / '6644.png').write_bytes(container_icon(3001))
        self.assertEqual(asset(6644)[0], 404)
        self.assertEqual(asset(6643), (200, container_icon(3001)))

    def test_existing_certificate_pack_remains_usable_after_v5_upgrade(self):
        from solbreaker.market_art import container_icon, override_icon
        folder = self.root / 'Data/SolbreakerShop'
        folder.mkdir(parents=True)
        (folder/'6613.png').write_bytes(container_icon(3001))
        self.assertEqual(override_icon(self.root, 10342), container_icon(3001))
        self.assertIsNone(override_icon(self.root, 10341))
        (folder/'10342.png').write_bytes(container_icon(3008))
        self.assertEqual(override_icon(self.root, 10342), container_icon(3008))

    def test_single_offline_pack_supplies_shop_storage_and_daily_images(self):
        from PIL import Image
        from solbreaker.containers import REWARD_ART
        from solbreaker.market import daily_card_urls
        from solbreaker.market_art import _override_png, override_icon
        from solbreaker.packs import build_pack, install_pack

        game = self.root / 'client'
        (game / 'Data').mkdir(parents=True)
        self.progression.game = game
        ids = {*range(3001, 3010), 6613, *black.STUFF_IDS, *DAILY_IDS, *(9000+n for n in DAILY_IDS),
               *REWARD_ART, *(v.id for v in CHARMS.values()), *(v.id for v in TANK_CERTIFICATES.values())}
        files = {}
        for ident in ids:
            buf = BytesIO()
            Image.new('RGBA', (16, 16), (ident & 255, ident >> 8, 92, 255)).save(buf, 'PNG')
            files[f'Data/SolbreakerShop/{ident}.png'] = buf.getvalue()
        pack = build_pack(self.root / 'shop.sbpack', pack_id='shop', name='Shop', files=files)
        install_pack(self.root, pack)
        self.assertFalse((self.root / 'private/market-art.json').exists())
        with patch('solbreaker.market_art._local_cache_icon', side_effect=AssertionError):
            for ident in ids:
                self.assertEqual(override_icon(game, ident), files[f'Data/SolbreakerShop/{ident}.png'])
            misses = _override_png.cache_info().misses
            origin = self.accounts.origin
            catalog = storage_catalog(origin, game, self.catalog)
            urls = {row['iconUrl'] for row, _ in catalog.values() if 'iconUrl' in row}
            urls.update(daily_card_urls(origin, game).values())
            actual = set()
            for url in urls:
                self.assertTrue(url.startswith(origin + '/market/art/'))
                status, image = market_response(self.accounts, 'GET', urlsplit(url).path, b'', {}, base=self.base)
                self.assertEqual(status, 200)
                actual.add(image)
            # SKU 3006 takes precedence over 10292, and 10342 over legacy 6613.
            expected = {files[f'Data/SolbreakerShop/{i}.png'] for i in ids - {10292, 6613}}
            self.assertEqual(actual, expected)
            self.assertEqual(_override_png.cache_info().misses, misses)
        for product in self.api('batch/')[1]['data']['products']:
            if product['id'] >= 3000 and product['assets']['content']:
                self.assertIn(product['assets']['content'], urls)

    def test_sbpack_icons_png_webp_replacement_and_uninstall(self):
        from PIL import Image
        from solbreaker.packs import build_pack, install_pack, uninstall_pack

        client = self.root / 'client'
        (client / 'Data').mkdir(parents=True)
        self.progression.game = client

        def content(sku):
            rows = self.api('batch/')[1]['data']['products']
            return next(p['assets']['content'] for p in rows if p['id'] == sku)

        def fetch(url):
            status, data = market_response(self.accounts, 'GET', urlsplit(url).path, b'', {}, base=self.base)
            self.assertEqual(status, 200)
            return data

        def image(fmt, color):
            output = BytesIO()
            Image.new('RGBA', (48, 48), color).save(output, fmt, lossless=True)
            return output.getvalue()

        original = content(3006)
        original_data = fetch(original)
        native = content(2002)
        self.assertTrue(native.startswith('~res:'))
        webp = image('WEBP', (20, 90, 240, 160))
        png = image('PNG', (211, 71, 23, 240))
        pack = build_pack(self.root / 'art.sbpack', pack_id='market-test', name='Art test', files={
            'Data/SolbreakerShop/3006.webp': webp, 'Data/SolbreakerShop/2002.png': png})
        install_pack(self.root, pack)
        replacement = content(3006)
        self.assertNotEqual(original, replacement)
        self.assertEqual(fetch(content(2002)), png)
        with Image.open(BytesIO(fetch(replacement))) as actual:
            self.assertEqual((actual.format, actual.getpixel((1, 1))), ('PNG', (20, 90, 240, 160)))

        # Same server process, same SKU, multiple files. A bad PNG must not mask WebP.
        override = client / 'Data/SolbreakerShop/3006.png'
        override.write_bytes(png)
        self.assertNotEqual(content(3006), replacement)
        self.assertEqual(fetch(content(3006)), png)
        override.write_bytes(png[:-12])  # missing IEND after valid pixels
        self.assertEqual(content(3006), replacement)
        override.write_bytes(b'broken')
        self.assertEqual(content(3006), replacement)
        override.unlink()
        uninstall_pack(self.root, 'market-test')
        self.assertEqual(content(2002), native)
        self.assertEqual(content(3006), original)
        self.assertEqual(fetch(replacement), original_data)

    def test_legacy_runtime_without_pillow_keeps_native_and_embedded_icons(self):
        from solbreaker.market_art import container_icon
        icons = self.root / 'Data/SolbreakerShop'
        icons.mkdir(parents=True)
        for sku in (2002, 3006):
            (icons / f'{sku}.png').write_bytes(container_icon(3004))
        with patch.dict('sys.modules', {'PIL': None}):
            status, data = self.api('batch/')
            self.assertEqual(status, 200)
            urls = {p['id']: p['assets']['content'] for p in data['data']['products']}
            self.assertTrue(urls[2002].startswith('~res:'))
            self.assertTrue(urls[3006].endswith('/3006-icon.png'))
            path = urlsplit(urls[3006]).path
            self.assertEqual(market_response(self.accounts, 'GET', path, b'', {}, base=self.base),
                             (200, container_icon(3006)))

    def test_malformed_and_oversized_icon_files_keep_builtin_art(self):
        icons = self.root / 'Data/SolbreakerShop'
        icons.mkdir(parents=True)
        path = urlsplit(storage_catalog(self.accounts.origin, self.root, self.catalog)[10288][0]['iconUrl']).path
        before = market_response(self.accounts, 'GET', path, b'', {}, base=self.base)
        (icons / '3001.webp').write_bytes(b'RIFF-invalid')
        (icons / '3001.png').write_bytes(b'\x89PNG\r\n\x1a\n')
        self.assertEqual(market_response(self.accounts, 'GET', path, b'', {}, base=self.base), before)
        with (icons / '3001.png').open('wb') as stream:
            stream.truncate((4 << 20) + 1)
        self.assertEqual(market_response(self.accounts, 'GET', path, b'', {}, base=self.base), before)

    def _progress(self):
        return self.accounts.store.get(self.account_id).progress

    def test_grant_resources_and_order_polling_and_notifications(self):
        before_snap = self.garage.snapshot(self.account_id)
        before_prog = dict(self._progress())
        status, body = market_response(
            self.accounts, 'POST', '/market/api/v1/purchases/',
            json.dumps({'market_product_id': 2002}).encode(),
            self.auth_headers, query={'lang': ['ru']}, base=self.base,
        )
        self.assertEqual(status, 202)
        order = body['data']
        self.assertEqual(order['status'], 'COMPLETED')
        self.assertEqual(order['market_product_id'], 2002)

        after_snap = self.garage.snapshot(self.account_id)
        after_prog = self._progress()
        self.assertEqual(after_prog['gold'], before_prog['gold'] - 1 + 100_000)
        self.assertEqual(after_prog['credits'], before_prog['credits'] + 50_000_000)
        self.assertEqual(after_prog['revision'], before_prog['revision'] + 1)
        self.assertEqual(after_snap['free_xp'], before_snap['free_xp'] + 5_000_000)
        self.assertEqual(self.push_calls[-1][1]['full'], False)
        self.assertEqual(self.push_calls[-1][1]['order_id'], order['order_id'])
        self.assertEqual(self.push_calls[-1][1]['reward'],
                         dict(gold=100_000, credits=50_000_000, freeXP=5_000_000))

        # Order status polling
        poll_status, poll_body = market_response(
            self.accounts, 'GET', f"/market/api/v1/purchases/{order['id']}/",
            b'', self.auth_headers, base=self.base,
        )
        self.assertEqual(poll_status, 200)
        self.assertEqual(poll_body['data']['id'], order['id'])

        # Notifications appear and confirm removes them
        n_status, n_body = market_response(
            self.accounts, 'GET', '/market/api/v1/notifications/',
            b'', self.auth_headers, base=self.base,
        )
        self.assertEqual(n_status, 200)
        self.assertTrue(any(n['id'] == order['id'] for n in n_body['data']['notifications']))

        c_status, _ = market_response(
            self.accounts, 'POST', '/market/api/v1/notifications/confirm/',
            json.dumps({'notification_ids': [order['id']]}).encode(),
            self.auth_headers, base=self.base,
        )
        self.assertEqual(c_status, 200)
        _, n_body2 = market_response(
            self.accounts, 'GET', '/market/api/v1/notifications/',
            b'', self.auth_headers, base=self.base,
        )
        self.assertFalse(any(n['id'] == order['id'] for n in n_body2['data']['notifications']))

    def test_order_and_notification_ownership_and_explicit_confirmation(self):
        first = self.buy('2002')[1]['data']['order_id']
        second = self.buy(2002)[1]['data']['order_id']
        self.assertGreater(second, first)
        other = self.accounts.store.authenticate('other@example.test', 'password', autocreate=True)
        token = self.accounts.issue(self.accounts.market, other.id)
        headers = {'authorization': 'Bearer ' + token}
        self.assertEqual(self.api(f'purchases/{first}/', headers=headers)[0], 404)
        self.assertFalse(self.api('batch/', headers=headers)[1]['data']['notifications'])
        self.api('notifications/complete/', {'notification_ids': [first]}, headers=headers)
        for payload in ({}, [], {'notification_ids': 'all'}, {'notification_ids': [first, True]}):
            self.assertEqual(self.api('notifications/complete/', payload)[0], 400)
        self.assertEqual([n['id'] for n in self.api('batch/')[1]['data']['notifications']], [first, second])
        self.assertEqual(self.api('notifications/complete/', {'notification_ids': [str(first)]})[0], 200)
        self.assertEqual([n['id'] for n in self.api('notifications/')[1]['data']['notifications']], [second])
        self.assertEqual(self.api(f'purchases/{first}/')[1]['data']['status'], 'COMPLETED')

    def test_reset_to_starter_mode_persists_and_unlock_all_restores_catalog(self):
        self.assertEqual(len(self.garage.snapshot(self.account_id)['vehicles']), len(self.catalog))
        self.assertFalse(self.garage.is_starter_mode(self.account_id))
        original = self.garage.snapshot(self.account_id)['vehicles']
        starter_id = next(v['id'] for v in original if v['type_cd'] == self.catalog[0]['type_cd'])
        self.garage.select_vehicle(self.account_id, original[-1]['id'])

        status, _ = market_response(
            self.accounts, 'POST', '/market/api/v1/purchases/',
            json.dumps({'market_product_id': 2003}).encode(),
            self.auth_headers, query={'lang': ['ru']}, base=self.base,
        )
        self.assertEqual(status, 202)
        self.assertTrue(self.garage.is_starter_mode(self.account_id))
        snap = self.garage.snapshot(self.account_id)
        self.assertEqual(len(snap['vehicles']), 1)
        self.assertEqual(snap['vehicles'][0]['type_cd'], self.catalog[0]['type_cd'])
        self.assertEqual(snap['selected_id'], starter_id)
        import time
        prog = self._progress()
        self.assertEqual(prog['gold'], 500)
        self.assertEqual(prog['credits'], 50_000)
        self.assertGreater(prog.get('premium_expiry', 0), int(time.time()) + 80_000)
        push = self.push_calls[-1][1]
        self.assertEqual(set(push['removed']), {v['id'] for v in original} - {starter_id})
        with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
            delta = account_vehicle_delta(prog['revision'] - 1, self.root, prog, snap,
                                          vehicle_ids=(starter_id,), include_unlocks=True,
                                          removed=push['removed'], removed_types=push['removed_types'])
        self.assertIsInstance(delta['inventory'][1]['serialized'][starter_id], bytes)
        for vehicle_id in push['removed']:
            self.assertIsNone(delta['inventory'][1]['serialized'][vehicle_id])
        for cd in push['removed_types']:
            self.assertEqual(delta['stats']['optDeviceSlots'][cd], {})
            self.assertEqual(delta['stats']['vehTypeXP'][cd], 0)

        # Buying 1 day of Premium Account (2101) stacks +86400s for 250 gold.
        before_prem = prog['premium_expiry']
        prem_status, _ = self.buy(2101)
        self.assertEqual(prem_status, 202)
        self.assertEqual(self._progress()['gold'], 250)
        self.assertEqual(self._progress()['premium_expiry'], before_prem + 86_400)

        # Top-up offer 2002 is hidden from the shop and rejected while in starter_mode.
        b_status, b_payload = market_response(
            self.accounts, 'GET', '/market/api/v1/batch/', b'',
            self.auth_headers, query={'lang': ['ru']}, base=self.base,
        )
        self.assertEqual(b_status, 200)
        sec1001 = next(c for c in b_payload['data']['categories'] if c['id'] == 1001)
        self.assertEqual([c['id'] for c in sec1001['children']], [2001, 2003])
        self.assertNotIn(2002, {p['id'] for p in b_payload['data']['products']})
        topup_status, _ = self.buy(2002)
        self.assertEqual(topup_status, 400)

        # Re-login step must NOT auto-provision all vehicles while in starter_mode
        self.progression._provisioned_accounts.discard(self.account_id)
        self.progression.default_definition = None
        self.progression.store.inventory = Mock(return_value=self.catalog[0]['inventory'])
        self.progression._normalize_ammunition = lambda aid, _sel: self.garage.snapshot(aid)
        steps = self.progression.prepare(self.account_id)
        self.assertEqual(len(steps['vehicles']), 1)

        # Purchase Unlock All restores full catalog and disables starter_mode
        status2, _ = market_response(
            self.accounts, 'POST', '/market/api/v1/purchases/',
            json.dumps({'market_product_id': 2001}).encode(),
            self.auth_headers, query={'lang': ['en']}, base=self.base,
        )
        self.assertEqual(status2, 202)
        self.assertFalse(self.garage.is_starter_mode(self.account_id))
        self.assertEqual(len(self.garage.snapshot(self.account_id)['vehicles']), len(self.catalog))
        self.assertEqual(self.events[-1][1]['vehicles'], len(self.catalog) - 1)
        self.assertEqual(self._progress()['gold'], 249)

        # Top-up offer 2002 reappears after leaving starter_mode.
        b_status2, b_payload2 = market_response(
            self.accounts, 'GET', '/market/api/v1/batch/', b'',
            self.auth_headers, query={'lang': ['ru']}, base=self.base,
        )
        self.assertEqual(b_status2, 200)
        sec1001_after = next(c for c in b_payload2['data']['categories'] if c['id'] == 1001)
        self.assertEqual([c['id'] for c in sec1001_after['children']], [2001, 2002, 2003])

    def _buy_roll(self, sku, *draws, last=False):
        status, body = self.buy(sku)
        self.assertEqual(status, 202, body)
        self.assertEqual(body['data']['status'], 'COMPLETED')
        (name, count), = self.push_calls[-1][1]['reward']['stuff'].items()
        self.assertEqual(count, 1)
        return self._roll(CHEST_KINDS[name], *draws, last=last)

    def _open_existing(self, kind, *draws):
        # Higher boxes may remain from previous versions but cannot be purchased.
        self.garage.store_container(self.account_id, kind, price_gold=0)
        return self._roll(kind, *draws)

    def _roll(self, kind, *draws, last=False):
        rng = Mock()
        rng.random.side_effect = draws
        rng.choice.side_effect = lambda seq: seq[-1 if last else 0]
        drop = self.progression.roll_container(self.account_id, kind, rng=rng)
        self.assertEqual(rng.random.call_count, len(draws))
        reward = opening_reward(drop)
        if duplicates := reward.pop('compensations', None):
            for currency in ('gold', 'credits'):
                self.assertLessEqual(sum(prize.get(currency, 0) for prize in duplicates['vehicles'].values()),
                                     reward.get(currency, 0))
        return reward, drop['reward_text_ru']

    def test_pools_use_gold_marker_or_exact_collectible_tag_not_tier_or_name(self):
        vehicles = self.root / 'Data/XML/item_defs/vehicles'
        (vehicles / 'common').mkdir(parents=True)
        (vehicles / 'usa').mkdir()
        (vehicles / 'common/nations.xml.dvpl').write_bytes(
            pack_dvpl(b'<root><usa><id>2</id></usa></root>'))
        rows = [
            ('MS-1', 1, 'secret deprecated', '0'),
            ('Regular', 8, 'notcollectible', '1500000'),
            ('Gold', 8, 'heavyTank', '6800<gold/>'),
            ('Collector', 7, 'lightTank collectible', '100'),
            ('Veteran', 3, 'collectible', '0'),
            ('Both', 5, 'collectible', '100<gold/>'),
            ('OutOfRange', 11, 'collectible', '100<gold/>'),
        ]
        xml = ''.join(f'<{tag}><id>{i}</id><level>{tier}</level><tags>{tags}</tags>'
                      f'<price>{price}</price></{tag}>' for i, (tag, tier, tags, price) in enumerate(rows))
        (vehicles / 'usa/list.xml.dvpl').write_bytes(pack_dvpl(f'<root>{xml}</root>'.encode()))
        service = ProgressionService(self.accounts.store, self.root)
        service._catalog_entries = tuple(_fake_catalog_entry(tag, 2, i, tier)
                                         for i, (tag, tier, _, _) in enumerate(rows))
        catalog = service._catalog_with_meta()
        pools = _container_pools(catalog)
        self.assertEqual([e['key'] for e in pools['prem_coll_5_10']],
                         ['usa/Gold', 'usa/Collector', 'usa/Both'])
        self.assertEqual([e['key'] for e in pools['old_school_1_4']], ['usa/Veteran'])
        self.assertEqual(pools['prem_coll_7_10'], {7: [catalog[3]], 8: [catalog[2]], 9: [], 10: []})
        self.assertEqual(_container_pools([self.catalog[2]])['prem_coll_5_10'], [])

    def test_mystery_premium_stacks_on_active_time_and_restarts_after_expiry(self):
        now = 1_800_000_000
        with patch('solbreaker.garage.time.time', return_value=now):
            self.assertEqual(self._open_existing('mystic_2', .85, 0)[0]['premium'], DAY)
            self.assertEqual(self._progress()['premium_expiry'], now + DAY)
            self.assertEqual(self._open_existing('mystic_3', .85, 0)[0]['premium'], 7 * DAY)
            self.assertEqual(self._progress()['premium_expiry'], now + 8 * DAY)
        with patch('solbreaker.garage.time.time', return_value=now + 10 * DAY):
            self._open_existing('mystic_2', .85, 0)
            self.assertEqual(self._progress()['premium_expiry'], now + 11 * DAY)
        self.progression.reset_account(self.account_id)
        self.assertEqual(self._progress().get('premium_expiry', 0), 0)

    def test_mystic_each_threshold_stores_the_next_level_until_opened(self):
        self.progression.reset_account(self.account_id)
        for n in range(1, 15):
            reward, summary = self._open_existing('mystic_1', .2, 0)
            self.assertEqual(reward, {'gold': 100, 'stuff': {'prx_mystery_box_lvl2': 1,
                                                            'commonCertificateForFreeXP': 2}})
            self.assertIn(f'{n}/15', summary)
        for _ in range(9):
            self._open_existing('mystic_2', .2, 0)
        self.assertNotIn('prx_mystery_box_grand', self.garage.container_charms(self.account_id))
        for _ in range(9):
            self._open_existing('mystic_3', .4, 0)
        cards = {p['id']: p for p in self.api('batch/')[1]['data']['products']}
        tracks = self.garage.container_charms(self.account_id)
        for lang in ('ru', 'en'):
            for sku, _, _ in MYSTERY_OFFERS:
                self.assertIn('14/15', cards[sku]['localizations'][lang]['full_description'].splitlines()[0])
            for kind in ('mystic_2', 'mystic_3'):
                text = _localization(_PRODUCTS_BY_ACTION['container:' + kind], lang, tracks)
                self.assertIn('9/10', text['full_description'].splitlines()[0])
        before = self._progress().copy()
        calls = len(self.push_calls)
        reward, summary = self._open_existing('mystic_1', .2, 0)
        self.assertIn('Мистический контейнер II ×1 в Хранилище', summary)
        self.assertEqual(reward, dict(gold=100, stuff={'commonCertificateForFreeXP': 2,
                                                       'prx_mystery_box_lvl2': 1, 'mystery_Box_lvl2_2025': 1}))
        self.assertEqual(self.garage.containers(self.account_id), {'mystic_2': 1})
        self.assertEqual(self.garage.container_charms(self.account_id),
                         {'prx_mystery_box_lvl2': 0, 'prx_mystery_box_lvl3': 9, 'prx_mystery_box_grand': 9})
        self.assertEqual(self._progress()['revision'], before['revision'] + 2)
        for kind, child, draws in (('mystic_2', 'mystic_3', (.2, 0)), ('mystic_3', 'mystic_grand', (.14,))):
            reward, _ = self._roll(kind, *draws)
            self.assertEqual(reward['stuff'][CHESTS[child].name], 1)
            self.assertEqual(reward['stuff']['commonCertificateForFreeXP'], 2)
            self.assertEqual(len(self.garage.snapshot(self.account_id)['vehicles']), 1)
        self.assertEqual(self.garage.containers(self.account_id), {'mystery_certificate': 1, 'mystic_grand': 1})
        self.assertEqual(self.garage.container_charms(self.account_id),
                         {'prx_mystery_box_lvl2': 0, 'prx_mystery_box_lvl3': 0, 'prx_mystery_box_grand': 0})
        reward, _ = self._roll('mystic_grand', .3, 0)
        self.assertEqual(reward, dict(freeXP=100_000, vehicles={PROJEKT_CD: PROJEKT_CD},
                                      stuff={'Mystery_Box_token_Grand_2025': 1}))
        self.assertEqual(self.garage.containers(self.account_id), {'mystery_certificate': 1, 'grand_certificate': 1})
        self.assertEqual(len(self.garage.snapshot(self.account_id)['vehicles']), 2)
        self.assertEqual(self._progress()['gold'], before['gold'] + 200)
        self.assertEqual(self._progress()['revision'], before['revision'] + 5)
        self.assertEqual(len(self.push_calls), calls)

    def test_mystic_iii_preserves_legacy_counter_and_compensates_projekt_per_opening(self):
        with self.accounts.store.db as db:
            for track in ('prx_mystery_box_lvl3', 'prx_mystery_box_grand'):
                db.execute('INSERT INTO garage_container_charms VALUES (?,?,?)', (self.account_id, track, 9))
        before = self._progress().copy()
        reward, summary = self._open_existing('mystic_3', .15)
        self.assertEqual(reward, {'gold': 5000, 'stuff': {'prx_mystery_box_grand': 1,
                                                         'commonCertificateForFreeXP': 2,
                                                         'Mystery_Box_grand_2024': 1}})
        self.assertIn('10/10', summary)
        self.assertEqual(self._progress()['gold'], before['gold'] + 5000)
        self.assertEqual(self.garage.container_charms(self.account_id),
                         {'prx_mystery_box_lvl3': 9, 'prx_mystery_box_grand': 0})
        reward, _ = self._roll('mystic_grand', .29, .99999)
        self.assertEqual(reward, {'gold': 305_000, 'stuff': {'Mystery_Box_token_Grand_2025': 1}})
        self.assertEqual(self._progress()['gold'], before['gold'] + 310_000)

    def test_mystic_certificate_direct_tank_and_currency_boundaries_are_exclusive(self):
        for kind, track, cert, gold, xp, credits, maximum in (
                ('mystic_1', 'prx_mystery_box_lvl2', .05, .0505, .2505, .4005, (100_000, 500_000, 1_000_000)),
                ('mystic_2', 'prx_mystery_box_lvl3', .10, .105, .355, .605, (150_000, 750_000, 2_000_000)),
                ('mystic_3', 'prx_mystery_box_grand', .15, .20, .50, .70, (300_000, 1_000_000, 5_000_000))):
            with self.subTest(kind=kind):
                fixed = {track: 1, 'commonCertificateForFreeXP': 2}
                self.assertEqual(self._open_existing(kind, cert - .00001)[0],
                                 {'stuff': {**fixed, 'Mystery_Box_token_V5': 1}})
                self.assertEqual(self._open_existing(kind, cert)[0], dict(gold=5_000, stuff=fixed))
                self.assertEqual(self._open_existing(kind, gold - .00001)[0], dict(gold=5_000, stuff=fixed))
                for draw, key, amount in zip((gold, xp, credits), ('gold', 'freeXP', 'credits'), maximum):
                    self.assertEqual(self._open_existing(kind, draw, .99999)[0], {key: amount, 'stuff': fixed})

    def test_grand_box_guarantees_projekt_vii_to_x_certificate_and_one_extra(self):
        pools = _container_pools(self.catalog)
        self.assertEqual(pools['grand_certificate'], [(self.drops[t], 1) for t in (7, 8, 9, 10)])
        self.progression.reset_account(self.account_id)
        before = self._progress()['gold']
        token = {'Mystery_Box_token_Grand_2025': 1}
        self.assertEqual(self._open_existing('mystic_grand', .3, .3)[0],
                         dict(vehicles={PROJEKT_CD: PROJEKT_CD}, freeXP=100_000, stuff=token))
        self.assertEqual(self._progress()['gold'], before)
        self.assertEqual(self._open_existing('mystic_grand', 0, 0)[0], dict(gold=15_000, stuff=token))
        self.assertEqual(self._open_existing('mystic_grand', .2999, .99999)[0], dict(gold=305_000, stuff=token))
        self.assertEqual(self._open_existing('mystic_grand', .3, .99999)[0], dict(gold=5000, freeXP=1_000_000, stuff=token))
        self.assertEqual(self.garage.containers(self.account_id), {'grand_certificate': 4})
        self.assertEqual(len(self.garage.snapshot(self.account_id)['vehicles']), 2)
        self.assertFalse(self.garage.container_charms(self.account_id))
        for missing in ((self.drops[7], self.catalog[4]), (self.projekt, self.drops[5])):
            self.progression._catalog_with_meta = lambda: missing
            before = self._progress().copy()
            self.assertEqual(self.buy(3001)[1]['error'], 'reward_unavailable')
            self.assertEqual(self._progress(), before)

    def test_black_box_boundaries_award_closed_items_without_crossing_levels(self):
        for draw, child in ((0, 2), (.19999, 2), (.20, 3), (.24999, 3), (.25, None)):
            with self.subTest(draw=draw):
                self.progression.reset_account(self.account_id)
                before = self._progress().copy()
                prize, _ = self._buy_roll(3006, 0, .5, draw)
                stuff = {'rareStaticBoosterForGold': 3}
                stock = {}
                if child:
                    kind = black.KINDS[child]
                    stuff[BLACK_BOXES[kind].name] = 1
                    stock[kind] = 1
                self.assertEqual(prize, dict(gold=100, freeXP=755, stuff=stuff))
                self.assertEqual(self.garage.container_charms(self.account_id), {})
                self.assertEqual(self.garage.containers(self.account_id), stock)
                self.assertEqual(self._progress()['gold'], before['gold'] - 500 + 100)
                self.assertEqual(self._progress()['revision'], before['revision'] + 2)
        for draw, hit in ((.249999, True), (.25, False)):
            prize, _ = self._open_existing('black_box_9', 0, .46, draw, .99, .99)
            self.assertEqual(prize['stuff'].get('Chest_boss_10_2023', 0), int(hit))
            self.assertEqual(prize['stuff']['rareStaticBoosterForGold'], 19)
            self.assertEqual(prize['gold'], 3000)
        self.assertEqual(self.garage.containers(self.account_id), {'black_box_10': 1})
        prize, _ = self._roll('black_box_10')
        self.assertEqual(prize, dict(gold=250_000, freeXP=500_000, stuff={
            'chest_boss_certificate': 1, 'avatar_chest_boss_legendary_anim': 1, 'profile_skin_chest_boss': 1}))
        self.assertEqual(self.garage.containers(self.account_id), {'black_certificate': 1})
        self.assertEqual(len(self.garage.snapshot(self.account_id)['vehicles']), 1)
        prize, _ = self._roll('black_certificate', .5)
        self.assertEqual(prize, {'vehicles': {2945: 2945}})
        prize, _ = self._open_existing('black_certificate', .5)
        self.assertEqual(prize, {'credits': 1_500_000})

    def test_black_box_each_level_rolls_its_own_amount(self):
        for draw, gold in ((0, 100), (.49999, 100), (.5, 200), (.7, 300), (.85, 400), (.95, 500)):
            reward, _ = self._buy_roll(3006, draw, .1, .25)
            self.assertEqual(reward, dict(gold=gold, freeXP=755, stuff={'rareStaticBoosterForGold': 2}))
        self.garage.store_container(self.account_id, 'black_box', price_gold=0)
        for level, (gold, xp, boosters) in enumerate(((500, 1000, 3), (600, 2000, 4), (900, 3000, 5),
                (1500, 4000, 8), (2000, 5000, 10), (2500, 7000, 12), (3500, 10_000, 14),
                (5000, 15_000, 20), (10_000, 25_000, 30)), 1):
            extra = int(level >= 5) + int(level >= 7)
            prize, _ = self._roll(black.KINDS[level], .99999, .99999, .19, *([.99]*extra), last=True)
            self.assertEqual((prize['gold'], prize['freeXP']), (gold, xp))
            self.assertEqual(prize['stuff']['rareStaticBoosterForGold'], boosters)
            self.assertEqual(self.garage.containers(self.account_id), {black.KINDS[level+1]: 1})
        self.assertEqual(self.garage.container_charms(self.account_id), {black.TRACK: 7})

    def test_black_boxes_share_33_charms_and_can_award_both_items_at_once(self):
        with self.accounts.store.db as db:
            db.execute('INSERT INTO garage_container_charms VALUES (?,?,?)', (self.account_id, black.TRACK, 31))
        self._open_existing('black_box_3', 0, 0, .20)
        self.assertEqual(self.garage.container_charms(self.account_id), {black.TRACK: 32})
        reward, _ = self._roll('black_box_5', 0, 0, .20, .009)
        self.assertEqual(reward['stuff'], {'rareStaticBoosterForGold': 5, 'avatar_chest_boss_legendary_anim': 1,
                                           'Chest_boss_07_2023': 1, 'chest_boss_certificate': 1, black.TRACK: 1})
        self.assertEqual(self.garage.container_charms(self.account_id), {black.TRACK: 0})
        self.assertEqual(self.garage.containers(self.account_id), {'black_certificate': 1, 'black_box_7': 1})
        self.assertEqual(self._roll('black_box_7', 0, 0, .25, .03, .009)[0]['stuff'],
                         {'rareStaticBoosterForGold': 7, black.TRACK: 1, 'profile_skin_chest_boss': 1})
        self.assertEqual(self.garage.container_charms(self.account_id), {black.TRACK: 1})

    def test_earned_box_overflow_preserves_parent_charms_and_all_other_rewards(self):
        self.garage.store_container(self.account_id, 'mystic_2', price_gold=0, quantity=MAX_INT)
        self.garage.store_container(self.account_id, 'mystic_1', price_gold=0)
        with self.accounts.store.db as db:
            db.execute('INSERT INTO garage_container_charms VALUES (?,?,?)',
                       (self.account_id, 'prx_mystery_box_lvl2', 14))
        before, progress = self.garage.snapshot(self.account_id), self._progress()
        with self.assertRaisesRegex(ValueError, 'count'):
            self._roll('mystic_1', .2, .5)
        self.assertEqual(self.garage.snapshot(self.account_id), before)
        self.assertEqual(self._progress(), progress)
        with self.assertRaisesRegex(ValueError, 'Unknown reward box'):
            self.garage.grant_bundle(self.account_id, lambda _: GarageReward(boxes={'invented_box': 2}))
        self.assertEqual(self._progress(), progress)

    def test_earned_black_box_ids_have_art_and_never_appear_as_products(self):
        from PIL import Image
        catalog = storage_catalog(self.accounts.origin, self.root, self.catalog)
        before = self._progress()
        for level in range(2, 11):
            kind = black.KINDS[level]
            item = BLACK_BOXES[kind]
            self.assertEqual(self.buy(item.id), (404, {'error': 'product_not_found'}))
            with self.assertRaisesRegex(ValueError, 'Unknown container'):
                self.progression.buy_container(self.account_id, kind, price_gold=0)
            info, props = catalog[item.id]
            self.assertEqual(info['name'], item.name)
            self.assertTrue(info['visibleInStorage'])
            self.assertEqual(props['chest.isAutoOpen'], 'false')
            path = urlsplit(info['iconUrl']).path
            status, data = market_response(self.accounts, 'GET', path, b'', {})
            self.assertEqual(status, 200)
            with Image.open(BytesIO(data)) as image:
                self.assertEqual((image.mode, image.size), ('RGBA', (384, 384)))
                image.verify()
        preview = catalog[6664][1]['chest.dropContents']['general']['stuff']
        self.assertAlmostEqual(preview['rareStaticBoosterForGold'][19], 2/22)
        self.assertEqual(preview['Chest_boss_10_2023'], {1: .25})
        self.assertEqual(self._progress(), before)

    def test_collect_all_gives_credits_xp_and_a_tank_for_ten_misses_without_gold(self):
        self.progression.reset_account(self.account_id)
        before = self._progress()['gold']
        for count in range(1, 10):
            reward, summary = self._buy_roll(3003, .05, .98999)
            self.assertEqual(reward, dict(credits=62_000, freeXP=20_000,
                                          stuff={'proxy_progress_all_prem_tanks_chest_v4': 1}))
            self.assertIn(f'{count}/10', summary)
            self.assertEqual(self._progress()['gold'], before-1500*count)
        self.progression.garage = GarageStore(self.accounts.store)
        products = {p['id']: p for p in self.api('batch/')[1]['data']['products']}
        self.assertEqual(list(products[3003]['stuff']['add']), [CHESTS['collect_all'].name])
        for lang in ('ru', 'en'):
            self.assertIn('9/10', products[3003]['localizations'][lang]['full_description'])
        # A natural drop (including a duplicate) neither increments nor clears progress.
        cd = self.drops[5]['type_cd']
        self.assertEqual(self._buy_roll(3003, .04999)[0], dict(vehicles={cd: cd}))
        self.assertEqual(self._buy_roll(3003, .04999)[0], dict(credits=500_000))
        self.assertEqual(self.garage.container_charms(self.account_id)['collect_all'], 9)
        reward, summary = self._buy_roll(3003, .99, .999, last=True)
        cd = PROJEKT_CD
        self.assertEqual(reward, dict(credits=250_000, freeXP=100_000, vehicles={cd: cd},
                                      stuff={'proxy_progress_all_prem_tanks_chest_v4': 1}))
        self.assertIn('10/10', summary)
        self.assertEqual(self.garage.container_charms(self.account_id)['collect_all'], 0)
        self.assertEqual(self._buy_roll(3003, .99, .99)[0]['credits'], 100_000)

    def test_mega_pays_gold_and_advances_tank_guarantee_only_on_miss(self):
        self.progression.reset_account(self.account_id)
        for i, (weight, gold) in enumerate(((0, 250), (3000, 500), (4500, 750), (5250, 1000),
                                            (5500, 1500), (5550, 2500), (5585, 5000), (5610, 10_000),
                                            (5620, 25_000), (5625, 50_000), (5628, 100_000)), 1):
            with self.subTest(gold=gold):
                if i == 10:
                    self.assertEqual(self.garage.container_charms(self.account_id), {'mega': 9})
                    cd = self.drops[5]['type_cd']
                    self.assertEqual(self._buy_roll(3004, .0499)[0], dict(vehicles={cd: cd}))
                    self.assertEqual(self.garage.container_charms(self.account_id), {'mega': 9})
                reward, summary = self._buy_roll(3004, .05, (weight+.5)/5629, .99, 0)
                self.assertEqual(reward, dict(gold=gold, **({'credits': 500_000} if i == 10 else {}),
                                              stuff={'prx_chest_transformer': 1, 'commonCertificateForFreeXP': 11}))
                if i == 10:
                    self.assertIn('10/10', summary)
                    self.assertIn('компенсация', summary)
                self.assertEqual(self.garage.container_charms(self.account_id), {'mega': i % 10})

    def test_mega_bonus_slot_stores_one_kind_and_charges_once_without_child_rolls(self):
        catalog = storage_catalog(self.accounts.origin, self.root, self.catalog)
        preview = catalog[CHESTS['mega'].id][1]['chest.dropContents']['general']['stuff']
        for kind, starts, weights in (('mystic_1', (0, 50, 55), (50, 5, 1)),
                                      ('collect_all', (56, 106, 111), (50, 5, 1)),
                                      ('black_box', (112, 137, 141), (25, 4, 2))):
            item = CHESTS[kind]
            self.assertTrue(catalog[item.id][0]['visibleInStorage'])
            self.assertEqual(catalog[item.id][0]['visibleInShop'], kind == 'mystic_1')
            for n, (start, weight) in enumerate(zip(starts, weights, strict=True), 1):
                with self.subTest(kind=kind, quantity=n):
                    self.assertAlmostEqual(preview[item.name][n], .95 * weight / 780)
                    before = self._progress()
                    reward, summary = self._buy_roll(3004, .05, 0, (start+.5)/780, 0)
                    self.assertIn(f'×{n} в Хранилище', summary)
                    self.assertEqual(reward, dict(gold=250, stuff={
                        'commonCertificateForFreeXP': 11, 'prx_chest_transformer': 1, item.name: n}))
                    self.assertEqual(self._progress()['gold'], before['gold'] - 3000 + 250)
                    self.assertEqual(self._progress()['revision'], before['revision'] + 2)
        self.assertEqual(self.garage.container_charms(self.account_id), {'mega': 9})
        self.assertEqual(self.garage.containers(self.account_id), {'mystic_1': 6, 'collect_all': 6, 'black_box': 6})
        self.assertNotIn('Хранилище', self._buy_roll(3004, .05, 0, 143.5/780, 0)[1])

    def test_mega_xp_certificate_slot_uses_the_miss_branch_only(self):
        catalog = storage_catalog(self.accounts.origin, self.root, self.catalog)
        preview = catalog[CHESTS['mega'].id][1]['chest.dropContents']['general']['stuff']
        for grade, count, weight, slot in (('common', 11, 100, 99.9), ('rare', 5, 10, 100.1),
                                           ('unique', 3, 1, 110.1)):
            name = XP_CERTIFICATES[grade].name
            self.assertAlmostEqual(preview[name][count], .95 * weight / 111)
            prize, _ = self._buy_roll(3004, .05, 0, .99, slot/111)
            self.assertEqual(prize['stuff'], {name: count, 'prx_chest_transformer': 1})
        self.assertNotIn('stuff', self._buy_roll(3004, .049999)[0])
        self.assertEqual(self.garage.xp_certificates(self.account_id), {'common': 11, 'rare': 5, 'unique': 3})
        self.assertEqual(self.garage.container_charms(self.account_id), {'mega': 3})

    def test_mega_bonus_stack_overflow_restores_everything(self):
        self.garage.store_container(self.account_id, 'mystic_1', price_gold=0, quantity=MAX_INT-1)
        self.assertEqual(self.buy(3004)[0], 202)
        before, progress = self.garage.snapshot(self.account_id), self._progress()
        with self.assertRaisesRegex(ValueError, 'count'):
            self._roll('mega', .05, 0, 50.5/780, 0)
        self.assertEqual(self.garage.snapshot(self.account_id), before)
        self.assertEqual(self._progress(), progress)
        self.assertEqual(len(self.push_calls), 1)
        self.assertEqual(len(self.api('notifications/')[1]['data']['notifications']), 1)

    def test_mega_guarantee_rolls_back_price_and_charms_if_no_eligible_tank(self):
        for _ in range(9):
            self._buy_roll(3004, .99, 0, .99, 0)
        before = self._progress().copy()
        self.progression._catalog_with_meta = lambda: self.catalog[:3]
        with patch('solbreaker.progression.random.SystemRandom') as rng:
            rng.return_value.random.return_value = .99
            rng.return_value.choice.side_effect = lambda seq: seq[0]
            status, body = self.buy(3004)
        self.assertEqual((status, body['error']), (400, 'reward_unavailable'))
        self.assertEqual(self._progress(), before)
        self.assertEqual(self.garage.container_charms(self.account_id), {'mega': 9})
        self.assertEqual(len(self.push_calls), 9)
        self.progression._catalog_with_meta = lambda: self.catalog
        reward, _ = self._buy_roll(3004, .99, 0, .99, 0)
        self.assertEqual((reward['gold'], reward['credits']), (250, 500_000))
        self.assertEqual(self.garage.container_charms(self.account_id)['mega'], 0)

    def test_charms_are_isolated_resettable_and_not_earned_on_failed_payment(self):
        self._buy_roll(3003, .50, .50)
        self._buy_roll(3004, .05, .50, .99, 0)
        other = self.accounts.store.authenticate('second@example.test', 'password', autocreate=True)
        self.assertEqual(self.garage.container_charms(other.id), {})
        self.garage.spend_currency(self.account_id, gold=self._progress()['gold'])
        self.assertEqual(self.buy(3003)[1]['error_code'], 'NOT_ENOUGH_MONEY')
        self.assertEqual(self.garage.container_charms(self.account_id), {'collect_all': 1, 'mega': 1})
        self.progression.reset_account(self.account_id)
        self.assertEqual(self.garage.container_charms(self.account_id), {})

    def test_snow_globe_weights_and_duplicate_payout_by_tier_and_category(self):
        self.progression.grant_resources(self.account_id, gold=200_000)
        for draw, tier in ((0, 7), (.24999, 7), (.25, 8), (.69999, 8), (.70, 9),
                           (.87999, 9), (.88, 10), (.99999, 10)):
            with self.subTest(draw=draw):
                balance = self._progress().copy()
                reward, summary = self._buy_roll(3007, draw)
                self.assertIn(f'Rare{tier}', summary)
                expected = {7: {'credits': 1_000_000}, 8: {'credits': 1_500_000},
                            9: {'gold': 5_000}, 10: {'gold': 7_500}}[tier]
                self.assertEqual(reward, expected)
                self.assertEqual(self._progress()['gold'], balance['gold'] - 25_000 + expected.get('gold', 0))
                self.assertEqual(self._progress()['credits'], balance['credits'] + expected.get('credits', 0))
        self.progression.reset_account(self.account_id)
        cd = self.drops[7]['type_cd']
        self.assertEqual(self._buy_roll(3007, 0)[0],
                         dict(vehicles={cd: cd}))
        self.assertEqual(len(self.garage.snapshot(self.account_id)['vehicles']), 2)

    def test_snow_globe_without_eligible_tanks_does_not_charge(self):
        self.progression._catalog_with_meta = lambda: self.catalog[:3]
        before = self._progress().copy()
        status, response = self.buy(3007)
        self.assertEqual((status, response['error']), (400, 'reward_unavailable'))
        self.assertEqual(self._progress(), before)
        self.assertFalse(self.push_calls)
        self.assertFalse(self.api('notifications/')[1]['data']['notifications'])

    def test_old_school_only_grants_rare_low_tiers_and_never_direct_gold(self):
        reward, summary = self._buy_roll(3005, .3499, last=True)
        self.assertIn('Rare4', summary)
        self.assertEqual(reward, dict(credits=700_000))
        self.assertEqual(self._buy_roll(3005, .35)[0], dict(credits=300_000))
        self.progression.reset_account(self.account_id)
        cd = self.drops[1]['type_cd']
        self.assertEqual(self._buy_roll(3005, 0)[0], dict(vehicles={cd: cd}))

    def test_rolls_back_price_and_mode_on_failed_bulk_unlock(self):
        before = self.progression.reset_account(self.account_id)
        balance = self._progress().copy()
        bad = dict(self.catalog[-1], inventory=self.catalog[0]['inventory'])
        self.progression._load_catalog = lambda: (*self.catalog[:-1], bad)
        status, response = self.buy(2001)
        self.assertEqual((status, response['error']), (400, 'reward_unavailable'))
        self.assertEqual(self.garage.snapshot(self.account_id), before)
        self.assertEqual(self._progress(), balance)
        self.assertTrue(self.garage.is_starter_mode(self.account_id))
        self.assertNotIn(self.account_id, self.progression._provisioned_accounts)
        self.assertFalse(self.push_calls)
        self.assertFalse(self.api('notifications/')[1]['data']['notifications'])

    def test_repeat_unlock_refunds_the_price_if_nothing_is_missing(self):
        before = self._progress().copy()
        status, response = self.buy(2001)
        self.assertEqual(status, 202)
        self.assertIn('возвращено', response['data']['summary'])
        self.assertEqual(self._progress()['gold'], before['gold'])
        self.assertEqual(self._progress()['revision'], before['revision'] + 1)
        self.assertEqual(self.push_calls[-1][1]['reward'], dict(gold=1))
        self.assertFalse(self.push_calls[-1][1]['full'])

    def test_login_respects_sale_but_explicit_unlock_restores_vehicle(self):
        sold = self.garage.snapshot(self.account_id)['vehicles'][-1]
        self.garage.sell_vehicle(self.account_id, sold['id'], 0)
        login = self.garage.provision_catalog(self.account_id, self.catalog)
        self.assertNotIn(sold['type_cd'], {v['type_cd'] for v in login['vehicles']})
        self.assertEqual(self.buy(2001)[0], 202)
        self.assertEqual(self.push_calls[-1][1]['reward']['vehicles'], {sold['type_cd']: sold['type_cd']})
        self.assertEqual(len(self.garage.snapshot(self.account_id)['vehicles']), len(self.catalog))

    def test_buy_vehicle_for_credits_grants_vehicle_and_charges_credits(self):
        sold = self.garage.snapshot(self.account_id)['vehicles'][-1]
        self.garage.sell_vehicle(self.account_id, sold['id'], 5000)
        before = self._progress()['credits']
        self.garage.buy_vehicle(
            self.account_id,
            sold['type_cd'],
            {'descriptor': sold['descriptor'], 'shells': sold['shells']},
            2500,
            require_researched=False,
        )
        snap = self.garage.snapshot(self.account_id)
        self.assertEqual(self._progress()['credits'], before - 2500)
        self.assertIn(sold['type_cd'], {v['type_cd'] for v in snap['vehicles']})

    def _open_mega(self, expected_vehicles):
        endpoint, client = self._client()
        with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
            packet = endpoint.open_container(client, 149, self._open_request('mega', 240), 240)
        update, reward, _ = self._read_open(packet, 240)
        self.assertIsNone(update['inventory'][14][CHESTS['mega'].id])
        self.assertEqual(len(update['inventory'][1]['serialized']), expected_vehicles)
        self.assertEqual(self.events[-1][0], 'container_opened')
        return reward, self.events[-1][1]['summary']

    def test_mega_guarantee_and_three_unopened_mystics_have_independent_progress(self):
        self.progression.reset_account(self.account_id)
        with self.accounts.store.db as db:
            for track, amount in [('prx_mystery_box_lvl2', 14), ('prx_mystery_box_lvl3', 9), ('mega', 9)]:
                db.execute('INSERT INTO garage_container_charms VALUES (?,?,?)', (self.account_id, track, amount))
        before = self._progress()
        cd = self.drops[5]['type_cd']
        with patch('solbreaker.progression.random.SystemRandom') as rng:
            rng.return_value.random.side_effect = (.05, 0, 55.5/780, 0)
            rng.return_value.choice.return_value = self.drops[5]
            self.assertEqual(self.buy(3004)[0], 202)
            reward, summary = self._open_mega(1)
            rng.return_value.choice.assert_called_once()
        self.assertIn('Мистический контейнер I ×3 в Хранилище', summary)
        self.assertEqual(len(self.push_calls), 1)
        self.assertEqual(self._progress()['gold'], before['gold'] - 3000 + 250)
        self.assertEqual(self._progress()['revision'], before['revision'] + 2)
        self.assertEqual(self.garage.container_charms(self.account_id),
                         {'mega': 0, 'prx_mystery_box_lvl2': 14, 'prx_mystery_box_lvl3': 9})
        self.assertEqual(reward['vehicles'], {cd: cd})
        self.assertEqual(reward['stuff'], {'commonCertificateForFreeXP': 11, 'prx_chest_transformer': 1,
                                            'mystery_box_lvl1_2025': 3})
        self.assertEqual(self.garage.containers(self.account_id), {'mystic_1': 3})
        self._roll('mystic_1', .01)
        self.assertEqual(self.garage.containers(self.account_id),
                         {'mystic_1': 2, 'mystic_2': 1, 'mystery_certificate': 1})
        self.assertEqual(self.garage.container_charms(self.account_id)['prx_mystery_box_lvl3'], 9)

    def test_mega_replay_never_reissues_boxes_or_compensation(self):
        self.assertEqual(self.buy(3004)[0], 202)
        with self.accounts.store.db as db:
            db.execute('INSERT INTO garage_container_charms VALUES (?,?,?)', (self.account_id, 'mega', 9))
        before = self._progress()
        endpoint, client = self._client()
        req = self._open_request('mega', 217)
        with patch('solbreaker.progression.random.SystemRandom') as rng:
            rng.return_value.random.side_effect = (.05, 0, 111.5/780, 0)
            rng.return_value.choice.return_value = self.drops[5]
            update, prize, receipt = self._read_open(endpoint.open_container(client, 149, req, 217), 217)
            self.assertEqual(endpoint.open_container(client, 149, req, 217), receipt)
            rng.return_value.choice.assert_called_once()
        self.assertEqual(prize['compensations']['vehicles'], {33: {'credits': 500_000}})
        self.assertEqual((prize['gold'], prize['credits']), (250, 500_000))
        self.assertEqual(prize['stuff'][CHESTS['collect_all'].name], 3)
        self.assertEqual(update['inventory'][14][RECEIPT['compensation_credits'].id], 500_000)
        self.assertEqual(update['inventory'][14][CHESTS['collect_all'].id], 3)
        self.assertEqual(self.garage.containers(self.account_id), {'collect_all': 3})
        self.assertEqual(self._progress()['gold'], before['gold'] + 250)
        self.assertEqual(self._progress()['credits'], before['credits'] + 500_000)
        self.assertEqual(self._progress()['revision'], before['revision'] + 1)

    def test_payout_descriptions_show_per_opening_probabilities_in_both_languages(self):
        products = {p['id']: {lang: _localization(p, lang, {}) for lang in ('ru', 'en')}
                    for p in _PRODUCTS_BY_ACTION.values()}
        for sku, ru, en in ((3001, '100 (15,74%)', '100 (15.74%)'),
                            (3001, '100 000 (0,0105%)', '100,000 (0.0105%)'),
                            (3008, '150 000 (0,0155%)', '150,000 (0.0155%)'),
                            (3002, '300 000 (0,0186%)', '300,000 (0.0186%)'),
                            (3009, '10 000 (29,7%)', '10,000 (29.7%)'),
                            (3009, '1 000 000 (0,0325%)', '1,000,000 (0.0325%)'),
                            (3003, '62 000 (94,05%)', '62,000 (94.05%)'),
                            (3004, '250 (50,63%)', '250 (50.63%)'),
                            (3004, '100 000 (0,0169%)', '100,000 (0.0169%)'),
                            (3004, '0,609% / 0,122% (6,82%)', '0.609% / 0.122% (6.82%)'),
                            (3004, '0,487% / 0,244% (3,78%)', '0.487% / 0.244% (3.78%)')):
            self.assertIn(ru, products[sku]['ru']['full_description'].replace('\u00a0', ' '))
            self.assertIn(en, products[sku]['en']['full_description'])
        self.assertIn('Прямого дропа золота нет', products[3003]['ru']['full_description'])
        self.assertIn('No direct gold drops', products[3003]['en']['full_description'])

    def test_grand_box_has_separate_override_and_rank_iii_fallback(self):
        from solbreaker.market_art import container_icon
        folder = self.root / 'Data/SolbreakerShop'
        folder.mkdir(parents=True)
        self.assertEqual(container_icon(3009), container_icon(3002))
        (folder/'3002.png').write_bytes(container_icon(3001))
        (folder/'3009.png').write_bytes(container_icon(3008))
        storage = storage_catalog(self.accounts.origin, self.root, self.catalog)
        for sku, ident in ((3002, 8556), (3009, 8555)):
            path = urlsplit(storage[ident][0]['iconUrl']).path
            self.assertIn(f"/{sku}-icon-", path)
            status, body = market_response(self.accounts, 'GET', path, b'', {}, base=self.base)
            self.assertEqual(status, 200)
            self.assertEqual(body, container_icon(3001 if sku == 3002 else 3008))

    def test_desktop_grid_centres_triples_and_preserves_narrow_layouts(self):
        doc = {'Header': {'version': 161}, 'Prototypes': [{'components': {
            'UIDataParamsComponent': {'params': []}}}], 'Slots': [
                {'name': name, 'components': {'FlowLayout': {}, 'UIRepeatComponent': {'args': {}}}}
                for name in ('SmallScreenChildren', 'DefaultChildren')]}
        for _ in range(2):
            client_ui._patch_shop(doc, client_ui.SHOP_SECTION)
        params = doc['Prototypes'][0]['components']['UIDataParamsComponent']['params']
        self.assertEqual([x[1] for x in params], ['shopModel'])
        daily, = doc['Prototypes'][0]['children']
        self.assertIn('shopModel.chests', daily['components']['UIRepeatComponent']['dataContainer'])
        small, desktop = doc['Slots']
        for slot in (small, desktop):
            self.assertEqual(slot['components']['UIRepeatComponent']['args']['itemsLimit'], '0')
            self.assertEqual(slot['components']['FlowLayout']['alignment'], 'Center')
        args = desktop['components']['UIRepeatComponent']['args']
        self.assertEqual((args['itemsInLine'], args['sectionWidth']), ('3', '848'))
        self.assertEqual('816', desktop['bindings'][0][1])

    def test_container_summaries_and_localized_descriptions(self):
        products = {p['id']: p for p in self.api('batch/')[1]['data']['products']}
        for sku, ru, en in ((3001, '0/15', '0/15'),
                            (3003, '0/10', '0/10'), (3004, '0/10', '0/10'), (3005, '35%', '35%'),
                            (3006, '250 000', '250,000'), (3007, '45%', '45%')):
            for lang, part in (('ru', ru), ('en', en)):
                self.assertIn(part, products[sku]['localizations'][lang]['full_description'].replace('\u00a0', ' '))
        # Only the unopened container is guaranteed at checkout.
        for sku, kind in ((3003, 'collect_all'), (3004, 'mega'), (3006, 'black_box'),
                          (3007, 'snow_globe'), (3005, 'old_school')):
            item = CHESTS[kind]
            self.assertEqual(products[sku]['stuff']['add'], {
                item.name: dict(type='stuff', name=item.name, amount=1, attributes={})})
            self.assertIn('Хранилище', products[sku]['localizations']['ru']['full_description'])
        with patch('solbreaker.progression.random.SystemRandom') as rng:
            rng.return_value.random.side_effect = (.01, .01, .20, .25)
            rng.return_value.choice.side_effect = lambda seq: seq[0]
            _, response = market_response(
                self.accounts, 'POST', '/market/api/v1/purchases/',
                json.dumps({'market_product_id': 3006}).encode(), self.auth_headers,
                query={'lang': ['en']}, base=self.base)
        order = response['data']
        rng.return_value.random.assert_not_called()
        self.assertIn('Storage', order['summary'])
        drop = self.progression.roll_container(self.account_id, 'black_box', rng=rng.return_value)
        self.assertIn('Black Box III ×1 in Storage', drop['reward_text_en'])
        self.assertEqual(drop['boxes'], {'black_box_3': 1})
        self.assertEqual(drop['gold'], 100)
        self.assertEqual(self.api(f"purchases/{order['id']}/")[1]['data'], order)
        note, = self.api('notifications/')[1]['data']['notifications']
        self.assertEqual(note['attributes']['summary'], order['summary'])

    def test_invalid_product_ids_never_charge_or_grant(self):
        before = self._progress().copy()
        for value in (True, 2002.1, 2002.0, {}, [], None, ' 2002', '20_02', '9' * 100):
            with self.subTest(value=value):
                self.assertEqual(self.buy(value)[0], 400)
        for body in (b'null', b'[2002]', b'{', b'{}'):
            self.assertEqual(market_response(self.accounts, 'POST', '/market/api/v1/purchases/',
                                             body, self.auth_headers, base=self.base)[0], 400)
        self.assertEqual(self._progress(), before)
        self.assertFalse(self.push_calls)

    def test_native_receipt_is_compact_correlated_and_confined_to_original_session(self):
        addr = ('127.0.0.1', 42)
        client = SimpleNamespace(account_id=self.account_id, phase='account')
        endpoint = BaseEndpoint.__new__(BaseEndpoint)
        endpoint.clients = {addr: client}
        endpoint.server = self.base.server
        endpoint.send = Mock()
        order_id = 1_798_350_000_123
        vehicles = {i: i for i in range(1, 765)}
        endpoint._market_shipment(addr, client, self.account_id, order_id, dict(vehicles=vehicles))
        self.assertEqual(len(vehicles), 764)
        packet = endpoint.send.call_args.args[2]
        self.assertEqual(packet[:2], bytes([19, 59 + 37]))
        self.assertEqual(struct.unpack_from('<H', packet, 2)[0], len(packet) - 4)
        self.assertEqual(packet[12], 21)
        channel, pos = read_blob(packet, 4 + struct.calcsize('<QBBddIQ'))
        self.assertEqual(channel, b'')
        payload, end = read_blob(packet, pos + 1)
        self.assertEqual(packet[end:], b'\0')
        message = pickle.loads(payload)
        self.assertEqual((message['type'], message['id']), (8, order_id))
        self.assertEqual(message['data'], dict(assetType=4, data=dict(
            mgg_order_id=order_id, is_gift=False, vehicles={1: 1})))
        endpoint.clients[addr] = SimpleNamespace(account_id=self.account_id, phase='account')
        endpoint._market_shipment(addr, client, self.account_id, order_id, dict(gold=500))
        endpoint.send.assert_called_once()

    def test_daily_row_and_native_chance_buttons_are_repeatable(self):
        import yaml

        def patch_twice(relative, root, slots=(), version=161):
            source = self.root / Path(relative).name
            doc = dict(Header=dict(version=version), Prototypes=[root], Slots=list(slots))
            source.write_bytes(pack_dvpl(yaml.safe_dump(doc).encode()))
            patched = client_ui.patched_resource(source, relative)
            source.write_bytes(patched)
            self.assertEqual(client_ui.patched_resource(source, relative), patched)
            return yaml.safe_load(unpack_dvpl(patched))['Prototypes'][0]

        root = dict(components={'UIDataParamsComponent': {'params': []}})
        slots = [dict(name=name, components=dict(FlowLayout={}, UIRepeatComponent={'args': {}}))
                 for name in ('SmallScreenChildren', 'DefaultChildren')]
        section = patch_twice(client_ui.SHOP_SECTION, root, slots)
        row, = section['children']
        repeat = row['components']['UIRepeatComponent']
        self.assertIn('section.id == 1002', repeat['dataContainer'])
        self.assertIn('shopModel.chests', repeat['dataContainer'])
        self.assertIn('ON_CHEST_CLICKED', repeat['eventActions'][0])
        image = patch_twice(client_ui.DAILY_CHEST_LOADER,
                            {'bindings': [['UIUrlImageComponent.imageUrl', 'original']]})
        self.assertIn('Local/Shop/Daily/', image['bindings'][0][1])
        info = patch_twice(client_ui.CHEST_INFO, {'showChances': 'false'})
        self.assertIn('stuff.chestInfo', info['showChances'])
        slider = patch_twice(client_ui.SHOP_SLIDER_INFO, {'rightCornerContent': 'null'}, version=152)
        self.assertIn('InfoButton', slider['rightCornerContent'])

    def test_pack_slider_keeps_the_native_swipe_and_unopened_box_art(self):
        import yaml

        def apply(relative, *, root, slots, version=161):
            path = self.root / Path(relative).name
            doc = dict(Header=dict(version=version), Prototypes=[root], Slots=slots)
            path.write_bytes(pack_dvpl(yaml.safe_dump(doc).encode()))
            first = client_ui.patched_resource(path, relative)
            path.write_bytes(first)
            self.assertEqual(client_ui.patched_resource(path, relative), first)
            return yaml.safe_load(unpack_dvpl(first))

        card = apply(client_ui.SHOP_SLIDER, root={'children': [{'name': 'Image'}]},
                     slots=[{'name': 'ImageNext'}])
        for image, name in ((card['Prototypes'][0]['children'][0], 'product'), (card['Slots'][0], 'nextProduct')):
            art, quantity = image['children']
            self.assertIn(f'{name}.contentUrl', art['bindings'][0][1])
            self.assertIn(f'not {name}.noArt', art['bindings'][0][1])
            self.assertIn(f'str({name}.id)', quantity['bindings'][0][1])

        dialog = apply(client_ui.SHOP_PACK_DIALOG, root={}, version=151,
                       slots=[dict(name='Footer', children=[dict(name='ButtonsWrapper')])])
        selector, = dialog['Slots'][0]['children'][0]['children']
        self.assertEqual(selector['components']['UISwitchBarComponent']['onSelectElement'], 'CHANGED_SELECTED_ITEM')
        repeat = selector['components']['UIRepeatComponent']
        self.assertEqual(repeat['dataContainer'], 'slider.products')
        self.assertEqual(repeat['args']['isSelected'], 'currentIndex == _index')
        option = apply(client_ui.SHOP_PACK_OPTION, root=dict(control='ChestInfo'),
                       slots=[dict(name='Quantity', bindings=[['UITextComponent.text', 'initial']])])
        text = option['Slots'][0]['bindings'][0][1]
        self.assertIn('chest.stuff.quantity', text)
        self.assertIn('Local/Shop/Quantity/', text)
        self.assertIn('str(product.id)', text)
        self.assertIn('product.id == 3425', client_ui._shop_description())

    def test_shop_patch_skips_external_backdrop_and_unavailable_ticket(self):
        import yaml
        doc = {
            'Header': {'version': 161},
            'Prototypes': [{'children': [{
                'name': 'Background',
                'components': {'UIUrlImageComponent': {'checkUpdate': True}, 'IgnoreLayout': {}},
                'bindings': [['UIUrlImageComponent.imageUrl', 'view.backgroundUrl'], ['visible', 'true']],
                'children': [{'name': 'Particle'}],
            }], 'components': {'UIDataParamsComponent': {'params': [
                ['ResourceModel', 'blackTicketModel'], ['ShopModel', 'shop']]},
                'StatsPanel': {'statsPanelAdditionalContent': 'BlacketPanel'}}}],
            'Slots': [{'name': 'SectionsHolder', 'components': {'LinearLayout': {},
                       'UIRepeatComponent': {'dataContainer': 'shop.sections', 'args': {}}}},
                      {'name': 'BlacketPanel'}, {'name': 'EmptyShop', 'children': [
                {'name': 'Label', 'components': {'UITextComponent': {}}}]}],
        }
        source = self.root / 'Shop.yaml.dvpl'
        source.write_bytes(pack_dvpl(yaml.safe_dump(doc).encode()))
        patched = client_ui.patched_resource(source, client_ui.SHOP_SCREEN)
        text = unpack_dvpl(patched).decode()
        self.assertIn('Local/ShopSync', text)
        self.assertIn('shopModel: shop', text)
        self.assertIn('ShopModel', text)
        self.assertNotIn('blackTicketModel', text)
        self.assertNotIn('BlacketPanel', text)
        backdrop = yaml.safe_load(text)['Prototypes'][0]['children'][0]
        self.assertEqual(backdrop['components'], {'IgnoreLayout': {}})
        self.assertEqual(backdrop['bindings'], [['visible', 'true']])
        self.assertEqual(backdrop['children'], [{'name': 'Particle'}])
        source.write_bytes(patched)
        self.assertEqual(client_ui.patched_resource(source, client_ui.SHOP_SCREEN), patched)

    def test_product_details_keep_long_odds_scrollable_and_charms_visible(self):
        import yaml
        doc = {
            'Header': {'version': 161},
            'Prototypes': [{'backContent': 'Overlay'}],
            'Slots': [
                {'name': 'Content', 'children': [
                    {'name': 'ImageWrapper'},
                    {'name': 'bundleContent', 'components': {'UIChildComponent1': {}}}]},
                {'name': 'ProductDescription', 'children': [{
                    'name': 'ScrollArea', 'components': {'SizePolicy': {'verticalFormula': 'min(maxChild, 150)'}},
                    'children': [{'name': 'description', 'components': {'UIChildComponent0': {'args': {}}}}]}]},
            ],
        }
        source = self.root / 'ShopProductInfo.yaml.dvpl'
        source.write_bytes(pack_dvpl(yaml.safe_dump(doc).encode()))
        patched = client_ui.patched_resource(source, client_ui.SHOP_INFO)
        scroll = yaml.safe_load(unpack_dvpl(patched))['Slots'][1]['children'][0]
        self.assertEqual(scroll['components']['SizePolicy']['verticalFormula'], 'min(maxChild, 350)')
        expression = scroll['children'][0]['components']['UIChildComponent0']['args']['text']
        self.assertIn('session.artefacts.artefactIds', expression)
        self.assertTrue(expression.endswith(', product.description'))
        for track, item in CHARMS.items():
            if track == black.TRACK:
                self.assertNotIn(item.name, expression)  # shared progress starts at III, unavailable for sale
            else:
                self.assertIn(item.name, expression)
        source.write_bytes(patched)
        self.assertEqual(client_ui.patched_resource(source, client_ui.SHOP_INFO), patched)
        batch = build_batch_payload(charms={'collect_all': 6, 'mega': 9,
                                            'prx_mystery_box_lvl2': 14, 'prx_mystery_box_lvl3': 2,
                                            'prx_mystery_box_grand': 7})
        loc = {p['id']: p['localizations'] for p in batch['data']['products']}
        for sku, counter in ((3003, '6/10'), (3004, '9/10'), (3001, '14/15')):
            key = f'Local/Shop/Progress/{sku}'
            self.assertIn(key, expression)
            for lang in ('ru', 'en'):
                self.assertIn(counter, loc[sku][lang]['full_description'].splitlines()[0])
                template = storage_labels(lang)[key]
                self.assertEqual(template.replace('%(count)', counter.split('/')[0]),
                                 loc[sku][lang]['full_description'])

    def test_purchase_errors(self):
        # Spend almost all gold to trigger NOT_ENOUGH_MONEY
        self.garage.spend_currency(self.account_id, gold=50_000)
        st_money, err_money = market_response(
            self.accounts, 'POST', '/market/api/v1/purchases/',
            json.dumps({'market_product_id': 3001}).encode(),
            self.auth_headers, base=self.base,
        )
        self.assertEqual(st_money, 400)
        self.assertEqual(err_money['error_code'], 'NOT_ENOUGH_MONEY')

        st_404, _ = market_response(
            self.accounts, 'POST', '/market/api/v1/purchases/',
            json.dumps({'market_product_id': 99999}).encode(),
            self.auth_headers, base=self.base,
        )
        self.assertEqual(st_404, 404)

        st_401, _ = market_response(
            self.accounts, 'GET', '/market/api/v1/batch/', b'', {}, base=self.base,
        )
        self.assertEqual(st_401, 401)

    def test_base_header_patch_restores_shop_button_idempotently(self):
        sample_hidden = (
            'Prototypes:\n'
            '- name: BaseHeader\n'
            '  components:\n'
            '    UIDataParamsComponent:\n'
            '      backButton: "when showBackButton -> backButton, null"\n'
            '      button: "null"\n'
        ).encode('utf-8')
        dvpl_path = self.root / 'BaseHeader.yaml.dvpl'
        dvpl_path.write_bytes(pack_dvpl(sample_hidden))

        patched = client_ui.patched_resource(dvpl_path, client_ui.BASE_HEADER)
        text = unpack_dvpl(patched).decode('utf-8')
        self.assertIn('when not isTutorialActive and showShopButton -> shopButton, null', text)

        # Patching an already-restored file stays valid and identical
        dvpl_path.write_bytes(patched)
        patched_again = client_ui.patched_resource(dvpl_path, client_ui.BASE_HEADER)
        self.assertIn('when not isTutorialActive and showShopButton -> shopButton, null',
                      unpack_dvpl(patched_again).decode('utf-8'))

    def test_bulk_container_opening_merges_rewards_caps_at_ten_and_rolls_charms(self):
        import random
        from solbreaker.containers import BULK_OPEN_MAX, CHARMS, CHESTS, opening_reward, storage_commands

        # Verify storage_commands exposes bulk command_id 126 signatures (count=10)
        cmds = storage_commands()
        single_entries = [v for v in cmds.values() if v[0] == 'open']
        bulk_entries = [v for v in cmds.values() if v[0] == 'open_bulk']
        self.assertEqual(len(bulk_entries), len(single_entries))
        self.assertEqual(BULK_OPEN_MAX, 10)

        # Grant 12 mega containers; bulk open should consume 10 and leave 2
        self.garage.store_container(self.account_id, 'mega', price_gold=0, quantity=12)
        drop = self.progression.roll_containers_bulk(
            self.account_id, 'mega', max_count=10, rng=random.Random(42),
        )
        self.assertEqual(drop['opened_count'], 10)
        self.assertEqual(self.garage.containers(self.account_id).get('mega', 0), 2)
        # 10 opens hits the 10-charm pity guarantee at least once
        self.assertGreaterEqual(len(drop['vehicle_cds']) + len(drop['duplicates']), 1)

        # Grant 4 collect_all containers (< 10); bulk open consumes all 4 and sums charms (>1)
        self.garage.store_container(self.account_id, 'collect_all', price_gold=0, quantity=4)
        small = self.progression.roll_containers_bulk(
            self.account_id, 'collect_all', max_count=10, rng=random.Random(7),
        )
        self.assertEqual(small['opened_count'], 4)
        self.assertEqual(self.garage.containers(self.account_id).get('collect_all', 0), 0)
        earned_charms = small['charms'].get('collect_all', 0)
        self.assertGreaterEqual(earned_charms, 2)
        self.assertEqual(earned_charms + len(small['vehicle_cds']) + len(small['duplicates']), 4)
        reward = opening_reward(small)
        self.assertEqual(reward['stuff'][CHARMS['collect_all'].name], earned_charms)

    def test_chest_content_patch_adds_bulk_open_button_idempotently(self):
        import yaml
        doc = {
            'Header': {'version': 161},
            'Prototypes': [{
                'name': 'ChestUsageContent',
                'components': {'UIDataLocalVarsComponent': {'data': []}},
                'children': [{
                    'name': 'Description',
                    'bindings': [['UITextComponent.text', 'localize(descriptionText)']],
                }],
            }],
            'Slots': [{
                'class': 'UIControl', 'name': 'OpenChestHolder', 'input': False,
                'children': [{
                    'class': 'UIControl', 'name': 'OpenButton', 'input': False,
                    'components': {
                        'Anchor': {'hCenterAnchorEnabled': True, 'bottomAnchorEnabled': True},
                        'SizePolicy': {'horizontalPolicy': 'PercentOfFirstChild',
                                       'verticalPolicy': 'PercentOfFirstChild'},
                        'UIChildComponent0': {
                            'prototypePath': '~res:/UI/Screens3/Lobby/Shop/ShopSlider/ChestPurchaseButton.yaml',
                            'args': {'hideQuantity': 'true', 'quantity': '1'},
                            'eventActions': [['OnButtonClicked', 'OnOpenRequested', '']],
                        },
                    },
                }],
            }],
        }
        dvpl_path = self.root / 'ChestUsageContent.yaml.dvpl'
        dvpl_path.write_bytes(pack_dvpl(yaml.safe_dump(doc).encode('utf-8')))

        patched = client_ui.patched_resource(dvpl_path, client_ui.CHEST_CONTENT)
        parsed = yaml.safe_load(unpack_dvpl(patched))
        row = parsed['Slots'][0]['children'][0]
        self.assertEqual(row['name'], 'OpenButtonsRow')
        names = [c['name'] for c in row['children']]
        self.assertEqual(names, ['OpenButton', 'OpenBulkButton'])
        bulk_args = row['children'][1]['components']['UIChildComponent0']['args']
        self.assertEqual(bulk_args['hideQuantity'], 'false')
        self.assertEqual(bulk_args['quantity'], 'when chestsCount >= 10 -> 10, chestsCount')
        self.assertEqual(
            row['children'][1]['components']['UIChildComponent0']['eventActions'],
            [['OnButtonClicked', 'OnOpenAllAutoChests', '']],
        )

        # Idempotent re-patch
        dvpl_path.write_bytes(patched)
        self.assertEqual(client_ui.patched_resource(dvpl_path, client_ui.CHEST_CONTENT), patched)

    def test_boosters_install_consume_and_scale_battle_rewards(self):
        from solbreaker.battle_rewards import apply_boosters, apply_premium, battle_gold, booster_gold, calculate_rewards
        self.assertEqual(battle_gold(won=True, damage=0, tier=5, kills=0), 0)
        self.assertEqual(battle_gold(won=True, damage=600, tier=5, kills=1), 10)
        self.assertEqual(battle_gold(won=True, damage=2000, tier=5, kills=4), 70)
        self.assertEqual(battle_gold(won=False, damage=2000, tier=5, kills=3), 40)
        std_r = calculate_rewards(won=True, damage=1200, tier=6, kills=2, survived=True, premium=False)
        prem_r = calculate_rewards(won=True, damage=1200, tier=6, kills=2, survived=True, premium=True)
        self.assertEqual(prem_r.credits, std_r.credits * 3 // 2)
        self.assertEqual(prem_r.vehicle_xp, std_r.vehicle_xp * 3 // 2)
        self.assertEqual(prem_r.damage_base_xp + prem_r.other_base_xp, prem_r.base_xp)
        self.assertEqual(prem_r.base_xp + prem_r.victory_xp, prem_r.vehicle_xp)
        self.assertEqual(apply_premium(std_r), prem_r)
        from solbreaker.containers import MYSTERY_ITEMS

        # Grant 2 gold boosters and 1 unique XP/credit/free-XP booster
        with self.garage.db:
            for key, count in (
                ('gold_booster', 2),
                ('xp_booster', 1),
                ('free_xp_booster', 1),
                ('credit_booster', 1),
            ):
                self.garage.db.execute(
                    'INSERT OR REPLACE INTO garage_mystery_items VALUES (?,?,?)',
                    (self.account_id, key, count),
                )

        # Install boosters via progression.set_booster (backed by cmd 127)
        for key in ('gold_booster', 'xp_booster', 'free_xp_booster', 'credit_booster'):
            self.progression.set_booster(self.account_id, MYSTERY_ITEMS[key].name, install=True)
        active = set(self.progression.active_boosters(self.account_id))
        self.assertEqual(active, {'gold_booster', 'xp_booster', 'free_xp_booster', 'credit_booster'})

        # Verify battle reward multipliers + XP invariants + gold bonus
        base_reward = calculate_rewards(won=True, damage=1200, tier=6, kills=2, survived=True)
        boosted = apply_boosters(base_reward, active, won=True)
        self.assertEqual(boosted.credits, base_reward.credits + 50_000)
        self.assertEqual(boosted.vehicle_xp, base_reward.vehicle_xp * 19 // 10)
        self.assertGreater(boosted.free_xp, base_reward.free_xp * 5)
        self.assertEqual(boosted.damage_base_xp + boosted.other_base_xp, boosted.base_xp)
        self.assertEqual(boosted.base_xp + boosted.victory_xp, boosted.vehicle_xp)
        self.assertEqual(boosted.damage_xp + boosted.other_xp, boosted.vehicle_xp)
        self.assertEqual(booster_gold(active, won=True), 20)
        self.assertEqual(booster_gold(active, won=False), 10)

        # Consuming 1 battle decrements counts and auto-unequips depleted boosters
        consumed = set(self.progression.consume_battle_boosters(self.account_id, tuple(active)))
        self.assertEqual(consumed, active)
        self.assertEqual(self.garage.mystery_items(self.account_id), {'gold_booster': 1})
        self.assertEqual(self.progression.active_boosters(self.account_id), ('gold_booster',))

        # Unequipping remaining gold booster clears the slot
        self.progression.set_booster(self.account_id, MYSTERY_ITEMS['gold_booster'].name, install=False)
        self.assertEqual(self.progression.active_boosters(self.account_id), ())

    def test_reset_account_offer_title_and_short_description_warn_before_full_description(self):
        """SB-55: Reset offer (2003) title and short_description clearly warn about full wipe."""
        for lang, title_terms, short_terms in (
            ('ru', ('сброс аккаунта', 'технику', 'ресурсы'), ('удалит', 'отмены')),
            ('en', ('full account reset', 'tanks', 'resources'), ('wipes', 'vehicles', 'resources')),
        ):
            payload = build_batch_payload(lang)
            offer = next(p for p in payload['data']['products'] if p['id'] == 2003)
            loc = offer['localizations'][lang]
            name_lower = loc['name'].lower()
            short_lower = loc.get('short_description', '').lower()
            full_lower = loc['full_description'].lower()
            for term in title_terms:
                self.assertIn(term, name_lower, f'Missing {term!r} in {lang} title: {loc["name"]!r}')
            for term in short_terms:
                self.assertIn(term, short_lower, f'Missing {term!r} in {lang} short_description')
            self.assertTrue(full_lower)


if __name__ == '__main__':
    unittest.main()
