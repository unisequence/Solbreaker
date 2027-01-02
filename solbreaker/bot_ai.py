"""Deterministic training AI; Arena retains physics, guns and damage.

Decisions run at 15 Hz, staggered across four physics ticks. Navigation is
shared, bounded work. Enemy positions require geometric sight or an active
team recon mark; lost targets leave a finite last-seen position.
"""
from dataclasses import dataclass
import math
import os
import random

import numpy as np

from . import mad_games, uprising
from .aiming import wrap
from .orientation import matrix
from .bot_traffic import TrafficController
from .bot_orders import BotOrders
from .bot_heatmap import TacticalHeatmap, DangerHeatmap, FlankBalance, bundled_player_heatmap


@dataclass(frozen=True)
class BotProfile:
    stop_distance: float
    shot_check_seconds: float
    # Continuous sight of the same target before the first shot after
    # acquiring it, sampled at the shot-check cadence.
    reaction_seconds: float
    # Radius of the bounded aim-point offset around the target centre, metres.
    aim_error: float
    aim_resample_seconds: float
    lead_factor: float = 0.


@dataclass(frozen=True)
class BotPersonality:
    """Deterministic per-bot combat style modifier (zero extra raycasts)."""
    name: str
    stop_scale: float = 1.0          # Multiplier on combat stand-off range
    push_hp_ratio: float = 0.30      # Minimum HP ratio to join a team push
    cover_min_reload: float = 3.0    # Minimum remaining reload (s) to back into cover
    danger_weight: float = 1.0       # Sensitivity to DangerHeatmap when picking cover/flanks
    focus_weight: float = 0.84       # Target priority multiplier when an ally already focuses it


PERSONALITIES = {
    'brawler': BotPersonality('brawler', stop_scale=.88, push_hp_ratio=.22, cover_min_reload=3.6, danger_weight=.75, focus_weight=.84),
    'cautious': BotPersonality('cautious', stop_scale=1.18, push_hp_ratio=.42, cover_min_reload=2.4, danger_weight=1.50, focus_weight=.84),
    'flanker': BotPersonality('flanker', stop_scale=.94, push_hp_ratio=.26, cover_min_reload=3.0, danger_weight=1.15, focus_weight=.86),
    'support': BotPersonality('support', stop_scale=1.10, push_hp_ratio=.32, cover_min_reload=2.8, danger_weight=1.10, focus_weight=.72),
}

_CLASS_PERSONALITIES = {
    'heavyTank': ('brawler', 'cautious', 'support'),
    'mediumTank': ('flanker', 'brawler', 'support', 'cautious'),
    'lightTank': ('flanker', 'cautious', 'support'),
    'AT-SPG': ('cautious', 'support', 'brawler'),
}


@dataclass
class FiringMove:
    goal: tuple
    expires_at: float
    check_at: float
    generation: int


@dataclass
class TeamPush:
    target: int
    start: float
    end: float
    goals: dict


# "normal" keeps the original single-bot stop and query cadence.
DIFFICULTIES = {
    'easy': BotProfile(32., .4, 1.2, 1.6, 1.4, .35),
    'normal': BotProfile(24., .25, .6, .7, 1., .78),
    'hard': BotProfile(24., .15, .3, .25, .7, .94),
    'unicum': BotProfile(22., .12, .18, .14, .5, .98),
}
DEFAULT_DIFFICULTY = 'unicum'

# Progress along the team's attack axis, lateral lane width, and the
# minimum range at which to stop closing on a visible opponent.
_TACTICS = {
    'lightTank': ((.70, .97, .59), 1.55, 34.),
    'mediumTank': ((.59, .86, .98), 1.2, 45.),
    'heavyTank': ((.52, .73, .94), .65, 26.),
    'AT-SPG': ((.48, .68, .88), .95, 78.),
}

# Candidate (forward, lateral) offsets from a blocked firing position.
_FIRING_OFFSETS = {
    'lightTank': ((5., 15.), (2., 9.)),
    'mediumTank': ((4., 12.), (2., 8.)),
    'heavyTank': ((9., 5.), (6., 4.)),
    'AT-SPG': ((0., 7.), (-3., 5.)),
}

_HULL_VISIBILITY_OFFSETS = np.array(((-1, 0), (1, 0), (0, -1), (0, 1),
                                     (-1, -1), (-1, 1), (1, -1), (1, 1)))


def training_bot_requested(manifest, environ=None):
    """Resolve the optional local solo-bot setting without modifying the lab."""
    value = manifest.get('training_bot', False)
    if type(value) is not bool:
        raise ValueError('Invalid training bot setting')
    env = os.environ if environ is None else environ
    override = env.get('SOLBREAKER_TRAINING_BOT')
    if override is not None:
        if override not in ('0', '1'):
            raise ValueError('SOLBREAKER_TRAINING_BOT must be 0 or 1')
        return override == '1'
    return value


class TrainingBot:
    FORWARD, REVERSE, LEFT, RIGHT = 1, 2, 4, 8
    STOP_DISTANCE = 24.
    TURN_DEADZONE = .18
    FORWARD_ANGLE = .85
    STUCK_CHECK_SECONDS = 2.
    STUCK_DISTANCE = .5
    STUCK_YAW_PROGRESS = .06
    REVERSE_SECONDS = 1.5
    SHOT_CHECK_SECONDS = .25
    BLOCKED_FIRE_SECONDS = 6.
    PITCH_BLOCKED_SECONDS = .75
    # Leave a margin for slope, tick cadence and model mismatch; this is bot
    # planning only and does not change the vehicle's actual braking force.
    BRAKING_SAFETY_FACTOR = .65
    BRAKING_REACTION_SECONDS = .25
    BRAKING_RELEASE_SPEED = .4
    AIM_HEIGHT = 1.
    # Keep the current target unless another is clearly closer.
    TARGET_SWITCH_RATIO = .75
    TRAVEL_LOOK_ANGLE = math.radians(12.)
    TRAVEL_LOOK_RATE = math.radians(18.)
    TRAVEL_LOOK_ENTER_SECONDS = .45
    TRAVEL_LOOK_RELEASE_SECONDS = .65

    def __init__(self, entity_id, difficulty=DEFAULT_DIFFICULTY, *, vehicle_class=None):
        if type(entity_id) is not int or entity_id <= 0:
            raise ValueError('Invalid bot entity')
        if type(difficulty) is not str or difficulty not in DIFFICULTIES:
            raise ValueError('Invalid bot difficulty')
        self.entity_id = entity_id
        self.vehicle_class = vehicle_class
        pool = _CLASS_PERSONALITIES.get(vehicle_class, ('brawler', 'flanker', 'support', 'cautious'))
        # Mix bits before modulo so step-3 entity_id sequences (same class slots) don't collapse to one style.
        mix = ((entity_id * 2654435761) >> 16) & 0xFFFF
        self.personality = PERSONALITIES[pool[mix % len(pool)]]
        self.set_difficulty(difficulty)
        # Per-bot deterministic stream: reproducible tests and replays.
        self.random = random.Random(entity_id)
        self.finisher_random = random.Random(f'finisher:{entity_id}')
        self.blind_random = random.Random(f'bearing:{entity_id}')
        self.recoveries = 0
        self.learned_corridors = 0
        self.reset_life()

    def reset_life(self):
        """Forget the old hull's position and contacts, retaining profile, RNG and counters."""
        self.target_id = None
        self.sighted = None
        self.aim = None
        self.lead_active = False
        self.lead_point = None
        self.check_at = None
        self.check_position = None
        self.check_yaw = None
        self.check_error = self.check_heading = None
        self.reverse_until = 0.
        self.next_shot_check = 0.
        self.braking = False
        self.known = {}
        self.visible = set()
        self.visible_points = {}
        self.seen_obstacles = set()
        self.patrol_index = 0
        self.next_plan = 0.
        self.clear_cover()
        self.next_cover_check = 0.
        self.cover_check_at = 0.
        self.cover_generation = None
        self.combat_align = False
        self.passing = None
        self.passing_until = 0.
        self.next_pass_check = 0.
        self.recovery_replan = False
        self.recovery_turn = 0
        self.next_maneuver = 0.
        self.maneuver_goal = None
        self.maneuver_until = 0.
        self.maneuver_target = None
        self.maneuver_origin = None
        self.maneuver_heading = 0.
        self.maneuver_direction = 1
        self.maneuver_step = 0
        self.maneuver_check_at = 0.
        self.maneuver_generation = None
        self.maneuver_stable_until = 0.
        self.travel_look = 0.
        self.travel_look_at = None
        self.travel_look_active = False
        self.scan_angle = 0.
        self.scan_until = 0.
        self.order_kind = 'patrol'
        self.route_kind = None
        self.order_goal = None
        self.route_bad_cells = {}
        self.route_bad_owners = {}
        self.route_watch_goal = None
        self.route_watch_at = None
        self.route_watch_pause_at = None
        self.route_watch_best = math.inf
        self.route_watch_origin = None
        self.route_watch_direction = None
        self.route_watch_obstacle = None
        self.route_watch_entity = None
        self.route_exit = None
        self.margin_goal = None
        self.margin_until = self.next_margin_check = 0.
        self.approach_ground = None
        self.next_approach_check = 0.
        self.blocked_fire = None
        self.pitch_blocked = None
        self.firing_position = None
        self.next_firing_position = 0.
        self.circle_dir = 1 if self.entity_id % 2 else -1
        self.circle_until = 0.
        self.kite_until = 0.
        self.blind_threat = None
        self.bounces_on_target = {}
        self.weakspot_cache = None
        self.weakspot_effective = None
        self.aim_hold_target = None
        self.aim_hold_until = 0.
        self.hull_down_until = 0.
        self.ram_until = 0.
        self.bait_until = 0.
        self.bait_done_ready = 0.
        self.cover_retreat_point = None
        self.start_hold_ticks = 0
        self.retreat_until = 0.
        self.stall_anchor = None
        self.stall_since = 0.
        self.last_shot_at = -999.
        self.last_hit_at = -999.
        self.blind_shot_targets = {}
        self.attacker_id = None
        self.attacker_until = 0.
        self.flank_hits = 0
        self.flank_hit_at = -999.
        self.fan_cache = None
        self.steer_hold = 0

    def clear_cover(self):
        self.cover_goal = self.cover_target = self.peek_origin = None
        self.cover_retreat_point = None
        self.cover_until = self.peek_until = self.bait_until = 0.

    def recent_bounces(self, target_id, now):
        record = self.bounces_on_target.get(target_id)
        return record[0] if record and 0. <= now - record[1] <= 30. else 0

    def set_difficulty(self, difficulty):
        self.difficulty = difficulty
        self.profile = DIFFICULTIES[difficulty]
        tactics = _TACTICS.get(self.vehicle_class)
        self.STOP_DISTANCE = max(self.profile.stop_distance, tactics[2]) if tactics else self.profile.stop_distance
        self.SHOT_CHECK_SECONDS = self.profile.shot_check_seconds
        self.sighted = self.aim = None
        self.next_shot_check = 0.

    def controls(self, pose, target_position, now, *, closing_speed=0., braking_acceleration=12.,
                 stop_distance=None, remaining_distance=None, align_at_stop=False):
        """Choose drive flags for the next fixed step, without moving the body."""
        x, _, z = pose.position
        tx, _, tz = target_position
        distance = math.hypot(tx-x, tz-z) if remaining_distance is None else remaining_distance
        stop = self.STOP_DISTANCE if stop_distance is None else stop_distance
        heading = math.atan2(tx-x, tz-z)
        error = wrap(heading-pose.yaw)
        if now < self.reverse_until:
            return self.REVERSE|self.recovery_turn
        if (not math.isfinite(closing_speed) or not math.isfinite(braking_acceleration)
                or braking_acceleration <= 0):
            raise ValueError('Invalid bot braking input')
        closing = max(0., closing_speed)
        deceleration = max(.5, braking_acceleration*self.BRAKING_SAFETY_FACTOR)
        braking_distance = closing*closing/(2*deceleration) + closing*self.BRAKING_REACTION_SECONDS
        if distance <= stop + braking_distance:
            self.braking = True
        elif self.braking and closing <= self.BRAKING_RELEASE_SPEED:
            self.braking = False
        stopped = self.braking or distance <= stop
        if stopped and not align_at_stop:
            # A full turret tracks the enemy independently. Repeated hull
            # commands while holding a firing position only rock the chassis
            # and reset the stuck detector, without making route progress.
            self.check_at = self.check_position = self.check_yaw = None
            return 0
        deadzone = .04 if stopped else self.TURN_DEADZONE
        if not stopped:
            # Hysteresis on moving turns: engage past TURN_DEADZONE (~10 deg) and
            # release smoothly under 0.08 rad (~4.5 deg) so the hull curves instead of chattering.
            if self.steer_hold == self.RIGHT and error > .08:
                turn = self.RIGHT
            elif self.steer_hold == self.LEFT and error < -.08:
                turn = self.LEFT
            else:
                turn = self.RIGHT if error > deadzone else self.LEFT if error < -deadzone else 0
                self.steer_hold = turn
        else:
            self.steer_hold = 0
            turn = self.RIGHT if error > deadzone else self.LEFT if error < -deadzone else 0
        # Keep throttle on moderate sweeping turns while already rolling (>2 m/s).
        fwd_limit = 1.12 if (not stopped and closing > 2.0) else self.FORWARD_ANGLE
        flags = turn | (self.FORWARD if not stopped and abs(error) < fwd_limit else 0)
        if flags & (self.FORWARD|self.LEFT|self.RIGHT):
            if self.check_at is None or abs(wrap(heading-self.check_heading)) > .6:
                self.check_at, self.check_position = now, (x, z)
                self.check_yaw = pose.yaw
                self.check_error, self.check_heading = abs(error), heading
            elif now-self.check_at >= self.STUCK_CHECK_SECONDS:
                # Only useful alignment buys another turn interval. A blocked
                # hull oscillating between two yaw values is not advancing.
                stuck = (math.dist(self.check_position, (x, z)) < self.STUCK_DISTANCE
                         and self.check_error-abs(error) < self.STUCK_YAW_PROGRESS)
                self.check_at, self.check_position = now, (x, z)
                self.check_yaw = pose.yaw
                self.check_error, self.check_heading = abs(error), heading
                if stuck:
                    self.reverse_until = now + self.REVERSE_SECONDS
                    self.check_at = self.check_position = self.check_yaw = None
                    self.passing = None
                    self.recoveries += 1
                    self.recovery_replan = True
                    # Arena reverses steering while backing. Keep the input
                    # side of a blocked turn to rotate the nose away from it.
                    self.recovery_turn = turn
                    return self.REVERSE|self.recovery_turn
        else:
            self.check_at = self.check_position = self.check_yaw = None
        return flags

    def shot_check_due(self, now, interval=None):
        """Limit expensive collision queries; this does not bypass gun reload."""
        if now + 1e-9 < self.next_shot_check:
            return False
        self.next_shot_check = now + (self.SHOT_CHECK_SECONDS if interval is None else interval)
        return True

    def observe_firing_lane(self, target, blocked, now):
        previous = self.blocked_fire
        if not blocked:
            self.blocked_fire = None
            return
        since = (previous[1] if previous is not None and previous[0] == target
                 and now - previous[2] <= 2 * self.SHOT_CHECK_SECONDS else now)
        self.blocked_fire = (target, since, now)

    def firing_lane_age(self, target, now):
        if self.blocked_fire is not None:
            entity, since, sampled_at = self.blocked_fire
            if entity == target and now - sampled_at <= 2 * self.SHOT_CHECK_SECONDS:
                return now - since
        return 0.

    def firing_lane_blocked(self, target, now):
        return self.firing_lane_age(target, now) >= self.BLOCKED_FIRE_SECONDS

    def observe_pitch_limit(self, target, sign, now):
        previous = self.pitch_blocked
        if not sign:
            self.pitch_blocked = None
            return
        window = max(.5, 2.5 * self.SHOT_CHECK_SECONDS)
        since = (previous[1] if previous is not None and previous[0] == target
                 and previous[3] == sign and now - previous[2] <= window else now)
        self.pitch_blocked = (target, since, now, sign)

    def pitch_limit_blocked(self, target, now):
        if self.pitch_blocked is None:
            return 0
        entity, since, sampled_at, sign = self.pitch_blocked
        window = max(.5, 2.5 * self.SHOT_CHECK_SECONDS)
        if (entity == target and now - since >= self.PITCH_BLOCKED_SECONDS
                and now - sampled_at <= window):
            return sign
        return 0

    def choose_target(self, position, candidates, *, weights=None):
        """Pick the best enemy, with hysteresis, from public positions.

        ``candidates`` are ``(entity_id, position)`` pairs for living enemy
        vehicles. Optional ``weights`` maps entity_id -> distance multiplier
        (< 1.0 prioritizes low-HP or team-focused targets).
        """
        x, _, z = position
        if weights:
            ranked = sorted((math.hypot(p[0]-x, p[2]-z) * weights.get(e, 1.), e)
                            for e, p in candidates)
        else:
            ranked = sorted((math.hypot(p[0]-x, p[2]-z), e) for e, p in candidates)
        if not ranked:
            self.target_id = None
            return None
        nearest, chosen = ranked[0]
        current = next((d for d, e in ranked if e == self.target_id), None)
        if current is not None and nearest >= current*self.TARGET_SWITCH_RATIO:
            chosen = self.target_id
        self.target_id = chosen
        return chosen

    def aim_point(self, target_id, target_position, now, *,
                  target_velocity=None, shooter_position=None, shell_speed=None):
        """Return a bounded, slowly varying aim point with optional motion lead;
        Arena still traverses the gun at its normal rate and validates the shot."""
        if self.aim is None or self.aim[0] != target_id or now >= self.aim[1]:
            error = self.profile.aim_error
            radius = error*math.sqrt(self.random.random())
            angle = self.random.random()*math.tau
            offset = (radius*math.sin(angle), (self.random.random()-.5)*error,
                      radius*math.cos(angle))
            self.aim = (target_id, now+self.profile.aim_resample_seconds, offset)
        x, y, z = target_position
        lead_x = lead_y = lead_z = 0.
        self.lead_active = False
        self.lead_point = None
        if (target_velocity is not None and shooter_position is not None
                and shell_speed and shell_speed > 50. and self.profile.lead_factor > 0.):
            vx, vy, vz = target_velocity
            speed_h = math.hypot(vx, vz)
            if speed_h >= 2.5:
                dist = math.dist(shooter_position, target_position)
                flight = min(.9, dist / shell_speed) * self.profile.lead_factor
                lx, lz = vx * flight, vz * flight
                lead_h = math.hypot(lx, lz)
                if lead_h > 18.:
                    scale = 18. / lead_h
                    lx *= scale
                    lz *= scale
                    lead_h = 18.
                if lead_h >= .5:
                    lead_x, lead_z = lx, lz
                    lead_y = max(-2.5, min(2.5, vy * flight))
                    self.lead_active = True
        dx, dy, dz = self.aim[2]
        point = (x+lead_x+dx, y+self.AIM_HEIGHT+lead_y+dy, z+lead_z+dz)
        if self.lead_active:
            self.lead_point = point
        return point

    def sight_confirmed(self, target_id, visible, now):
        """Require continuous sight of one target for the reaction time."""
        if not visible:
            self.sighted = None
            return False
        if self.sighted is None or self.sighted[0] != target_id:
            self.sighted = (target_id, now)
        return now-self.sighted[1] >= self.profile.reaction_seconds

    def forget_cloaked_target(self, target_id):
        if self.cover_target == target_id:
            self.clear_cover()
        self.known.pop(target_id, None)
        self.visible.discard(target_id)
        self.visible_points.pop(target_id, None)
        self.seen_obstacles.discard(target_id)
        if self.sighted is not None and self.sighted[0] == target_id:
            self.sighted = None
        if self.aim is not None and self.aim[0] == target_id:
            self.aim = None

    def reacted_to_reveal(self, target, now):
        revealed = getattr(target, 'mad_revealed_at', None)
        return revealed is None or now >= revealed + self.profile.reaction_seconds


