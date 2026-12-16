"""Focused tests for the unified 6DOF Rapier3D tank physics core (`SOLBREAKER_PHYSICS_CORE=unified`)."""
import math
import os
import unittest
from unittest.mock import patch

import numpy as np

from solbreaker.arena import Arena
from solbreaker.collision import CircularZone, CollisionWorld, Destructible, Motion, Pose
from tools.physics_feel_bench import (
    BOX_FACES,
    BenchAssets,
    _box_vertices,
    _oriented_box,
    make_harness,
    make_terrain,
    step_arena,
)


class UnifiedPhysicsTests(unittest.TestCase):
    def setUp(self):
        self._env = patch.dict(os.environ, {'SOLBREAKER_PHYSICS_CORE': 'unified'})
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_parked_target_stays_outside_instead_of_clamping_to_map_corner(self):
        assets = BenchAssets()
        self.addCleanup(assets.close)
        arena, world, player, target = make_harness(assets, make_terrain())
        self.addCleanup(arena.close)
        arena._park_practice_target(target)
        parked = target.pose
        for _ in range(10):
            step_arena(arena, player, 0)
        self.assertIn(target.entity_id, world.suspended_entities)
        self.assertEqual(world.poses[target.entity_id], parked)
        self.assertEqual(target.pose, parked)

    def test_world_runs_without_pybullet_or_dynamic_body_handoffs(self):
        rv, rf = _oriented_box(
            center=(0.0, 0.85, -3.0),
            half_extents=(4.5, 1.2, 8.5),
            pitch=-math.radians(14.0),
            roll=math.radians(3.0),
            subdivide_z=4,
        )
        terrain = make_terrain()
        assets = BenchAssets(rv, rf)
        self.addCleanup(assets.close)
        arena, world, v1, _ = make_harness(assets, terrain, p1=(0.0, 0.0, -26.0))
        self.addCleanup(arena.close)

        self.assertIsNone(world.cid)
        self.assertIsNotNone(world._unified_physics)

        eid = v1.entity_id
        v1.speed = 14.5
        world.motion[eid].velocity = (0.0, 0.0, 14.5)

        saw_airborne = False
        saw_landed_after_air = False
        for _ in range(220):
            step_arena(arena, v1, 1)
            self.assertEqual(len(world.dynamic_bodies), 0)
            self.assertEqual(len(world.pending_dynamics), 0)
            if not world.motion[eid].grounded:
                saw_airborne = True
            elif saw_airborne:
                saw_landed_after_air = True

        self.assertTrue(saw_airborne)
        self.assertTrue(saw_landed_after_air)
        self.assertGreater(v1.pose.position[2], 20.0)
        self.assertGreater(v1.speed, 11.0)

    def test_high_drop_records_track_and_hull_fall_impacts(self):
        terrain = make_terrain()
        assets = BenchAssets()
        self.addCleanup(assets.close)
        arena, world, v1, _ = make_harness(assets, terrain, p1=(0.0, 0.0, 0.0))
        self.addCleanup(arena.close)

        eid = v1.entity_id
        # Drop from 14m nose-down so both tracks and hull nose take impact
        drop_pose = Pose((0.0, 14.0, 0.0), 0.0, math.radians(28.0), 0.0)
        world.relocate_training_body(eid, drop_pose, motion=Motion((0.0, -6.0, 2.0), False))
        v1.pose = drop_pose
        initial_hp = v1.health

        for _ in range(120):
            step_arena(arena, v1, 0)
            if world.motion[eid].grounded:
                break

        self.assertTrue(world.motion[eid].grounded)
        self.assertLess(v1.health, initial_hp)

    def test_breakable_prop_crushes_without_stopping_tank_and_restores_in_range(self):
        terrain = make_terrain()
        assets = BenchAssets()
        self.addCleanup(assets.close)
        assets.destructibles[42] = Destructible(
            42, 'fence', 3, 50, _box_vertices((-1.5, 0.0, 3.0), (1.5, 2.0, 4.0)), BOX_FACES
        )
        zone = CircularZone(0.0, 0.0, 60.0)
        world = CollisionWorld(
            assets,
            terrain,
            vehicles={200: Pose((0.0, 0.0, -2.0), 0.0), 201: Pose((30.0, 0.0, 30.0), 0.0)},
            collision_zone=zone,
            experimental_ground_impacts=True,
        )
        self.addCleanup(world.close)

        # Ray hits breakable prop before crush
        hit_before = world._static_ray((0.0, 1.0, -2.0), (0.0, 1.0, 10.0))
        self.assertIn(hit_before[0], world.object_bodies[42])

        world.motion[200].velocity = (0.0, 0.0, 12.0)
        for _ in range(45):
            world.move(12.0 / 60.0, 0.0, 200, dt=1.0 / 60.0)

        self.assertIn(42, world.destroyed)
        self.assertGreater(world.poses[200].position[2], 5.0)
        hit_after = world._static_ray((0.0, 1.0, -2.0), (0.0, 1.0, 10.0))
        self.assertEqual(hit_after[0], -1)

        # Move clear and restore range sector
        world.relocate_training_body(200, Pose((0.0, 0.0, 20.0), 0.0))
        restored = world.restore_range_sector(lambda pos: True)
        self.assertEqual(restored, (42,))
        self.assertNotIn(42, world.destroyed)
        hit_restored = world._static_ray((0.0, 1.0, -2.0), (0.0, 1.0, 10.0))
        self.assertGreater(hit_restored[0], 0)

    def test_overturned_hull_auto_recovers_after_timeout(self):
        terrain = make_terrain()
        assets = BenchAssets()
        self.addCleanup(assets.close)
        arena, world, v1, _ = make_harness(assets, terrain, p1=(0.0, 0.0, 0.0))
        self.addCleanup(arena.close)

        eid = v1.entity_id
        flipped = Pose((0.0, 2.2, 0.0), 0.5, 0.0, math.pi)
        world.relocate_training_body(eid, flipped, motion=Motion((0.0, 0.0, 0.0), False))
        v1.pose = flipped

        recovered = False
        for _ in range(210):  # 3.5s
            step_arena(arena, v1, 0)
            for ev in arena.drain_events():
                if ev.kind == 'auto_recovered' and ev.actor == eid:
                    recovered = True
            if recovered:
                break

        self.assertTrue(recovered)
        self.assertTrue(world.motion[eid].grounded)
        self.assertLess(abs(v1.pose.roll), 0.1)

    def test_tank_on_tank_ram_registers_damage_and_transfers_momentum(self):
        terrain = make_terrain()
        assets = BenchAssets()
        self.addCleanup(assets.close)
        arena, world, v1, v2 = make_harness(
            assets, terrain, p1=(0.4, 0.0, -18.0), p2=(0.0, 0.0, -6.0)
        )
        self.addCleanup(arena.close)

        v1.max_health = v1.health = 1500
        v2.max_health = v2.health = 1500
        v1.speed = 14.5
        world.motion[v1.entity_id].velocity = (0.0, 0.0, 14.5)
        initial_hp_2 = v2.health

        for _ in range(75):
            step_arena(arena, v1, 1, v2=v2, flags2=0)

        self.assertLess(v2.health, initial_hp_2)
        self.assertGreater(v2.pose.position[2], -5.0)


if __name__ == '__main__':
    unittest.main()
