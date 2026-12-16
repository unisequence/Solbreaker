"""Tank Football mode rules, 3D ball physics, projectile kicks, scoring and kickoff reset."""
from dataclasses import dataclass, replace
import math

from .aiming import wrap
from .football_map import (
    BALL_MODEL,
    BALL_RADIUS,
    CORNER_CUT,
    FIELD_HALF_X,
    FIELD_HALF_Z,
    GOAL_DEPTH,
    GOAL_HALF_W,
    GOAL_HEIGHT,
    GOAL_VFX_MODEL,
    HIT_VFX_MODEL,
    MAP_ID,
    RAMP_RADIUS,
    WALL_HEIGHT,
)
from .sense_leakage.media import Keyframe, Visual

GRAVITY = 16.5
GRASS_BOUNCE = 0.72
WALL_BOUNCE = 0.80
RAMP_BOUNCE = 0.76
ROLL_DRAG = 0.34
AIR_DRAG = 0.055
MAX_BALL_SPEED = 62.0
TANK_COLLIDE_R = 2.9
TANK_COLLIDE_H = 3.4
SHOT_HIT_R = BALL_RADIUS + 1.8
SHOT_IMPULSE = 34.0
SHOT_LIFT = 6.8
SHOT_MAX_DIST = 340.0
DASH_COOLDOWN = 2.5
DASH_GROUND_SPEED = 20.0
DASH_AIR_SPEED = 18.0
DASH_STRIKE_DIST = 14.0
DASH_STRIKE_IMPULSE = 32.0
DASH_STRIKE_LIFT = 7.5
GOAL_RESET_SEC = 3.0
BALL_SYNC_SEC = 0.050  # 20 Hz continuous keyframes smoothly interpolated on client


@dataclass
class BallState:
    x: float = 0.0
    y: float = BALL_RADIUS
    z: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    vz: float = 0.0
    rx: float = 0.0
    ry: float = 0.0
    rz: float = 0.0

    def reset(self):
        self.x, self.y, self.z = 0.0, BALL_RADIUS, 0.0
        self.vx = self.vy = self.vz = 0.0
        self.rx = self.ry = self.rz = 0.0

    def speed(self):
        return math.sqrt(self.vx * self.vx + self.vy * self.vy + self.vz * self.vz)

    def clamp_speed(self):
        s = self.speed()
        if s > MAX_BALL_SPEED:
            k = MAX_BALL_SPEED / s
            self.vx *= k
            self.vy *= k
            self.vz *= k


def _reflect_plane(ball, nx, ny, nz, pen, bounce=WALL_BOUNCE):
    ball.x += nx * pen
    ball.y += ny * pen
    ball.z += nz * pen
    vn = ball.vx * nx + ball.vy * ny + ball.vz * nz
    if vn < 0.0:
        ball.vx -= (1.0 + bounce) * vn * nx
        ball.vy -= (1.0 + bounce) * vn * ny
        ball.vz -= (1.0 + bounce) * vn * nz


def _collide_curved_wall(ball, dist_from_wall, nx, nz, *, bounce=WALL_BOUNCE):
    """Resolve collision against a vertical wall with a RAMP_RADIUS curved quarter-pipe base.

    dist_from_wall is positive inside the pitch and 0 at the vertical wall plane;
    (nx, nz) is the horizontal unit normal pointing INWARD toward the pitch center.
    """
    r_arc = RAMP_RADIUS
    # Inside the quarter-pipe zone (below r_arc height and within r_arc of the vertical wall)
    if dist_from_wall < r_arc and ball.y < r_arc:
        # Arc center sits at (dist_from_wall = r_arc, y = r_arc).
        # Distance from arc center outward toward the curved concrete surface:
        d_out = r_arc - dist_from_wall
        d_down = r_arc - ball.y
        radial = math.hypot(d_out, d_down)
        max_radial = max(0.25, r_arc - BALL_RADIUS)
        if radial > max_radial and radial > 1e-5:
            # Inward normal points back toward the quarter-pipe arc center
            inv = 1.0 / radial
            rn_h = d_out * inv  # horizontal inward component
            rn_y = d_down * inv  # vertical upward component
            pen = radial - max_radial
            # Gently steer rolling ball up the curve without artificial bouncing when moving tangentially
            vn = (ball.vx * nx + ball.vz * nz) * rn_h + ball.vy * rn_y
            effective_bounce = RAMP_BOUNCE if vn < -3.0 else 0.12
            _reflect_plane(ball, nx * rn_h, rn_y, nz * rn_h, pen, effective_bounce)
            return
    # Above the curved ramp (or if ball still penetrates the vertical wall plane)
    if dist_from_wall < BALL_RADIUS:
        _reflect_plane(ball, nx, 0.0, nz, BALL_RADIUS - dist_from_wall, bounce)


