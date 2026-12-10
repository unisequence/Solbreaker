import struct
import unittest
from types import SimpleNamespace

from solbreaker import battle as w
from solbreaker import battle_events
from solbreaker.arena import Arena
from solbreaker.armor import ArmorHit, ShotResult
from solbreaker.collision import Pose
from solbreaker.entities import Vehicle
from solbreaker.vehicle_data import Shell


def _make_shell(compact_id=0x12345):
    return Shell(
        compact_id=compact_id,
        caliber=122.0,
        damage=400.0,
        penetration=(250.0, 230.0),
        normalization=5.0,
        ricochet=70.0,
        speed=900.0,
        gravity=9.81,
        max_distance=720.0,
        kind='ARMOR_PIERCING',
    )


class HitMarksWireTest(unittest.TestCase):
    def test_hit_marks_message_encoding(self):
        marks = (
            (0x0102030405060708, 3, 0x00010203, 120, 35, 14),
            (0x1112131415161718, 0, 0x00040506, 80, 74, 2),
        )
        msg = w.hit_marks_message(5001, marks)
        expected_body = (
            bytes([2])
            + struct.pack('<QBIBBB', *marks[0])
            + struct.pack('<QBIBBB', *marks[1])
        )
        self.assertEqual(
            msg,
            b'\x12' + struct.pack('<I', 5001) + bytes([164, len(expected_body)]) + expected_body,
        )

    def test_create_vehicle_includes_property_6_when_marks_present(self):
        mark = (0x0102030405060708, 3, 0x00010203, 120, 35, 14)
        clean = w.create_vehicle({'nickname': 'T'}, b'\x01\x02', (0.0, 0.0, 0.0), entity_id=5001)
        marked = w.create_vehicle({'nickname': 'T'}, b'\x01\x02', (0.0, 0.0, 0.0), entity_id=5001,
                                  hit_marks=(mark,))
        self.assertEqual(len(marked) - len(clean), 1 + 1 + 16)
        self.assertIn(b'\x06\x01' + struct.pack('<QBIBBB', *mark), marked)


class HitMarksArenaTest(unittest.TestCase):
    def _dummy_arena(self):
        arena = object.__new__(Arena)
        return arena

    def test_record_hit_mark_maps_outcomes_and_caps_at_15(self):
        arena = self._dummy_arena()
        target = Vehicle(5002, None, 'Bot', 2, b'\x01', Pose((0.0, 0.0, 0.0), 0.0))
        shell = _make_shell(compact_id=0x00ab1234)
        hit = ArmorHit(
            distance=10.0,
            point=(0.0, 1.0, 0.0),
            normal=(0.0, 0.0, 1.0),
            part='hull',
            material=14,
            thickness=180.4,
            damage_factor=1.0,
        )
        cases = [
            ('ricochet', 0, 0),
            ('not_penetrated', 0, 1),
            ('penetrated', 0, 2),
            ('penetrated', 400, 3),
        ]
        for idx, (outcome, dmg, expected_result) in enumerate(cases):
            res = ShotResult(outcome=outcome, damage=dmg, hit=hit)
            snap = arena._record_hit_mark(target, 0x100 + idx, res, shell, (0.0, 0.0, -1.0), dmg)
            self.assertEqual(snap[-1], (0x100 + idx, expected_result, 0x00ab1234, 180, 0, 14))

        for idx in range(20):
            res = ShotResult(outcome='penetrated', damage=300, hit=hit)
            snap = arena._record_hit_mark(target, 0x200 + idx, res, shell, (0.0, 1.0, -1.0), 300)
        self.assertEqual(len(snap), 15)
        self.assertEqual(len(target.hit_marks), 15)
        self.assertEqual(snap[0][0], 0x200 + 5)
        self.assertEqual(snap[-1][0], 0x200 + 19)
        self.assertEqual(snap[-1][4], 45)

    def test_battle_events_emits_hit_marks_for_visible_and_hides_cloaked(self):
        shooter = Vehicle(5001, 1, 'Player', 1, b'\x01', Pose((0.0, 0.0, 0.0), 0.0))
        target = Vehicle(5002, None, 'Enemy', 2, b'\x01', Pose((0.0, 0.0, 0.0), 0.0))
        viewer = SimpleNamespace(account_id=1, vehicle_id=5001, team=1)
        arena = SimpleNamespace(vehicles={5001: shooter, 5002: target})
        mark = (0x0102030405060708, 3, 0x00010203, 120, 20, 14)
        ev = SimpleNamespace(
            kind='hit_marks',
            actor=5001,
            target=5002,
            client_actor=None,
            client_target=None,
            data={'marks': (mark,)},
        )

        out = battle_events.event_messages(arena, viewer, (ev,))
        self.assertEqual(out, w.hit_marks_message(5002, (mark,)))

        target.mad_cloaked = True
        hidden_out = battle_events.event_messages(arena, viewer, (ev,))
        self.assertEqual(hidden_out, b'')


if __name__ == '__main__':
    unittest.main()
