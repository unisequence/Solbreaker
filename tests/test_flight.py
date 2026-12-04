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
            bounds=bounds, rotation=R, apply_gravity=True,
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

        dive_ctrl = FlightController(JET_PLANE_SPEC, FlightState(mode=ControlMode.DIRECT, throttle=0.5))
        _, v_dive, _, _ = _simulate(
            dive_ctrl, 60, FlightInput(), pos=(0.0, 220.0, 0.0),
            vel=(0.0, -30.0, 52.0), pitch=math.radians(30.0),  # +pitch = nose down in BigWorld
        )
        self.assertGreater(math.hypot(*v_dive), 68.0)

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