def step_ball(ball, dt, vehicles, velocities=None):
    """Advance 3D soccer ball physics by dt and resolve pitch, curved-ramp, goal and tank collisions."""
    if dt <= 0.0:
        return
    ball.vy -= GRAVITY * dt
    on_ground = ball.y <= BALL_RADIUS + 0.14 and abs(ball.vy) < 1.5
    drag = math.exp(-(ROLL_DRAG if on_ground else AIR_DRAG) * dt)
    ball.vx *= drag
    ball.vz *= drag
    if not on_ground:
        ball.vy *= math.exp(-AIR_DRAG * dt)

    ball.x += ball.vx * dt
    ball.y += ball.vy * dt
    ball.z += ball.vz * dt

    # Keep rolling angles continuous in physics; wrap cleanly only at keyframe base!
    ball.rx += (ball.vz * dt) / BALL_RADIUS
    ball.rz -= (ball.vx * dt) / BALL_RADIUS

    # 1) Ground bounce
    if ball.y < BALL_RADIUS:
        pen = BALL_RADIUS - ball.y
        if ball.vy < -1.8:
            _reflect_plane(ball, 0.0, 1.0, 0.0, pen, GRASS_BOUNCE)
        else:
            ball.y = BALL_RADIUS
            if ball.vy < 0.0:
                ball.vy = 0.0

    # 2) Ceiling cap
    max_y = WALL_HEIGHT + 28.0
    if ball.y > max_y:
        _reflect_plane(ball, 0.0, -1.0, 0.0, ball.y - max_y, 0.45)

    # 3) Side walls + curved quarter-pipe ramps (X = +-FIELD_HALF_X)
    if ball.x > FIELD_HALF_X - RAMP_RADIUS:
        _collide_curved_wall(ball, FIELD_HALF_X - ball.x, -1.0, 0.0)
    elif ball.x < -FIELD_HALF_X + RAMP_RADIUS:
        _collide_curved_wall(ball, ball.x + FIELD_HALF_X, 1.0, 0.0)

    # 4) Four 45-degree corner bevels + curved ramps
    inv_sqrt2 = 1.0 / math.sqrt(2.0)
    bevel_plane = FIELD_HALF_X + FIELD_HALF_Z - CORNER_CUT
    dist_bevel = (bevel_plane - (abs(ball.x) + abs(ball.z))) * inv_sqrt2
    if dist_bevel < RAMP_RADIUS:
        nx = -inv_sqrt2 if ball.x >= 0.0 else inv_sqrt2
        nz = -inv_sqrt2 if ball.z >= 0.0 else inv_sqrt2
        _collide_curved_wall(ball, dist_bevel, nx, nz)

    # 5) End walls + curved ramps & goal mouths (Z = +-FIELD_HALF_Z)
    in_goal_x = abs(ball.x) < (GOAL_HALF_W - BALL_RADIUS * 0.25)
    in_goal_y = ball.y < (GOAL_HEIGHT - BALL_RADIUS * 0.25)
    if not (in_goal_x and in_goal_y):
        if ball.z > FIELD_HALF_Z - RAMP_RADIUS:
            _collide_curved_wall(ball, FIELD_HALF_Z - ball.z, 0.0, -1.0)
        elif ball.z < -FIELD_HALF_Z + RAMP_RADIUS:
            _collide_curved_wall(ball, ball.z + FIELD_HALF_Z, 0.0, 1.0)
    else:
        max_z = FIELD_HALF_Z + GOAL_DEPTH - BALL_RADIUS
        if ball.z > max_z:
            _reflect_plane(ball, 0.0, 0.0, -1.0, ball.z - max_z, 0.30)
        elif ball.z < -max_z:
            _reflect_plane(ball, 0.0, 0.0, 1.0, -max_z - ball.z, 0.30)
        if abs(ball.z) > FIELD_HALF_Z:
            if ball.x > GOAL_HALF_W - BALL_RADIUS:
                _reflect_plane(ball, -1.0, 0.0, 0.0, ball.x - (GOAL_HALF_W - BALL_RADIUS), 0.35)
            elif ball.x < -GOAL_HALF_W + BALL_RADIUS:
                _reflect_plane(ball, 1.0, 0.0, 0.0, (-GOAL_HALF_W + BALL_RADIUS) - ball.x, 0.35)
            if ball.y > GOAL_HEIGHT - BALL_RADIUS:
                _reflect_plane(ball, 0.0, -1.0, 0.0, ball.y - (GOAL_HEIGHT - BALL_RADIUS), 0.35)

    # 6) Smooth tank body collisions: controlled dribbling at low speed, punchy ram at high speed
    min_dist = BALL_RADIUS + TANK_COLLIDE_R
    kicked_hard = False
    for v in vehicles:
        if not v.alive:
            continue
        tx, ty, tz = v.pose.position
        if ball.y - BALL_RADIUS > ty + TANK_COLLIDE_H:
            continue
        dx = ball.x - tx
        dz = ball.z - tz
        dist = math.hypot(dx, dz)
        if dist < min_dist:
            if dist < 1e-4:
                nx, nz = math.sin(v.pose.yaw), math.cos(v.pose.yaw)
            else:
                nx, nz = dx / dist, dz / dist
            pen = min_dist - dist
            ball.x += nx * pen
            ball.z += nz * pen
            if velocities and v.entity_id in velocities:
                tvx, tvz = velocities[v.entity_id]
                spd = math.hypot(tvx, tvz)
            else:
                spd = getattr(v, 'speed', 0.0) or 0.0
                tvx = math.sin(v.pose.yaw) * spd
                tvz = math.cos(v.pose.yaw) * spd
            rvx = ball.vx - tvx
            rvz = ball.vz - tvz
            vn = rvx * nx + rvz * nz
            if vn < 0.0:
                # Realistic elastic collision + proportional dribble carry (never explodes when stationary!)
                restitution = 0.65
                impulse = -(1.0 + restitution) * vn
                carry = min(4.0, spd * 0.22)
                ball.vx += nx * (impulse + carry)
                ball.vz += nz * (impulse + carry)
                # Natural upward pop only on genuinely fast ram hits
                if spd > 7.5 and -vn > 4.5 and ball.y <= BALL_RADIUS + 1.2:
                    ball.vy = max(ball.vy, min(10.5, 2.0 + (-vn) * 0.38))
                    if -vn > 11.0:
                        kicked_hard = True

    ball.clamp_speed()
    return kicked_hard


