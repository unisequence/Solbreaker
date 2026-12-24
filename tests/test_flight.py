import math
from unittest import TestCase

import numpy as np

from solbreaker.collision import Pose
from solbreaker.flight import (
    ControlMode,
    FlightController,
    FlightInput,
    FlightState,
    HELICOPTER_SPEC,
    JET_PLANE_SPEC,
    PROP_PLANE_SPEC,
    VehicleKind,
)
from solbreaker.orientation import matrix


def _integrate_rotation(R: np.ndarray, omega: tuple[float, float, float], dt: float) -> np.ndarray:
    """Rodrigues integration of a 3x3 rotation matrix by world angular velocity."""
    w = np.asarray(omega, dtype=float)
    angle = float(np.linalg.norm(w)) * dt
    if angle < 1e-9:
        return R
    axis = w / float(np.linalg.norm(w))
    x, y, z = axis
    K = np.array(((0.0, -z, y), (z, 0.0, -x), (-y, x, 0.0)), dtype=float)
    dR = np.eye(3) + math.sin(angle) * K + (1.0 - math.cos(angle)) * (K @ K)
    return dR @ R


def _simulate(
    ctrl: FlightController,
    steps: int,
    input_fn,
    *,
    pos=(0.0, 60.0, 0.0),
    vel=(0.0, 0.0, 50.0),
    yaw=0.0,
    pitch=0.0,
    roll=0.0,
    dt=1.0 / 30.0,
    ground=0.0,
    gravity=9.81,
    bounds=None,
    damage_mask=0,
):
    R = matrix(yaw, pitch, roll)
    p = np.asarray(pos, dtype=float)
    v = tuple(float(c) for c in vel)
    spin = (0.0, 0.0, 0.0)
    for i in range(steps):
        pose = Pose((float(p[0]), float(p[1]), float(p[2])), 0.0)
        inp = input_fn(i, p, v, R) if callable(input_fn) else input_fn
        v, spin = ctrl.step(
            pose, v, spin, ground, inp, gravity, dt,
            bounds=bounds, rotation=R, apply_gravity=True, damage_mask=damage_mask,
        )
        p = p + np.asarray(v, dtype=float) * dt
        R = _integrate_rotation(R, spin, dt)
    return p, v, spin, R


