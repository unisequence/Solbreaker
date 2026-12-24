"""Interacting pilot, damage, airspace and armament rules for the A-10A."""
from types import SimpleNamespace as NS
from unittest import TestCase

import numpy as np

from solbreaker import airframe, sandbox
from solbreaker.arena import Arena, _maverick_slots
from solbreaker.autocannon import AVENGER_INTERVAL
from solbreaker.battle import magazine_hud_message, autocannon_hud_message, event_messages
from solbreaker.collision import CollisionWorld, Pose
from solbreaker.collision_scene import _exterior_faces
from solbreaker.flight import FlightController, FlightInput, JET_PLANE_SPEC
from solbreaker.orientation import matrix
from solbreaker.vehicle_data import MissileFlight, Shell, Weapon


class AircraftTests(TestCase):
    def setUp(self):
        terrain = NS(height=lambda x, z: 0.)
        arena = self.arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')],
                                  b'', terrain, now=1., solo=False)
        self.addCleanup(arena.close)
        jet = self.jet = arena.vehicle_for(1)
        shells = tuple(Shell(i, caliber, 55., (225., 195.), 0., 1., 150., 0., 900.,
                             tag='_30mm_GAU_8A_' + tag,
                             missile=MissileFlight(175., 35., 1., 0.) if i == 2 else None)
                       for i, tag, caliber in ((1, 'AP', 30), (2, 'ATGM', 152), (3, 'HE', 70)))
        jet.definition = NS(name=airframe.A10, flight_kind='jet', optional_devices=(),
                            weapon=Weapon(600, 80, AVENGER_INTERVAL, 6.5, shells, heat_per_round=.015))
        jet.loadout_shells = (1, 558, 2, 6, 3, 36)
        arena._configure_ammunition(jet)
        for account in arena.players:
            arena.ready(account, 1.)
        jet.pose = Pose((0., 65., 0.), 0.)
        jet.max_health = jet.health = 2200
        self.frame = 0
        arena.drain_events()

    def hold(self, pressed, steps):
        for _ in range(steps):
            self.frame += 1
            self.arena.sandbox_control(1, sandbox.Control(
                sandbox.token(self.arena), self.frame, sandbox.OP_STATE,
                sandbox.FIRE_HELD if pressed else 0, 0, 0., 0., 1.))
            self.arena.step(1. + self.frame / 60.)

    def select(self, slot):
        self.assertTrue(self.arena.select_shell(1, 0, slot, self.arena.simulation_time))

    def test_gear_stays_retracted_on_powered_low_pass(self):
        a, j = self.arena, self.jet
        ctrl = a._aircraft_flights[j.entity_id] = FlightController(JET_PLANE_SPEC)
        ctrl.state.airspeed = 60.

        def flags(t, height):
            j.pose = Pose((0., height, 0.), 0.)
            a._emit_jet_state(j, t)
            return next(e.data['flags'] for e in a.drain_events() if e.kind == 'jet_state')

        self.assertFalse(flags(2., 2.) & 4)
        ctrl.state.launch_remaining = 2.
        self.assertTrue(flags(3., 2.) & 4)
        self.assertFalse(flags(4., 7.) & 4)
        ctrl.state.launch_remaining = 0.
        ctrl.state.landing = True
        self.assertTrue(flags(5., 10.) & 4)
        del a._aircraft_flights[j.entity_id]
        self.assertTrue(flags(6., 0.) & 4)

    def test_lowering_the_nose_does_not_announce_a_landing_flare(self):
        a, j = self.arena, self.jet
        ctrl = FlightController(JET_PLANE_SPEC)
        j.pose = Pose((0., 2., 0.), 0.)
        player = NS(vehicle_id=j.entity_id, team=j.team)
        for t, thrust, flare in ((2., .74, False), (3., .12, False), (4., .1, True), (5., .4, False)):
            ctrl.state.throttle = thrust
            v, _ = ctrl.step(j.pose, (0., -5., 45.), (0., 0., 0.), 0.,
                             FlightInput(aim_dir=(0., -.2, .98)), 9.81, 1./60.)
            self.assertTrue(ctrl.state.instructor_active)
            a._emit_flight_hud(j, ctrl, v, 0., t)
            pkt = event_messages(a, player, a.drain_events())
            state = pkt.split(b'TFS1FLHT', 1)[1][28:32]
            self.assertEqual(bool(state[0] & 16), flare)
            self.assertEqual(state[1], round(thrust * 100))
            self.assertEqual(state[3] & 3, 3)

    def test_hot_belt_does_not_reload_between_shots_or_fire_on_switch(self):
        self.hold(True, 190)
        events = self.arena.drain_events()
        shots = [e.data for e in events if e.kind == 'shot']
        self.assertEqual(len(shots), 67)
        self.assertAlmostEqual((shots[-1]['at'] - shots[0]['at']) / 66, AVENGER_INTERVAL, delta=.0003)
        self.assertFalse(any(e.kind == 'reload' for e in events))
        self.assertEqual((self.jet.ammo, self.jet.clip), (491, 13))
        self.assertEqual(magazine_hud_message(self.jet, 13), autocannon_hud_message(0x8000500d))
        self.assertTrue(self.jet.autocannon.locked)
        self.select(2)
        self.hold(True, 2)
        self.assertEqual(self.jet.ammo, 6)
        self.hold(False, 2)
        self.hold(True, 5)
        self.assertEqual(self.jet.ammo, 5)
        self.assertTrue(self.jet.autocannon.locked)
        self.assertEqual(magazine_hud_message(self.jet, 5), autocannon_hud_message(0x80000605))
        self.assertEqual(sum(e.kind == 'shot' for e in self.arena.drain_events()), 1)
        self.hold(False, 24)
        self.select(3)
        self.hold(True, 1)
        self.assertEqual(self.jet.ammo, 34)
        self.assertEqual(magazine_hud_message(self.jet, 34), autocannon_hud_message(0x80002422))

    def test_native_launch_before_pilot_packet_does_not_fire_the_next_weapon(self):
        a, j = self.arena, self.jet
        self.select(2)
        j.ammo = j.clip = j.ammo_by_shell[2] = 1
        self.hold(False, 2)
        a.fire(1, a.simulation_time)
        self.assertEqual(j.shell_id, 1)
        self.hold(False, 1)
        self.hold(True, 4)
        self.assertEqual(j.ammo, 558)
        self.hold(False, 2)
        self.hold(True, 1)
        self.assertEqual(j.ammo, 557)

    def test_one_missile_per_press_and_no_autofire_after_last_rail(self):
        self.select(2)
        for station in range(6):
            self.assertEqual(_maverick_slots(self.jet), list(range(station, 6)))
            self.hold(True, 102)
            self.hold(False, 3)
        events = [e.data for e in self.arena.drain_events() if e.kind == 'shot']
        self.assertEqual([s['shell_id'] for s in events], [2]*6)
        self.assertEqual([round(s['origin'][0], 2) for s in events], [-4.02, 4.02, -3.65, 3.65, -3.28, 3.28])
        self.assertEqual((self.jet.shell_id, self.jet.ammo), (1, 558))

    def test_damage_follows_local_frame_and_repair_keeps_spent_ammo(self):
        a, j = self.arena, self.jet
        j.pose = Pose((287., 71., -428.), 1.78, -.37, .88)
        def hit(local, amount=160):
            p = j.pose
            point = matrix(p.yaw, p.pitch, p.roll) @ local + p.position
            return a._apply_a10_part_damage(j, point, amount)
        self.assertEqual(hit((0., 2., -6.)), 0)
        self.assertEqual(hit((1.5, 3., -4.)), 0)
        self.assertEqual(hit((-4., 2., -.5), 159), 0)
        self.assertEqual(hit((-4., 2., -.5)), 1)
        self.assertEqual(hit((-4., 2., -.5)), 0)
        self.assertEqual(_maverick_slots(j), [1, 3, 5])
        self.assertEqual(hit((-2.85, 3., -7.2)), 4)
        self.assertEqual(hit((2.85, 3., -7.2)), 8)
        self.assertEqual(j._a10_damage, 13)
        self.assertTrue(a._has_damaged_modules(j))
        self.select(2)
        self.hold(True, 1)
        self.assertEqual(_maverick_slots(j), [3, 5])
        self.assertEqual(hit((4., 2., -.5)), 2)
        self.assertEqual((j._a10_damage, j.ammo_by_shell[2]), (15, 0))
        a._repair_tracks(j, a.simulation_time)
        self.assertEqual((j._a10_damage, j._jet_next, j.ammo_by_shell[2]), (0, 0., 0))
        j.sandbox_god_mode = True
        self.assertEqual(hit((-4., 2., -.5), 600), 0)

    def test_pods_lose_only_the_remaining_rockets_on_the_discarded_side(self):
        a, j = self.arena, self.jet
        self.select(3)
        self.hold(True, 1)
        self.hold(False, 10)
        self.select(1)
        self.assertEqual(a._apply_a10_part_damage(j, (5., 67., -.5), 240), 2)
        self.select(3)
        self.assertEqual((j.clip, j.ammo, j.clip_size), (17, 17, 18))
        self.assertEqual(magazine_hud_message(j, 17), autocannon_hud_message(0x80001211))
        a.drain_events()
        self.hold(True, 1)
        shots = [e.data for e in a.drain_events() if e.kind == 'shot']
        self.assertEqual(len(shots), 1)
        self.assertAlmostEqual(shots[0]['origin'][0], -4.733)
        self.assertEqual(j.clip, 16)
        self.assertEqual(a._apply_a10_part_damage(j, (-5., 67., -.5), 240), 1)
        self.assertEqual((j.shell_id, j.ammo_by_shell[2], j.ammo_by_shell[3]), (1, 0, 0))
        a._repair_tracks(j, a.simulation_time)
        self.assertEqual((j.ammo_by_shell[2], j.ammo_by_shell[3]), (0, 0))

    def test_repair_does_not_move_remaining_stores_to_the_new_wing(self):
        a, j = self.arena, self.jet
        self.select(2)
        self.select(3)
        self.select(1)
        for _ in range(2):
            self.assertEqual(a._apply_a10_part_damage(j, (5., 67., -.5), 240), 2)
            a._repair_tracks(j, a.simulation_time)
            self.assertEqual((j._a10_damage, j._a10_empty_wings), (0, 2))
            self.assertEqual(_maverick_slots(j), [0, 2, 4])
            self.assertEqual((j.ammo_by_shell[2], j.ammo_by_shell[3]), (3, 18))
        self.select(2)
        a.drain_events()
        self.hold(True, 1)
        self.hold(False, 10)
        self.assertEqual(_maverick_slots(j), [2, 4])
        self.select(3)
        self.hold(True, 1)
        shot_x = [round(e.data['origin'][0], 3) for e in a.drain_events() if e.kind == 'shot']
        self.assertEqual(shot_x, [-4.02, -4.733])
        self.assertEqual(a._apply_a10_part_damage(j, (-5., 67., -.5), 240), 1)
        self.assertEqual((j.ammo_by_shell[2], j.ammo_by_shell[3]), (0, 0))

    def test_unlimited_repair_replaces_only_the_missing_mounts(self):
        a, j = self.arena, self.jet
        a.unlimited_ammo = True
        self.select(2)
        self.hold(True, 1)
        self.hold(False, 103)
        self.select(3)
        self.hold(True, 1)
        self.hold(False, 9)
        self.assertEqual(a._apply_a10_part_damage(j, (5., 67., -.5), 240), 2)
        self.assertEqual(_maverick_slots(j), [2, 4])
        a._repair_tracks(j, a.simulation_time)
        self.assertEqual((j._a10_empty_wings, j.clip, j.clip_size), (0, 35, 36))
        self.assertEqual(_maverick_slots(j), [1, 2, 3, 4, 5])

    def test_unlimited_mode_never_refills_a_missing_pylon(self):
        a, j = self.arena, self.jet
        a.unlimited_ammo = True
        self.select(2)
        self.hold(True, 1)
        self.hold(False, 101)
        a._apply_a10_part_damage(j, (-5., 67., -.5), 240)
        self.assertEqual(_maverick_slots(j), [1, 3, 5])
        for _ in range(3):
            self.hold(True, 2)
            self.hold(False, 106)
        self.assertEqual(j.clip, 0)
        self.hold(False, 400)
        self.assertEqual((j.clip, j.clip_size, j.ammo), (3, 3, 3))
        self.assertEqual(_maverick_slots(j), [1, 3, 5])
        a._apply_a10_part_damage(j, (5., 67., -.5), 240)
        self.assertEqual((j.shell_id, j.ammo_by_shell[3]), (1, 0))
        a._repair_tracks(j, a.simulation_time)
        self.select(2)
        self.assertEqual((j.clip, j.clip_size, j.ammo), (6, 6, 6))

    def test_damage_filter_retains_the_engine_overlapping_the_wing(self):
        pose = Pose((310., 71., -157.), .7, .2, -.8)
        rot = matrix(pose.yaw, pose.pitch, pose.roll)
        points = [(-1.5, 3.5, -1.68), (-1.5, 2.45, -1.68), (1.5, 2.45, -.3)]
        hits = [NS(point=rot @ xyz + pose.position) for xyz in points]
        kept = airframe.surviving_hits(hits, 1, pose, rot)
        self.assertEqual([id(h) for h in kept], [id(hits[0]), id(hits[2])])

    def test_wing_contact_does_not_carry_forgiven_damage_to_next_tick(self):
        a, j = self.arena, self.jet
        hit = dict(entity=j.entity_id, point=(0., 65., 0.), local_point=(-5., 2., -.5),
                   speed=37., fraction=1., normal=(1., 0., 0.), kind='side')
        a._fall_impacts([hit], a.simulation_time)
        self.assertEqual((j._a10_damage, j.health), (1, 1496))
        a._fall_impacts([dict(hit, fraction=.001)], a.simulation_time)
        self.assertEqual(j.health, 1494)
        self.assertLessEqual(abs(a.fall_hp_carry[j.entity_id]), .5)
        a.sandbox_enabled = True
        a._sbx_restore_hp(1, None)
        self.assertEqual((j._a10_damage, j.health), (0, 2200))