def _segment_hits_sphere(ax, ay, az, bx, by, bz, cx, cy, cz, radius):
    """Return True if segment A->B intersects sphere (C, radius)."""
    abx, aby, abz = bx - ax, by - ay, bz - az
    ab2 = abx * abx + aby * aby + abz * abz
    if ab2 < 1e-8:
        return (ax - cx) ** 2 + (ay - cy) ** 2 + (az - cz) ** 2 <= radius * radius
    t = ((cx - ax) * abx + (cy - ay) * aby + (cz - az) * abz) / ab2
    t = max(0.0, min(1.0, t))
    px, py, pz = ax + abx * t, ay + aby * t, az + abz * t
    return (px - cx) ** 2 + (py - cy) ** 2 + (pz - cz) ** 2 <= radius * radius


def _apply_shell_impulse(ball, dx, dy, dz, dist=20.0):
    falloff = max(0.62, 1.0 - dist / (SHOT_MAX_DIST * 1.6))
    ball.vx += dx * SHOT_IMPULSE * falloff
    ball.vz += dz * SHOT_IMPULSE * falloff
    ball.vy = max(ball.vy, 0.0) + max(3.0, dy * SHOT_IMPULSE * falloff + SHOT_LIFT * falloff)
    ball.clamp_speed()


def _kick_along_ray(ball, ox, oy, oz, dx, dy, dz):
    """Kick ball if ray (o, d) passes within SHOT_HIT_R of ball center. Returns travel dist or None."""
    rx, ry, rz = ball.x - ox, ball.y - oy, ball.z - oz
    proj = rx * dx + ry * dy + rz * dz
    if proj < 0.5 or proj > SHOT_MAX_DIST:
        return None
    px, py, pz = ox + dx * proj, oy + dy * proj, oz + dz * proj
    miss = math.sqrt((ball.x - px) ** 2 + (ball.y - py) ** 2 + (ball.z - pz) ** 2)
    if miss > SHOT_HIT_R:
        return None
    _apply_shell_impulse(ball, dx, dy, dz, proj)
    return proj