class BotDirector:
    """One scheduler and perception batch per arena, not one world per bot."""
    DECISION_TICKS = 4
    MEMORY_SECONDS = 10.
    VIEW_DISTANCE = 350.
    FINISHER_RANGE = 170.
    FINISHER_CHANCE = .4
    FINISHER_RETRY_SECONDS = 8.
    FINISHER_FOCUS_SECONDS = 5.

    def __init__(self, arena):
        self.arena = arena
        self.navigation = None
        self._visibility_shapes = {}
        self.traffic = TrafficController(self)
        self.orders = BotOrders(self)
        self.finishers = {}
        self.next_finisher_check = {}
        self.observed_shots = {}
        self.team_pushes = {}
        self.next_push_check = 0.
        self.push_cooldowns = {}
        bot_count = len(arena.training_bots)
        self.decision_ticks = self.DECISION_TICKS * 2 if bot_count > 16 else self.DECISION_TICKS
        self.nav_budget = 300 if bot_count > 24 else (220 if bot_count >= 10 else None)
        self.phases = {eid: i % self.decision_ticks for i, eid in enumerate(arena.training_bots)}
        # Spawn areas are public map objectives, captured once. Patrol never
        # reads the current position of an unseen opponent to follow it.
        self.patrols = {}
        spawns = self._spawn_positions()
        for team, own in spawns.items():
            enemies = spawns[3 - team]
            if not own or not enemies:
                continue
            start = tuple(sum(p[i] for p in own) / len(own) for i in range(3))
            end = tuple(sum(p[i] for p in enemies) / len(enemies) for i in range(3))
            dx, dz = end[0] - start[0], end[2] - start[2]
            length = math.hypot(dx, dz)
            if length < 1.:
                continue
            nx, nz = dz / length, -dx / length
            bots = sorted((arena.vehicles[e] for e in arena.training_bots if arena.vehicles[e].team == team),
                          key=lambda v: (v.pose.position[0] * nx + v.pose.position[2] * nz, v.entity_id))
            for rank, bot in enumerate(bots):
                ai = arena.training_bots[bot.entity_id]
                progress, width, _ = _TACTICS.get(ai.vehicle_class, ((.55, .78, .96), 1., 24.))
                lane = 2 * rank / max(1, len(bots) - 1) - 1 if len(bots) > 1 else 0.
                lateral = min(78., length * .16) * width
                offsets = (lane, lane * .45, -lane if lane else .6)
                self.patrols[bot.entity_id] = tuple(
                    (start[0] + dx * t + nx * lateral * offset,
                     start[1] + (end[1] - start[1]) * t,
                     start[2] + dz * t + nz * lateral * offset)
                    for t, offset in zip(progress, offsets))
        match = getattr(arena, 'sense_match', None)
        if match is not None:
            for entity in arena.training_bots:
                # Visit other pads in the arena's shuffled order. All goals
                # are public map positions, independent of living opponents.
                vehicle = arena.vehicles[entity]
                start = vehicle.team - 1
                self.patrols[entity] = tuple(
                    (x, arena.terrain.height(x, z), z)
                    for x, z, _ in match.pads[start+1:] + match.pads[:start])
        self.tactical_heatmap = None
        self.danger_heatmap = None
        self.flank_balance = None
        self._heatmaps_built = False
        self._next_spot_heat = {}
        self._next_shot_heat = {}
        self.enemy_reload_until = {}
        self._armor_profile_cache = {}
        self.stats = dict(decisions=0,max_decisions_per_step=0,perception_rays=0,
                          avoidance=0,cover_moves=0,route_entries=0,combat_moves=0,
                          combat_forward_moves=0,combat_reverse_moves=0,
                          combat_drive_ticks=0,combat_hold_ticks=0,
                          combat_blocked=0,combat_corridor_checks=0,
                          firing_repositions=0,finisher_switches=0,
                          heatmap_rollouts=0,circle_ticks=0,kite_ticks=0,
                          peek_ticks=0,blind_reactions=0,shell_switches=0,
                          reload_punishes=0,weakspot_aims=0,
                          aim_discipline_holds=0,hull_down_holds=0,
                          flank_rebalances=0,radio_relays=0,
                          tactical_retreats=0,anti_stalls=0,
                          flank_punishes=0,blind_shots=0,
                          crossfire_moves=0,fan_scans=0,
                          clip_resets=0,voice_pushes=0,
                          gun_blocks=0,track_shots=0,ram_ticks=0,
                          clinch_ticks=0,bait_peeks=0,bodyblock_ticks=0)

    def _spawn_positions(self):
        arena = self.arena
        excluded = set(getattr(arena, 'practice_slots', ())) | set(getattr(arena, 'observer_entities', ()))
        return {team: tuple(v.pose.position for e, v in sorted(arena.vehicles.items())
                            if e not in excluded and v.team == team) for team in (1, 2)}

    def ensure_heatmaps(self, nav=None):
        """Build static TacticalHeatmap + dynamic DangerHeatmap once nav is ready."""
        if nav is None:
            nav = self.navigation
        if self._heatmaps_built or nav is None:
            return
        self._heatmaps_built = True
        a = self.arena
        if getattr(a, 'sense_match', None) is not None or getattr(a, 'football_rules', None) is not None:
            return
        self.danger_heatmap = DangerHeatmap(nav.bounds)
        spawns = self._spawn_positions()
        if spawns.get(1) and spawns.get(2):
            centers = {t: tuple(sum(p[i] for p in pts) / len(pts) for i in range(3))
                       for t, pts in spawns.items() if pts}
            x0, z0, x1, z1 = nav.bounds
            self.flank_balance = FlankBalance(centers, math.hypot(x1 - x0, z1 - z0))
        if not spawns[1] or not spawns[2]:
            return
        # Only active objectives count. Mad Games can select a different set
        # from Supremacy, and Elimination has neither kind.
        capture = getattr(a, 'base_capture', None)
        points = getattr(getattr(a, 'supremacy', None), 'points', ())
        if capture is not None:
            points = (*points, capture.point)
        objectives = tuple((point.position[0], point.position[2]) for point in points)
        map_key = getattr(getattr(a, 'map_spec', None), 'key', None)
        self.tactical_heatmap = TacticalHeatmap.build(
            nav, spawns, objectives=objectives, world=getattr(a, 'world', None),
            player_heatmap=bundled_player_heatmap(map_key),
        )
        self.orders.home_centers.update(self.tactical_heatmap.spawns)
        seed = int(getattr(getattr(a, 'map_spec', None), 'map_id', 0) or 0)
        for team in (1, 2):
            team_bots = [
                (e, a.training_bots[e].vehicle_class or 'mediumTank', a.vehicles[e].pose.position)
                for e in sorted(a.training_bots)
                if a.vehicles[e].team == team
            ]
            if not team_bots:
                continue
            plans = self.tactical_heatmap.plan_rollout(team, team_bots, seed=seed)
            for eid, plan in plans.items():
                self.patrols[eid] = plan.as_tuple()
                self.stats['heatmap_rollouts'] += 1
            # Stagger rear-row spawn bots by ~0.9s so front-row allies clear the lane
            # instead of triggering a spawn pile-up in _avoid.
            own_c = self.tactical_heatmap.spawns.get(team)
            enemy_c = self.tactical_heatmap.spawns.get(3 - team)
            if own_c is not None and enemy_c is not None and len(team_bots) >= 4:
                dx, dz = enemy_c[0] - own_c[0], enemy_c[2] - own_c[2]
                length = math.hypot(dx, dz)
                if length >= 1.:
                    fx, fz = dx / length, dz / length
                    projs = [(e, (pos[0] - own_c[0]) * fx + (pos[2] - own_c[2]) * fz)
                             for e, _, pos in team_bots]
                    front = max(p for _, p in projs)
                    for e, proj in projs:
                        depth = front - proj
                        a.training_bots[e].start_hold_ticks = 54 if depth >= 5. else 0

    def patrol_goal(self, bot, ai):
        goals = self.patrols.get(bot.entity_id, ())
        return goals[ai.patrol_index%len(goals)] if goals else None

    def _visibility_points(self, target):
        world = self.arena.world
        if not hasattr(world, '_component_bounds'):
            return ()
        # Component dimensions are immutable per collision asset. Only the
        # local offsets are reusable. Every observer still tests the current pose
        # and turret yaw against the live map on every perception update.
        source = world._component_bounds(target.entity_id)
        assets = world.assets_for(target.entity_id) if hasattr(world, 'assets_for') else None
        shape = self._visibility_shapes.get(target.entity_id)
        if shape is None or shape[0] is not source or shape[1] is not assets:
            points, turret_sample = self._visibility_shape(source, getattr(assets, 'turret_node', None))
            shape = self._visibility_shapes[target.entity_id] = (source, assets, points, turret_sample)
        _, _, points, turret_sample = shape
        if points is None:
            return ()
        if turret_sample is not None:
            points = points.copy()
            points[-1] = matrix(target.gun.yaw) @ turret_sample + assets.definition.aiming.turret_position
        rotation = matrix(target.pose.yaw, target.pose.pitch, target.pose.roll)
        transformed = target.pose.position + (rotation @ points[..., None])[..., 0]
        return tuple(map(tuple, transformed.tolist()))

    @staticmethod
    def _visibility_shape(source, turret):
        bounds = {name: (low, high) for name, low, high in source}
        if 'hull' not in bounds:
            return None, None
        low, high = bounds['hull']
        center = (low + high) * .5
        height = low[1] + (high[1] - low[1]) * .65
        points = np.empty((len(_HULL_VISIBILITY_OFFSETS) + 1, 3))
        points[:-1, 0] = center[0] + _HULL_VISIBILITY_OFFSETS[:, 0] * ((high[0] - low[0]) * .35)
        points[:-1, 1] = height
        points[:-1, 2] = center[2] + _HULL_VISIBILITY_OFFSETS[:, 1] * ((high[2] - low[2]) * .35)
        point = None
        if turret in bounds:
            t_low, t_high = bounds[turret]
            point = (t_low + t_high) * .5
            point[1] = t_low[1] + (t_high[1] - t_low[1]) * .8
        else:
            points[-1] = (center[0], high[1] - (high[1] - low[1]) * .2, center[2])
        return points, point

    def _visible_samples(self, rays, starts, centers, groups):
        """Test the centre first, followed by ordered hull and turret points."""
        world = self.arena.world
        scan = getattr(world, '_first_visible', None)
        if scan is not None:
            first = scan(starts, centers, groups)
            if first is not None:
                self.stats['perception_rays'] += sum(min(i, len(g)) + 1 for i, g in zip(first, groups))
                return first

        # Bullet and older physics cores need the two original batches.
        hits = rays(starts, centers)
        self.stats['perception_rays'] += len(starts)
        out = [0] * len(starts)
        eyes, ends, blocked = [], [], []
        for i, (hit, group) in enumerate(zip(hits, groups, strict=True)):
            if hit[0] < 0 or hit[2] >= .999:
                continue
            out[i] = len(group) + 1
            if group:
                blocked.append((i, len(ends)))
                eyes.extend([starts[i]] * len(group))
                ends.extend(group)
        if blocked:
            mask = getattr(world, '_visibility_mask', None)
            clear = (mask(eyes, ends) if mask is not None else
                     [h[0] < 0 or h[2] >= .999 for h in rays(eyes, ends)])
            self.stats['perception_rays'] += len(ends)
            for i, start in blocked:
                for j in range(len(groups[i])):
                    if clear[start + j]:
                        out[i] = j + 1
                        break
        return out

    def _perceive(self, due, now):
        if not due:
            return
        a=self.arena;world=a.world;rows=[];starts=[];ends=[]
        rays = getattr(world, '_visibility_rays', None) or getattr(world, '_static_rays', None)
        team_targets = {}
        for team in dict.fromkeys(a.vehicles[eid].team for eid in due):
            enemies, wrecks = [], []
            for target in a.vehicles.values():
                if target.team == team:
                    continue
                if not target.alive or (getattr(a, 'uprising', None) is not None
                                        and uprising.active(target, uprising.PLAY_DEAD, now)):
                    wrecks.append(target)
                elif not mad_games.concealed(target, team) and (
                        target.account_id is None or a.players[target.account_id].attached):
                    enemies.append(target)
            living = {target.entity_id for target in enemies}
            marked = (living if getattr(a, 'team_spotting', False) else
                      {target.entity_id for target in enemies if a.recon.team_visible(team, target.entity_id, now)}
                      if a.recon is not None else ())
            team_targets[team] = enemies, wrecks, living, marked
        for eid in due:
            bot=a.vehicles[eid];ai=a.training_bots[eid]
            origin = bot.pose.position
            ray_start = (origin[0], origin[1]+1.4, origin[2])
            ai.visible.clear()
            ai.visible_points.clear()
            ai.seen_obstacles.clear()
            enemies, wrecks, living, marked = team_targets[bot.team]
            ai.known={e:row for e,row in ai.known.items()
                      if e in living and now-row[1]<self.MEMORY_SECONDS}
            view_distance = (mad_games.view_range(bot) if getattr(a, 'mad_games_mode', False)
                             else self.VIEW_DISTANCE)
            for target in enemies:
                if target.entity_id in marked:
                    ai.known[target.entity_id]=(target.pose.position,now)
                if math.dist(origin,target.pose.position)>view_distance:continue
                if world is None or not hasattr(world,'_static_rays'):
                    ai.visible.add(target.entity_id);ai.known[target.entity_id]=(target.pose.position,now)
                    continue
                end=target.pose.position
                starts.append(ray_start)
                ends.append((end[0],end[1]+1.1,end[2]))
                rows.append((ai, target, True))
            # Wrecks remain physical obstacles, but do not become combat
            # targets or reveal their position through an occluding wall.
            if world is not None and hasattr(world,'_static_rays'):
                for target in wrecks:
                    if math.dist(origin,target.pose.position)>50.:continue
                    end=target.pose.position
                    starts.append(ray_start)
                    ends.append((end[0],end[1]+1.1,end[2]))
                    rows.append((ai, target, False))
        if rows:
            groups = []
            points = {}
            for _, target, contact in rows:
                if contact and target.entity_id not in points:
                    points[target.entity_id] = self._visibility_points(target)
                groups.append(points[target.entity_id] if contact else ())
            selected = self._visible_samples(rays, starts, ends, groups)
            for (ai, target, contact), samples, index in zip(rows, groups, selected, strict=True):
                if index > len(samples):
                    continue
                eid = target.entity_id
                ai.seen_obstacles.add(eid)
                if contact:
                    ai.visible.add(eid)
                    ai.known[eid] = (target.pose.position, now)
                    if index:
                        ai.visible_points[eid] = samples[index - 1]
        for eid in due:
            ai=a.training_bots[eid]
            if ai.target_id not in ai.visible:ai.sighted=None
            if self.danger_heatmap is not None:
                # One sample per team/contact/second, whether the contact was
                # a centre ray, exposed turret, or a confirmed recon mark.
                team = a.vehicles[eid].team
                for target in sorted(ai.visible.union(team_targets[team][3])):
                    key = (team, target)
                    if now >= self._next_spot_heat.get(key, -math.inf):
                        self.danger_heatmap.record_spot(team, ai.known[target][0], now, weight=.18)
                        self._next_spot_heat[key] = now + 1.
        # Team minimap relay: share live spotted enemy positions into allies' known
        # map (never into ai.visible, so bots still need their own line-of-sight to fire).
        if (getattr(a, 'sense_match', None) is None
                and getattr(a, 'football_rules', None) is None):
            team_spotted = {1: {}, 2: {}}
            for other_eid, other_ai in a.training_bots.items():
                other_v = a.vehicles.get(other_eid)
                if other_v is None or not other_v.alive:
                    continue
                bucket = team_spotted.get(other_v.team)
                if bucket is None:
                    continue
                for tid in other_ai.visible:
                    row = other_ai.known.get(tid)
                    if row is None:
                        continue
                    prev = bucket.get(tid)
                    if prev is None or row[1] > prev[1]:
                        bucket[tid] = row
            for eid in due:
                bot = a.vehicles[eid]
                ai = a.training_bots[eid]
                bucket = team_spotted.get(bot.team)
                if not bucket:
                    continue
                living = team_targets[bot.team][2]
                for tid, (pos, stamp) in bucket.items():
                    if tid in ai.visible or tid not in living:
                        continue
                    # Limit radio relay to 180m so the far flank doesn't abandon its lane
                    # and pile into one spot; FlankBalance handles cross-map reinforcement.
                    if math.hypot(pos[0] - bot.pose.position[0], pos[2] - bot.pose.position[2]) > 180.:
                        continue
                    target = a.vehicles.get(tid)
                    if target is None or mad_games.concealed(target, bot.team):
                        continue
                    prev = ai.known.get(tid)
                    if prev is None or stamp > prev[1] + .5:
                        ai.known[tid] = (pos, stamp)
                        self.stats['radio_relays'] += 1

    @staticmethod
    def _in_clip(bot):
        # A freshly reloaded drum also has reload_kind == 'interval'.
        # Its next shot is ready and must not cancel an ongoing peek.
        if getattr(bot, 'burst_pending', False):
            return True
        clip = getattr(bot, 'clip', 0)
        if clip <= 0:
            return False
        if getattr(bot, 'reload_kind', '') == 'interval' and bot.reload_at > 0.:
            return True
        # A ready last round also belongs to an ongoing drum. Exclude
        # autoreloaders and a fresh magazine filled from the final reserve.
        return (not getattr(bot, 'pump_times', ())
                and clip < min(getattr(bot, 'clip_size', clip), bot.ammo))

    @staticmethod
    def _ready_at(bot):
        # An empty autoreloader has no fire timer until its first round arrives.
        if getattr(bot, 'pump_times', ()) and not bot.clip:
            return max(bot.reload_at, bot.pump_at)
        return bot.reload_at

    def enemy_reloading(self, team, target_id, now):
        """Return estimated remaining reload (s) for a target whose shot was seen."""
        until = self.enemy_reload_until.get((team, target_id), 0.)
        rem = until - now
        return rem if rem > 0. else 0.

    def _battle_tempo(self):
        """Return aggression ramp in [0, 1] from 90s to 210s so bot battles finish within ~5 min."""
        elapsed = getattr(self.arena, 'step_count', 0) / 60.
        if elapsed <= 90.:
            return 0.
        return min(1., (elapsed - 90.) / 120.)

    def navigation_for(self, bot):
        return self.navigation.for_actor(bot.entity_id) if self.navigation is not None else None

    def _cover(self, bot, ai, threat, now):
        nav=self.navigation_for(bot)
        ready = self._ready_at(bot)
        tempo = self._battle_tempo()
        min_reload = (ai.personality.cover_min_reload if hasattr(ai, 'personality') else 3.) + 2.2 * tempo
        under_flank_fire = (ai.difficulty in ('hard', 'unicum')
                            and getattr(ai, 'flank_hits', 0) >= 2
                            and 0. <= now - getattr(ai, 'flank_hit_at', -999.) <= 5.0)
        if (nav is None or now < ai.next_cover_check
                or (not under_flank_fire and (ready - now < min_reload or self._in_clip(bot)))
                or ai.peek_origin is not None or ai.cover_goal is not None
                or now < ai.maneuver_stable_until or now < ai.reverse_until
                or ai.passing is not None or ai.recovery_replan):
            return
        # If the current target just fired a long-reload gun and we will be ready
        # first, stay aggressive and punish their reload instead of hiding.
        if (not under_flank_fire and ai.difficulty != 'easy' and ai.target_id is not None
                and self.enemy_reloading(bot.team, ai.target_id, now) > max(3.0, (ready - now) + .8)):
            self.stats['reload_punishes'] += 1
            return
        # On hard/unicum, if the only visible threat has its turret turned away (>35 deg),
        # stay out to punish instead of retreating into cover.
        if (not under_flank_fire and ai.difficulty in ('hard', 'unicum') and ai.target_id is not None
                and len(ai.visible) == 1 and self._enemy_looking_away(bot, ai.target_id)):
            self.stats['flank_punishes'] += 1
            return
        # Team voice-chat call: healthy tanks don't hide in cover during an endgame crush
        # or when every visible enemy is on reload.
        if not under_flank_fire and ai.difficulty != 'easy' and self._voice_push_role(bot, ai, now) == 'vanguard':
            self.stats['voice_pushes'] += 1
            return
        ai.next_cover_check=now+2.
        if under_flank_fire:
            if ai.attacker_id is not None and ai.attacker_id in ai.known and now < ai.attacker_until:
                threat = ai.known[ai.attacker_id][0]
            elif ai.blind_threat is not None and now < ai.blind_threat[1]:
                threat = ai.blind_threat[0]
        x,y,z=bot.pose.position;tx,ty,tz=threat
        angle=math.atan2(tx-x,tz-z)
        max_angle = math.radians(95.) if under_flank_fire else (
            math.radians(48.) if ready - now >= 4.5 else math.radians(28.))
        if abs(wrap(angle-bot.pose.yaw))>max_angle:return
        candidates=[]
        # Cover is a short reverse move, not a forward route to a point
        # beside/behind the enemy-facing hull. A distant hidden endpoint
        # alone never justifies exposing the flank while turning toward it.
        for offset in (0.,.18,-.18):
            heading=bot.pose.yaw+offset
            p=(x-math.sin(heading)*6.,y,z-math.cos(heading)*6.)
            node=nav.node(p)
            if node is not None:
                p=(p[0],nav.point(node)[1],p[2])
                if (self._traffic_corridor_clear(bot,p)
                        and self._maneuver_clear(bot,ai,p,now)
                        and self._maneuver_clear(bot,ai,bot.pose.position,now,start=p)):
                    candidates.append(p)
        if not candidates:return
        ends=[(tx,ty+1.1,tz)]*len(candidates)
        hits=self.arena.world._static_rays([(p[0],p[1]+1.4,p[2]) for p in candidates],ends)
        self.stats['perception_rays']+=len(candidates)
        covered=[p for p,h in zip(candidates,hits) if h[0]>=0 and h[2]<.99]
        if covered:
            dh = self.danger_heatmap
            dw = ai.personality.danger_weight if hasattr(ai, 'personality') else 1.
            goal=min(covered,key=lambda p:(dh.heat(bot.team,p,now) * dw if dh is not None else 0., math.dist(p,bot.pose.position)))
            ai.cover_target = ai.target_id
            ai.peek_origin = bot.pose.position
            ai.peek_until = ready + 2.6
            ai.cover_goal=goal
            # Deterministic per-bot peek lead jitter (0.85..1.35s) to avoid metronome timing.
            peek_lead = .85 + (((ai.entity_id * 37 + int(now)) & 7) / 7.) * .50
            ai.cover_until=min(now+3.5,ready-peek_lead)
            ai.cover_check_at=now+.35;ai.cover_generation=nav.generation
            self.stats['cover_moves']+=1

    def _drive_cover(self, bot, ai, threat, now, braking):
        """Back into a checked corridor without turning the nose away, then peek back out when loaded."""
        goal = ai.cover_goal
        origin = ai.peek_origin
        if origin is None and goal is None:
            return None
        ready = self._ready_at(bot)
        if origin is not None and (now >= ai.peek_until or ready > ai.peek_until
                                   or self._in_clip(bot) or not bot.ammo):
            ai.clear_cover()
            return self._finish_maneuver(ai, now)
        if goal is None:
            # The reverse move is brief. Stay hidden for the *rest* of a
            # drum reload, even after losing sight behind the obstacle.
            if ready - now > 1.1:
                # Bait peek: heavily side-armored HTs briefly poke out at a sharp angle
                # to draw a waiting enemy's shot, then immediately pull back.
                if (ai.difficulty in ('hard', 'unicum')
                        and ai.vehicle_class == 'heavyTank'
                        and ai.cover_target is not None
                        and origin is not None):
                    _, hull_side, _, _, _ = self._vehicle_armor_profile(bot)
                    hp_ratio = getattr(bot, 'health', 1000) / max(1., float(getattr(bot, 'max_health', 1000) or 1000))
                    enemy_cd = self.enemy_reloading(bot.team, ai.cover_target, now)
                    if (now < ai.bait_until and enemy_cd < 1.0):
                        x, _, z = bot.pose.position
                        dx, dz = origin[0] - x, origin[2] - z
                        if (math.hypot(dx, dz) > 1.8
                                and self._traffic_corridor_clear(bot, origin)
                                and self._maneuver_clear(bot, ai, origin, now)):
                            flags = ai.controls(bot.pose, origin, now, closing_speed=max(0., bot.speed),
                                                braking_acceleration=braking, stop_distance=1.5)
                            return self._avoid(bot, origin, flags, now)
                        ai.bait_until = 0.
                    elif ai.bait_until > 0. and now >= ai.bait_until:
                        ai.bait_until = 0.
                        retreat_pt = ai.cover_retreat_point
                        if (retreat_pt is not None and math.dist(bot.pose.position, retreat_pt) > 1.0
                                and self._traffic_corridor_clear(bot, retreat_pt)
                                and self._maneuver_clear(bot, ai, retreat_pt, now)):
                            ai.cover_goal = retreat_pt
                            ai.cover_until = min(now + 1.5, ready - 1.1)
                            return ai.REVERSE
                    elif (ready - now > 2.2 and hull_side >= 90. and hp_ratio >= .45
                          and enemy_cd < 1.0 and ai.bait_done_ready != ready
                          and ai.cover_retreat_point is not None
                          and self._traffic_corridor_clear(bot, origin)
                          and self._maneuver_clear(bot, ai, origin, now)):
                        ai.bait_done_ready = ready
                        ai.bait_until = now + .60
                        self.stats['bait_peeks'] += 1
                        flags = ai.controls(bot.pose, origin, now, closing_speed=max(0., bot.speed),
                                            braking_acceleration=braking, stop_distance=1.5)
                        return self._avoid(bot, origin, flags, now)
                return 0
            x, _, z = bot.pose.position
            dx, dz = origin[0] - x, origin[2] - z
            if (math.hypot(dx, dz) <= 1.2 or abs(wrap(math.atan2(dx, dz) - bot.pose.yaw)) > .7
                    or not self._traffic_corridor_clear(bot, origin)
                    or not self._maneuver_clear(bot, ai, origin, now)):
                ai.clear_cover()
                return self._finish_maneuver(ai, now)
            self.stats['peek_ticks'] += 1
            flags = ai.controls(bot.pose, origin, now, closing_speed=max(0., bot.speed),
                                braking_acceleration=braking, stop_distance=.8)
            return self._avoid(bot, origin, flags, now)
        nav=self.navigation_for(bot)
        x,_,z=bot.pose.position
        dx,dz=goal[0]-x,goal[2]-z
        distance=math.hypot(dx,dz)
        heading=math.atan2(-dx,-dz)
        threat_angle=math.atan2(threat[0]-x,threat[2]-z)
        speed=max(0.,-bot.speed)
        stopping=speed*speed/(2*max(.5,braking*ai.BRAKING_SAFETY_FACTOR))+speed*ai.BRAKING_REACTION_SECONDS
        stop = now >= ai.cover_until or ready - now <= 1.1 or distance <= .6 + stopping
        blocked = (not stop and (abs(wrap(heading-bot.pose.yaw))>.5
                   or abs(wrap(threat_angle-bot.pose.yaw))>math.radians(48.)
                   or not self._traffic_corridor_clear(bot,goal)))
        if not stop and not blocked and (now>=ai.cover_check_at or ai.cover_generation!=nav.generation):
            blocked=not self._maneuver_clear(bot,ai,goal,now)
            ai.cover_check_at=now+.35;ai.cover_generation=nav.generation
        if stop or blocked:
            ai.cover_goal=None
            if not blocked and ai.cover_retreat_point is None:
                ai.cover_retreat_point = bot.pose.position
            if blocked or ai.difficulty == 'easy' or (origin is not None and math.dist(origin, bot.pose.position) < 1.2):
                ai.clear_cover()
            ai.route_kind=None;ai.next_plan=0.
            ai.maneuver_target=ai.target_id
            return self._finish_maneuver(ai,now)
        # Reverse steering has the opposite sign in Arena's drivetrain.
        error=wrap(heading-bot.pose.yaw)
        turn=ai.LEFT if error>.045 else ai.RIGHT if error<-.045 else 0
        return ai.REVERSE|turn

    @staticmethod
    def _needs_hull_aim(bot, ai, goal):
        low, high = bot.gun.yaw_limits
        x,_,z = bot.pose.position
        bearing=wrap(math.atan2(goal[0]-x,goal[2]-z)-bot.pose.yaw)
        if high-low >= math.tau-.01:
            # Restore the front after a route/target change, but retain a
            # useful hull angle instead of chasing the turret's every turn.
            ai.combat_align=abs(bearing)>math.radians(20. if ai.combat_align else 50.)
            return ai.combat_align
        # Stop once the gun has a useful traverse margin. Casemates retain
        # hull aiming; turreted tanks do not chase every target-bearing change.
        return not min(low+.05,0.) <= bearing <= max(high-.05,0.)

    @staticmethod
    def _reset_maneuver(ai):
        ai.maneuver_goal=ai.maneuver_origin=None
        ai.maneuver_target=None
        ai.next_maneuver=ai.maneuver_stable_until=0.

    def _finish_maneuver(self, ai, now):
        ai.maneuver_goal=ai.maneuver_origin=None
        # Release the tracks early enough for the physical chassis and gun
        # to settle. No aim/reaction state or gun reload timer is changed.
        ai.maneuver_stable_until=now+1.2+(ai.entity_id%3)*.15
        ai.next_maneuver=max(ai.next_maneuver,now+2.8+(ai.entity_id%4)*.2)
        self.stats['combat_hold_ticks']+=1
        return 0

    def _maneuver_clear(self, bot, ai, point, now, *, start=None):
        nav=self.navigation_for(bot)
        self.stats['combat_corridor_checks']+=1
        return nav.clear(bot.pose.position if start is None else start,point,
            blocked=tuple(node for node,until in ai.route_bad_cells.items() if now<until),
            climb_edges=nav.actor_climb_edges.get(bot.entity_id),
            launch_costs=nav.actor_climb_costs.get(bot.entity_id))

    def observe_shot(self, shooter, now):
        shooter_ai = self.arena.training_bots.get(shooter.entity_id)
        if shooter_ai is not None:
            shooter_ai.last_shot_at = now
        if self.navigation is None:
            return
        for entity, ai in self.arena.training_bots.items():
            observer = self.arena.vehicles[entity]
            sighting = ai.known.get(shooter.entity_id)
            if (observer.alive and observer.team != shooter.team and shooter.entity_id in ai.visible
                    and sighting is not None and 0. <= now - sighting[1] <= .25
                    and not mad_games.concealed(shooter, observer.team)):
                key = (observer.team, shooter.entity_id)
                if self.danger_heatmap is not None and now >= self._next_shot_heat.get(key, -math.inf):
                    self.danger_heatmap.record_shot(observer.team, sighting[0], now)
                    self._next_shot_heat[key] = now + .5
                self.observed_shots[observer.team] = (shooter.entity_id, now)
                # Track estimated enemy reload from public gun spec (conservative 0.85x
                # for equipment/adrenaline; ignore clip inter-shot reloads).
                defn = getattr(shooter, 'definition', None)
                weapon = getattr(defn, 'weapon', None) if defn is not None else None
                base_reload = float(getattr(weapon, 'reload', 0.) or 0.)
                clip_size = int(getattr(shooter, 'clip_size', 1) or 1)
                if base_reload >= 2.5 and clip_size <= 1:
                    est = max(1.5, min(20., base_reload * .85))
                    self.enemy_reload_until[(observer.team, shooter.entity_id)] = now + est
                push = self.team_pushes.get(observer.team)
                if push is not None and push.target == shooter.entity_id:
                    self.team_pushes.pop(observer.team)

    def observe_death(self, victim, now):
        if self.danger_heatmap is not None:
            self.danger_heatmap.record_death(victim.team, victim.pose.position, now)
        # Respawns reuse entity IDs in Boss, Uprising and unlimited lives.
        for ai in self.arena.training_bots.values():
            if ai.entity_id == victim.entity_id:
                ai.reset_life()
            else:
                ai.bounces_on_target.pop(victim.entity_id, None)
                ai.forget_cloaked_target(victim.entity_id)
        for team, (entity, _) in tuple(self.observed_shots.items()):
            if entity == victim.entity_id:
                self.observed_shots.pop(team)
        for key in tuple(self.enemy_reload_until):
            if key[1] == victim.entity_id:
                self.enemy_reload_until.pop(key, None)
        for team, (owner, target, _) in tuple(self.finishers.items()):
            if victim.entity_id in (owner, target):
                self.finishers.pop(team)
        for team, push in tuple(self.team_pushes.items()):
            if victim.entity_id == push.target or victim.entity_id in push.goals:
                self.team_pushes.pop(team)

    def observe_bounce(self, shooter, target, now):
        ai = self.arena.training_bots.get(shooter.entity_id)
        if ai is None or not shooter.alive or shooter.team == target.team:
            return
        count = ai.recent_bounces(target.entity_id, now) + 1
        ai.bounces_on_target[target.entity_id] = (count, now)
        ai.weakspot_cache = None

    def _voice_push_role(self, bot, ai, now):
        """Coordinate team pushes using public ally HP/reload state and known enemy reloads.

        Returns 'vanguard' (healthy tank leads push), 'backline' (one-shot stays behind),
        or None (normal combat spacing).
        """
        a = self.arena
        hp_ratio = getattr(bot, 'health', 1000) / max(1., float(getattr(bot, 'max_health', 1000) or 1000))
        own_alive = 0
        enemy_alive = 0
        ally_needs_cover = False
        bx, _, bz = bot.pose.position
        for v in a.vehicles.values():
            if not v.alive:
                continue
            if v.team == bot.team:
                own_alive += 1
                if v.entity_id != bot.entity_id:
                    d = math.hypot(v.pose.position[0] - bx, v.pose.position[2] - bz)
                    if d <= 35.:
                        vhp = getattr(v, 'health', 1000) / max(1., float(getattr(v, 'max_health', 1000) or 1000))
                        v_long_cd = (getattr(v, 'reload_at', 0.) - now) >= 8.0
                        if vhp < .25 or v_long_cd:
                            ally_needs_cover = True
            else:
                enemy_alive += 1
        endgame_crush = (enemy_alive > 0 and (own_alive >= enemy_alive * 2 or (own_alive >= 4 and enemy_alive <= 2)))
        all_enemies_reloading = (
            bool(ai.visible)
            and all(self.enemy_reloading(bot.team, eid, now) >= 2.5 for eid in ai.visible)
        )
        if endgame_crush or all_enemies_reloading:
            if hp_ratio >= .55:
                return 'vanguard'
            if hp_ratio < .30:
                return 'backline'
        if ally_needs_cover and hp_ratio >= .60 and ai.vehicle_class in ('heavyTank', 'mediumTank'):
            return 'vanguard'
        return None

    def _enemy_looking_away(self, bot, target_id):
        """Return True if a visible enemy's barrel is turned >35 deg away from bot."""
        enemy = self.arena.vehicles.get(target_id)
        if enemy is None or not enemy.alive:
            return False
        gun = getattr(enemy, 'gun', None)
        if gun is None:
            return False
        bx, _, bz = bot.pose.position
        ex, _, ez = enemy.pose.position
        bearing_to_bot = math.atan2(bx - ex, bz - ez)
        enemy_barrel = wrap(enemy.pose.yaw + float(getattr(gun, 'yaw', 0.) or 0.))
        return abs(wrap(bearing_to_bot - enemy_barrel)) > .62

    def _threat_aiming_at_me(self, bot, target_id, now):
        """Return True when target is loaded (or nearly loaded) and pointing its barrel at bot."""
        if target_id is None:
            return False
        if self.enemy_reloading(bot.team, target_id, now) >= 1.2:
            return False
        return not self._enemy_looking_away(bot, target_id)

    def _vehicle_armor_profile(self, vehicle):
        """Cached (turret_side_mm, hull_side_mm, mass_kg, has_cupola, height_m) from public assets."""
        eid = vehicle.entity_id
        cached = self._armor_profile_cache.get(eid)
        if cached is not None:
            return cached
        defn = getattr(vehicle, 'definition', None)
        ai = self.arena.training_bots.get(eid)
        vcls = (getattr(ai, 'vehicle_class', None) if ai is not None
                else getattr(self.arena, 'player_vehicle_classes', {}).get(eid))
        mass = 0.
        if defn is not None:
            for part_name in ('hull', 'chassis', 'turret', 'gun', 'engine', 'fuel', 'radio'):
                comp = getattr(defn, part_name, None)
                if comp is not None:
                    mass += float(getattr(comp, 'mass', 0.) or 0.)
        if mass <= 100.:
            mass = {'heavyTank': 60000., 'mediumTank': 38000., 'lightTank': 18000., 'AT-SPG': 42000.}.get(vcls, 38000.)
        turret_side = 0.
        hull_side = 0.
        has_cupola = False
        height_m = 2.4
        world = getattr(self.arena, 'world', None)
        bounds_fn = getattr(world, '_component_bounds', None) if world is not None else None
        hull_low = (-1.3, 0.35, -2.2)
        hull_high = (1.3, 1.55, 2.2)
        turret_low = None
        turret_high = None
        if callable(bounds_fn):
            try:
                for part, low, high in bounds_fn(eid):
                    if part == 'hull':
                        hull_low, hull_high = low, high
                    elif part and part != 'hull' and 'track' not in part:
                        turret_low, turret_high = low, high
            except Exception:
                pass
        if turret_high is not None:
            height_m = float(turret_high[1])
            has_cupola = float(turret_high[1]) > float(hull_high[1]) + .25
        else:
            height_m = float(hull_high[1])
        assets_for = getattr(world, 'assets_for', None) if world is not None else None
        if callable(assets_for):
            try:
                assets = assets_for(eid)
                armor = getattr(assets, 'armor', None)
                if armor is not None and callable(getattr(armor, 'intersections', None)):
                    zero_pose = type(vehicle.pose)((0., 0., 0.), 0.)
                    hull_mid_y = .5 * (float(hull_low[1]) + float(hull_high[1]))
                    for hit in armor.intersections((6., hull_mid_y, 0.), (-1., 0., 0.), zero_pose, distance=8.):
                        if hit.thickness > 0. and not getattr(hit, 'external', False):
                            hull_side = float(hit.thickness)
                            break
                    if turret_low is not None and turret_high is not None:
                        tur_mid_y = .5 * (float(turret_low[1]) + float(turret_high[1]))
                        for hit in armor.intersections((6., tur_mid_y, 0.), (-1., 0., 0.), zero_pose, distance=8.):
                            if hit.thickness > 0. and not getattr(hit, 'external', False):
                                turret_side = float(hit.thickness)
                                break
            except Exception:
                pass
        if turret_side <= 0. and defn is not None and getattr(defn, 'turret', None) is not None:
            mat = defn.turret.material('armor_2')
            if mat is not None:
                turret_side = float(mat.thickness)
        if hull_side <= 0. and defn is not None and getattr(defn, 'hull', None) is not None:
            mat = defn.hull.material('armor_2')
            if mat is not None:
                hull_side = float(mat.thickness)
        profile = (turret_side, hull_side, mass, has_cupola, height_m)
        self._armor_profile_cache[eid] = profile
        return profile

    def observe_incoming_hit(self, victim, shooter, now, direction):
        """Use only the incoming shell bearing. A hit grants no sight or range."""
        if (shooter is None or victim.team == shooter.team or not victim.alive
                or getattr(self.arena, 'sense_match', None) is not None):
            return
        ai = self.arena.training_bots.get(victim.entity_id)
        if ai is None:
            return
        ai.last_hit_at = now
        is_visible_shooter = (shooter.entity_id in ai.visible
                              and not mad_games.concealed(shooter, victim.team))
        if not is_visible_shooter or shooter.entity_id != ai.target_id:
            ai.flank_hits = (ai.flank_hits + 1) if (now - ai.flank_hit_at <= 8.0) else 1
            ai.flank_hit_at = now
            if ai.flank_hits >= 2 and ai.difficulty in ('hard', 'unicum'):
                ai.next_cover_check = 0.
        if is_visible_shooter:
            # Prioritize a visible attacker who is actively shooting us from the flank/distance.
            ai.attacker_id = shooter.entity_id
            ai.attacker_until = now + 6.5
            if ai.difficulty in ('hard', 'unicum') and shooter.entity_id != ai.target_id:
                cur = self.arena.vehicles.get(ai.target_id) if ai.target_id is not None else None
                cur_hp = getattr(cur, 'health', None) if cur is not None else None
                cur_max = getattr(cur, 'max_health', 0) or 0 if cur is not None else 0
                cur_close_oneshot = (
                    cur is not None and cur.alive
                    and (math.dist(victim.pose.position, cur.pose.position) < 22.
                         or (cur_hp is not None and cur_max > 0 and cur_hp <= cur_max * .25))
                )
                if not cur_close_oneshot:
                    ai.target_id = shooter.entity_id
            return
        dx, _, dz = direction
        if not math.isfinite(math.hypot(dx, dz)) or math.hypot(dx, dz) < 1e-6:
            return
        vx, vy, vz = victim.pose.position
        bearing = math.atan2(-dx, -dz) + ai.blind_random.uniform(-.11, .11)
        # Mark the exposed approach, never the hidden shooter's live cell.
        approx = (vx + math.sin(bearing) * 40., vy, vz + math.cos(bearing) * 40.)
        if self.danger_heatmap is not None:
            self.danger_heatmap.record_shot(victim.team, approx, now, weight=1.6)
        if ai.difficulty != 'easy':
            ai.blind_threat = (approx, now + 4.5)
            self.stats['blind_reactions'] += 1

    def _push_ready(self, bot, ai, target, now):
        sighting = ai.known.get(target)
        motion = getattr(self.arena.world, 'motion', {}).get(bot.entity_id)
        if not (bot.alive and bot.entity_id not in getattr(self.arena, 'disabled_training_bots', ())
                and not self.traffic.immobilized(bot)
                and (motion is None or motion.grounded) and bot.entity_id not in self.traffic.by_entity
                and target in ai.visible and sighting is not None and now - sighting[1] <= .35
                and ai.cover_goal is None and ai.peek_origin is None
                and ai.passing is None and now >= ai.reverse_until
                and not ai.recovery_replan
                and bot.health >= (ai.personality.push_hp_ratio if hasattr(ai, 'personality') else .30) * bot.max_health):
            return False
        target_veh = self.arena.vehicles.get(target)
        t_hp = getattr(target_veh, 'health', None)
        t_max = getattr(target_veh, 'max_health', 0) or 0
        target_low = (target_veh is not None and target_veh.alive
                      and t_hp is not None and t_max > 0 and t_hp <= .35 * t_max)
        if target_low:
            return True
        tpos = sighting[0]
        enemies_near = sum(
            1 for enemy in ai.visible
            if enemy != target and (enemy not in ai.known or math.dist(tpos, ai.known[enemy][0]) <= 95.)
        )
        if enemies_near == 0:
            return True
        allies_near = sum(
            1 for other in self.arena.vehicles.values()
            if other.alive and other.team == bot.team and math.dist(tpos, other.pose.position) <= 105.
        )
        return allies_near > 1 + enemies_near

    def _update_team_pushes(self, now):
        for team, push in tuple(self.team_pushes.items()):
            if now >= push.end or not all(self._push_ready(self.arena.vehicles[e], self.arena.training_bots[e],
                                                          push.target, now) for e in push.goals):
                self.team_pushes.pop(team)
        if now < self.next_push_check:
            return
        self.next_push_check = now + .25
        for team, (target, fired) in tuple(self.observed_shots.items()):
            if now - fired > 2.5:
                self.observed_shots.pop(team)
                continue
            if team in self.team_pushes or now < self.push_cooldowns.get(team, 0.):
                continue
            movers, support = [], []
            for entity, ai in self.arena.training_bots.items():
                bot = self.arena.vehicles[entity]
                if (bot.team != team or not self._push_ready(bot, ai, target, now) or bot.ammo <= 0
                        or bot.reload_at > now + 1.75 or bot.burst_pending or bot.pump_times and not bot.clip
                        or self.orders.objective(bot, ai, now, target) is not None):
                    continue
                x, y, z = bot.pose.position
                tx, ty, tz = ai.known[target][0]
                span = math.hypot(tx - x, tz - z)
                if ai.vehicle_class == 'AT-SPG' and 24. <= span <= 125.:
                    origin = (x, y + bot.gun.TURRET[1] + bot.gun.GUN[1], z)
                    hit, = self.arena.world._static_rays([origin], [(tx, ty + ai.AIM_HEIGHT, tz)])
                    if hit[0] < 0 or hit[2] >= .999:
                        support.append(bot)
                if ai.vehicle_class not in ('heavyTank', 'mediumTank', 'lightTank') or not 24. <= span <= 115.:
                    continue
                bearing = math.atan2(tx - x, tz - z)
                movers.append((bot, ai, bearing, span))
            movers.sort(key=lambda item: (item[1].vehicle_class != 'heavyTank', item[3], item[0].entity_id))
            for lead, ai, bearing, _ in movers:
                if lead.reload_at > now + .45 or abs(wrap(bearing - lead.pose.yaw)) > .9:
                    continue
                x, y, z = lead.pose.position
                front = (x + 8. * math.sin(bearing), y, z + 8. * math.cos(bearing))
                if not self._maneuver_clear(lead, ai, front, now) or not self._traffic_corridor_clear(lead, front):
                    continue
                for wing, wing_ai, _, _ in movers:
                    if wing is lead or math.dist(wing.pose.position, lead.pose.position) > 55.:
                        continue
                    flank = self._find_firing_position(wing, wing_ai, target, now)
                    if (flank is None or math.dist(front, flank) < 9.
                            or abs(wrap(math.atan2(flank[0] - wing.pose.position[0],
                                                  flank[2] - wing.pose.position[2]) - wing.pose.yaw)) > 1.15):
                        continue
                    goals = {lead.entity_id: front, wing.entity_id: flank}
                    for guard in support:
                        if math.dist(guard.pose.position, lead.pose.position) <= 55.:
                            goals[guard.entity_id] = guard.pose.position
                            break
                    self.team_pushes[team] = TeamPush(target, now + .2, now + 5.0, goals)
                    self.push_cooldowns[team] = now + 8.
                    self.stats['team_pushes'] = self.stats.get('team_pushes', 0) + 1
                    break
                if team in self.team_pushes:
                    break

    def _drive_team_push(self, bot, ai, target, now, braking):
        push = self.team_pushes.get(bot.team)
        if push is None or push.target != target or bot.entity_id not in push.goals:
            return None
        if self.orders.objective(bot, ai, now, target) is not None:
            self.team_pushes.pop(bot.team, None)
            return None
        goal = push.goals[bot.entity_id]
        if math.dist(bot.pose.position, goal) <= 2.:
            return 0
        if not self._maneuver_clear(bot, ai, goal, now) or not self._traffic_corridor_clear(bot, goal):
            self.team_pushes.pop(bot.team, None)
            return None
        if now < push.start:
            return 0
        flags = ai.controls(bot.pose, goal, now, closing_speed=max(0., bot.speed),
                            braking_acceleration=braking, stop_distance=1.5)
        return self._avoid(bot, goal, flags, now)

    def _pitch_excess_at(self, bot, point, aim):
        """Estimate radians by which terrain slope + elevation exceeds gun pitch limits at point."""
        terrain = getattr(self.arena, 'terrain', None)
        height_fn = getattr(terrain, 'height', None) if terrain is not None else None
        pitch_fn = getattr(bot.gun, 'pitch_limits', None)
        if not callable(height_fn) or not callable(pitch_fn):
            return 0.
        px, _, pz = point
        dx, dz = aim[0] - px, aim[2] - pz
        dist = math.hypot(dx, dz)
        if dist < 2.:
            return 0.
        ux, uz = dx / dist, dz / dist
        try:
            h0 = float(height_fn(px, pz))
            h_ahead = float(height_fn(px + ux * 2.5, pz + uz * 2.5))
            h_back = float(height_fn(px - ux * 2.5, pz - uz * 2.5))
        except Exception:
            return 0.
        gun_h = float(getattr(bot.gun, 'TURRET', (0., 1.2, 0.))[1]) + float(getattr(bot.gun, 'GUN', (0., .3, 0.))[1])
        slope = math.atan2(h_ahead - h_back, 5.0)
        # Solbreaker pitch sign: positive = depression, negative = elevation.
        required = math.atan2((h0 + gun_h) - aim[1], dist) + slope
        low, high = pitch_fn(0.)
        if required > high - .02:
            return required - (high - .02)
        if required < low + .02:
            return (low + .02) - required
        return 0.

    def _find_firing_position(self, bot, ai, target, now, *, circle=None):
        nav = self.navigation_for(bot)
        x, _, z = bot.pose.position
        enemy = ai.known[target][0]
        dx, dz = enemy[0] - x, enemy[2] - z
        distance = math.hypot(dx, dz)
        if not 8. <= distance <= 210.:
            return None
        dx, dz = dx / distance, dz / distance
        side = 1 if bot.entity_id % 2 else -1
        pitch_sign = ai.pitch_limit_blocked(target, now)
        offsets = list(_FIRING_OFFSETS.get(ai.vehicle_class, _FIRING_OFFSETS['mediumTank']))
        if pitch_sign != 0:
            # On a slope/dune out of gun depression or elevation, try pushing
            # over the crest, backing onto flatter ground, or sliding sideways.
            offsets.extend(((7., 0.), (12., 0.), (-7., 0.), (-12., 0.), (7., 6.), (-6., 6.)))
        candidates = []
        seen_xy = set()
        for forward, lateral in offsets:
            lat_choices = (0.,) if lateral == 0. else (side * lateral, -side * lateral)
            for offset in lat_choices:
                px, pz = x + dx * forward + dz * offset, z + dz * forward - dx * offset
                key = (round(px, 1), round(pz, 1))
                if key in seen_xy:
                    continue
                seen_xy.add(key)
                if circle is not None and (
                        math.hypot(px - circle.position[0], pz - circle.position[2]) > circle.radius - 2.
                        or math.hypot(px - enemy[0], pz - enemy[2]) < ai.STOP_DISTANCE):
                    continue
                node = nav.node((px, 0., pz))
                if node is None:
                    continue
                point = (px, nav.point(node)[1], pz)
                if (self._maneuver_clear(bot, ai, point, now)
                        and self._traffic_corridor_clear(bot, point, leave_wreck=bool(pitch_sign))):
                    candidates.append(point)
        if not candidates:
            return None
        aim = ai.visible_points.get(target, (enemy[0], enemy[1] + ai.AIM_HEIGHT, enemy[2]))
        gun_height = bot.gun.TURRET[1] + bot.gun.GUN[1]
        starts = [(px, py + gun_height, pz) for px, py, pz in candidates]
        hits = self.arena.world._static_rays(starts, [aim] * len(starts))
        self.stats['perception_rays'] += len(candidates)
        clear = [point for point, hit in zip(candidates, hits) if hit[0] < 0 or hit[2] >= .999]
        if not clear:
            return None
        dh = self.danger_heatmap
        if pitch_sign != 0:
            scored = [(self._pitch_excess_at(bot, p, aim),
                       dh.heat(bot.team, p, now) if dh is not None else 0.,
                       math.dist(p, bot.pose.position), p) for p in clear]
            feasible = [row for row in scored if row[0] <= 0.]
            if not feasible and circle is not None:
                return None
            pool = feasible if feasible else scored
            return min(pool, key=lambda r: (r[0], r[1], r[2]))[3]
        if dh is None:
            return clear[0]
        return min(clear, key=lambda p: (dh.heat(bot.team, p, now), math.dist(p, bot.pose.position)))

    def _drive_bodyblock(self, bot, ai, target_id, now, braking):
        """Healthy heavy tanks step between a one-shot ally and a loaded enemy."""
        if (ai.difficulty == 'easy' or ai.vehicle_class != 'heavyTank'
                or self.navigation is None or target_id is None):
            return None
        hp_ratio = getattr(bot, 'health', 1000) / max(1., float(getattr(bot, 'max_health', 1000) or 1000))
        if hp_ratio < .55 or self.enemy_reloading(bot.team, target_id, now) >= 1.5:
            return None
        enemy = self.arena.vehicles.get(target_id)
        if enemy is None or not enemy.alive:
            return None
        bx, by, bz = bot.pose.position
        ex, _, ez = enemy.pose.position
        my_enemy_dist = math.hypot(ex - bx, ez - bz)
        if my_enemy_dist > 95.:
            return None
        best_goal = None
        best_dist = math.inf
        for ally in self.arena.vehicles.values():
            if not ally.alive or ally.team != bot.team or ally.entity_id == bot.entity_id:
                continue
            ahp = getattr(ally, 'health', 1000) / max(1., float(getattr(ally, 'max_health', 1000) or 1000))
            if ahp >= .28:
                continue
            ax, ay, az = ally.pose.position
            d_ally = math.hypot(ax - bx, az - bz)
            if d_ally > 22. or d_ally < 2.5:
                continue
            ae_dx, ae_dz = ex - ax, ez - az
            ae_dist = math.hypot(ae_dx, ae_dz)
            if ae_dist < 8. or ae_dist > my_enemy_dist + 12.:
                continue
            ux, uz = ae_dx / ae_dist, ae_dz / ae_dist
            pt = (ax + ux * 5.5, ay, az + uz * 5.5)
            d_pt = math.hypot(pt[0] - bx, pt[2] - bz)
            if d_pt < best_dist and d_pt <= 18.:
                if (self._maneuver_clear(bot, ai, pt, now)
                        and self._traffic_corridor_clear(bot, pt)):
                    best_dist = d_pt
                    best_goal = pt
        if best_goal is None:
            return None
        self.stats['bodyblock_ticks'] += 1
        if best_dist <= 2.2:
            bearing = math.atan2(ex - bx, ez - bz)
            err = wrap(bearing - bot.pose.yaw)
            return ai.RIGHT if err > .22 else ai.LEFT if err < -.22 else 0
        flags = ai.controls(bot.pose, best_goal, now, closing_speed=max(0., bot.speed),
                            braking_acceleration=braking, stop_distance=1.5)
        return self._avoid(bot, best_goal, flags, now)

    def _drive_ram(self, bot, ai, target_id, now, braking):
        """Opportunistic ram when heavy/fast mass advantage or finishing a low-HP target on reload."""
        if (ai.difficulty == 'easy' or ai.vehicle_class not in ('heavyTank', 'mediumTank')
                or self.navigation is None or target_id is None):
            return None
        hp_ratio = getattr(bot, 'health', 1000) / max(1., float(getattr(bot, 'max_health', 1000) or 1000))
        if hp_ratio < .35:
            return None
        target = self.arena.vehicles.get(target_id)
        if target is None or not target.alive or target_id not in ai.visible:
            return None
        bx, by, bz = bot.pose.position
        tx, ty, tz = target.pose.position
        dist = math.hypot(tx - bx, tz - bz)
        if not 3.5 <= dist <= 22. or abs(ty - by) > 2.5:
            ai.ram_until = 0.
            return None
        bearing = math.atan2(tx - bx, tz - bz)
        err = wrap(bearing - bot.pose.yaw)
        if abs(err) > math.radians(28.):
            return None
        _, _, my_mass, _, _ = self._vehicle_armor_profile(bot)
        _, _, target_mass, _, _ = self._vehicle_armor_profile(target)
        mass_ram = (my_mass >= target_mass * 1.45 and (bot.speed >= 6.5 or dist <= 13.))
        finish_ram = (
            getattr(target, 'health', 9999) <= 180
            and self._ready_at(bot) > now + 1.5
            and my_mass >= target_mass * .90
            and dist <= 15.
        )
        if not (mass_ram or finish_ram or now < ai.ram_until):
            return None
        if not self._maneuver_clear(bot, ai, (tx, ty, tz), now):
            ai.ram_until = 0.
            return None
        # Never ram through an ally.
        for ally in self.arena.vehicles.values():
            if not ally.alive or ally.team != bot.team or ally.entity_id == bot.entity_id:
                continue
            ax, _, az = ally.pose.position
            proj = (ax - bx) * math.sin(bearing) + (az - bz) * math.cos(bearing)
            if 0. < proj < dist:
                perp = abs((ax - bx) * math.cos(bearing) - (az - bz) * math.sin(bearing))
                if perp < 3.0:
                    ai.ram_until = 0.
                    return None
        if mass_ram or finish_ram:
            ai.ram_until = now + 1.6
        self.stats['ram_ticks'] += 1
        turn = ai.RIGHT if err > .06 else ai.LEFT if err < -.06 else 0
        return ai.FORWARD | turn

    def _drive_clinch(self, bot, ai, target_id, now, braking):
        """Close-quarters facehug (armored HTs) or sidehug (MT/LT pinning a casemate TD)."""
        if ai.difficulty == 'easy' or self.navigation is None or target_id is None:
            return None
        target = self.arena.vehicles.get(target_id)
        if target is None or not target.alive or target_id not in ai.visible:
            return None
        bx, by, bz = bot.pose.position
        tx, ty, tz = target.pose.position
        dist = math.hypot(tx - bx, tz - bz)
        if dist > 14.5 or abs(ty - by) > 2.2:
            return None
        hp_ratio = getattr(bot, 'health', 1000) / max(1., float(getattr(bot, 'max_health', 1000) or 1000))
        # Sidehug: MT/LT pins a casemate TD on its flank so it cannot traverse its hull.
        casemate = target.gun.yaw_limits[1] - target.gun.yaw_limits[0] < math.tau - .01
        if (ai.vehicle_class in ('lightTank', 'mediumTank') and casemate
                and hp_ratio >= .25 and abs(target.speed) <= 5.):
            sy, cy = math.sin(target.pose.yaw), math.cos(target.pose.yaw)
            # Pick whichever flank of the TD is closer to us.
            side_dot = (bx - tx) * cy - (bz - tz) * sy
            side = 1. if side_dot >= 0. else -1.
            pt = (tx + side * cy * 3.2, ty, tz - side * sy * 3.2)
            if self._maneuver_clear(bot, ai, pt, now):
                self.stats['clinch_ticks'] += 1
                if math.hypot(pt[0] - bx, pt[2] - bz) <= 1.8:
                    err = wrap(target.pose.yaw - bot.pose.yaw)
                    return ai.RIGHT if err > .18 else ai.LEFT if err < -.18 else 0
                flags = ai.controls(bot.pose, pt, now, closing_speed=max(0., bot.speed),
                                    braking_acceleration=braking, stop_distance=1.2)
                return self._avoid(bot, pt, flags, now)
        # Facehug: low/well-armored HT jams into a single close opponent to hide its LFP.
        if (ai.vehicle_class == 'heavyTank' and hp_ratio >= .35 and len(ai.visible) == 1
                and dist <= 11.5 and abs(target.speed) <= 4.5):
            my_tside, _, _, _, my_h = self._vehicle_armor_profile(bot)
            _, _, _, _, t_h = self._vehicle_armor_profile(target)
            if my_tside >= 100. or my_h <= t_h + .15:
                bearing = math.atan2(tx - bx, tz - bz)
                err = wrap(bearing - bot.pose.yaw)
                if abs(err) <= math.radians(38.) and self._maneuver_clear(bot, ai, (tx, ty, tz), now):
                    self.stats['clinch_ticks'] += 1
                    turn = ai.RIGHT if err > .08 else ai.LEFT if err < -.08 else 0
                    return ai.FORWARD | turn
        return None

    def _drive_circle_strafe(self, bot, ai, target_id, now, braking):
        """Light/medium tanks circle slow heavies and casemate TDs at close range."""
        hp = getattr(bot, 'health', None)
        max_hp = getattr(bot, 'max_health', None)
        if (ai.difficulty == 'easy' or ai.vehicle_class not in ('lightTank', 'mediumTank')
                or self.navigation is None
                or (hp is not None and max_hp and hp < .25 * max_hp)
                or bot.gun.yaw_limits[1] - bot.gun.yaw_limits[0] < math.tau - .01):
            return None
        target = self.arena.vehicles.get(target_id)
        if (target is None or target_id not in ai.visible or not target.alive
                or abs(target.speed) > 5. or getattr(bot, 'mad_cloaked', False)):
            return None
        target_cls = (getattr(self.arena.training_bots.get(target_id), 'vehicle_class', None)
                      or getattr(self.arena, 'player_vehicle_classes', {}).get(target_id))
        casemate = target.gun.yaw_limits[1] - target.gun.yaw_limits[0] < math.tau - .01
        if target_cls != 'heavyTank' and not (casemate and target_cls in ('AT-SPG', None)):
            return None
        x, y, z = bot.pose.position
        tx, ty, tz = ai.known[target_id][0]
        dist = math.hypot(tx - x, tz - z)
        if not 9. <= dist <= 34. or abs(ty - y) > min(4., dist * .25):
            return None
        dx, dz = (tx - x) / dist, (tz - z) / dist
        # Orbit tangentially around target at ~15 m radius, preferring safer flank
        dh = self.danger_heatmap
        best_pt = None
        best_score = math.inf
        best_dir = ai.circle_dir
        radial = max(-.45, min(.45, (dist - 15.) / 14.))
        for cdir in (ai.circle_dir, -ai.circle_dir):
            # Tangent vector + slight inward/outward correction toward 15 m orbit
            tx_v = cdir * dz + radial * dx
            tz_v = -cdir * dx + radial * dz
            tlen = max(1e-6, math.hypot(tx_v, tz_v))
            px = x + (tx_v / tlen) * 9.
            pz = z + (tz_v / tlen) * 9.
            node = self.navigation.node((px, 0., pz))
            if node is None:
                continue
            pt = (px, self.navigation.point(node)[1], pz)
            if not self._maneuver_clear(bot, ai, pt, now) or not self._traffic_corridor_clear(bot, pt):
                continue
            # A single open tangent can end at a wall. Check the next arc
            # segment, including the actor's uphill limits and known hulls.
            heading = math.atan2(tx_v, tz_v)
            exit_yaw = heading - cdir * .45
            end = (px + math.sin(exit_yaw) * 4.5, pt[1], pz + math.cos(exit_yaw) * 4.5)
            if (not self._maneuver_clear(bot, ai, end, now, start=pt)
                    or not self._traffic_corridor_clear(bot, end, start=pt)):
                continue
            heat = dh.heat(bot.team, pt, now) if dh is not None else 0.
            score = heat + .25 * abs(wrap(heading - bot.pose.yaw)) + (.35 if cdir != ai.circle_dir else 0.)
            if score < best_score:
                best_score = score
                best_pt = pt
                best_dir = cdir
            if now < ai.circle_until:
                break
        if best_pt is None:
            ai.circle_until = 0.
            return None
        if now >= ai.circle_until or best_dir != ai.circle_dir:
            ai.circle_until = now + .9
        ai.circle_dir = best_dir
        self.stats['circle_ticks'] += 1
        flags = ai.controls(bot.pose, best_pt, now, closing_speed=max(0., bot.speed),
                            braking_acceleration=braking, stop_distance=1.)
        return self._avoid(bot, best_pt, flags, now)

    def _drive_kite(self, bot, ai, threat, now, closing, braking):
        """TDs reverse away from close pushers while keeping front armor and gun on target."""
        if (ai.difficulty == 'easy' or ai.vehicle_class != 'AT-SPG'
                or self.navigation is None or self._in_clip(bot) or not bot.alive):
            return None
        x, y, z = bot.pose.position
        tx, ty, tz = threat
        dist = math.hypot(tx - x, tz - z)
        if (not 5. <= dist < 42. or abs(ty - y) > min(5., dist * .3)
                or dist > 18. and closing < .6 and now >= ai.kite_until):
            return None
        bearing = math.atan2(tx - x, tz - z)
        err = wrap(bearing - bot.pose.yaw)
        if abs(err) > math.radians(32.) or not bot.gun.yaw_limits[0] <= err <= bot.gun.yaw_limits[1]:
            return None
        speed = max(0., -bot.speed)
        stop = speed ** 2 / (2 * max(.5, braking * ai.BRAKING_SAFETY_FACTOR))
        clearance = max(6.5, stop + speed * ai.BRAKING_REACTION_SECONDS + 1.)
        for heading in (bot.pose.yaw, bearing) if abs(err) > .06 else (bot.pose.yaw,):
            rear = (x - math.sin(heading) * clearance, y, z - math.cos(heading) * clearance)
            if (not self._maneuver_clear(bot, ai, rear, now)
                    or not self._traffic_corridor_clear(bot, rear)):
                return None
        if closing >= .6:
            ai.kite_until = now + .65
        # Reverse steering in Arena is inverted: keep front pointed at threat while backing up
        turn = ai.LEFT if err > .06 else ai.RIGHT if err < -.06 else 0
        self.stats['kite_ticks'] += 1
        return ai.REVERSE | turn

    def _reposition_to_fire(self, bot, ai, target, now, braking, *, circle=None):
        move = ai.firing_position
        if move is not None and circle is not None and not circle.contains(move.goal):
            ai.firing_position = None
            return None
        pitch_sign = ai.pitch_limit_blocked(target, now)
        if move is None and (now < ai.next_firing_position or abs(bot.speed) > 1.5
                             or (not ai.firing_lane_blocked(target, now) and not pitch_sign)):
            return None
        if bot.reload_at or bot.burst_pending or bot.ammo <= 0 or bot.pump_times and not bot.clip:
            ai.firing_position = None
            return None
        nav = self.navigation_for(bot)
        if move is None:
            ai.next_firing_position = now + (2. if pitch_sign else 4.)
            point = self._find_firing_position(bot, ai, target, now, circle=circle)
            if point is None:
                return None
            ai.firing_position = FiringMove(point, now + 6., now + .35, nav.generation)
            ai.next_firing_position = now + (4. if pitch_sign else 12.)
            self.stats['firing_repositions'] += 1
        else:
            point = move.goal
            at_position = math.hypot(point[0] - bot.pose.position[0], point[2] - bot.pose.position[2]) <= 1.5
            if (now >= move.expires_at or at_position or ai.sighted is not None
                    or not self._traffic_corridor_clear(bot, point, leave_wreck=True)):
                ai.firing_position = None
                return 0
            if now >= move.check_at or move.generation != nav.generation:
                if not self._maneuver_clear(bot, ai, point, now):
                    ai.firing_position = None
                    return 0
                move.check_at = now + .35
                move.generation = nav.generation
        flags = ai.controls(bot.pose, point, now, closing_speed=max(0., bot.speed),
                            braking_acceleration=braking, stop_distance=.75)
        return self._avoid(bot, point, flags, now)

    def _drive_hull_down(self, bot, ai, threat, now, braking):
        """Hold a terrain crest when the ridge hides the hull while gun depression reaches the target."""
        if (ai.difficulty == 'easy' or ai.vehicle_class == 'AT-SPG'
                or ai.blocked_fire is not None
                or bot.gun.yaw_limits[1] - bot.gun.yaw_limits[0] < math.tau - .01):
            return None
        terrain = getattr(self.arena, 'terrain', None)
        height_fn = getattr(terrain, 'height', None) if terrain is not None else None
        pitch_fn = getattr(bot.gun, 'pitch_limits', None)
        if not callable(height_fn) or not callable(pitch_fn):
            return None
        bx, by, bz = bot.pose.position
        dx, dz = threat[0] - bx, threat[2] - bz
        dist = math.hypot(dx, dz)
        if dist < 35. or dist > 220.:
            return None
        # Need meaningful gun depression (>= ~5.7 deg) to work a ridge.
        # Solbreaker pitch convention: high_pitch > 0 is max depression.
        _, high_pitch = pitch_fn(getattr(bot.gun, 'yaw', 0.))
        if high_pitch < .10:
            return None
        ux, uz = dx / dist, dz / dist
        # Only engage hull-down when facing roughly toward the threat.
        fx, fz = math.sin(bot.pose.yaw), math.cos(bot.pose.yaw)
        if fx * ux + fz * uz < .55:
            return None
        try:
            h0 = float(height_fn(bx, bz))
            h_ahead = float(height_fn(bx + ux * 5.0, bz + uz * 5.0))
            h_back = float(height_fn(bx - ux * 5.0, bz - uz * 5.0))
        except Exception:
            return None
        crest_cover = h_ahead - h0
        # Ridge geometry: ground rises ahead (0.35..1.9m) blocking hull while turret clears it,
        # and we are not sitting at the bottom of a steep pit.
        if not (.35 <= crest_cover <= 1.9 and h0 >= h_back - .8):
            return None
        turret_h = float(getattr(bot.gun, 'TURRET', (0., 1.2, 0.))[1]) + float(getattr(bot.gun, 'GUN', (0., .3, 0.))[1])
        if crest_cover >= turret_h + .35:
            return None
        slope_pitch = math.atan2(h_ahead - h_back, 10.0)
        required_pitch = math.atan2((h0 + turret_h) - (threat[1] + 1.0), dist) + slope_pitch
        if required_pitch > high_pitch - .02:
            return None
        reloading = (bot.reload_at > now + 1.4 and getattr(bot, 'clip', 0) == 0)
        if reloading and crest_cover < 1.35:
            nav = self.navigation_for(bot)
            back_pt = (bx - ux * 5.0, h_back, bz - uz * 5.0)
            if nav is not None and nav.clear(bot.pose.position, back_pt):
                ai.hull_down_until = now + .6
                self.stats['hull_down_holds'] += 1
                return self._avoid(bot, back_pt, ai.REVERSE, now)
        if not reloading and crest_cover >= .45:
            ai.hull_down_until = now + .6
            self.stats['hull_down_holds'] += 1
            return 0
        return None

    def _fan_scan_180(self, bot, ai, now, reach=18.0):
        """Cast a 5-ray 180-degree forward fan (-80..+80 deg) to sense local open lanes."""
        cached = getattr(ai, 'fan_cache', None)
        if cached is not None and now < cached[0]:
            return cached[1]
        world = getattr(self.arena, 'world', None)
        rays_fn = getattr(world, '_static_rays', None) if world is not None else None
        if not callable(rays_fn):
            return ()
        bx, by, bz = bot.pose.position
        origin = (bx, by + 1.1, bz)
        angles = tuple(wrap(bot.pose.yaw + math.radians(deg)) for deg in (-80., -40., 0., 40., 80.))
        starts = [origin] * len(angles)
        ends = [(bx + math.sin(a) * reach, by + 1.1, bz + math.cos(a) * reach) for a in angles]
        hits = rays_fn(starts, ends)
        self.stats['perception_rays'] += len(angles)
        self.stats['fan_scans'] += 1
        result = tuple(
            (ang, reach if h[0] < 0 else max(0., float(h[2]) * reach))
            for ang, h in zip(angles, hits)
        )
        ai.fan_cache = (now + .55, result)
        return result

    def _crossfire_penalty(self, bot, target_id, point):
        """Reward positions at 50..115 deg from an ally focusing the same target; penalize stacking."""
        if target_id is None:
            return 0.
        a = self.arena
        target = a.vehicles.get(target_id)
        if target is None or not target.alive:
            return 0.
        tx, _, tz = target.pose.position
        px, pz = point[0] - tx, point[2] - tz
        plen = math.hypot(px, pz)
        if plen < 4.:
            return 0.
        px /= plen; pz /= plen
        best_cos = None
        for other_eid, other_ai in a.training_bots.items():
            if other_eid == bot.entity_id or other_ai.target_id != target_id:
                continue
            ally = a.vehicles.get(other_eid)
            if ally is None or not ally.alive or ally.team != bot.team:
                continue
            ax, az = ally.pose.position[0] - tx, ally.pose.position[2] - tz
            alen = math.hypot(ax, az)
            if alen < 4.:
                continue
            c = (px * ax + pz * az) / alen
            if best_cos is None or c > best_cos:
                best_cos = c
        if best_cos is None:
            return 0.
        if best_cos > .86:
            return .55   # stacked on the same firing line as ally
        if -.42 <= best_cos <= .64:
            return -.45  # crossfire angle (50..115 deg)
        return 0.

    def _drive_retreat(self, bot, ai, threat, now, braking):
        """Reverse out of a 1v2/1v3 ambush when outnumbered with no nearby ally support."""
        if ai.difficulty == 'easy' or ai.vehicle_class == 'AT-SPG' or len(ai.visible) < 2:
            return None
        nav = self.navigation_for(bot)
        if nav is None:
            return None
        a = self.arena
        vis_enemies = [
            v for eid in ai.visible
            if (v := a.vehicles.get(eid)) is not None and v.alive and v.team != bot.team
        ]
        n_vis = len(vis_enemies)
        if n_vis < 2:
            return None
        bx, by, bz = bot.pose.position
        reloading = bot.reload_at > now + 1.2 and getattr(bot, 'clip', 0) == 0
        under_focus = 0. <= now - getattr(ai, 'last_hit_at', -999.) <= 3.
        if not under_focus:
            # One supporter prevents a new retreat. Once moving, wait for
            # enough support to match the attackers before breaking off.
            continuing = now < ai.retreat_until
            needed = n_vis if continuing else 1
            for ally in a.vehicles.values():
                if ally.team != bot.team or not ally.alive or ally.entity_id == bot.entity_id:
                    continue
                x, _, z = ally.pose.position
                if math.hypot(x - bx, z - bz) <= 55.:
                    needed -= 1
                    if not needed:
                        return None
            if (not continuing and n_vis == 2 and not reloading
                    and getattr(getattr(ai, 'personality', None), 'name', 'brawler') == 'brawler'):
                hp = getattr(bot, 'health', 1000)
                if hp / max(1., float(getattr(bot, 'max_health', 1000) or 1000)) >= .65:
                    return None
        # Compute retreat direction away from the average visible enemy vector.
        ex = sum(v.pose.position[0] for v in vis_enemies) / n_vis
        ez = sum(v.pose.position[2] for v in vis_enemies) / n_vis
        dx, dz = bx - ex, bz - ez
        dist = math.hypot(dx, dz)
        if dist < 1.:
            return None
        base_ang = math.atan2(dx, dz)
        for delta in (0., .55, -.55):
            ang = base_ang + delta
            tx = bx + math.sin(ang) * 7.0
            tz = bz + math.cos(ang) * 7.0
            ty = a.terrain.height(tx, tz) if getattr(a, 'terrain', None) is not None else by
            back_pt = (tx, ty, tz)
            if nav.clear(bot.pose.position, back_pt):
                ai.retreat_until = now + 1.2
                self.stats['tactical_retreats'] += 1
                # Keep hull front roughly toward enemies while reversing
                # (Arena inverts turn sign when REVERSE is held, so flip LEFT/RIGHT).
                front_ang = math.atan2(ex - bx, ez - bz)
                err = wrap(front_ang - bot.pose.yaw)
                turn = ai.LEFT if err > .28 else ai.RIGHT if err < -.28 else 0
                return self._avoid(bot, back_pt, ai.REVERSE | turn, now)
        # If rear is blocked, use 180-deg fan scan to escape into the widest open flank lane.
        fan = self._fan_scan_180(bot, ai, now, reach=18.)
        if fan:
            enemy_ang = math.atan2(ex - bx, ez - bz)
            best_lane = max(
                fan,
                key=lambda row: (row[1] >= 10., abs(wrap(row[0] - enemy_ang)) * .4 + row[1] / 18.),
            )
            if best_lane[1] >= 7.:
                ang = best_lane[0]
                esc = (bx + math.sin(ang) * 9., by, bz + math.cos(ang) * 9.)
                if nav.clear(bot.pose.position, esc):
                    ai.retreat_until = now + 1.0
                    self.stats['tactical_retreats'] += 1
                    flags = ai.controls(bot.pose, esc, now, closing_speed=max(0., bot.speed),
                                        braking_acceleration=braking, stop_distance=1.)
                    # Against two guns a reloading heavy can finish
                    # squaring up instead of reversing yaw and thrust.
                    # Against a larger group keep the escape lane.
                    if (ai.vehicle_class == 'heavyTank' and reloading and n_vis == 2
                            and bot.flags & ai.REVERSE and flags & ai.FORWARD
                            and abs(bot.speed) <= ai.BRAKING_RELEASE_SPEED
                            and bot.flags & flags & (ai.LEFT | ai.RIGHT)
                            and all(not self._enemy_looking_away(bot, v.entity_id) for v in vis_enemies)):
                        err = wrap(enemy_ang - bot.pose.yaw)
                        if 0. < math.cos(err) < .55:
                            return ai.RIGHT if err > 0. else ai.LEFT
                    return self._avoid(bot, esc, flags, now)
        return None

    def _check_anti_stall(self, bot, ai, goal, holding, now, *, threshold=10.):
        """Nudge a motionless bot that hasn't moved >2.5m or fired out of a dead pocket."""
        if (holding or abs(getattr(bot, 'speed', 0.)) >= .6
                or now - getattr(ai, 'last_shot_at', -999.) < 8.):
            ai.stall_anchor = (bot.pose.position[0], bot.pose.position[2])
            ai.stall_since = now
            return None
        bx, by, bz = bot.pose.position
        if ai.stall_anchor is None or math.hypot(bx - ai.stall_anchor[0], bz - ai.stall_anchor[1]) > 2.5:
            ai.stall_anchor = (bx, bz)
            ai.stall_since = now
            return None
        elapsed = now - ai.stall_since
        if elapsed < threshold:
            return None
        # Reversing a casemate interrupts the gun's obstruction samples.
        # Let an imminent firing move finish its check within one stall interval.
        if (ai.target_id in ai.visible and elapsed < threshold + ai.STUCK_CHECK_SECONDS
                and bot.gun.yaw_limits[1] - bot.gun.yaw_limits[0] < math.tau - .01
                and now >= ai.next_firing_position):
            left = ai.BLOCKED_FIRE_SECONDS - ai.firing_lane_age(ai.target_id, now)
            if 0. < left <= ai.STUCK_CHECK_SECONDS:
                return None
        ai.clear_cover()
        ai.firing_position = None
        ai.next_firing_position = 0.
        ai.next_margin_check = 0.
        ai.patrol_index += 1
        if self.navigation is not None:
            self.navigation.cancel(bot.entity_id)
        ai.next_plan = 0.
        count = getattr(ai, 'anti_stall_count', 0) + 1
        ai.anti_stall_count = count
        turn = ai.RIGHT if (ai.entity_id + count) % 2 else ai.LEFT
        ai.stall_anchor = (bx, bz)
        ai.stall_since = now
        self.stats['anti_stalls'] += 1
        # At a dead end the only edge can lead back into the same pocket.
        # Let vehicles with room to manoeuvre use normal recovery instead.
        nav = self.navigation_for(bot)
        if nav is not None and nav.pocket_dead_end(nav.node(bot.pose.position)):
            exit_point = self._margin_escape(bot, ai, now, leave_pocket=True)
            if exit_point is not None:
                braking = self.arena._training_bot_braking_acceleration(bot)
                return self._drive_margin(bot, ai, exit_point, now, braking)
        # If rear is blocked, pivot toward the widest open lane instead of stalling on REVERSE->0.
        if self.navigation is not None and not self._rear_clear(bot, 1.5):
            fan = self._fan_scan_180(bot, ai, now, reach=14.)
            if fan:
                best_ang, best_dist = max(fan, key=lambda row: row[1])
                if best_dist >= 5.:
                    esc = (bx + math.sin(best_ang) * min(9., best_dist - 1.5),
                           by, bz + math.cos(best_ang) * min(9., best_dist - 1.5))
                    ai.passing = esc
                    ai.passing_until = now + 3.5
                    err = wrap(best_ang - bot.pose.yaw)
                    return ai.RIGHT if err > .1 else ai.LEFT if err < -.1 else ai.FORWARD
            ai.reverse_until = now + 1.1
            ai.recovery_turn = turn
            ai.recovery_replan = True
            return turn
        ai.reverse_until = now + 1.1
        ai.recovery_turn = turn
        ai.recovery_replan = True
        return self._avoid(bot, goal, ai.REVERSE | ai.recovery_turn, now)

    def _maneuver(self, bot, ai, threat, chosen, eligible, now, braking):
        """Short reload-time track inputs, independent of the global route.

        Only the visible threat and our own gun state are used. Static grid
        checks are cached briefly; nearby known hulls are checked every drive
        decision. No rays, nearest-node searches or A* requests are added.
        """
        nav=self.navigation_for(bot)
        if (not eligible or nav is None or now<ai.reverse_until or ai.recovery_replan
                or ai.passing is not None or bot.entity_id in self.traffic.by_entity):
            self._reset_maneuver(ai)
            return None
        x,y,z=bot.pose.position;tx,_,tz=threat
        distance=math.hypot(tx-x,tz-z)
        bearing=math.atan2(tx-x,tz-z)
        if not 12.<=distance<=160. or abs(wrap(bearing-bot.pose.yaw))>math.radians(28.):
            self._reset_maneuver(ai)
            return None
        if chosen!=ai.maneuver_target:
            self._reset_maneuver(ai)
            ai.maneuver_target=chosen
            ai.next_maneuver=now+.8+(ai.entity_id%4)*.15
        reload_left=bot.reload_at-now
        burst=self._in_clip(bot)
        if ai.maneuver_goal is not None:
            ox,_,oz=ai.maneuver_origin
            dx=math.sin(ai.maneuver_heading)*ai.maneuver_direction
            dz=math.cos(ai.maneuver_heading)*ai.maneuver_direction
            remaining=(ai.maneuver_goal[0]-x)*dx+(ai.maneuver_goal[2]-z)*dz
            lateral=abs((x-ox)*dz-(z-oz)*dx)
            speed=max(0.,bot.speed*ai.maneuver_direction*math.cos(bot.pose.yaw-ai.maneuver_heading))
            deceleration=max(.5,braking*ai.BRAKING_SAFETY_FACTOR)
            stopping=speed*speed/(2*deceleration)+speed*ai.BRAKING_REACTION_SECONDS
            if (burst or reload_left<=.75 or now>=ai.maneuver_until
                    or remaining<=.35+stopping or lateral>.75):
                return self._finish_maneuver(ai,now)
            if not self._traffic_corridor_clear(bot,ai.maneuver_goal):
                self.stats['combat_blocked']+=1
                return self._finish_maneuver(ai,now)
            if now>=ai.maneuver_check_at or ai.maneuver_generation!=nav.generation:
                if not self._maneuver_clear(bot,ai,ai.maneuver_goal,now):
                    self.stats['combat_blocked']+=1
                    return self._finish_maneuver(ai,now)
                ai.maneuver_check_at=now+.35
                ai.maneuver_generation=nav.generation
        else:
            if now<ai.maneuver_stable_until:
                self.stats['combat_hold_ticks']+=1
                return 0
            # Moving approaches already provide evasive motion. Keep short
            # bursts and a loaded gun's firing opportunity free of new jinks.
            if burst or reload_left<1.8 or abs(bot.speed)>1.5 or now<ai.next_maneuver:
                return None
            ai.next_maneuver=now+2.8+(ai.entity_id%4)*.2
            travel=2.4+(ai.entity_id%4)*.4
            side=1. if (ai.entity_id+ai.maneuver_step//2)%2 else -1.
            change=max(-.18,min(.18,wrap(bearing+side*.2-bot.pose.yaw)))
            heading=bot.pose.yaw+change
            preferred=1 if (ai.entity_id+ai.maneuver_step)%2 else -1
            for direction in (preferred,-preferred):
                point=(x+math.sin(heading)*travel*direction,y,
                       z+math.cos(heading)*travel*direction)
                if (not self._traffic_corridor_clear(bot,point)
                        or not self._maneuver_clear(bot,ai,point,now)):continue
                ai.maneuver_goal=point;ai.maneuver_origin=bot.pose.position
                ai.maneuver_heading=heading;ai.maneuver_direction=direction
                ai.maneuver_until=min(now+2.4,bot.reload_at-.75)
                ai.maneuver_check_at=now+.35;ai.maneuver_generation=nav.generation
                ai.maneuver_step+=1
                self.stats['combat_moves']+=1
                self.stats['combat_forward_moves' if direction>0 else 'combat_reverse_moves']+=1
                break
            else:
                self.stats['combat_blocked']+=1
                return None
        # Arena reverses steering while backing: invert the turn input so
        # both directions preserve the same modest, front-facing hull angle.
        error=wrap(ai.maneuver_heading-bot.pose.yaw)*ai.maneuver_direction
        turn=ai.RIGHT if error>.045 else ai.LEFT if error<-.045 else 0
        self.stats['combat_drive_ticks']+=1
        return (ai.FORWARD if ai.maneuver_direction>0 else ai.REVERSE)|turn

    def _traffic_size(self, bot):
        nav=self.navigation_for(bot)
        return nav.footprints.get(bot.entity_id,(nav.radius,nav.radius))

    def _corridor_clear(self, bot, start, end):
        nav=self.navigation_for(bot)
        mask=getattr(nav,'actor_climb_edges',{}).get(bot.entity_id)
        return nav.clear(start,end,climb_edges=mask) if mask is not None else nav.clear(start,end)

    def _prune_route_obstacles(self, bot, ai, now):
        ai.route_bad_cells={node:until for node,until in ai.route_bad_cells.items() if now<until}
        for node,(entity,point,was_alive) in tuple(ai.route_bad_owners.items()):
            other=self.arena.vehicles.get(entity)
            known=other is not None and (other.team==bot.team or entity in ai.visible
                                         or entity in ai.seen_obstacles)
            moved=known and ((other.pose.position[0]-point[0])**2
                            +(other.pose.position[2]-point[2])**2>self.navigation.cell**2)
            if moved or was_alive and (not known or not other.alive):
                ai.route_bad_cells.pop(node,None)
            if node not in ai.route_bad_cells:
                ai.route_bad_owners.pop(node,None)

    def _watch_route(self, bot, ai, goal, waypoint, remaining, now, *, attempted_forward=False):
        """Learn one short failed corridor after repeated attempts, per bot.

        Track travel and replanned route distances can improve while retrying
        the same slope. Keep a physical highwater in the accepted local course.
        """
        lease=self.traffic.leases.get(self.traffic.by_entity.get(bot.entity_id))
        if lease is not None and (lease.phase in ('backout','parking')
                                  or lease.phase=='parked' and lease.yielder==bot.entity_id):
            if ai.route_watch_pause_at is None:ai.route_watch_pause_at=now
            return False
        if not bot.flags&ai.FORWARD and not attempted_forward:return False
        nav=self.navigation_for(bot)
        x,_,z=bot.pose.position;dx,dz=waypoint[0]-x,waypoint[2]-z
        length=math.hypot(dx,dz)
        if length<1e-6:return False
        direction=(dx/length,dz/length)
        if ai.route_watch_pause_at is not None:
            if ai.route_watch_at is not None:ai.route_watch_at+=now-ai.route_watch_pause_at
            ai.route_watch_pause_at=None
        fresh=ai.route_watch_at is None or ai.route_watch_origin is None
        if not fresh:
            ax,az=ai.route_watch_direction
            # Adjacent waypoint jitter is not a new attempt. A different
            # corridor is accepted once the hull has actually turned into it.
            fresh=(ax*direction[0]+az*direction[1]<math.cos(ai.FORWARD_ANGLE)
                   and abs(wrap(math.atan2(dx,dz)-bot.pose.yaw))<=ai.FORWARD_ANGLE
                   and abs(wrap(math.atan2(ax,az)-bot.pose.yaw))>ai.FORWARD_ANGLE)
        progress=0. if fresh else ((x-ai.route_watch_origin[0])*ai.route_watch_direction[0]
                                  +(z-ai.route_watch_origin[1])*ai.route_watch_direction[1])
        if fresh or progress>=1.:
            ai.route_watch_goal=nav.node(waypoint);ai.route_watch_at=now
            ai.route_watch_origin=(x,z);ai.route_watch_direction=direction
            ai.route_watch_best=0.
            return False
        ai.route_watch_best=max(ai.route_watch_best,progress)
        jam_timeout = 10.
        if ai.route_watch_entity is not None:
            blocker = self.arena.vehicles.get(ai.route_watch_entity)
            if (blocker is not None and blocker.alive and blocker.team == bot.team
                    and abs(getattr(blocker, 'speed', 0.)) < .8):
                # Ban a jammed teammate's cells quickly so rear bots reroute around bottlenecks.
                jam_timeout = 2.5
        if now-ai.route_watch_at<jam_timeout:return False
        # A back-out or new lookahead can move away from the failed entry.
        ox,oz=ai.route_watch_origin;dx,dz=ai.route_watch_direction
        obstacle=ai.route_watch_obstacle or (ox+dx*nav.cell,0.,oz+dz*nav.cell)
        node=nav.node(obstacle)
        if node is None:return False
        z,x=divmod(node,nav.nx)
        for dz in (-1,0,1):
            for dx in (-1,0,1):
                xx,zz=x+dx,z+dz
                if 0<=xx<nav.nx and 0<=zz<nav.nz:
                    cell=zz*nav.nx+xx
                    ai.route_bad_cells[cell]=now+45.
                    entity=ai.route_watch_entity
                    if entity is None:
                        ai.route_bad_owners.pop(cell,None)
                    else:
                        ai.route_bad_owners[cell]=(entity,obstacle,self.arena.vehicles[entity].alive)
        while len(ai.route_bad_cells)>nav.MAX_BLOCKED_NODES:
            cell=next(iter(ai.route_bad_cells))
            ai.route_bad_cells.pop(cell)
            ai.route_bad_owners.pop(cell,None)
        ai.learned_corridors+=1;ai.route_watch_at=None
        ai.reverse_until=now+ai.REVERSE_SECONDS;ai.recovery_turn=0
        ai.recovery_replan=True;ai.recoveries+=1;ai.passing=None
        return True

    def _traffic_bounds(self, bot, other):
        width,length=self._traffic_size(bot);ow,ol=self._traffic_size(other)
        angle=other.pose.yaw-bot.pose.yaw
        sine,cosine=abs(math.sin(angle)),abs(math.cos(angle))
        return width+ow*cosine+ol*sine+.4,length+ol*cosine+ow*sine+.4

    def _traffic_corridor_clear(self, bot, goal, *, start=None, leave_wreck=False):
        """Check two local detours against known hulls, not only the map."""
        nav=self.navigation_for(bot);ai=self.arena.training_bots[bot.entity_id]
        x,y,z=bot.pose.position if start is None else start
        dx,dz=goal[0]-x,goal[2]-z
        length2=dx*dx+dz*dz
        own=(math.hypot(*self._traffic_size(bot)) if bot.entity_id in nav.footprints else nav.radius)
        for other in self.arena.vehicles.values():
            if other.entity_id==bot.entity_id:continue
            if (other.team!=bot.team and other.entity_id not in ai.visible
                    and other.entity_id not in ai.seen_obstacles):continue
            ox,oy,oz=other.pose.position
            if abs(oy-y)>=4.:continue
            fraction=max(0.,min(1.,((ox-x)*dx+(oz-z)*dz)/length2)) if length2 else 0.
            radius=(math.hypot(*self._traffic_size(other)) if other.entity_id in nav.footprints else nav.radius)
            # Match the tangent's .2 m margin; roundoff at its exact point
            # of tangency must not reject both otherwise clear candidates.
            clearance=own+radius+.2-1e-6
            if (ox-x-fraction*dx)**2 + (oz-z-fraction*dz)**2 < clearance*clearance:
                # A wreck can already overlap the conservative turning
                # circle. Permit only an outward leg ending fully clear.
                if (leave_wreck and not other.alive and fraction == 0.
                        and (ox-goal[0])**2 + (oz-goal[2])**2 >= clearance*clearance):
                    continue
                return False
        return True

    def _rear_clear(self, bot, distance=5.):
        nav=self.navigation_for(bot);ai=self.arena.training_bots[bot.entity_id]
        x,y,z=bot.pose.position;dx,dz=math.sin(bot.pose.yaw),math.cos(bot.pose.yaw)
        end=(x-dx*distance,y,z-dz*distance)
        if not self._corridor_clear(bot,bot.pose.position,end):
            # The rotating navigation disc can reject a cell occupied by a
            # valid oriented hull. Its grid cannot then also forbid every
            # recovery from that cell. Check the short rear corridor against
            # real geometry; the normal drivetrain still validates each move.
            node=nav.node(bot.pose.position)
            rays=getattr(self.arena.world,'_static_rays',None)
            if (node is None or nav.walkable.ravel()[node]
                    or nav.node(end) is None or rays is None):return False
            width=self._traffic_size(bot)[0]
            offsets=(-width,0.,width)
            hits=rays([(x+dz*d,y+.8,z-dx*d) for d in offsets],
                      [(end[0]+dz*d,y+.8,end[2]-dx*d) for d in offsets])
            self.stats['perception_rays']+=len(offsets)
            if any(h[0]>=0 and h[2]<.999 for h in hits):return False
        for other in self.arena.vehicles.values():
            if other.entity_id==bot.entity_id:continue
            if (other.team!=bot.team and other.entity_id not in ai.visible
                    and other.entity_id not in ai.seen_obstacles):continue
            ox,oy,oz=other.pose.position
            forward=(ox-x)*dx+(oz-z)*dz
            lateral=(ox-x)*dz-(oz-z)*dx
            width,length=self._traffic_bounds(bot,other)
            if abs(oy-y)<4. and -distance-length<forward<0 and abs(lateral)<width:return False
        return True

    def _drive_margin(self, bot, ai, point, now, braking):
        flags = ai.controls(bot.pose, point, now, closing_speed=abs(bot.speed),
                            braking_acceleration=braking, stop_distance=.5)
        return self._avoid(bot, point, flags, now)

    def _margin_escape(self, bot, ai, now, *, leave_pocket=False):
        """Leave a conservative disc margin toward the nearest clear walkable heading."""
        nav=self.navigation_for(bot);node=nav.node(bot.pose.position)
        # A patch of disconnected cells along the checked corridor is
        # not the end of the escape. Keep the original time limit.
        active = ai.margin_goal if now < ai.margin_until else None
        if node is None or (not leave_pocket and nav.has_exit(node, toward=active, actor=bot)):
            ai.margin_goal=None
            return None
        x,y,z=bot.pose.position
        if active is not None:
            return active
        ai.margin_goal=None
        if now<ai.next_margin_check:return None
        ai.next_margin_check=now+.5
        rays=getattr(self.arena.world,'_static_rays',None)
        if rays is None:return None
        width=self._traffic_size(bot)[0];offsets=(-width,0.,width)
        # Prefer the hull's current heading first; if blocked by a wall/rock,
        # fan out to the nearest unobstructed walkable cell so the bot doesn't freeze.
        ray_checks=0
        for delta in (0., .55, -.55, 1.15, -1.15, 1.85, -1.85, math.pi):
            heading=bot.pose.yaw+delta
            dx,dz=math.sin(heading),math.cos(heading)
            for distance in (nav.radius*2.,nav.radius*3.):
                end=(x+dx*distance,y,z+dz*distance);target=nav.node(end)
                if target is None or not nav.has_exit(target):continue
                if leave_pocket and not nav.formation_node(target):
                    continue
                end=(end[0],nav.point(target)[1],end[2])
                if not self._traffic_corridor_clear(bot,end):continue
                ray_checks+=1
                hits=rays([(x+dz*d,y+.8,z-dx*d) for d in offsets],
                    [(end[0]+dz*d,end[1]+.8,end[2]-dx*d) for d in offsets])
                self.stats['perception_rays']+=len(offsets)
                if any(h[0]>=0 and h[2]<.999 for h in hits):
                    if ray_checks>=3:return None
                    continue
                ai.margin_goal=end;ai.margin_until=now+3.
                ai.reverse_until=now;ai.recovery_replan=False
                ai.check_at=ai.check_position=ai.check_yaw=None
                ai.next_plan=0.
                return end
        return None

    def _local_approach(self, bot, ai, goal, stop, now, blocked):
        """Follow a short walkable leg while the global route is unavailable."""
        nav = self.navigation_for(bot)
        origin = bot.pose.position
        climb = nav.actor_climb_edges.get(bot.entity_id)
        course = ai.approach_ground
        if course is not None:
            point, destination, generation, exclusions = course
            if (math.hypot(goal[0] - destination[0], goal[2] - destination[2]) <= 8.
                    and generation == nav.generation and exclusions == blocked
                    and math.hypot(point[0] - origin[0], point[2] - origin[2]) > 2.):
                if now < ai.next_approach_check:
                    return point
                if nav.clear(origin, point, blocked=blocked, climb_edges=climb):
                    ai.next_approach_check = now + .5
                    return point
            ai.approach_ground = None
        if now < ai.next_approach_check:
            return None
        ai.next_approach_check = now + .5
        dx, dz = goal[0] - origin[0], goal[2] - origin[2]
        length = math.hypot(dx, dz)
        reach = min(18., length - stop)
        if reach < 3.:
            return None
        bearing = math.atan2(dx, dz)
        side = 1 if bot.entity_id % 2 else -1
        spans = (reach, 8.) if reach > 8. else (reach,)
        # Danger is transient and team-specific. Price only validated local
        # legs, leaving shared A* routes and their immutable cost policy intact.
        danger = self.danger_heatmap if ai.order_kind not in ('defend', 'capture') else None
        for span in spans:
            best, best_cost, best_cf = None, math.inf, 0.
            for offset in (0., side * .45, -side * .45, side * .9, -side * .9, side * 1.25, -side * 1.25):
                penalty = 2. * (1. - math.cos(offset))
                if penalty >= best_cost:
                    break
                heading = bearing + offset
                point = (origin[0] + math.sin(heading) * span, origin[1],
                         origin[2] + math.cos(heading) * span)
                if nav.clear(origin, point, blocked=blocked, climb_edges=climb):
                    heat = danger.heat(bot.team, point, now) if danger is not None else 0.
                    cf = (self._crossfire_penalty(bot, ai.target_id, point)
                          if ai.order_kind == 'combat' and ai.difficulty != 'easy' else 0.)
                    cost = penalty + min(1., heat * .25) + cf
                    if cost < best_cost:
                        best, best_cost = point, cost
                        best_cf = cf
            if best is not None:
                if best_cf < 0.:
                    self.stats['crossfire_moves'] += 1
                ai.approach_ground = best, goal, nav.generation, blocked
                return best
        return None

    def _avoid(self, bot, waypoint, flags, now):
        nav=self.navigation_for(bot)
        if nav is None:return flags
        x,y,z=bot.pose.position;dx,dz=math.sin(bot.pose.yaw),math.cos(bot.pose.yaw)
        ai=self.arena.training_bots[bot.entity_id]
        if not flags&TrainingBot.REVERSE:
            ai.route_watch_obstacle=None
            ai.route_watch_entity=None
        if now>=ai.passing_until:ai.passing=None
        if flags&TrainingBot.REVERSE:
            ai.passing=None
            speed=max(0.,-bot.speed)
            deceleration=max(.5,self.arena._training_bot_braking_acceleration(bot)*ai.BRAKING_SAFETY_FACTOR)
            distance=max(1.,speed*ai.BRAKING_REACTION_SECONDS+speed*speed/(2*deceleration))
            if self._rear_clear(bot,distance):
                return flags
            return flags&(TrainingBot.LEFT|TrainingBot.RIGHT)
        if not flags&TrainingBot.FORWARD and ai.passing is None:return flags
        radius=nav.radius
        deceleration=max(.5,self.arena._training_bot_braking_acceleration(bot)*ai.BRAKING_SAFETY_FACTOR)
        # A head-on pair needs turning room for both hulls, not merely one
        # stationary-obstacle braking distance. Begin the pass before the
        # combined closing speed consumes that room.
        braking_distance=abs(bot.speed)*ai.BRAKING_REACTION_SECONDS+bot.speed**2/(2*deceleration)
        horizon=max(radius*6.,braking_distance+radius*2)
        route_distance=math.hypot(waypoint[0]-x,waypoint[2]-z)
        nearest = None
        following = None
        for other in self.arena.vehicles.values():
            if other.entity_id==bot.entity_id:continue
            if (other.team!=bot.team and other.entity_id not in ai.visible
                    and other.entity_id not in ai.seen_obstacles):continue
            ox,oy,oz=other.pose.position
            if abs(oy-y)>4.:continue
            # Neither a crossing nor a static obstruction can affect the
            # pass outside this interval. Delay projecting the two hulls.
            forward = (ox-x)*dx + (oz-z)*dz
            if forward <= 0.:
                continue
            along = other.speed * (math.sin(other.pose.yaw)*dx + math.cos(other.pose.yaw)*dz)
            approaching = max(0., -along)
            if forward >= horizon + approaching:
                continue
            lateral = (ox-x)*dz - (oz-z)*dx
            width, length = self._traffic_bounds(bot, other)
            # A tangent around the present hull can cut across a moving ally.
            # Check its signed velocity (including reverse) when our noses
            # first overlap, while we still have room to brake.
            if (other.team == bot.team and other.alive and bot.speed > .5 and abs(other.speed) > .5
                    and bot.speed > along):
                across = other.speed * math.sin(other.pose.yaw - bot.pose.yaw)
                entry = max(0., forward - length) / (bot.speed - along)
                if (abs(across) > .5 and entry <= braking_distance / bot.speed
                        and abs(lateral + entry * across) < width):
                    if following is None or (forward, other.entity_id) < following:
                        following = forward, other.entity_id
                    continue
            # The route may turn before a distant hull. Do not demand a
            # straight passing corridor beyond the current route segment.
            # Retain room for both hulls, braking and an oncoming vehicle.
            reach=min(horizon,route_distance+length+braking_distance)
            if forward < reach + approaching and abs(lateral) < width:
                # Let a stalled detour reach its bend before braking for a
                # known wreck beyond it. Only trust the current order's route.
                if (not other.alive and ai.route_bad_cells and ai.passing is None
                        and ai.route_watch_at is not None and ai.route_watch_pause_at is None
                        and now - ai.route_watch_at >= ai.STUCK_CHECK_SECONDS
                        and bot.entity_id not in self.traffic.by_entity
                        and forward > max(length + 2., route_distance) + braking_distance
                        and ai.route_kind == ai.order_kind and ai.route_watch_goal == nav.node(waypoint)):
                    route = nav.searches.get(bot.entity_id)
                    if (route is not None and route.path and route.generation == nav.generation
                            and nav.node(other.pose.position) in route.blocked):
                        continue
                # The long head-on horizon used to send a whole column into
                # passing and back-out leases at spawn. Keep a braking gap
                # behind a moving ally. A stopped leader can still be passed.
                if (ai.passing is None and other.alive and other.team == bot.team
                        and other.speed >= -.25 and not other.flags & ai.REVERSE
                        and math.cos(other.pose.yaw - bot.pose.yaw) > .65):
                    if forward > length + braking_distance + 2.:
                        continue
                    if other.speed > .5 or other.flags & ai.FORWARD:
                        if following is None or (forward, other.entity_id) < following:
                            following = forward, other.entity_id
                        continue
                rank = forward, other.entity_id
                if nearest is None or rank < nearest:
                    nearest = rank
                    clearance_length = length + .6
        if following is not None and (nearest is None or following < nearest):
            ai.route_watch_entity = following[1]
            ai.route_watch_obstacle = self.arena.vehicles[following[1]].pose.position
            ai.check_at = ai.check_position = ai.check_yaw = None
            return flags & ~ai.FORWARD
        if nearest is None and ai.passing is None:
            return flags
        self.stats['avoidance'] += 1
        if nearest is not None:
            other = self.arena.vehicles[nearest[1]]
            ai.route_watch_entity = other.entity_id
            ai.route_watch_obstacle = other.pose.position
        # Prefer the normal right-hand pass. A wall on that side must not
        # hide a usable left corridor around a stationary vehicle or wreck.
        if ai.passing is None:
            if now<ai.next_pass_check:return flags&~TrainingBot.FORWARD
            ai.next_pass_check=now+1.
            obstacle = other.pose.position
            separation=math.hypot(obstacle[0]-x,obstacle[2]-z)
            sizes=nav.footprints
            clearance=(math.hypot(*self._traffic_size(bot))+math.hypot(*self._traffic_size(other))+.2
                       if bot.entity_id in sizes and other.entity_id in sizes else radius*2+.8)
            if separation<=clearance:
                # A point behind the other hull cannot be reached safely
                # from inside this turning margin. Make room first.
                if self.traffic.request(bot,other,now):
                    override=self.traffic.controls(bot,ai,now)
                    if override is not None:return override
                ai.reverse_until=now+ai.REVERSE_SECONDS
                ai.recovery_turn=0
                ai.recovery_replan=True;ai.recoveries+=1
                return self._avoid(bot,waypoint,ai.REVERSE,now)
            bearing=math.atan2(obstacle[0]-x,obstacle[2]-z)
            travel=min(40.,separation+radius+2.)
            for direction in (1.,-1.):
                tangent=bearing+direction*math.asin(clearance/separation)
                side=(x+math.sin(tangent)*travel,y,z+math.cos(tangent)*travel)
                if self._corridor_clear(bot,bot.pose.position,side) and self._traffic_corridor_clear(bot,side):
                    # Taking the other lane against an oncoming ally would
                    # conflict with its own right-hand pass. Let one wait.
                    if (direction<0 and math.cos(other.pose.yaw-bot.pose.yaw)<-.5
                            and (abs(other.speed)>.3 or other.flags&TrainingBot.FORWARD)
                            and self.traffic.request(bot,other,now)):
                        override=self.traffic.controls(bot,ai,now)
                        if override is not None:return override
                    ai.passing=side;ai.passing_until=now+8.
                    break
            if ai.passing is None:
                if self.traffic.request(bot,other,now):
                    override=self.traffic.controls(bot,ai,now)
                    if override is not None:return override
                return flags&~TrainingBot.FORWARD
        side=ai.passing
        if math.hypot(side[0]-x,side[2]-z)<3.:
            ai.passing=None;return flags
        if self._corridor_clear(bot,bot.pose.position,side):
            # A teammate may have stopped on the old tangent to cap or
            # pull aside for oncoming traffic. At crawling speeds a yielder
            # can still clear the lane. If stopping takes more than half
            # a hull length, release the tangent before reaching it.
            if nearest is not None and other.team == bot.team and other.alive and abs(other.speed) < .5:
                capture = getattr(self.arena, 'base_capture', None)
                scoring = (capture is not None and not capture.blocked
                           and capture.points.get(other.entity_id, 0.) >= 1.)
                lease = self.traffic.leases.get(self.traffic.by_entity.get(other.entity_id))
                parking = (lease is not None and lease.yielder == other.entity_id
                           and lease.owner != bot.entity_id and lease.phase in ('parking', 'parked')
                           and math.cos(other.pose.yaw - bot.pose.yaw) < -.5
                           and braking_distance > self._traffic_size(bot)[1])
                if ((scoring or parking)
                        and math.hypot(side[0] - other.pose.position[0], side[2] - other.pose.position[2])
                        < radius + self.navigation_for(other).radius):
                    ai.passing = None
                    return flags & ~ai.FORWARD
            error=wrap(math.atan2(side[0]-x,side[2]-z)-bot.pose.yaw)
            safe = nearest is None or nearest[0] > clearance_length
            # The ordinary steering dead zone can stop a close tangent turn
            # just before it gains clearance, leaving both tracks idle.
            deadzone=.12 if safe else .02
            turn=TrainingBot.RIGHT if error>deadzone else TrainingBot.LEFT if error<-deadzone else 0
            # Keep braking through a long stop if the hull would coast
            # up a blocked bank or a teammate starts to back into the lane.
            if (not flags and ai.braking and bot.speed > 0.
                    and braking_distance > 2. * self._traffic_size(bot)[1]):
                if nearest is None:
                    stop = nav.node((x + dx*braking_distance, y, z + dz*braking_distance))
                    risk = (stop is not None and not nav.walkable.flat[stop]
                            and nav.point(stop)[1] > y
                            and abs(bot.pose.roll) > nav.actor_slopes.get(bot.entity_id, nav.slope))
                else:
                    # A continuing turn still carries the hull around the
                    # obstruction. A straight run closes the gap instead.
                    risk = (not turn and other.team == bot.team and other.alive and other.flags & ai.REVERSE
                            and abs(other.speed) < .5 and nearest[0] < braking_distance)
                if risk:
                    ai.passing = None
                    return flags
            return turn | (ai.FORWARD if safe and abs(error) < .65 else 0)
        # Yield before contact if the passing side has no terrain clearance.
        ai.passing=None
        return flags&~TrainingBot.FORWARD

    @staticmethod
    def _travel_aim(bot, ai, now):
        # Combat (including the finite last-seen point) owns the gun. Do not
        # change its aim sampling, reaction timer or normal traverse limits.
        low,high=bot.gun.yaw_limits
        if (ai.target_id is not None or high-low < math.tau-.01
                or ai.blind_threat is not None and now < ai.blind_threat[1]):
            ai.travel_look=0.
            ai.travel_look_at=now
            ai.travel_look_active=False
            return
        reversing=bool(bot.flags&ai.REVERSE) or bot.speed < -.4
        turn=(bool(bot.flags&ai.RIGHT)-bool(bot.flags&ai.LEFT)) if not reversing else 0
        scan_pitch = 0.
        # Pre-aim toward the nearest recent known contact (<=12s) within +-105 deg
        # like a player holding a corner; otherwise scan left/right naturally
        # without letting small hull steering adjustments snap the turret back.
        pre_aim = None
        if ai.known:
            bx, _, bz = bot.pose.position
            best_d2 = math.inf
            for _, (kpos, kstamp) in ai.known.items():
                if 0. <= now - kstamp <= 12.:
                    d2 = (kpos[0] - bx) ** 2 + (kpos[2] - bz) ** 2
                    if 16. < d2 < best_d2:
                        rel = wrap(math.atan2(kpos[0] - bx, kpos[2] - bz) - bot.pose.yaw)
                        if abs(rel) <= 1.83:
                            best_d2 = d2
                            pre_aim = rel
        if pre_aim is not None:
            wanted = pre_aim
            scan_pitch = 0.
        else:
            if now >= getattr(ai, 'scan_until', 0.):
                seq = getattr(ai, 'scan_seq', 0) + 1
                ai.scan_seq = seq
                step = seq * 13 + ai.entity_id * 17
                h = ((step * 2654435761) & 0xFFFFFFFF) / 4294967296.
                h2 = (((step + 7) * 2246822519) & 0xFFFFFFFF) / 4294967296.
                h3 = (((step + 19) * 3266489917) & 0xFFFFFFFF) / 4294967296.
                stationary = abs(getattr(bot, 'speed', 0.)) < .8
                if h < .24:
                    ai.scan_angle = (h2 - .5) * math.radians(14.)
                else:
                    prev_side = 1. if getattr(ai, 'scan_angle', 0.) >= 0. else -1.
                    side = -prev_side if h < .78 else prev_side
                    lo_deg, hi_deg = (30., 65.) if stationary else (26., 52.)
                    ai.scan_angle = side * math.radians(lo_deg + (hi_deg - lo_deg) * h2)
                ai.scan_pitch = math.radians(-3.0 + 7.5 * h3)
                ai.scan_until = now + ((1.8 + 1.8 * h2) if stationary else (1.5 + 1.7 * h2))
            wanted = getattr(ai, 'scan_angle', 0.)
            scan_pitch = getattr(ai, 'scan_pitch', 0.)
            if turn and abs(wanted) < math.radians(10.):
                wanted = turn * ai.TRAVEL_LOOK_ANGLE
        dt=1/15 if ai.travel_look_at is None else max(0.,min(.25,now-ai.travel_look_at))
        ai.travel_look_at=now
        if not wanted and not ai.travel_look_active:return
        # Secondary motion follows the real drive intent. A damped command
        # eases in/out and cannot snap across when a route changes turn side;
        # GunAim.tick still performs all actual angular movement at XML rates.
        tau=ai.TRAVEL_LOOK_ENTER_SECONDS if wanted else ai.TRAVEL_LOOK_RELEASE_SECONDS
        change=(wanted-ai.travel_look)*dt/(tau+dt)
        limit=ai.TRAVEL_LOOK_RATE*dt
        ai.travel_look+=max(-limit,min(limit,change))
        if not wanted and abs(ai.travel_look)<.0005:ai.travel_look=0.
        ai.travel_look_active=bool(wanted or ai.travel_look)
        x,y,z=bot.pose.position
        angle=bot.pose.yaw+ai.travel_look
        pitch_offset = math.tan(scan_pitch) * 40. if not turn else 0.
        bot.gun.set_point((x+math.sin(angle)*40.,y+bot.gun.TURRET[1]+bot.gun.GUN[1]+pitch_offset,
                           z+math.cos(angle)*40.),False)

    def _decide(self, bot, ai, now):
        self._drive(bot,ai,now)
        self._travel_aim(bot,ai,now)

    def _finisher_target(self, bot, ai, candidates, chosen, now):
        focus = self.finishers.get(bot.team)
        if focus is not None:
            owner, target, expires = focus
            if now >= expires:
                self.finishers.pop(bot.team)
            elif owner != bot.entity_id:
                return chosen
            elif target in ai.visible and any(eid == target for eid, _ in candidates):
                return target
            else:
                self.finishers.pop(bot.team)
        if (chosen not in ai.visible or len(candidates) < 2
                or now < self.next_finisher_check.get(bot.team, 0.)
                or bot.reload_at > now + 1. or bot.ammo <= 0 or bot.burst_pending
                or bot.pump_times and not bot.clip):
            return chosen
        shell = self.arena.shell_for(bot)
        if shell is None or shell.damage <= 0. or self.arena.gun_destroyed(bot):
            return chosen
        vehicles = self.arena.vehicles
        if vehicles[chosen].health <= shell.damage:
            return chosen
        x, _, z = bot.pose.position
        distances = {eid: math.hypot(point[0] - x, point[2] - z)
                     for eid, point in candidates if eid in ai.visible}
        current_range = distances[chosen]
        if current_range < 16.:
            return chosen
        limit = min(shell.max_distance, self.FINISHER_RANGE, 1.65 * current_range + 15.)
        chances = [(distance, eid) for eid, distance in distances.items()
                   if eid != chosen and distance <= limit and vehicles[eid].health <= shell.damage]
        if not chances:
            return chosen
        self.next_finisher_check[bot.team] = now + self.FINISHER_RETRY_SECONDS
        if ai.finisher_random.random() >= self.FINISHER_CHANCE:
            return chosen
        _, target = min(chances)
        self.finishers[bot.team] = (bot.entity_id, target, now + self.FINISHER_FOCUS_SECONDS)
        self.stats['finisher_switches'] += 1
        return target

    def _drive_route_exit(self, bot, ai, now):
        """Finish one accepted short detour before changing noncombat orders."""
        if ai.route_exit is None:return False
        search,point=ai.route_exit;nav=self.navigation_for(bot)
        distance=math.hypot(point[0]-bot.pose.position[0],point[2]-bot.pose.position[2])
        added=any(now<until and node not in search.blocked
                  for node,until in ai.route_bad_cells.items())
        if (not 1.<distance<=nav.cell*nav.JOIN_RINGS or search.generation!=nav.generation or added
                or ai.recovery_replan or now<ai.reverse_until
                or nav._segment_effort(bot.pose.position,point,blocked=search.blocked,
                    climb_edges=search.climb_edges,allow_blocked_start=True) is None):
            ai.route_exit=None
            return False
        flags=ai.controls(bot.pose,point,now,closing_speed=abs(bot.speed),
            braking_acceleration=self.arena._training_bot_braking_acceleration(bot),stop_distance=.5)
        bot.flags=self._avoid(bot,point,flags,now)
        if self._watch_route(bot,ai,ai.order_goal,point,distance,now,
                             attempted_forward=bool(flags&ai.FORWARD)):
            bot.flags=self._avoid(bot,point,ai.REVERSE,now)
        if ai.recovery_replan or ai.passing is not None:ai.route_exit=None
        return True

    def _weakspot_aim_origin(self, bot, ai, target_id, origin, now):
        """Sample up to 6 points on a visible target's ArmorModel to pick the thinnest effective plate."""
        max_range = 140. if ai.difficulty == 'unicum' else 95.
        dist = math.dist(bot.pose.position, origin)
        if dist < 4. or dist > max_range:
            return None
        cached = getattr(ai, 'weakspot_cache', None)
        if cached is not None and cached[0] == target_id and now < cached[1]:
            off = cached[2]
            return (origin[0] + off[0], origin[1] + off[1], origin[2] + off[2]) if off is not None else None
        world = getattr(self.arena, 'world', None)
        assets_for = getattr(world, 'assets_for', None) if world is not None else None
        if not callable(assets_for):
            return None
        target = self.arena.vehicles.get(target_id)
        if target is None or not target.alive:
            return None
        try:
            assets = assets_for(target_id)
        except Exception:
            return None
        armor = getattr(assets, 'armor', None)
        if armor is None or not callable(getattr(armor, 'intersections', None)):
            return None
        shell = self.arena.shell_for(bot) if hasattr(self.arena, 'shell_for') else None
        if shell is None:
            return None
        power_fn = getattr(shell, 'power', None)
        if callable(power_fn):
            pen = float(power_fn(dist))
        else:
            raw_pen = getattr(shell, 'penetration', 0.)
            pen = float(raw_pen[0] if isinstance(raw_pen, (tuple, list)) and raw_pen else (raw_pen or 0.))
        if pen <= 0.:
            return None
        # Build 6 deterministic candidate points in target-local space from public bounds.
        hull_low = (-1.3, 0.35, -2.2)
        hull_high = (1.3, 1.55, 2.2)
        turret_high_y = None
        bounds_fn = getattr(world, '_component_bounds', None)
        if callable(bounds_fn):
            for part, low, high in bounds_fn(target_id):
                if part == 'hull':
                    hull_low, hull_high = low, high
                elif part and part != 'hull' and 'track' not in part:
                    turret_high_y = float(high[1])
        h_span = max(.4, float(hull_high[1]) - float(hull_low[1]))
        half_x = max(.6, .5 * (float(hull_high[0]) - float(hull_low[0])))
        front_z = float(hull_high[2])
        mid_y = float(hull_low[1]) + .52 * h_span
        lgp_y = float(hull_low[1]) + .22 * h_span
        ufp_y = float(hull_low[1]) + .78 * h_span
        local_candidates = [
            (0., mid_y, 0., 0.0, False),                          # center baseline
            (0., lgp_y, front_z * .82, 0.06, False),              # lower glacis plate
            (0., ufp_y, front_z * .45, 0.04, False),              # upper hull
            (-half_x * .62, mid_y, 0., 0.08, False),              # left side/cheek
            (half_x * .62, mid_y, 0., 0.08, False),               # right side/cheek
        ]
        if turret_high_y is not None and turret_high_y > float(hull_high[1]) + .25:
            local_candidates.append((0., turret_high_y - .12, 0., 0.14, False))  # cupola / turret roof
        tracks = getattr(target, 'tracks', None)
        already_tracked = bool(tracks and any(getattr(t, 'broken', False) for t in tracks.values()))
        want_track_shot = False
        if (not already_tracked and dist <= 105. and abs(getattr(target, 'speed', 0.)) >= 3.5):
            allies_on_target = sum(
                1 for other_eid, other_ai in self.arena.training_bots.items()
                if (other_eid != bot.entity_id and other_ai.target_id == target_id
                    and target_id in other_ai.visible
                    and self.arena.vehicles[other_eid].team == bot.team
                    and self.arena.vehicles[other_eid].alive)
            )
            if allies_on_target >= 1 or dist <= 35.:
                want_track_shot = True
                local_candidates.append((-half_x * .92, lgp_y, front_z * .72, 0.10, True))
                local_candidates.append((half_x * .92, lgp_y, front_z * .72, 0.10, True))
        tyaw = target.pose.yaw
        sy, cy = math.sin(tyaw), math.cos(tyaw)
        tx, ty, tz = target.pose.position
        bx, by, bz = bot.pose.position
        gun_h = float(getattr(bot.gun, 'TURRET', (0., 1.2, 0.))[1]) + float(getattr(bot.gun, 'GUN', (0., .3, 0.))[1])
        ray_origin = (bx, by + gun_h, bz)
        t_gun = getattr(target, 'gun', None)
        t_turret_yaw = float(getattr(t_gun, 'yaw', 0.) or 0.)
        t_gun_pitch = float(getattr(t_gun, 'pitch', 0.) or 0.)
        movable_state = getattr(target, 'movable_armor_state', None)
        best_score = math.inf
        best_offset = None
        best_effective = None
        best_is_track = False
        for lx, ly, lz, center_bias, is_track in local_candidates:
            wx = tx + lx * cy + lz * sy
            wy = ty + ly
            wz = tz - lx * sy + lz * cy
            dx, dy, dz = wx - ray_origin[0], wy - ray_origin[1], wz - ray_origin[2]
            ray_len = math.sqrt(dx * dx + dy * dy + dz * dz)
            if ray_len < 1e-4:
                continue
            direction = (dx / ray_len, dy / ray_len, dz / ray_len)
            try:
                hits = armor.intersections(
                    ray_origin, direction, target.pose,
                    turret_yaw=t_turret_yaw, gun_pitch=t_gun_pitch,
                    distance=ray_len + 3.0, movable_state=movable_state,
                )
            except Exception:
                return None
            if not hits:
                continue
            spaced = 0.
            effective = None
            for hit in hits:
                if hit.thickness <= 0.:
                    continue
                cos_a = abs(direction[0] * hit.normal[0] + direction[1] * hit.normal[1] + direction[2] * hit.normal[2])
                if getattr(hit, 'external', False):
                    spaced += hit.thickness / max(.25, cos_a)
                    continue
                eff = spaced + hit.thickness / max(.18, cos_a)
                if cos_a < .34:
                    eff *= 2.5
                effective = eff
                break
            if effective is None:
                continue
            # Prefer reliable penetrations near center; otherwise pick the lowest effective armor.
            ratio = effective / pen
            score = (ratio * .35 + center_bias) if ratio <= .92 else (ratio + center_bias)
            if is_track and want_track_shot and ratio <= .92:
                score -= .18
            if score < best_score:
                best_score = score
                best_offset = (wx - tx, wy - ty - ai.AIM_HEIGHT, wz - tz)
                best_effective = effective
                best_is_track = is_track
        ttl = .55 if ai.difficulty == 'unicum' else .85
        ai.weakspot_cache = (target_id, now + ttl, best_offset)
        ai.weakspot_effective = (target_id, now + ttl, best_effective)
        if best_offset is not None:
            self.stats['weakspot_aims'] += 1
            if best_is_track:
                self.stats['track_shots'] += 1
            return (origin[0] + best_offset[0], origin[1] + best_offset[1], origin[2] + best_offset[2])
        return None

    def _aim_origin(self, bot, ai, target_id, now):
        """Adjust aim point using ArmorModel weakspot probing on hard/unicum."""
        origin = ai.known[target_id][0]
        if target_id not in ai.visible:
            return origin
        exposed = ai.visible_points.get(target_id)
        if exposed is not None:
            return exposed[0], exposed[1] - ai.AIM_HEIGHT, exposed[2]
        if ai.difficulty in ('hard', 'unicum'):
            weak = self._weakspot_aim_origin(bot, ai, target_id, origin, now)
            if weak is not None:
                return weak
        if (ai.difficulty in ('hard', 'unicum') and ai.recent_bounces(target_id, now)
                and math.dist(bot.pose.position, origin) <= 42.):
            # A low ray through tracks or side skirts loses most of its
            # penetration. Try the upper hull using only its public size.
            bounds = getattr(self.arena.world, '_component_bounds', None)
            if bounds is not None:
                for part, low, high in bounds(target_id):
                    if part == 'hull':
                        height = float(low[1] + .7 * (high[1] - low[1]))
                        if height > ai.AIM_HEIGHT:
                            return origin[0], origin[1] + height - ai.AIM_HEIGHT, origin[2]
                        break
        return origin

    def _drive(self, bot, ai, now):
        a=self.arena;nav=self.navigation_for(bot)
        ai.route_watch_obstacle=None
        ai.route_watch_entity=None
        patrol_changed=False
        visible=ai.visible.intersection(ai.known)
        candidates=[(eid,row[0]) for eid,row in sorted(ai.known.items())
                    if not visible or eid in visible]
        capture = getattr(a, 'base_capture', None)
        if capture is not None and capture.view()[0][2 - bot.team] > 0:
            capturers = [(eid, point) for eid, point in candidates
                         if eid in visible and capture.point.contains(point)]
            if capturers:
                candidates = capturers
        supremacy = getattr(a, 'supremacy', None)
        if supremacy is not None:
            threatened = [point for point, owner, cap in
                zip(supremacy.points, supremacy.owners, supremacy.captures)
                if owner == bot.team and (cap.totals[2-bot.team] > 0 or cap.blocked)]
            capturers = [(eid, position) for eid, position in candidates if eid in visible
                         and any(point.contains(position) for point in threatened)]
            if capturers:
                candidates = capturers
        # A scout pinned on a contested point cannot circle a stationary
        # blocker on the far slope. Use the firing check's angle tolerance
        # to find another visible shot without leaving the circle.
        if (ai.vehicle_class == 'lightTank' and len(candidates) > 1 and visible
                and capture is not None and capture.blocked
                and capture.point.contains(bot.pose.position) and abs(bot.speed) < 1.5
                and self._ready_at(bot) <= now
                and bot.gun.yaw_limits[1] - bot.gun.yaw_limits[0] >= math.tau - .01
                and hasattr(bot.gun, 'point_angles')):
            reachable = []
            stalemate = False
            pose = bot.pose
            for eid, point in candidates:
                aim = ai.visible_points.get(eid, (point[0], point[1] + ai.AIM_HEIGHT, point[2]))
                angles = bot.gun.point_angles(aim, pose.position, pose.yaw, pose.pitch, pose.roll)
                if angles is not None:
                    low, high = bot.gun.pitch_limits(angles[0])
                    if low - .025 <= angles[1] <= high + .025:
                        reachable.append((eid, point))
                    elif capture.point.contains(point) and abs(a.vehicles[eid].speed) < 1.5:
                        stalemate = True
            if stalemate and reachable:
                candidates = reachable
        previous_target=ai.target_id
        weights = None
        if len(candidates) > 1 and visible:
            disabled = getattr(a, 'disabled_training_bots', ())
            phased = getattr(getattr(a, 'time_stop', None), 'entity', None)
            ally_focus = {}
            for other_eid, other_ai in a.training_bots.items():
                if (other_eid != bot.entity_id
                        and other_eid not in disabled
                        and other_eid != phased
                        and a.vehicles[other_eid].team == bot.team
                        and a.vehicles[other_eid].alive):
                    tid = other_ai.target_id
                    if tid is not None and tid in other_ai.visible:
                        ally_focus[tid] = ally_focus.get(tid, 0) + 1
            weights = {}
            for eid, _ in candidates:
                w = 1.
                enemy = a.vehicles.get(eid)
                if enemy is not None and enemy.alive:
                    e_hp = getattr(enemy, 'health', None)
                    e_max = getattr(enemy, 'max_health', 0) or 0
                    if e_hp is not None and e_max > 0 and e_hp <= e_max * .35:
                        w *= .85
                focus_count = ally_focus.get(eid, 0)
                if focus_count >= 2:
                    w *= .72
                elif focus_count == 1:
                    w *= (ai.personality.focus_weight if hasattr(ai, 'personality') else .84)
                if self.enemy_reloading(bot.team, eid, now) >= 3.0 and ai.difficulty != 'easy':
                    w *= .88
                if eid == getattr(ai, 'attacker_id', None) and now < getattr(ai, 'attacker_until', 0.):
                    w *= .30
                if w != 1.:
                    weights[eid] = w
        chosen=ai.choose_target(bot.pose.position,candidates,weights=weights)
        chosen=ai.target_id=self._finisher_target(bot,ai,candidates,chosen,now)
        push = self.team_pushes.get(bot.team)
        if push is not None and bot.entity_id in push.goals and push.target in ai.visible:
            chosen = ai.target_id = push.target
        seen=chosen in ai.visible
        if not seen or chosen!=previous_target:
            ai.circle_until=ai.kite_until=0.
            ai.combat_align=False
            ai.blocked_fire=ai.firing_position=None
        if seen or ai.blind_threat is not None and now >= ai.blind_threat[1]:
            ai.blind_threat = None
        if (not seen or chosen!=ai.maneuver_target or now<ai.reverse_until
                or ai.recovery_replan or ai.passing is not None
                or bot.entity_id in self.traffic.by_entity):
            self._reset_maneuver(ai)
        if seen:ai.route_exit=None
        if (not seen and getattr(ai, 'start_hold_ticks', 0) > 0
                and getattr(a, 'step_count', 999) < ai.start_hold_ticks):
            bot.flags = 0
            return
        order=self.orders.select(bot,ai,now,chosen)
        if (nav is not None and order is not None and order.kind in ('investigate','regroup')
                and order.kind == ai.route_kind and order.goal == ai.order_goal and now >= ai.next_plan):
            stalled=nav.searches.get(bot.entity_id)
            # A different ground component can reject the request before
            # queuing any A* search. Cool down that sighting just like a
            # finished, failed search instead of chasing it indefinitely.
            if stalled is None or stalled.done and not stalled.path:
                self.orders.abandon(bot,now)
                nav.cancel(bot.entity_id)
                order=self.orders.select(bot,ai,now,chosen)
        kind='combat' if seen else order.kind if order is not None else 'patrol'
        # Don't leave a contested circle for an optional combat move.
        holding = (capture is not None and capture.point.contains(bot.pose.position)
                   or supremacy is not None and any(
                       (owner != bot.team or point in threatened) and point.contains(bot.pose.position)
                       for point, owner in zip(supremacy.points, supremacy.owners)))
        if (holding or chosen is not None and chosen != ai.cover_target
                or kind not in ('combat', 'investigate', 'patrol')
                or now < ai.reverse_until or ai.recovery_replan or ai.passing is not None):
            ai.clear_cover()
        if kind!=ai.order_kind:
            ai.approach_ground=None;ai.next_approach_check=0.
            # Brief sight loss must not cancel the same approach search on
            # every visibility edge. Regroup/patrol changes own new routes.
            if {kind,ai.order_kind}!={'combat','investigate'}:
                ai.passing=None;self._reset_maneuver(ai)
                ai.route_kind=None;ai.next_plan=0.
            ai.order_kind=kind
        if chosen is not None:
            aim_position = self._aim_origin(bot, ai, chosen, now)
            reload_left = max(0., self._ready_at(bot) - now)
            full_turret = bot.gun.yaw_limits[1] - bot.gun.yaw_limits[0] >= math.tau - .01
            turret_defended = False
            if (seen and ai.difficulty != 'easy' and full_turret
                    and reload_left > 1.35 and not self._in_clip(bot)
                    and ai.cover_goal is None and ai.peek_origin is None
                    and self._threat_aiming_at_me(bot, chosen, now)):
                bx, by, bz = bot.pose.position
                bearing = math.atan2(aim_position[0] - bx, aim_position[2] - bz)
                # Never turn cheeks away if a second visible threat is flanking us (>35 deg off).
                flank_threat = any(
                    eid != chosen and eid in ai.known
                    and abs(wrap(math.atan2(ai.known[eid][0][0] - bx, ai.known[eid][0][2] - bz) - bearing)) > .62
                    for eid in ai.visible
                )
                if not flank_threat:
                    turret_side, _, _, has_cupola, _ = self._vehicle_armor_profile(bot)
                    target_dist = math.hypot(aim_position[0] - bx, aim_position[2] - bz)
                    if turret_side >= 140.:
                        # Boxy thick-side turret (Maus/E-100/Type 5): angle ~27 deg away.
                        hit_flip = int(getattr(ai, 'last_hit_at', 0.) > 0. and (now - ai.last_hit_at) < 4.)
                        side = 1. if ((int(now * .28) + ai.entity_id + hit_flip) & 1) == 0 else -1.
                        rel_yaw = wrap(bearing - bot.pose.yaw + side * .47)
                        bot.gun.set_angles(rel_yaw, math.radians(2.0))
                        turret_defended = True
                    elif ai.vehicle_class == 'heavyTank' and target_dist < 35. and has_cupola:
                        # Raise the barrel in front of the cupola and sway +-9 deg to block weakspot aim.
                        pitch_fn = getattr(bot.gun, 'pitch_limits', None)
                        low_pitch = pitch_fn(getattr(bot.gun, 'yaw', 0.))[0] if callable(pitch_fn) else -math.radians(16.)
                        sway = math.sin(now * 3.1 + ai.entity_id * 1.7) * .16
                        rel_yaw = wrap(bearing - bot.pose.yaw + sway)
                        bot.gun.set_angles(rel_yaw, max(low_pitch, -math.radians(16.)))
                        self.stats['gun_blocks'] += 1
                        turret_defended = True
            if not turret_defended:
                target_vel = None
                shell_speed = None
                if seen and a.world is not None and chosen in a.world.motion:
                    target_vel = a.world.motion[chosen].velocity
                    shell = a.shell_for(bot) if hasattr(a, 'shell_for') else None
                    if shell is not None:
                        shell_speed = getattr(shell, 'speed', None)
                bot.gun.set_point(ai.aim_point(
                    chosen, aim_position, now,
                    target_velocity=target_vel,
                    shooter_position=bot.pose.position,
                    shell_speed=shell_speed,
                ), False)
        if self.traffic.immobilized(bot):
            # Keep gun tracking during repairs and resume the same route afterward.
            bot.flags=0
            ai.check_at=ai.check_position=ai.check_yaw=None
            ai.reverse_until=min(ai.reverse_until,now)
            ai.clear_cover()
            self._reset_maneuver(ai)
            ai.firing_position=None
            if ai.route_watch_pause_at is None:ai.route_watch_pause_at=now
            return
        if order is not None and order.kind == 'defend':
            goal = order.goal
            self._reset_maneuver(ai)
        elif seen:
            goal = ai.known[chosen][0]
            if not holding:
                self._cover(bot, ai, goal, now)
        elif ai.peek_origin is not None:
            # A long reload can outlast the sighting. Only the tank's own
            # return position survives expiry of the last known contact.
            goal = ai.known[chosen][0] if chosen is not None else ai.peek_origin
        elif order is not None:
            goal=order.goal
        else:
            goal=self.patrol_goal(bot,ai)
            if goal is None:
                if ai.blind_threat is None:
                    bot.flags=0;return
                goal=ai.blind_threat[0]
            previous_route=nav.searches.get(bot.entity_id) if nav is not None else None
            if (ai.route_kind == 'patrol' and previous_route is not None and previous_route.done
                    and previous_route.path):
                endpoint=nav.point(previous_route.goal)
                if math.hypot(endpoint[0]-bot.pose.position[0],endpoint[2]-bot.pose.position[2])<=2.:
                    ai.patrol_index+=1;goal=self.patrol_goal(bot,ai)
                    patrol_changed=True
            for _ in self.patrols.get(bot.entity_id, ()):
                if math.hypot(goal[0]-bot.pose.position[0],goal[2]-bot.pose.position[2])>=8.:break
                ai.patrol_index+=1
                goal=self.patrol_goal(bot,ai)
                patrol_changed=True
            if patrol_changed:ai.route_kind=None;ai.next_plan=0.
        ai.order_goal=goal
        traffic_flags=self.traffic.controls(bot,ai,now)
        if traffic_flags is not None:
            ai.clear_cover()
            ai.route_exit=None
            ai.firing_position=None
            bot.flags=traffic_flags
            if not traffic_flags:ai.check_at=ai.check_position=ai.check_yaw=None
            if ai.route_watch_pause_at is None:ai.route_watch_pause_at=now
            return
        if self._drive_route_exit(bot,ai,now):return
        # Even an expired retreat goes through its stop/settle transition.
        cover=ai.cover_goal is not None or ai.peek_origin is not None
        distance=math.hypot(goal[0]-bot.pose.position[0],goal[2]-bot.pose.position[2])
        travelling=cover or order is not None
        if travelling:self._reset_maneuver(ai)
        align=seen and not travelling and self._needs_hull_aim(bot,ai,goal)
        target=a.vehicles.get(chosen) if seen else None
        closing=a._training_bot_closing_speed(bot,target) if target is not None else abs(bot.speed)
        braking=a._training_bot_braking_acceleration(bot)
        if (not seen and ai.blind_threat is not None and not cover
                and kind not in ('capture', 'defend') and now >= ai.reverse_until
                and ai.passing is None and not ai.recovery_replan):
            bpos, _ = ai.blind_threat
            bot.gun.set_point((bpos[0], bpos[1] + ai.AIM_HEIGHT, bpos[2]), False)
            bearing = math.atan2(bpos[0] - bot.pose.position[0], bpos[2] - bot.pose.position[2])
            err = wrap(bearing - bot.pose.yaw)
            bot.flags = ai.RIGHT if err > .22 else ai.LEFT if err < -.22 else 0
            ai.check_at = ai.check_position = ai.check_yaw = None
            if ai.route_watch_pause_at is None:
                ai.route_watch_pause_at = now
            return
        # A contested point still needs defending after a brief sight
        # loss. Avoid turning through a neighbour during the reload.
        crowded_reload = (holding and not seen and capture is not None and capture.blocked
                          and kind in ('investigate', 'patrol') and self._ready_at(bot) > now
                          and nav is not None and not self._traffic_corridor_clear(bot, bot.pose.position))
        if holding and (seen or crowded_reload) and now >= ai.reverse_until and ai.passing is None:
            self._reset_maneuver(ai)
            # Holding a point is intentional. A jammed hull turn must not
            # trigger the route recovery reverse and leave the capture zone.
            ai.check_at = ai.check_position = ai.check_yaw = None
            if ai.route_watch_pause_at is None:
                ai.route_watch_pause_at = now
            # While scoring, a crest can keep a distant target below
            # the gun stop. Find a shot without leaving the circle.
            if (capture is not None and nav is not None and not capture.blocked
                    and (ai.firing_position is not None
                         or distance > ai.STOP_DISTANCE and ai.pitch_limit_blocked(chosen, now))):
                move = self._reposition_to_fire(bot, ai, chosen, now, braking, circle=capture.point)
                if move is not None:
                    bot.flags = move
                    return
            bot.flags = 0
            # A turret can track while a neighbouring hull occupies our
            # turning circle. Casemates still need the tracks to aim.
            if align and (not full_turret or nav is None
                          or self._traffic_corridor_clear(bot, bot.pose.position)):
                bearing = math.atan2(goal[0] - bot.pose.position[0], goal[2] - bot.pose.position[2])
                err = wrap(bearing - bot.pose.yaw)
                bot.flags = ai.RIGHT if err > .04 else ai.LEFT if err < -.04 else 0
            return
        if nav is None:
            self._reset_maneuver(ai)
            stop = order.stop_distance if order is not None else ai.STOP_DISTANCE if seen else 1.
            bot.flags=ai.controls(bot.pose,goal,now,closing_speed=closing,
                braking_acceleration=braking,align_at_stop=align,
                stop_distance=stop)
            return
        escape=self._margin_escape(bot,ai,now)
        if escape is not None:
            ai.clear_cover()
            self._reset_maneuver(ai)
            ai.firing_position=None
            bot.flags = self._drive_margin(bot, ai, escape, now, braking)
            return
        if ai.recovery_replan:
            # A short back-out can still rejoin the current immutable route.
            # Changed learned cells trigger their own bounded replan below.
            ai.next_plan=ai.reverse_until
            ai.recovery_replan=False
        if now<ai.reverse_until:
            # Finish the physical back-out before asking for a path from the
            # new position. Waiting for a cancelled path must not swallow the
            # very reverse command which was meant to clear the obstruction.
            ai.firing_position=None
            bot.flags=self._avoid(bot,goal,ai.REVERSE|ai.recovery_turn,now)
            return
        if ai.passing is not None and now<ai.passing_until:
            # Global route following must not steer back into the occupied
            # lane halfway through a validated local passing manoeuvre.
            ai.firing_position=None
            passing=ai.passing
            flags=ai.controls(bot.pose,passing,now,closing_speed=abs(bot.speed),
                braking_acceleration=braking,stop_distance=.5)
            bot.flags=self._avoid(bot,passing,flags,now)
            if self._watch_route(bot,ai,goal,passing,math.dist(bot.pose.position,passing),now,
                                 attempted_forward=bool(flags&ai.FORWARD)):
                bot.flags=self._avoid(bot,goal,ai.REVERSE,now)
            return
        cover_flags=self._drive_cover(bot,ai,goal,now,braking)
        if cover_flags is not None:
            bot.flags=cover_flags
            ai.check_at=ai.check_position=ai.check_yaw=None
            if ai.route_watch_pause_at is None:ai.route_watch_pause_at=now
            return
        if seen and not travelling:
            push_flags = self._drive_team_push(bot, ai, chosen, now, braking)
            if push_flags is not None:
                bot.flags = push_flags
                return
            retreat_flags = self._drive_retreat(bot, ai, goal, now, braking)
            if retreat_flags is not None:
                bot.flags = retreat_flags
                if ai.route_watch_pause_at is None:
                    ai.route_watch_pause_at = now
                return
            bodyblock_flags = self._drive_bodyblock(bot, ai, chosen, now, braking)
            if bodyblock_flags is not None:
                bot.flags = bodyblock_flags
                if ai.route_watch_pause_at is None:
                    ai.route_watch_pause_at = now
                return
            ram_flags = self._drive_ram(bot, ai, chosen, now, braking)
            if ram_flags is not None:
                bot.flags = ram_flags
                if ai.route_watch_pause_at is None:
                    ai.route_watch_pause_at = now
                return
            clinch_flags = self._drive_clinch(bot, ai, chosen, now, braking)
            if clinch_flags is not None:
                bot.flags = clinch_flags
                if ai.route_watch_pause_at is None:
                    ai.route_watch_pause_at = now
                return
            reposition=self._reposition_to_fire(bot,ai,chosen,now,braking)
            if reposition is not None:
                bot.flags=reposition
                if ai.route_watch_pause_at is None:ai.route_watch_pause_at=now
                return
            circle_flags = self._drive_circle_strafe(bot, ai, chosen, now, braking)
            if circle_flags is not None:
                bot.flags = circle_flags
                if ai.route_watch_pause_at is None:
                    ai.route_watch_pause_at = now
                return
            kite_flags = self._drive_kite(bot, ai, goal, now, closing, braking)
            if kite_flags is not None:
                bot.flags = kite_flags
                if ai.route_watch_pause_at is None:
                    ai.route_watch_pause_at = now
                return
            hull_down_flags = self._drive_hull_down(bot, ai, goal, now, braking)
            if hull_down_flags is not None:
                bot.flags = hull_down_flags
                if ai.route_watch_pause_at is None:
                    ai.route_watch_pause_at = now
                return
        maneuver=self._maneuver(bot,ai,goal,chosen,
            seen and not travelling and not align
            and bot.gun.yaw_limits[1]-bot.gun.yaw_limits[0]>=math.tau-.01,now,braking)
        if maneuver is not None:
            bot.flags=maneuver
            ai.check_at=ai.check_position=ai.check_yaw=None
            if ai.route_watch_pause_at is None:ai.route_watch_pause_at=now
            return
        combat_stop = ai.STOP_DISTANCE
        if seen and not travelling and hasattr(ai, 'personality'):
            combat_stop = max(14., ai.STOP_DISTANCE * ai.personality.stop_scale)
            if ai.difficulty != 'easy' and chosen is not None and self.enemy_reloading(bot.team, chosen, now) >= 3.0:
                combat_stop = max(14., combat_stop * .80)
            if (self.flank_balance is not None and ai.difficulty != 'easy'
                    and (ai.vehicle_class == 'AT-SPG' or ai.personality.name in ('cautious', 'support'))
                    and self.flank_balance.outnumbered(a, bot.team, bot.pose.position, now)):
                combat_stop *= 1.20
            if ai.difficulty != 'easy':
                tempo = self._battle_tempo()
                if tempo > 0.:
                    combat_stop = max(11., combat_stop * (1. - .35 * tempo))
                vrole = self._voice_push_role(bot, ai, now)
                if vrole == 'vanguard':
                    combat_stop = min(combat_stop, 11.5)
                elif vrole == 'backline':
                    combat_stop *= 1.25
        if (seen and not travelling
                and ai.pitch_limit_blocked(chosen, now) == 0
                and distance<=combat_stop+max(0.,closing)**2/max(1.,braking)):
            nudge = self._check_anti_stall(bot, ai, goal, holding, now)
            if nudge is not None:
                bot.flags = nudge
                return
            bot.flags=ai.controls(bot.pose,goal,now,closing_speed=closing,
                braking_acceleration=braking,align_at_stop=align,stop_distance=combat_stop)
            if (bot.flags == 0 and not align and abs(bot.speed) < 1.5 and distance > 12.):
                reload_left = max(0., self._ready_at(bot) - now)
                under_fire = 0. <= now - getattr(ai, 'last_hit_at', -999.) <= 4.0
                enemy_aiming = self._threat_aiming_at_me(bot, chosen, now)
                reload_wiggle = (
                    reload_left > 1.2 and not self._in_clip(bot)
                    and enemy_aiming
                    and ai.vehicle_class in ('heavyTank', 'mediumTank')
                )
                if ai.difficulty != 'easy' and (under_fire or reload_wiggle):
                    # Reactive hull wiggle only when taking fire or when an enemy barrel is
                    # aimed at us and loaded; verify clearance before forward/reverse rocking.
                    bx, by, bz = bot.pose.position
                    bearing = math.atan2(goal[0] - bx, goal[2] - bz)
                    delta_front = wrap(bearing - bot.pose.yaw)
                    cadence = 1.15 + (ai.entity_id % 7) * .09
                    jitter = int(getattr(ai, 'last_hit_at', 0.) * 3.) & 3
                    phase = int(now * cadence + math.sin(now * .7 + ai.entity_id) * .45) + ai.entity_id + jitter
                    if delta_front > .42:
                        wiggle_flags = ai.RIGHT
                    elif delta_front < -.42:
                        wiggle_flags = ai.LEFT
                    else:
                        wiggle_flags = ai.RIGHT if (phase & 1) == 0 else ai.LEFT
                    if reload_wiggle and distance > 18.:
                        rock = int(now * (1.9 + (ai.entity_id % 5) * .13) + ai.entity_id) % 5
                        if rock == 0:
                            fwd = (bx + math.sin(bot.pose.yaw) * 2.5, by, bz + math.cos(bot.pose.yaw) * 2.5)
                            if self._maneuver_clear(bot, ai, fwd, now) and self._traffic_corridor_clear(bot, fwd):
                                wiggle_flags |= ai.FORWARD
                        elif rock == 2:
                            rev = (bx - math.sin(bot.pose.yaw) * 2.5, by, bz - math.cos(bot.pose.yaw) * 2.5)
                            if self._maneuver_clear(bot, ai, rev, now) and self._traffic_corridor_clear(bot, rev):
                                wiggle_flags |= ai.REVERSE
                    bot.flags = wiggle_flags
                elif ai.vehicle_class == 'heavyTank':
                    bearing = math.atan2(goal[0] - bot.pose.position[0], goal[2] - bot.pose.position[2])
                    delta_front = wrap(bearing - bot.pose.yaw)
                    # Angle hull ~30 deg relative to threat (diamond/sidescrape).
                    side = 1. if delta_front >= 0. else -1.
                    desired = wrap(bearing - side * .52)
                    turn_err = wrap(desired - bot.pose.yaw)
                    if abs(turn_err) > .14:
                        bot.flags = ai.RIGHT if turn_err > 0. else ai.LEFT
            if ai.route_watch_pause_at is None:ai.route_watch_pause_at=now
            return
        self._prune_route_obstacles(bot,ai,now)
        blocked=frozenset(ai.route_bad_cells)
        search=nav.searches.get(bot.entity_id)
        if now>=ai.next_plan:
            plan_goal = nav.point(search.goal) if search is not None else goal
            shift = math.hypot(plan_goal[0] - goal[0], plan_goal[2] - goal[2])
            retry=search is not None and search.done and not search.path
            changed=search is not None and (search.generation!=nav.generation
                                            or getattr(search,'blocked',frozenset())!=blocked)
            if retry:
                if kind=='patrol':
                    ai.patrol_index+=1;goal=self.patrol_goal(bot,ai)
                nav.cancel(bot.entity_id);search=None
            replace = search is None or changed or ai.route_kind != kind
            # The first correction is immediate. Give a fresh route two
            # planning intervals to settle before tracking another small
            # displacement. Short final approaches, new tasks, obstacles and large
            # shifts bypass it.
            if replace or (search.done and shift > 8.
                           and (distance <= 2. * combat_stop or shift >= 16.
                                or now - search.replanned_at >= 1.5)):
                previous = search
                search=(nav.request(bot.entity_id,bot.pose.position,goal,blocked=blocked) if blocked
                        else nav.request(bot.entity_id,bot.pose.position,goal))
                if not replace and search is not None and search is not previous:
                    search.replanned_at = now
                ai.route_kind=kind
                if search is None and kind=='patrol' and not travelling and not retry:
                    ai.patrol_index+=1
            ai.next_plan=now+(.5 if search is None else .75)
        stop=order.stop_distance if order is not None else ai.STOP_DISTANCE if seen and not travelling else 1.
        following=nav.waypoint(search,bot.pose.position,bot.speed)
        if following is None:
            nudge = self._check_anti_stall(bot, ai, goal, holding, now, threshold=6.5)
            if nudge is not None:
                bot.flags = nudge
                return
            bot.flags=0
            if search is not None and search.path:
                node=nav.node(bot.pose.position)
                # A ram or a conservative rotating-footprint margin can put
                # a valid oriented chassis just outside the coarse grid.
                # Enter only the nearby start of its real route, after a
                # physical geometry corridor check; never chase the enemy
                # directly through an unavailable route.
                entry=nav.point(search.start)
                if (node is not None and not nav.walkable.ravel()[node]
                        and math.dist(entry,bot.pose.position)<=nav.radius*2.):
                    x,y,z=bot.pose.position;ex,ey,ez=entry
                    distance=math.hypot(ex-x,ez-z)
                    if distance>.1:
                        rx,rz=(ez-z)/distance,-(ex-x)/distance
                        offsets=(-nav.radius*.4,0.,nav.radius*.4)
                        hits=a.world._static_rays([(x+rx*d,y+.8,z+rz*d) for d in offsets],
                            [(ex+rx*d,ey+.8,ez+rz*d) for d in offsets])
                        self.stats['perception_rays']+=len(offsets)
                        if all(h[0]<0 or h[2]>=.999 for h in hits):
                            flags=ai.controls(bot.pose,entry,now,closing_speed=abs(bot.speed),
                                braking_acceleration=braking,stop_distance=.4)
                            bot.flags=self._avoid(bot,entry,flags,now)
                            if self._watch_route(bot,ai,goal,entry,distance,now,
                                                 attempted_forward=bool(flags&ai.FORWARD)):
                                bot.flags=self._avoid(bot,goal,ai.REVERSE,now)
                            self.stats['route_entries']+=1
                            return
                if search.done:
                    nav.request(bot.entity_id,bot.pose.position,goal,blocked=blocked,restart=True)
                    ai.next_plan=now+.25
            step=self._local_approach(bot,ai,goal,stop,now,blocked)
            if step is not None:
                remaining=math.hypot(step[0]-bot.pose.position[0],step[2]-bot.pose.position[2])
                flags=ai.controls(bot.pose,step,now,closing_speed=abs(bot.speed),
                    braking_acceleration=braking,stop_distance=.75)
                bot.flags=self._avoid(bot,step,flags,now)
                if self._watch_route(bot,ai,goal,step,remaining,now,
                                     attempted_forward=bool(flags&ai.FORWARD)):
                    bot.flags=self._avoid(bot,step,ai.REVERSE,now)
                return
            if align:
                # A casemate can aim its hull while the approach route is
                # pending or unavailable. Path availability must not disable
                # its gun against an already visible distant enemy.
                bot.flags=self._avoid(bot,goal,ai.controls(bot.pose,goal,now,
                    closing_speed=closing,braking_acceleration=braking,
                    remaining_distance=0.,align_at_stop=True),now)
            # Reset only when waiting. A physically attempted grid-entry turn
            # still needs the normal stuck detector if the hull cannot rotate.
            if not align:ai.check_at=ai.check_position=ai.check_yaw=None
            if ai.route_watch_pause_at is None:ai.route_watch_pause_at=now
            return
        ai.approach_ground=None
        waypoint,remaining=following
        # Keep the chosen local exit while a slow hull turns into it. Expired
        # learned cells and a moving ally must not replace it with the old hill.
        if not seen and search.done and search.blocked and ai.passing is None:
            node=nav.node(bot.pose.position)
            outside=node is not None and nav.node(waypoint) not in search.blocked
            distance=math.hypot(waypoint[0]-bot.pose.position[0],waypoint[2]-bot.pose.position[2])
            if outside and 1.<distance<=nav.cell*nav.JOIN_RINGS:
                z,x=divmod(node,nav.nx)
                near=any(max(abs(n%nav.nx-x),abs(n//nav.nx-z))<=nav.JOIN_RINGS for n in search.blocked)
                if near:
                    ai.route_exit=(search,waypoint)
                    if self._drive_route_exit(bot,ai,now):return
        # Route distance, not distance to the next tiny grid segment, governs
        # braking. The normal drivetrain still determines actual acceleration.
        # A casemate stalled at its firing distance needs to turn on
        # the target, not the next route point. Leave normal braking alone.
        aim_at_stop = (align and not full_turret and remaining <= stop
                       and ai.stall_anchor is not None and now - ai.stall_since >= ai.STUCK_CHECK_SECONDS
                       and abs(bot.speed) <= ai.BRAKING_RELEASE_SPEED and self._ready_at(bot) <= now)
        flags=ai.controls(bot.pose,goal if aim_at_stop else waypoint,now,closing_speed=abs(bot.speed),
            braking_acceleration=braking,stop_distance=stop,remaining_distance=remaining,
            align_at_stop=aim_at_stop)
        bot.flags=self._avoid(bot,waypoint,flags,now)
        if self._watch_route(bot,ai,goal,waypoint,remaining,now,
                             attempted_forward=bool(flags&ai.FORWARD)):
            bot.flags=self._avoid(bot,goal,ai.REVERSE,now)
        else:
            nudge = self._check_anti_stall(bot, ai, goal, holding, now, threshold=8.0)
            if nudge is not None:
                bot.flags = nudge

    def step_prebattle(self, now, prebattle_end):
        """Animate bot turrets and barrels during the prebattle countdown."""
        a = self.arena
        if a.sense_lobby:
            return
        remaining = max(0., prebattle_end - now)
        human_ids = {p.vehicle_id for p in a.players.values() if p.attached}
        for eid, ai in a.training_bots.items():
            bot = a.vehicles.get(eid)
            if bot is None or not bot.alive:
                continue
            # ~75% of bots fidget during countdown so the team looks varied, not synchronized.
            if (eid * 2654435761) & 3 == 0:
                continue
            if remaining <= 1.1:
                if not getattr(ai, 'prebattle_reset', False):
                    ai.prebattle_reset = True
                    bot.gun.set_angles(0., 0.)
                continue
            next_at = getattr(ai, 'prebattle_next_at', None)
            if next_at is None:
                # Stagger initial glance between 0.35s and 1.75s into countdown.
                h0 = ((eid * 2654435761) & 0xFFFF) / 65536.
                ai.prebattle_next_at = now + .35 + 1.4 * h0
                ai.prebattle_seq = 0
                ai.prebattle_reset = False
                continue
            if now < next_at:
                continue
            seq = getattr(ai, 'prebattle_seq', 0) + 1
            ai.prebattle_seq = seq
            h1 = (((eid * 37 + seq * 19) * 2654435761) & 0xFFFFFFFF) / 4294967296.
            h2 = (((eid * 53 + seq * 29) * 2246822519) & 0xFFFFFFFF) / 4294967296.
            ai.prebattle_next_at = now + 1.2 + 1.2 * h2
            low_yaw, high_yaw = bot.gun.yaw_limits
            full_turret = high_yaw - low_yaw >= math.tau - .01
            bx, _, bz = bot.pose.position
            target_yaw = None
            target_pitch = 0.
            # 50% chance to glance at a nearby ally (preferring the human player).
            if h1 < .50 and full_turret:
                best_score = math.inf
                best_rel = None
                for other in a.vehicles.values():
                    if other.entity_id == eid or other.team != bot.team or not other.alive:
                        continue
                    dist = math.hypot(other.pose.position[0] - bx, other.pose.position[2] - bz)
                    if dist < 2. or dist > 40.:
                        continue
                    score = dist * (.35 if other.entity_id in human_ids else 1.)
                    if score < best_score:
                        best_score = score
                        best_rel = wrap(math.atan2(other.pose.position[0] - bx,
                                                   other.pose.position[2] - bz) - bot.pose.yaw)
                if best_rel is not None:
                    target_yaw = best_rel
                    target_pitch = math.radians(-2.0 + 5.0 * h2)
            if target_yaw is None:
                # Look around +-30..65 deg (clamped to casemate arc) and test gun elevation/depression.
                side = 1. if (seq + eid) & 1 == 0 else -1.
                span = math.radians(30. + 35. * h2) if full_turret else min(.35, (high_yaw - low_yaw) * .4)
                target_yaw = max(low_yaw, min(high_yaw, side * span))
                # Alternate raising the barrel and checking gun depression.
                target_pitch = math.radians(10. + 5. * h2) if (seq & 1) == 0 else math.radians(-6. - 3. * h2)
            bot.gun.set_angles(target_yaw, target_pitch)

    def step(self, now):
        if self.arena.sense_lobby:
            from .lobbymap import VOTE_CENTERS, VOTE_RADIUS
            for eid, ai in self.arena.training_bots.items():
                bot = self.arena.vehicles[eid]
                if eid not in self.arena.sense_bot_votes:
                    self.arena.sense_bot_votes[eid] = self.arena.rng.randrange(len(VOTE_CENTERS))
                x, z = VOTE_CENTERS[self.arena.sense_bot_votes[eid]]
                bot.last_input = now
                bot.flags = ai.controls(bot.pose, (x, bot.pose.position[1], z), now,
                                        closing_speed=abs(bot.speed), stop_distance=VOTE_RADIUS / 2)
            return {}
        a=self.arena;nav=self.navigation
        disabled = getattr(a, 'disabled_training_bots', ())
        phased = getattr(getattr(a, 'time_stop', None), 'entity', None)
        if phased in a.training_bots:
            disabled = {*disabled, phased}
        if nav:
            nav.refresh(a.world.destroyed)
            if self.nav_budget is not None and a.step_count >= 120:
                nav.step(self.nav_budget)
            else:
                nav.step()
        due=[]
        for eid,ai in a.training_bots.items():
            bot=a.vehicles[eid]
            if not bot.alive or eid in disabled:
                bot.flags=0
                ai.clear_cover()
                ai.circle_until = ai.kite_until = 0.
                ai.blind_threat = None
                ai.blocked_fire=ai.pitch_blocked=ai.firing_position=None
                if nav:nav.cancel(eid)
                continue
            bot.last_input=now
            if a.step_count%self.decision_ticks==self.phases[eid]:due.append(eid)
        self._perceive(due,now)
        if self.observed_shots or self.team_pushes:
            self._update_team_pushes(now)
        for eid in due:
            bot=a.vehicles[eid]
            state=getattr(a.world,'motion',{}).get(eid)
            if state is not None and not state.grounded:
                bot.flags=0
                ai=a.training_bots[eid]
                ai.clear_cover()
                ai.circle_until = ai.kite_until = 0.
                ai.blocked_fire=ai.pitch_blocked=ai.firing_position=None
                ai.check_at=ai.check_position=ai.check_yaw=None
                self._reset_maneuver(ai)
                if ai.route_watch_pause_at is None:ai.route_watch_pause_at=now
                if getattr(getattr(bot, 'definition', None), 'flight_kind', ''):
                    # Airborne aircraft still select targets and aim their fixed/turret guns.
                    vis_cand = [(e, ai.known[e][0]) for e in ai.visible if e in ai.known]
                    cand = vis_cand if vis_cand else [(e, row[0]) for e, row in ai.known.items()]
                    chosen = ai.choose_target(bot.pose.position, cand) if cand else None
                    if chosen is not None and chosen in ai.visible:
                        target_v = a.vehicles.get(chosen)
                        tpos = ai.visible_points.get(chosen, ai.known[chosen][0])
                        if target_v is not None and target_v.alive:
                            tvel = getattr(a.world.motion.get(chosen), 'velocity', None)
                            bot.gun.set_point(ai.aim_point(
                                chosen, tpos, now,
                                target_velocity=tvel,
                                shooter_position=bot.pose.position,
                                shell_speed=700.0,
                            ), False)
                continue
            ai = a.training_bots[eid]
            self._decide(bot, ai, now)
            if getattr(a, 'mad_games_mode', False):
                target = a.vehicles.get(ai.target_id) if ai.target_id in ai.visible else None
                a._training_bot_mad_mobility(bot, target, now)
            elif getattr(a, 'uprising', None) is not None:
                target = a.vehicles.get(ai.target_id) if ai.target_id in ai.visible else None
                a._training_bot_uprising_mobility(bot, target, now)
        self.stats['decisions']+=len(due)
        self.stats['max_decisions_per_step']=max(self.stats['max_decisions_per_step'],len(due))
        return {eid:a.vehicles.get(ai.target_id) if ai.target_id in ai.visible else None
                for eid,ai in a.training_bots.items() if eid not in disabled}