class FlightControllerTests(TestCase):
    def test_pilot_axis_signs_match_bigworld_basis(self):
        # Pitch up (+1) lifts nose (+Y).
        ctrl = FlightController(PROP_PLANE_SPEC, FlightState(mode=ControlMode.DIRECT, throttle=0.7))
        _, _, _, R = _simulate(ctrl, 15, FlightInput(pitch=1.0), vel=(0.0, 0.0, 50.0))
        self.assertGreater(R[1, 2], 0.25)

        # Roll right (+1) drops right wing (right.y < 0).
        ctrl = FlightController(PROP_PLANE_SPEC, FlightState(mode=ControlMode.DIRECT, throttle=0.7))
        _, _, _, R = _simulate(ctrl, 15, FlightInput(roll=1.0), vel=(0.0, 0.0, 50.0))
        self.assertLess(R[1, 0], -0.25)

        # Yaw right (+1) swings nose toward +X.
        ctrl = FlightController(PROP_PLANE_SPEC, FlightState(mode=ControlMode.DIRECT, throttle=0.7))
        _, _, _, R = _simulate(ctrl, 15, FlightInput(yaw=1.0), vel=(0.0, 0.0, 50.0))
        self.assertGreater(R[0, 2], 0.15)

    def test_bullet_and_standalone_gravity_modes_are_exact_equivalents(self):
        pose = Pose((0.0, 80.0, 0.0), 0.0)
        vel = (0.0, 0.0, 52.0)
        spin = (0.0, 0.0, 0.0)
        inp = FlightInput(aim_dir=(0.0, 0.0, 1.0))
        dt, g = 1.0 / 30.0, 9.81
        c1 = FlightController(PROP_PLANE_SPEC)
        c2 = FlightController(PROP_PLANE_SPEC)
        v_bullet, w1 = c1.step(pose, vel, spin, 0.0, inp, g, dt, apply_gravity=False)
        v_standalone, w2 = c2.step(pose, vel, spin, 0.0, inp, g, dt, apply_gravity=True)
        self.assertAlmostEqual(v_bullet[0], v_standalone[0], places=9)
        self.assertAlmostEqual(v_bullet[1] - g * dt, v_standalone[1], places=9)
        self.assertAlmostEqual(v_bullet[2], v_standalone[2], places=9)
        self.assertEqual(w1, w2)

    def test_airplane_cruises_level_and_wep_accelerates(self):
        ctrl = FlightController(PROP_PLANE_SPEC, FlightState(mode=ControlMode.MOUSE_AIM, throttle=0.75))
        p, v, _, _ = _simulate(ctrl, 90, FlightInput(aim_dir=(0.0, 0.0, 1.0)), vel=(0.0, 0.0, 52.0))
        self.assertGreater(p[1], 55.0)
        self.assertLess(p[1], 65.0)
        cruise_speed = math.hypot(*v)

        wep_ctrl = FlightController(PROP_PLANE_SPEC, FlightState(mode=ControlMode.MOUSE_AIM, throttle=1.0))
        _, v_wep, _, _ = _simulate(
            wep_ctrl, 150, FlightInput(aim_dir=(0.0, 0.0, 1.0), wep=True), vel=(0.0, 0.0, 52.0),
        )
        self.assertGreater(math.hypot(*v_wep), cruise_speed + 12.0)

    def test_airplane_stalls_below_stall_speed_and_gains_speed_in_dive(self):
        stall_ctrl = FlightController(PROP_PLANE_SPEC, FlightState(mode=ControlMode.DIRECT, throttle=0.0))
        p, v, _, _ = _simulate(stall_ctrl, 45, FlightInput(), vel=(0.0, 0.0, 8.0))
        self.assertTrue(stall_ctrl.state.stalling)
        self.assertLess(p[1], 56.0)
        self.assertLess(v[1], -3.0)

        # Compare at the same initial speed and throttle. At the old 60 m/s
        # start the scaled jet is already faster than its half-power dive.
        cruise = JET_PLANE_SPEC.cruise_speed
        def speed_after(pitch):
            jet = FlightController(JET_PLANE_SPEC, FlightState(mode=ControlMode.DIRECT, throttle=0.5))
            _, velocity, _, _ = _simulate(
                jet, 60, FlightInput(), pos=(0., 220., 0.),
                vel=(0., -cruise * math.sin(pitch), cruise * math.cos(pitch)), pitch=pitch,
            )
            return math.hypot(*velocity)
        dive = speed_after(math.radians(30.))
        self.assertGreater(dive, cruise + 3.)
        self.assertGreater(dive, speed_after(0.) + 5.)

    def test_jet_holds_level_after_launch_with_stock_downward_camera(self):
        pitch = math.radians(-15.)
        ctrl = FlightController(JET_PLANE_SPEC, FlightState(
            throttle=.78, launch_remaining=2.25, launch_pitch=pitch))
        def launch(i, *_):
            return FlightInput(aim_dir=(0., math.sin(pitch), math.cos(pitch)), pitch=float(i < 9))
        pos, vel, spin, orientation = _simulate(
            ctrl, 205, launch, pos=(0., 0., 0.), vel=(0., 20., 32.), pitch=math.radians(7.))
        self.assertGreater(pos[1], 30.)
        self.assertLess(pos[1], 50.)
        self.assertLess(abs(vel[1]), .1)
        self.assertLess(math.hypot(*spin), .01)
        self.assertGreater(orientation[2, 2], .999)

    def test_jet_camera_turn_holds_altitude_and_settles_without_roll_reversal(self):
        for side in (-1., 1.):
            ctrl = FlightController(JET_PLANE_SPEC, FlightState(throttle=.78))
            banks = []
            def turn(i, p, v, r):
                banks.append(-r[1, 0] * side)
                return FlightInput(aim_dir=(side, 0., 0.))
            pos, _, spin, orientation = _simulate(ctrl, 165, turn)
            self.assertGreater(max(banks), .65)
            self.assertGreater(min(banks), -.02)
            self.assertLess(abs(pos[1] - 60.), 5.)
            self.assertLess(math.hypot(*spin), .02)
            self.assertGreater(side * orientation[0, 2], .999)

    def test_missing_wing_overpowers_mouse_aim_but_fin_loss_allows_recovery(self):
        for side, bit in ((-1, 1), (1, 2)):
            with self.subTest(side=side):
                ctrl = FlightController(JET_PLANE_SPEC, FlightState(throttle=.78))
                inp = FlightInput(aim_dir=(0., 0., 1.))
                samples = []
                def record(i, p, v, rotation):
                    samples.append(rotation.copy())
                    return inp
                pos, _, _, rot = _simulate(ctrl, 180, record, pos=(0., 180., 0.),
                                           dt=1./60., damage_mask=bit)
                self.assertGreater(-side * samples[60][1, 0], .6)
                self.assertLess(rot[1, 1], -.6)
                self.assertLess(pos[1], 165.)
                self.assertFalse(ctrl.state.landing)
                ctrl = FlightController(JET_PLANE_SPEC, FlightState(throttle=.78))
                _, _, _, rot = _simulate(ctrl, 180, inp, dt=1./60., damage_mask=bit << 2)
                self.assertGreater(side * rot[0, 2], .1)
                self.assertGreater(rot[1, 1], .75)

    def test_powered_jet_follows_mouse_or_stick_down_to_contact(self):
        for command in (FlightInput(aim_dir=(0., -.16, .99), terrain_ahead=80.),
                        FlightInput(pitch=-1., terrain_ahead=80.)):
            with self.subTest(command=command):
                def dive(height):
                    ctrl = FlightController(JET_PLANE_SPEC, FlightState(throttle=.78))
                    result = _simulate(ctrl, 65, command, pos=(0., height, 0.),
                                       vel=(0., -5., 48.), dt=1./60.)
                    self.assertFalse(ctrl.state.landing)
                    return result

                low, high = dive(2.), dive(102.)
                # No collision solver here. The instructor must let Rapier
                # handle contact instead of changing pitch or sink rate.
                self.assertLess(low[0][1], 0.)
                self.assertLess(low[1][1], -4.)
                np.testing.assert_allclose(low[0], high[0] - (0., 100., 0.), atol=1e-8)
                for a, b in zip(low[1:], high[1:]):
                    np.testing.assert_allclose(a, b, atol=1e-8)

    def test_jet_can_strafe_level_below_old_floor_and_dive_in_boundary_turn(self):
        ctrl = FlightController(JET_PLANE_SPEC, FlightState(throttle=.78))
        pos, vel, _, _ = _simulate(ctrl, 180, FlightInput(aim_dir=(0., 0., 1.), terrain_ahead=30.),
                                    pos=(0., 2., 0.), dt=1./60.)
        self.assertAlmostEqual(pos[1], 2.)
        self.assertAlmostEqual(vel[1], 0.)
        cmd = FlightInput(aim_dir=(0., -.15, .99), landing_bounds=(-250., -250., 250., 250.))
        _simulate(ctrl, 1, cmd, pos=(0., 7., 600.), bounds=(-650., -650., 650., 650.))
        self.assertIsNotNone(ctrl.state.return_course)
        self.assertLess(ctrl.state.surfaces[0], -.1)

    def test_idle_jet_returns_to_real_landing_area(self):
        ctrl = FlightController(JET_PLANE_SPEC, FlightState(throttle=0.))
        inp = FlightInput(aim_dir=(0., 0., 1.), landing_bounds=(-250., -250., 250., 250.))
        approach = []
        def record(i, p, v, rotation):
            approach.append((p.copy(), ctrl.state.landing))
            return inp
        _simulate(ctrl, 1050, record, pos=(0., 45., 410.), vel=(0., 0., 43.),
                  bounds=(-650., -650., 650., 650.))
        self.assertTrue(any(land for _, land in approach))
        self.assertLess(max(p[2] for p, _ in approach), 650.)
        self.assertGreater(min(p[1] for p, land in approach if p[2] > 250.), 10.)
        self.assertFalse(any(land and p[2] > 250. for p, land in approach))

    def test_jet_airbrake_and_power_off(self):
        normal = FlightController(JET_PLANE_SPEC)
        braking = FlightController(JET_PLANE_SPEC)
        _, vel, _, _ = _simulate(normal, 40, FlightInput())
        _, slower, _, _ = _simulate(braking, 40, FlightInput(brake=True))
        self.assertTrue(braking.state.braking)
        self.assertLess(math.hypot(*slower), math.hypot(*vel) - 8.)
        pos, _, _, _ = _simulate(braking, 90, FlightInput(throttle_delta=1., engine_off=True))
        self.assertEqual(braking.state.throttle, 0.)
        self.assertTrue(braking.state.landing)
        self.assertLess(pos[1], 48.)

    def test_jet_turns_back_from_sides_and_corners_before_losing_airspeed(self):
        bounds = (-255., -255., 255., 255.)
        for angle in (0., 20., 45., 90., 155., 225., 315.):
            with self.subTest(angle=angle):
                ctrl = FlightController(JET_PLANE_SPEC, FlightState(throttle=.78))
                yaw = math.radians(angle)
                aim = (math.sin(yaw), 0., math.cos(yaw))
                speeds, positions, turns = [], [], []

                def hold(i, p, v, rotation):
                    speeds.append(math.hypot(*v))
                    positions.append(max(abs(p[0]), abs(p[2])))
                    turns.append(ctrl.state.return_course is not None)
                    return FlightInput(aim_dir=aim)

                _simulate(ctrl, 450, hold, vel=tuple(x*53. for x in aim), yaw=yaw, bounds=bounds)
                self.assertIn(True, turns)
                self.assertIn(False, turns[turns.index(True):])
                self.assertLess(max(positions), 239.)
                self.assertGreater(min(speeds), 2.*JET_PLANE_SPEC.stall_speed)
                self.assertLessEqual(sum(b and not a for a, b in zip(turns, turns[1:])), 2)

    def test_jet_idle_approach_turns_in_before_the_border_and_flares(self):
        bounds = (-256., -251., 260., 254.3)
        # Desert Sands eastbound approach, outbound corner, and short final.
        for x, z, altitude, speed, heading, expect_turn in (
                (113., -70., 43., 37., 100., True),
                (160., 160., 15., 55., 45., True),
                (0., 0., 8., 22., 0., False)):
            with self.subTest(x=x, z=z, heading=heading):
                ctrl = FlightController(JET_PLANE_SPEC, FlightState(throttle=0.))
                yaw = math.radians(heading)
                aim = (math.sin(yaw), 0., math.cos(yaw))
                samples = []

                def approach(i, p, v, rotation):
                    if not samples or samples[-1][0] > .8:
                        margin = min(p[0] - bounds[0], p[2] - bounds[1],
                                     bounds[2] - p[0], bounds[3] - p[2])
                        samples.append((p[1], margin, v[1], rotation[1, 0], ctrl.state.stalling,
                                        ctrl.state.return_course is not None))
                    return FlightInput(aim_dir=aim)

                _simulate(ctrl, 20 * 30, approach, bounds=bounds, yaw=yaw,
                          pos=(x, altitude, z), vel=tuple(speed * a for a in aim))
                self.assertEqual(any(row[5] for row in samples), expect_turn)
                self.assertGreater(min(row[1] for row in samples), 16.)
                self.assertFalse(any(row[4] for row in samples))
                agl, _, sink, tilt, _, _ = samples[-1]
                self.assertLessEqual(agl, .8)
                self.assertGreater(sink, -1.7)
                self.assertLess(abs(tilt), .08)

    def test_mouse_aim_turns_onto_target_and_keyboard_overrides_cleanly(self):
        # Target 90 degrees to the right (+X). Plane should bank right and align nose toward +X.
        ctrl = FlightController(PROP_PLANE_SPEC, FlightState(mode=ControlMode.MOUSE_AIM, throttle=0.85))
        _, _, _, R = _simulate(ctrl, 120, FlightInput(aim_dir=(1.0, 0.0, 0.0)), vel=(0.0, 0.0, 52.0))
        self.assertGreater(R[0, 2], 0.85)  # nose pointing strongly +X

        # Keyboard roll override (-1 = left) beats right-pointing Mouse Aim with zero fighting.
        ov = FlightController(PROP_PLANE_SPEC, FlightState(mode=ControlMode.MOUSE_AIM, throttle=0.85))
        _, _, _, R_ov = _simulate(
            ov, 20, FlightInput(aim_dir=(1.0, 0.0, 0.0), roll=-1.0), vel=(0.0, 0.0, 52.0),
        )
        self.assertGreater(R_ov[1, 0], 0.3)  # right wing UP => rolled left

        # Free look (C key) detaches Instructor from rear-facing camera.
        fl = FlightController(PROP_PLANE_SPEC, FlightState(mode=ControlMode.MOUSE_AIM, throttle=0.8))
        _, _, _, R_fl = _simulate(
            fl, 45, FlightInput(aim_dir=(0.0, 0.0, -1.0), free_look=True), vel=(0.0, 0.0, 52.0),
        )
        self.assertGreater(R_fl[2, 2], 0.95)  # still flying straight +Z

    def test_mode_switching_simplified_envelope_and_direct_360_roll(self):
        ctrl = FlightController(PROP_PLANE_SPEC)
        self.assertIs(ctrl.state.mode, ControlMode.MOUSE_AIM)
        self.assertIs(ctrl.cycle_mode(), ControlMode.SIMPLIFIED)
        # Simplified holds roll within max_bank.
        _, _, _, R_simp = _simulate(ctrl, 60, FlightInput(roll=1.0), vel=(0.0, 0.0, 52.0))
        self.assertGreater(R_simp[1, 1], 0.15)  # did not invert

        # Direct allows full inverted flight / 360 roll without gimbal lock.
        self.assertIs(ctrl.cycle_mode(), ControlMode.DIRECT)
        inverted_seen = False
        R = matrix(0.0, 0.0, 0.0)
        p = np.array((0.0, 100.0, 0.0))
        v = (0.0, 0.0, 55.0)
        spin = (0.0, 0.0, 0.0)
        for _ in range(90):
            v, spin = ctrl.step(
                Pose(tuple(p), 0.0), v, spin, 0.0, FlightInput(roll=1.0),
                9.81, 1.0 / 30.0, rotation=R, apply_gravity=True,
            )
            p = p + np.asarray(v) * (1.0 / 30.0)
            R = _integrate_rotation(R, spin, 1.0 / 30.0)
            if R[1, 1] < -0.8:
                inverted_seen = True
        self.assertTrue(inverted_seen)

    def test_helicopter_collective_hover_autopilot_and_manual_roll(self):
        # Neutral collective holds altitude; high collective climbs.
        heli = FlightController(HELICOPTER_SPEC, FlightState(mode=ControlMode.SIMPLIFIED, throttle=0.5))
        p0, _, _, _ = _simulate(heli, 60, FlightInput(), pos=(0.0, 40.0, 0.0), vel=(0.0, 0.0, 0.0))
        self.assertAlmostEqual(p0[1], 40.0, delta=0.5)

        climb = FlightController(HELICOPTER_SPEC, FlightState(mode=ControlMode.SIMPLIFIED, throttle=0.95))
        p_up, v_up, _, _ = _simulate(climb, 45, FlightInput(), pos=(0.0, 40.0, 0.0), vel=(0.0, 0.0, 0.0))
        self.assertGreater(p_up[1], 48.0)
        self.assertGreater(v_up[1], 4.0)

        # Hover autopilot brakes horizontal drift and holds altitude.
        hov = FlightController(HELICOPTER_SPEC, FlightState(mode=ControlMode.MOUSE_AIM, throttle=0.5))
        p_h, v_h, _, _ = _simulate(
            hov, 120, FlightInput(hover=True), pos=(0.0, 50.0, 0.0), vel=(14.0, 3.0, -10.0),
        )
        self.assertLess(math.hypot(v_h[0], v_h[2]), 3.5)
        self.assertAlmostEqual(p_h[1], 50.0, delta=2.5)

        # Manual roll flag preserves bank angle instead of auto-leveling.
        mr = FlightController(HELICOPTER_SPEC, FlightState(mode=ControlMode.MOUSE_AIM, throttle=0.55, manual_roll=True))
        _, _, _, R_mr = _simulate(
            mr, 45, FlightInput(aim_dir=(0.0, 0.0, 1.0)),
            pos=(0.0, 50.0, 0.0), vel=(0.0, 0.0, 10.0), roll=-math.radians(25.0),
        )
        self.assertLess(R_mr[1, 0], -0.25)

    def test_bounds_ceiling_and_sandbox_input_adapter(self):
        ctrl = FlightController(JET_PLANE_SPEC, FlightState(mode=ControlMode.MOUSE_AIM, throttle=1.0))
        p, v, _, _ = _simulate(
            ctrl, 90, FlightInput(aim_dir=(0.0, 0.8, 0.6), wep=True),
            pos=(0.0, 290.0, 260.0), vel=(0.0, 10.0, 75.0),
            bounds=(-300.0, -300.0, 300.0, 300.0),
        )
        self.assertLess(p[2], 300.0)
        self.assertLess(p[1], 325.0)

        plane_in = FlightInput.from_sandbox(1 | 8, 1 | 4, aim_dir=(0.0, 0.0, 1.0), kind=VehicleKind.AIRPLANE)
        self.assertEqual((plane_in.throttle_delta, plane_in.roll, plane_in.pitch, plane_in.wep), (1.0, 1.0, 1.0, True))
        heli_in = FlightInput.from_sandbox(1 | 4, 8, kind=VehicleKind.HELICOPTER, hover=True)
        self.assertEqual((heli_in.pitch, heli_in.roll, heli_in.throttle_delta, heli_in.hover), (-1.0, -1.0, -1.0, True))