def apply_shot_kick(ball, vehicle):
    """Kick the ball using a vehicle's gun aim ray (used in tests and fallback)."""
    tx, ty, tz = vehicle.pose.position
    yaw = vehicle.pose.yaw + vehicle.gun.yaw
    pitch = getattr(vehicle.gun, 'pitch', 0.0) or 0.0
    cp = math.cos(pitch)
    return _kick_along_ray(ball, tx, ty + 1.85, tz, math.sin(yaw) * cp, math.sin(pitch), math.cos(yaw) * cp) is not None


def check_goal(ball):
    """Return scoring team (1 or 2) if the ball crossed into a goal, else 0."""
    if abs(ball.x) > GOAL_HALF_W or ball.y > GOAL_HEIGHT:
        return 0
    if ball.z > FIELD_HALF_Z + BALL_RADIUS * 0.4:
        return 1
    if ball.z < -(FIELD_HALF_Z + BALL_RADIUS * 0.4):
        return 2
    return 0


class FootballRules:
    """Arena mode rules implementing Tank Football."""

    JUMP_COOLDOWN = 3.0

    def __init__(self, arena):
        self.arena = arena
        self.ball = BallState()
        self.score = {1: 0, 2: 0}
        self.ball_handle = None
        self.last_sync = -1.0
        self.reset_at = None
        self.hit_projectiles = set()
        self.seen_projectiles = self.hit_projectiles
        self.proj_prev_pos = {}
        self.prev_positions = {}
        self.dash_ready_at = {}
        self.announced = False
        self.last_hit_vfx = -1.0

    def _strike_direction(self, vehicle):
        x, y, z = vehicle.pose.position
        dx, dz = self.ball.x - x, self.ball.z - z
        dist = math.hypot(dx, dz)
        if dist >= DASH_STRIKE_DIST or abs(self.ball.y - (y + 2.0)) >= BALL_RADIUS + 4.5:
            return None
        fx, fz = math.sin(vehicle.pose.yaw), math.cos(vehicle.pose.yaw)
        nx, nz = (dx / dist, dz / dist) if dist > 1e-4 else (fx, fz)
        return (nx, nz) if nx * fx + nz * fz > 0.35 else None

    def dash(self, arena, vehicle, now):
        """War Thunder-style forward Dash on Fire (LMB): boosts hull forward & blasts nearby ball."""
        if not arena.started or arena.finished_at or not vehicle.alive or self.reset_at is not None:
            return False
        eid = vehicle.entity_id
        if now < self.dash_ready_at.get(eid, 0.0):
            return False
        self.dash_ready_at[eid] = now + DASH_COOLDOWN
        fx = math.sin(vehicle.pose.yaw)
        fz = math.cos(vehicle.pose.yaw)
        if arena.world is not None:
            if not arena.world.add_ground_velocity(eid, fx * DASH_GROUND_SPEED, fz * DASH_GROUND_SPEED):
                arena.world.add_airborne_velocity(eid, (fx * DASH_AIR_SPEED, 2.5, fz * DASH_AIR_SPEED))
        else:
            vehicle.speed = max(vehicle.speed, DASH_GROUND_SPEED)

        # Spawn thruster shock ring behind the tank for immediate visual punch
        tx, ty, tz = vehicle.pose.position
        if arena.sense_media is not None:
            thruster = Visual(
                HIT_VFX_MODEL,
                (
                    Keyframe(at_ms=0, position=(tx - fx * 3.0, ty + 1.2, tz - fz * 3.0),
                             scale=(0.35, 0.35, 0.35), opacity=0.85),
                    Keyframe(at_ms=220, position=(tx - fx * 5.0, ty + 1.4, tz - fz * 5.0),
                             scale=(1.5, 1.5, 1.5), opacity=0.0),
                ),
            )
            arena.sense_media.cue(arena, visual=thruster, duration_ms=240, now=now)

        # Close-range WT dash-strike on the ball in front of the hull
        b = self.ball
        direction = self._strike_direction(vehicle)
        if direction is not None:
            nx, nz = direction
            b.vx += nx * DASH_STRIKE_IMPULSE
            b.vz += nz * DASH_STRIKE_IMPULSE
            b.vy = max(b.vy, 0.0) + DASH_STRIKE_LIFT
            b.clamp_speed()
            self._spawn_hit_vfx(arena, now)
            self._sync_ball(arena, now, force=True)
        return True

    def step_bots(self, arena, now):
        """Drive football bots (attackers + 1 goalkeeper per team) without shooting tanks."""
        bots = getattr(arena, 'training_bots', None)
        if not bots:
            return {}
        b = self.ball
        # Pick 1 goalkeeper per team (lowest entity_id bot on that team if team has >= 2 vehicles)
        team_counts = {1: 0, 2: 0}
        team_bots = {1: [], 2: []}
        for v in arena.vehicles.values():
            if v.alive and v.team in team_counts and v.entity_id not in arena.practice_slots:
                team_counts[v.team] += 1
                if v.entity_id in bots:
                    team_bots[v.team].append(v.entity_id)
        goalies = set()
        for team in (1, 2):
            if team_counts[team] >= 2 and team_bots[team]:
                goalies.add(min(team_bots[team]))

        for eid in bots:
            bot = arena.vehicles.get(eid)
            if bot is None or not bot.alive or self.reset_at is not None:
                if bot is not None:
                    bot.flags = 0
                continue
            bx, _, bz = bot.pose.position
            attack_sign = 1.0 if bot.team == 1 else -1.0
            enemy_goal_z = attack_sign * FIELD_HALF_Z
            own_goal_z = -attack_sign * FIELD_HALF_Z

            if eid in goalies and abs(b.z - own_goal_z) > 78.0:
                # Hold goal box and track ball laterally
                target_x = max(-GOAL_HALF_W * 0.85, min(GOAL_HALF_W * 0.85, b.x * 0.65))
                target_z = own_goal_z + attack_sign * 22.0
            else:
                # Compute attack vector from ball to enemy goal and approach behind the ball
                gx, gz = -b.x, enemy_goal_z - b.z
                glen = math.hypot(gx, gz)
                gx, gz = (gx / glen, gz / glen) if glen > 1e-4 else (0.0, attack_sign)
                dist_ball = math.hypot(b.x - bx, b.z - bz)
                # Check if bot is already behind the ball relative to enemy goal
                to_ball_dot = ((b.x - bx) * gx + (b.z - bz) * gz) / max(dist_ball, 1e-4)
                if dist_ball < 26.0 and to_ball_dot > 0.55:
                    target_x, target_z = b.x, b.z
                    # Don't spend the dash on the approach or while reversing.
                    if to_ball_dot > 0.72 and self._strike_direction(bot) is not None:
                        self.dash(arena, bot, now)
                else:
                    # Swing behind the ball so bots don't accidentally score own goals
                    offset = 10.0 if to_ball_dot < 0.2 else 6.0
                    target_x = max(-FIELD_HALF_X + 10.0, min(FIELD_HALF_X - 10.0, b.x - gx * offset))
                    target_z = max(-FIELD_HALF_Z + 10.0, min(FIELD_HALF_Z - 10.0, b.z - gz * offset))

            dx, dz = target_x - bx, target_z - bz
            dist = math.hypot(dx, dz)
            desired_yaw = math.atan2(dx, dz)
            err = wrap(desired_yaw - bot.pose.yaw)
            flags = 0
            if dist > 4.0:
                if abs(err) > 2.2 and dist < 18.0:
                    flags |= 2  # Reverse briefly if target is right behind
                    err = wrap(err + math.pi)
                else:
                    flags |= 1  # Forward
                if err > 0.14:
                    flags |= 8  # Turn right
                elif err < -0.14:
                    flags |= 4  # Turn left
            bot.flags = flags
            bot.last_input = now
        return {}

    def on_spawn(self, arena, vehicle, *, now=0.0):
        vehicle.health = vehicle.max_health
        self.prev_positions[vehicle.entity_id] = (vehicle.pose.position[0], vehicle.pose.position[2])

    def on_damage(self, arena, target, amount, source, now, *, shell_hit=True):
        if target.alive:
            target.health = target.max_health

    def _spawn_hit_vfx(self, arena, now):
        if arena.sense_media is None or (now - self.last_hit_vfx) < 0.16:
            return
        self.last_hit_vfx = now
        b = self.ball
        vfx = Visual(
            HIT_VFX_MODEL,
            (
                Keyframe(at_ms=0, position=(b.x, b.y, b.z), scale=(0.45, 0.45, 0.45), opacity=0.92),
                Keyframe(at_ms=240, position=(b.x, b.y + 0.4, b.z), scale=(2.2, 2.2, 2.2), opacity=0.0),
            ),
        )
        arena.sense_media.cue(arena, visual=vfx, duration_ms=260, now=now)

    def _sync_ball(self, arena, now, *, force=False):
        if arena.sense_media is None:
            return
        if not force and (now - self.last_sync) < BALL_SYNC_SEC:
            return
        self.last_sync = now
        b = self.ball
        dt = BALL_SYNC_SEC
        # Wrap base rotation cleanly into (-pi, pi), then extrapolate r1 WITHOUT wrapping so
        # client interpolation NEVER whips backwards by 360 degrees across the +/-pi seam!
        b.rx = wrap(b.rx)
        b.rz = wrap(b.rz)
        r0 = (b.rx, b.ry, b.rz)
        r1 = (
            b.rx + (b.vz * dt) / BALL_RADIUS,
            b.ry,
            b.rz - (b.vx * dt) / BALL_RADIUS,
        )
        p0 = (b.x, b.y, b.z)
        p1 = (
            max(-FIELD_HALF_X + BALL_RADIUS, min(FIELD_HALF_X - BALL_RADIUS, b.x + b.vx * dt)),
            max(BALL_RADIUS, b.y + b.vy * dt - 0.5 * GRAVITY * dt * dt),
            max(-(FIELD_HALF_Z + GOAL_DEPTH - BALL_RADIUS),
                min(FIELD_HALF_Z + GOAL_DEPTH - BALL_RADIUS, b.z + b.vz * dt)),
        )
        ms = max(20, int(round(dt * 1000)))
        visual = Visual(
            BALL_MODEL,
            (
                Keyframe(at_ms=0, position=p0, rotation=r0),
                Keyframe(at_ms=ms, position=p1, rotation=r1),
            ),
        )
        if self.ball_handle is None or not arena.sense_media.update_visual(arena, self.ball_handle, visual, now=now):
            self.ball_handle = arena.sense_media.cue(arena, visual=visual, duration_ms=0, now=now)

    def _reset_kickoff(self, arena, now):
        self.ball.reset()
        self.reset_at = None
        for entity, (team, slot) in arena.spawn_slots.items():
            v = arena.vehicles[entity]
            if not v.alive or entity in arena.practice_slots:
                continue
            v.health = v.max_health
            sx, sz = arena.map_spec.spawn(team, slot)
            yaw = arena.map_spec.yaw(team, slot)
            pose = replace(v.pose, position=(sx, 0.0, sz), yaw=yaw, pitch=0.0, roll=0.0)
            v.pose = pose
            v.speed = 0.0
            self.prev_positions[entity] = (sx, sz)
            if arena.world is not None:
                arena.world.relocate_training_body(entity, pose)
            arena.emit('orientation_rebased', v.entity_id, position=pose.position, yaw=yaw, pitch=0.0, roll=0.0)
        self._sync_ball(arena, now, force=True)

    def _celebrate_goal(self, arena, scorer, now):
        self.score[scorer] += 1
        arena.emit('football_goal', team=scorer, score=tuple(self.score.values()),
                   position=(self.ball.x, self.ball.y, self.ball.z))
        self.reset_at = now + GOAL_RESET_SEC
        gz = FIELD_HALF_Z + 2.5 if scorer == 1 else -(FIELD_HALF_Z + 2.5)
        if arena.sense_media is not None:
            vfx = Visual(
                GOAL_VFX_MODEL,
                (
                    Keyframe(at_ms=0, position=(self.ball.x, 4.5, gz), scale=(0.4, 0.4, 0.4), opacity=1.0),
                    Keyframe(at_ms=900, position=(self.ball.x, 7.5, gz), scale=(4.2, 4.2, 4.2), opacity=0.0),
                ),
            )
            arena.sense_media.cue(arena, visual=vfx, duration_ms=950, now=now)

    def on_step(self, arena, dt, now):
        if not arena.started or arena.finished_at:
            return
        if not self.announced:
            self.announced = True
            self._sync_ball(arena, now, force=True)

        vehicles = tuple(arena.vehicles.values())
        velocities = {}
        inv_dt = 1.0 / max(dt, 1e-4)
        for v in vehicles:
            if v.alive:
                if v.health < v.max_health:
                    v.health = v.max_health
                # Auto-repair tracks so curved-ramp jumps & flips never immobilize a tank
                for track in getattr(v, 'tracks', {}).values():
                    if getattr(track, 'broken', False):
                        track.repair(now)
            px, _, pz = v.pose.position
            prev = self.prev_positions.get(v.entity_id)
            if prev is not None:
                velocities[v.entity_id] = ((px - prev[0]) * inv_dt, (pz - prev[1]) * inv_dt)
            self.prev_positions[v.entity_id] = (px, pz)

        # Real projectile travel-segment hit detection (kicks ball when shell actually arrives!)
        projs = getattr(arena, 'projectiles', None) or {}
        live_ids = set(projs.keys())
        self.hit_projectiles.intersection_update(live_ids)
        for dead in tuple(self.proj_prev_pos.keys() - live_ids):
            self.proj_prev_pos.pop(dead, None)

        if self.reset_at is not None:
            self.hit_projectiles.update(live_ids)
        else:
            b = self.ball
            for sid, proj in tuple(projs.items()):
                curr = proj.position
                prev = self.proj_prev_pos.get(sid)
                self.proj_prev_pos[sid] = curr
                if sid in self.hit_projectiles:
                    continue
                vx, vy, vz = proj.velocity
                speed = math.sqrt(vx * vx + vy * vy + vz * vz)
                if speed <= 1.0:
                    continue
                # On the first tick of a close-range shot, step backward by one dt so point-blank hits never tunnel
                if prev is None:
                    prev = (curr[0] - vx * dt, curr[1] - vy * dt, curr[2] - vz * dt)
                if _segment_hits_sphere(prev[0], prev[1], prev[2], curr[0], curr[1], curr[2],
                                        b.x, b.y, b.z, SHOT_HIT_R):
                    self.hit_projectiles.add(sid)
                    _apply_shell_impulse(b, vx / speed, vy / speed, vz / speed,
                                         math.dist(prev, (b.x, b.y, b.z)))
                    self._spawn_hit_vfx(arena, now)
                    self._sync_ball(arena, now, force=True)

        # Sub-step ball physics for crisp curved-ramp & wall bounces
        sub = 2
        sub_dt = dt / sub
        hard_ram = False
        for _ in range(sub):
            if step_ball(self.ball, sub_dt, vehicles, velocities):
                hard_ram = True
        if hard_ram:
            self._spawn_hit_vfx(arena, now)

        if self.reset_at is not None:
            if now >= self.reset_at:
                self._reset_kickoff(arena, now)
        else:
            scorer = check_goal(self.ball)
            if scorer:
                self._celebrate_goal(arena, scorer, now)

        if arena.sense_media is not None:
            arena.sense_media.tick(arena, now)
        self._sync_ball(arena, now)
