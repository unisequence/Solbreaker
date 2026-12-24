"""Unified arcade/sim-lite flight controller core for airplanes and helicopters.

Designed as a standalone, Bullet-compatible 6-DOF control foundation modeled
after War Thunder's control layers:
- ``ControlMode.MOUSE_AIM``: Instructor steers toward a 3D aim vector while
  keyboard axis inputs cleanly override individual axes without rubber-banding,
  and ``free_look`` detaches the Instructor from the camera vector.
- ``ControlMode.SIMPLIFIED``: Direct axis inputs with Instructor envelope
  protection (anti-stall, tilt limits, gentle auto-leveling).
- ``ControlMode.DIRECT``: Unconstrained manual pitch/roll/yaw authority.

All attitude math runs in the vehicle's body frame (``orientation.matrix``),
avoiding Euler gimbal lock during vertical climbs, dives, loops, and rolls.
``FlightController.step`` returns ``(velocity, angular_velocity)`` directly
compatible with ``CollisionWorld.set_flight_velocity``.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

import numpy as np

from .orientation import matrix

_DEADZONE = 0.05
_WORLD_UP = np.array((0.0, 1.0, 0.0), dtype=float)


class VehicleKind(Enum):
    AIRPLANE = 'airplane'
    HELICOPTER = 'helicopter'


class ControlMode(Enum):
    MOUSE_AIM = 'mouse_aim'
    SIMPLIFIED = 'simplified'
    DIRECT = 'direct'


_MODE_ORDER = (ControlMode.MOUSE_AIM, ControlMode.SIMPLIFIED, ControlMode.DIRECT)


@dataclass(frozen=True)
class FlightSpec:
    """Tuning parameters for a fixed-wing aircraft or helicopter."""
    kind: VehicleKind
    cruise_speed: float
    max_speed: float
    stall_speed: float
    wep_multiplier: float
    max_thrust: float
    lift_factor: float
    drag_lateral: float
    drag_vertical: float
    pitch_rate: float
    roll_rate: float
    yaw_rate: float
    angular_accel: float
    max_bank: float
    max_pitch: float
    max_altitude: float = 220.0
    min_clearance: float = 1.5
    throttle_rate: float = 0.65
    jet_assist: bool = False

    @property
    def drag_forward(self) -> float:
        return self.max_thrust * self.wep_multiplier / max(self.max_speed ** 2, 1.0)


PROP_PLANE_SPEC = FlightSpec(
    kind=VehicleKind.AIRPLANE,
    cruise_speed=52.0,
    max_speed=72.0,
    stall_speed=18.0,
    wep_multiplier=1.22,
    max_thrust=20.0,
    lift_factor=34.0,
    drag_lateral=2.4,
    drag_vertical=1.6,
    pitch_rate=1.65,
    roll_rate=2.7,
    yaw_rate=0.85,
    angular_accel=7.5,
    max_bank=math.radians(68.0),
    max_pitch=math.radians(52.0),
    max_altitude=240.0,
)

JET_IDLE_THROTTLE = .12

JET_PLANE_SPEC = FlightSpec(
    kind=VehicleKind.AIRPLANE,
    cruise_speed=46.0,
    max_speed=68.0,
    stall_speed=14.0,
    wep_multiplier=1.22,
    max_thrust=22.0,
    lift_factor=36.0,
    drag_lateral=2.4,
    drag_vertical=1.6,
    pitch_rate=1.45,
    roll_rate=2.35,
    yaw_rate=0.85,
    angular_accel=6.5,
    max_bank=math.radians(68.0),
    max_pitch=math.radians(55.0),
    max_altitude=260.0,
    jet_assist=True,
)

HELICOPTER_SPEC = FlightSpec(
    kind=VehicleKind.HELICOPTER,
    cruise_speed=36.0,
    max_speed=52.0,
    stall_speed=0.0,
    wep_multiplier=1.22,
    max_thrust=24.0,
    lift_factor=0.0,
    drag_lateral=0.22,
    drag_vertical=0.75,
    pitch_rate=1.60,
    roll_rate=1.95,
    yaw_rate=1.45,
    angular_accel=7.0,
    max_bank=math.radians(42.0),
    max_pitch=math.radians(38.0),
    max_altitude=85.0,
)


@dataclass(frozen=True)
class FlightInput:
    """Normalized pilot inputs shared across control modes.

    Pilot sign convention (independent of BigWorld's nose-down pitch sign):
    - ``pitch``: +1 pull nose up, -1 push nose down.
    - ``roll``:  +1 bank right (right wing down), -1 bank left.
    - ``yaw``:   +1 nose right, -1 nose left.
    """
    pitch: float = 0.0
    roll: float = 0.0
    yaw: float = 0.0
    throttle_delta: float = 0.0
    throttle_target: float | None = None
    wep: bool = False
    aim_dir: tuple[float, float, float] | None = None
    free_look: bool = False
    hover: bool | None = None
    manual_roll: bool | None = None
    brake: bool = False
    engine_off: bool = False
    terrain_ahead: float | None = None
    landing_bounds: tuple[float, float, float, float] | None = None

    @classmethod
    def from_sandbox(
        cls,
        drive: int,
        flags: int,
        *,
        aim_dir: tuple[float, float, float] | None = None,
        kind: VehicleKind = VehicleKind.AIRPLANE,
        free_look: bool = False,
        hover: bool | None = None,
    ) -> 'FlightInput':
        """Map existing sandbox WASD + Space/Ctrl + Boost bitmasks to FlightInput."""
        # sandbox bits: drive 1=W, 2=S, 4=A, 8=D; flags 1=BOOST, 4=ASCEND, 8=DESCEND.
        w_s = float(bool(drive & 1)) - float(bool(drive & 2))
        a_d = float(bool(drive & 8)) - float(bool(drive & 4))
        asc_desc = float(bool(flags & 4)) - float(bool(flags & 8))
        wep = bool(flags & 1)
        if kind is VehicleKind.HELICOPTER:
            # Helicopter: W/S cyclic forward/back (-pitch/+pitch), A/D roll, Space/Ctrl collective.
            return cls(
                pitch=-w_s,
                roll=a_d,
                yaw=0.0,
                throttle_delta=asc_desc,
                wep=wep,
                aim_dir=aim_dir,
                free_look=free_look,
                hover=hover,
            )
        # Airplane: W/S throttle, A/D roll, Space/Ctrl manual pitch override.
        return cls(
            pitch=asc_desc,
            roll=a_d,
            yaw=0.0,
            throttle_delta=w_s,
            wep=wep,
            aim_dir=aim_dir,
            free_look=free_look,
        )


@dataclass
class FlightState:
    """Mutable per-entity flight state kept across simulation ticks."""
    mode: ControlMode = ControlMode.MOUSE_AIM
    throttle: float = 0.65
    hover: bool = False
    hover_altitude: float | None = None
    manual_roll: bool = False
    airspeed: float = 0.0
    aoa: float = 0.0
    stalling: bool = False
    instructor_active: bool = False
    launch_remaining: float = 0.0
    launch_pitch: float | None = None
    return_course: float | None = None
    braking: bool = False
    landing: bool = False
    surfaces: tuple[float, float, float] = (0., 0., 0.)  # pitch, roll, yaw


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def _approach(value: float, target: float, rate: float, dt: float) -> float:
    step = rate * dt
    return value + _clamp(target - value, -step, step)


def _normalize(vec: np.ndarray) -> np.ndarray | None:
    norm = float(np.linalg.norm(vec))
    if not math.isfinite(norm) or norm < 1e-6:
        return None
    return vec / norm


def _basis(pose, rotation=None):
    R = matrix(pose.yaw, pose.pitch, pose.roll) if rotation is None else np.asarray(rotation, dtype=float)
    return R[:, 0], R[:, 1], R[:, 2]


def _horizon_angles(right: np.ndarray, up: np.ndarray, forward: np.ndarray) -> tuple[float, float]:
    """Return (pitch_up, bank_right) relative to world horizon without gimbal lock."""
    pitch_up = math.asin(_clamp(float(forward[1]), -1.0, 1.0))
    ref_up = _WORLD_UP - float(np.dot(_WORLD_UP, forward)) * forward
    norm = float(np.linalg.norm(ref_up))
    if norm < 0.08:
        return pitch_up, 0.0
    ref_up = ref_up / norm
    ref_right = np.cross(ref_up, forward)
    bank_right = math.atan2(-float(np.dot(right, ref_up)), float(np.dot(right, ref_right)))
    return pitch_up, bank_right


def _world_angular(
    right: np.ndarray,
    up: np.ndarray,
    forward: np.ndarray,
    pitch_up_rate: float,
    roll_right_rate: float,
    yaw_right_rate: float,
) -> np.ndarray:
    """Convert pilot body rates into BigWorld world-space angular velocity."""
    return -pitch_up_rate * right + yaw_right_rate * up - roll_right_rate * forward


def _body_rates(
    spin: np.ndarray,
    right: np.ndarray,
    up: np.ndarray,
    forward: np.ndarray,
) -> tuple[float, float, float]:
    return (
        -float(np.dot(spin, right)),
        -float(np.dot(spin, forward)),
        float(np.dot(spin, up)),
    )


def _apply_bounds(
    vel: np.ndarray,
    pos: tuple[float, float, float],
    ground: float,
    spec: FlightSpec,
    bounds: tuple[float, float, float, float] | None,
    dt: float,
) -> np.ndarray:
    out = vel.copy()
    x, y, z = pos
    ceiling = ground + spec.max_altitude
    if y > ceiling and out[1] > 0.0:
        out[1] = _approach(float(out[1]), 0.0, 22.0, dt)
    elif y > ceiling - 15.0 and out[1] > 0.0:
        cap = max(0.0, (ceiling - y) * 1.2)
        if out[1] > cap:
            out[1] = _approach(float(out[1]), cap, 16.0, dt)

    if bounds is not None:
        min_x, min_z, max_x, max_z = bounds
        margin = 10.0 if spec.kind is VehicleKind.HELICOPTER else 16.0
        brake = max(30.0, spec.max_speed * 0.9)
        for axis, coord, low, high in ((0, x, min_x, max_x), (2, z, min_z, max_z)):
            if high - low <= 2.0 * margin:
                continue
            fwd_cap = math.sqrt(2.0 * brake * max(0.0, high - coord - margin))
            rev_cap = math.sqrt(2.0 * brake * max(0.0, coord - low - margin))
            if coord >= high - margin and out[axis] > 0.0:
                out[axis] = 0.0
            elif coord <= low + margin and out[axis] < 0.0:
                out[axis] = 0.0
            else:
                clamped = _clamp(float(out[axis]), -rev_cap, fwd_cap)
                if clamped != out[axis]:
                    out[axis] = _approach(float(out[axis]), clamped, brake * 2.5, dt)
    return out


class FlightController:
    """Reusable fixed-wing & rotorcraft controller with WT-style control mixing."""

    def __init__(self, spec: FlightSpec = PROP_PLANE_SPEC, state: FlightState | None = None):
        self.spec = spec
        if state is None:
            default_throttle = 0.5 if spec.kind is VehicleKind.HELICOPTER else 0.72
            state = FlightState(throttle=default_throttle)
        self.state = state

    def set_mode(self, mode: ControlMode) -> ControlMode:
        self.state.mode = mode
        return mode

    def cycle_mode(self) -> ControlMode:
        idx = _MODE_ORDER.index(self.state.mode)
        self.state.mode = _MODE_ORDER[(idx + 1) % len(_MODE_ORDER)]
        return self.state.mode

    def step(
        self,
        pose,
        velocity: tuple[float, float, float],
        spin: tuple[float, float, float],
        ground: float,
        inp: FlightInput,
        gravity: float,
        dt: float,
        *,
        bounds: tuple[float, float, float, float] | None = None,
        rotation=None,
        apply_gravity: bool = False,
        damage_mask: int = 0,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """Advance flight control by ``dt`` and return ``(velocity, angular_velocity)``.

        Set ``apply_gravity=False`` (default) when feeding Bullet via
        ``CollisionWorld.set_flight_velocity`` because Bullet applies ``-gravity``
        during its own step. Set ``apply_gravity=True`` for standalone kinematics.
        """
        if dt <= 0.0:
            return tuple(velocity), tuple(spin)
        if inp.manual_roll is not None:
            self.state.manual_roll = inp.manual_roll
        if inp.hover is not None and self.spec.kind is VehicleKind.HELICOPTER:
            if inp.hover and not self.state.hover:
                self.state.hover_altitude = max(ground + self.spec.min_clearance, pose.position[1])
            elif not inp.hover:
                self.state.hover_altitude = None
            self.state.hover = inp.hover

        if self.spec.kind is VehicleKind.HELICOPTER:
            return self._step_helicopter(
                pose, velocity, spin, ground, inp, gravity, dt,
                bounds=bounds, rotation=rotation, apply_gravity=apply_gravity,
            )
        return self._step_airplane(
            pose, velocity, spin, ground, inp, gravity, dt,
            bounds=bounds, rotation=rotation, apply_gravity=apply_gravity,
            damage_mask=damage_mask,
        )

    def _update_throttle(self, inp: FlightInput, dt: float) -> float:
        if inp.engine_off:
            self.state.throttle = 0.
        elif inp.throttle_target is not None:
            target = _clamp(inp.throttle_target, 0.0, 1.0)
            self.state.throttle = _approach(self.state.throttle, target, self.spec.throttle_rate * 2.0, dt)
        elif abs(inp.throttle_delta) > _DEADZONE:
            self.state.throttle = _clamp(
                self.state.throttle + _clamp(inp.throttle_delta, -1.0, 1.0) * self.spec.throttle_rate * dt,
                0.0,
                1.0,
            )
        return self.state.throttle

    def _step_airplane(
        self, pose, velocity, spin, ground, inp, gravity, dt, *, bounds, rotation, apply_gravity,
        damage_mask: int = 0,
    ):
        spec = self.spec
        state = self.state
        right, up, forward = _basis(pose, rotation)
        vel = np.asarray(velocity, dtype=float)
        ang = np.asarray(spin, dtype=float)
        throttle = self._update_throttle(inp, dt)

        v_fwd = float(np.dot(vel, forward))
        v_up = float(np.dot(vel, up))
        v_side = float(np.dot(vel, right))
        airspeed = max(0.0, v_fwd)
        aoa = math.atan2(-v_up, max(airspeed, 4.0))
        state.airspeed = airspeed
        state.aoa = aoa

        stall_ref = max(spec.stall_speed, 1.0)
        low_speed_scale = min(1.0, (airspeed / stall_ref) ** 2)
        aoa_excess = max(0.0, abs(aoa) - 0.42)
        stall_scale = max(0.25, 1.0 - 2.2 * aoa_excess)
        state.stalling = airspeed < spec.stall_speed * 0.95 or abs(aoa) > 0.45

        # Control authority scales smoothly with airspeed (sluggish near stall).
        authority = _clamp((airspeed / max(spec.cruise_speed * 0.75, 1.0)), 0.25, 1.0)
        pitch_up, bank_right = _horizon_angles(right, up, forward)
        cur_p, cur_r, cur_y = _body_rates(ang, right, up, forward)

        # Compute axis commands according to control mode & WT keyboard override.
        assisted = spec.jet_assist and state.mode is ControlMode.MOUSE_AIM
        state.launch_remaining = max(0., state.launch_remaining - dt)
        # Airspace may extend beyond the physical mesh. Return to a real
        # runway area on idle before deploying the gear or handing off to
        # ground motion. The hard position limits always remain the airspace.
        idle = spec.jet_assist and throttle < JET_IDLE_THROTTLE and not state.launch_remaining
        approach = idle and assisted and inp.landing_bounds is not None
        return_to_map = False
        if approach:
            x0, z0, x1, z1 = inp.landing_bounds
            x, _, z = pose.position
            return_to_map = not (x0 + 24. <= x <= x1 - 24. and z0 + 24. <= z <= z1 - 24.)
        state.landing = idle and not return_to_map and not (damage_mask & 3)
        state.braking = inp.brake or (spec.jet_assist and throttle < .28 and airspeed > 34.)
        # Idle thrust alone doesn't guarantee enough runway. Finish a turn
        # already in progress, but never start one below gear extension height.
        if assisted and bounds and (not state.landing or pose.position[1] - ground > 12.
                                    or state.return_course is not None):
            course_bounds = inp.landing_bounds if approach else bounds
            self._jet_boundary(pose.position, forward, bank_right, airspeed, course_bounds, inp)
            if return_to_map:
                state.return_course = math.atan2((x0 + x1) * .5 - x, (z0 + z1) * .5 - z)
        else:
            state.return_course = None
        if assisted:
            pitch_cmd, roll_cmd, yaw_cmd = self._jet_commands(
                inp, pose.position[1], ground, forward, pitch_up, bank_right, airspeed, return_to_map,
            )
            inst_used = True
        else:
            pitch_cmd, roll_cmd, yaw_cmd, inst_used = self._airplane_commands(
                inp, right, up, forward, pitch_up, bank_right, airspeed, cur_p, cur_r,
            )
        state.surfaces = pitch_cmd, roll_cmd, yaw_cmd
        state.instructor_active = inst_used

        # Stall nose-drop tendency when below stall speed without full override.
        stall_pitch_drop = 0.0
        if airspeed < spec.stall_speed * 0.85 and pitch_up > -0.25:
            stall_pitch_drop = -0.55 * (1.0 - airspeed / max(spec.stall_speed * 0.85, 1.0))

        wings_lost = int(bool(damage_mask & 1)) + int(bool(damage_mask & 2))
        tails_lost = int(bool(damage_mask & 4)) + int(bool(damage_mask & 8))
        # A surviving aileron cannot cancel the moment of an entire
        # missing wing. The instructor can still slow the roll on one
        # side, but cannot hold a steady bank or fly level on a bare body.
        wing_side = int(bool(damage_mask & 2)) - int(bool(damage_mask & 1))
        tail_side = int(bool(damage_mask & 8)) - int(bool(damage_mask & 4))
        roll_asym = 1.82 * wing_side
        yaw_asym = .28 * tail_side + .22 * wing_side
        roll_auth = max(0., 1. - .58 * wings_lost)
        yaw_auth = max(0.20, 1.0 - 0.42 * tails_lost)

        target_p = pitch_cmd * spec.pitch_rate * authority + stall_pitch_drop
        if wings_lost:
            target_p = target_p * (1. - .36 * wings_lost) - .32 * wings_lost * authority
        target_r = roll_cmd * spec.roll_rate * authority * roll_auth + roll_asym * authority
        target_y = yaw_cmd * spec.yaw_rate * authority * yaw_auth + yaw_asym * authority

        next_p = _approach(cur_p, target_p, spec.angular_accel, dt)
        next_r = _approach(cur_r, target_r, spec.angular_accel * 1.2, dt)
        next_y = _approach(cur_y, target_y, spec.angular_accel, dt)
        next_ang = _world_angular(right, up, forward, next_p, next_r, next_y)

        # Fixed-wing aerodynamics: thrust, lift, parasitic + induced drag, keel damping.
        thrust = spec.max_thrust * throttle * (spec.wep_multiplier if inp.wep else 1.0)
        if assisted and idle and not inp.engine_off and not wings_lost:
            # A running engine at idle can sustain a turn just above stall.
            thrust = max(thrust, _clamp((1.22 * spec.stall_speed - airspeed) * 1.65, 0., 4.))
        q = min(2.2, (airspeed / max(spec.cruise_speed, 1.0)) ** 2)
        aoa_clamped = _clamp(aoa, -0.45, 0.45)
        lift_scale = 1. - .46 * wings_lost
        base_lift = gravity * min(1.0, (airspeed / max(spec.stall_speed * 1.12, 1.0)) ** 2) * lift_scale
        lift = (base_lift + spec.lift_factor * q * aoa_clamped * lift_scale) * stall_scale * low_speed_scale

        drag_f = spec.drag_forward * v_fwd * abs(v_fwd) + 0.85 * (aoa_clamped ** 2) * airspeed
        if state.braking:
            drag_f += .008 * v_fwd * abs(v_fwd)
        keel = spec.drag_lateral * v_side * (0.35 + 0.65 * min(1.5, airspeed / stall_ref))
        vert_damp = spec.drag_vertical * v_up * (0.3 + 0.7 * min(1.5, airspeed / stall_ref))

        # Normal damping models the intact airframe and otherwise acts
        # like an invisible parachute after both panels are gone.
        if wings_lost:
            vert_damp *= lift_scale
            keel *= 1. - .23 * wings_lost
        accel = (thrust - drag_f) * forward + (lift - vert_damp) * up - keel * right
        if assisted and not wings_lost:
            # Replace only the component of weight lost to banking. Without
            # this correction a level mouse turn gradually sinks into terrain.
            accel += _WORLD_UP * (base_lift * (1. - math.cos(bank_right)) * low_speed_scale)
        if apply_gravity:
            accel = accel - gravity * _WORLD_UP

        next_vel = vel + accel * dt
        if assisted and state.launch_remaining > 0. and not inp.engine_off:
            # Carry the catapult impulse through the first rotation off a slope.
            next_vel[1] = max(next_vel[1], min(15., 11. * state.launch_remaining))
        # Clamp absolute speed to avoid numerical runaway in steep dives.
        speed_mag = float(np.linalg.norm(next_vel))
        hard_cap = spec.max_speed * 1.35
        if speed_mag > hard_cap:
            next_vel = next_vel * (hard_cap / speed_mag)

        # A powered jet can skim or hit terrain. Only the idle approach
        # and the propeller instructor may soften the last metres.
        if (not spec.jet_assist or idle) and state.mode is not ControlMode.DIRECT and (
                pose.position[1] < ground + spec.min_clearance + 2.0 and next_vel[1] < -4.0):
            next_vel[1] = _approach(float(next_vel[1]), -1.5, 22.0, dt)

        if return_to_map and not wings_lost:
            # No landing surface outside the map. A clamped terrain sample
            # is a safe floor here, never a touchdown witness.
            next_vel[1] = max(next_vel[1], _clamp((ground + 14. - pose.position[1]) * .7, -6., 6.))
        if assisted and state.landing:
            # Flare vertically even if sideslip reduced longitudinal lift.
            agl = max(0., pose.position[1] - ground)
            next_vel[1] = max(next_vel[1], -1.05 - .47 * agl)
        next_vel = _apply_bounds(next_vel, pose.position, ground, spec, bounds, dt)
        return (float(next_vel[0]), float(next_vel[1]), float(next_vel[2])), (
            float(next_ang[0]), float(next_ang[1]), float(next_ang[2]),
        )

    def _jet_boundary(self, position, forward, bank, speed, bounds, inp):
        """Bank back before the hard map clamp can bleed off all airspeed."""
        x, _, z = position
        x0, z0, x1, z1 = bounds
        state = self.state
        # Allow a turn radius plus the time needed to roll in and shed sideslip.
        # A low-speed approach has reduced authority and needs a wider arc.
        reach = max(98., 2.75 * speed) if state.landing else max(58., 2. * speed)
        reach = min(reach, .38 * min(x1 - x0, z1 - z0))

        def safe(dx, dz):
            # At a corner the turn initially closes on one of the two edges.
            # Use a full radius on the closest approach even on a diagonal.
            t = reach / max(.1, abs(dx), abs(dz))
            return (x0 + 16. < x + dx*t < x1 - 16.
                    and z0 + 16. < z + dz*t < z1 - 16.)

        dx, dz = (x0+x1)*.5 - x, (z0+z1)*.5 - z
        distance = math.hypot(dx, dz)
        course = math.atan2(dx, dz)
        closing = forward[0]*dx + forward[2]*dz
        if state.return_course is not None:
            # Keep turning until clear. The pilot can take over sooner by
            # pointing into the playable area.
            aim = inp.aim_dir if not inp.free_look else None
            inward = (aim is not None and aim[0]*dx + aim[2]*dz > 0.
                      and safe(aim[0], aim[2]))
            if safe(forward[0], forward[2]) and (
                    distance < .15 * min(x1-x0, z1-z0) or inward):
                state.return_course = None
            elif closing > -.8 * distance:
                # The centre moves relative to us during the turn. Following
                # a stale bearing can trap the aircraft in a corner.
                state.return_course = course
            return
        if safe(forward[0], forward[2]):
            return
        # A head-on approach has two equally short turns. Resolve the tie
        # once, favouring the current bank, instead of alternating every tick.
        if closing < -.995 * distance:
            course -= math.copysign(.13, inp.roll or bank or 1.)
        state.return_course = course

    def _jet_commands(self, inp, height, ground, forward, pitch, bank, speed, return_to_map):
        """Track the camera in the horizon frame, then mix into body rates.

        A banked turn needs both elevator and rudder even at zero pitch error.
        Steering each body axis independently feeds yaw back into pitch.
        """
        spec, state = self.spec, self.state
        aim = None if inp.free_look or inp.aim_dir is None else _normalize(np.asarray(inp.aim_dir))
        heading_error = desired_pitch = 0.
        if aim is not None:
            heading_error = math.atan2(forward[2]*aim[0] - forward[0]*aim[2],
                                       forward[0]*aim[0] + forward[2]*aim[2])
            desired_pitch = math.asin(_clamp(float(aim[1]), -1., 1.))
            # The stock chase camera starts looking down at the parked jet.
            # Hold level until a deliberate vertical movement after liftoff.
            if state.launch_pitch is not None:
                if abs(desired_pitch - state.launch_pitch) < .024:
                    desired_pitch = 0.
                else:
                    state.launch_pitch = None
        # A/D command a bank, Q/E command a flat yaw. Free look levels the wings.
        yaw_rate = _clamp(heading_error * 1.95, -.97, .97)
        desired_bank = yaw_rate * 1.05
        if abs(inp.roll) > _DEADZONE:
            desired_bank = inp.roll * spec.max_bank
            yaw_rate = math.sin(bank) * 1.04
        if abs(inp.yaw) > _DEADZONE:
            yaw_rate = inp.yaw * .68
            if abs(inp.roll) <= _DEADZONE:
                desired_bank = 0.
        return_error = 0.
        if state.return_course is not None:
            return_error = math.remainder(state.return_course - math.atan2(forward[0], forward[2]), math.tau)
            yaw_rate = _clamp(return_error * 1.95, -.97, .97)
            desired_bank = yaw_rate * 1.05
            if return_to_map:
                desired_pitch = max(0., desired_pitch)
        if abs(inp.pitch) > _DEADZONE:
            desired_pitch = inp.pitch * spec.max_pitch
        if state.launch_remaining > 0.:
            # Don't interpret the takeoff key's release latency as a pull-up.
            climb = min(.34, .41 * state.launch_remaining)
            desired_pitch = max(climb, min(desired_pitch, .34))
        elif state.landing:
            # Power off gives a shallow glide, flaring just above the runway.
            clearance = max(0., height - ground)
            desired_pitch = -_clamp((1.1 + .46 * clearance) / max(speed, 15.), .035, .24)
            if state.return_course is not None:
                # Shallow the glide while still pointed out of the map.
                # Release this correction near the ground to avoid floating.
                outbound = _clamp((abs(return_error) - .8) * 1.25, 0., 1.)
                blend = _clamp(min((20. - clearance) / 8., (clearance - 5.) / 6.), 0., 1.)
                desired_pitch *= 1. - outbound * blend
            if inp.pitch > 0.:
                desired_pitch = .18
            # Level the wings before giving up the last bit of yaw authority.
            limit = (.93 if state.return_course is not None else .45) * _clamp((clearance - 2.) / 8., 0., 1.)
            bank_limit = min(.60, limit) * _clamp((clearance - 5.) / 12., 0., 1.)
            desired_bank = _clamp(desired_bank, -bank_limit, bank_limit)
            yaw_rate = _clamp(yaw_rate, -limit, limit)
        elif return_to_map:
            # Look ahead only on an idle return to the landing area. A
            # powered boundary turn controls heading, never dive angle.
            terrain = ground if inp.terrain_ahead is None else max(ground, inp.terrain_ahead)
            clearance = height - terrain
            lower = _clamp((14. - clearance) / max(30., speed * 1.45), -.72, .52)
            desired_pitch = max(desired_pitch, lower)
        desired_pitch = min(desired_pitch, (ground + spec.max_altitude - height) / 75.)
        desired_pitch = _clamp(desired_pitch, -spec.max_pitch, spec.max_pitch)
        pitch_rate = _clamp((desired_pitch - pitch) * 2.8, -1.05, 1.05)
        bank_rate = _clamp((desired_bank - bank) * 3.2, -spec.roll_rate, spec.roll_rate)
        c, s = math.cos(bank), math.sin(bank)
        turn = math.cos(pitch) * yaw_rate
        return (
            _clamp((pitch_rate*c + turn*s) / spec.pitch_rate, -1., 1.),
            _clamp((bank_rate - yaw_rate*math.sin(pitch)) / spec.roll_rate, -1., 1.),
            _clamp((turn*c - pitch_rate*s) / spec.yaw_rate, -1., 1.),
        )

    def _airplane_commands(
        self, inp, right, up, forward, pitch_up, bank_right, airspeed, cur_p, cur_r,
    ) -> tuple[float, float, float, bool]:
        spec = self.spec
        mode = self.state.mode
        man_p = _clamp(inp.pitch, -1.0, 1.0)
        man_r = _clamp(inp.roll, -1.0, 1.0)
        man_y = _clamp(inp.yaw, -1.0, 1.0)

        if mode is ControlMode.DIRECT:
            return man_p, man_r, man_y, False

        if mode is ControlMode.SIMPLIFIED:
            # Direct axis control with Instructor auto-level and smooth envelope clamp.
            p = man_p
            if abs(p) <= _DEADZONE:
                p = _clamp(-pitch_up * 0.6 - cur_p * 0.2, -0.4, 0.4)
            else:
                if p > 0.0 and pitch_up > spec.max_pitch - 0.25:
                    p = min(p, _clamp((spec.max_pitch - pitch_up) * 3.5 - cur_p * 0.45, -0.5, 1.0))
                elif p < 0.0 and pitch_up < -spec.max_pitch + 0.25:
                    p = max(p, _clamp((-spec.max_pitch - pitch_up) * 3.5 - cur_p * 0.45, -1.0, 0.5))
            if airspeed < spec.stall_speed * 1.1 and p > 0.0:
                p *= _clamp((airspeed - spec.stall_speed * 0.85) / max(spec.stall_speed * 0.25, 1.0), 0.0, 1.0)

            r = man_r
            if abs(r) <= _DEADZONE:
                r = _clamp(-bank_right * 1.2 - cur_r * 0.2, -0.7, 0.7)
            else:
                if r > 0.0 and bank_right > spec.max_bank - 0.30:
                    r = min(r, _clamp((spec.max_bank - bank_right) * 3.5 - cur_r * 0.45, -0.6, 1.0))
                elif r < 0.0 and bank_right < -spec.max_bank + 0.30:
                    r = max(r, _clamp((-spec.max_bank - bank_right) * 3.5 - cur_r * 0.45, -1.0, 0.6))

            # Auto-coordinated rudder during banked turns unless manual yaw pressed.
            y = man_y if abs(man_y) > _DEADZONE else _clamp(math.sin(bank_right) * 0.45, -0.5, 0.5)
            return p, r, y, True

        # ControlMode.MOUSE_AIM: Instructor tracks aim_dir; keyboard overrides each axis cleanly.
        inst_p = 0.0
        inst_r = 0.0
        inst_y = 0.0
        aim = None if inp.free_look or inp.aim_dir is None else _normalize(np.asarray(inp.aim_dir, dtype=float))
        if aim is not None:
            dx = float(np.dot(aim, right))
            dy = float(np.dot(aim, up))
            dz = float(np.dot(aim, forward))

            # Desired bank angle rolls the wing lift vector toward horizontal turn.
            ref_up = _WORLD_UP - float(np.dot(_WORLD_UP, forward)) * forward
            ref_norm = float(np.linalg.norm(ref_up))
            if ref_norm > 0.08:
                ref_up = ref_up / ref_norm
                ref_right = np.cross(ref_up, forward)
                horiz_turn = float(np.dot(aim, ref_right))
            else:
                horiz_turn = dx
            target_bank = _clamp(horiz_turn * 2.4, -spec.max_bank, spec.max_bank)
            inst_r = _clamp((target_bank - bank_right) * 2.2 - cur_r * 0.2, -1.0, 1.0)

            pitch_err = math.atan2(dy, max(dz, 0.15))
            inst_p = _clamp(pitch_err * 2.4 - cur_p * 0.18, -1.0, 1.0)
            if airspeed < spec.stall_speed * 1.15 and inst_p > 0.0:
                margin = _clamp((airspeed - spec.stall_speed * 0.9) / max(spec.stall_speed * 0.25, 1.0), 0.0, 1.0)
                inst_p *= margin

            yaw_err = math.atan2(dx, max(dz, 0.2))
            inst_y = _clamp(yaw_err * 1.4, -0.65, 0.65)
        else:
            # Free-look or no aim target: gently hold wings level if no manual input.
            inst_r = _clamp(-bank_right * 1.1 - cur_r * 0.2, -0.6, 0.6)
            inst_p = _clamp(-pitch_up * 0.5 - cur_p * 0.15, -0.35, 0.35)

        use_man_p = abs(man_p) > _DEADZONE
        use_man_r = abs(man_r) > _DEADZONE
        use_man_y = abs(man_y) > _DEADZONE
        p = man_p if use_man_p else inst_p
        r = man_r if use_man_r else inst_r
        y = man_y if use_man_y else inst_y
        return p, r, y, not (use_man_p and use_man_r and use_man_y)

    def _step_helicopter(
        self, pose, velocity, spin, ground, inp, gravity, dt, *, bounds, rotation, apply_gravity,
    ):
        spec = self.spec
        state = self.state
        right, up, forward = _basis(pose, rotation)
        vel = np.asarray(velocity, dtype=float)
        ang = np.asarray(spin, dtype=float)

        collective = self._update_throttle(inp, dt)
        state.airspeed = float(np.linalg.norm(vel))
        state.aoa = 0.0
        state.stalling = False

        pitch_up, bank_right = _horizon_angles(right, up, forward)
        cur_p, cur_r, cur_y = _body_rates(ang, right, up, forward)

        # Hover autopilot (WT 'H' key): hold altitude and cancel horizontal drift.
        if state.hover:
            if state.hover_altitude is None:
                state.hover_altitude = max(ground + spec.min_clearance, pose.position[1])
            if abs(inp.throttle_delta) > _DEADZONE:
                rate = 7.5 if inp.throttle_delta > 0.0 else 10.5
                state.hover_altitude = _clamp(
                    state.hover_altitude + _clamp(inp.throttle_delta, -1.0, 1.0) * rate * dt,
                    ground + spec.min_clearance,
                    ground + spec.max_altitude,
                )
            vy_goal = _clamp(2.0 * (state.hover_altitude - pose.position[1]), -10.5, 8.0)
            up_y = max(0.35, float(up[1]))
            rotor_accel = _clamp((gravity + 2.4 * (vy_goal - float(vel[1]))) / up_y, 0.15 * gravity, spec.max_thrust)
        else:
            extra_lift = (collective - 0.5) * 2.0 * (spec.max_thrust - gravity)
            wep_scale = spec.wep_multiplier if inp.wep else 1.0
            rotor_accel = _clamp(gravity + extra_lift * wep_scale, 0.15 * gravity, spec.max_thrust * wep_scale)

        agl = max(0.0, float(pose.position[1]) - float(ground))
        pitch_cmd, roll_cmd, yaw_cmd, inst_used = self._helicopter_commands(
            inp, right, up, forward, vel, pitch_up, bank_right, cur_p, cur_r, agl=agl,
        )
        state.instructor_active = inst_used

        next_p = _approach(cur_p, pitch_cmd * spec.pitch_rate, spec.angular_accel, dt)
        next_r = _approach(cur_r, roll_cmd * spec.roll_rate, spec.angular_accel * 1.15, dt)
        next_y = _approach(cur_y, yaw_cmd * spec.yaw_rate, spec.angular_accel, dt)
        next_ang = _world_angular(right, up, forward, next_p, next_r, next_y)

        # Rotor thrust vector + aerodynamic drag.
        horiz_vel = np.array((vel[0], 0.0, vel[2]), dtype=float)
        horiz_speed = float(np.linalg.norm(horiz_vel))
        drag_scale = spec.drag_lateral + (spec.max_thrust * 0.45 / max(spec.max_speed ** 2, 1.0)) * horiz_speed
        drag = drag_scale * horiz_vel + np.array((0.0, spec.drag_vertical * vel[1], 0.0), dtype=float)
        accel = rotor_accel * up - drag
        if apply_gravity:
            accel = accel - gravity * _WORLD_UP

        next_vel = vel + accel * dt
        horiz_next = math.hypot(float(next_vel[0]), float(next_vel[2]))
        cap = spec.max_speed * (spec.wep_multiplier if inp.wep else 1.0)
        if horiz_next > cap:
            ratio = cap / horiz_next
            next_vel[0] *= ratio
            next_vel[2] *= ratio

        floor_y = ground + spec.min_clearance
        if pose.position[1] < floor_y and next_vel[1] < 0.0 and collective >= 0.45:
            next_vel[1] = _approach(float(next_vel[1]), 0.0, 20.0, dt)
        elif agl < 3.0 and next_vel[1] < -2.5:
            # Soft ground-effect cushion so low approaches settle gently on the gear
            next_vel[1] = _approach(float(next_vel[1]), -2.0, 12.0, dt)

        next_vel = _apply_bounds(next_vel, pose.position, ground, spec, bounds, dt)
        return (float(next_vel[0]), float(next_vel[1]), float(next_vel[2])), (
            float(next_ang[0]), float(next_ang[1]), float(next_ang[2]),
        )

    def _helicopter_commands(
        self, inp, right, up, forward, vel, pitch_up, bank_right, cur_p, cur_r, *, agl: float = 100.0,
    ) -> tuple[float, float, float, bool]:
        spec = self.spec
        state = self.state
        mode = state.mode
        man_p = _clamp(inp.pitch, -1.0, 1.0)
        man_r = _clamp(inp.roll, -1.0, 1.0)
        man_y = _clamp(inp.yaw, -1.0, 1.0)

        if mode is ControlMode.DIRECT:
            return man_p, man_r, man_y, False

        # Compute flat heading basis for hover drift braking & yaw tracking.
        fwd_h = _normalize(np.array((forward[0], 0.0, forward[2]), dtype=float))
        if fwd_h is None:
            fwd_h = np.array((0.0, 0.0, 1.0), dtype=float)
        right_h = np.array((fwd_h[2], 0.0, -fwd_h[0]), dtype=float)

        if state.hover:
            # Hover autopilot tilts opposite to horizontal velocity to hold position.
            v_fwd_h = float(np.dot(vel, fwd_h))
            v_right_h = float(np.dot(vel, right_h))
            target_pitch = _clamp(v_fwd_h * 0.06, -0.30, 0.30)
            target_bank = _clamp(-v_right_h * 0.06, -0.30, 0.30)
            inst_p = _clamp((target_pitch - pitch_up) * 2.4 - cur_p * 0.25, -1.0, 1.0)
            inst_r = _clamp((target_bank - bank_right) * 2.4 - cur_r * 0.25, -1.0, 1.0)
        else:
            target_pitch = 0.0
            target_bank = 0.0
            if mode is ControlMode.MOUSE_AIM and not inp.free_look and inp.aim_dir is not None:
                aim = _normalize(np.asarray(inp.aim_dir, dtype=float))
                if aim is not None:
                    # Slight nose pitch toward aim elevation when flying forward.
                    target_pitch = _clamp(math.asin(_clamp(float(aim[1]), -0.95, 0.95)) * 0.45,
                                          -spec.max_pitch, spec.max_pitch)
                    if not state.manual_roll:
                        turn_err = float(np.dot(aim, right_h))
                        speed_blend = min(1.0, math.hypot(float(vel[0]), float(vel[2])) / 12.0)
                        target_bank = _clamp(turn_err * 0.85 * speed_blend, -spec.max_bank, spec.max_bank)
            inst_p = _clamp((target_pitch - pitch_up) * 2.2 - cur_p * 0.22, -1.0, 1.0)
            inst_r = (0.0 if state.manual_roll else
                      _clamp((target_bank - bank_right) * 2.2 - cur_r * 0.22, -1.0, 1.0))

        # Yaw: in MOUSE_AIM track horizontal aim vector; in SIMPLIFIED follow bank/manual pedals.
        inst_y = 0.0
        if mode is ControlMode.MOUSE_AIM and not inp.free_look and inp.aim_dir is not None:
            aim_h = _normalize(np.array((inp.aim_dir[0], 0.0, inp.aim_dir[2]), dtype=float))
            if aim_h is not None:
                yaw_err = math.atan2(float(np.dot(aim_h, right_h)), float(np.dot(aim_h, fwd_h)))
                inst_y = _clamp(yaw_err * 1.8, -1.0, 1.0)
        elif mode is ControlMode.SIMPLIFIED:
            inst_y = _clamp(math.sin(bank_right) * 0.65, -0.7, 0.7)

        use_man_p = abs(man_p) > _DEADZONE
        use_man_r = abs(man_r) > _DEADZONE
        use_man_y = abs(man_y) > _DEADZONE

        p = man_p if use_man_p else inst_p
        r = man_r if use_man_r else inst_r
        y = man_y if use_man_y else inst_y

        # Enforce smooth tilt envelope + ground-proximity auto-level instructor so low flight never scrapes nose/tail.
        ground_leveling = False
        if mode in (ControlMode.MOUSE_AIM, ControlMode.SIMPLIFIED):
            prox = _clamp((agl - 1.2) / 8.8, 0.0, 1.0)
            eff_max_pitch = 0.06 + (spec.max_pitch - 0.06) * prox
            eff_max_bank = 0.08 + (spec.max_bank - 0.08) * prox
            p_margin = min(0.20, eff_max_pitch * 0.5)
            r_margin = min(0.25, eff_max_bank * 0.5)
            if pitch_up > eff_max_pitch:
                p = min(p, _clamp((eff_max_pitch - pitch_up) * 4.5 - cur_p * 0.55, -1.0, 0.0))
                ground_leveling = True
            elif p > 0.0 and pitch_up > eff_max_pitch - p_margin:
                p = min(p, _clamp((eff_max_pitch - pitch_up) * 3.5 - cur_p * 0.45, -0.5, 1.0))
            if pitch_up < -eff_max_pitch:
                p = max(p, _clamp((-eff_max_pitch - pitch_up) * 4.5 - cur_p * 0.55, 0.0, 1.0))
                ground_leveling = True
            elif p < 0.0 and pitch_up < -eff_max_pitch + p_margin:
                p = max(p, _clamp((-eff_max_pitch - pitch_up) * 3.5 - cur_p * 0.45, -1.0, 0.5))
            if bank_right > eff_max_bank:
                r = min(r, _clamp((eff_max_bank - bank_right) * 4.5 - cur_r * 0.55, -1.0, 0.0))
                ground_leveling = True
            elif r > 0.0 and bank_right > eff_max_bank - r_margin:
                r = min(r, _clamp((eff_max_bank - bank_right) * 3.5 - cur_r * 0.45, -0.5, 1.0))
            if bank_right < -eff_max_bank:
                r = max(r, _clamp((-eff_max_bank - bank_right) * 4.5 - cur_r * 0.55, 0.0, 1.0))
                ground_leveling = True
            elif r < 0.0 and bank_right < -eff_max_bank + r_margin:
                r = max(r, _clamp((-eff_max_bank - bank_right) * 3.5 - cur_r * 0.45, -1.0, 0.5))

        return p, r, y, ground_leveling or not (use_man_p and use_man_r and use_man_y)
