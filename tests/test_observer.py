import struct
from types import SimpleNamespace
import unittest

from solbreaker.arena import Arena
from solbreaker.battle import arena_update, pb_blob, pb_int, spawn_message_parts


class TournamentObserverTests(unittest.TestCase):
    def setUp(self):
        accounts = [
            dict(id=1, nickname='Observer', team=1, observer_mode=2),
            dict(id=2, nickname='Fighter', team=2),
            dict(id=3, nickname='Eliminated', team=1),
        ]
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        self.arena = Arena(accounts, b'', terrain, now=1., solo=False)
        self.addCleanup(self.arena.close)
        self.arena.vehicle_for(3).health = 0
        self.observer = self.arena.players[1]
        self.fighter = self.arena.players[2]

    def test_spawn_binds_observed_vehicle_without_replacing_own_id(self):
        own = self.observer.vehicle_id
        target = self.fighter.vehicle_id
        set_own_id = b'\x13\xa6' + struct.pack('<I', own)
        set_observed = b'\x13\x41' + struct.pack('<I', target)
        forced_position = b'\x14' + struct.pack('<III6f', self.observer.avatar_id,
                                               self.arena.space_id, target, 0, 0, 0, 0, 0, 0)
        own_death = arena_update(6, pb_blob(6, pb_int(1, own) + pb_int(2, 0)))

        for include_owner_state in (True, False):
            with self.subTest(include_owner_state=include_owner_state):
                parts = spawn_message_parts(self.arena, self.observer,
                                            include_owner_state=include_owner_state)
                created = {struct.unpack_from('<I', part, 1)[0]: index
                           for index, part in enumerate(parts) if part.startswith(b'\x0a')}
                self.assertLess(parts.index(set_own_id), created[own])
                self.assertLess(max(created[own], created[target]), parts.index(set_observed))
                self.assertEqual(parts[parts.index(set_observed) + 1], forced_position)
                self.assertNotIn(own_death, parts)

        fighter_parts = spawn_message_parts(self.arena, self.fighter)
        self.assertIn(b'\x13\xa6' + struct.pack('<I', target), fighter_parts)
        self.assertFalse(any(part.startswith(b'\x13\x41') for part in fighter_parts))

    def test_spawn_does_not_bind_observed_vehicle_when_all_fighters_are_dead(self):
        self.arena.vehicle_for(2).health = 0
        parts = spawn_message_parts(self.arena, self.observer)
        self.assertFalse(any(part.startswith(b'\x13\x41') for part in parts))
