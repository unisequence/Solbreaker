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

    @staticmethod
    def _pb_fields(blob):
        out = []
        i = 0
        while i < len(blob):
            tag = 0
            shift = 0
            while True:
                b = blob[i]
                i += 1
                tag |= (b & 0x7f) << shift
                if not (b & 0x80):
                    break
                shift += 7
            fn, wt = tag >> 3, tag & 7
            if wt == 0:
                val = 0
                shift = 0
                while True:
                    b = blob[i]
                    i += 1
                    val |= (b & 0x7f) << shift
                    if not (b & 0x80):
                        break
                    shift += 7
                if val >= (1 << 63):
                    val -= (1 << 64)
            elif wt == 2:
                length = 0
                shift = 0
                while True:
                    b = blob[i]
                    i += 1
                    length |= (b & 0x7f) << shift
                    if not (b & 0x80):
                        break
                    shift += 7
                val = blob[i:i + length]
                i += length
            else:
                raise AssertionError(f'unexpected wire type {wt}')
            out.append((fn, val))
        return out

    def _decode_interactions(self, data):
        top = self._pb_fields(data)
        pub = dict(self._pb_fields(next(v for k, v in top if k == 8)))
        details_blobs = [v for k, v in top if k == 302]
        if not details_blobs:
            return pub, {}
        interactions = {}
        for fn, entry_blob in self._pb_fields(details_blobs[0]):
            self.assertEqual(fn, 1)
            entry = dict(self._pb_fields(entry_blob))
            interactions[entry[1]] = dict(self._pb_fields(entry[2]))
        return pub, interactions

    def test_results_populate_efficiency_interaction_details_and_damaged_count(self):
        # SB-26 respawn duel: 11,487 damage / 13 piercings / 3 kills against 1 enemy.
        attacker = dict(entity_id=200, account_id=2, name='Attacker', team=1, health=2000, max_health=2000,
                        shots=13, direct_hits=13, piercings=13, damage=11487, kills=3,
                        damage_received=1182, hits_received=6, piercings_received=6,
                        vehicle_type=42, killer=0, credits=0)
        victim = dict(entity_id=201, account_id=3, name='T29', team=2, health=1350, max_health=1350,
                      shots=12, direct_hits=6, piercings=6, damage=1182, kills=1,
                      damage_received=11487, hits_received=13, piercings_received=13,
                      vehicle_type=43, killer=200, credits=0)
        report = dict(vehicles=[attacker, victim], vehicle_id=200, team=1, arena_type=15, winner=0,
                      created=1, duration=300, bonus_type=2, reason='timeout', credits=0)
        pub, interactions = self._decode_interactions(results.protobuf(report))
        self.assertEqual(pub[17], 1)
        self.assertEqual(pub[18], 3)
        self.assertEqual(interactions, {201: {2: 0, 3: 13, 6: 13, 7: 11487}})

        # Non-lethal hit: damaged=1, kills=0, deathReason=-1 (not destroyed).
        non_lethal = dict(
            vehicles=[
                dict(attacker, entity_id=1200, shots=1, direct_hits=1, piercings=1, damage=730, kills=0,
                     damage_received=267, hits_received=1, piercings_received=1, killer=0),
                dict(victim, entity_id=1201, shots=8, direct_hits=1, piercings=1, damage=267, kills=0,
                     damage_received=730, hits_received=1, piercings_received=1, killer=0),
            ],
            vehicle_id=1200, team=1, arena_type=15, winner=0,
            created=1, duration=120, bonus_type=2, reason='timeout', credits=0,
        )
        pub, interactions = self._decode_interactions(results.protobuf(non_lethal))
        self.assertEqual(pub[17], 1)
        self.assertEqual(pub[18], 0)
        self.assertEqual(interactions, {1201: {2: -1, 3: 1, 6: 1, 7: 730}})

        # Zero damage / hits: no interactionDetails and no damaged count.
        zero = dict(
            vehicles=[
                dict(attacker, shots=0, direct_hits=0, piercings=0, damage=0, kills=0,
                     damage_received=0, hits_received=0, piercings_received=0, killer=0),
                dict(victim, shots=0, direct_hits=0, piercings=0, damage=0, kills=0,
                     damage_received=0, hits_received=0, piercings_received=0, killer=0),
            ],
            vehicle_id=200, team=1, arena_type=15, winner=0,
            created=1, duration=60, bonus_type=2, reason='timeout', credits=0,
        )
        pub, interactions = self._decode_interactions(results.protobuf(zero))
        self.assertNotIn(17, pub)
        self.assertEqual(interactions, {})

    def test_results_multi_enemy_and_explicit_interactions(self):
        own = dict(entity_id=200, account_id=1, name='Own', team=1, health=1000, max_health=1000,
                   shots=8, direct_hits=7, piercings=5, damage=2000, kills=1,
                   damage_received=0, hits_received=0, piercings_received=0,
                   vehicle_type=42, killer=0, credits=0)
        killed = dict(entity_id=201, account_id=2, name='E1', team=2, health=0, max_health=1500,
                      shots=0, direct_hits=0, piercings=0, damage=0, kills=0,
                      damage_received=1500, hits_received=5, piercings_received=4,
                      vehicle_type=43, killer=200, credits=0)
        chipped = dict(entity_id=202, account_id=3, name='E2', team=2, health=700, max_health=1500,
                       shots=0, direct_hits=0, piercings=0, damage=0, kills=0,
                       damage_received=800, hits_received=2, piercings_received=1,
                       vehicle_type=44, killer=0, credits=0)
        untouched = dict(entity_id=203, account_id=4, name='E3', team=2, health=1500, max_health=1500,
                         shots=0, direct_hits=0, piercings=0, damage=0, kills=0,
                         damage_received=0, hits_received=0, piercings_received=0,
                         vehicle_type=45, killer=0, credits=0)
        report = dict(vehicles=[own, killed, chipped, untouched], vehicle_id=200, team=1,
                      arena_type=15, winner=1, created=1, duration=120, bonus_type=2,
                      reason='extermination', credits=0)
        pub, interactions = self._decode_interactions(results.protobuf(report))
        self.assertEqual(pub[17], 2)
        self.assertEqual(set(interactions.keys()), {201, 202})
        self.assertEqual(interactions[201][2], 0)
        self.assertEqual(interactions[202][2], -1)
        self.assertEqual(interactions[201][7], 1500)
        self.assertEqual(interactions[202][7], 500)
        self.assertEqual(sum(v[3] for v in interactions.values()), 7)
        self.assertEqual(sum(v[6] for v in interactions.values()), 5)

        # Explicit interactions take precedence verbatim.
        own_explicit = dict(own, interactions={
            202: {'damage': 450, 'direct_hits': 2, 'piercings': 1, 'death_reason': -1, 'spotted': True},
        })
        pub, interactions = self._decode_interactions(results.protobuf(
            dict(report, vehicles=[own_explicit, killed, chipped, untouched])))
        self.assertEqual(pub[17], 1)
        self.assertEqual(interactions, {202: {1: 1, 2: -1, 3: 2, 4: 1, 6: 1, 7: 450}})