class AirspaceTests(TestCase):
    def test_wheel_stations_balance_about_the_origin_of_the_m103_rig(self):
        from itertools import product
        box = list(product((-1., 1.), (1., 2.), (-3., 3.)))
        assets = NS(definition=NS(name=airframe.A10), tank_shapes=[('hull', np.array(box * 7))])
        layout = CollisionWorld._build_support_layout(assets)
        self.assertEqual(len(layout.a), 3)
        self.assertTrue(layout.full_support[1])
        self.assertEqual(layout.full_support[2], 3)
        self.assertTrue(np.all(layout.weight > 0.))
        self.assertAlmostEqual(layout.weight.sum(), 1.)
        self.assertAlmostEqual(layout.a @ layout.weight, 0.)
        self.assertAlmostEqual(layout.b @ layout.weight, 0.)
        for x, z in ((-2.62, -.337), (2.62, -.337), (.289, 4.854)):
            self.assertEqual(layout.track_profile(x, z), 0.)
        self.assertIsNone(layout.track_profile(.85, 2.2))

    def test_outer_surface_has_no_faces_inside_arena(self):
        verts = np.array([(15., 30., 0.), (20., 30., 3.), (20., 31., 2.), (0., 0., 0.)])
        faces = np.array([(0, 1, 2), (0, 1, 3)])
        selected = _exterior_faces(verts, faces, (-10., -10., 10., 10.))
        self.assertEqual(selected.tolist(), [[0, 1, 2]])

    def test_only_jet_sees_wider_limits_and_exterior_relief(self):
        w = object.__new__(CollisionWorld)
        w.assets = NS(bounds=(-250., -250., 250., 250.))
        w.terrain = NS(MIN=-300., MIN_Z=-300., MAX_X=300., MAX_Z=300., WIDTH=600.,
                       DEPTH=600., size=512, height=lambda x, z: 43.)
        w.airspace_entities = frozenset({200})
        w._static_ray = lambda a, b: (1, -1, .7, (a[0], 151., a[2]))
        self.assertEqual(w.movement_bounds(201), w.assets.bounds)
        self.assertAlmostEqual(w.movement_bounds(200)[2], 648.828125)
        self.assertEqual(w.flight_height(0., 0.), 43.)
        self.assertEqual(w.flight_height(525., 547.), 151.)
        self.assertGreater(w.flight_terrain_ahead(195., 0., 43., 0.), 130.)
