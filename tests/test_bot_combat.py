"""Bounded combat inputs on a real navigation grid, without a live server."""
import math
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from solbreaker.bot_ai import BotDirector, TrainingBot
from solbreaker.bot_heatmap import DangerHeatmap
from solbreaker import uprising
from solbreaker.base_capture import BaseCapture, CapturePoint
from solbreaker.bot_navigation import Navigation
from solbreaker.collision import Pose


def vehicle(entity, team, position):
    return SimpleNamespace(entity_id=entity,team=team,pose=Pose(position,0.),
        speed=0.,flags=0,alive=True,account_id=None,reload_at=20.,burst_pending=False,
        ammo=10,pump_times=(),tracks={},gun=SimpleNamespace(yaw_limits=(-math.pi,math.pi),
            TURRET=(0.,1.5,0.),GUN=(0.,0.,0.),set_point=Mock()))


class CombatManeuverTests(unittest.TestCase):
    def test_passing_keeps_the_brake_when_an_ally_backs_into_the_stopping_distance(self):
        director, bot, ai, _ = self.scene(distance=70.)
        director.arena.vehicles[201] = vehicle(201, 1, (1., 0., 12.))
        director.navigation.footprints[201] = (.8, 1.6)
        ai.passing = (1.5, 0., 14.5)
        ai.passing_until = 8.
        bot.speed = 8.3
        director.arena._training_bot_braking_acceleration = lambda _: 3.5
        flags = ai.controls(bot.pose, ai.passing, 1., closing_speed=bot.speed,
                            braking_acceleration=3.5, stop_distance=.5)
        self.assertEqual(flags, 0)
        self.assertTrue(director._avoid(bot, ai.passing, flags, 1.) & ai.FORWARD)
        director.arena.vehicles[201].flags = ai.REVERSE
        ai.passing = (-4., 0., 14.5)
        self.assertEqual(director._avoid(bot, ai.passing, flags, 1.), ai.FORWARD | ai.LEFT)
        ai.passing = (1.5, 0., 14.5)
        self.assertEqual(director._avoid(bot, ai.passing, flags, 1.), 0)
        self.assertIsNone(ai.passing)

    def test_passing_keeps_the_brake_on_a_cross_slope_before_a_bank(self):
        director, bot, ai, _ = self.scene(distance=70.)
        ai.passing_until = 8.
        director.navigation.walkable[35:, :] = False
        director.navigation.heights[35:, :] = 2.
        director.navigation.actor_slopes[bot.entity_id] = .11
        bot.pose = Pose(bot.pose.position, 0., roll=.15)
        director.navigation._update_edges()
        director.arena._training_bot_braking_acceleration = lambda _: 3.5
        for speed, expected in ((8.3, 0), (0., ai.FORWARD)):
            ai.passing = (.5, 0., 14.5)
            bot.speed = speed
            flags = ai.controls(bot.pose, ai.passing, 1., closing_speed=speed,
                                braking_acceleration=3.5, stop_distance=.5)
            self.assertEqual(flags, expected)
            self.assertEqual(director._avoid(bot, ai.passing, flags, 1.), expected)
            self.assertEqual(ai.passing is None, speed > 0.)

    def test_support_to_stop_a_retreat_depends_on_whether_it_has_started(self):
        director, bot, ai, enemy = self.scene(distance=45.)
        ai.vehicle_class = 'mediumTank'
        director.arena.vehicles[301] = vehicle(301, 2, (2., 0., 48.))
        ai.visible.add(301)
        director.arena.vehicles[201] = vehicle(201, 1, (12., 0., 5.))

        def retreat(t):
            return director._drive_retreat(bot, ai, enemy.pose.position, t, 12.)

        self.assertIsNone(retreat(1.))
        ai.retreat_until = 1.5
        self.assertTrue(retreat(1.1) & ai.REVERSE)
        director.arena.vehicles[202] = vehicle(202, 1, (-12., 0., 5.))
        self.assertIsNone(retreat(1.2))
        ai.last_hit_at = 1.2
        self.assertTrue(retreat(1.3) & ai.REVERSE)
        ai.visible.remove(301)
        self.assertIsNone(retreat(1.4))

    def test_retreat_does_not_reverse_yaw_and_thrust_together_at_a_blind_bend(self):
        director, bot, ai, enemy = self.scene(distance=45.)
        ai.vehicle_class = 'heavyTank'
        director.arena.vehicles[301] = vehicle(301, 2, (2., 0., 48.))
        ai.visible.add(301)
        for eid in ai.visible:
            foe = director.arena.vehicles[eid]
            foe.pose = Pose(foe.pose.position, math.pi)
        bot.pose = Pose(bot.pose.position, -1.15)
        bot.speed = -.2
        bot.flags = director._drive_retreat(bot, ai, enemy.pose.position, 1., 12.)
        self.assertEqual(bot.flags, ai.REVERSE | ai.LEFT)
        director.navigation.walkable[16, :] = False
        director.navigation._update_edges()
        director._fan_scan_180 = lambda *a, **k: [(-1.5, 18.)]
        self.assertEqual(director._drive_retreat(bot, ai, enemy.pose.position, 1.1, 12.), ai.RIGHT)
        bot.pose = Pose(bot.pose.position, -.8)
        self.assertEqual(director._drive_retreat(bot, ai, enemy.pose.position, 1.12, 12.), ai.LEFT | ai.FORWARD)
        bot.pose = Pose(bot.pose.position, -1.15)
        bot.reload_at = 0.
        self.assertEqual(director._drive_retreat(bot, ai, enemy.pose.position, 1.15, 12.), ai.LEFT | ai.FORWARD)
        bot.reload_at = 20.
        third = director.arena.vehicles[302] = vehicle(302, 2, (.5, 0., 44.))
        third.pose = Pose(third.pose.position, math.pi)
        ai.visible.add(302)
        self.assertEqual(director._drive_retreat(bot, ai, enemy.pose.position, 1.2, 12.), ai.LEFT | ai.FORWARD)

    def test_idle_tank_off_the_grid_does_not_inherit_a_nearby_pocket(self):
        director, bot, ai, _ = self.scene()
        nav = director.navigation
        nav.walkable[18:29, 17:24] = False
        nav.walkable[21:28, 19:22] = True
        nav._update_edges()
        origin = bot.pose.position
        self.assertFalse(nav.walkable.flat[nav.node(origin)])
        self.assertFalse(nav.formation_component(nav.start_component(origin)))
        director._rear_clear = Mock(return_value=True)
        director._margin_escape = Mock(side_effect=AssertionError('off-grid recovery already checked'))
        dest = (.5, 0., 40.5)
        self.assertIsNone(director._check_anti_stall(bot, ai, dest, False, 1.))
        self.assertTrue(director._check_anti_stall(bot, ai, dest, False, 12.) & ai.REVERSE)

    def test_idle_tank_can_leave_a_pocket_with_internal_edges(self):
        director, bot, ai, _ = self.scene()
        nav = director.navigation
        nav.radius = 3.
        nav.walkable[18:29, 17:24] = False
        nav.walkable[21:28, 19:22] = True
        nav.walkable[20, 20] = True
        nav._update_edges()
        origin = bot.pose.position
        self.assertTrue(nav.pocket_dead_end(nav.node(origin)))
        self.assertFalse(nav.pocket_dead_end(nav.node((.5, 0., 2.5))))
        director.arena.world._static_rays = Mock(return_value=[(-1, 0, 1.)] * 3)
        dest = (.5, 0., 40.5)
        self.assertIsNone(director._margin_escape(bot, ai, 1.))
        self.assertIsNone(nav.request(bot.entity_id, origin, dest))
        self.assertIsNone(director._check_anti_stall(bot, ai, dest, False, 1.))
        self.assertIsNone(director._check_anti_stall(bot, ai, dest, False, 5.))
        self.assertEqual(director._check_anti_stall(bot, ai, dest, False, 12.), ai.FORWARD)
        goal = director._margin_escape(bot, ai, 12.2)
        self.assertAlmostEqual(goal[2], origin[2] + 3. * nav.radius)
        self.assertEqual(nav.start_component(goal), nav.start_component(dest))
        self.assertFalse(ai.recovery_replan)
        director.arena.world._static_rays.assert_called_once()

    def test_passing_releases_a_pullout_reserved_for_a_different_pair(self):
        director, bot, ai, enemy = self.scene(distance=90.)
        lead = director.arena.vehicles[201] = vehicle(201, 1, (.5, 0., 8.5))
        key = director.traffic.by_entity[201] = (201, 202)
        lease = director.traffic.leases[key] = SimpleNamespace(owner=202, yielder=201, phase='parking')
        ai.passing_until = 8.
        bot.speed = 6.
        for phase, speed, yaw, expected in (
                ('backout', 0., math.pi, ai.FORWARD), ('parking', 1., math.pi, ai.FORWARD),
                ('parking', 0., 0., ai.FORWARD), ('parking', 0., math.pi, 0), ('parked', 0., math.pi, 0)):
            lead.speed, lease.phase = speed, phase
            lead.pose = Pose(lead.pose.position, yaw)
            ai.passing = (.5, 0., 9.5)
            self.assertEqual(director._avoid(bot, enemy.pose.position, ai.FORWARD, 2.), expected)
            self.assertEqual(ai.passing is None, expected == 0)
            self.assertIs(director.traffic.leases[key], lease)
        ai.passing = (.5, 0., 9.5)
        bot.speed = .5
        self.assertEqual(director._avoid(bot, enemy.pose.position, ai.FORWARD, 2.), ai.FORWARD)

    def test_defender_can_switch_from_a_visible_low_target_to_a_feasible_shot(self):
        from solbreaker.aiming import GunAim

        director, bot, ai, enemy = self.scene(distance=18.)
        bot.gun = GunAim()
        director.arena.shell_for = lambda _: None
        bot.reload_at = 0.
        ai.vehicle_class = 'lightTank'
        capture = director.arena.base_capture = BaseCapture(CapturePoint(bot.pose.position, 24.))
        ai.visible_points[enemy.entity_id] = (.5, -4., 18.5)
        for eid, distance in ((301, 22.), (302, 45.)):
            other = director.arena.vehicles[eid] = vehicle(eid, 2, (.5, 0., distance))
            ai.known[eid] = (other.pose.position, .9)
        ai.visible.add(302)
        director._drive(bot, ai, .25)
        self.assertEqual(ai.target_id, enemy.entity_id)
        capture.blocked = True
        bot.reload_at = 2.
        director._drive(bot, ai, .5)
        self.assertEqual(ai.target_id, enemy.entity_id)
        bot.reload_at = 0.
        enemy.speed = 4.
        director._drive(bot, ai, .75)
        self.assertEqual(ai.target_id, enemy.entity_id)
        enemy.speed = 0.
        ai.vehicle_class = 'mediumTank'
        director._drive(bot, ai, .9)
        self.assertEqual(ai.target_id, enemy.entity_id)
        ai.vehicle_class = 'lightTank'
        director._drive(bot, ai, 1.)
        self.assertEqual(ai.target_id, 302)
        self.assertEqual((bot.gun.desired_yaw, bot.gun.desired_pitch), (0., 0.))
        ai.visible.remove(302)
        director._drive(bot, ai, 1.2)
        self.assertEqual(ai.target_id, enemy.entity_id)

    def test_passing_checks_only_reachable_hulls_and_keeps_the_nearest_one(self):
        director, bot, ai, _ = self.scene(distance=90.)
        for eid, distance in ((202, 7.), (203, -4.), (201, 7.)):
            director.arena.vehicles[eid] = vehicle(eid, 1, (.5, 0., distance))
        ai.passing = (.5, 0., 15.)
        ai.passing_until = 8.
        bot.speed = 2.
        director._traffic_bounds = Mock(wraps=director._traffic_bounds)
        director._avoid(bot, ai.passing, ai.FORWARD, 2.)
        self.assertEqual(ai.route_watch_entity, 201)
        self.assertEqual([x.args[1].entity_id for x in director._traffic_bounds.call_args_list], [202, 201])

    def test_new_capturer_can_occupy_a_previously_clear_passing_point(self):
        director, bot, ai, enemy = self.scene(distance=90.)
        lead = director.arena.vehicles[201] = vehicle(201, 1, (.5, 0., 8.5))
        capture = director.arena.base_capture = BaseCapture(CapturePoint(lead.pose.position, 6.))
        capture.advance({201: 1}, 2., 2.)
        ai.passing_until = 8.
        ai.passing = (.5, 0., 14.5)
        bot.speed = 4.
        director.arena._training_bot_braking_acceleration = lambda _: 3.
        self.assertEqual(director._avoid(bot, enemy.pose.position, ai.FORWARD, 2.), ai.FORWARD)
        ai.passing = (.5, 0., 9.5)
        capture.advance({201: 1, 300: 2}, .1, 2.1)
        self.assertEqual(director._avoid(bot, enemy.pose.position, ai.FORWARD, 2.1), ai.FORWARD)
        capture.advance({201: 1}, .1, 2.2)
        self.assertEqual(director._avoid(bot, enemy.pose.position, ai.FORWARD, 2.2), 0)
        self.assertIsNone(ai.passing)

    def test_pullout_protects_points_costlier_than_the_remaining_yield_time(self):
        for elapsed, keep in ((6., False), (25., True)):
            director, bot, ai, _ = self.scene()
            ally = vehicle(201, 1, (.5, 0., 10.5))
            ally.pose = Pose(ally.pose.position, -2.1)
            director.arena.vehicles[201] = ally
            driver = director.arena.training_bots[201] = TrainingBot(201)
            capture = director.arena.base_capture = BaseCapture(CapturePoint((9., 0., 10.5), 10.))
            capture.advance({201: 1}, elapsed, 30.)
            director._rear_clear = Mock(return_value=False)
            self.assertTrue(director.traffic.request(bot, ally, 30.))
            director.traffic.controls(ally, driver, 30.1)
            lease = director.traffic.leases[200, 201]
            self.assertEqual(lease.phase, 'parking')
            self.assertEqual(capture.point.contains(lease.parking_goal), keep)

    def test_sight_batch_keeps_the_first_clear_point_and_does_not_spot_a_wreck(self):
        import threading
        from solbreaker.unified_physics import UnifiedPhysics

        director, _, _, _ = self.scene()
        world = director.arena.world
        starts = [(0., 1., 2.), (1., 2., 3.), (2., 3., 4.)]
        centers = [(6., 1., 7.)] * 3
        parts = ((5., 1., 6.), (6., 2., 7.), (7., 2., 8.))
        groups = [parts, parts, ()]
        clear, blocked = (-1, 0, 1.), (1, 0, .5)
        trace = Mock(side_effect=[[clear, blocked, blocked], [blocked, clear, clear]])
        self.assertEqual(director._visible_samples(trace, starts, centers, groups), [0, 2, 1])
        self.assertEqual(trace.call_count, 2)

        def scan(handle, queries, indices, count):
            self.assertEqual(count, 3)
            for i, query in enumerate(queries):
                self.assertEqual(tuple(query.start), starts[i])
                self.assertEqual(tuple(map(tuple, query.ends[:query.count])), (centers[i], *groups[i]))
            indices[:] = [0, 2, 1]
            return 0

        engine = SimpleNamespace(_lock=threading.Lock(), handle=1, lib=SimpleNamespace())
        world._first_visible = lambda *args: UnifiedPhysics.first_visible(engine, *args)
        self.assertIsNone(world._first_visible(starts, centers, groups))
        engine.lib.solbreaker_unified_first_visible = scan
        before = director.stats['perception_rays']
        self.assertEqual(list(director._visible_samples(trace, starts, centers, groups)), [0, 2, 1])
        self.assertEqual(director.stats['perception_rays'] - before, 5)
        self.assertEqual(trace.call_count, 2)

    def test_perception_rays_preserve_hit_order_normals_and_visibility_cutoff(self):
        import threading
        from solbreaker.unified_physics import UnifiedPhysics

        starts = [(1., 2., 3.), (-3., -2., -1.)]
        ends = [(2., .1, -3.), (6., 1., 90.)]
        def cast(handle, rays, hits, count):
            self.assertEqual(count, 2)
            for i, hit in enumerate(hits):
                self.assertEqual(tuple(rays[i].start), starts[i])
                self.assertEqual(tuple(rays[i].end), ends[i])
                hit.body, hit.link = (12, -3) if i == 0 else (-1, -1)
                hit.fraction = .999 if i == 0 else 1.
                hit.point[:] = ends[i]
                hit.normal[:] = starts[i]
            return 0

        engine = SimpleNamespace(_lock=threading.Lock(), handle=1,
                                 lib=SimpleNamespace(solbreaker_unified_cast_rays=cast))
        self.assertEqual(UnifiedPhysics.cast_rays(engine, starts, ends),
                         [(12, -3, .999, ends[0], starts[0]), (-1, -1, 1., ends[1], starts[1])])
        self.assertEqual(UnifiedPhysics.cast_rays(engine, [], []), [])
        self.assertEqual(UnifiedPhysics.cast_rays(engine, starts, ends, visibility_only=True), bytes([1, 1]))

        def mask(handle, rays, visible, count):
            self.assertEqual(count, 2)
            self.assertEqual(tuple(rays[1].end), ends[1])
            visible[0], visible[1] = 0, 1
            return 0

        engine.lib.solbreaker_unified_visibility = mask
        self.assertEqual(UnifiedPhysics.cast_rays(engine, starts, ends, visibility_only=True), bytes([0, 1]))
        self.assertEqual(UnifiedPhysics.cast_rays(engine, starts, ends)[0][3], ends[0])

    def test_sight_samples_follow_turret_motion_pose_and_replaced_assets(self):
        director, _, _, enemy = self.scene()
        world = director.arena.world
        hull = ('hull', np.array([-1., 0., -3.]), np.array([1., 1., 3.]))
        turret = ('turret', np.array([0., 0., 0.]), np.array([2., 1., 1.]))
        bounds = (hull, turret)
        assets = SimpleNamespace(turret_node='turret', definition=SimpleNamespace(
            aiming=SimpleNamespace(turret_position=(0., 1., 0.))))
        world.assets_for = lambda _: assets
        world._component_bounds = lambda _: bounds
        enemy.gun.yaw = 0.
        first = director._visibility_points(enemy)
        enemy.gun.yaw = math.pi
        second = director._visibility_points(enemy)
        self.assertEqual(first[:-1], second[:-1])
        self.assertNotEqual(first[-1], second[-1])
        enemy.pose = Pose((3., 1., 9.), .7)
        self.assertNotEqual(second[0], director._visibility_points(enemy)[0])
        bounds = (hull,)
        self.assertAlmostEqual(director._visibility_points(enemy)[-1][1], 1.8)
        bounds = ()
        self.assertEqual(director._visibility_points(enemy), ())

    def test_passing_bot_brakes_for_an_ally_reversing_across_its_path(self):
        director, bot, ai, enemy = self.scene(distance=40.)
        ally = vehicle(201, 1, (4.5, 0., 10.))
        ally.pose = Pose(ally.pose.position, math.pi / 2)
        director.arena.vehicles[201] = ally
        director.navigation.footprints[201] = (.8, 1.6)
        bot.speed, ally.speed = 10., -6.
        ai.passing = (.5, 0., 16.)
        ai.passing_until = 8.
        self.assertEqual(director._avoid(bot, enemy.pose.position, ai.FORWARD, 1.), 0)
        self.assertEqual(ai.route_watch_entity, ally.entity_id)
        ally.speed = 6.
        self.assertEqual(director._avoid(bot, enemy.pose.position, ai.FORWARD, 1.2), ai.FORWARD)

    def test_route_join_keeps_first_index_on_map_edge_and_honours_exclusions(self):
        shape = (12, 12)
        nav = Navigation((0., 0., 12., 12.), np.zeros(shape), np.zeros(shape, bool), cell=1.)
        route = SimpleNamespace(path=(1, 0), points=(nav.point(1), nav.point(0)), reverse_index={1: 1, 0: 0})
        self.assertEqual(nav._nearest_route_index(route, (1., 0., .5)), 0)
        self.assertEqual(nav._nearest_route_index(route, (.99, 0., .5)), 1)
        self.assertIsNone(nav._nearest_route_index(route, (.5, 0., 6.)))
        self.assertEqual(nav.nearest(nav.point(0)), 0)
        self.assertEqual(nav.nearest(nav.point(0), blocked={0}), 1)
        self.assertIsNone(nav.nearest(nav.point(0), blocked={0}, rings=0))

    def test_funnel_rounds_a_grid_bend_only_with_valid_legs_and_uphill_budget(self):
        wall = np.zeros((4, 5), dtype=bool)
        wall[1, :2] = True
        nav = Navigation((0., 0., 5., 4.), np.zeros_like(wall, dtype=float), wall, cell=1.)
        start, end = nav.point(0), nav.point(7)
        route = nav.request(200, start, end)
        while not route.done:
            nav.step()
        self.assertEqual(route.path, (0, 1, 2, 7))
        self.assertFalse(nav.clear(start, end))
        bend, distance = nav.waypoint(route, start, 4.)
        self.assertNotIn(bend, route.route.points)
        self.assertLess(distance, route.route.remaining[0])
        self.assertTrue(nav.clear(start, bend) and nav.clear(bend, end))
        costs = bytearray([16] * (wall.size * 8))
        costs[4] = 255  # A steep diagonal at the origin.
        nav.actor_climb_costs[201] = bytes(costs)
        heavy = nav.request(201, start, end)
        while not heavy.done:
            nav.step()
        self.assertEqual(nav.waypoint(heavy, start, 4.)[0], nav.point(2))

    def test_following_target_does_not_replace_a_fresh_route_every_poll(self):
        director, bot, ai, enemy = self.scene(distance=140.)
        ai.visible.clear()
        nav = director.navigation

        def follow(now, distance):
            bot.pose = Pose((.5, 0., now * 5.), 0.)
            ai.known[enemy.entity_id] = ((.5, 0., distance + .5), now)
            director._drive(bot, ai, now)
            while nav.queue:
                nav.step()
            return nav.searches[bot.entity_id]

        first = follow(1., 140.)
        adjusted = follow(1.8, 130.)
        self.assertIsNot(adjusted, first)
        self.assertIs(follow(2.6, 120.), adjusted)
        changed = follow(3.4, 119.)
        self.assertIsNot(changed, adjusted)
        self.assertIsNot(follow(4.2, 95.), changed)

    def test_scout_prefers_passing_room_without_turning_a_lane_into_a_wall(self):
        shape = (7, 12)
        grid = Navigation((0., 0., 12., 7.), np.zeros(shape), np.zeros(shape, bool), cell=1.)
        narrow = np.zeros(shape, bool)
        narrow[3, 3:8] = True
        grid._price_tight_cells(narrow, [200])
        start, end = grid.point(37), grid.point(46)
        self.assertTrue(grid.clear(start, end))
        search = grid.request(200, start, end)
        while not search.done:
            grid.step()
        self.assertFalse(any(narrow.flat[node] for node in search.path))
        self.assertNotEqual(grid.waypoint(search, start, 4.)[0][2], start[2])
        self.assertGreater(search.route.effort_remaining[0], 9.)

    def test_clearance_follows_hull_from_request_to_steering_and_destruction(self):
        def wall(*spans):
            vertices, faces = [], []
            for x, low, high in spans:
                i = len(vertices)
                vertices.extend([(x, y, z) for y in (0., 4.) for z in (low, high)])
                faces.extend(((i, i+1, i+2), (i+2, i+1, i+3)))
            return SimpleNamespace(vertices=np.array(vertices), triangles=np.array(faces))

        scene = wall((47., 0., 31.6), (47., 38.4, 72.))
        scene.bounds = (0., 0., 96., 72.)
        scene.destructibles = {7: wall((67., 30., 42.))}
        lengths = {200: 2.5, 201: 3.3, 202: 4.8}

        def hull(eid):
            length = lengths[eid]
            shape = np.array([(-1.3, 0., -length), (1.3, 2., length)])
            return SimpleNamespace(tank_shapes=(('hull', shape),), turret_node=None, max_slope=.5)

        world = SimpleNamespace(assets=scene, assets_for=hull, _terrain_heights=lambda x, z: np.zeros_like(x))
        builder = Navigation.build(world, lengths)
        with self.assertRaises(StopIteration) as done:
            while True:
                next(builder)
        nav = done.exception.value
        scout, medium = nav.for_actor(200), nav.for_actor(201)
        self.assertLess(scout.radius, medium.radius)
        self.assertLess(medium.radius, nav.radius)
        start, gap, goal = (27., 0., 35.), (47., 0., 35.), (57., 0., 35.)
        self.assertTrue(scout.clear(start, goal))
        self.assertFalse(medium.clear(start, goal))
        self.assertFalse(nav.clear(start, goal))
        first = nav.request(200, start, goal)
        second = nav.request(202, start, goal)
        while nav.queue:
            self.assertLessEqual(nav.step(13), 13)
        self.assertIsNotNone(nav.waypoint(first, gap, 3.))
        self.assertFalse(second and second.path)
        self.assertNotIn(first.goal, nav.routes)

        director, bot, ai, _ = self.scene()
        director.navigation = nav
        bot.pose = Pose(gap, math.pi / 2)
        self.assertIsNone(director._margin_escape(bot, ai, 1.))
        self.assertTrue(director._rear_clear(bot))
        self.assertTrue(director.traffic._static_clear(bot, goal))
        self.assertEqual(director._avoid(bot, goal, ai.FORWARD, 1.), ai.FORWARD)
        prop = (67., 0., 35.)
        for grid in (scout, medium, nav):
            self.assertFalse(grid.clear(prop, prop))
        nav.refresh({7})
        for grid in (scout, medium, nav):
            self.assertTrue(grid.clear(goal, prop))
            self.assertEqual(grid.generation, 1)

    def test_budgeted_route_matches_reference_on_ramp_corner_and_cached_tail(self):
        # The fortification ends at a slope. A slower tank should prefer
        # the flat detour, even when a shorter route already exists.
        height = np.zeros((13, 25))
        height[6, 8:16] = .3
        wall = np.zeros_like(height, dtype=bool)
        wall[1:5, 12] = True
        grids = [Navigation((0., 0., 25., 13.), height, wall, cell=1.) for _ in range(2)]
        for nav in grids:
            nav.actor_climb_costs[201] = nav._uphill_costs(.08)
            nav.actor_climb_costs[203] = nav.actor_climb_costs[201]
        for eid, row, blocked in ((201, 6, ()), (203, 7, ()), (202, 5, (134,))):
            def start(nav):
                return nav.request(eid, (1.5, 0., row + .5), (23.5, 0., 6.5), blocked=blocked)

            a = start(grids[0])
            with patch('solbreaker.native_navigation.begin', return_value=None):
                b = start(grids[1])
            while grids[0].queue or grids[1].queue:
                self.assertEqual(grids[0].step(7), grids[1].step(7))
                self.assertEqual((a.expanded, a.done), (b.expanded, b.done))
            self.assertTrue(a.path)
            self.assertEqual(a.route, b.route)
            if eid == 201:
                self.assertFalse(any(height.flat[cell] for cell in a.path))
                self.assertGreater(a.route.effort_remaining[0], 22.)
        self.assertGreater(grids[0].stats['reused'], 0)

    def test_pitch_blocked_firing_move_can_leave_a_known_wrecks_turning_margin(self):
        director, bot, ai, _ = self.scene(distance=40.)
        wreck = director.arena.vehicles[301] = vehicle(301, 2, (.5, 0., -2.5))
        director.navigation.footprints[301] = (.8, 1.6)
        director.arena.world._static_rays.side_effect = lambda starts, ends: [(-1, 0, 1.)] * len(starts)
        bot.reload_at = 0.
        for i in range(5):
            ai.observe_pitch_limit(300, 1, i / 4.)
        ai.visible.add(301)
        self.assertIsNone(director._find_firing_position(bot, ai, 300, 1.))
        wreck.alive = False
        ai.visible.remove(301)
        ai.seen_obstacles.add(301)
        director._reposition_to_fire(bot, ai, 300, 1., 12.)
        self.assertIsNotNone(ai.firing_position)
        self.assertGreater(ai.firing_position.goal[2], bot.pose.position[2])
        director._reposition_to_fire(bot, ai, 300, 1.1, 12.)
        self.assertIsNotNone(ai.firing_position)
        clear = director._traffic_corridor_clear
        self.assertFalse(clear(bot, (.5, 0., -7.), leave_wreck=True))
        self.assertFalse(clear(bot, (.5, 0., .6), leave_wreck=True))

    def test_following_ally_does_not_cancel_a_clear_firing_move(self):
        director, bot, ai, enemy = self.scene(distance=45.)
        peer = director.arena.vehicles[201] = vehicle(201, 1, (.5, 0., 10.5))
        driver = director.arena.training_bots[201] = TrainingBot(201)
        director.navigation.footprints[201] = (.8, 1.6)
        peer.pose = Pose(peer.pose.position, math.pi / 2)
        peer.speed, peer.flags = 1., ai.FORWARD | ai.LEFT
        driver.firing_position = SimpleNamespace(goal=(6., 0., 10.), expires_at=5.)
        director.navigation.clear = Mock(return_value=False)
        self.assertEqual(director._avoid(bot, enemy.pose.position, ai.FORWARD, 1.), 0)
        self.assertFalse(director.traffic.by_entity)
        driver.firing_position.goal = (.5, 0., 1.)
        self.assertTrue(director.traffic.request(bot, peer, 1.1))

    def test_margin_rechecks_a_pocket_when_the_route_starts_on_another_bank(self):
        director, bot, ai, _ = self.scene()
        nav = director.navigation
        nav.walkable[19:22, 19:23] = False
        nav.walkable[20, 20:22] = True
        nav._update_edges()
        origin = bot.pose.position
        self.assertIsNone(director._margin_escape(bot, ai, 1.))
        route = nav.request(bot.entity_id, origin, (.5, 0., 40.5))
        self.assertNotEqual(nav.node(origin), route.start)
        rays = director.arena.world._static_rays = Mock(return_value=[(-1, 0, 1.)] * 3)
        self.assertIsNotNone(director._margin_escape(bot, ai, 2.))
        self.assertTrue(rays.called)
        nav.cancel(bot.entity_id)
        self.assertIsNone(director._margin_escape(bot, ai, 6.))

    def test_reload_waits_for_turning_room_before_leaving_a_shared_capture(self):
        director, bot, ai, _ = self.scene(distance=45.)
        ai.visible.clear()
        director.arena.base_capture = BaseCapture(CapturePoint(bot.pose.position))
        director.arena.base_capture.blocked = True
        bot.pose = Pose(bot.pose.position, math.pi / 2)
        director.arena.vehicles[201] = vehicle(201, 1, (3.8, 0., .5))
        director.navigation.footprints[201] = (.8, 1.6)
        director.navigation.waypoint = Mock(return_value=((.5, 0., 12.), 45.))
        director._drive(bot, ai, 1.)
        self.assertEqual(ai.order_kind, 'investigate')
        self.assertEqual(bot.flags, 0)
        director.arena.base_capture.blocked = False
        director._drive(bot, ai, 1.05)
        self.assertEqual(bot.flags, ai.LEFT)
        director.arena.base_capture.blocked = True
        bot.reload_at = 0.
        director._drive(bot, ai, 1.1)
        self.assertEqual(bot.flags, ai.LEFT)

    def test_pitch_blocked_capturer_only_moves_to_a_feasible_shot_inside_the_base(self):
        for radius, distance, contested in ((25., 50., False), (10., 50., False),
                                            (25., 20., False), (25., 50., True)):
            director, bot, ai, enemy = self.scene(distance=distance)
            point = CapturePoint(bot.pose.position, radius)
            director.arena.base_capture = BaseCapture(point)
            director.arena.base_capture.blocked = contested
            bot.reload_at = 0.
            ai.target_id = enemy.entity_id
            director.arena.world._static_rays.side_effect = lambda starts, ends: [(-1, 0, 1.)] * len(starts)
            director._pitch_excess_at = lambda bot, pos, aim: max(0., 12. - pos[2])
            for i in range(5):
                ai.observe_pitch_limit(enemy.entity_id, 1, i / 4.)
            director._drive(bot, ai, 1.)
            if radius == 25. and distance == 50. and not contested:
                self.assertIsNotNone(ai.firing_position)
                self.assertEqual(ai.firing_position.goal, (.5, 0., 12.5))
                self.assertTrue(bot.flags & ai.FORWARD)
            else:
                self.assertIsNone(ai.firing_position)
                self.assertEqual(bot.flags, 0)

    def test_margin_recovery_crosses_a_disconnected_patch_before_rejoining_ground(self):
        director, bot, ai, _ = self.scene()
        nav = director.navigation
        nav.walkable[19:22, 19:23] = False
        nav.walkable[20, 20:22] = True
        nav._update_edges()
        goal = ai.margin_goal = (.5, 0., 4.5)
        ai.margin_until = 3.
        self.assertEqual(director._margin_escape(bot, ai, 1.), goal)
        bot.pose = Pose((.5, 0., 2.5), 0.)
        self.assertIsNone(director._margin_escape(bot, ai, 2.))
        self.assertIsNone(ai.margin_goal)
        bot.pose = Pose((.5, 0., .5), 0.)
        ai.margin_goal = goal
        self.assertIsNone(director._margin_escape(bot, ai, 3.))

    def test_right_of_way_does_not_interrupt_an_outgoing_margin_escape(self):
        director, bot, ai, _ = self.scene()
        ally = vehicle(201, 1, (.5, 0., 10.5))
        director.arena.vehicles[201] = ally
        driver = director.arena.training_bots[201] = TrainingBot(201)
        driver.margin_goal, driver.margin_until = (4., 0., 12.5), 3.
        ally.pose = Pose(ally.pose.position, 1.)
        ally.speed, ally.flags = .7, ai.FORWARD | ai.LEFT
        traffic = director.traffic
        self.assertFalse(traffic.request(bot, ally, 1.))
        self.assertFalse(traffic.by_entity)
        self.assertEqual(ally.flags, ai.FORWARD | ai.LEFT)
        self.assertTrue(traffic.request(bot, ally, 3.))

    def test_stalled_detour_stops_braking_for_a_known_wreck_past_the_bend(self):
        director, bot, ai, _ = self.scene(distance=40.)
        wreck = vehicle(201, 1, (.5, 0., 10.5))
        wreck.alive = False
        director.arena.vehicles[201] = wreck
        nav = director.navigation
        nav.footprints[201] = (.8, 1.6)
        nav.clear = Mock(return_value=False)  # No direct pass across the bend.
        ai.route_bad_cells[nav.node(wreck.pose.position)] = 40.
        bend = (.5, 0., 8.)
        self.assertFalse(director._avoid(bot, bend, ai.FORWARD, 0.) & ai.FORWARD)
        nav.request(bot.entity_id, bot.pose.position, (8.5, 0., 18.5), blocked=ai.route_bad_cells)
        nav.step(1024)
        ai.route_watch_at = 0.
        self.assertFalse(director._avoid(bot, bend, ai.FORWARD, 1.) & ai.FORWARD)
        ai.route_watch_goal = nav.node((4.5, 0., 8.))
        self.assertFalse(director._avoid(bot, bend, ai.FORWARD, 2.) & ai.FORWARD)
        ai.route_watch_goal = nav.node(bend)
        ai.route_kind, ai.order_kind = 'combat', 'investigate'
        self.assertFalse(director._avoid(bot, bend, ai.FORWARD, 2.1) & ai.FORWARD)
        ai.route_kind = ai.order_kind
        self.assertEqual(director._avoid(bot, bend, ai.FORWARD, 2.15), ai.FORWARD)
        self.assertFalse(director._avoid(bot, (.5, 0., 14.), ai.FORWARD, 2.2) & ai.FORWARD)
        bot.speed = 10.
        self.assertFalse(director._avoid(bot, bend, ai.FORWARD, 3.) & ai.FORWARD)

    def test_casemate_can_finish_checking_a_blocked_lane_before_recovery(self):
        director, bot, ai, enemy = self.scene()
        bot.reload_at = 0.
        bot.gun.yaw_limits = (-.15, .15)
        ai.target_id = enemy.entity_id
        ai.stall_anchor, ai.stall_since = (.5, .5), 1.
        check = director._check_anti_stall
        for i in range(17):
            ai.observe_firing_lane(enemy.entity_id, True, 5. + i / 4)
        self.assertIsNone(check(bot, ai, enemy.pose.position, False, 9., threshold=8.))
        for i in range(1, 9):
            ai.observe_firing_lane(enemy.entity_id, True, 9. + i / 4)
        self.assertTrue(ai.firing_lane_blocked(enemy.entity_id, 11.))
        self.assertIsNotNone(check(bot, ai, enemy.pose.position, False, 11., threshold=8.))
        ai.stall_since = 6.
        ai.observe_firing_lane(enemy.entity_id, True, 14.)
        self.assertIsNotNone(check(bot, ai, enemy.pose.position, False, 14.1, threshold=8.))

    def test_stalled_casemate_aims_at_target_instead_of_waypoint(self):
        director, bot, ai, enemy = self.scene(distance=55.)
        ai.vehicle_class = 'AT-SPG'
        ai.set_difficulty('unicum')
        bot.gun.yaw_limits = (-.15, .15)
        bot.pose = Pose(bot.pose.position, .4)
        bot.reload_at = 0.
        director.enemy_reload_until[bot.team, enemy.entity_id] = 8.
        director.navigation.waypoint = Mock(return_value=((10., 0., 4.), 65.))
        bot.speed = 2.
        director._drive(bot, ai, 0.)
        self.assertTrue(ai.braking)
        self.assertEqual(bot.flags, 0)
        bot.speed = 0.
        director._drive(bot, ai, .1)
        self.assertEqual(bot.flags, 0)
        director._drive(bot, ai, 2.1)
        self.assertEqual(bot.flags, ai.LEFT)
        bot.pose = Pose(bot.pose.position, .05)
        director._drive(bot, ai, 2.2)
        self.assertEqual(bot.flags, 0)

    def test_routes_can_cross_crushable_sensors_but_not_solid_geometry(self):
        faces = np.array(((0, 1, 2), (0, 2, 3)), dtype=np.int32)
        fence = np.array(((-12., 0., 0.), (12., 0., 0.), (12., 2., 0.), (-12., 2., 0.)))
        prop = SimpleNamespace(vertices=fence, triangles=faces)
        assets = SimpleNamespace(bounds=(-12., -12., 12., 12.), vertices=fence + (0., 0., 7.),
                                 triangles=faces, destructibles={7: prop})
        hull = np.array(((-.5, -.2, -1.), (.5, 1.2, 1.)))
        actor = SimpleNamespace(tank_shapes=(('hull', hull),), turret_node=None, max_slope=.5)
        world = SimpleNamespace(assets=assets, assets_for=lambda eid: actor,
                                _terrain_heights=lambda x, z: np.zeros_like(x),
                                object_bodies={7: {101}}, destroyed=set())
        for backend in (None, object()):
            world._unified_physics = backend
            built = []
            for _ in Navigation.build(world, [200], built.append, defer_landmarks=True):
                pass
            nav, = built
            self.assertEqual(nav.start_component((1., 0., -5.)) == nav.start_component((1., 0., 3.)),
                             backend is not None)
            self.assertFalse(nav.clear((1., 0., 3.), (1., 0., 9.)))
            self.assertFalse(world.destroyed)
            nav.close()

    def test_margin_recovery_leaves_an_isolated_cell_for_connected_ground(self):
        director, bot, ai, _ = self.scene()
        nav = director.navigation
        nav.radius = 2.4
        nav.walkable[19:27, 19:22] = False
        nav.walkable[20, 20] = nav.walkable[25, 20] = True
        nav._update_edges()
        rays = director.arena.world._static_rays = Mock(return_value=[(-1, 0, 1.)] * 3)
        goal = director._margin_escape(bot, ai, 1.)
        self.assertIsNotNone(goal)
        self.assertAlmostEqual(goal[2], .5 + 3. * nav.radius)
        rays.return_value = [(1, 0, .4)] * 3
        self.assertIsNone(director._margin_escape(bot, ai, 6.))

    def test_turret_holds_a_shared_capture_without_pivoting_into_ally(self):
        director, bot, ai, enemy = self.scene(distance=45.)
        director.arena.base_capture = BaseCapture(CapturePoint(bot.pose.position))
        bot.pose = Pose(bot.pose.position, math.pi / 2)
        ally = vehicle(201, 1, (3.8, 0., .5))
        director.arena.vehicles[201] = ally
        director.navigation.footprints[201] = (.8, 1.6)
        director._drive(bot, ai, 1.)
        self.assertEqual(bot.flags, 0)
        self.assertEqual(ai.target_id, enemy.entity_id)
        bot.gun.yaw_limits = (-.15, .15)
        director._drive(bot, ai, 1.1)
        self.assertEqual(bot.flags, ai.LEFT)
        bot.gun.yaw_limits = (-math.pi, math.pi)
        ally.pose = Pose((8., 0., .5), 0.)
        director._drive(bot, ai, 1.2)
        self.assertEqual(bot.flags, ai.LEFT)

    def test_pullout_prefers_open_side_in_forward_cone(self):
        for yaw, blocked in ((-2.1, False), (-2.1, True), (-2.9, False)):
            director, bot, ai, _ = self.scene()
            ally = vehicle(201, 1, (.5, 0., 10.5))
            ally.pose = Pose(ally.pose.position, yaw)
            director.arena.vehicles[201] = ally
            driver = director.arena.training_bots[201] = TrainingBot(201)
            director._rear_clear = Mock(return_value=False)
            traffic = director.traffic
            if blocked:
                traffic._static_clear = lambda actor, point: point[0] > .5
            self.assertTrue(traffic.request(bot, ally, 1.))
            traffic.controls(ally, driver, 1.1)
            lease = traffic.leases[200, 201]
            self.assertEqual(lease.phase, 'parking')
            self.assertEqual(lease.parking_goal[0] > .5, blocked or yaw == -2.9)

    def test_isolated_front_can_patrol_a_second_sector_without_crossing_the_bank(self):
        from solbreaker.bot_heatmap import TacticalHeatmap

        director, bot, _, _ = self.scene()
        nav = director.navigation
        nav.walkable[70, :] = False
        nav._update_edges()
        spawn = bot.pose.position
        spawns = {1: (spawn,), 2: ((.5, 0., 150.),)}
        heat = TacticalHeatmap.build(nav, spawns, grid_n=24)
        scores = heat.class_maps[1, 'heavyTank']
        bank = heat.components == nav.start_component(spawn)
        front = np.where(bank, heat.best_world[..., 2], -np.inf).argmax()
        scores.fill(1.)
        scores.flat[front] = 100.
        plan = heat.plan_rollout(1, [(200, 'heavyTank', spawn)])[200]
        self.assertGreaterEqual(abs(plan.opening[0] - plan.contest[0]), 18.)
        self.assertLessEqual(abs(plan.opening[2] - plan.contest[2]), 9.)
        self.assertTrue(all(nav.start_component(p) == nav.start_component(spawn) for p in plan.as_tuple()))

    def test_scoring_capturer_keeps_the_last_chance_to_finish(self):
        director, bot, ai, enemy = self.scene(distance=75.)
        ai.visible.clear()
        ai.known[enemy.entity_id] = (enemy.pose.position, 70.)
        arena = director.arena
        arena.started, arena.battle_seconds = 1., 180.
        arena.base_capture = BaseCapture(CapturePoint((.5, 0., 12.)))
        arena.base_capture.advance({bot.entity_id: bot.team}, 15., 75.)
        orders = director.orders
        self.assertEqual(orders.select(bot, ai, 75.).kind, 'investigate')
        self.assertEqual(orders.select(bot, ai, 85.).kind, 'capture')
        ai.visible.add(enemy.entity_id)
        self.assertIsNone(orders.select(bot, ai, 85.1, enemy.entity_id))
        ai.visible.clear()
        arena.base_capture.advance({bot.entity_id: bot.team}, .8, 93.5)
        self.assertEqual(orders.select(bot, ai, 93.5).kind, 'capture')
        arena.base_capture.reset(bot.entity_id)
        self.assertEqual(orders.select(bot, ai, 94.).kind, 'investigate')
        ai.known[enemy.entity_id] = (enemy.pose.position, 177.)
        arena.base_capture.advance({bot.entity_id: bot.team}, 100., 177.)
        self.assertEqual(orders.select(bot, ai, 179.).kind, 'capture')

    def test_group_push_uses_a_seen_shot_and_aborts_on_a_second_contact(self):
        lead = vehicle(200, 1, (0., 0., 0.))
        wing = vehicle(201, 1, (17., 0., 0.))
        enemy = vehicle(300, 2, (0., 0., 50.))
        actors = {v.entity_id: v for v in (lead, wing, enemy)}
        drivers = {200: TrainingBot(200, vehicle_class='heavyTank'),
                   201: TrainingBot(201, vehicle_class='mediumTank')}
        for bot in (lead, wing):
            bot.health = bot.max_health = 1000
            bot.reload_at = 0.
            drivers[bot.entity_id].known[300] = (enemy.pose.position, 10.)
        arena = SimpleNamespace(vehicles=actors, training_bots=drivers, players={}, world=None)
        director = BotDirector(arena)
        director.navigation = Mock()
        director.orders.objective = Mock(return_value=None)
        director._maneuver_clear = Mock(return_value=True)
        director._traffic_corridor_clear = Mock(return_value=True)
        director._find_firing_position = Mock(return_value=(21., 0., 6.))
        director._avoid = Mock(side_effect=lambda bot, goal, flags, now: flags)

        director.observe_shot(enemy, 10.)
        director._update_team_pushes(10.)
        self.assertFalse(director.team_pushes)

        for ai in drivers.values():
            ai.visible.add(300)
        director.observe_shot(enemy, 10.25)
        director._update_team_pushes(10.25)
        push = director.team_pushes[1]
        self.assertEqual(set(push.goals), {200, 201})
        for bot in (lead, wing):
            ai = drivers[bot.entity_id]
            self.assertEqual(director._drive_team_push(bot, ai, 300, 10.25, 12.), 0)
            self.assertTrue(director._drive_team_push(bot, ai, 300, push.start, 12.) & ai.FORWARD)
            ai.known[300] = (enemy.pose.position, push.start)
        drivers[201].visible.add(301)
        director._update_team_pushes(push.start)
        self.assertFalse(director.team_pushes)

    def test_patrols_advance_without_sight_and_use_class_ranges(self):
        scout = vehicle(200, 1, (-15., 0., 0.))
        heavy = vehicle(201, 1, (0., 0., 0.))
        destroyer = vehicle(202, 1, (15., 0., 0.))
        enemy = vehicle(300, 2, (0., 0., 200.))
        controllers = {
            scout.entity_id: TrainingBot(scout.entity_id, vehicle_class='lightTank'),
            heavy.entity_id: TrainingBot(heavy.entity_id, vehicle_class='heavyTank'),
            destroyer.entity_id: TrainingBot(destroyer.entity_id, vehicle_class='AT-SPG'),
        }
        arena = SimpleNamespace(vehicles={v.entity_id: v for v in (scout, heavy, destroyer, enemy)},
                                training_bots=controllers, players={}, world=None,
                                _training_bot_braking_acceleration=lambda _: 12.)
        director = BotDirector(arena)
        scout_goal, heavy_goal, destroyer_goal = (
            director.patrol_goal(v, controllers[v.entity_id]) for v in (scout, heavy, destroyer))
        self.assertGreater(scout_goal[2], heavy_goal[2])
        self.assertGreater(heavy_goal[2], destroyer_goal[2])
        self.assertGreater(abs(scout_goal[0]), abs(heavy_goal[0]))
        self.assertGreater(controllers[destroyer.entity_id].STOP_DISTANCE,
                           controllers[heavy.entity_id].STOP_DISTANCE)
        for bot in scout, heavy, destroyer:
            director._drive(bot, controllers[bot.entity_id], 2.)
            self.assertTrue(bot.flags & TrainingBot.FORWARD)
            bot.gun.set_point.assert_not_called()

    def test_shared_spot_is_a_route_hint_not_a_clear_shot(self):
        director, bot, ai, enemy = self.scene(distance=180.)
        director.arena.team_spotting = True
        director.arena.world._static_rays = lambda starts, ends: [(0, 0, .3)] * len(starts)
        director._perceive((bot.entity_id,), 1.)
        self.assertEqual(ai.known, {enemy.entity_id: (enemy.pose.position, 1.)})
        self.assertFalse(ai.visible)
        self.assertEqual(director.orders.select(bot, ai, 1.).kind, 'investigate')
        enemy.mad_unspotted = True
        enemy.pose = Pose((2., 0., 80.), 0.)
        director._perceive((bot.entity_id,), 2.)
        self.assertFalse(ai.known)
        self.assertEqual(director.orders.select(bot, ai, 2.).goal, (.5, 0., 180.5))

    def test_patrol_takes_a_checked_detour_while_the_path_is_pending(self):
        director, bot, ai, _ = self.scene(distance=100.)
        base = np.zeros((200, 40), dtype=bool)
        base[25, 18:23] = True
        nav = director.navigation = Navigation(
            (-20., -20., 20., 180.), np.zeros_like(base, dtype=float), base, cell=1., radius=1.8)
        ai.known.clear()
        ai.visible.clear()

        director._drive(bot, ai, 1.)
        self.assertFalse(nav.searches[bot.entity_id].done)
        self.assertFalse(nav.clear(bot.pose.position, (.5, 0., 18.5)))
        step, _, _, _ = ai.approach_ground
        self.assertTrue(nav.clear(bot.pose.position, step))
        self.assertNotEqual(step[0], bot.pose.position[0])
        self.assertTrue(bot.flags & (ai.FORWARD | ai.LEFT | ai.RIGHT))

    def test_a_sighting_interrupts_regroup_and_leaders_do_not_turn_back(self):
        director, bot, ai, enemy = self.scene(distance=180.)
        ally = vehicle(201, 1, (.5, 0., 200.))
        director.arena.vehicles[ally.entity_id] = ally
        ai.known.clear()
        ai.visible.clear()

        self.assertIsNone(director.orders.select(bot, ai, 1.))
        order = director.orders.select(bot, ai, 1. + director.orders.ISOLATION_SECONDS)
        self.assertEqual(order.kind, 'regroup')

        ai.known[enemy.entity_id] = (enemy.pose.position, 8.)
        self.assertEqual(director.orders.select(bot, ai, 8.).kind, 'investigate')
        self.assertFalse(director.orders.states[bot.entity_id].regrouping)

        ai.known.clear()
        director.orders.states.clear()
        bot.pose = Pose((.5, 0., 310.), 0.)
        self.assertIsNone(director.orders.select(bot, ai, 10.))
        self.assertIsNone(director.orders.select(bot, ai, 10. + director.orders.ISOLATION_SECONDS))

    def test_blocked_loaded_bot_uses_a_clear_firing_position_for_its_class(self):
        for kind, forward, lateral in (('lightTank', 5., 15.), ('mediumTank', 4., 12.),
                                      ('heavyTank', 9., 5.), ('AT-SPG', 0., 7.)):
            with self.subTest(kind=kind):
                director, bot, ai, enemy = self.scene()
                bot.reload_at = 0.
                ai.vehicle_class = kind
                rays = director.arena.world._static_rays
                rays.side_effect = lambda starts, ends: [(1, 0, .5) if x < .5 else (-1, 0, 1.)
                                                        for x, _, _ in starts]
                director._drive(bot, ai, 0.)
                for i in range(24):
                    ai.observe_firing_lane(enemy.entity_id, True, i / 4)
                director._drive(bot, ai, 5.75)
                self.assertIsNone(ai.firing_position)
                rays.assert_not_called()

                ai.observe_firing_lane(enemy.entity_id, True, 6.)
                director._drive(bot, ai, 6.)
                self.assertEqual(ai.firing_position.goal, (.5 + lateral, 0., .5 + forward))
                self.assertTrue(bot.flags & (ai.FORWARD | ai.RIGHT))
                self.assertEqual(director.stats['firing_repositions'], 1)
                self.assertLessEqual(len(rays.call_args.args[0]), 4)

                ai.observe_firing_lane(enemy.entity_id, False, 6.1)
                ai.sight_confirmed(enemy.entity_id, True, 6.1)
                director._drive(bot, ai, 6.2)
                self.assertEqual(bot.flags, 0)
                self.assertIsNone(ai.firing_position)

    def test_clear_or_stale_shot_samples_cannot_trigger_a_move(self):
        director, bot, ai, enemy = self.scene()
        bot.reload_at = 0.
        for i in range(25):
            ai.observe_firing_lane(enemy.entity_id, True, i / 4)
        self.assertTrue(ai.firing_lane_blocked(enemy.entity_id, 6.))
        self.assertFalse(ai.firing_lane_blocked(enemy.entity_id, 7.))
        ai.observe_firing_lane(enemy.entity_id, True, 7.)
        self.assertFalse(ai.firing_lane_blocked(enemy.entity_id, 7.))
        ai.observe_firing_lane(enemy.entity_id, False, 7.25)
        self.assertFalse(ai.firing_lane_blocked(enemy.entity_id, 7.25))

    def test_one_bot_tries_a_finisher_only_after_seeing_the_flanker(self):
        director, bot, ai, enemy = self.scene(distance=28.)
        arena = director.arena
        arena.shell_for = lambda _: SimpleNamespace(damage=300., max_distance=500.)
        arena.gun_destroyed = lambda _: False
        bot.reload_at = 0.
        enemy.health = 900
        flanker = vehicle(301, 2, (30.5, 0., 30.5))
        # A remembered or shared contact has no readable health in this test.
        arena.vehicles[301] = flanker
        ai.known[301] = (flanker.pose.position, 0.)
        ai.finisher_random = Mock()
        ai.finisher_random.random.return_value = .1
        director._drive(bot, ai, 1.)
        self.assertEqual(ai.target_id, enemy.entity_id)
        ai.finisher_random.random.assert_not_called()

        flanker.health = 120
        ai.visible.add(301)
        director._drive(bot, ai, 2.)
        self.assertEqual(ai.target_id, flanker.entity_id)
        self.assertEqual(director.stats['finisher_switches'], 1)

        teammate = vehicle(202, 1, bot.pose.position)
        teammate.reload_at = 0.
        partner = TrainingBot(teammate.entity_id)
        partner.visible = {enemy.entity_id, flanker.entity_id}
        candidates = [(v.entity_id, v.pose.position) for v in (enemy, flanker)]
        self.assertEqual(director._finisher_target(teammate, partner, candidates, enemy.entity_id, 2.1),
                         enemy.entity_id)
        ai.visible.remove(301)
        director._drive(bot, ai, 2.2)
        self.assertEqual(ai.target_id, enemy.entity_id)
        self.assertNotIn(bot.team, director.finishers)

    def test_finisher_chance_has_a_team_cooldown(self):
        director, bot, ai, enemy = self.scene(distance=28.)
        director.arena.shell_for = lambda _: SimpleNamespace(damage=300., max_distance=500.)
        director.arena.gun_destroyed = lambda _: False
        bot.reload_at = 0.
        enemy.health = 900
        flanker = vehicle(301, 2, (30.5, 0., 30.5))
        flanker.health = 100
        director.arena.vehicles[301] = flanker
        ai.known[301] = (flanker.pose.position, 0.)
        ai.visible.add(301)
        ai.finisher_random = Mock()
        ai.finisher_random.random.side_effect = [.9, .1]

        for now in (1., 1.2, 8.9):
            director._drive(bot, ai, now)
            self.assertEqual(ai.target_id, enemy.entity_id)
        ai.finisher_random.random.assert_called_once()
        director._drive(bot, ai, 9.)
        self.assertEqual(ai.target_id, flanker.entity_id)

    def scene(self, entity=200, distance=24.):
        ai=TrainingBot(entity, 'normal')
        bot=vehicle(entity,1,(.5,0.,.5))
        enemy=vehicle(300,2,(.5,0.,.5+distance))
        world=SimpleNamespace(motion={},destroyed=set(),
            _static_rays=Mock(side_effect=AssertionError('Combat jink cast a world ray')))
        arena=SimpleNamespace(vehicles={entity:bot,300:enemy},training_bots={entity:ai},
            world=world,players={},step_count=0,recon=None,sense_lobby=False,
            _training_bot_braking_acceleration=lambda _:12.,
            _training_bot_closing_speed=lambda *_:0.)
        director=BotDirector(arena)
        director.navigation=Navigation((-20.,-20.,20.,180.),np.zeros((200,40)),
            np.zeros((200,40),dtype=bool),cell=1.,radius=1.8)
        director.navigation.footprints={entity:(.8,1.6),300:(.8,1.6)}
        ai.known={300:(enemy.pose.position,0.)};ai.visible={300}
        ai.next_cover_check=math.inf
        return director,bot,ai,enemy

    def move(self, director, bot, ai, enemy, now, eligible=True):
        return director._maneuver(bot,ai,enemy.pose.position,enemy.entity_id,eligible,now,12.)

    def start(self, director, bot, ai, enemy):
        self.assertIsNone(self.move(director,bot,ai,enemy,0.))
        flags=self.move(director,bot,ai,enemy,1.4)
        self.assertTrue(flags & (ai.FORWARD|ai.REVERSE))
        return flags

    def test_short_forward_reverse_inputs_at_close_and_distant_ranges(self):
        for entity in (200,201):
            for distance in (24.,80.,150.):
                with self.subTest(entity=entity,distance=distance):
                    director,bot,ai,enemy=self.scene(entity,distance)
                    pose=bot.pose
                    with patch.object(director.navigation,'request',side_effect=AssertionError('A*')):
                        flags=self.start(director,bot,ai,enemy)
                    self.assertIs(bot.pose,pose)
                    self.assertEqual(flags & (ai.FORWARD|ai.REVERSE),
                                     ai.FORWARD if entity%2 else ai.REVERSE)
                    self.assertGreaterEqual(math.dist(pose.position,ai.maneuver_goal),2.4-1e-9)
                    self.assertLessEqual(math.dist(pose.position,ai.maneuver_goal),3.6+1e-9)
                    self.assertLessEqual(abs(ai.maneuver_heading-pose.yaw),.18)
                    # The drivetrain reverses steering when backing.
                    physical_turn=(bool(flags&ai.RIGHT)-bool(flags&ai.LEFT))*ai.maneuver_direction
                    self.assertGreater(physical_turn*(ai.maneuver_heading-pose.yaw),0.)
                    self.assertEqual(director.stats['combat_moves'],1)

    def test_arrival_holds_aim_then_changes_translation_without_fast_oscillation(self):
        director,bot,ai,enemy=self.scene()
        self.start(director,bot,ai,enemy)
        first_direction=ai.maneuver_direction
        bot.pose=Pose(ai.maneuver_goal,ai.maneuver_heading)
        self.assertEqual(self.move(director,bot,ai,enemy,1.5),0)
        self.assertIsNone(ai.maneuver_goal)
        for now in (1.6,2.,2.7):
            self.assertEqual(self.move(director,bot,ai,enemy,now),0)
        self.assertIsNone(self.move(director,bot,ai,enemy,3.2))
        flags=self.move(director,bot,ai,enemy,4.4)
        self.assertTrue(flags & ai.FORWARD)
        self.assertEqual(ai.maneuver_direction,-first_direction)
        self.assertEqual(director.stats['combat_moves'],2)

    def test_braking_uses_real_speed_and_releases_before_destination(self):
        director,bot,ai,enemy=self.scene()
        self.start(director,bot,ai,enemy)
        heading=ai.maneuver_heading;direction=ai.maneuver_direction
        gx,gy,gz=ai.maneuver_goal
        bot.pose=Pose((gx-math.sin(heading)*direction,gy,gz-math.cos(heading)*direction),heading)
        bot.speed=2.*direction
        self.assertEqual(self.move(director,bot,ai,enemy,1.5),0)
        self.assertIsNone(ai.maneuver_goal)

    def test_reload_completion_and_burst_never_postpone_the_gun(self):
        for burst in (False,True):
            with self.subTest(burst=burst):
                director,bot,ai,enemy=self.scene()
                self.start(director,bot,ai,enemy)
                sighted=(enemy.entity_id,.1);aim=(enemy.entity_id,20.,(.1,0.,.1))
                ai.sighted=sighted;ai.aim=aim;ai.next_shot_check=1.6
                bot.reload_at=20. if burst else 2.
                bot.burst_pending=burst
                self.assertEqual(self.move(director,bot,ai,enemy,1.5),0)
                self.assertIs(ai.sighted,sighted);self.assertIs(ai.aim,aim)
                self.assertEqual(ai.next_shot_check,1.6)
                bot.reload_at=0.
                for now in (3.,6.,10.):
                    self.assertIsNone(self.move(director,bot,ai,enemy,now))
                self.assertEqual(director.stats['combat_moves'],1)

    def test_short_reload_and_fast_approach_do_not_start_a_jink(self):
        for reload_at,speed in ((0.,0.),(2.,0.),(20.,4.)):
            with self.subTest(reload_at=reload_at,speed=speed):
                director,bot,ai,enemy=self.scene()
                bot.reload_at=reload_at;bot.speed=speed
                self.move(director,bot,ai,enemy,0.)
                self.assertIsNone(self.move(director,bot,ai,enemy,1.4))
                self.assertEqual(director.stats['combat_moves'],0)

    def test_static_grid_climb_masks_and_learned_cells_all_reject_unsafe_moves(self):
        for barrier in ('static','climb','learned'):
            with self.subTest(barrier=barrier):
                director,bot,ai,enemy=self.scene()
                nav=director.navigation
                if barrier=='static':
                    nav.walkable[:]=False
                    nav.walkable.ravel()[nav.node(bot.pose.position)]=True
                elif barrier=='climb':
                    nav.actor_climb_edges[bot.entity_id]=np.zeros(nav.nx*nav.nz,dtype=np.uint8)
                else:
                    ai.route_bad_cells[nav.node(bot.pose.position)]=10.
                self.move(director,bot,ai,enemy,0.)
                self.assertIsNone(self.move(director,bot,ai,enemy,1.4))
                self.assertEqual(director.stats['combat_moves'],0)
                self.assertEqual(director.stats['combat_blocked'],1)
                checks=director.stats['combat_corridor_checks']
                self.assertLessEqual(checks,2)
                self.move(director,bot,ai,enemy,1.5)
                self.assertEqual(director.stats['combat_corridor_checks'],checks)

    def test_known_hulls_reject_reverse_without_reading_hidden_opponents(self):
        for knowledge in ('ally','visible','wreck','hidden'):
            with self.subTest(knowledge=knowledge):
                director,bot,ai,enemy=self.scene()
                obstacle=vehicle(400,1 if knowledge=='ally' else 2,(.5,0.,-4.5))
                director.arena.vehicles[400]=obstacle
                if knowledge=='visible':ai.visible.add(400)
                if knowledge=='wreck':
                    obstacle.alive=False;ai.seen_obstacles.add(400)
                flags=self.start(director,bot,ai,enemy)
                self.assertEqual(flags & (ai.FORWARD|ai.REVERSE),
                                 ai.REVERSE if knowledge=='hidden' else ai.FORWARD)

    def test_new_ally_in_cached_corridor_stops_on_the_next_decision(self):
        director,bot,ai,enemy=self.scene()
        self.start(director,bot,ai,enemy)
        checks=director.stats['combat_corridor_checks']
        director.arena.vehicles[400]=vehicle(400,1,(.5,0.,-4.5))
        self.assertEqual(self.move(director,bot,ai,enemy,1.41),0)
        self.assertEqual(director.stats['combat_corridor_checks'],checks)
        self.assertEqual(director.stats['combat_blocked'],1)

    def test_static_clearance_is_cached_and_invalidated_by_navigation_generation(self):
        director,bot,ai,enemy=self.scene()
        self.start(director,bot,ai,enemy)
        for now in (1.45,1.5,1.6,1.7):
            self.assertTrue(self.move(director,bot,ai,enemy,now)&ai.REVERSE)
        self.assertEqual(director.stats['combat_corridor_checks'],1)
        self.move(director,bot,ai,enemy,1.8)
        self.assertEqual(director.stats['combat_corridor_checks'],2)
        director.navigation.generation+=1
        self.move(director,bot,ai,enemy,1.81)
        self.assertEqual(director.stats['combat_corridor_checks'],3)
        self.assertEqual(director.navigation.stats['requests'],0)
        director.arena.world._static_rays.assert_not_called()

    def test_lost_or_changed_threat_resets_the_entire_impulse(self):
        director,bot,ai,enemy=self.scene()
        self.start(director,bot,ai,enemy)
        self.assertIsNone(self.move(director,bot,ai,enemy,1.5,eligible=False))
        self.assertIsNone(ai.maneuver_goal);self.assertIsNone(ai.maneuver_target)
        self.assertEqual(ai.maneuver_stable_until,0.)
        self.assertIsNone(self.move(director,bot,ai,enemy,1.6))
        replacement=vehicle(301,2,(.5,0.,30.))
        self.assertIsNone(self.move(director,bot,ai,replacement,2.5))
        self.assertEqual(ai.maneuver_target,301)
        self.assertEqual(director.stats['combat_moves'],1)

    def test_close_contact_far_range_and_broadside_do_not_start(self):
        for distance,yaw in ((8.,0.),(200.,0.),(24.,math.pi/2)):
            with self.subTest(distance=distance,yaw=yaw):
                director,bot,ai,enemy=self.scene(distance=distance)
                bot.pose=Pose(bot.pose.position,yaw)
                self.assertIsNone(self.move(director,bot,ai,enemy,0.))
                self.assertIsNone(self.move(director,bot,ai,enemy,2.))
                self.assertEqual(director.stats['combat_corridor_checks'],0)

    def test_drive_integrates_local_input_without_global_route_requests(self):
        director,bot,ai,enemy=self.scene(distance=80.)
        ai.order_kind='combat';ai.maneuver_target=enemy.entity_id;ai.next_maneuver=.5
        with patch.object(director.navigation,'request',side_effect=AssertionError('A*')):
            director._drive(bot,ai,1.4)
        self.assertTrue(bot.flags&ai.REVERSE)
        self.assertEqual(director.stats['combat_moves'],1)
        self.assertIsNone(ai.check_at)
        self.assertEqual(ai.route_watch_pause_at,1.4)

    def test_reload_cover_backs_out_without_routing_the_nose_toward_cover(self):
        director,bot,ai,enemy=self.scene(distance=20.)
        ai.next_cover_check=0.
        bot.reload_at=4.
        director.arena.world._static_rays.side_effect=lambda starts,ends:[(1,None,.5)]*len(starts)
        with patch.object(director.navigation,'request',side_effect=AssertionError('Cover requested A*')):
            director._drive(bot,ai,0.)
            self.assertEqual(bot.flags,ai.REVERSE)
            self.assertLess(ai.cover_goal[2],bot.pose.position[2])
            self.assertEqual(director.stats['cover_moves'],1)
            # Feed the next observed pose; physical motion is exercised by
            # the real-arena acceptance scenario, not synthesized here.
            bot.pose=Pose((.5,0.,-1.5),0.)
            bot.speed=-1.
            director._drive(bot,ai,2.2)
            self.assertEqual(bot.flags,ai.REVERSE)
            bot.speed=0.
            director._drive(bot,ai,4.1)
            self.assertIsNone(ai.cover_goal)
            self.assertEqual(bot.flags,0)
            self.assertEqual(bot.reload_at,4.)

    def test_drum_stays_in_cover_without_sight_then_returns_for_the_shot(self):
        director, bot, ai, enemy = self.scene(distance=20.)
        ai.next_cover_check = 0.
        bot.clip, bot.reload_kind, bot.reload_at = 0, 'reload', 17.
        director.arena.world._static_rays.side_effect = lambda starts, ends: [(1, 0, .5)] * len(starts)
        origin = bot.pose.position
        with patch.object(director.navigation, 'request', side_effect=AssertionError('Cover requested A*')):
            director._drive(bot, ai, 0.)
            self.assertEqual(bot.flags, ai.REVERSE)
            self.assertEqual(ai.peek_origin, origin)
            bot.pose = Pose(ai.cover_goal, 0.)
            ai.visible.clear()
            director._drive(bot, ai, 2.)
            self.assertIsNone(ai.cover_goal)
            self.assertEqual(bot.flags, 0)
            director._drive(bot, ai, 9.)
            self.assertEqual(bot.flags, 0)
            # The last contact already expired. Only our own firing position remains.
            ai.known.clear()
            director._drive(bot, ai, 15.8)
            self.assertEqual(bot.flags, 0)
            self.assertEqual(ai.peek_origin, origin)
            director._drive(bot, ai, 16.)
            self.assertEqual(bot.flags, ai.FORWARD)
            self.assertEqual(director.stats['peek_ticks'], 1)
            # Reload can finish a few metres before the tank reaches its
            # firing position. A fresh drum must still finish the peek.
            bot.clip, bot.reload_kind, bot.reload_at = 3, 'interval', 0.
            director._drive(bot, ai, 17.)
            self.assertEqual(bot.flags, ai.FORWARD)
            bot.pose = Pose(origin, 0.)
            director._drive(bot, ai, 17.2)
            self.assertEqual(bot.flags, 0)
            self.assertIsNone(ai.peek_origin)
            self.assertEqual(bot.clip, 3)

    def test_empty_autoreloader_waits_for_the_first_round_in_cover(self):
        director, bot, ai, enemy = self.scene()
        bot.clip, bot.pump_times, bot.pump_at, bot.reload_at = 0, (6., 5.), 9., 0.
        ai.next_cover_check = 0.
        director.arena.world._static_rays.side_effect = lambda starts, ends: [(1, 0, .5)] * len(starts)
        director._drive(bot, ai, 1.)
        self.assertEqual(bot.flags, ai.REVERSE)
        bot.pose = Pose(ai.cover_goal, 0.)
        director._drive(bot, ai, 2.)
        director._drive(bot, ai, 7.)
        self.assertEqual(bot.flags, 0)
        director._drive(bot, ai, 8.)
        self.assertEqual(bot.flags, ai.FORWARD)

    def test_saturated_uphill_launch_does_not_trap_a_tank_below_its_peek(self):
        director, bot, ai, enemy = self.scene()
        nav = director.navigation
        # A legal through route, too steep to pull back out from rest.
        nav.heights[:] = np.arange(nav.nz)[:, None] * .24
        nav._update_edges()
        nav.actor_climb_costs[bot.entity_id] = nav._uphill_costs(.1)
        rear = (.5, 0., -5.5)
        self.assertTrue(nav.clear(rear, bot.pose.position))
        self.assertTrue(director._maneuver_clear(bot, ai, rear, 1.))
        self.assertFalse(director._maneuver_clear(bot, ai, bot.pose.position, 1., start=rear))
        ai.next_cover_check = 0.
        director._cover(bot, ai, enemy.pose.position, 1.)
        self.assertIsNone(ai.cover_goal)
        director.arena.world._static_rays.assert_not_called()
        route = nav.request(bot.entity_id, rear, bot.pose.position)
        while not route.done:
            nav.step()
        self.assertTrue(route.path)

    def test_unreachable_shared_contact_yields_to_a_real_patrol(self):
        director, bot, ai, enemy = self.scene(distance=90.)
        ai.visible.clear()
        nav = director.navigation
        nav.walkable[70, :] = False
        nav._update_edges()
        director.patrols[bot.entity_id] = ((8., 0., 25.),)
        director._drive(bot, ai, .1)
        self.assertEqual(ai.order_kind, 'investigate')
        self.assertNotIn(bot.entity_id, nav.searches)
        director._drive(bot, ai, 1.)
        self.assertEqual(ai.order_kind, 'patrol')
        self.assertIn(bot.entity_id, nav.searches)

    def test_convoy_brakes_for_an_ally_without_starting_a_pass(self):
        director, bot, ai, enemy = self.scene(distance=40.)
        ally = vehicle(201, 1, (.5, 0., 10.))
        director.arena.vehicles[201] = ally
        director.navigation.footprints[201] = (.8, 1.6)
        bot.speed, ally.speed = 3., 2.
        goal = enemy.pose.position
        self.assertEqual(director._avoid(bot, goal, ai.FORWARD, 1.), ai.FORWARD)
        ally.pose = Pose((.5, 0., 6.), 0.)
        ai.check_at = 1.
        self.assertEqual(director._avoid(bot, goal, ai.FORWARD, 2.), 0)
        self.assertIsNone(ai.check_at)
        self.assertIsNone(ai.passing)
        self.assertFalse(director.traffic.by_entity)
        self.assertEqual(director.stats['avoidance'], 0)
        self.assertEqual(ai.route_watch_entity, 201)
        ally.speed, ally.flags = -.02, ai.FORWARD
        self.assertEqual(director._avoid(bot, goal, ai.FORWARD, 2.1), 0)
        self.assertFalse(director.traffic.by_entity)
        ally.flags = 0
        ally.speed = 0.
        director._avoid(bot, goal, ai.FORWARD, 3.)
        self.assertEqual(director.stats['avoidance'], 1)

    def test_cancel_peek_for_ally_changed_target_terrain_and_death(self):
        for reason in ('ally', 'target', 'slope', 'death'):
            with self.subTest(reason=reason):
                director, bot, ai, enemy = self.scene(distance=20.)
                ai.next_cover_check = 0.
                bot.reload_at = 8.
                director.arena.world._static_rays.side_effect = lambda starts, ends: [(1, 0, .5)] * len(starts)
                director._drive(bot, ai, 0.)
                bot.pose = Pose(ai.cover_goal, 0.)
                director._drive(bot, ai, 2.)
                self.assertIsNotNone(ai.peek_origin)
                if reason == 'death':
                    director.observe_death(enemy, 3.)
                else:
                    if reason == 'ally':
                        director.arena.vehicles[400] = vehicle(400, 1, (.5, 0., -2.))
                    elif reason == 'target':
                        other = vehicle(400, 2, (2., 0., 3.))
                        director.arena.vehicles[400] = other
                        ai.known = {400: (other.pose.position, 6.)}
                        ai.visible = {400}
                    else:
                        director.navigation.actor_climb_edges[bot.entity_id] = np.zeros(8000, dtype=np.uint8)
                    director._drive(bot, ai, 7.)
                self.assertEqual(director.stats['peek_ticks'], 0)
                self.assertIsNone(ai.peek_origin)

    def test_no_reverse_or_jink_during_long_intershot(self):
        director, bot, ai, enemy = self.scene(distance=15.)
        ai.vehicle_class = 'AT-SPG'
        ai.next_cover_check = 0.
        bot.clip, bot.reload_kind, bot.reload_at = 1, 'interval', 6.
        for now in (0., 1.8, 3., 4.):
            director._drive(bot, ai, now)
            self.assertFalse(bot.flags & (ai.FORWARD | ai.REVERSE))
        director.arena.world._static_rays.assert_not_called()
        self.assertEqual(ai.next_cover_check, 0.)
        # The last shot is mechanically ready after its intershot delay.
        bot.clip_size, bot.reload_kind, bot.reload_at = 3, 'reload', 0.
        self.assertIsNone(director._drive_kite(bot, ai, enemy.pose.position, 6., 4., 12.))
        bot.ammo = bot.clip
        self.assertEqual(director._drive_kite(bot, ai, enemy.pose.position, 6., 4., 12.), ai.REVERSE)

    def test_circle_uses_confirmed_slow_heavies_and_fixed_tds_only(self):
        director, bot, ai, enemy = self.scene(distance=15.)
        ai.vehicle_class = 'lightTank'
        director.arena.player_vehicle_classes = {300: 'heavyTank'}
        def circle():
            return director._drive_circle_strafe(bot, ai, 300, 1., 12.)
        self.assertTrue(circle() & (ai.LEFT | ai.RIGHT))
        enemy.speed = 6.
        self.assertIsNone(circle())
        enemy.speed = 0.
        director.arena.player_vehicle_classes[300] = 'AT-SPG'
        self.assertIsNone(circle())
        enemy.gun.yaw_limits = (-.2, .2)
        self.assertIsNotNone(circle())
        ai.known[300] = ((.5, 7., 15.5), 1.)
        self.assertIsNone(circle())
        ai.visible.clear()
        self.assertIsNone(circle())

    def test_circle_commits_to_cooler_side_but_rechecks_both_arc_segments(self):
        director, bot, ai, enemy = self.scene(distance=15.)
        ai.vehicle_class = 'mediumTank'
        director.arena.player_vehicle_classes = {300: 'heavyTank'}
        nav = director.navigation
        heat = director.danger_heatmap = DangerHeatmap(nav.bounds)
        heat.record_death(1, (-8.5, 0., .5), 1.)
        def circle(now):
            return director._drive_circle_strafe(bot, ai, 300, now, 12.)
        self.assertEqual(circle(1.), ai.RIGHT)
        heat.record_shot(1, (9.5, 0., .5), 1.1, weight=8.)
        self.assertEqual(circle(1.1), ai.RIGHT)
        # A new hull at the exit of the arc overrides the direction lock.
        director.arena.vehicles[400] = vehicle(400, 1, (13.5, 0., 2.5))
        self.assertEqual(circle(1.2), ai.LEFT)
        ai.route_bad_cells[nav.node((-5., 0., .5))] = 4.
        self.assertIsNone(circle(1.3))
        self.assertEqual(nav.stats['requests'], 0)

    def test_kite_needs_closure_gun_traverse_and_safe_stopping_corridor(self):
        director, bot, ai, enemy = self.scene(distance=25.)
        ai.vehicle_class = 'AT-SPG'
        def kite(closing=3., now=1., threat=enemy.pose.position):
            return director._drive_kite(bot, ai, threat, now, closing, 12.)
        self.assertIsNone(kite(0.))
        self.assertEqual(kite(), ai.REVERSE)
        self.assertEqual(kite(0., 1.3), ai.REVERSE)
        self.assertIsNone(kite(0., 2.))
        self.assertEqual(kite(threat=(6., 0., 25.)), ai.REVERSE | ai.LEFT)
        bot.gun.yaw_limits = (-.1, .1)
        self.assertIsNone(kite(threat=(6., 0., 25.)))
        ai.route_bad_cells[director.navigation.node((.5, 0., -3.))] = 5.
        self.assertIsNone(kite())
        ai.route_bad_cells.clear()
        bot.speed = -14.
        director.arena.vehicles[400] = vehicle(400, 1, (.5, 0., -12.))
        self.assertIsNone(kite())
        bot.speed = 0.
        self.assertEqual(kite(), ai.REVERSE)

    def test_bounce_raises_close_aim_only_while_hull_remains_visible(self):
        director, bot, ai, enemy = self.scene(distance=17.)
        ai.set_difficulty('unicum')
        dimensions = director.arena.world._component_bounds = Mock(
            return_value=[('hull', (-1., .5, -2.), (1., 2.5, 2.))])
        def origin(now):
            return director._aim_origin(bot, ai, enemy.entity_id, now)
        self.assertEqual(origin(1.), enemy.pose.position)
        director.observe_bounce(bot, enemy, 1.)
        self.assertAlmostEqual(origin(1.1)[1] + ai.AIM_HEIGHT, 1.9)
        dimensions.assert_called_once_with(enemy.entity_id)
        ai.visible_points[enemy.entity_id] = (1., 2.4, 17.)
        self.assertEqual(origin(1.2), (1., 2.4 - ai.AIM_HEIGHT, 17.))
        ai.visible.clear()
        self.assertEqual(origin(1.3), enemy.pose.position)
        ai.visible_points.clear()
        ai.visible.add(enemy.entity_id)
        self.assertEqual(origin(32.), enemy.pose.position)
        ai.set_difficulty('normal')
        self.assertEqual(origin(1.4), enemy.pose.position)
        ai.set_difficulty('hard')
        bot.pose = Pose((.5, 0., -30.), 0.)
        self.assertEqual(origin(1.5), enemy.pose.position)
        self.assertEqual(dimensions.call_count, 1)

    def test_blocked_center_uses_reachable_ground_inside_circle(self):
        director, bot, ai, _ = self.scene()
        nav = director.navigation
        # Wall splits the circle. Its centre and the default 40% offset
        # are both on the wrong side, but the near rim can still be taken.
        nav.walkable[65, :] = False
        nav._update_edges()
        point = CapturePoint((.5, 0., 52.5), 14.)
        director.arena.base_capture = BaseCapture(point)
        order = director.orders.objective(bot, ai, 1.)
        self.assertEqual(order.kind, 'capture')
        self.assertLess(order.goal[2], 45.)
        self.assertTrue(point.contains(order.goal))
        self.assertEqual(nav.start_component(order.goal), nav.start_component(bot.pose.position))
        self.assertEqual(nav.stats['requests'], 0)
        self.assertEqual(director.orders.objective(bot, ai, 2.), order)
        self.assertEqual(len(nav._objective_goals), 1)

    def test_separated_base_reassigns_capture_and_opens_after_destruction(self):
        director, bot, ai, _ = self.scene()
        nav = director.navigation
        barrier = np.arange(nav.nx * 50, nav.nx * 51)
        nav.breakables[7] = barrier
        nav.counts.ravel()[barrier] = 1
        nav.walkable[50, :] = False
        nav._update_edges()
        point = CapturePoint((.5, 0., 45.5), 10.)
        capture = director.arena.base_capture = BaseCapture(point)
        self.assertIsNone(director.orders.objective(bot, ai, 1.))
        ally = director.arena.vehicles[201] = vehicle(201, 1, (.5, 0., 124.5))
        teammate = director.arena.training_bots[201] = TrainingBot(201)
        self.assertIsNone(director.orders.objective(bot, ai, 2.))
        order = director.orders.objective(ally, teammate, 2.)
        self.assertTrue(point.contains(order.goal))
        capture.totals = (0., 76.)
        defend = director.orders.objective(bot, ai, 3.)
        self.assertEqual(defend.kind, 'defend')
        self.assertLess(defend.goal[2], 30.)
        self.assertEqual(nav.start_component(defend.goal), nav.start_component(bot.pose.position))
        capture.totals = (0., 0.)
        nav.refresh({7})
        self.assertFalse(nav._objective_goals)
        after = director.orders.objective(bot, ai, 4.)
        self.assertEqual(after.kind, 'capture')
        self.assertTrue(point.contains(after.goal))

    def test_supremacy_does_not_spend_a_slot_on_an_unreachable_base(self):
        director, bot, ai, _ = self.scene()
        nav = director.navigation
        nav.walkable[30, :] = False
        nav._update_edges()
        far_bank = CapturePoint((.5, 0., 13.5), 2., base_id=1)
        home_bank = CapturePoint((17.5, 0., .5), 4., base_id=2)
        points = (far_bank, home_bank)
        director.arena.supremacy = SimpleNamespace(
            points=points, owners=[0, 0], captures=[BaseCapture(p) for p in points])
        order = director.orders.objective(bot, ai, 1.)
        self.assertEqual(order.kind, 'capture')
        self.assertTrue(home_bank.contains(order.goal))
        self.assertEqual(nav.stats['requests'], 0)

    def test_capturing_tank_holds_the_circle_during_a_close_fight(self):
        director, bot, ai, enemy = self.scene(distance=15.)
        ai.vehicle_class = 'lightTank'
        director.arena.player_vehicle_classes = {300: 'heavyTank'}
        point = SimpleNamespace(contains=lambda p: p[2] <= 1.)
        director.arena.supremacy = SimpleNamespace(
            points=[point], owners=[0], captures=[SimpleNamespace(totals=(0, 0), blocked=False)])
        director._drive(bot, ai, 1.)
        self.assertEqual(bot.flags, 0)
        self.assertEqual(director.stats['circle_ticks'], 0)
        bot.pose = Pose(bot.pose.position, math.pi / 2)
        for now in (2., 2. + ai.STUCK_CHECK_SECONDS + .1):
            director._drive(bot, ai, now)
            self.assertEqual(bot.flags, ai.LEFT)
            self.assertEqual(ai.recoveries, 0)

    def test_danger_deduplicates_friendly_observers_and_ignores_hidden_shots(self):
        director, bot, ai, enemy = self.scene(distance=20.)
        a = director.arena
        a.vehicles[201] = vehicle(201, 1, (5., 0., 1.))
        a.training_bots[201] = TrainingBot(201)
        a.world._static_rays.side_effect = lambda starts, ends: [(-1, 0, 1.)] * len(starts)
        heat = director.danger_heatmap = DangerHeatmap(director.navigation.bounds)
        director._perceive([200, 201], 1.)
        director._perceive([201, 200], 1.1)
        point = enemy.pose.position
        self.assertAlmostEqual(heat.heat(1, point, 1.1), .18, places=5)
        director.observe_shot(enemy, 1.1)
        self.assertAlmostEqual(heat.heat(1, point, 1.1), 1.38, places=5)
        self.assertEqual(heat.heat(2, point, 1.1), 0.)
        enemy.mad_cloaked = True
        enemy.pose = Pose((15., 0., 25.), 0.)
        director.observe_shot(enemy, 2.)
        director._perceive([200, 201], 2.)
        self.assertNotIn(300, ai.known)
        self.assertEqual(heat.heat(1, enemy.pose.position, 2.), 0.)
        enemy.mad_cloaked = False
        enemy.consumables = [SimpleNamespace(spec=uprising.PLAY_DEAD, uses=1, activated_at=2., active_until=4.)]
        a.uprising = object()
        director._perceive([200], 3.)
        self.assertNotIn(300, ai.visible)
        self.assertIn(300, ai.seen_obstacles)
        director._perceive([200], 4.)
        self.assertIn(300, ai.visible)

    def test_new_life_drops_old_passes_and_routes_without_reseeding_or_losing_difficulty(self):
        director, bot, ai, enemy = self.scene()
        ai.set_difficulty('unicum')
        ai.recoveries = 5
        ai.patrol_index = 2
        ai.route_exit = object()
        ai.route_bad_cells[15] = 60.
        ai.reverse_until = ai.circle_until = 12.
        ai.passing = ai.peek_origin = enemy.pose.position
        ai.blind_threat = (enemy.pose.position, 6.)
        director.observed_shots[2] = (bot.entity_id, 3.)
        director.finishers[2] = (enemy.entity_id, bot.entity_id, 10.)
        ai.random.random()
        stream = ai.random.getstate()
        director.observe_death(bot, 4.)
        self.assertEqual((ai.difficulty, ai.recoveries, ai.random.getstate()), ('unicum', 5, stream))
        self.assertEqual((ai.patrol_index, ai.reverse_until, ai.circle_until), (0, 0., 0.))
        self.assertFalse(any((ai.route_exit, ai.passing, ai.peek_origin, ai.route_bad_cells,
                              ai.known, ai.visible, ai.blind_threat, director.observed_shots,
                              director.finishers)))

    def test_blind_reaction_holds_front_without_creating_a_target(self):
        director, bot, ai, enemy = self.scene()
        ai.known.clear()
        ai.visible.clear()
        director.observe_incoming_hit(bot, enemy, 1., (-1., 0., 0.))
        director._decide(bot, ai, 1.1)
        self.assertEqual(bot.flags, ai.RIGHT)
        self.assertIsNone(ai.target_id)
        bot.pose = Pose(bot.pose.position, math.pi / 2)
        director._decide(bot, ai, 1.3)
        self.assertEqual(bot.flags, 0)
        self.assertFalse(ai.known)
        director._decide(bot, ai, 6.)
        self.assertIsNone(ai.blind_threat)

    def test_danger_biases_safe_local_legs_but_never_public_defence_or_astar(self):
        director, bot, ai, enemy = self.scene(distance=70.)
        nav = director.navigation
        heat = director.danger_heatmap = DangerHeatmap(nav.bounds)
        straight = (.5, 0., 18.5)
        heat.record_death(1, straight, 1.)
        def approach():
            ai.approach_ground = None
            ai.next_approach_check = 0.
            return director._local_approach(bot, ai, enemy.pose.position, 1., 1., frozenset())
        self.assertNotEqual(approach(), straight)
        ai.order_kind = 'defend'
        self.assertEqual(approach(), straight)
        self.assertEqual(nav.stats['requests'], 0)

    def test_lateral_cover_does_not_request_a_broadside_turn(self):
        director,bot,ai,enemy=self.scene(distance=20.)
        ai.next_cover_check=0.
        # Only the old lateral 12-m endpoints are hidden by this obstacle.
        director.arena.world._static_rays.side_effect=lambda starts,ends:[
            (1,None,.5) if abs(p[0]-.5)>5. else (-1,None,1.) for p in starts]
        with patch.object(director.navigation,'request',side_effect=AssertionError('Lateral cover route')):
            director._drive(bot,ai,0.)
        self.assertIsNone(ai.cover_goal)
        self.assertEqual(bot.flags,0)

    def test_loaded_close_combat_restores_front_with_hysteresis(self):
        for yaw in (math.pi/2,-math.pi/2,math.pi):
            with self.subTest(yaw=yaw):
                director,bot,ai,enemy=self.scene(distance=20.)
                ai.target_id=enemy.entity_id;ai.order_kind='combat'
                ai.cover_goal=(12.,0.,.5);ai.cover_until=1.
                bot.reload_at=1.
                bot.pose=Pose(bot.pose.position,yaw)
                director._drive(bot,ai,1.1)
                self.assertIsNone(ai.cover_goal)
                director._drive(bot,ai,1.2)
                self.assertTrue(bot.flags&(ai.LEFT|ai.RIGHT))
                self.assertFalse(bot.flags&(ai.FORWARD|ai.REVERSE))
                # An in-progress correction continues below its entry angle.
                bot.pose=Pose(bot.pose.position,math.radians(30.))
                director._drive(bot,ai,1.3)
                self.assertEqual(bot.flags,ai.LEFT)
                bot.pose=Pose(bot.pose.position,math.radians(18.))
                director._drive(bot,ai,1.4)
                self.assertEqual(bot.flags,0)
                bot.pose=Pose(bot.pose.position,math.radians(30.))
                director._drive(bot,ai,1.5)
                self.assertEqual(bot.flags,0)

    def test_rear_cover_checks_dynamic_hulls_and_changed_navigation(self):
        for obstacle in ('ally','terrain'):
            with self.subTest(obstacle=obstacle):
                director,bot,ai,enemy=self.scene(distance=20.)
                ai.next_cover_check=0.
                director.arena.world._static_rays.side_effect=lambda starts,ends:[(1,None,.5)]*len(starts)
                director._drive(bot,ai,0.)
                self.assertTrue(bot.flags&ai.REVERSE)
                if obstacle=='ally':
                    director.arena.vehicles[400]=vehicle(400,1,(.5,0.,-4.5))
                else:
                    director.navigation.walkable[:]=False
                    director.navigation.generation+=1
                director._drive(bot,ai,.1)
                self.assertEqual(bot.flags,0)
                self.assertIsNone(ai.cover_goal)

    def test_cover_stop_keeps_a_settling_pause_before_resuming_a_distant_route(self):
        for reason in ('expired','blocked'):
            with self.subTest(reason=reason):
                director,bot,ai,enemy=self.scene(distance=80.)
                ai.next_cover_check=0.
                director.arena.world._static_rays.side_effect=lambda starts,ends:[(1,None,.5)]*len(starts)
                director._drive(bot,ai,0.)
                if reason=='expired':ai.cover_until=.1
                else:director.arena.vehicles[400]=vehicle(400,1,(.5,0.,-4.5))
                with patch.object(director.navigation,'request',side_effect=AssertionError('No settling pause')):
                    for now in (.1,.2,.4,.8,1.2):
                        director._drive(bot,ai,now)
                        self.assertEqual(bot.flags,0)
                self.assertEqual(ai.maneuver_target,enemy.entity_id)

    def test_repairs_traffic_recovery_and_airborne_keep_priority(self):
        for gate in ('repair','traffic','recovery','airborne'):
            with self.subTest(gate=gate):
                director,bot,ai,enemy=self.scene()
                self.start(director,bot,ai,enemy)
                if gate=='repair':
                    bot.tracks={'left':SimpleNamespace(broken=True)}
                    director._drive(bot,ai,1.5)
                    self.assertEqual(bot.flags,0)
                elif gate=='traffic':
                    director.traffic.by_entity[bot.entity_id]=(200,400)
                    with patch.object(director.traffic,'controls',return_value=0):
                        director._drive(bot,ai,1.5)
                    self.assertEqual(bot.flags,0)
                elif gate=='recovery':
                    ai.reverse_until=3.;ai.recovery_turn=ai.LEFT
                    director._drive(bot,ai,1.5)
                    self.assertEqual(bot.flags,ai.REVERSE|ai.LEFT)
                else:
                    director.arena.world.motion[bot.entity_id]=SimpleNamespace(grounded=False)
                    with patch.object(director,'_perceive'):
                        director.step(1.5)
                    self.assertEqual(bot.flags,0)
                self.assertIsNone(ai.maneuver_goal)
                self.assertIsNone(ai.maneuver_target)
                self.assertEqual(director.stats['combat_moves'],1)

    def test_ally_focus_ignores_disabled_and_time_stopped_bots(self):
        director, bot, ai, near_enemy = self.scene(distance=100.)
        far_enemy = vehicle(301, 2, (.5, 0., 110.5))
        director.arena.vehicles[301] = far_enemy
        ai.known[301] = (far_enemy.pose.position, 0.)
        ai.visible.add(301)

        ally_a = vehicle(201, 1, (5., 0., .5))
        ally_a_ai = TrainingBot(201)
        ally_a_ai.target_id = 301
        ally_a_ai.visible.add(301)
        ally_b = vehicle(202, 1, (10., 0., .5))
        ally_b_ai = TrainingBot(202)
        ally_b_ai.target_id = 301
        ally_b_ai.visible.add(301)
        director.arena.vehicles[201] = ally_a
        director.arena.vehicles[202] = ally_b
        director.arena.training_bots[201] = ally_a_ai
        director.arena.training_bots[202] = ally_b_ai
        director.arena.disabled_training_bots = {201}
        director.arena.time_stop = SimpleNamespace(entity=202)

        director._drive(bot, ai, 1.)
        self.assertEqual(ai.target_id, near_enemy.entity_id)

        # Once active, ally focus pulls selection to the focused target.
        director.arena.disabled_training_bots = set()
        director.arena.time_stop = None
        ai.target_id = None
        director._drive(bot, ai, 1.5)
        self.assertEqual(ai.target_id, 301)

    def test_lead_shot_blocked_by_wall_behind_hidden_tank_or_ally_behind_target(self):
        from solbreaker.arena import Arena

        arena = object.__new__(Arena)
        bot = vehicle(200, 1, (0., 0., 0.))
        target = vehicle(300, 2, (0., 0., 100.))
        hidden = vehicle(301, 2, (0., 0., 20.))
        ally = vehicle(201, 1, (0., 0., 110.))
        bot.reload_at = 0.
        bot.ammo = 10
        bot.mad_cloaked = False
        bot.gun.yaw = bot.gun.desired_yaw = 0.
        bot.gun.pitch = bot.gun.desired_pitch = 0.
        bot.gun.pitch_limits = lambda _: (-.2, .4)

        ai = TrainingBot(200)
        ai.visible.add(300)
        ai.lead_active = True
        ai.lead_point = (0., 1.2, 105.)
        ai.sighted = (300, 0.)

        arena.training_bots = {200: ai}
        arena.vehicles = {200: bot, 300: target, 301: hidden, 201: ally}
        arena.sense_equipment = None
        arena.finished_at = None
        arena.started = 1.
        arena.mad_games_mode = False
        arena.uprising = None
        arena.gun_destroyed = lambda _: False
        arena.shot_ray = lambda _: ((0., 1.2, 0.), (0., 0., 1.))
        fired = []
        arena._fire_vehicle = lambda b, now: fired.append(now)

        # Case 1: hidden tank at 20m masks wall at 40m -> static ray must still block.
        arena.aim_hit = lambda _: (301, (0., 1.2, 20.))
        arena.world = SimpleNamespace(_static_rays=lambda starts, ends: [(1, 0, .38)])
        arena._training_bot_fire(bot, target, 2., ai)
        self.assertEqual(fired, [])

        # Case 2: ally at 110m behind target at 100m -> must not fire into ally.
        arena.aim_hit = lambda _: (201, (0., 1.2, 110.))
        arena.world = SimpleNamespace(_static_rays=lambda starts, ends: [(-1, -1, 1.)])
        arena._training_bot_fire(bot, target, 3., ai)
        self.assertEqual(fired, [])

        # Case 3: clear static ray and no ally on ray -> lead shot fires after reaction_seconds.
        arena.aim_hit = lambda _: (None, None)
        arena._training_bot_fire(bot, target, 4., ai)
        arena._training_bot_fire(bot, target, 4.7, ai)
        self.assertEqual(fired, [4.7])

    def test_bot_auto_uses_default_consumables_repair_and_adrenaline(self):
        from solbreaker.arena import Arena, _BOT_DEFAULT_CONSUMABLES
        from solbreaker.consumables import ConsumableState

        arena = object.__new__(Arena)
        bot = vehicle(200, 1, (0., 0., 0.))
        target = vehicle(300, 2, (0., 0., 80.))
        bot.health = bot.max_health = 1000
        bot.consumables = tuple(ConsumableState(spec) for spec in _BOT_DEFAULT_CONSUMABLES)
        bot.tracks = {'chassis_track_L': SimpleNamespace(broken=True)}

        arena.started = 1.
        arena.finished_at = None
        arena.ammo_racks = {}
        arena._fire_active = lambda _: False
        arena.gun_destroyed = lambda _: False
        arena.injured_crew = lambda _: ()
        activated = []

        def fake_activate(v, slot, at):
            activated.append(slot.spec.tag)
            slot.activate(at)
            if slot.spec.action in ('repair', 'restore'):
                bot.tracks['chassis_track_L'].broken = False
            return True

        arena._activate_consumable = fake_activate
        arena._training_bot_consumables(bot, target, 5.)
        self.assertIn('largeRecoverkit', activated)
        self.assertIn('berserk', activated)
        self.assertFalse(bot.tracks['chassis_track_L'].broken)

    def test_turret_angling_respects_side_armor_and_gun_blocks_cupola(self):
        director, bot, ai, enemy = self.scene(distance=25.)
        ai.vehicle_class = 'heavyTank'
        ai.set_difficulty('hard')
        bot.reload_at = 20.
        bot.gun.set_angles = Mock()
        bot.gun.pitch_limits = lambda yaw: (-math.radians(20.), math.radians(8.))
        enemy.pose = Pose(enemy.pose.position, math.pi)
        enemy.gun.yaw = 0.
        # Thin-side turret (e.g., Yoh/Leopard) without cupola -> keeps barrel on target.
        director._armor_profile_cache[bot.entity_id] = (75., 70., 55000., False, 2.5)
        director._drive(bot, ai, 1.)
        bot.gun.set_angles.assert_not_called()
        # Boxy thick-side turret (>=140mm) -> angles ~27 deg away.
        director._armor_profile_cache[bot.entity_id] = (200., 160., 120000., True, 3.2)
        director._drive(bot, ai, 1.)
        bot.gun.set_angles.assert_called_once()
        # Heavy with cupola and <140mm side turret at close range -> raises barrel to block cupola.
        bot.gun.set_angles.reset_mock()
        director._armor_profile_cache[bot.entity_id] = (110., 100., 65000., True, 2.6)
        director._drive(bot, ai, 1.)
        bot.gun.set_angles.assert_called_once()
        _, pitch_arg = bot.gun.set_angles.call_args[0]
        self.assertLess(pitch_arg, -.1)
        self.assertGreater(director.stats['gun_blocks'], 0)

    def test_he_shell_selected_against_soft_weakspot_armor(self):
        from solbreaker.arena import Arena
        from solbreaker.vehicle_data import Shell

        arena = object.__new__(Arena)
        ap = Shell(1, 105., 350., (240., 220.), .08, 1.2, 1000., 9.8, 720., kind='ARMOR_PIERCING')
        he = Shell(2, 105., 480., (60., 60.), None, None, 800., 9.8, 720., kind='HIGH_EXPLOSIVE')
        bot = vehicle(200, 1, (0., 0., 0.))
        bot.definition = SimpleNamespace(weapon=SimpleNamespace(shells=(ap, he), burst_count=1))
        bot.ammo_by_shell = {1: 20, 2: 10}
        bot.shell_id = 1
        bot.next_shell = 0
        bot.clip = 1
        bot.autocannon = None
        bot.burst_switch_shell = 0
        target = vehicle(300, 2, (0., 0., 80.))
        target.health = 1500
        ai = TrainingBot(200, difficulty='hard', vehicle_class='mediumTank')
        ai.weakspot_effective = (300, 10., 35.)
        arena.sense_match = None
        arena.football_rules = None
        arena._training_bot_choose_shell(bot, target, ai, 5.)
        self.assertEqual(bot.next_shell, 2)
        # Hard armor (> 60 * 0.85) stays on AP.
        ai.weakspot_effective = (300, 10., 120.)
        arena._training_bot_choose_shell(bot, target, ai, 5.)
        self.assertEqual(bot.next_shell, 0)

    def test_opportunistic_ram_and_ally_safety(self):
        director, bot, ai, enemy = self.scene(distance=14.)
        ai.vehicle_class = 'heavyTank'
        ai.set_difficulty('hard')
        bot.health = bot.max_health = 2000
        bot.speed = 8.
        director._armor_profile_cache[bot.entity_id] = (180., 150., 100000., True, 3.0)
        director._armor_profile_cache[enemy.entity_id] = (40., 35., 20000., False, 2.1)
        flags = director._drive_ram(bot, ai, enemy.entity_id, 1., 12.)
        self.assertIsNotNone(flags)
        self.assertTrue(flags & ai.FORWARD)
        self.assertGreater(director.stats['ram_ticks'], 0)
        # Ally directly in the ram lane aborts the ram.
        director.arena.vehicles[201] = vehicle(201, 1, (0., 0., 7.))
        self.assertIsNone(director._drive_ram(bot, ai, enemy.entity_id, 1.1, 12.))

    def test_clinch_facehug_and_sidehug_casemate(self):
        director, bot, ai, enemy = self.scene(distance=8.)
        ai.vehicle_class = 'heavyTank'
        ai.set_difficulty('hard')
        bot.health = bot.max_health = 2000
        director._armor_profile_cache[bot.entity_id] = (150., 120., 68000., False, 2.2)
        director._armor_profile_cache[enemy.entity_id] = (100., 80., 60000., True, 2.8)
        flags = director._drive_clinch(bot, ai, enemy.entity_id, 1., 12.)
        self.assertIsNotNone(flags)
        self.assertTrue(flags & ai.FORWARD)
        # Medium tank sidehugs a casemate TD.
        ai.vehicle_class = 'mediumTank'
        enemy.gun.yaw_limits = (-.2, .2)
        flags = director._drive_clinch(bot, ai, enemy.entity_id, 1.2, 12.)
        self.assertIsNotNone(flags)
        self.assertGreater(director.stats['clinch_ticks'], 1)

    def test_bodyblock_steps_between_oneshot_ally_and_enemy(self):
        director, bot, ai, enemy = self.scene(distance=30.)
        ai.vehicle_class = 'heavyTank'
        ai.set_difficulty('hard')
        bot.health = bot.max_health = 2200
        bot.pose = Pose((-5., 0., 11.), 0.)
        ally = director.arena.vehicles[201] = vehicle(201, 1, (0., 0., 6.))
        ally.health = 200
        ally.max_health = 1800
        flags = director._drive_bodyblock(bot, ai, enemy.entity_id, 1., 12.)
        self.assertIsNotNone(flags)
        self.assertGreater(director.stats['bodyblock_ticks'], 0)

    def test_bait_peek_triggers_for_side_armored_heavy_on_reload(self):
        director, bot, ai, enemy = self.scene(distance=40.)
        ai.vehicle_class = 'heavyTank'
        ai.set_difficulty('hard')
        bot.health = bot.max_health = 2500
        bot.reload_at = 10.
        director._armor_profile_cache[bot.entity_id] = (160., 130., 80000., False, 2.6)
        ai.cover_target = enemy.entity_id
        ai.peek_origin = (0., 0., 5.)
        ai.cover_retreat_point = (0., 0., 0.)
        ai.peek_until = 12.
        ai.cover_goal = None
        flags = director._drive_cover(bot, ai, enemy.pose.position, 2., 12.)
        self.assertIsNotNone(flags)
        self.assertEqual(director.stats['bait_peeks'], 1)


if __name__=='__main__':
    unittest.main()
