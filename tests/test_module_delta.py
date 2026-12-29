"""Only publish the research table when a module install changes it."""
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from solbreaker.base import BaseEndpoint
from solbreaker.progression import item_cd


class ModuleDeltaTests(unittest.TestCase):
    def test_swap_and_research(self):
        module = SimpleNamespace(slot='gun', ident=103, tag='test')
        target = item_cd(module.slot, module.ident, 7)
        paired = item_cd('turret', 141, 7)
        endpoint = BaseEndpoint.__new__(BaseEndpoint)
        endpoint.server = Mock()
        endpoint.native_rooms = Mock()
        endpoint.require_vehicle_available = Mock()
        endpoint.progression_catalog = {'rev': 13}
        endpoint.progression = Mock()
        endpoint.progression.resolve_type.return_value = SimpleNamespace(nation_id=7, modules=[module])
        client = SimpleNamespace(phase='account', account_created=True, arena_id=0,
                                 account_id=1, account_revision=80)
        for before, after, pair, changed in (
                ([target], [target], 0, False),
                ([], [target], 0, True),
                ([target], [target, paired], paired, True)):
            with self.subTest(before=before, after=after):
                endpoint.progression.prepare.return_value = {
                    'vehicles': [{'id': 643, 'type_cd': 123}], 'researched': before}
                endpoint.progression.research_and_install.return_value = {'researched': after}
                endpoint.progression_update = Mock(return_value=b'')
                body = struct.pack('<HHB4i', 241, 308, 4, 13, target, 643, pair)
                endpoint.module_purchase(client, 147, body, 241)
                endpoint.progression_update.assert_called_once_with(
                    client, vehicle_ids=(643,), include_unlocks=changed)

    def test_vehicle_purchase_and_sale_accept_non_default_crew_flags(self):
        endpoint = BaseEndpoint.__new__(BaseEndpoint)
        endpoint.server = Mock()
        endpoint.native_rooms = Mock()
        endpoint.require_vehicle_available = Mock()
        endpoint.progression_catalog = {'rev': 13}
        endpoint.progression = Mock()
        endpoint.progression.resolve_type.return_value = SimpleNamespace(key='germany/PzII')
        endpoint.progression.prepare.return_value = {'vehicles': [{'id': 7, 'type_cd': 2065}]}
        endpoint.progression_update = Mock(return_value=b'')
        client = SimpleNamespace(phase='account', account_created=True, arena_id=0,
                                 account_id=1, account_revision=80)
        for flags in (0x00, 0x01, 0x10, 0x11, 0x12):
            body = struct.pack('<HHqiiB', 10, 301, 13, 2065, flags, 0)
            resp = endpoint.vehicle_purchase(client, 146, body, 10)
            self.assertNotIn(b'Unsupported', resp)
        for flags in (0, 1, 2):
            body = struct.pack('<HHqii', 11, 304, 13, 7, flags)
            resp = endpoint.vehicle_sale(client, 140, body, 11)
            self.assertNotIn(b'Unsupported', resp)

    def test_playable_catalog_excludes_tutorial_bots(self):
        from solbreaker.progression import ProgressionService

        svc = ProgressionService.__new__(ProgressionService)
        svc._load_catalog = lambda: (
            {'type_cd': 2065, 'key': 'germany/PzII'},
            {'type_cd': 64785, 'key': 'germany/PzII_tutorial_bot'},
            {'type_cd': 20241, 'key': 'germany/PzII_tutorial_bot2'},
        )
        self.assertEqual([e['key'] for e in svc._playable_catalog()], ['germany/PzII'])

    def test_results_omits_killer_field_when_vehicle_survived(self):
        from solbreaker.results import _public

        base = dict(health=69, max_health=270, shots=10, direct_hits=5, piercings=4,
                    damage=415, damage_received=201, hits_received=6, piercings_received=4,
                    kills=0, mileage=100, life_time=120, team=1, vehicle_type=4609)
        alive_pb = _public(dict(base, killer=0), 5000, participant_id=2)
        dead_pb = _public(dict(base, health=0, killer=1208), 5000, participant_id=2)
        # Field 25 wire tag is (25 << 3) | 0 = 200 -> varint 0xc8 0x01.
        self.assertNotIn(b'\xc8\x01', alive_pb)
        self.assertIn(b'\xc8\x01', dead_pb)

    def test_daily_x2_doubles_xp_preserves_invariants_and_resets_next_day(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from solbreaker.battle_rewards import apply_daily_x2, calculate_rewards
        from solbreaker.garage import GarageStore
        from solbreaker.storage import AccountStore

        base = calculate_rewards(won=True, damage=800, tier=5, kills=2, survived=True)
        x2 = calculate_rewards(won=True, damage=800, tier=5, kills=2, survived=True, daily_x2=True)
        self.assertEqual(x2.credits, base.credits)
        self.assertEqual(x2.vehicle_xp, base.vehicle_xp * 2)
        self.assertEqual(x2.damage_base_xp + x2.other_base_xp, x2.base_xp)
        self.assertEqual(x2.base_xp + x2.victory_xp, x2.vehicle_xp)
        self.assertEqual(apply_daily_x2(base), x2)
        # Defeats never get daily x2.
        loss_base = calculate_rewards(won=False, damage=800, tier=5, kills=2, survived=False)
        loss_x2 = calculate_rewards(won=False, damage=800, tier=5, kills=2, survived=False, daily_x2=True)
        self.assertEqual(loss_x2, loss_base)

        with TemporaryDirectory() as tmp:
            store = AccountStore(Path(tmp))
            self.addCleanup(store.close)
            garage = GarageStore(store)
            self.assertEqual(garage.daily_x2_used(1, day=20000), ())
            garage.consume_daily_x2(1, 4609, day=20000)
            self.assertEqual(garage.daily_x2_used(1, day=20000), (4609,))
            self.assertEqual(garage.daily_x2_used(1, day=20001), ())
