"""Wire fixtures for the pinned 11.22 Avatar and Vehicle readers."""

import struct
from unittest import TestCase

from solbreaker import battle, results


class BattleProtocolTests(TestCase):
    def test_native_results_include_the_actual_mode(self):
        own = dict(entity_id=200, account_id=1, name='Player', team=1, health=1, max_health=1,
                   shots=1, direct_hits=1, piercings=1, damage=1, kills=0, damage_received=0,
                   hits_received=0, piercings_received=0, vehicle_type=42, killer=0, credits=0)
        report = dict(vehicles=[own], vehicle_id=200, team=1, arena_type=15, winner=0,
                      created=1, duration=60, bonus_type=2, reason='timeout', credits=0)
        for mode, ident in (('encounter', 1), ('gravity', 24), ('mad_games', 8),
                            ('big_boss', 27), ('uprising', 23), ('sense_leakage', 21)):
            with self.subTest(mode=mode):
                data = results.protobuf(dict(report, battle_mode=mode))
                self.assertIn(battle.pb_int(6, 2) + battle.pb_int(9, ident), data)
        self.assertNotIn(battle.pb_int(6, 2) + battle.pb_int(9, 27), results.protobuf(report))

    def test_avatar_cell_with_ability_and_enemy_reload(self):
        # The u8 at Avatar+0xe8 precedes battlePoints. MSVC's alignment
        # padding before the u16 at +0xea does not appear on the wire.
        cell = battle.create_avatar_cell(7, 2, 3, [(0x12345678, 4)], enemy_reload=True)
        self.assertEqual(struct.unpack_from('<BH', cell), (6, len(cell) - 3))
        self.assertEqual(cell[3 + 36:], (
            b'\x02' + bytes(10) + b'\x00' + bytes(2) + b'\x03'
            + b'\x01\x78\x56\x34\x12\x04' + bytes(4) + b'\x01' + bytes(18)
        ))

    def test_avatar_private_property_ids(self):
        self.assertEqual(battle.uprising_elixir_message(0x1234), b'\x13\xb1\x34\x12')
        self.assertEqual(battle.boss_lives_message(4), b'\x13\xb2\x03')
        self.assertEqual(battle.uprising_offers_message([(0x12345678, 4)]),
                         b'\x13\xb3\x06\x01\x78\x56\x34\x12\x04')
        self.assertEqual(battle.uprising_respawn_time_message(2.), b'\x13\xb4\0\0\0\x40')
        self.assertEqual(battle.enemy_reload_visibility_message(True), b'\x13\xb5\x01')
        self.assertEqual(battle.gravity_traps_message([]), b'\x13\xb7\x01\x00')

    def test_avatar_reload_and_module_damage_methods(self):
        ready, delay = battle._pump_reload_parts(200, 8., 2., None, 1)
        self.assertEqual(ready, b'\x13\x47' + struct.pack('<IBf', 200, 0, 8.))
        self.assertEqual(delay, b'\x13\x47' + struct.pack('<IBf', 200, 4, 2.))
        self.assertEqual(battle.module_damage_message(200, 4, 34),
                         b'\x13\x4a' + struct.pack('<IBBI', 200, 4, 34, 0))

    def test_vehicle_methods_keep_their_own_numbering(self):
        self.assertEqual(battle.shooting_message(200), b'\x12\xc8\0\0\0\x3b\x01')
        self.assertEqual(battle.health_changed(200, 1111, 201),
                         b'\x12\xc8\0\0\0\x3c\x57\x04\xc9\0\0\0\0')
