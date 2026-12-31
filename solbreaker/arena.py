"""Authoritative arena state. No Mercury IDs, packet bytes or sockets here."""
import dataclasses
from collections import Counter, deque
import math
import os
import random
import time
import uuid

import numpy as np

from . import big_boss, diagnostics, gravity, mad_games, proving_ground_rules, uprising, voidbreaker
from .ballistics import (Projectile, ReconContact, SweepCache, TrackContact, advance, body_states,
                         interpolate, missile_guidance_target)
from .arena_commands import decode_graviton_aim, decode_uprising_target
from .autocannon import AVENGER_INTERVAL, Barrel, ROUND_INTERVAL, TRIGGER_LEASE
from .flight import (
    FlightController, FlightInput, HELICOPTER_SPEC, JET_IDLE_THROTTLE, JET_PLANE_SPEC, PROP_PLANE_SPEC,
)

from .armor import MovableArmorStateSnapshot
from .ammunition import (advance_pump, apply_burst_shell_switch, apply_queued_shell,
                         finish_magazine_reload, magazine_reload_allowed, spend_round,
                         start_pump_refill, switch_empty_shell, switch_shell)
from . import airframe
from .collision import CollisionWorld, GroundMotion, Motion, Pose
from .entities import (BattleEvent, BattleResult, MotionFrame, MotionSample, Player,
                       TrainingSpawnUnavailable, Vehicle)
from .motion import game_tick
from .aiming import GunAim, aim_time_remaining, disperse_shot, dispersion_tangent, wrap
from .roster import TEAMS, validate_teams, training_spawn, training_yaw
from .sense_leakage import match as sense_rules
from .orientation import matrix
from .consumables import (ACTIVE, BOOST, COOLDOWN, GRAVITY_JUMP_SPEC, HEAL, READY, REPAIR,
                          RESTORE, SHIELDED_SHELL_KINDS, ConsumableSpec, ConsumableState)

_BOT_DEFAULT_CONSUMABLES = (
    ConsumableSpec('largeRecoverkit', 20, (20 << 8) | 0xfb, 0., 100., action=RESTORE),
    ConsumableSpec('largeRepairkit', 5, (5 << 8) | 0xfb, 0., 75., action=REPAIR),
    ConsumableSpec('berserk', 18, (18 << 8) | 0xfb, 15., 75., reload_speed_factor=1.2, action=BOOST),
)

from .loadout_effects import ANTI_HE_PROVISION
from .internal_geometry import GeometryConfiguration, PreparedInternalGeometry
from .modules import (AMMO_RACK_EXTRA as _AMMO_RACK_EXTRA, AmmoRackState, CrewSpec, CrewState,
                      ENGINE_EXTRA as _ENGINE_EXTRA, EngineState, FUEL_EXTRA as _FUEL_EXTRA,
                      FuelTankState, GUN_EXTRA as _GUN_EXTRA, GunState, TRACK_EXTRAS as _TRACK_EXTRAS,
                      TrackState, crew_bindings_for_meshes)
from .fire import FirePolicy, FireState
from .track_fall_damage import evaluate_track_fall
from .landing_skid import MAX_DURATION as LANDING_MAX_DURATION, grip_fraction, touchdown_skid
from .track_drive import (TrackDriveMotion, passive_track_step,
                          COAST_DRAG_RATE, BOTH_DRAG_RATE)
from .mobility import (WHEELED_LATERAL_GRIP_FACTOR, advance_speed, braking_acceleration,
                       is_wheeled_vehicle, powered_acceleration, rolling_acceleration,
                       skid_velocity, slope_grip_acceleration, steering_skid, terrain_at,
                       wheeled_can_pivot, wheeled_steering_scale)
from .recon import ReconState
from .bot_ai import BotDirector, TrainingBot
from .bot_roster import vehicle_class
from .base_capture import BaseCapture
from .supremacy import Supremacy
from . import sandbox
from .arena_boss import _ArenaBossMixin
from .arena_mad_games import _ArenaMadGamesMixin
from .arena_practice import _ArenaPracticeMixin
from .arena_uprising import _ArenaUprisingMixin
from .sense_leakage.mode_rules import SenseModeRules

# commander/driver/gunner1/2/loader1/2 Health; all wire states native-verified.
# A crew member still needs its own geometry binding before it can be damaged.
_CREW_EXTRAS = frozenset((39, 40, 41, 42, 43, 44))
_INTERNAL_KINDS = ('ARMOR_PIERCING','ARMOR_PIERCING_CR','HOLLOW_CHARGE')
_DROWNING_SECONDS = 10.
_SHOT_CONCEALMENT_SECONDS = 5.
_FLIGHT_SPECS = {
    'helicopter': HELICOPTER_SPEC,
    'prop': PROP_PLANE_SPEC,
    'jet': JET_PLANE_SPEC,
}
_MAVERICK = airframe.MAVERICK
_HYDRA = airframe.HYDRA
_AVENGER = '_30mm_GAU_8A_AP'
_A10 = airframe.A10


def _bot_standard_shell(shell):
    """Ordinary tank rounds only. Ability ammunition has its own lifecycle."""
    return (shell.kind in ('ARMOR_PIERCING', 'ARMOR_PIERCING_CR', 'HOLLOW_CHARGE', 'HIGH_EXPLOSIVE')
            and shell.damage > 0. and shell.missile is None
            and not shell.railgun and shell.healing_level is None and shell.poison_level is None
            and shell.tag not in (_HYDRA, _MAVERICK, _AVENGER))


def _bot_ammo_loadout(weapon, allowed):
    """Reserve up to 20% for better penetration and 15% for HE, within capacity."""
    base = weapon.shells[0]
    if (base.compact_id not in allowed or not _bot_standard_shell(base)
            or base.kind == 'HIGH_EXPLOSIVE' or weapon.ammo <= weapon.clip):
        return None
    extras = [s for s in weapon.shells[1:] if s.compact_id in allowed and _bot_standard_shell(s)]
    piercing = max((s for s in extras if s.kind != 'HIGH_EXPLOSIVE'),
                   key=lambda s: s.power(100.), default=None)
    he = next((s for s in extras if s.kind == 'HIGH_EXPLOSIVE'), None)
    if piercing is not None and piercing.power(100.) <= base.power(100.) + 10.:
        piercing = None
    remaining = weapon.ammo
    reserve = []
    for shell, percent in ((piercing, 20), (he, 15)):
        if shell is None:
            continue
        count = min(remaining - weapon.clip, (weapon.ammo * percent + 50) // 100)
        if count:
            remaining -= count
            reserve.extend((shell.compact_id, count))
    return (base.compact_id, remaining, *reserve)


def _flight_rocket(shell):
    """Keep 70 mm Hydra pods separate from the Avenger's ammunition."""
    return (shell is not None and shell.missile is None and
            (getattr(shell, 'tag', '') == _HYDRA or getattr(shell, 'caliber', 0.) >= 75.))


def _mavericks_loaded(vehicle):
    """Include the current rail in the count until the launch is accepted."""
    capacity = 3 * (2 - airframe.missing_stores(vehicle).bit_count())
    for shell in vehicle.definition.weapon.shells:
        if getattr(shell, 'tag', '') == _MAVERICK:
            if shell.compact_id == vehicle.shell_id:
                return min(capacity, vehicle.ammo, vehicle.clip)
            stock = vehicle.ammo_by_shell.get(shell.compact_id, 0)
            saved = getattr(vehicle, '_a10_magazines', {}).get(shell.compact_id)
            return min(capacity, stock, saved[0] if saved else capacity)
    return 0


def _maverick_slots(vehicle):
    """Surviving rails in launch order, outer pair first."""
    damage = airframe.missing_stores(vehicle)
    count = _mavericks_loaded(vehicle)
    slots = [i for i in range(6) if not damage & (1 << (i % 2))]
    return slots[-count:] if count else []


def _step_budget(value):
    if value is not None and (isinstance(value, bool) or
            not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0):
        raise ValueError('Invalid simulation work budget')
    return float(value) if value is not None else None


class Arena(_ArenaBossMixin, _ArenaUprisingMixin, _ArenaMadGamesMixin,
            _ArenaPracticeMixin):
    """Shared world; participants and vehicles outlive individual UDP sessions."""
    sense_match = None
    sense_lobby = False
    sense_abilities = None
    sense_media = None
    sense_media_demo = None
    _sense_boss_effects = None
    autopilot_accounts = frozenset()
    STEP = 1 / 60
    MISSILE_UPDATE_STEPS = 6
    MAX_CATCHUP = .25
    POSTBATTLE_SECONDS = 5.
    SCENARIO_TARGET_SLOTS = 8
    CONTROL_INPUT_TIMEOUT = 3.
    AIRBORNE_CONTROL_GRACE = 8.
    # Local grip tuning: lower than the XML climb-angle boundary so a steep
    # slope starts winning against the tracks before the old 25-degree gate.
    SLOPE_GRIP_FACTOR = .8
    RECON_CAMOUFLAGE_STILL_SPEED = .2  # local sandbox tuning, m/s
    RECON_CAMOUFLAGE_STILL_YAW_RATE = .02  # local threshold, rad/s
    RECON_CAMOUFLAGE_STILL_SECONDS = 3.
    # Local sandbox ram rule (opt-in ground impacts only), not a client value:
    # HP per kJ of the normal impact energy share each participant absorbs.
    RAM_DAMAGE_PER_KILOJOULE = .5
    def __init__(self, accounts, descriptor, terrain, collision_scene=None, *,
                 space_id=1, entity_base=0, solo=True, now=None, shell=None, incremental=False,
                 vehicle_scenes=None, map_spec=None, recon_enabled=False, recon_game=None,
                 bot_enabled=False, training=None, step_budget=None, result_id=None,
                 build_world=True, bot_roster=None, bot_game=None, bot_scene_settings=(), custom_bot_slots=False,
                 prebattle_seconds=0., sandbox_enabled=False,
                 room_mode='encounter', room_settings=None, scenario_editor_accounts=None):
        if (isinstance(prebattle_seconds, bool) or not isinstance(prebattle_seconds, (int, float))
                or not math.isfinite(prebattle_seconds) or not 0 <= prebattle_seconds <= 60):
            raise ValueError('Invalid prebattle duration')
        self.prebattle_seconds = float(prebattle_seconds)
        if type(sandbox_enabled) is not bool:
            raise ValueError('Invalid sandbox setting')
        sense_mode = room_mode == sense_rules.MODE
        self.sense_lobby = room_mode == sense_rules.LOBBY_MODE
        shared_sense = sense_mode or self.sense_lobby
        if shared_sense and solo:
            raise ValueError('sense uses a shared arena roster')
        self.proving_ground = (proving_ground_rules.ProvingGround() if not shared_sense
                               and getattr(map_spec, 'key', None) == proving_ground_rules.MAP_KEY else None)
        sandbox_enabled = (sandbox_enabled or self.proving_ground is not None) and not self.sense_lobby
        self.sense_sandbox = bool(sandbox_enabled and sense_mode)
        self.sandbox_enabled = sandbox_enabled or sense_mode
        self._sandbox_inputs = {}
        self._sandbox_flights = {}
        self._aircraft_flights = {}
        self._resolved_time_branches = set()
        self.time_stop = None
        from .runtime_config import RuntimeConfig
        runtime = RuntimeConfig.from_env()
        self.time_stop_enabled = sense_mode or (sandbox_enabled and runtime.time_stop)
        self.prebattle_end = 0.
        self.step_budget = _step_budget(step_budget)
        if type(recon_enabled) is not bool:
            raise ValueError('Invalid recon setting')
        if type(bot_enabled) is not bool or bot_enabled and not solo:
            raise ValueError('Training bot is available only in solo battles')
        from .training_config import FOOTBALL_ID, SHARED_BATTLE_MODES, RoomBattleSettings, TrainingConfig
        if training is not None and (not solo or not isinstance(training, TrainingConfig)):
            raise ValueError('Invalid solo training configuration')
        training = training or TrainingConfig(mode='bots' if bot_enabled else 'target')
        bot_enabled = training.bots_enabled or bool(bot_roster and not solo)
        if room_mode not in SHARED_BATTLE_MODES and not self.sense_lobby:
            raise ValueError('Invalid training room mode')
        self.room_mode = room_mode
        if room_settings is not None and (solo or not isinstance(room_settings, RoomBattleSettings)):
            raise ValueError('Invalid training room settings')
        self.room_settings = room_settings
        settings = training.battle_settings if solo else room_settings or RoomBattleSettings()
        self.large_teams = settings.large_teams
        bot_difficulty = training.difficulty if solo else settings.bot_difficulty
        self.endless = settings.minutes == 0 or self.proving_ground is not None
        self.unlimited_lives = settings.unlimited_lives or self.proving_ground is not None
        self.unlimited_ammo = settings.unlimited_ammo
        rules = (training.battle_mode if training.bots_enabled else 'elimination') if solo else room_mode
        if self.proving_ground:
            if bot_enabled or bot_roster:
                raise ValueError('The proving ground reserves vacant team slots for practice targets')
            rules = 'elimination'
            self.time_stop_enabled &= solo
        # A manually selected stadium also runs the dedicated football
        # rules. Never mix a saved bot recipe into the stadium's HUD.
        self.football_mode = getattr(map_spec, 'map_id', None) == FOOTBALL_ID
        if self.football_mode:
            rules = 'encounter'
        self.battle_mode = rules
        self.gravity_mode = rules in (gravity.MODE, uprising.GRAVITIZING)
        self.big_boss_mode = rules == big_boss.MODE
        self.mad_games_mode = rules == mad_games.MODE
        if result_id is not None and (type(result_id) is not str or len(result_id) != 32
                                      or any(c not in '0123456789abcdef' for c in result_id)):
            raise ValueError('Invalid arena identity')
        self.result_id = uuid.uuid4().hex if result_id is None else result_id
        self.sense_match = sense_rules.Match(self.result_id, map_spec) if sense_mode else None
        self.sense_seats = self.sense_match.pads if sense_mode else ()
        if self.sense_lobby:
            from .lobbymap import SPAWNS
            self.sense_seats = SPAWNS
            self.endless = True
            self.unlimited_lives = True
        self.sense_bot_votes = {}
        self.sense_retired_bots = []
        self.sense_departed = {}
        self._sense_next_team = sense_rules.CAPACITY + 1
        self.sense_equipment = None
        if sense_mode:
            from .sense_leakage.abilities import AbilityLoadouts, DEBUG_PERKS_ENV
            from .sense_leakage.items import Equipment
            self._sense_boss_effects = big_boss.Effects()
            from .sense_leakage.media import Media
            self.sense_equipment = Equipment()
            self.sense_media = Media()
            if runtime.sense_media_demo:
                from .sense_leakage.media_demo import Demo
                self.sense_media_demo = Demo()
            self.sense_abilities = AbilityLoadouts(
                self.result_id, demo=runtime.sense_item_demo,
                debug_perks=runtime.sense_debug_perks if sandbox_enabled else '',
            )
            self.autopilot_accounts = frozenset(a['id'] for a in accounts if a.get('sense_autopilot'))
            self.large_teams = self.unlimited_ammo = False
            self.endless = settings.minutes == 0
            self.unlimited_lives = True
        self.uprising = (uprising.BattleState(random.Random(self.result_id + ':uprising'), mode=rules)
                         if rules in uprising.MODES else None)
        self.mad_irradiated = {}
        self._mad_games_game = (bot_game or recon_game) if self.mad_games_mode else None
        self._uprising_game = (bot_game or recon_game) if self.uprising is not None else None
        self.time_stop_enabled &= not (self.gravity_mode or self.mad_games_mode or self.uprising is not None)
        self.big_boss = None
        self.boss_role_picker = self.big_boss_mode and not solo and room_settings is not None
        self.boss_pending_roles = {}
        self.boss_first_picks = set()
        self.boss_picker_refresh_at = 0.
        self.boss_aura_at = {}
        self._boss_game = (bot_game or recon_game) if self.big_boss_mode or sense_mode else None
        self.unlimited_lives |= self.big_boss_mode
        if self.uprising is not None:
            self.unlimited_lives = False
        self._gravity_game = (bot_game or recon_game) if rules == gravity.MODE else None
        self.practice = self.proving_ground is not None or sandbox_enabled and solo and not bot_enabled and not sense_mode
        account_ids = tuple(account['id'] for account in accounts)
        if scenario_editor_accounts is None:
            scenario_editor_accounts = account_ids if solo or self.proving_ground else account_ids[:1]
        if (not isinstance(scenario_editor_accounts, (tuple, list, set, frozenset))
                or any(type(account_id) is not int for account_id in scenario_editor_accounts)
                or not scenario_editor_accounts and not shared_sense
                or not set(scenario_editor_accounts) <= set(account_ids)):
            raise ValueError('Invalid scenario editor accounts')
        self.scenario_editor = sandbox_enabled and not self.sense_lobby
        self.scenario_editor_accounts = frozenset(scenario_editor_accounts) if self.scenario_editor else frozenset()
        self.range_abilities = proving_ground_rules.ABILITIES if self.proving_ground and solo else ()
        self.practice_clock_repeats = self.practice and not self.proving_ground and settings.minutes is None
        self.practice_slots = set()
        self.observer_entities = set()
        self.practice_numbers = {}
        self.practice_client_ids = {}
        self.practice_next_client_id = sandbox.PRACTICE_ENTITY_BASE
        self.ram_turrets = {}
        self.ram_detached_hulls = set()
        self.next_ram_turret = mad_games.RAM_TURRET_ENTITY_BASE
        self.practice_reuse_slot = None
        self.practice_spawned = set()
        self.practice_active = set()
        self.practice_quick_targets = {}
        self.practice_selection = 0
        self.practice_types = {}
        self.practice_game = bot_game if self.scenario_editor else None
        self.practice_target = None
        self.practice_next_pick = 0.
        self.practice_default_scenes = {}
        self.practice_scenes = {}
        self.practice_return_fire = False
        self.practice_gunners = {}
        self.practice_next_spawn = 0.
        self.respawn_at = {}
        self._capacity_respawn_cursor = {}
        self.hangar_players = set()
        self.training_swappers = set()
        self.practice_timer_at = 0.
        self.unique_id = int(self.result_id[:15],16) or 1
        self.created_at = time.time()
        self.space_id, self.entity_base, self.solo = space_id,entity_base,solo
        self.terrain = terrain
        self.map_spec = map_spec
        self.map_id = map_spec.map_id if map_spec is not None else 6
        point = getattr(map_spec, 'capture_point', None)
        strategic_points = getattr(map_spec, 'strategic_points', ())
        native_strategic_points = getattr(map_spec, 'native_strategic_points', None)
        if native_strategic_points is None:
            native_strategic_points = strategic_points
        mode_strategic_points = (strategic_points if rules == 'supremacy'
                                 else native_strategic_points if self.mad_games_mode else ())
        capture_enabled = (rules in ('encounter', *uprising.MODES)
                           or self.mad_games_mode and not native_strategic_points)
        self.base_capture = BaseCapture(point) if point is not None and capture_enabled else None
        self.supremacy = Supremacy(mode_strategic_points) if mode_strategic_points else None
        self.client_map_id = self.map_id | (0x10000 if self.supremacy is not None or self.big_boss_mode else 0)
        self.battle_seconds = 420 if self.base_capture is not None or self.supremacy is not None else 600
        if sense_mode:
            self.battle_seconds = settings.minutes * 60 if settings.minutes is not None else sense_rules.DURATION
        elif settings.minutes:
            self.battle_seconds = settings.minutes * 60
        elif self.big_boss_mode:
            self.battle_seconds = big_boss.DEFAULT_BATTLE_SECONDS
        elif rules == uprising.GRAVITIZING:
            self.battle_seconds = uprising.GRAVITIZING_DURATION
        self.epoch = time.monotonic() if now is None else now
        if not math.isfinite(self.epoch):
            raise ValueError('Invalid simulation start time')
        self.last_tick = self.epoch
        self.simulation_time = self.epoch
        self.module_clock = self.epoch
        self.track_fall_peaks = {}
        # Passive contact survives a broken-belt episode and its repair. It
        # never owns Bullet's flight state or changes an intact drivetrain.
        self._track_drive_motion = {}
        self._track_drive_yaw_rates = {}
        self._track_drive_track_rates = {}
        self._track_repair_hud_extra = {}
        # A short reduced-side-grip episode after a real flight touchdown.
        self._landing_airborne_since = {}
        self._landing_skids = {}
        self.accumulator = 0.
        self._input_only = False
        self.pending_inputs = deque()
        self.pending_input_counts = Counter()
        self.step_count = 0
        self.motion_frame = None
        self.dropped_time = 0.
        self.started = self.finished_at = 0.
        self.winner = 0
        # After destroying stationary targets, allow free driving until exit.
        self.solo_victory_team = 0
        self.finish_reason = ''
        self.players = {}
        self.vehicles = {}
        self.sense_hell = None
        if sense_mode:
            from .sense_leakage.hellgames import Effects
            self.sense_hell = Effects(self.vehicles, random.Random(self.result_id + ':hellgames'))
        self.spawn_slots = {}
        self.large_spawn_adjustments = {}
        self.training_bot = None
        self.training_bots = {}
        self.disabled_training_bots = set()
        self.bot_roster = ()
        self.custom_bot_slots = custom_bot_slots
        self.bot_scene_settings = tuple(bot_scene_settings)
        self._owned_bot_scenes = []
        self.bot_director = None
        self._bot_navigation_builder = None
        self.events = []
        self.recorded_accounts = set()
        self.reports = {}
        self.projectiles = {}
        self.resolved_shots = set()
        self._tandem_shots = {}
        self.destructions = {}
        self.rng = random.Random(self.result_id)
        self.dispersion_rng = random.Random(self.result_id + ':dispersion')
        # Separate stream: gun chance draws must not shift penetration rolls.
        self.module_rng = random.Random(self.result_id+':modules')
        # Both special modes supply team spotting and the native detection lamp.
        # Recon's personal locks would mask those markers and replace the lamp.
        recon_enabled = recon_enabled and not (sense_mode or self.mad_games_mode or self.uprising is not None)
        self.sense_spotting = sense_mode and getattr(map_spec, 'key', None) == proving_ground_rules.MAP_KEY
        self.team_spotting = not recon_enabled and (not shared_sense or self.sense_spotting)
        self._spotting_checks = {}
        # The dedicated stream must never alter ballistics or damage.
        self.recon_rng = random.Random(self.result_id+':recon') if recon_enabled else None
        self.recon = ReconState(random_sample=self.recon_rng.random) if recon_enabled and not self.sense_lobby else None
        self.recon_game = recon_game if recon_enabled else None
        self._recon_contacts = {} if recon_enabled else None  # active shot -> set(target IDs)
        self._recon_camouflage_still = {} if recon_enabled else None
        # Explicitly enabled research only; never a production visibility rule.
        self._recon_point_probe = None
        self._recon_client_aims = {}
        self.guns = {}  # entity -> GunState, independent per vehicle and arena
        self.engines = {}  # entity -> EngineState, independent per vehicle and arena
        self.ammo_racks = {}  # entity -> AmmoRackState, independent per vehicle and arena
        self.fuels = {}
        # entity -> {CrewMember index: CrewState}; never shared between entities.
        self.crews = {}
        # entity -> source/derived internal specs. Collision scenes can be
        # shared by vehicles, so loadout effects never mutate their specs.
        self.protected_specs = {}
        self.fires = {}
        self.fire_min_damage = {}
        self.fire_hp_carry = {}
        self.fall_hp_carry = {}
        self.fire_tick_indices = {}
        self.pending_ignitions = {}
        self.announced_fires = set()
        self.advancing_fires = set()
        # Factor already represented in active full-reload/pump timer work.
        # Boost rate stays on Vehicle; this prevents rack damage from changing
        # burst or intra-clip interval timing.
        self.applied_ammo_reload_factors = {}
        # Loader factor already represented in full-reload/pump timer work.
        # Keep it separate from timed boosts and mechanical intershot delays.
        self.applied_crew_reload_factors = {}
        self.next_shot = 0
        # Private native-lab instrumentation only.  It records the state after
        # every fixed drive integration without changing the protocol cadence
        # or emitting any client-visible battle event.
        from .runtime_config import RuntimeConfig
        self.drive_trace = RuntimeConfig.from_env().drive_trace
        self.closed = False
        self.retiring = False
        self.world = None
        self._vehicles_configured = False
        self._incremental_loading = bool(incremental)
        self.building = False
        self.sense_rules = SenseModeRules(self)
        self.mode_rules = [self.sense_rules] if (self.sense_match or self.sense_lobby) else []
        self.football_rules = None
        if self.football_mode:
            from .football import FootballRules
            from .sense_leakage.media import Media
            if self.sense_media is None:
                self.sense_media = Media()
            self.endless = solo or settings.minutes == 0
            self.unlimited_lives = True
            self.prebattle_seconds = 0.
            self.football_rules = FootballRules(self)
            self.mode_rules.append(self.football_rules)
        self.shell = collision_scene.armor.shell if collision_scene else shell
        teams = [a.get('team',i%2+1) for i,a in enumerate(accounts)]
        if solo:
            if len(accounts)!=1 or teams!=[1]:
                raise ValueError('Solo requires one participant on team 1')
        else:
            from .bot_roster import BotVehicle
            bot_roster = tuple(bot_roster or ())
            if (not accounts and not shared_sense) or any(not isinstance(row, BotVehicle) for row in bot_roster):
                raise ValueError('Invalid room bot roster')
            from .map_catalog import room_battle_capacity, room_team_capacity
            battle_capacity = room_battle_capacity(self.map_id, room_mode, settings)
            fighter_teams = [t for a, t in zip(accounts, teams) if not a.get('observer_mode')]
            validate_teams(fighter_teams + [row.team for row in bot_roster],
                           practice=self.proving_ground is not None or shared_sense,
                           capacity=room_team_capacity(self.map_id, room_mode, settings),
                           total_capacity=battle_capacity,
                           exact_total=self.large_teams)
        if len({a['id'] for a in accounts}) != len(accounts):
            raise ValueError('Arena participants must have distinct accounts')
        scenes = dict(vehicle_scenes or {})
        if scenes and (set(scenes) != {a['id'] for a in accounts} or collision_scene is None):
            raise ValueError('Vehicle scenes must match the arena accounts and share a map')
        entity_assets = {}
        self.player_vehicle_classes = {}
        slots = dict.fromkeys(TEAMS,0)
        for i,account in enumerate(accounts):
            team = teams[i]
            obs_mode = int(account.get('observer_mode', 0) or 0)
            player = Player(account['id'],account['nickname'],entity_base+101+i,entity_base+200+i,team,
                            observer_mode=obs_mode)
            player.inventory_id = account.get('inventory_id')
            self.players[player.account_id] = player
            slot = slots[team]
            if shared_sense:
                x, z, yaw = self.sense_seats[i]
            else:
                x,z = training_spawn(map_spec,team,slot)
                yaw = training_yaw(map_spec,team,slot)
            if not obs_mode:
                slots[team] += 1
            if sense_mode:
                team = player.team = i + 1
            pose = Pose((x,terrain.height(x,z),z),yaw)
            assets = scenes.get(player.account_id,collision_scene)
            actual_descriptor = assets.definition.descriptor if assets else descriptor
            self.vehicles[player.vehicle_id] = Vehicle(player.vehicle_id,player.account_id,
                    player.nickname,team,actual_descriptor,pose,
                    camouflage=account.get('camouflage', 0),
                    custom_set=account.get('custom_set', 0))
            if obs_mode:
                self.observer_entities.add(player.vehicle_id)
                self.vehicles[player.vehicle_id].health = 0
            else:
                self.spawn_slots[player.vehicle_id] = (team, slot)
            own = self.vehicles[player.vehicle_id]
            own.definition = assets.definition if assets else None
            if not obs_mode and (bot_enabled or self.autopilot_accounts):
                self.player_vehicle_classes[own.entity_id] = vehicle_class(bot_game, own.definition)
            if player.account_id in self.autopilot_accounts:
                ai = TrainingBot(own.entity_id, bot_difficulty,
                                 vehicle_class=self.player_vehicle_classes.get(own.entity_id))
                self.training_bots[own.entity_id] = ai
                self.training_bot = self.training_bot or ai
            if self.sandbox_enabled and (not sense_mode or self.sense_sandbox):
                own.sandbox_preset = tuple(account.get('sandbox_preset', ()))
            controller = getattr(own.definition, 'armor_states_controller', None)
            if controller is not None:
                own.movable_armor_state = self._movable_armor_snapshot_at(own, self.epoch)
            own.loadout_ammo = account.get('ammo')
            own.consumables = tuple(ConsumableState(spec) if spec is not None else None
                                    for spec in account.get('consumables', ()))
            if self.sense_lobby:
                own.consumables = ()
            if self.range_abilities:
                own.consumables += (None,) * max(0, 3-len(own.consumables))
                own.consumables += tuple(self._new_consumable(own, spec) for spec in self.range_abilities)
            if self._has_jump(own.definition):
                own.consumables += (None,) * max(0, 3-len(own.consumables))
                own.consumables += (self._new_consumable(own, GRAVITY_JUMP_SPEC),)
            own.consumable_clock = self.epoch
            raw_shells = account.get('shells')
            if raw_shells is not None:
                if not isinstance(raw_shells,(list,tuple)):
                    raise ValueError('Invalid ammunition pairs')
                own.loadout_shells = tuple(raw_shells)
            self._configure_ammunition(own)
            if assets is not None:entity_assets[player.vehicle_id] = assets
        try:
            if solo or bot_roster or self.proving_ground:
                own = next(iter(self.vehicles.values()), None)
                if self.proving_ground:
                    from .roster import TEAM_SIZE
                    slots = [(team, slot) for team in (2, 1)
                             for slot in range(slots[team], TEAM_SIZE)
                             if any(v.team != team for v in self.vehicles.values())]
                elif solo:
                    from .map_catalog import map_team_capacity
                    team_spawns = getattr(self.map_spec, 'team_spawns', None)
                    capacity = (min(map(len, team_spawns)) if team_spawns else
                                map_team_capacity(self.map_id))
                    enemies = min(capacity, training.enemies)
                    allies = min(capacity-1, training.active_allies)
                    slots = [(2, i) for i in range(capacity if self.practice else enemies)]
                    slots += [(1, i+1) for i in range(allies)]
                    if custom_bot_slots:
                        if not bot_enabled or bot_roster is None:
                            raise ValueError('Custom bot slots require a bot battle')
                        counts = {team: sum(row.team == team for row in bot_roster) for team in (1, 2)}
                        if counts[1] >= capacity or counts[2] > capacity:
                            raise ValueError('Custom bot slots exceed map capacity')
                        slots = [(2, i) for i in range(counts[2])]
                        slots += [(1, i+1) for i in range(counts[1])]
                    if bot_roster is None and bot_enabled and bot_game is not None and own.definition is not None:
                        from .bot_roster import select_bot_roster
                        bot_roster = select_bot_roster(bot_game, own.definition,
                            enemies=enemies, allies=allies, seed=self.result_id, capacity=capacity)
                else:
                    slots = [(team, slot) for team in (2, 1)
                             for slot in range(slots[team], slots[team] +
                                               sum(row.team == team for row in bot_roster))]
                if bot_roster:
                    from .bot_roster import BotVehicle
                    self.bot_roster = (tuple(sorted(bot_roster, key=lambda row: (-row.team, row.slot)))
                                       if shared_sense else tuple(bot_roster))
                    if (not bot_enabled or any(not isinstance(row, BotVehicle) for row in self.bot_roster)
                            or [(row.team, row.slot) for row in self.bot_roster] != slots):
                        raise ValueError('Bot vehicle recipe does not match the training roster')
                    if not build_world and own is not None and own.definition is not None:
                        own.health = own.max_health = own.definition.health
                        own.gun = GunAim(own.definition.aiming)
                asset_cache = [(vehicle.definition, entity_assets.get(vehicle.entity_id))
                               for vehicle in self.vehicles.values()]
                bot_names = ()
                if bot_enabled:
                    from .bot_roster import BOT_NICKNAMES
                    occupied = {vehicle.nickname.casefold() for vehicle in self.vehicles.values()}
                    # Separate stream keeps names identical in the owner and
                    # mirror without consuming physics or combat randomness.
                    bot_names = random.Random(self.result_id + ':bot-names').sample(
                        [name for name in BOT_NICKNAMES if name.casefold() not in occupied], len(slots))
                if self.practice:
                    practice_definitions = {0: own.definition}
                    if bot_game is not None and not self.proving_ground:
                        from .bot_roster import stock_vehicle
                        for choice, (nation, tank, _) in enumerate(sandbox.PRACTICE_TANKS, 1):
                            stock = stock_vehicle(bot_game, nation, tank)
                            if stock is not None:
                                practice_definitions[choice] = stock
                    practice_choices = tuple(practice_definitions)
                for index, (team, slot) in enumerate(slots):
                    eid = entity_base+200+len(accounts)+index
                    if shared_sense:
                        seat = len(accounts) + index
                        if sense_mode:
                            team = seat + 1
                        x, z, yaw = self.sense_seats[seat]
                    else:
                        x,z = training_spawn(map_spec,team,slot)
                        yaw = training_yaw(map_spec,team,slot) if bot_enabled else 0.
                    pose = Pose((x,terrain.height(x,z),z),yaw)
                    name = (getattr(self.bot_roster[index], 'nickname', None) if shared_sense and self.bot_roster else None)
                    if name and any(v.nickname.casefold() == name.casefold() for v in self.vehicles.values()):
                        name = None
                    name = (name or bot_names[index]) if bot_enabled else 'Учебная мишень'
                    if not bot_enabled and len(slots) > 1:
                        name += f' {slot+1}'
                    definition = self.bot_roster[index].definition if self.bot_roster else own.definition
                    if self.practice:
                        choice = practice_choices[index % len(practice_choices)]
                        self.practice_types.setdefault(choice, []).append(eid)
                        definition = practice_definitions[choice]
                    actual_descriptor = definition.descriptor if definition is not None else descriptor
                    target = self.vehicles[eid] = Vehicle(eid,None,name,team,actual_descriptor,pose)
                    self.spawn_slots[eid] = (team, slot)
                    if self.practice:
                        self.practice_slots.add(eid)
                        target.health = 0
                    if bot_enabled:
                        kind = (self.bot_roster[index].vehicle_class if self.bot_roster
                                else vehicle_class(bot_game, definition))
                        ai = self.training_bots[eid] = TrainingBot(eid, bot_difficulty, vehicle_class=kind)
                        if self.training_bot is None:
                            self.training_bot = ai
                        if not self.practice and not target.consumables:
                            is_clip = (definition is not None and (
                                getattr(definition.weapon, 'clip', 1) > 1
                                or bool(getattr(definition.weapon, 'pump_reload_times', ()))))
                            target.consumables = tuple(
                                ConsumableState(spec) for spec in _BOT_DEFAULT_CONSUMABLES
                                if not (is_clip and spec.reload_speed_factor > 1.)
                            )
                    target.definition = definition
                    if self.sandbox_enabled and self.bot_roster and (not sense_mode or self.sense_sandbox):
                        target.sandbox_preset = self.bot_roster[index].sandbox_preset
                    if own is not None and definition == own.definition:
                        target.movable_armor_state = own.movable_armor_state
                    assets = next((scene for entry,scene in asset_cache if entry == definition), None)
                    if assets is None and collision_scene is not None and build_world:
                        if bot_game is None:
                            raise ValueError('A different NPC vehicle requires its installed game assets')
                        from collections import ChainMap
                        from .mesh_files import MeshFiles
                        assets = collision_scene.for_vehicle(bot_game, definition)
                        # Share map arrays, but own the disposable vehicle OBJ
                        # files. A long-lived endpoint map cache must not grow
                        # for every random NPC type used by later battles.
                        assets.mesh_files = MeshFiles()
                        # Replica preparation asks every vehicle scene for
                        # static partitions too. Borrow those map paths and
                        # observe later primary-cache fills; all new writes
                        # remain in this scene's private first mapping.
                        assets.mesh_files.partitions = ChainMap({}, collision_scene.mesh_files.partitions)
                        assets.terrain_meshes = ChainMap({}, collision_scene.terrain_meshes)
                        assets._owns_mesh_files = True
                        self._owned_bot_scenes.append(assets)
                        self._configure_bot_scene(assets, definition)
                        asset_cache.append((definition, assets))
                    if assets is not None:
                        entity_assets[eid] = assets
                    if self.bot_roster and definition is not None:
                        # The no-world owner mirror must carry the same selected
                        # ammo, HP and gun definition before its child starts.
                        from types import SimpleNamespace
                        metadata = assets or SimpleNamespace(definition=definition)
                        if assets is None:
                            self._configure_bot_scene(metadata, definition)
                        target.health = target.max_health = definition.health
                        target.gun = GunAim(definition.aiming)
                        self._configure_tracks(target)
                        self._configure_gun(target)
                        self._configure_engine(target, metadata)
                        self._configure_ammo_rack(target, metadata)
                        self._configure_fuel_fire(target, metadata)
                        self._configure_crew(target, metadata)
                        self._configure_ammunition(target)
            if self.scenario_editor and not self.practice:
                owner_id = next(iter(self.scenario_editor_accounts))
                own = self.vehicle_for(owner_id)
                source_assets = entity_assets.get(own.entity_id)
                bounds = getattr(collision_scene, 'bounds', None)
                for index in range(self.SCENARIO_TARGET_SLOTS):
                    eid = entity_base + 900 + index
                    if eid in self.vehicles:
                        raise ValueError('Scenario target identity overlaps the battle roster')
                    if bounds is None:
                        x = own.pose.position[0] - 100.
                        z = own.pose.position[2] - 100. - 20.*index
                    else:
                        x = bounds[0] - 70.
                        z = bounds[1] - 70. - 20.*index
                    try:
                        y = terrain.height(x, z)
                    except (IndexError, ValueError):
                        y = own.pose.position[1]
                    team = 2 if own.team == 1 else 1
                    target = self.vehicles[eid] = Vehicle(
                        eid, None, 'Scenario target', team, own.descriptor, Pose((x, y, z), 0.))
                    target.definition = own.definition
                    target.movable_armor_state = own.movable_armor_state
                    target.health = 0
                    self.practice_slots.add(eid)
                    self.practice_types.setdefault(0, []).append(eid)
                    if source_assets is not None:
                        entity_assets[eid] = source_assets
        except BaseException:
            for resource in self._owned_bot_scenes:
                resource.close()
            self._owned_bot_scenes.clear()
            raise
        for vehicle in self._mode_vehicles():
            self._spawn_mode_rules(vehicle, now=self.simulation_time)
        if self.mad_games_mode:
            for vehicle in self._mode_vehicles():
                self._install_mad_games_ability(vehicle)
        if self.uprising is not None:
            for vehicle in self._mode_vehicles():
                self._install_uprising_ability(vehicle)
        if self.team_spotting and collision_scene is not None:
            for vehicle in self.vehicles.values():
                vehicle.mad_unspotted = True
                if self.sense_spotting:
                    vehicle.sense_spotted_by = {}
        if self.big_boss_mode:
            bosses_per_team = big_boss.LARGE_BOSSES_PER_TEAM if self.large_teams else 1
            self.big_boss = big_boss.BigBoss(
                                             {v.entity_id: v for v in self._mode_vehicles()},
                                             self.result_id, endless=self.endless,
                                             bosses_per_team=bosses_per_team)
            for vehicle in self._mode_vehicles():
                self._set_boss_role_ability(vehicle)
                if self._is_boss(vehicle):
                    vehicle.mad_unspotted = False
                    vehicle.max_health *= big_boss.HEALTH_MULTIPLIER
                    vehicle.health = vehicle.max_health
                    vehicle.reload_speed_factor = big_boss.RELOAD_RATE
                    vehicle.reload_total /= big_boss.RELOAD_RATE
                    vehicle.engine_factor = big_boss.ENGINE_POWER
        if not build_world or collision_scene is None:
            for vehicle in self.vehicles.values():
                self._apply_initial_preset(vehicle)
        # Owner-backed parent mirrors need the real vehicle definitions for
        # ammo validation; only the authoritative child builds a Bullet world.
        try:
            if collision_scene is not None and build_world:
                self.world = CollisionWorld(collision_scene,terrain,
                        vehicles={e:v.pose for e,v in self.vehicles.items()},incremental=incremental,
                        vehicle_assets=entity_assets, tank_collisions=not self.sense_lobby,
                        pitch_acceleration=gravity.PITCH_ACCELERATION if self.gravity_mode else 0.,
                        gravity=(gravity.GRAVITY if self.gravity_mode else 6.0 if self.football_rules is not None
                                 else CollisionWorld.GRAVITY),
                        large_battle=self.large_teams,
                        collision_zone=None)
                self.building = True
                if self.world.build_ready:
                    while not self.advance_build():
                        if self._incremental_loading:break
        except BaseException:
            if self.world is not None:
                self.world.close()
            for resource in self._owned_bot_scenes:
                resource.close()
            self._owned_bot_scenes.clear()
            raise
        if self.training_bots and self.bot_director is None:
            self.bot_director = BotDirector(self)

    def _configure_bot_scene(self, scene, definition):
        from .bot_roster import BOT_SCENE_FIELDS
        settings = next((values for entry,values in self.bot_scene_settings if entry == definition), {})
        if not isinstance(settings, dict) or set(settings)-set(BOT_SCENE_FIELDS):
            raise ValueError('Invalid NPC scene settings')
        for name in BOT_SCENE_FIELDS:
            setattr(scene, name, settings.get(name))

    def advance_build(self):
        if self.closed or self.retiring:
            raise ValueError('Arena is closed')
        if not self.building:
            return True
        if not self.world.advance_build():
            return False
        if not self._vehicles_configured:
            for entity,vehicle in self.vehicles.items():
                scene = self.world.assets_for(entity)
                vehicle.pose = self.world.poses[entity]
                self._configure_battle_vehicle(vehicle, scene)
                self._apply_initial_preset(vehicle)
                if entity in self.practice_slots:
                    self.practice_default_scenes[entity] = scene
                    self._park_practice_target(vehicle)
                elif entity in self.observer_entities:
                    self._park_practice_target(vehicle)
            if self.sense_match and self.map_spec and self.map_spec.key != proving_ground_rules.MAP_KEY:
                environment = getattr(self.world.assets, 'environment', None)
                if environment is not None and environment.water:
                    self.sense_match.pads = tuple((x,z,yaw) for x,z,yaw in self.sense_match.pads
                                                  if (level := environment.water_height(x,z)) is None
                                                  or self.terrain.height(x,z) >= level)
                for vehicle in self.vehicles.values():
                    pose = self.sense_rules.placement(vehicle)
                    if pose is None:
                        raise TrainingSpawnUnavailable('No clear sense spawn for this hull on this map')
                    self.world.relocate_training_body(vehicle.entity_id, pose)
                    vehicle.pose = pose
            self._vehicles_configured = True
            if self.time_stop_enabled:
                from .arena_time_stop import BattleTimeStop
                try:
                    self.time_stop = BattleTimeStop(self)
                except (OSError, RuntimeError, ValueError) as error:
                    self.time_stop_enabled = False
                    self.emit('time_stop_worker_error', reason=str(error))
        if self.training_bots and not self.sense_lobby:
            from .bot_navigation import Navigation
            if self.bot_director is None:self.bot_director=BotDirector(self)
            if self.bot_director.navigation is None:
                if self._bot_navigation_builder is None:
                    self._navigation_build_started = time.monotonic()
                    self._navigation_cpu_ms = 0.
                    self._bot_navigation_builder = Navigation.build(
                        self.world, self.training_bots, self._initial_bot_goals,
                        defer_landmarks=self.sense_match is not None)
                cpu = time.thread_time()
                try:
                    next(self._bot_navigation_builder)
                    return False
                except StopIteration as complete:
                    self.bot_director.navigation=complete.value
                    self._bot_navigation_builder=None
                    self.navigation_build_ms = (time.monotonic()-self._navigation_build_started)*1000
                finally:
                    self._navigation_cpu_ms += (time.thread_time()-cpu)*1000
        self.building = False
        return True

    def _initial_bot_goals(self, navigation):
        # A local route on a tiny island is a false success for 15v15.
        # Resolve formation placement before deriving the reachable rollout.
        if self.large_teams:
            self._settle_large_team_spawns(navigation)
        director = self.bot_director
        director.ensure_heatmaps(navigation)
        return {eid: director.patrol_goal(self.vehicles[eid], ai)
                for eid, ai in self.training_bots.items() if director.patrols.get(eid)}

    @staticmethod
    def _large_spawn_candidates(navigation, position, rings=18):
        node = navigation.node(position)
        if node is None:
            return
        origin_z, origin_x = divmod(node, navigation.nx)
        for ring in range(rings + 1):
            candidates = []
            for dz in range(-ring, ring + 1):
                for dx in range(-ring, ring + 1):
                    if max(abs(dx), abs(dz)) != ring:
                        continue
                    x, z = origin_x + dx, origin_z + dz
                    if not (0 <= x < navigation.nx and 0 <= z < navigation.nz
                            and navigation.walkable[z, x]):
                        continue
                    candidate = z*navigation.nx+x
                    point = navigation.point(candidate)
                    distance = (point[0]-position[0])**2 + (point[2]-position[2])**2
                    candidates.append((distance, candidate, point))
            for _, _, point in sorted(candidates):
                yield point

    def _settle_large_team_spawns(self, navigation):
        """Move formation cells off blockers or isolated navigation islands."""
        points = [list(team) for team in self.map_spec.team_spawns]
        flat = navigation.walkable.ravel()
        # Leave room to turn after a placement correction. Keep the old
        # 12 m safety floor as a fallback on tightly packed city maps.
        minimum_spacing2, preferred_spacing2 = 12.**2, 15.**2
        adjustments = {}
        components = navigation.route_components().ravel()
        def viable(position):
            node = navigation.node(position)
            return node is not None and navigation.formation_component(components[node])

        routed = {
            team: [self.world.poses[entity].position for entity, vehicle in self.vehicles.items()
                   if vehicle.team == team and entity in self.training_bots
                   and viable(self.world.poses[entity].position)]
            for team in TEAMS
        }
        for entity, (team, slot) in self.spawn_slots.items():
            vehicle = self.vehicles[entity]
            ai = self.training_bots.get(entity)
            position = self.world.poses[entity].position
            node = navigation.node(position)
            route = navigation.searches.get(entity)
            if (node is not None and flat[node] and (ai is None or
                    viable(position) and (route is None or route.route is not None))):
                continue
            goals = self.bot_director.patrols.get(entity, ()) if route is not None else ()
            goal_nodes = [navigation.nearest(goal) for goal in goals]
            others = [other.position for other_entity, other in self.world.poses.items()
                      if other_entity != entity]
            anchors = [position]
            anchors += sorted(routed[team], key=lambda point:
                              (point[0]-position[0])**2 + (point[2]-position[2])**2)
            candidates = (point for anchor in anchors
                          for point in self._large_spawn_candidates(navigation, anchor))
            seen = set()
            fallback = None
            for x, _, z in candidates:
                candidate_node = navigation.node((x, 0., z))
                if candidate_node in seen:
                    continue
                seen.add(candidate_node)
                spacing = min(((x-other[0])**2 + (z-other[2])**2 for other in others),
                              default=math.inf)
                if spacing < minimum_spacing2:
                    continue
                patrol = next((index for index, target in enumerate(goal_nodes)
                               if target is not None and target != candidate_node
                               and components[target] == components[candidate_node]), None)
                suitable = (ai is None or navigation.formation_component(components[candidate_node])
                            and (not goal_nodes or patrol is not None))
                preferred = ai is None or spacing >= preferred_spacing2
                if fallback is not None and (not suitable or not preferred and fallback[2]):
                    continue
                pose = self.world.training_placement(entity, x, z, vehicle.pose.yaw, stationary=True)
                if pose is None:
                    continue
                if not suitable or not preferred:
                    # A reachable tight spot beats an isolated open one.
                    fallback = pose, patrol, suitable
                    continue
                break
            else:
                if fallback is None:
                    raise ValueError('30-tank spawn has no nearby navigable placement')
                pose, patrol, _ = fallback
            if patrol is not None:
                ai.patrol_index = patrol
            self.world.relocate_training_body(entity, pose)
            vehicle.pose = pose
            points[team-1][slot] = (pose.position[0], pose.position[2])
            adjustments[entity] = math.dist(position[::2], pose.position[::2])
            routed[team].append(pose.position)
        if not adjustments:
            return
        self.map_spec = dataclasses.replace(self.map_spec,
            team_spawns=tuple(tuple(team) for team in points))
        self.large_spawn_adjustments = adjustments
        for entity in sorted(adjustments.keys() & self.training_bots.keys() & navigation.searches.keys()):
            bot = self.vehicles[entity]
            goal = self.bot_director.patrol_goal(bot, self.training_bots[entity])
            navigation.request(entity, bot.pose.position, goal, restart=True)

    def _mode_vehicles(self):
        """Battle roster only; scenario targets are physical but never participants."""
        return (vehicle for vehicle in self.vehicles.values()
                if vehicle.entity_id not in self.practice_slots)

    def _has_jump(self, definition):
        return self.football_rules is not None or (
            self._gravity_game is not None and definition is not None
            and 5 <= getattr(definition, 'tier', 0) <= 10
            and vehicle_class(self._gravity_game, definition) in ('lightTank', 'mediumTank', 'AT-SPG'))

    def _consumable_limit(self, vehicle, spec):
        limit = sandbox.reload_limit(vehicle)
        if spec is GRAVITY_JUMP_SPEC and not self.gravity_mode:
            if self.football_rules is not None:
                return self.football_rules.JUMP_COOLDOWN
            # Proving Ground and Sense retain their local cooldown.
            return min(limit, gravity.PRACTICE_COOLDOWN) if limit is not None else gravity.PRACTICE_COOLDOWN
        return limit

    def _new_consumable(self, vehicle, spec):
        limit = self._consumable_limit(vehicle, spec)
        return ConsumableState(spec, cooldown_limit=limit)

    def _configure_battle_vehicle(self, vehicle, scene):
        boss = self._is_boss(vehicle)
        multiplier = big_boss.HEALTH_MULTIPLIER if boss else 1
        # The incremental build can supply the actual armor health after the
        # owner/mirror have already assigned this first life's ability slots.
        if self.sense_match:
            for slot in vehicle.consumables[3:]:
                if slot and slot.spec == big_boss.TECH_AMPLIFIER and getattr(slot, 'base_health', None) is not None:
                    slot.base_health = scene.armor.health
                    multiplier = big_boss.HEALTH_MULTIPLIER
        vehicle.health = vehicle.max_health = scene.armor.health * multiplier
        if boss:
            vehicle.reload_speed_factor = big_boss.RELOAD_RATE
            vehicle.engine_factor = big_boss.ENGINE_POWER
        vehicle.definition = scene.definition
        vehicle.gun = GunAim(vehicle.definition.aiming)
        self.protected_specs.pop(vehicle.entity_id, None)
        self._configure_tracks(vehicle)
        self._configure_gun(vehicle)
        self._configure_engine(vehicle, scene)
        self._configure_ammo_rack(vehicle, scene)
        self._configure_fuel_fire(vehicle, scene)
        self._configure_crew(vehicle, scene)
        self._configure_ammunition(vehicle)

    def _configure_tracks(self, vehicle):
        spec = getattr(vehicle.definition, 'track_spec', None)
        vehicle.tracks = {part: TrackState(spec) for part in _TRACK_EXTRAS} if spec else {}

    def _configure_gun(self, vehicle):
        spec = getattr(vehicle.definition, 'gun_spec', None)
        if spec:
            self.guns[vehicle.entity_id] = GunState(spec)
        else:
            self.guns.pop(vehicle.entity_id, None)

    def _protected(self, vehicle, key, spec, factor_name):
        """Return a private spec with its projectile chance scaled once."""
        definition = getattr(vehicle, 'definition', None)
        protection = getattr(definition, 'module_protection', None)
        factor = getattr(protection, factor_name, 1.)
        chance = getattr(spec, 'projectile_chance', None)
        if factor == 1 or chance is None:
            return spec
        derived = dataclasses.replace(spec, projectile_chance=chance*factor)
        self.protected_specs.setdefault(vehicle.entity_id, {})[key] = (spec, derived)
        return derived

    def _scene_spec(self, vehicle, key, spec):
        """Map a derived live spec back to its immutable scene source."""
        source, derived = self.protected_specs.get(vehicle.entity_id, {}).get(key, (spec, spec))
        return source if derived is spec else spec

    def _configure_engine(self, vehicle, scene):
        """Copy an opt-in immutable scene spec into independent live HP."""
        spec = getattr(scene, 'engine_spec', None)
        if spec is not None:
            if spec.extra_index != _ENGINE_EXTRA:
                raise ValueError('Experimental engine spec must use extra index 31')
            self.engines[vehicle.entity_id] = EngineState(
                self._protected(vehicle, 'engine', spec, 'engine_chance_factor'))
        else:
            self.engines.pop(vehicle.entity_id, None)

    def _configure_ammo_rack(self, vehicle, scene):
        """Copy an opt-in immutable scene spec into independent live rack HP."""
        spec = getattr(scene, 'ammo_rack_spec', None)
        if spec is not None:
            if spec.extra_index != _AMMO_RACK_EXTRA:
                raise ValueError('Experimental ammo rack spec must use extra index 32')
            rack = AmmoRackState(
                self._protected(vehicle, 'ammo', spec, 'ammo_rack_chance_factor'))
            self.ammo_racks[vehicle.entity_id] = rack
            self.applied_ammo_reload_factors[vehicle.entity_id] = rack.reload_speed_factor
        else:
            self.ammo_racks.pop(vehicle.entity_id, None)
            self.applied_ammo_reload_factors.pop(vehicle.entity_id, None)

    def _configure_fuel_fire(self, vehicle, scene):
        spec = getattr(scene, 'fuel_tank_spec', None)
        if spec is not None:
            if spec.extra_index != _FUEL_EXTRA:
                raise ValueError('Experimental fuel spec must use extra index 33')
            self.fuels[vehicle.entity_id] = FuelTankState(spec)
        else:
            self.fuels.pop(vehicle.entity_id, None)
        policy = getattr(scene, 'fire_policy', None)
        if policy is not None:
            minimum = getattr(scene, 'fire_min_damage', None)
            if (not isinstance(policy, FirePolicy) or isinstance(minimum, bool)
                    or not isinstance(minimum, (int, float)) or not math.isfinite(minimum)
                    or minimum < 0):
                raise ValueError('Experimental fire requires a policy and minimum engine damage')
            self.fires[vehicle.entity_id] = FireState(policy)
            self.fire_min_damage[vehicle.entity_id] = minimum
        else:
            self.fires.pop(vehicle.entity_id, None)
            self.fire_min_damage.pop(vehicle.entity_id, None)
        self.fire_hp_carry[vehicle.entity_id] = 0.
        self.fire_tick_indices[vehicle.entity_id] = 0
        self.pending_ignitions.pop(vehicle.entity_id, None)
        self.announced_fires.discard(vehicle.entity_id)

    def _configure_crew(self, vehicle, scene):
        """Fresh boolean injury per entity for explicit opt-in scene bindings.

        Scenes without both crew_specs and crew_bindings keep crew disabled.
        A binding must name a mesh of the attached experimental geometry, a
        unique damageable person whose primary holder matches the mesh role,
        and a native-verified Health extra. Crew HP is never invented.
        """
        self.crews.pop(vehicle.entity_id, None)
        self.applied_crew_reload_factors.pop(vehicle.entity_id, None)
        specs = getattr(scene, 'crew_specs', None)
        bindings = getattr(scene, 'crew_bindings', None)
        if specs is None and bindings is None:
            return
        model = getattr(scene, 'internal_geometry', None)
        if (not isinstance(model, PreparedInternalGeometry) or not isinstance(specs, tuple)
                or not isinstance(bindings, tuple) or not bindings
                or any(not isinstance(spec, CrewSpec) for spec in specs)
                or len({spec.index for spec in specs}) != len(specs)):
            raise ValueError('Experimental crew requires geometry, unique specs and bindings')
        by_index = {spec.index: spec for spec in specs}
        meshes = {mesh.name for mesh in model.geometry.meshes}
        expected = dict(crew_bindings_for_meshes(specs,
                        tuple(sorted(mesh for mesh in meshes if mesh.startswith('crew_'))), _CREW_EXTRAS))
        seen = set()
        for binding in bindings:
            if not isinstance(binding, tuple) or len(binding) != 2:
                raise ValueError('Invalid experimental crew binding')
            mesh, index = binding
            spec = by_index.get(index) if type(index) is int else None
            if (not isinstance(mesh, str) or mesh not in meshes or not mesh.startswith('crew_')
                    or spec is None or not spec.damageable or expected.get(mesh) != index
                    or spec.material is None or spec.extra_health_index not in _CREW_EXTRAS
                    or mesh in seen or index in seen):
                raise ValueError('Invalid experimental crew binding')
            seen.update((mesh, index))
        self.crews[vehicle.entity_id] = {
            spec.index: CrewState(self._protected(vehicle, ('crew', spec.index), spec,
                                                   'crew_chance_factor'))
            for spec in specs}

    def _bound_crew(self, vehicle, scene):
        """mesh -> live CrewState, only for this scene's exact immutable specs."""
        crew = self.crews.get(vehicle.entity_id)
        if not crew:
            return {}
        specs = {spec.index: spec for spec in getattr(scene, 'crew_specs', None) or ()}
        return {mesh: crew[index] for mesh,index in getattr(scene, 'crew_bindings', None) or ()
                if index in crew and self._scene_spec(vehicle, ('crew', index), crew[index].spec)
                is specs.get(index)}

    def injured_crew(self, vehicle):
        return tuple(state for state in self.crews.get(vehicle.entity_id, {}).values() if state.injured)

    def _crew_role_factor(self, vehicle, role):
        # game support documents half reload/turret traverse speed for a
        # wounded loader/gunner. Combined roles belong to one person. LOCAL
        # multi-holder boundary: a role penalty is binary, never compounded
        # into a quarter rate when two people have the same role.
        crew = self.crews.get(vehicle.entity_id)
        if not crew:
            return 1.
        for person in crew.values():
            if person.injured and role in person.spec.roles:
                return .5
        return 1.

    def state_modifiers(self, vehicle):
        """Complete immutable supported state-modifier snapshot."""
        modifiers = [4] if self._fire_active(vehicle) else []
        modifiers.extend(extra for part,extra in _TRACK_EXTRAS.items()
                         if part in vehicle.tracks and vehicle.tracks[part].broken)
        if vehicle.alive and self.uprising and self.uprising.gravitizing:
            if vehicle.entity_id in self.uprising.curses:
                modifiers.append(uprising.CURSE_MODIFIER)
            if vehicle.entity_id in self.uprising.marks:
                modifiers.append(uprising.MARK_MODIFIER)
            modifiers.extend(modifier for ident, modifier in uprising.TIMED_MODIFIERS.items()
                             if vehicle.consumable_status.get(ident) == ACTIVE)
        if vehicle.alive and (self.mad_games_mode or self.sense_match):
            if vehicle.entity_id in self.mad_irradiated:
                modifiers.append(mad_games.IRRADIATED_MODIFIER)
            if vehicle.mad_coordinator_allies:
                modifiers.append(mad_games.COORDINATOR_MODIFIER)
            if vehicle.consumable_status.get(mad_games.REFLECTOR.ident) == ACTIVE:
                modifiers.append(mad_games.REFLECTOR_MODIFIER)
            if vehicle.mad_revenge:
                modifiers.append(mad_games.TOXIC_STARE_MODIFIER)
        if vehicle.alive and self.boss_effects is not None:
            if self._is_boss(vehicle) and vehicle.entity_id not in self.boss_aura_at:
                modifiers.append(big_boss.BOSS_AURA_MODIFIER)
            if self.sense_match and vehicle.consumable_status.get(big_boss.MEGASHOT.ident) == READY:
                modifiers.append(big_boss.MEGASHOT_CHARGED_MODIFIER)
            wave = self.boss_effects.heal_waves.get(vehicle.entity_id)
            if wave is not None:
                modifiers.append(big_boss.HEAL_AURA_MODIFIERS[wave[2]])
            if vehicle.entity_id in self.boss_effects.supply_auras:
                modifiers.append(big_boss.SUPPLY_AURA_MODIFIER)
            for level, spec in enumerate(big_boss.ROLE_ACTIVE[big_boss.CATALYST]):
                if vehicle.consumable_status.get(spec.ident) == ACTIVE:
                    modifiers.append(big_boss.POISONED_SHELL_MODIFIERS[level])
        return tuple(modifiers)

    def _fire_active(self, vehicle):
        fire = self.fires.get(vehicle.entity_id)
        return fire is not None and fire.active

    def track_repair_status(self, vehicle):
        """Native HUD completion percent and remaining natural repair seconds."""
        rows = []
        for part,extra in _TRACK_EXTRAS.items():
            state = vehicle.tracks.get(part)
            if state is None or not state.broken:
                continue
            threshold = state.spec.hysteresis_health
            health = max(0., min(threshold, state.health))
            progress = min(99, math.floor(100.*health/threshold))
            rows.append((extra, progress, (threshold-health)/state.spec.regen_per_sec))
        # The native HUD has one chassis progress control for both belts.
        # Movement resumes only once the longer remaining repair completes.
        return (max(rows, key=lambda row: row[2]),) if rows else ()

    def _publish_state_modifiers(self, vehicle, *, reapply_boss_aura=False):
        extra = {'reapply_boss_aura': True} if reapply_boss_aura else {}
        self.emit('state_modifiers', vehicle.entity_id, modifiers=self.state_modifiers(vehicle), **extra)

    _MAX_HIT_MARKS = 15

    def _record_hit_mark(self, target, segment, result, shell, direction, damage):
        """Append a Vehicle property6 hitMark entry and return the capped snapshot."""
        hit = result.hit
        if result.outcome == 'ricochet':
            shot_result = 0
        elif result.outcome == 'penetrated':
            shot_result = 3 if damage > 0 else 2
        else:
            shot_result = 1
        shell_cd = int(shell.compact_id) & 0xffffffff
        armor_mm = max(0, min(255, int(round(hit.thickness))))
        dlen = math.hypot(*direction)
        nlen = math.hypot(*hit.normal)
        if dlen > 1e-9 and nlen > 1e-9:
            cos_a = abs(sum(a * b for a, b in zip(direction, hit.normal)) / (dlen * nlen))
            angle = max(0, min(90, int(round(math.degrees(math.acos(min(1.0, cos_a)))))))
        else:
            angle = 0
        mat_kind = max(0, min(255, int(hit.material)))
        entry = (segment, shot_result, shell_cd, armor_mm, angle, mat_kind)
        target.hit_marks.append(entry)
        if len(target.hit_marks) > self._MAX_HIT_MARKS:
            del target.hit_marks[:-self._MAX_HIT_MARKS]
        return tuple(target.hit_marks)

    def module_state(self, vehicle):
        """Immutable common-extra snapshots; module HP remains authoritative.

        Public crew state is preserved for observers and entity creation.
        The owner's private Health/UI additionally needs Avatar15; a vector
        alone does not enable the Medkit in the pinned client.
        """
        critical, destroyed = [], []
        engine = self.engines.get(vehicle.entity_id)
        if engine is not None and engine.destroyed:
            destroyed.append(_ENGINE_EXTRA)
        elif engine is not None and engine.critical:
            critical.append(_ENGINE_EXTRA)
        rack = self.ammo_racks.get(vehicle.entity_id)
        if rack is not None and rack.destroyed:
            destroyed.append(_AMMO_RACK_EXTRA)
        elif rack is not None and rack.critical:
            critical.append(_AMMO_RACK_EXTRA)
        fuel = self.fuels.get(vehicle.entity_id)
        if fuel is not None and (fuel.critical or fuel.destroyed):
            critical.append(_FUEL_EXTRA)
        critical.extend(_TRACK_EXTRAS[p] for p,s in vehicle.tracks.items() if s.critical and not s.broken)
        destroyed.extend(_TRACK_EXTRAS[p] for p,s in vehicle.tracks.items() if s.broken)
        gun = self.guns.get(vehicle.entity_id)
        if gun is not None and gun.destroyed:
            destroyed.append(_GUN_EXTRA)
        elif gun is not None and gun.critical:
            critical.append(_GUN_EXTRA)
        critical.extend(person.spec.extra_health_index for person in self.injured_crew(vehicle))
        return tuple(critical), tuple(destroyed)

    def gun_destroyed(self, vehicle):
        gun = self.guns.get(vehicle.entity_id)
        return gun is not None and gun.destroyed

    def _module_changed(self, vehicle, part, reason, now, *, sync_track_modifiers=True,
                        track_just_broke=False):
        if part == _ENGINE_EXTRA:
            extra,health = _ENGINE_EXTRA,self.engines[vehicle.entity_id].health
        elif part == _AMMO_RACK_EXTRA:
            extra,health = _AMMO_RACK_EXTRA,self.ammo_racks[vehicle.entity_id].health
        elif part == _FUEL_EXTRA:
            extra,health = _FUEL_EXTRA,self.fuels[vehicle.entity_id].health
        elif part == _GUN_EXTRA:
            extra,health = _GUN_EXTRA,self.guns[vehicle.entity_id].health
        else:
            extra,health = _TRACK_EXTRAS[part],vehicle.tracks[part].health
        critical,destroyed = self.module_state(vehicle)
        track_broken = part in _TRACK_EXTRAS and vehicle.tracks[part].broken
        if part in _TRACK_EXTRAS and not track_broken:
            vehicle.track_assist_sources.pop(part,None)
        repair_status = self.track_repair_status(vehicle) if part in _TRACK_EXTRAS else ()
        previous_repair = self._track_repair_hud_extra.get(vehicle.entity_id)
        next_repair = repair_status[0][0] if repair_status else None
        if track_broken:
            # The native TrackHealth extra must be active before DeviceHealth
            # listeners receive the destroyed-module notification.
            self._publish_state_modifiers(vehicle)
        if part in _TRACK_EXTRAS and previous_repair is not None and previous_repair != next_repair:
            # The native HUD shares one chassis control between both belts.
            # Close its cached progress before selecting the other belt. At
            # 100% its initial/final rectangles are identical; use one finite
            # frame because the native animation tick divides by duration.
            self.emit('module_repair', vehicle.entity_id, extra=previous_repair,
                      progress=100, duration=self.STEP, at=now)
        self.emit('module_state', vehicle.entity_id, extra=extra, reason=reason,
                  critical=critical, destroyed=destroyed, health=health, at=now,
                  track_just_broke=track_just_broke)
        if part in _TRACK_EXTRAS:
            for repair_extra,progress,duration in repair_status:
                self.emit('module_repair', vehicle.entity_id, extra=repair_extra,
                          progress=progress, duration=duration, at=now)
            if next_repair is None:
                self._track_repair_hud_extra.pop(vehicle.entity_id, None)
            else:
                self._track_repair_hud_extra[vehicle.entity_id] = next_repair
        if part in _TRACK_EXTRAS and not track_broken and sync_track_modifiers:
            # DeviceHealth vectors/Avatar15 own HUD markers, while property7
            # starts and stops the actual TrackHealthEntityExtra animation.
            # Finish the repair notification before stopping the extra; the
            # complete snapshot preserves fire and any other torn belt.
            self._publish_state_modifiers(vehicle)

    def _crew_changed(self, vehicle, person, reason, now):
        """Owner Avatar15 for one person, with the full unchanged module snapshot."""
        # Ballistics may discover a contact inside an already advanced 60Hz
        # step. Effects start at the current effect clock, never rewind work.
        self._consumables(vehicle, max(vehicle.consumable_clock, now))
        critical,destroyed = self.module_state(vehicle)
        self.emit('module_state', vehicle.entity_id, extra=person.spec.extra_health_index,
                  reason=reason, critical=critical, destroyed=destroyed,
                  person=person.spec.index, injured=person.injured, at=now)

    def _heal_crew(self, vehicle, now):
        """Medkit: clear every injured person once; HP and modules are untouched."""
        # Finish expiries/refills under the old role state before changing it.
        self._consumables(vehicle, max(vehicle.consumable_clock, now))
        for person in self.injured_crew(vehicle):
            if person.heal():
                self._crew_changed(vehicle, person, 19, now)

    def _crew_contact(self, event, target, person, contact, path, source):
        """One boolean injury check; return whether the internal trace continues.

        The selected XML projectile chance is drawn once from the module
        stream; 0 never injures and 1 always does, both without a draw. An
        already injured person is not checked or injured again. LOCAL trace
        policy, not a recovered official rule: an injury continues the path
        like a damaged module; a failed or skipped check continues only if
        the person's pinned crew material sets continueTraceIfNoHit true.
        """
        spec = person.spec
        chance = spec.projectile_chance
        if (not person.injured and chance > 0
                and (chance >= 1 or self.module_rng.random() < chance)):
            self._consumables(target, max(target.consumable_clock, event.at))
            if not person.injure():
                return spec.continue_trace_if_no_hit is True
            self.emit('crew_hit',event.shooter,target.entity_id,shot=event.shot,
                      person=spec.holder,index=spec.index,roles=spec.roles,material=spec.material,
                      extra=spec.extra_health_index,mesh=contact.mesh,point=contact.point,
                      distance=contact.distance,path=path,source_classification=source,at=event.at)
            self._crew_changed(target, person, 4, event.at)
            return True
        return spec.continue_trace_if_no_hit is True

    def _advance_tracks(self, vehicle, now):
        changed = [part for part,state in vehicle.tracks.items() if state.advance(now)]
        for part in changed:
            self._module_changed(vehicle, part, 18 if vehicle.tracks[part].critical else 19, now,
                                 sync_track_modifiers=False)
        if changed:
            self._publish_state_modifiers(vehicle)

    def _gun_contact(self, contact, target, gun, at, *, probability_checked=False):
        """Sandbox: chance draw, then nominal device damage. No natural recovery.

        chance 0 never damages and 1 always damages, without drawing. Hull HP,
        hits and kills are untouched.
        """
        chance = gun.spec.projectile_chance
        if gun.destroyed or not probability_checked and (chance <= 0 or
                chance < 1 and self.module_rng.random() >= chance):
            return False
        before = gun.critical,gun.destroyed
        applied = gun.damage(contact.shell.damage_devices)
        self.emit('module_hit',contact.shooter,contact.target,shot=contact.shot,
                  part=contact.hit.part,damage=applied,health=gun.health,at=at)
        if before != (gun.critical,gun.destroyed):
            self._module_changed(target,_GUN_EXTRA,5 if gun.destroyed else 4,at)
        return applied > 0

    def _internal_candidate(self, event):
        """Whether this direct penetration can start an opt-in module trace."""
        shell = event.shell
        hit = event.result.hit
        target = self.vehicles.get(event.target)
        shooter = self.vehicles.get(event.shooter)
        return (event.shot not in self.resolved_shots and self.world is not None
                and (not self.proving_ground or self.proving_ground.can_hit(shooter, target, event.shot))
                and shell is not None and shell.kind in _INTERNAL_KINDS and shell.damage_devices > 0
                and event.result.outcome == 'penetrated' and hit is not None and not hit.external
                and getattr(event, 'relative_direction', None) is not None
                and target is not None and shooter is not None and target.alive
                and target.team != shooter.team and not target.sandbox_god_mode
                and (self.hell_effects is None or (event.shot, target.entity_id) not in self.hell_effects.protected_shots
                     and not uprising.active(target, uprising.PLAY_DEAD, event.at))
                # Internal-volume transforms have not accepted the rigid
                # quaternion path yet. A flying target may take verified armor
                # damage, but may not gain speculative module damage through
                # a canonical Euler fallback.
                and target.entity_id not in getattr(self.world, 'dynamic_bodies', ()))

    def _internal_contact(self, event, state, now):
        """Run selected experimental engine/ammo/fuel/crew volumes in path order.

        A preceding unimplemented volume, including an unbound crew mesh,
        blocks this sandbox stage. This avoids letting an imported path pass
        through it to damage a later selected module as though the earlier
        volume had no effect. Bound crew follow _crew_contact. Returns
        whether an ammo-rack detonation must kill the target.
        """
        target = self.vehicles[event.target]
        scene = self.world.assets_for(target.entity_id)
        engine = self.engines.get(target.entity_id)
        rack = self.ammo_racks.get(target.entity_id)
        fuel = self.fuels.get(target.entity_id)
        model = getattr(scene, 'internal_geometry', None)
        if (not isinstance(model, PreparedInternalGeometry)
                or model.geometry.configuration != GeometryConfiguration.from_definition(scene.definition)):
            return False
        selected = {}
        if (engine is not None and getattr(scene, 'engine_spec', None)
                is self._scene_spec(target, 'engine', engine.spec)):
            selected['engine'] = engine,_ENGINE_EXTRA
        if (rack is not None and getattr(scene, 'ammo_rack_spec', None)
                is self._scene_spec(target, 'ammo', rack.spec)):
            selected['ammo'] = rack,_AMMO_RACK_EXTRA
        if fuel is not None and getattr(scene, 'fuel_tank_spec', None) is fuel.spec:
            selected['fuel'] = fuel,_FUEL_EXTRA
        crew = self._bound_crew(target, scene)
        if not selected and not crew:
            return False
        start = tuple(float(value) for value in event.point)
        length = 10 * event.shell.caliber / 1000
        end = tuple(point + length * direction for point,direction in zip(start,event.relative_direction))
        contacts = tuple(sorted(model.volume_segment(start,end,state.pose,state.turret,state.pitch),
                                key=lambda contact:(contact.distance,contact.mesh)))
        source = model.geometry.source_classification
        self.emit('internal_module_trace',event.shooter,target.entity_id,shot=event.shot,
                  state=dataclasses.asdict(state),start=start,end=end,
                  source_classification=source,
                  contacts=tuple(dataclasses.asdict(contact) for contact in contacts),at=event.at)
        hit_meshes = set()
        # The client permits at most ceil(crew size / 2) new injuries from one
        # shell (support/wotb/article/15901). Count XML people, including an
        # unbound radioman, rather than roles or reachable imported meshes.
        crew_limit = (len(self.crews.get(target.entity_id, {})) + 1) // 2
        injured_this_shot = 0
        for index,contact in enumerate(contacts):
            path = tuple(item.mesh for item in contacts[:index+1])
            person = crew.get(contact.mesh)
            if person is not None:
                if contact.mesh in hit_meshes:
                    return False
                hit_meshes.add(contact.mesh)
                if injured_this_shot >= crew_limit:
                    # A capped check is a skipped check: same trace policy.
                    if person.spec.continue_trace_if_no_hit is not True:
                        return False
                    continue
                injured_before = person.injured
                continues = self._crew_contact(event, target, person, contact, path, source)
                injured_this_shot += int(not injured_before and person.injured)
                if not continues:
                    return False
                continue
            selected_state = selected.get(contact.mesh)
            if selected_state is None:
                self.emit('internal_module_deferred',event.shooter,target.entity_id,shot=event.shot,
                          mesh=contact.mesh,point=contact.point,distance=contact.distance,
                          path=path,source_classification=source,at=event.at)
                return False
            module,extra = selected_state
            # Volume queries merge a module's independently anchored volumes.
            # Do not apply device damage twice if a future adapter reports
            # one more than once.
            if contact.mesh in hit_meshes or module.destroyed:
                return False
            hit_meshes.add(contact.mesh)
            chance = module.spec.projectile_chance
            if chance <= 0 or chance < 1 and self.module_rng.random() >= chance:
                return False
            before = module.critical,module.destroyed
            before_reload = module.reload_speed_factor if module is rack else None
            applied = module.damage(event.shell.damage_devices)
            self.emit('module_hit',event.shooter,target.entity_id,shot=event.shot,
                      part=contact.mesh,damage=applied,health=module.health,point=contact.point,
                      path=path,source_classification=source,at=event.at)
            if before != (module.critical,module.destroyed):
                self._module_changed(target,extra,5 if module.destroyed and module is not fuel else 4,event.at)
            if module is fuel and module.destroyed and not before[1]:
                # LOCAL: only a fresh transition to zero ignites. Further hits
                # on this destroyed tank cannot reignite until it is repaired.
                self._queue_ignition(target, event.shooter,
                                     max(self.module_clock, min(now, event.at)), 'fuel')
            elif (module is engine and applied >= self.fire_min_damage.get(target.entity_id, math.inf)
                  and self._can_ignite(target)):
                chance = engine.spec.fire_starting_chance
                if chance > 0 and (chance >= 1 or self.module_rng.random() < chance):
                    self._queue_ignition(target, event.shooter,
                                         max(self.module_clock, min(now, event.at)), 'engine')
            if module is rack:
                if module.destroyed:
                    self.emit('ammo_rack_detonated',event.shooter,target.entity_id,shot=event.shot,
                              point=contact.point,path=path,source_classification=source,at=event.at)
                    return True
                if module.reload_speed_factor != before_reload:
                    # _fixed_step has already advanced consumables to its end
                    # timestamp. Do not rewind that clock to event.at; apply
                    # remaining full-reload/pump work from this tick onward.
                    self._consumables(target, now)
        return False

    def _can_ignite(self, vehicle):
        fire = self.fires.get(vehicle.entity_id)
        return (vehicle.alive and not vehicle.sandbox_god_mode and fire is not None and not fire.active
                and vehicle.entity_id not in self.pending_ignitions)

    def _queue_ignition(self, vehicle, source, at, cause):
        if self._can_ignite(vehicle):
            self.pending_ignitions[vehicle.entity_id] = (source, max(self.module_clock, at), cause)

    def _start_pending_fire(self, vehicle):
        pending = self.pending_ignitions.pop(vehicle.entity_id, None)
        if pending is None or not vehicle.alive or self.finished_at:
            return
        source, at, cause = pending
        fire = self.fires.get(vehicle.entity_id)
        if fire is None or not fire.start(at, source):
            return
        self.fire_hp_carry[vehicle.entity_id] = 0.
        self.fire_tick_indices[vehicle.entity_id] = 0
        self.announced_fires.add(vehicle.entity_id)
        self.emit('fire_started', source, vehicle.entity_id, cause=cause, at=at)
        self._publish_state_modifiers(vehicle)
        # Automatic activation never calls the public entry point (which
        # steps the arena). It consumes one ready installed item per fire.
        state = next((s for s in vehicle.consumables if s and s.spec.action == 'extinguish'
                      and s.spec.automatic and (not s.uses or at >= s.ready_at)), None)
        if state is not None:
            self._activate_consumable(vehicle, state, at, fire_advanced=True)

    def _announce_fire_stopped(self, vehicle, at, reason):
        if vehicle.entity_id not in self.announced_fires:
            return
        self.announced_fires.remove(vehicle.entity_id)
        self.emit('fire_stopped', self.fires[vehicle.entity_id].source,
                  vehicle.entity_id, reason=reason, at=at)
        self._publish_state_modifiers(vehicle)

    def _stop_fire(self, vehicle, at, reason, *, fire_advanced=False):
        fire = self.fires.get(vehicle.entity_id)
        self.pending_ignitions.pop(vehicle.entity_id, None)
        if fire is None:
            return
        if not fire_advanced and vehicle.entity_id not in self.advancing_fires:
            self._advance_fire(vehicle, at)
        # The caller has processed all due ticks through this exact clock.
        # During a tick-induced death, the kernel is already at that tick.
        fire.advance(at)
        fire.stop(at)
        self._announce_fire_stopped(vehicle, at, reason)

    def _advance_fire(self, vehicle, until):
        """Exact due ticks, with LOCAL fire-before-projectile same-time ties.

        Advance one grid boundary at a time so death on an early tick cannot
        pre-advance the kernel beyond its actual death/stop time. LOCAL module
        burn damage targets only an existing ammo rack: never radio or crew.
        LOCAL automatic extinguishers also activate at their exact readiness
        boundary during a live fire. A coincident burn tick resolves first;
        death or natural expiry on that tick prevents spending the item.
        """
        fire = self.fires.get(vehicle.entity_id)
        if fire is None or not fire.active:
            return
        self.advancing_fires.add(vehicle.entity_id)
        try:
            while fire.active and vehicle.alive:
                index = self.fire_tick_indices[vehicle.entity_id] + 1
                due = fire.started_at + min(index * fire.policy.tick_interval, fire.policy.duration)
                automatic = [(max(fire.started_at, s.ready_at) if s.uses else fire.started_at, s)
                             for s in vehicle.consumables if s and s.spec.action == 'extinguish'
                             and s.spec.automatic] if self.started and not self.finished_at else []
                ready, state = min(automatic, key=lambda pair: pair[0]) if automatic else (math.inf, None)
                if ready < due and ready <= until:
                    # No burn boundary is crossed here. The explicit flag
                    # prevents activation from recursively advancing this fire.
                    fire.advance(ready)
                    self._activate_consumable(vehicle, state, ready, fire_advanced=True)
                    continue
                if due > until:
                    break
                self.fire_tick_indices[vehicle.entity_id] = index
                for tick in fire.advance(due):
                    total = self.fire_hp_carry[vehicle.entity_id] + tick.hp_damage
                    whole = math.floor(total)
                    self.fire_hp_carry[vehicle.entity_id] = total - whole
                    damage = self._damage_health(vehicle, whole, fire.source, tick.at, shell_hit=False)
                    self.emit('fire_tick', fire.source, vehicle.entity_id,
                              hp_damage=damage, nominal_hp_damage=tick.hp_damage,
                              module_damage=tick.module_damage, at=tick.at)
                    rack = self.ammo_racks.get(vehicle.entity_id)
                    if vehicle.alive and rack is not None and not rack.destroyed and tick.module_damage > 0:
                        before = rack.critical, rack.destroyed
                        before_reload = rack.reload_speed_factor
                        applied = rack.damage(tick.module_damage)
                        self.emit('module_hit', fire.source, vehicle.entity_id, part='ammo',
                                  damage=applied, health=rack.health, cause='fire', at=tick.at)
                        if before != (rack.critical, rack.destroyed):
                            self._module_changed(vehicle, _AMMO_RACK_EXTRA, 7 if rack.destroyed else 6, tick.at)
                        if rack.destroyed:
                            self.emit('ammo_rack_detonated', fire.source, vehicle.entity_id,
                                      cause='fire', at=tick.at)
                            self._damage_health(vehicle, vehicle.health, fire.source, tick.at,
                                                shell_hit=False, ammo_bay_exploded=True)
                        elif before_reload != rack.reload_speed_factor:
                            self._consumables(vehicle, max(vehicle.consumable_clock, self.simulation_time))
                if fire.active and vehicle.alive and ready == due:
                    self._activate_consumable(vehicle, state, ready, fire_advanced=True)
                if not fire.active:
                    self._announce_fire_stopped(vehicle, due, 'expired')
            if fire.active:
                # Move the monotonic clock without generating a fractional tick.
                fire.advance(until)
        finally:
            self.advancing_fires.remove(vehicle.entity_id)

    def _track_contact(self, contact, now, *, probability_checked=False):
        target = self.vehicles.get(contact.target)
        shooter = self.vehicles.get(contact.shooter)
        if self.proving_ground and not self.proving_ground.can_hit(shooter, target, contact.shot):
            return
        if self.proving_ground and target and self.proving_ground.owners.get(target.entity_id) == contact.shooter:
            series = self.proving_ground.series.get(contact.shooter)
            if series is not None:
                series.contact(contact.shot, direct=True, penetrated=False, damage=0)
        if self.recon is not None and not probability_checked:
            self._recon_impact(contact.shot, shooter, target, contact.at)
        if (not contact.penetrated or target is None or shooter is None or not target.alive
                or target.team == shooter.team or target.sandbox_god_mode):
            return
        if self.hell_effects is not None and self._uprising_blocks_shell(target, contact.shot, contact.at):
            return
        gun = self.guns.get(target.entity_id)
        if (contact.hit.part not in target.tracks and gun is not None
                and contact.hit.part == target.definition.gun.geometry):
            if contact.shell.damage_devices > 0:
                return self._gun_contact(contact, target, gun, max(self.module_clock,min(now,contact.at)),
                                         probability_checked=probability_checked)
            return
        if contact.hit.part not in target.tracks:
            return
        damage = contact.shell.damage_devices
        if damage <= 0:
            return
        # Projectile substeps accumulate floating-point time independently of
        # the fixed grid. Clip only that numerical boundary drift.
        at = max(self.module_clock, min(now, contact.at))
        self._advance_tracks(target, at)
        state = target.tracks[contact.hit.part]
        damage = mad_games.track_damage(target, damage, at)
        before = state.broken,state.critical
        applied = min(state.health,damage)
        state.damage(damage, at)
        if not before[0] and state.broken:
            target.track_assist_sources[contact.hit.part] = (contact.shooter,at)
        self.emit('module_hit',contact.shooter,contact.target,shot=contact.shot,
                  part=contact.hit.part,damage=applied,health=state.health,at=at)
        if before != (state.broken,state.critical) or state.broken and applied > 0:
            self._module_changed(target, contact.hit.part, 5 if state.broken else 4, at,
                                 track_just_broke=state.broken and not before[0])
        return applied > 0

    def _set_airframe_damage(self, vehicle, mask):
        if self.world is not None:
            self.world.set_airframe_damage(vehicle.entity_id, mask)
        vehicle._a10_damage = mask
        vehicle._jet_next = 0.

    def _repair_airframe(self, vehicle):
        if vehicle.alive and getattr(vehicle, '_a10_damage', 0):
            wings = vehicle._a10_damage & 3
            self._set_airframe_damage(vehicle, 0)
            if not wings:
                return
            if self.unlimited_ammo or self.practice and vehicle.account_id is not None:
                stock = dict(vehicle.starting_ammo)
                mags = getattr(vehicle, '_a10_magazines', {})
                for shell in vehicle.definition.weapon.shells:
                    if shell.tag not in airframe.PER_WING:
                        continue
                    sid = shell.compact_id
                    vehicle.ammo_by_shell[sid] = stock.get(sid, 0)
                    # Restore the replaced pod or rails without cancelling any
                    # cooldown or replenishing the rounds fired on the other side.
                    added = wings.bit_count() * airframe.PER_WING[shell.tag]
                    if sid == vehicle.shell_id:
                        vehicle.ammo = vehicle.ammo_by_shell[sid]
                        vehicle.clip = min(vehicle.clip_size, vehicle.ammo, vehicle.clip + added)
                    elif sid in mags:
                        clip, *timers = mags[sid]
                        mags[sid] = (min(stock.get(sid, 0), clip + added), *timers)
            else:
                vehicle._a10_empty_wings |= wings
            self.emit('ammo', vehicle.entity_id)

    def _repair_tracks(self, vehicle, now):
        """Repair kit: full HP for supported local modules."""
        self._repair_airframe(vehicle)
        changed = [part for part,state in vehicle.tracks.items() if state.repair(now)]
        for part in changed:
            self._module_changed(vehicle,part,19,now,sync_track_modifiers=False)
        if changed:
            self._publish_state_modifiers(vehicle)
        gun = self.guns.get(vehicle.entity_id)
        if gun is not None and gun.repair():
            self._module_changed(vehicle,_GUN_EXTRA,19,now)
        engine = self.engines.get(vehicle.entity_id)
        if engine is not None and engine.health < engine.spec.max_health and engine.repair():
            self._module_changed(vehicle,_ENGINE_EXTRA,19,now)
        rack = self.ammo_racks.get(vehicle.entity_id)
        if rack is not None and rack.damaged and rack.repair():
            self._module_changed(vehicle,_AMMO_RACK_EXTRA,19,now)
        fuel = self.fuels.get(vehicle.entity_id)
        if fuel is not None and fuel.repair():
            self._module_changed(vehicle,_FUEL_EXTRA,19,now)

    def _full_reload_rate(self, vehicle):
        """Boost, rack and loader rates already represented in timer work."""
        return (vehicle.reload_speed_factor
                * self.applied_ammo_reload_factors.get(vehicle.entity_id, 1.)
                * self.applied_crew_reload_factors.get(vehicle.entity_id, 1.))

    def _reload_duration(self, vehicle, kind, nominal):
        if vehicle.sandbox_fast_reload:
            return sandbox.reload_limit(vehicle)
        if kind == 'interval':
            return nominal / vehicle.reload_speed_factor * vehicle.interval_factor
        return nominal / self._full_reload_rate(vehicle)

    def _magazine_duration(self, vehicle, kind):
        weapon = vehicle.definition.weapon if vehicle.definition else None
        if kind == 'interval':
            nominal = weapon.interval if weapon else .1
        else:
            nominal = weapon.reload if weapon else 6.
        return self._reload_duration(vehicle, kind, nominal)

    @staticmethod
    def _burst_duration(vehicle):
        return vehicle.definition.weapon.burst_interval / vehicle.reload_speed_factor * vehicle.interval_factor

    def _set_fast_reload(self, vehicle, enabled, *, override=None):
        previous = sandbox.reload_limit(vehicle)
        if override is not None:
            vehicle.sandbox_reload_override = override
        vehicle.sandbox_fast_reload = enabled
        limit = sandbox.reload_limit(vehicle)
        if previous == limit:
            return
        now = self.simulation_time
        weapon = vehicle.definition.weapon if vehicle.definition else None
        kind = vehicle.reload_kind
        if not vehicle.burst_pending:
            if kind == 'interval':
                nominal = weapon.interval if weapon else .1
            else:
                nominal = weapon.reload if weapon else 6.
            duration = self._reload_duration(vehicle, kind, nominal)
            if vehicle.reload_at > now:
                vehicle.reload_at = now + (vehicle.reload_at-now) * duration / vehicle.reload_total
            vehicle.reload_total = duration
        if vehicle.pump_at > now:
            duration = self._reload_duration(vehicle, 'reload', vehicle.pump_times[vehicle.clip])
            vehicle.pump_at = now + (vehicle.pump_at-now) * duration / vehicle.pump_total
            vehicle.pump_total = duration
        if not vehicle.burst_pending:
            self.emit('reload', vehicle.entity_id, delay=max(0., vehicle.reload_at-now),
                      total=vehicle.reload_total)
        if vehicle.pump_times:
            if not vehicle.clip:
                self._emit_pump_gate(vehicle, now)
            self._emit_pump(vehicle, now)
        for state in vehicle.consumables:
            if state is not None:
                state.set_cooldown_limit(now, self._consumable_limit(vehicle, state.spec))
        if self.uprising is not None:
            self.uprising.set_shot_upgrade_cooldown_limit(vehicle.entity_id, now, limit)
            for compact_id, remaining, total in self.uprising.shot_upgrade_statuses(vehicle.entity_id, now):
                if remaining:
                    self.emit('uprising_shot_upgrade_cooldown', vehicle.entity_id, compact_id=compact_id,
                              remaining=remaining, total=total)
        self._consumables(vehicle, now, refresh_cooldowns=True)

    def _configure_ammunition(self, vehicle):
        """Copy the garage loadout; live counts never alias persistent data."""
        weapon = vehicle.definition.weapon if vehicle.definition else None
        heat = getattr(weapon, 'heat_per_round', 0.)
        vehicle.autocannon = Barrel(heat) if heat else None
        shells = weapon.shells if weapon else ()
        default = shells[0].compact_id if shells else 513066
        capacity = weapon.ammo if weapon else 564
        supported = {s.compact_id for s in shells} or {default}
        allowed = (tuple(s.compact_id for s in weapon.ammunition) if weapon and weapon.ammunition
                   else tuple(s.compact_id for s in shells) or (default,))
        raw = vehicle.loadout_shells
        if (raw is None and vehicle.loadout_ammo is None and vehicle.account_id is None
                and vehicle.entity_id in self.training_bots and len(shells) > 1
                and not heat and not getattr(vehicle.definition, 'flight_kind', None)
                and self.sense_match is None and self.football_rules is None):
            raw = _bot_ammo_loadout(weapon, allowed)
        if raw is None:
            count = capacity if vehicle.loadout_ammo is None else vehicle.loadout_ammo
            raw = (default,count)
        if (not raw or len(raw)%2 or len(raw)>64 or
                any(type(n) is not int or n<0 for n in raw)):
            raise ValueError('Invalid ammunition pairs')
        counts = dict.fromkeys(allowed,0)
        seen = set()
        for cd,count in zip(raw[::2],raw[1::2]):
            if cd in seen or cd not in allowed or (count and cd not in supported):
                raise ValueError('Unsupported ammunition loadout')
            seen.add(cd);counts[cd] = count
        if sum(counts.values())>capacity:
            raise ValueError('Invalid vehicle ammunition loadout')
        if getattr(vehicle.definition, 'name', '') == _A10:
            vehicle._a10_empty_wings = 0
            vehicle._a10_magazines = {}
        vehicle.ammo_by_shell = counts
        vehicle.starting_ammo = tuple(counts.items())
        vehicle.selected_shell = next((s.compact_id for s in shells
                                       if counts.get(s.compact_id,0)),default)
        vehicle.next_shell = 0
        vehicle.ammo = counts[vehicle.shell_id]
        vehicle.clip = self._loaded_clip(vehicle)
        vehicle.burst_shell = None
        vehicle.burst_effect = 0
        vehicle.burst_remaining = 0
        vehicle.burst_switch_shell = 0
        vehicle.duplet_pending = False
        vehicle.reload_kind = 'reload'
        vehicle.reload_total = self._reload_duration(vehicle, 'reload', weapon.reload if weapon else 6.)
        if weapon and (vehicle.pump_times or vehicle.clip > 1) and getattr(weapon, 'interval', 0.) > 0.:
            # A ready pump or multi-round magazine's next cycle is the intershot,
            # not the full magazine reload (only the last round triggers full reload).
            vehicle.reload_kind = 'interval'
            vehicle.reload_total = self._reload_duration(vehicle, 'interval', weapon.interval)
        vehicle.pump_at = vehicle.pump_total = 0.
        vehicle.pump_waiting = False

    @staticmethod
    def _loaded_clip(vehicle):
        # A partly filled final magazine remains usable. Its sole round follows
        # the ordinary path rather than being stranded by a burst scheduler.
        return min(vehicle.clip_size,vehicle.ammo)

    def _cancel_burst(self, vehicle):
        """Drop scheduled burst rounds. Their unspent ammunition stays in the rack."""
        if vehicle.burst_pending:
            vehicle.burst_shell = None
            vehicle.burst_effect = 0
            vehicle.burst_remaining = 0
            vehicle.burst_switch_shell = 0
            vehicle.duplet_pending = False
            vehicle.salvo_burst_pending = False
            vehicle.salvo_direction = None
            vehicle.tandem_burst_pending = False
            vehicle.tandem_direction = None
            vehicle.tandem_reload_override = 0.0
            vehicle.reload_at = 0.
            vehicle.reload_kind = 'reload'

    # Pump autoreloader (public game autoreloading-system article, XML times).
    # A shot leaving shells waits its intershot, then refills one; an empty
    # clip refills at once and its first shell can fire immediately. A shot
    # discards refill progress. Each refill takes times[clip] and only moves a
    # spare shell (ammo counts the magazine) into the clip: never free ammo.
    def _pump_segment(self, vehicle, start):
        start_pump_refill(vehicle, start, lambda nominal: self._reload_duration(vehicle, 'reload', nominal))
        if vehicle.salvo_lock_pending and vehicle.pump_at:
            vehicle.salvo_lock_pending = False
            vehicle.pump_at += 3.5
            vehicle.pump_total += 3.5

    def _emit_pump(self, vehicle, now):
        """Immutable refill snapshot; readyGun is loaded with no intershot pending."""
        self.emit('pump_reload',vehicle.entity_id,
                  remaining=max(0.,vehicle.pump_at-now) if vehicle.pump_at else 0.,
                  total=vehicle.pump_total,clip=vehicle.clip,
                  readyGun=bool(vehicle.clip and not vehicle.reload_at and vehicle.alive
                                and not self.finished_at))

    def _emit_pump_gate(self, vehicle, now):
        # An empty pump clip fires when its first refill lands, never earlier.
        if vehicle.pump_at:
            self.emit('reload',vehicle.entity_id,delay=max(0.,vehicle.pump_at-now),total=vehicle.pump_total)

    def _advance_pump(self, vehicle, until, now):
        """Complete refills through until at their exact times, not tick ends."""
        if not vehicle.pump_times:
            return
        for total in advance_pump(vehicle, until, lambda at: self._pump_segment(vehicle, at)):
            self.emit('ammo',vehicle.entity_id)
            if vehicle.clip == 1 and not vehicle.reload_at:
                self.emit('reload',vehicle.entity_id,delay=0.,total=total)
            self._emit_pump(vehicle,now)

    def _stop_pump(self, vehicle):
        if vehicle.pump_at or vehicle.pump_waiting:
            vehicle.pump_at = vehicle.pump_total = 0.
            vehicle.pump_waiting = False
            self._emit_pump(vehicle,self.simulation_time)

    def emit(self, kind, actor=0, target=0, **data):
        if kind in ('feedback', 'health', 'fire_started') and target in self.vehicles:
            vehicle = self.vehicles[target]
            data.setdefault('visible_teams', mad_games.visible_teams(vehicle))
        if diagnostics.get_recorder() is not None:
            diagnostics.event(self, kind, actor, target, data)
        ids = self.practice_client_ids
        self.events.append(BattleEvent(kind, actor, target, data, ids.get(actor), ids.get(target)))
        if kind == 'module_hit' and data.get('damage', 0) > 0:
            vehicle = self.vehicles.get(target)
            if vehicle is not None:
                self._reset_base_capture(vehicle, actor)

    def _publish_base_capture(self):
        points, blocked = self.base_capture.view()
        self.emit('base_points', points=points, blocked=blocked,
                  base_id=self.base_capture.point.base_id)

    def _reset_base_capture(self, vehicle, source):
        supremacy = getattr(self, 'supremacy', None)
        if supremacy is not None:
            before = supremacy.state()
            dropped = supremacy.reset(vehicle.entity_id)
            shooter = self.vehicles.get(source)
            if (dropped and shooter is not None and shooter.team != vehicle.team
                    and any(point.contains(vehicle.pose.position) for point in supremacy.points)):
                shooter.defense_points += dropped
            if supremacy.state() != before:
                self.emit('supremacy', state=supremacy.state(), previous=before)
        capture = getattr(self, 'base_capture', None)
        if capture is None:
            return
        before = capture.view()
        dropped = capture.reset(vehicle.entity_id)
        shooter = self.vehicles.get(source)
        if (dropped and capture.point.contains(vehicle.pose.position)
                and shooter is not None and shooter.team != vehicle.team):
            shooter.defense_points += dropped
        if capture.view() != before:
            self._publish_base_capture()

    def _combat_can_finish(self):
        if self.unlimited_lives or (self.endless and self.uprising is None):
            return False
        if self.room_settings is None:
            return True
        return ({p.team for p in self.players.values() if p.attached}
                == {p.team for p in self.players.values()})

    def _advance_base_capture(self, now):
        capture = self.base_capture
        if capture is None or self.finished_at or self.solo_victory_team:
            return
        before = capture.view()
        members = {vehicle.entity_id: vehicle.team for vehicle in self.vehicles.values()
                   if vehicle.entity_id not in self.practice_slots
                   and vehicle.alive and capture.point.contains(vehicle.pose.position)
                   and (vehicle.account_id is None or self.players[vehicle.account_id].attached)}
        winner = capture.advance(members, self.STEP, now)
        if capture.view() != before:
            self._publish_base_capture()
        if winner and self._combat_can_finish():
            for entity, points in capture.points.items():
                self.vehicles[entity].capture_points += math.floor(points + 1e-8)
            self.emit('base_captured', team=winner, base_id=capture.point.base_id)
            self.finish(winner, 'capture', now)

    def _advance_supremacy(self, now):
        if self.supremacy is None or self.finished_at:
            return
        before = self.supremacy.state()
        living = [v for v in self.vehicles.values() if v.entity_id not in self.practice_slots and v.alive
                  and (v.account_id is None or self.players[v.account_id].attached)]
        members = [{v.entity_id: v.team for v in living if point.contains(v.pose.position)}
                   for point in self.supremacy.points]
        for entity, points in self.supremacy.advance(members, self.STEP, now):
            self.vehicles[entity].capture_points += math.floor(points + 1e-8)
        if self.supremacy.state() != before:
            self.emit('supremacy', state=self.supremacy.state(), previous=before)
        winner = self.supremacy.winner()
        if winner is not None and self._combat_can_finish():
            self.finish(winner, 'supremacy', now)

    def drain_events(self):
        result,self.events = self.events,[]
        return result

    def close(self):
        while not self.advance_close():
            pass

    def advance_close(self):
        if self.closed:
            return True
        self.retiring = True
        self.pending_inputs.clear()
        self.pending_input_counts.clear()
        if self.time_stop is not None:
            if not self.time_stop.abort():
                return False
            self.time_stop = None
        if self._bot_navigation_builder is not None:
            self._bot_navigation_builder.close()
            self._bot_navigation_builder = None
        if self.bot_director is not None and self.bot_director.navigation is not None:
            self.bot_director.navigation.close()
        if self.world is None or self.world.advance_close():
            for scene in self._owned_bot_scenes:
                scene.close()
            self._owned_bot_scenes.clear()
            for scene in self.practice_scenes.values():
                scene.close()
            self.practice_scenes.clear()
            self._recon_point_probe = None
            if self.recon is not None:
                self._recon_contacts.clear()
                self._recon_camouflage_still.clear()
                self.recon = None
            self.closed = True
            return True
        return False

    def vehicle_for(self, account_id):
        if self.sense_match and account_id not in self.players and account_id in self.sense_departed:
            return self.sense_departed[account_id][-1][1]
        return self.vehicles[self.players[account_id].vehicle_id]

    def enable_recon_point_probe(self, *, tolerance):
        """Enable a proximity experiment, not a proven visible-reticle test.

        No LOS, camera origin, visual mesh equivalence, or moving-target pose
        synchronization is established. The caller must select the tolerance;
        1 cm worked for one static Sheridan observation only.
        """
        if self.recon is None or self.closed or self.retiring or self.finished_at:
            raise ValueError('Active opt-in recon is required')
        if (isinstance(tolerance, bool) or not isinstance(tolerance, (int, float))
                or not math.isfinite(tolerance) or not 0 <= tolerance <= 5):
            raise ValueError('Invalid research tolerance')
        if self._recon_point_probe is not None:
            raise ValueError('Recon point probe is already enabled')
        self._recon_point_probe = dict(tolerance=float(tolerance), points={}, next={})

    def _recon_point_probe_update(self, now):
        probe = self._recon_point_probe
        if probe is None or self.recon is None:
            return
        from .recon_target import TargetGeometry, candidates_near_aim_point
        for account, player in self.players.items():
            if account in self._recon_client_aims:
                continue
            observer = self.vehicles[player.vehicle_id]
            if not player.attached or not observer.alive:
                probe['points'].pop(account, None)
                probe['next'].pop(account, None)
                continue
            if now + 1e-9 < probe['next'].get(account, -math.inf):
                continue
            probe['next'][account] = now + .1
            point = probe['points'].get(account)
            targets, unavailable = [], False
            if point is not None:
                for vehicle in self.vehicles.values():
                    if (not vehicle.alive or vehicle.team == observer.team or
                            vehicle.account_id is not None and
                            not self.players[vehicle.account_id].attached):
                        continue
                    try:
                        if self.world is None:
                            raise ValueError('No collision geometry')
                        armor = self.world.assets_for(vehicle.entity_id).armor
                        radius = float(armor.radius)
                        if not math.isfinite(radius) or radius < 0:
                            raise ValueError('Invalid geometry radius')
                        rotation = self.world._dynamic_rotation(vehicle.entity_id)
                        # Validate state before rejecting a distant candidate.
                        armor._parts_for_query(vehicle.movable_armor_state)
                        if math.dist(point, vehicle.pose.position) > radius + probe['tolerance']:
                            continue
                        targets.append(TargetGeometry(vehicle.entity_id, armor, vehicle.pose,
                            vehicle.gun.yaw, vehicle.gun.pitch, rotation, vehicle.movable_armor_state))
                    except (AttributeError, TypeError, ValueError, KeyError):
                        unavailable = True
            result = candidates_near_aim_point(point, targets, max_distance=probe['tolerance']) if point is not None else None
            target = (result.candidates[0].entity_id if result is not None and
                      not unavailable and not result.unavailable and len(result.candidates) == 1 else None)
            self.recon_aim(account, target)

    def recon_client_aim(self, account_id, target_id=None):
        """Refresh negotiated client reticle input; stale input loses lock.

        Keeping an expired entry prevents the approximate point experiment
        from silently taking over a negotiated observer's aim.
        """
        if self.recon is None or account_id not in self.players:
            raise ValueError('No recon observer')
        if target_id is not None and (type(target_id) is not int or target_id <= 0):
            raise ValueError('Invalid recon target ID')
        if target_id is not None:
            target_id = sandbox.vehicle_arena_id(self, target_id)
            if target_id < 0:
                target_id = None
        self._recon_client_aims[account_id] = (target_id, self.simulation_time + .35)
        return self.recon_aim(account_id, target_id)

    def recon_client_clear(self, account_id):
        self._recon_client_aims.pop(account_id, None)
        if self.recon is not None and account_id in self.players:
            self.recon_aim(account_id, None)

    def _recon_client_aim_update(self):
        for account, (target, until) in tuple(self._recon_client_aims.items()):
            self.recon_aim(account, target if self.simulation_time < until else None)

    def recon_aim(self, account_id, target_id=None):
        """Accept an externally verified reticle target at the current sim tick.

        The caller must provide a target every simulation step; None or an
        invalid/friendly/dead target breaks acquisition. This does not infer
        the reticle from the barrel or the server's approximate aim point.
        """
        if self.recon is None:
            raise ValueError('Recon is not enabled')
        if self.closed or self.retiring or self.finished_at or not self.started:
            return False
        player = self.players[account_id]
        observer = self.vehicles[player.vehicle_id]
        if not player.attached or not observer.alive:
            return False
        if target_id is not None and (type(target_id) is not int or target_id <= 0):
            raise ValueError('Invalid recon target ID')
        target = self.vehicles.get(target_id)
        if target is None or target.team == observer.team or not target.alive or mad_games.concealed(target, observer.team):
            target_id = None
        was_marked = (target_id is not None and
                      self.recon.personal_visible(observer.entity_id, target_id, self.simulation_time))
        locked = self.recon.aim(observer.entity_id, target_id, self.simulation_time)
        if locked and not was_marked:
            self.emit('recon_lock', observer.entity_id, target_id, at=self.simulation_time)
        return locked

    def _recon_impact(self, shot, shooter, target, at):
        """Exactly one roll per target and shot, including external contacts."""
        if (self.recon is None or not self.started or self.finished_at or
                shooter is None or target is None or not target.alive or
                shooter.team == target.team or shot in self.resolved_shots):
            return
        seen = self._recon_contacts.setdefault(shot, set())
        if target.entity_id in seen:
            return
        seen.add(target.entity_id)
        # 114 is the selected Coated Optics equipment ID. Vehicle class is
        # read from the pinned national list only if an explicit game root is
        # supplied. A local provisional rule activates installed camouflage
        # after three continuous seconds of near-zero movement.
        optics = 114 in getattr(shooter.definition, 'optional_devices', ())
        since = self._recon_camouflage_still.get(target.entity_id)
        camouflage = since is not None and at - since + 1e-9 >= self.RECON_CAMOUFLAGE_STILL_SECONDS
        light = False
        if self.recon_game is not None and shooter.definition is not None:
            from .recon_catalog import vehicle_class
            try:
                light = vehicle_class(self.recon_game, shooter.definition.nation,
                                      shooter.definition.name) == 'lightTank'
            except (OSError, ValueError, AttributeError):
                # Missing or malformed metadata must not invent a bonus or
                # disrupt the battle; the base probability remains available.
                light = False
        shared = self.recon.hit(shooter.entity_id, shooter.team, target.entity_id, target.team,
                                at, light=light, optics=optics, camouflage=camouflage)
        self.emit('recon_share', shooter.entity_id, target.entity_id,
                  at=at, shared=shared, light=light, optics=optics, camouflage=camouflage)

    def _update_recon_camouflage(self, vehicle, now):
        """Track continuous stillness for the selected camouflage device.

        This is a sandbox approximation, not recovered native behavior. Use
        world velocity when available so drifting or airborne bodies do not
        qualify merely because their forward speed is zero.
        """
        if self.recon is None:
            return
        entity = vehicle.entity_id
        stationary = vehicle.alive and 115 in getattr(vehicle.definition, 'optional_devices', ())
        speed = abs(vehicle.speed)
        motion = getattr(self.world, 'motion', {}).get(entity) if self.world else None
        if motion is not None:
            velocity = getattr(motion, 'velocity', None)
            if velocity is None or len(velocity) != 3:
                stationary = False
            else:
                speed = max(speed, math.sqrt(sum(v*v for v in velocity)))
        yaw_rate = abs(self._track_drive_yaw_rates.get(entity, 0.))
        stationary = (stationary and math.isfinite(speed) and math.isfinite(yaw_rate) and
                      speed < self.RECON_CAMOUFLAGE_STILL_SPEED and
                      yaw_rate < self.RECON_CAMOUFLAGE_STILL_YAW_RATE)
        if stationary:
            self._recon_camouflage_still.setdefault(entity, now)
        else:
            self._recon_camouflage_still.pop(entity, None)

    def ready(self, account_id, now=None):
        if self.building or self.closed or self.retiring:
            raise ValueError('Arena is not ready')
        player = self.players[account_id]
        if player.loaded:
            return
        player.loaded = True
        self.sense_rules.ready_draw(player)
        gun = self.vehicles[player.vehicle_id].gun
        self.emit('ready',actor=player.vehicle_id,yaw_rate=gun.yaw_rate,pitch_rate=gun.pitch_rate)
        self._start_if_ready(now)

    def _start_if_ready(self, now=None):
        if not self.started and not self.finished_at and all(p.loaded for p in self.players.values() if p.attached):
            now = time.monotonic() if now is None else now
            if self.prebattle_seconds and not self.prebattle_end:
                self.prebattle_end = now + self.prebattle_seconds
                self.emit('period', period=2, seconds=self.prebattle_seconds, winner=0)
                if self.boss_role_picker:
                    for player in self.players.values():
                        if player.attached:
                            role = self.big_boss.roles.get(player.vehicle_id, big_boss.BOSS)
                            self.big_boss.selected.setdefault(player.vehicle_id, role)
                    self.boss_picker_refresh_at = now
            if now < self.prebattle_end:
                self._refresh_boss_picker(now)
                if self.bot_director is not None and self.training_bots:
                    prev = getattr(self, '_prebattle_aim_at', None)
                    self._prebattle_aim_at = now
                    dt = self.STEP if prev is None else max(0., min(.05, now - prev))
                    self.bot_director.step_prebattle(now, self.prebattle_end)
                    if dt > 0.:
                        for eid in self.training_bots:
                            bot = self.vehicles.get(eid)
                            if bot is not None and bot.alive:
                                self._aim(bot, dt, bot.pose.yaw)
                        self._record_motion_frame(now)
                return
            self.started = now
            self.last_tick = self.started
            self.simulation_time = self.started
            self.module_clock = self.started
            self.accumulator = 0.
            self.step_count = 0
            self.motion_frame = None
            if self.recon is not None:
                for vehicle in self.vehicles.values():
                    self._update_recon_camouflage(vehicle, self.started)
            if self.uprising and self.uprising.gravitizing:
                for vehicle in self._mode_vehicles():
                    if vehicle.alive:
                        self._add_uprising_respawn_cloak(vehicle, now)
                        self._consumables(vehicle, now)
            if self.mad_games_mode:
                for vehicle in self._mode_vehicles():
                    mad_games.charge_shield(vehicle, now)
                self._update_mad_games(now)
            elif self.team_spotting and self.world is not None:
                self._update_team_spotting(now)
            self._record_motion_frame(self.started)
            if self.sense_match:
                for player in self.players.values():
                    if player.attached:
                        player.sense_intro_pending = False
                        player.sense_intro_until = now + sense_rules.INTRO_SECONDS
            self.emit('period',period=3,seconds=0 if self.endless else self.battle_seconds,winner=0)
            if self.boss_role_picker:
                for player in self.players.values():
                    self.emit('boss_picker', player.vehicle_id, state=1)
            if self.big_boss is not None:
                if self.big_boss.tickets:
                    self.emit('boss_score', tickets=tuple(self.big_boss.tickets))
                for entity_id, role in self.big_boss.roles.items():
                    if role == big_boss.REGENERATOR:
                        shield = self.vehicles[entity_id].consumables[-1]
                        shield.start_cooldown(now, shield.spec.cooldown)
                for entity_id in sorted(self.big_boss.bosses):
                    boss = self.vehicles[entity_id]
                    charge = next(s for s in boss.consumables if s and s.spec is big_boss.MEGASHOT)
                    charge.start_cooldown(now, big_boss.MEGASHOT_INITIAL_COOLDOWN)
                    self._publish_state_modifiers(boss)
            if self.practice_clock_repeats:
                self.practice_timer_at = self.started+self.battle_seconds
            if self.base_capture is not None:
                self._publish_base_capture()
            if self.supremacy is not None:
                self.emit('supremacy', state=self.supremacy.state())

    def control(self, account_id, flags, now=None):
        self.step(time.monotonic() if now is None else now)
        vehicle = self.vehicle_for(account_id)
        if self.players[account_id].attached and vehicle.alive and not self.finished_at:
            vehicle.flags = flags & 15
            vehicle.last_input = self.simulation_time
            airborne = self._vehicle_airborne(vehicle)
            vehicle.airborne_control_active = airborne
            vehicle.airborne_input_until = (
                self.simulation_time + self.AIRBORNE_CONTROL_GRACE
                if airborne and vehicle.flags else 0.)

    def aim_point(self, account_id, point, local=False):
        vehicle = self.vehicle_for(account_id)
        if vehicle.alive:
            # Follow-point RPCs keep the current lock and refine its aim point.
            if vehicle.autoaim_target:
                if self._recon_point_probe is not None:
                    self._recon_point_probe['points'].pop(account_id, None)
                world = tuple(a+b for a,b in zip(point,vehicle.pose.position)) if local else point
                return self.autoaim(account_id,vehicle.autoaim_target,world)
            accepted = vehicle.gun.set_point(point,local)
            if self._recon_point_probe is not None:
                if accepted and not local and len(point) == 3:
                    self._recon_point_probe['points'][account_id] = tuple(point)
                else:
                    self._recon_point_probe['points'].pop(account_id, None)
            return accepted
        return False

    def _sbx_practice_menu(self, account_id, control):
        if self.scenario_editor_allowed(account_id) and self.world is not None:
            player = self.vehicle_for(account_id)
            if control.arg >> 8:
                self._practice_quick_action(player, control.arg >> 8, control.arg & 255)
            else:
                self._practice_menu_action(player, control.arg)

    def _sbx_pick_target(self, account_id, control):
        if (self.scenario_editor_allowed(account_id) and self.practice_game is not None
                and self.world is not None):
            self._pick_practice_target(self.vehicle_for(account_id), control.arg)

    def _sbx_target_ai(self, account_id, control):
        if sandbox.target_ai_available(self, account_id) and self.world is not None:
            self._set_enemy_ai(self.vehicle_for(account_id), control.arg)

    def _sbx_tank_stats(self, account_id, control):
        vehicle = self.vehicle_for(account_id)
        if self.sandbox_enabled and vehicle.alive:
            self._set_sandbox_stat(vehicle, *divmod(control.arg, 256))

    def _sbx_use_ability(self, account_id, control):
        vehicle = self.vehicle_for(account_id)
        slot = control.ability_slot()
        aim_ray = control.ability_camera_ray()
        extra_kwargs = {'aim_ray': aim_ray} if aim_ray is not None else {}
        if (slot == 0 and self.big_boss is not None
                and self.big_boss.roles.get(vehicle.entity_id) == big_boss.SUPPLIER):
            spec = big_boss.ROLE_ACTIVE[big_boss.SUPPLIER][self.big_boss.levels[vehicle.entity_id]]
            self.use_consumable(account_id, spec.ident, now=self.simulation_time, **extra_kwargs)
        elif 0 <= slot < len(self.range_abilities):
            self.use_consumable(account_id, self.range_abilities[slot].ident,
                                now=self.simulation_time, **extra_kwargs)

    def _sbx_toggle_map_border(self, account_id, control):
        if self.sandbox_enabled and self.world is not None:
            self._toggle_map_border(self.vehicle_for(account_id))

    def _sbx_restore_hp(self, account_id, control):
        if self.sandbox_enabled:
            vehicle = self.vehicle_for(account_id)
            self._repair_airframe(vehicle)
            if vehicle.health < vehicle.max_health:
                vehicle.health = vehicle.max_health
                self.emit('sandbox_restore_hp', vehicle.entity_id, health=vehicle.health)

    def _sbx_gravity_jump(self, account_id, control):
        if self.big_boss_mode:
            vehicle = self.vehicle_for(account_id)
            if self._is_boss(vehicle):
                self._boss_blast(vehicle)
            else:
                state = next((s for s in vehicle.consumables if s and s.spec in big_boss.ACTIVE_SPECS), None)
                if state is not None:
                    self._activate_boss_role_ability(vehicle, state, self.simulation_time)
        elif self.battle_mode == gravity.MODE or self.football_rules is not None:
            self._gravity_jump(self.vehicle_for(account_id))
        elif self.mad_games_mode:
            vehicle = self.vehicle_for(account_id)
            if (state := mad_games.irradiator_state(vehicle)) is not None:
                self._activate_mad_irradiator(vehicle, state, self.simulation_time, None)

    def _sbx_next_target(self, account_id, control):
        if self.scenario_editor_allowed(account_id) and self.practice_types:
            vehicle = self.vehicle_for(account_id)
            controls = self._practice_controls(vehicle)
            choices = tuple(self.practice_types)
            controls.practice_target = None
            controls.practice_selection = choices[(choices.index(controls.practice_selection) + 1) % len(choices)]
            self.emit('practice_notice', vehicle.entity_id, notice=controls.practice_selection)

    def _sbx_toggle_target_fire(self, account_id, control):
        if self.scenario_editor_allowed(account_id):
            self._toggle_practice_return_fire(self.vehicle_for(account_id))

    def _sbx_clear_targets(self, account_id, control):
        if self.scenario_editor_allowed(account_id):
            self._clear_practice_targets(self.vehicle_for(account_id))

    def _sbx_remove_target(self, account_id, control):
        if self.scenario_editor_allowed(account_id) and self.world is not None:
            vehicle = self.vehicle_for(account_id)
            controls = self._practice_controls(vehicle)
            entity, _ = self.aim_hit(vehicle)
            if entity in self._owned_targets(vehicle):
                self._remove_practice_targets({entity})
                controls.practice_reuse_slot = entity

    def _sbx_spawn_target(self, account_id, control):
        if self.scenario_editor_allowed(account_id):
            self._spawn_practice_target(self.vehicle_for(account_id))

    def _sbx_teleport(self, account_id, control):
        if self.sandbox_enabled:
            self._teleport_vehicle(self.vehicle_for(account_id))

    _SANDBOX_OP_HANDLERS = {
        sandbox.OP_PRACTICE_MENU: _sbx_practice_menu,
        sandbox.OP_PICK_TARGET: _sbx_pick_target,
        sandbox.OP_TARGET_AI: _sbx_target_ai,
        sandbox.OP_TANK_STATS: _sbx_tank_stats,
        sandbox.OP_USE_ABILITY: _sbx_use_ability,
        sandbox.OP_TOGGLE_MAP_BORDER: _sbx_toggle_map_border,
        sandbox.OP_RESTORE_HP: _sbx_restore_hp,
        sandbox.OP_GRAVITY_JUMP: _sbx_gravity_jump,
        sandbox.OP_NEXT_TARGET: _sbx_next_target,
        sandbox.OP_TOGGLE_TARGET_FIRE: _sbx_toggle_target_fire,
        sandbox.OP_CLEAR_TARGETS: _sbx_clear_targets,
        sandbox.OP_REMOVE_TARGET: _sbx_remove_target,
        sandbox.OP_SPAWN_TARGET: _sbx_spawn_target,
        sandbox.OP_TELEPORT: _sbx_teleport,
    }

    def _apply_sandbox_held(self, account_id, control):
        self._sandbox_inputs[account_id] = (self.simulation_time, control)
        if not self.sandbox_enabled:
            return
        vehicle = self.vehicle_for(account_id)
        if vehicle.sandbox_reload_override is None:
            self._set_fast_reload(vehicle, bool(control.held & sandbox.FAST_RELOAD))
        was_god = vehicle.sandbox_god_mode
        vehicle.sandbox_god_mode = bool(control.held & sandbox.GOD_MODE)
        if vehicle.sandbox_god_mode and not was_god:
            self._stop_fire(vehicle, self.simulation_time, 'extinguished')
            self._repair_tracks(vehicle, self.simulation_time)
            self._heal_crew(vehicle, self.simulation_time)
            if vehicle.health < vehicle.max_health:
                vehicle.health = vehicle.max_health
                self.emit('sandbox_restore_hp', vehicle.entity_id, health=vehicle.health)

    def sandbox_control(self, account_id, control):
        if self.sense_lobby:
            return
        player = self.players.get(account_id)
        timeline = getattr(self, 'time_stop', None)
        if control.op == sandbox.OP_AUTOCANNON:
            if (sandbox.autocannon_report(self, account_id, control) and player.attached
                    and player.loaded and control.token == sandbox.token(self)
                    and self.started and not self.finished_at):
                vehicle = self.vehicles[player.vehicle_id]
                if vehicle.alive:
                    vehicle.autocannon.held_until = (
                        self.simulation_time + TRIGGER_LEASE if control.arg else 0.)
            return
        if self.sense_abilities is not None:
            if control.op in (sandbox.OP_USE_ABILITY, sandbox.OP_ITEM_TRIGGER):
                if (player and player.attached and player.loaded and account_id not in self.autopilot_accounts
                        and self.started and not self.finished_at and control.token == sandbox.token(self)):
                    vehicle = self.vehicle_for(account_id)
                    if control.op == sandbox.OP_ITEM_TRIGGER:
                        if self.sense_equipment.equipped(vehicle) is not None:
                            self.sense_equipment.fire(self, vehicle, self.simulation_time)
                        return
                    self.sense_abilities.activate(self, vehicle, control.ability_slot(),
                                                  self.simulation_time, aim_ray=control.ability_camera_ray())
                return
            if not self.sense_sandbox:
                return
        if control.op == sandbox.OP_TIME_STOP:
            if timeline and control.token == sandbox.token(self) and player is not None:
                timeline.toggle(account_id)
            return
        if timeline and account_id == timeline.account:
            if control.token == sandbox.token(self):
                timeline.missile_control(control)
                if control.op == sandbox.OP_GRAVITY_JUMP:
                    timeline.request_ability()
            return
        if control.op in (sandbox.OP_BOSS_PICK_ROLE, sandbox.OP_BOSS_RESPAWN):
            if (self.boss_role_picker and player and player.attached and player.loaded
                    and control.token == sandbox.token(self) and not self.finished_at):
                if control.op == sandbox.OP_BOSS_PICK_ROLE:
                    self._pick_boss_role(player, control.arg)
                elif self.started and self.world is not None:
                    vehicle = self.vehicles[player.vehicle_id]
                    if vehicle.alive:
                        self._damage_health(vehicle, vehicle.health, None, self.simulation_time,
                                            shell_hit=False, manual_respawn=True)
            return
        if (not (self.sandbox_enabled or self.battle_mode == gravity.MODE or self.big_boss_mode or self.mad_games_mode
                 or (self.football_rules is not None and control.op == sandbox.OP_GRAVITY_JUMP)
                 or sandbox.pilot_report(self, account_id, control)
                 or sandbox.salvo_report(self, account_id, control))
                or control.token != sandbox.token(self)
                or not player or not player.attached or not player.loaded
                or not self.started or self.finished_at or not self.vehicle_for(account_id).alive):
            return
        if control.op in sandbox._FRAME_OPS:
            self._apply_sandbox_held(account_id, control)
        handler = self._SANDBOX_OP_HANDLERS.get(control.op)
        if handler is not None:
            handler(self, account_id, control)

    def _toggle_map_border(self, vehicle):
        world = self.world
        entity = vehicle.entity_id
        if entity not in world.open_map_borders:
            world.open_map_borders = world.open_map_borders | {entity}
            notice = sandbox.MAP_BORDER_OPEN
        elif world._inside(vehicle.pose, entity, bounds=world.assets.bounds):
            world.open_map_borders = world.open_map_borders - {entity}
            notice = sandbox.MAP_BORDER_CLOSED
        else:
            notice = sandbox.MAP_BORDER_OUTSIDE
        self.emit('sandbox_map_border', entity, notice=notice)

    def _set_enemy_ai(self, player_vehicle, selection):
        everyone, difficulty = sandbox.AI_SELECTIONS[selection]
        editor = self.scenario_editor_allowed(player_vehicle.account_id)
        group = ((self._owned_targets(player_vehicle) | self.training_bots.keys())
                 if editor else self.training_bots)
        if not everyone:
            entity, _ = self.aim_hit(player_vehicle)
            group = (entity,) if entity in group else ()
        targets = [self.vehicles[entity] for entity in sorted(group)
                   if self.vehicles[entity].team != player_vehicle.team
                   and (self.vehicles[entity].alive or everyone and entity in self.training_bots)]
        for target in targets:
            entity = target.entity_id
            if entity in self.practice_slots:
                if difficulty is None:
                    self.practice_gunners.pop(entity, None)
                elif entity in self.practice_gunners:
                    self.practice_gunners[entity].set_difficulty(difficulty)
                else:
                    self.practice_gunners[entity] = TrainingBot(entity, difficulty)
            elif difficulty is None:
                self.disabled_training_bots.add(entity)
            else:
                self.disabled_training_bots.discard(entity)
                self.training_bots[entity].set_difficulty(difficulty)
            if difficulty is None:
                target.flags = 0
                self._cancel_burst(target)
                self._stop_fire(target, self.simulation_time, 'sandbox_ai')
        self.emit('sandbox_ai', player_vehicle.entity_id, count=len(targets),
                  difficulty=difficulty, everyone=bool(everyone))

    def _teleport_vehicle(self, vehicle):
        if self.world is None:
            return
        entity = vehicle.entity_id
        _, (x, _, z) = self.aim_hit(vehicle, ray=self._ability_ray(vehicle))
        pose = self.world.training_placement(entity, x, z, vehicle.pose.yaw, stationary=True)
        if pose is None:
            return
        vx, _, vz = self.world.motion[entity].velocity
        ground = self.world.ground_motion.get(entity)
        if ground is not None and ground.active and ground.velocity is not None:
            vx,vz = ground.velocity
        forward_x, forward_z = math.sin(pose.yaw), math.cos(pose.yaw)
        self.world.relocate_training_body(entity, pose,
            motion=Motion(CollisionWorld._road_velocity(pose, vx, vz)))
        if abs(vx*forward_z-vz*forward_x) > .001:
            self.world.ground_motion[entity] = GroundMotion((vx, vz), active=True)
        vehicle.pose = pose
        self._close_airspace(entity)
        vehicle.speed = vx*forward_x+vz*forward_z
        self.motion_frame = None
        for state in (self._sandbox_flights, self._aircraft_flights, self._landing_airborne_since, self._landing_skids,
                      self._track_drive_motion, self._track_drive_yaw_rates,
                      self._track_drive_track_rates, self.fall_hp_carry):
            state.pop(entity, None)
        for track in vehicle.tracks:
            self.track_fall_peaks.pop((entity, track), None)
        self.emit('sandbox_teleport', entity, position=pose.position,
                  yaw=pose.yaw, pitch=pose.pitch, roll=pose.roll)

    def _gravity_jump(self, vehicle):
        entity = vehicle.entity_id
        now = self.simulation_time
        state = next((s for s in vehicle.consumables if s and s.spec is GRAVITY_JUMP_SPEC), None)
        if (state is None or now < state.ready_at or self.world is None or not vehicle.alive
                or not self.started or self.finished_at or self.battle_mode == uprising.GRAVITIZING):
            return False
        from .consumables import gravity_jump
        delta = gravity_jump(self.world, entity, vehicle.speed, vehicle.pose.yaw, vehicle.definition.mass,
                             protect_landing=self.sense_match is not None, low_gravity=self.gravity_mode)
        if delta is not None:
            state.activate(now)
            self.emit('gravity_jump', entity, velocity=delta, compact_id=state.spec.compact_id)
            return True
        return False

    def _suspended_entities(self):
        return self.world.suspended_entities if isinstance(self.world, CollisionWorld) else ()

    def _heal_health(self, source, target, amount, *, reason=0):
        if not target.alive or target.entity_id in self._suspended_entities():
            return 0
        healed = min(target.max_health-target.health, round(amount))
        if healed > 0:
            target.health += healed
            self.emit('health', source.entity_id, target.entity_id, health=target.health, healed=healed,
                      **({'health_reason': reason} if reason else {}))
        return max(0, healed)

    def _restore_vehicle(self, entity, pose, *, replacement=None, custom_set=0):
        previous = self.vehicles[entity]
        descriptor, shells, specs, camouflage = replacement if replacement is not None else (
            previous.descriptor, previous.loadout_shells,
            tuple(slot.spec if slot else None for slot in previous.consumables
                  if slot is None or slot.spec not in uprising.RESPAWN_CLOAKS), previous.camouflage)
        restored = Vehicle(entity, previous.account_id, previous.nickname, previous.team,
                           descriptor, pose, loadout_ammo=previous.loadout_ammo,
                           loadout_shells=shells, camouflage=camouflage,
                           custom_set=previous.custom_set if replacement is None else custom_set,
                           generation=previous.generation + 1,
                           consumables=tuple(self._new_consumable(previous, spec) if spec else None
                                             for spec in specs))
        restored.sandbox_fast_reload = previous.sandbox_fast_reload
        restored.sandbox_reload_override = previous.sandbox_reload_override
        if getattr(previous, 'sandbox_boost', False):
            restored.sandbox_boost = True
        restored.sandbox_boost_strength = previous.sandbox_boost_strength
        restored.sandbox_preset = previous.sandbox_preset
        restored.sandbox_god_mode = previous.sandbox_god_mode
        restored.sandbox_stats = dict(previous.sandbox_stats)
        previous_abilities = None
        if (selection := self.boss_pending_roles.pop(entity, None)) is not None:
            previous_abilities = self._pin_boss_role(restored, *selection)
        elif (entity not in self.practice_slots and self.big_boss is not None
              and (replacement is not None or entity in self.big_boss.roles)):
            if replacement is None:
                self.big_boss.assign_role(entity)
            previous_abilities = self._set_boss_role_ability(restored)
        if replacement is not None or self.unlimited_lives or self.uprising is not None:
            for field in ('shots', 'hits', 'damage', 'blocked_damage', 'assisted_damage',
                          'kills', 'direct_hits', 'piercings', 'damage_received', 'hits_received',
                          'piercings_received', 'distance', 'capture_points', 'defense_points'):
                setattr(restored, field, getattr(previous, field))
        restored.consumable_clock = self.simulation_time
        if (fire := self.fires.get(entity)) is not None and fire.active:
            fire.stop(self.simulation_time)
        self.pending_ignitions.pop(entity, None)
        self.announced_fires.discard(entity)
        self.fire_hp_carry.pop(entity, None)
        self.fire_tick_indices.pop(entity, None)
        self._configure_battle_vehicle(restored, self.world.assets_for(entity))
        if restored.sandbox_stats:
            self._update_sandbox_health(restored)
            restored.gun.set_factors(self._crew_role_factor(restored, 'gunner')
                                     * sandbox.stat_bonus(restored, sandbox.STAT_TURRET), 1.)
        if self.mad_games_mode and entity not in self.practice_slots:
            self._clear_mad_irradiator(restored)
            self._install_mad_games_ability(restored)
            mad_games.charge_shield(restored, self.simulation_time)
        if self.uprising is not None and entity not in self.practice_slots:
            self._install_uprising_ability(restored)
        if self.team_spotting:
            restored.mad_unspotted = not self._is_boss(restored)
        if self.sense_spotting:
            restored.sense_spotted_by = {}
        restored.movable_armor_state = self._movable_armor_snapshot_at(restored, self.simulation_time)
        if previous._a10_damage:
            self.world.set_airframe_damage(entity, 0)
        self.world.relocate_training_body(entity, pose)
        self.world.set_turret(0., entity)
        if entity in self.ram_detached_hulls:
            self.ram_detached_hulls.remove(entity)
            self.emit('ram_turret_restored', entity)
        self._retire_ram_turret(entity)
        self.vehicles[entity] = restored
        self._spawn_mode_rules(restored, now=self.simulation_time)
        if self.bot_director is not None:
            self.bot_director.orders.respawn(entity)
        if self.hell_effects is not None and entity not in self.practice_slots:
            self._clear_uprising_mark(entity)
            self._clear_uprising_curse(entity)
            self.hell_effects.history.pop(entity, None)
            self.hell_effects.protected_shots = {key for key in self.hell_effects.protected_shots if key[1] != entity}
        if previous_abilities is not None:
            self._emit_boss_role(entity, previous_abilities)
        self.motion_frame = None
        self._clear_vehicle_motion(previous)
        return restored

    def _close_airspace(self, entity):
        opened = getattr(self.world, 'airspace_entities', None)
        if isinstance(opened, (set, frozenset)) and entity in opened:
            self.world.airspace_entities = opened - {entity}

    def _clear_vehicle_motion(self, vehicle):
        entity = vehicle.entity_id
        self._close_airspace(entity)
        self._sandbox_inputs.pop(vehicle.account_id, None)
        if vehicle.autocannon is not None:
            vehicle.autocannon.held_until = 0.
        for state in (self._sandbox_flights, self._aircraft_flights, self._landing_airborne_since, self._landing_skids,
                      self._track_drive_motion, self._track_drive_yaw_rates, self._track_drive_track_rates,
                      self._track_repair_hud_extra, self.fall_hp_carry):
            state.pop(entity, None)
        for track in vehicle.tracks:
            self.track_fall_peaks.pop((entity, track), None)

    def reserve_training_seat(self, account_id):
        self.cancel_time_stop(account_id)
        vehicle = self.vehicle_for(account_id)
        self.hangar_players.add(account_id)
        self.players[account_id].loaded = False
        vehicle.flags = 0
        vehicle.airborne_input_until = 0.
        vehicle.sandbox_god_mode = False
        vehicle.sandbox_boost = False
        vehicle.sandbox_boost_strength = None
        self._set_fast_reload(vehicle, False)
        vehicle.sandbox_reload_override = None
        self._clear_sandbox_stats(vehicle)
        self._cancel_burst(vehicle)
        vehicle.autoaim_target, vehicle.autoaim_offset = 0, None
        vehicle.gun.set_angles(vehicle.gun.yaw, vehicle.gun.pitch)
        self.respawn_at.pop(vehicle.entity_id, None)
        self.boss_pending_roles.pop(vehicle.entity_id, None)
        self._sandbox_inputs.pop(account_id, None)

    def cancel_time_stop(self, account_id):
        if (equipment := getattr(self, 'sense_equipment', None)) is not None:
            equipment.cancel_action(self, self.vehicle_for(account_id), self.simulation_time)
        if (timeline := getattr(self, 'time_stop', None)) is not None and timeline.cancel(account_id):
            self.motion_frame = None

    def reenter_training(self, account_id, scene, shells, consumables, *, camouflage=0, custom_set=0):
        previous = self.vehicle_for(account_id)
        entity = previous.entity_id
        if self.time_stop is not None and self.time_stop.entity == entity:
            raise TrainingSpawnUnavailable('Time Stop return is waiting for a safe spawn')
        # Validate the persistent loadout before changing the physics body.
        candidate = Vehicle(entity, account_id, previous.nickname, previous.team,
                            scene.definition.descriptor, previous.pose,
                            definition=scene.definition, loadout_shells=shells)
        self._configure_ammunition(candidate)
        if self.range_abilities:
            consumables += (None,) * max(0, 3-len(consumables)) + self.range_abilities
        if self._has_jump(scene.definition):
            consumables += (None,) * max(0, 3-len(consumables)) + (GRAVITY_JUMP_SPEC,)
        from .map_catalog import map_team_capacity
        team_spawns = getattr(self.map_spec, 'team_spawns', None)
        capacity = min(map(len, team_spawns)) if team_spawns else map_team_capacity(self.map_id)
        spawns = ((*training_spawn(self.map_spec, previous.team, slot),
                   training_yaw(self.map_spec, previous.team, slot))
                  for slot in range(capacity))
        enemy_positions = [vehicle.pose.position for vehicle in self.vehicles.values()
                           if vehicle.team != previous.team and vehicle.alive
                           and self._player_attached(vehicle)]
        if enemy_positions:
            def clearance(spawn):
                x, z, _ = spawn
                return min((x-enemy_x)**2 + (z-enemy_z)**2
                           for enemy_x, _, enemy_z in enemy_positions)

            spawns = sorted(spawns, key=clearance, reverse=True)
        changed_geometry = scene is not self.world.assets_for(entity)
        if not changed_geometry:
            pose = next((placement for x, z, yaw in spawns if
                         (placement := self.world.training_placement(entity, x, z, yaw,
                                                                     stationary=True)) is not None), None)
        else:
            pose = self.world.replace_training_body(entity, scene, spawns)
        if pose is None:
            raise TrainingSpawnUnavailable('All team spawn points are occupied')
        self._lose_target(entity)
        vehicle = self._restore_vehicle(entity, pose, custom_set=custom_set,
                                        replacement=(scene.definition.descriptor, shells, consumables, camouflage))
        if previous.alive and (not self.unlimited_lives or self.big_boss and self.big_boss.tickets):
            fraction = previous.health / previous.max_health
            vehicle.health = max(1, int(vehicle.max_health * fraction + .5))
        if self.uprising is not None:
            if not previous.alive:
                self._add_uprising_respawn_cloak(vehicle, self.simulation_time)
            self._consumables(vehicle, self.simulation_time)
        if changed_geometry:
            self._refresh_training_geometry()
        self._restore_range_for_reentry()
        self.hangar_players.remove(account_id)
        self.emit('training_reentry', entity)

    def _refresh_training_geometry(self):
        if self.time_stop is not None:
            self.time_stop.refresh_geometry()

    def _advance_respawns(self, now):
        if not self.respawn_at or self.world is None:
            return
        from .map_catalog import map_team_capacity
        team_spawns = getattr(self.map_spec, 'team_spawns', None)
        capacity = min(map(len, team_spawns)) if team_spawns else map_team_capacity(self.map_id)
        stagger = self.large_teams
        cursor = self._capacity_respawn_cursor
        for entity, due in tuple(self.respawn_at.items()):
            if now < due:
                if (self.uprising is not None or self.sense_match) and self.vehicles[entity].account_id is not None:
                    remaining = due - now
                    if math.ceil(remaining) < math.ceil(remaining + self.STEP):
                        # The native timer listener may be created after the
                        # death packet. Refresh the value on every second edge.
                        self.emit('sense_respawn' if self.sense_match else 'uprising_clock',
                                  entity, seconds=remaining)
                continue
            previous = self.vehicles[entity]
            if not self._player_attached(previous):
                self.respawn_at.pop(entity)
                cursor.pop(entity, None)
                continue
            retry_due, slot = cursor.pop(entity, (None, 0))
            first_slot = slot if retry_due == due else 0
            slots = range(first_slot, first_slot + 1) if stagger else range(capacity)
            if self.sense_match:
                pads = self.sense_match.respawns(previous, self.vehicles)
                slots = range(len(pads))
            for slot in slots:
                if self.sense_match:
                    x, z, yaw = pads[slot]
                elif self.proving_ground and entity in self.proving_ground.arena_deaths:
                    x, z, yaw = proving_ground_rules.pvp_spawn(previous.team, slot)
                else:
                    x, z = training_spawn(self.map_spec, previous.team, slot)
                    yaw = training_yaw(self.map_spec, previous.team, slot)
                pose = self.world.training_placement(entity, x, z, yaw)
                clear = getattr(self.world, 'sense_spawn_clear', None) if self.sense_match else None
                if pose is not None and (clear is None or clear(pose)):
                    critical, destroyed = self.module_state(previous)
                    vehicle = self._restore_vehicle(entity, pose)
                    self.respawn_at.pop(entity)
                    if self.proving_ground:
                        self.proving_ground.arena_deaths.discard(entity)
                    if self.uprising is not None:
                        limit = sandbox.reload_limit(vehicle)
                        self.uprising.on_respawn(entity, bot=vehicle.account_id is None, now=now,
                                                 cooldown_limit=limit)
                        self._add_uprising_respawn_cloak(vehicle, now)
                    if self.boss_effects is not None and self._is_boss(vehicle):
                        # Defer boss particle aura until after the client finishes rebuilding
                        # the revived model's particle tree (prevents freeze/crash on respawn).
                        self.boss_aura_at[entity] = now + 1.0
                    if self.boss_role_picker and vehicle.account_id is not None:
                        self.emit('boss_picker', entity, state=1)
                    respawn = dict(first=False, position=pose.position, repaired=critical+destroyed,
                                   health_reason=9)
                    if self.sense_match:
                        respawn.update(max_health=vehicle.max_health, health=vehicle.health)
                    self.emit('practice_spawn', entity, **respawn)
                    if self.uprising is not None:
                        self._consumables(vehicle, now)
                    self.emit('ready', entity, yaw_rate=vehicle.gun.yaw_rate,
                              pitch_rate=vehicle.gun.pitch_rate, respawn=True)
                    break
            else:
                if stagger and first_slot + 1 < capacity:
                    # A crowded spawn may require a full sweep. Requeue this
                    # entity behind other due respawns with the next slot.
                    self.respawn_at.pop(entity)
                    self.respawn_at[entity] = now
                    cursor[entity] = (now, first_slot + 1)
                else:
                    self.respawn_at[entity] = now+.5
            if stagger:
                return

    def _award_elixir(self, vehicle, amount):
        state = self.uprising
        entity = vehicle.entity_id
        choosing = vehicle.account_id is not None and entity in self.respawn_at
        previous = state.offers(entity) if choosing else ()
        balance = state.earn(entity, amount)
        if balance is not None and vehicle.account_id is not None:
            self.emit('uprising_elixir', entity, balance=balance)
            if choosing and (offers := state.offers(entity)) != previous:
                self.emit('uprising_offers', entity, offers=offers)

    def _active_sandbox_control(self, vehicle, now):
        if not (vehicle.alive and vehicle.account_id is not None and self._player_attached(vehicle)):
            return None
        entry = self._sandbox_inputs.get(vehicle.account_id)
        return entry[1] if entry and now-entry[0] <= sandbox.INPUT_LEASE else None

    def _sandbox_frame(self, now, dt):
        flying, piloted = set(), set()
        for vehicle in self.vehicles.values():
            if vehicle.account_id is None:
                continue
            control = self._active_sandbox_control(vehicle, now)
            flags = control.held if control else 0
            strength = vehicle.sandbox_boost_strength
            vehicle.sandbox_boost = bool(flags & sandbox.BOOST) if strength is None else bool(strength)
            entity = vehicle.entity_id
            if not (self.world and self.world.supports_flight
                    and vehicle.alive and self._player_attached(vehicle)):
                self._sandbox_flights.pop(entity, None)
                self._aircraft_flights.pop(entity, None)
                # A wreck can still be hundreds of metres past the tank
                # border. Keep its limits until removal/respawn, even if it
                # settles on the outer mesh, to avoid warping it back in.
                if vehicle.alive:
                    self._close_airspace(entity)
                continue
            radar_range = float(getattr(vehicle.definition, 'radar_range', 0.0) or 0.0)
            if radar_range > 0.0:
                self._emit_radar_hud(vehicle, radar_range, now)
            state = self.world.motion[entity]
            if control is None:
                # Focus loss pauses input reports. Keep the flight switch,
                # while thrust, climb and steering still require fresh input.
                last = self._sandbox_inputs.get(vehicle.account_id)
                if last is not None:
                    flags |= last[1].held & sandbox.FLIGHT
            flight_spec = _FLIGHT_SPECS.get(getattr(vehicle.definition, 'flight_kind', ''))
            if flight_spec is not None:
                eng_key = bool(flags & sandbox.ENGINE_TOGGLE)
                if eng_key and not getattr(vehicle, '_engine_key_prev', False):
                    vehicle._engine_off = not getattr(vehicle, '_engine_off', False)
                vehicle._engine_key_prev = eng_key
                engine = self.engines.get(entity)
                engine_off = bool(getattr(vehicle, '_engine_off', False)
                                  or (engine is not None and engine.destroyed))
                jet = flight_spec.jet_assist
                x, y, z = vehicle.pose.position
                ground_y = self.world.flight_height(x, z) if jet else self.terrain.height(x, z)
                alt_agl = max(0.0, float(y) - float(ground_y))
                controller = self._aircraft_flights.get(entity)
                if controller is None:
                    if engine_off or not (flags & sandbox.ASCEND):
                        # Ground taxi mode on landing gear until pilot starts engine and presses Space (ASCEND).
                        vehicle._touchdown_hold = 0.0
                        if engine_off:
                            vehicle.engine_mode = (0, 0)
                        self._step_flares(vehicle, state.velocity, flags, now)
                        self._emit_flight_hud(vehicle, None, state.velocity, ground_y, now)
                        continue
                    controller = self._aircraft_flights[entity] = FlightController(flight_spec)
                    vehicle._touchdown_hold = 0.0
                    if flight_spec.kind.value == 'airplane':
                        # Catapult takeoff boost so fixed-wing jets clear spawn buildings cleanly
                        yaw = float(vehicle.pose.yaw)
                        launch_vel = (math.sin(yaw) * 32.0, 20.0, math.cos(yaw) * 32.0)
                        if not self.world.set_flight_velocity(entity, launch_vel, (0., 0., 0.), sandbox_landing=False):
                            self._aircraft_flights.pop(entity, None)
                            continue
                        if jet:
                            # Do not change the tank sandbox border switch, even on a failed launch.
                            self.world.airspace_entities = self.world.airspace_entities | {entity}
                        controller.state.throttle = 0.78
                        controller.state.airspeed = 32.0
                        controller.state.launch_remaining = 2.25 if jet else 0.
                        if jet and control and control.y < 0. and not flags & sandbox.MISSILE_VIEW:
                            controller.state.launch_pitch = math.asin(control.direction()[1])
                        flying.add(entity)
                        piloted.add(entity)
                        self._step_flares(vehicle, launch_vel, flags, now)
                        self._emit_flight_hud(vehicle, controller, launch_vel, ground_y, now)
                        continue
                want_land = (
                    flight_spec.kind.value == 'helicopter'
                    and (state.grounded or alt_agl <= flight_spec.min_clearance + 0.55)
                    and (
                        engine_off
                        or ((flags & sandbox.DESCEND) and not (flags & sandbox.ASCEND) and state.velocity[1] <= 0.8)
                    )
                )
                jet_landing = (jet and controller.state.landing and state.velocity[1] <= .8
                               and self.world.assets.bounds[0] <= x <= self.world.assets.bounds[2]
                               and self.world.assets.bounds[1] <= z <= self.world.assets.bounds[3]
                               and (state.grounded or alt_agl <= .8))
                if want_land or jet_landing:
                    vehicle._touchdown_hold = getattr(vehicle, '_touchdown_hold', 0.0) + dt
                    if jet_landing or engine_off or vehicle._touchdown_hold >= 0.25:
                        self._aircraft_flights.pop(entity, None)
                        self._close_airspace(entity)
                        vehicle._touchdown_hold = 0.0
                        vx, _, vz = state.velocity
                        self.world.set_flight_velocity(
                            entity, (vx * 0.5, -1.5, vz * 0.5), (0., 0., 0.), sandbox_landing=True
                        )
                        if engine_off:
                            vehicle.engine_mode = (0, 0)
                        self._step_flares(vehicle, state.velocity, flags, now)
                        self._emit_flight_hud(vehicle, None, state.velocity, ground_y, now)
                        continue
                else:
                    vehicle._touchdown_hold = 0.0
                piloted.add(entity)
                drive = 0 if engine_off and not jet else self._active_control_flags(vehicle, now)
                eff_flags = ((flags & ~(sandbox.ASCEND | sandbox.BOOST)) | sandbox.DESCEND
                             if engine_off and not jet else flags)
                if jet:
                    aim_dir = ((control.x, control.y, control.z)
                               if control and not flags & sandbox.MISSILE_VIEW else None)
                else:
                    _, aim_dir = self.shot_ray(vehicle)
                finp = FlightInput.from_sandbox(
                    drive, eff_flags, aim_dir=aim_dir, kind=flight_spec.kind,
                    hover=(False if engine_off else (not bool(flags & sandbox.FLIGHT)))
                    if flight_spec.kind.value == 'helicopter' else None,
                )
                if jet:
                    vx, _, vz = state.velocity
                    terrain_ahead = None
                    if engine_off or controller.state.throttle < JET_IDLE_THROTTLE:
                        terrain_ahead = self.world.flight_terrain_ahead(x, z, vx, vz)
                    finp = dataclasses.replace(
                        finp, engine_off=engine_off, brake=bool(flags & sandbox.AIRBRAKE),
                        yaw=float(bool(flags & sandbox.RUDDER_RIGHT)) - float(bool(flags & sandbox.RUDDER_LEFT)),
                        free_look=bool(flags & sandbox.FREE_LOOK), terrain_ahead=terrain_ahead,
                        landing_bounds=self.world.assets.bounds,
                    )
                velocity, spin = controller.step(
                    vehicle.pose, state.velocity, self.world.flight_spin(entity),
                    ground_y, finp, self.world.GRAVITY, dt,
                    bounds=self.world.movement_bounds(entity),
                    damage_mask=getattr(vehicle, '_a10_damage', 0),
                )
                if self.world.set_flight_velocity(entity, velocity, spin, sandbox_landing=False):
                    flying.add(entity)
                    vehicle.engine_mode = (0, 0) if engine_off else ((3, drive & 15) if drive else (1, 0))
                self._step_flares(vehicle, velocity, flags, now)
                self._emit_flight_hud(vehicle, controller, velocity, ground_y, now)
                continue
            flight = self._sandbox_flights.get(entity)
            if flags & sandbox.FLIGHT:
                if flight is None:
                    flight = self._sandbox_flights[entity] = sandbox.Flight(
                        vehicle.pose.position[1] + (4. if state.grounded else 0.))
                piloted.add(entity)
            else:
                self._sandbox_flights.pop(entity, None)
                if flight is not None and not state.grounded:
                    vx, vy, vz = state.velocity
                    self.world.set_flight_velocity(entity, (vx, min(vy, -4.), vz), (0., 0., 0.),
                                                   sandbox_landing=True)
                continue
            x, _, z = vehicle.pose.position
            drive = self._active_control_flags(vehicle, now) if control is not None else 0
            velocity, spin = sandbox.flight_velocity(flight, vehicle.pose, state.velocity,
                self.world.flight_spin(entity), self.terrain.height(x,z), drive, flags,
                self.world.GRAVITY, dt, bounds=self.world.movement_bounds(entity))
            if self.world.set_flight_velocity(entity, velocity, spin, sandbox_landing=False):
                flying.add(entity)
                vehicle.engine_mode = (3, drive & 15) if drive else (1, 0)
        self._bot_aircraft_frame(now, dt, flying, piloted)
        return flying, piloted

    def _bot_aircraft_frame(self, now, dt, flying, piloted):
        """Autonomous flight pilot for bot-controlled aircraft (A-10A jet and Ka-50 helicopter)."""
        if not (self.started and not self.finished_at and self.world
                and self.world.supports_flight and self.training_bots):
            return
        bounds = self.world.assets.bounds
        cx = (bounds[0] + bounds[2]) * 0.5
        cz = (bounds[1] + bounds[3]) * 0.5
        for entity, ai in self.training_bots.items():
            vehicle = self.vehicles.get(entity)
            if vehicle is None or vehicle.account_id is not None:
                continue
            flight_spec = _FLIGHT_SPECS.get(getattr(vehicle.definition, 'flight_kind', ''))
            if flight_spec is None:
                continue
            if not vehicle.alive or entity not in self.world.motion:
                self._aircraft_flights.pop(entity, None)
                continue
            engine = self.engines.get(entity)
            engine_off = bool(getattr(vehicle, '_engine_off', False)
                              or (engine is not None and engine.destroyed))
            jet = flight_spec.jet_assist
            is_heli = flight_spec.kind.value == 'helicopter'
            x, y, z = vehicle.pose.position
            ground_y = self.world.flight_height(x, z) if jet else self.terrain.height(x, z)
            alt_agl = max(0.0, float(y) - float(ground_y))
            state = self.world.motion[entity]
            controller = self._aircraft_flights.get(entity)
            if controller is None:
                if engine_off or (jet and self.step_count < 60):
                    continue
                controller = self._aircraft_flights[entity] = FlightController(flight_spec)
                vehicle._touchdown_hold = 0.0
                if flight_spec.kind.value == 'airplane':
                    yaw = float(vehicle.pose.yaw)
                    launch_vel = (math.sin(yaw) * 32.0, 20.0, math.cos(yaw) * 32.0)
                    if not self.world.set_flight_velocity(entity, launch_vel, (0., 0., 0.), sandbox_landing=False):
                        self._aircraft_flights.pop(entity, None)
                        continue
                    if jet:
                        self.world.airspace_entities = self.world.airspace_entities | {entity}
                    controller.state.throttle = 0.78
                    controller.state.airspeed = 32.0
                    controller.state.launch_remaining = 2.25 if jet else 0.
                    flying.add(entity)
                    piloted.add(entity)
                    continue
            # Pick target position: visible combat target -> nearest known enemy -> map center.
            target_pos = None
            target_visible = False
            if ai.target_id is not None and ai.target_id in ai.visible and ai.target_id in ai.known:
                target_pos = ai.known[ai.target_id][0]
                target_visible = True
            elif ai.known:
                best = min(
                    ai.known.values(),
                    key=lambda row: (row[0][0] - x) ** 2 + (row[0][2] - z) ** 2,
                )
                target_pos = best[0]
            if target_pos is None:
                target_pos = (cx, self.terrain.height(cx, cz), cz)
            tx, ty, tz = target_pos
            dx, dz = tx - x, tz - z
            horiz = math.hypot(dx, dz)
            flags = 0
            if 0. <= now - getattr(ai, 'last_hit_at', -999.) <= 1.5:
                flags |= sandbox.FLARE_HOLD
            drive = 0
            hover = None
            aim_dir = None
            if jet or flight_spec.kind.value == 'airplane':
                drive = 1  # FORWARD throttle
                vx, _, vz = state.velocity
                ahead_fn = getattr(self.world, 'flight_terrain_ahead', None)
                terrain_ahead = ahead_fn(x, z, vx, vz) if callable(ahead_fn) else None
                eff_ground = max(ground_y, terrain_ahead) if terrain_ahead is not None else ground_y
                eff_alt = max(0.0, float(y) - float(eff_ground))
                pullup_until = getattr(vehicle, '_bot_pullup_until', 0.0)
                yaw = float(vehicle.pose.yaw)
                nose_err = abs(wrap(math.atan2(dx, dz) - yaw)) if horiz > 1.0 else math.pi
                if eff_alt < 28.0:
                    # Emergency terrain/mountain pull-up using forward terrain lookahead.
                    aim_dir = (math.sin(yaw) * 0.87, 0.48, math.cos(yaw) * 0.87)
                    vehicle._bot_pullup_until = max(pullup_until, now + 3.2)
                elif (flags & sandbox.FLARE_HOLD) and eff_alt >= 34.0:
                    # Break hard sideways while popping flares so incoming missiles miss.
                    evade_yaw = yaw + (1.05 if (entity & 1) else -1.05)
                    aim_dir = (math.sin(evade_yaw) * 0.94, 0.25, math.cos(evade_yaw) * 0.94)
                elif (target_visible and 105.0 <= horiz <= 460.0
                      and eff_alt >= 32.0 and now >= pullup_until):
                    # Attack run: turn nose onto visible target (with lead for moving/air targets)
                    # so fixed GAU-8 lines up and fires.
                    atx, aty, atz = tx, ty + 1.0, tz
                    t_state = self.world.motion.get(ai.target_id) if ai.target_id is not None else None
                    if t_state is not None:
                        tvx, tvy, tvz = t_state.velocity
                        lead_t = min(1.0, math.hypot(horiz, aty - y) / 700.0)
                        atx += tvx * lead_t
                        aty += tvy * lead_t
                        atz += tvz * lead_t
                    adx, ady, adz = atx - x, aty - y, atz - z
                    d3 = max(1.0, math.sqrt(adx * adx + ady * ady + adz * adz))
                    aim_dir = (adx / d3, ady / d3, adz / d3)
                else:
                    if target_visible and (horiz < 105.0 or eff_alt < 34.0) and now >= pullup_until:
                        vehicle._bot_pullup_until = now + 5.5
                    # Reposition / climb out to ~250m offset before turning back in for next pass.
                    orbit_r = 250.0
                    orbit_ang = now * 0.22 + (entity % 7) * 0.9
                    ox = tx + math.sin(orbit_ang) * orbit_r
                    oz = tz + math.cos(orbit_ang) * orbit_r
                    ox = max(bounds[0] + 50.0, min(bounds[2] - 50.0, ox))
                    oz = max(bounds[1] + 50.0, min(bounds[3] - 50.0, oz))
                    desired_y = eff_ground + (94.0 if now < getattr(vehicle, '_bot_pullup_until', 0.0) else 78.0)
                    odx, ody, odz = ox - x, desired_y - y, oz - z
                    d3 = max(1.0, math.sqrt(odx * odx + ody * ody + odz * odz))
                    aim_dir = (odx / d3, ody / d3, odz / d3)
            elif is_heli:
                if alt_agl < 26.0:
                    flags |= sandbox.ASCEND
                elif alt_agl > 40.0:
                    flags |= sandbox.DESCEND
                dy = (ty + 1.0) - y
                d3 = max(1.0, math.sqrt(dx * dx + dy * dy + dz * dz))
                aim_dir = (dx / d3, dy / d3, dz / d3)
                if target_visible and 75.0 <= horiz <= 260.0:
                    hover = True
                    # Gentle lateral strafe while hovering so Ka-50 isn't a sitting duck.
                    strafe_right = ((int(now * 0.3) + entity) & 1) == 0
                    drive = 8 if strafe_right else 4
                elif target_visible and horiz < 75.0:
                    hover = False
                    flags |= sandbox.FLIGHT
                    drive = 2  # REVERSE
                else:
                    hover = False
                    flags |= sandbox.FLIGHT
                    drive = 1  # FORWARD
            piloted.add(entity)
            finp = FlightInput.from_sandbox(
                drive, flags, aim_dir=aim_dir, kind=flight_spec.kind,
                hover=(False if engine_off else hover) if is_heli else None,
            )
            if jet:
                finp = dataclasses.replace(
                    finp, engine_off=engine_off, brake=False, yaw=0.0,
                    free_look=False, terrain_ahead=None, landing_bounds=bounds,
                )
            velocity, spin = controller.step(
                vehicle.pose, state.velocity, self.world.flight_spin(entity),
                ground_y, finp, self.world.GRAVITY, dt,
                bounds=self.world.movement_bounds(entity),
                damage_mask=getattr(vehicle, '_a10_damage', 0),
            )
            if self.world.set_flight_velocity(entity, velocity, spin, sandbox_landing=False):
                flying.add(entity)
                vehicle.engine_mode = (0, 0) if engine_off else ((3, drive & 15) if drive else (1, 0))
            self._step_flares(vehicle, velocity, flags, now)

    def _step_flares(self, vehicle, velocity, flags, now):
        """Release paired decoy flare tracers (ЛТЦ) on custom flare keybind."""
        if (flags & sandbox.FLARE_HOLD) and now >= getattr(vehicle, '_flare_cd', 0.0):
            vehicle._flare_burst = 6
            vehicle._flare_next = now
            vehicle._flare_cd = now + 1.15
        remaining = getattr(vehicle, '_flare_burst', 0)
        if remaining <= 0 or now < getattr(vehicle, '_flare_next', 0.0):
            return
        vehicle._flare_burst = remaining - 1
        vehicle._flare_next = now + 0.085
        # Effect index 13 = hugeHighExplosive (bright fiery orange tracer + trail, no ATGM rocket mesh/HUD)
        flare_fx = 13
        px, py, pz = vehicle.pose.position
        vx, vy, vz = velocity
        sy, cy = math.sin(vehicle.pose.yaw), math.cos(vehicle.pose.yaw)
        # World-space forward = (sy, 0, cy), right = (cy, 0, -sy)
        for side in (-1.0, 1.0):
            self.next_shot += 1
            spread_s = 15.0 + self.rng.uniform(-2.0, 3.5)
            spread_b = 4.5 + self.rng.uniform(-1.2, 1.8)
            spread_u = 3.5 + self.rng.uniform(-1.0, 2.5)
            ox = px - sy * 1.6 + cy * (side * 1.15)
            oy = py + 1.15
            oz = pz - cy * 1.6 - sy * (side * 1.15)
            fx = vx + cy * (side * spread_s) - sy * spread_b
            fy = vy + spread_u
            fz = vz - sy * (side * spread_s) - cy * spread_b
            self.emit('shot', vehicle.entity_id, shot=self.next_shot,
                      origin=(ox, oy, oz), velocity=(fx, fy, fz),
                      gravity=11.5, at=now, shell_id=0,
                      effect_index=flare_fx, ammo_after=vehicle.ammo,
                      shooting_count=0)

    def _emit_rotor_state(self, vehicle, now):
        """Publish engine changes for visible helicopters, including unpiloted bots."""
        entity = vehicle.entity_id
        if entity in self.observer_entities or (
                entity in self.practice_slots and entity not in self.practice_spawned):
            return
        engine = self.engines.get(entity)
        stopped = bool(not vehicle.alive or getattr(vehicle, '_engine_off', False)
                       or (engine is not None and engine.destroyed))
        # Refresh after a visibility change, rejoin or lost packet. No need
        # to replicate individual angles or the pilot's private flight HUD.
        prev = getattr(vehicle, '_last_rotor_state', None)
        if prev is None or prev[0] != stopped or now - prev[1] >= 1.:
            vehicle._last_rotor_state = (stopped, now)
            self.emit('rotor_state', entity, stopped=stopped,
                      visible_teams=mad_games.visible_teams(vehicle))

    def _emit_jet_state(self, vehicle, now):
        """Broadcast the visible jet's controls, including when watched from a tank."""
        entity = vehicle.entity_id
        if (entity in self.observer_entities or entity in self.practice_slots and entity not in self.practice_spawned
                or now < getattr(vehicle, '_jet_next', 0.)):
            return
        vehicle._jet_next = now + .08
        controller = self._aircraft_flights.get(entity)
        engine = self.engines.get(entity)
        stopped = (not vehicle.alive or getattr(vehicle, '_engine_off', False)
                   or engine is not None and engine.destroyed)
        control = self._active_sandbox_control(vehicle, now)
        keys = control.held if control else 0
        if controller is not None:
            state = controller.state
            pitch, roll, yaw = state.surfaces
            throttle = state.throttle
            x, y, z = vehicle.pose.position
            height = y - (self.world.flight_height(x, z) if self.world else self.terrain.height(x, z))
            # Passing a ridge at speed is not an approach.
            gear = (state.launch_remaining > 0. and height <= 6.) or (state.landing and height < 12.)
            flaps = state.airspeed * 3.6 < 185. or height < 12.
            brake = state.braking
        else:
            ground = FlightInput.from_sandbox(self._active_control_flags(vehicle, now), keys)
            pitch, roll = ground.pitch, ground.roll
            yaw = int(bool(keys & sandbox.RUDDER_RIGHT)) - int(bool(keys & sandbox.RUDDER_LEFT))
            throttle = max(0., ground.throttle_delta) * .35
            brake = bool(keys & sandbox.AIRBRAKE)
            gear = flaps = True
        firing = now < getattr(vehicle, '_avenger_until', 0.)
        missiles = _mavericks_loaded(vehicle)
        flags = int(stopped) | int(flaps) << 1 | int(gear) << 2 | int(brake) << 3 | int(firing) << 4
        damage = getattr(vehicle, '_a10_damage', 0)
        # Last byte is signed ground travel biased by 128 (0 = wheels free).
        # The approach sink rate in flags[7:5] drives each observer's own
        # touchdown spring, even when the viewer is flying another aircraft.
        motion = getattr(getattr(self, 'world', None), 'motion', {}).get(entity)
        travel = 0
        if motion is not None and gear:
            vx, vy, vz = motion.velocity
            if motion.grounded:
                forward = vx * math.sin(vehicle.pose.yaw) + vz * math.cos(vehicle.pose.yaw)
                travel = 128 + max(-127, min(127, round(2. * forward)))
            else:
                flags |= max(0, min(7, round(-vy))) << 5
        self.emit('jet_state', entity, visible_teams=mad_games.visible_teams(vehicle),
                  axes=tuple(round(100. * value) for value in (pitch, roll, yaw)),
                  throttle=0 if stopped else round(100. * throttle), flags=flags, missiles=missiles,
                  damage=damage, travel=travel, empty_wings=getattr(vehicle, '_a10_empty_wings', 0))

    def _emit_flight_hud(self, vehicle, controller, velocity, ground_y, now):
        """Emit compact flight telemetry for the pilot and external model."""
        if now < getattr(vehicle, '_hud_next', 0.0):
            return
        vehicle._hud_next = now + 0.08
        vx, vy, vz = velocity
        speed_kmh = math.hypot(vx, vz) * 3.6
        alt_agl = max(0.0, float(vehicle.pose.position[1]) - float(ground_y))
        yaw_deg = math.degrees(float(vehicle.pose.yaw)) % 360.0
        pitch_deg = -math.degrees(float(vehicle.pose.pitch))
        roll_deg = math.degrees(float(vehicle.pose.roll))
        weapon = vehicle.definition.weapon if vehicle.definition else None
        shells = weapon.shells if weapon else ()
        cur_shell = self.shell_for(vehicle)
        missile_selected = cur_shell is not None and cur_shell.missile is not None
        rocket_selected = _flight_rocket(cur_shell)
        ammo_map = getattr(vehicle, 'ammo_by_shell', None) or {}
        def _count(s):
            return vehicle.ammo if s.compact_id == vehicle.shell_id else ammo_map.get(s.compact_id, 0)
        cannon_ammo = sum(
            _count(s) for s in shells
            if s.missile is None and not _flight_rocket(s)
        )
        missile_ammo = sum(
            _mavericks_loaded(vehicle) if getattr(s, 'tag', '') == _MAVERICK else _count(s)
            for s in shells if s.missile is not None
        )
        rocket_ammo = sum(
            _count(s) for s in shells
            if _flight_rocket(s)
        )
        flare_burst = getattr(vehicle, '_flare_burst', 0) > 0
        flare_rem = max(0.0, getattr(vehicle, '_flare_cd', 0.0) - now)
        engine_off = bool(getattr(vehicle, '_engine_off', False))
        engine = self.engines.get(vehicle.entity_id)
        engine_off = engine_off or bool(engine is not None and engine.destroyed)
        kind = getattr(vehicle.definition, 'flight_kind', '')
        if controller is None:
            hud_flags = (
                (2 if missile_selected else 0)
                | (4 if flare_burst else 0)
                | (8 if flare_rem > 0.0 else 0)
                | (32 if rocket_selected else 0)
                | 64  # grounded / taxi mode
                | (128 if engine_off else 0)
            )
            coll_pct = (35 if not engine_off and kind == 'jet'
                        and self._active_control_flags(vehicle, now) & 3 == 1 else 0)
        else:
            state = controller.state
            # The HUD uses bit 4 for the low-altitude LEVEL annunciator.
            # Mouse steering stays active even on a powered strafing run.
            levelling = state.instructor_active and (kind != 'jet' or state.landing)
            hud_flags = (
                (1 if state.hover else 0)
                | (2 if missile_selected else 0)
                | (4 if flare_burst else 0)
                | (8 if flare_rem > 0.0 else 0)
                | (16 if levelling else 0)
                | (32 if rocket_selected else 0)
                | (128 if engine_off else 0)
            )
            coll_pct = 0 if engine_off else max(0, min(100, int(round(state.throttle * 100.0))))
        cd_tenths = max(0, min(255, int(round(flare_rem * 10.0))))
        aircraft_flags = int(kind in ('prop', 'jet')) | (int(kind == 'jet') << 1)
        seeker_range = 0
        seeker_point = None
        vehicle._seeker_entity = None
        if getattr(cur_shell, 'tag', '') == _MAVERICK:
            aircraft_flags |= 4
            lock, point = self._maverick_lock(vehicle, cur_shell)
            vehicle._seeker_entity = lock
            if point is not None:
                seeker_range = round(math.dist(vehicle.pose.position, point))
                aircraft_flags |= 8 if lock is not None else 16
                if lock is not None:
                    seeker_point = point
        if controller and controller.state.braking:
            aircraft_flags |= 32
        if controller and controller.state.return_course is not None:
            aircraft_flags |= 64
        self.emit(
            'flight_hud', vehicle.entity_id,
            speed_kmh=speed_kmh, alt_agl=alt_agl, vspeed_ms=float(vy),
            yaw_deg=yaw_deg, pitch_deg=pitch_deg, roll_deg=roll_deg,
            cannon_ammo=cannon_ammo, missile_ammo=missile_ammo, rocket_ammo=rocket_ammo,
            hud_flags=hud_flags, coll_pct=coll_pct, cd_tenths=cd_tenths,
            aircraft_flags=aircraft_flags, seeker_range=seeker_range, seeker_point=seeker_point,
        )

    def _emit_aps_hud(self, vehicle, now: float, *, force: bool = False):
        """Emit ~4 Hz (or immediate on intercept) universal APS HUD telemetry (TFS1APSH)."""
        if not force and now < getattr(vehicle, '_aps_hud_next', 0.0):
            return
        vehicle._aps_hud_next = now + 0.25
        cd_rem = max(0.0, vehicle.aps_cooldown_until - now)
        ready = 1 if (vehicle.aps_charges > 0 and cd_rem <= 0.0) else 0
        bitflip = 2 if voidbreaker.is_0x207(vehicle) else 0
        self.emit(
            'aps_hud', vehicle.entity_id,
            charges=max(0, vehicle.aps_charges),
            max_charges=voidbreaker.APS_MAX_CHARGES,
            flags=ready | bitflip,
            last_event=vehicle.aps_last_event,
            cd_ms=int(round(cd_rem * 1000.0)),
            cd_total_ms=int(round(voidbreaker.APS_COOLDOWN * 1000.0)),
            event_val=vehicle.aps_last_value,
            event_seq=vehicle.aps_event_seq,
        )

    def _emit_radar_hud(self, vehicle, radar_range: float, now: float):
        """Emit ~10 Hz search/track radar telemetry (TFS1RADR) for SPAAG/SAM vehicles (Pantsir-S1)."""
        if now < getattr(vehicle, '_radar_next', 0.0):
            return
        vehicle._radar_next = now + 0.10
        px, py, pz = vehicle.pose.position
        # Gun yaw is relative to the chassis. Project the turret's forward
        # vector into the map plane even when the vehicle is on a slope.
        pose, yaw = vehicle.pose, vehicle.gun.yaw
        forward = matrix(pose.yaw, pose.pitch, pose.roll) @ (math.sin(yaw), 0., math.cos(yaw))
        turret_yaw = math.atan2(forward[0], forward[2])
        yaw_deg = math.degrees(turret_yaw) % 360.0
        sweep_deg = (now * 180.0) % 360.0  # 1 rev per 2.0 s matching 1RS1-1E radar dish anim

        raw_contacts = []
        suspended = self._suspended_entities()
        for other in self.vehicles.values():
            if (not other.alive or other.team == vehicle.team or other.entity_id in suspended
                    or mad_games.concealed(other, vehicle.team)
                    or other.entity_id in getattr(self, 'practice_slots', ()) and other.entity_id not in self.practice_spawned):
                continue
            ox, oy, oz = other.pose.position
            dx, dy, dz = ox - px, oy - py, oz - pz
            dist = math.sqrt(dx * dx + dy * dy + dz * dz)
            if dist > radar_range or dist < 1.0:
                continue
            is_air = bool(getattr(other.definition, 'flight_kind', ''))
            # World azimuth of target (0 = +Z North, 90 = +X East), then relative to turret yaw
            abs_az = math.atan2(dx, dz)
            rel_deg = (math.degrees(abs_az - turret_yaw)) % 360.0
            raw_contacts.append((0 if is_air else 1, dist, other, rel_deg, is_air, dx, dy, dz))

        # Reserve a slot for a manual lock in 15 vs 15, then prefer aircraft.
        seeker = (getattr(vehicle.definition, 'flight_kind', '') == 'jet'
                  and getattr(self.shell_for(vehicle), 'tag', '') == _MAVERICK)
        autoaim_eid = getattr(vehicle, '_seeker_entity', None) if seeker else vehicle.autoaim_target
        raw_contacts.sort(key=lambda item: (item[2].entity_id != autoaim_eid, item[0], item[1]))
        raw_contacts = raw_contacts[:12]

        locked_idx = 0xFF
        lock_dist_m = 0.0
        lock_vrad_ms = 0.0
        lock_alt_m = 0.0
        for idx, (_, dist, other, _, is_air, _, _, _) in enumerate(raw_contacts):
            if autoaim_eid and other.entity_id == autoaim_eid:
                locked_idx = idx
                break
        if locked_idx == 0xFF and not seeker:
            for idx, (_, dist, other, _, is_air, _, _, _) in enumerate(raw_contacts):
                if is_air:
                    locked_idx = idx
                    break

        packed_contacts = []
        for idx, (_, dist, other, rel_deg, is_air, dx, dy, dz) in enumerate(raw_contacts):
            is_locked = (idx == locked_idx)
            az_t = max(0, min(3599, int(round(rel_deg * 10.0)) % 3600))
            d_norm = max(0, min(4095, int(round((dist / radar_range) * 4095.0))))
            word = az_t | (d_norm << 12) | ((1 if is_air else 0) << 24) | ((1 if is_locked else 0) << 25)
            packed_contacts.append(word)
            if is_locked:
                lock_dist_m = dist
                ground_h = self.terrain.height(other.pose.position[0], other.pose.position[2]) if self.terrain else 0.0
                lock_alt_m = max(0.0, float(other.pose.position[1]) - float(ground_h))
                if self.world is not None:
                    own = self.world.motion.get(vehicle.entity_id)
                    target = self.world.motion.get(other.entity_id)
                    v0 = own.velocity if own else (0., 0., 0.)
                    v1 = target.velocity if target else (0., 0., 0.)
                    lock_vrad_ms = sum((b-a)*d for a,b,d in zip(v0,v1,(dx,dy,dz))) / dist

        self.emit(
            'radar_hud', vehicle.entity_id,
            yaw_deg=yaw_deg, sweep_deg=sweep_deg, range_m=int(radar_range),
            contacts=packed_contacts, locked_idx=locked_idx,
            lock_dist_m=lock_dist_m, lock_vrad_ms=lock_vrad_ms, lock_alt_m=lock_alt_m,
        )

    def autoaim(self, account_id, target_id, point=None):
        if self._recon_point_probe is not None:
            self._recon_point_probe['points'].pop(account_id, None)
        vehicle = self.vehicle_for(account_id)
        if not vehicle.alive or not self.players[account_id].attached:
            return False
        if not target_id:
            vehicle.autoaim_target,vehicle.autoaim_offset = 0,None
            vehicle.gun.set_angles(vehicle.gun.yaw,vehicle.gun.pitch)
            return True
        target = self.vehicles.get(target_id)
        if (target is None or not target.alive or target.team==vehicle.team or mad_games.concealed(target, vehicle.team)
                or self.proving_ground and not self.proving_ground.can_hit(vehicle, target)
                or target.account_id is not None and not self.players[target.account_id].attached):
            # A target can die/leave between the client's selection and receipt.
            # Acknowledge that loss instead of keeping a different old target.
            self.autoaim(account_id,0)
            self.emit('autoaim_lost',vehicle.entity_id,target_id)
            return False
        offset = None
        if point is not None:
            if len(point)!=3 or not all(math.isfinite(v) and abs(v)<10000 for v in point):
                return False
            if math.dist(point,target.pose.position)>15:
                return False
            p = target.pose
            offset = tuple(matrix(p.yaw,p.pitch,p.roll).T @ tuple(a-b for a,b in zip(point,p.position)))
        elif self.world:
            offset = self.world.assets_for(target_id).hull_center
        else:
            # Resource-free fixtures only; production uses the real hull mesh.
            offset = (0.,target.gun.TURRET[1]*.5,0.)
        vehicle.autoaim_target,vehicle.autoaim_offset = target_id,offset
        return True

    def _lose_target(self, entity, *, include_owner=True, observer_teams=None):
        for vehicle in self.vehicles.values():
            if observer_teams is not None and vehicle.team not in observer_teams:
                continue
            if vehicle.autoaim_target and (vehicle.autoaim_target == entity
                                           or include_owner and vehicle.entity_id == entity):
                lost = vehicle.autoaim_target
                vehicle.autoaim_target,vehicle.autoaim_offset = 0,None
                vehicle.gun.set_angles(vehicle.gun.yaw,vehicle.gun.pitch)
                self.emit('autoaim_lost',vehicle.entity_id,lost)

    def aim_angles(self, account_id, yaw, pitch):
        if self._recon_point_probe is not None:
            self._recon_point_probe['points'].pop(account_id, None)
        vehicle = self.vehicle_for(account_id)
        if vehicle.alive:
            return vehicle.gun.set_angles(yaw,pitch)
        return False

    def shot_ray(self, vehicle):
        p = vehicle.pose
        if self.world is not None and abs(getattr(vehicle, 'hydro_pitch', 0.0)) <= 1e-4:
            rotation = self.world._dynamic_rotation(vehicle.entity_id)
            if rotation is not None:
                return vehicle.gun.ray_rotation(p.position,rotation)
        return vehicle.gun.ray(p.position,p.yaw,p.pitch,p.roll)

    def _ability_ray(self, vehicle):
        pose = vehicle.pose
        dyn_rot = getattr(self.world, '_dynamic_rotation', None) if self.world is not None else None
        rotation = (dyn_rot(vehicle.entity_id)
                    if callable(dyn_rot) and abs(getattr(vehicle, 'hydro_pitch', 0.0)) <= 1e-4
                    else None)
        if rotation is None:
            rotation = matrix(pose.yaw, pose.pitch, pose.roll)
        point = None
        if target := self.vehicles.get(vehicle.autoaim_target):
            if (target.alive and vehicle.autoaim_offset is not None
                    and not mad_games.concealed(target, vehicle.team)):
                p = target.pose
                offset = matrix(p.yaw, p.pitch, p.roll) @ vehicle.autoaim_offset
                point = tuple(a + b for a, b in zip(p.position, offset))
        return vehicle.gun.target_ray(pose.position, rotation, point)

    def _camera_ability_ray(self, vehicle, aim_ray):
        if aim_ray is None:
            return self._ability_ray(vehicle)
        origin, direction = aim_ray
        if (len(origin) != 3 or len(direction) != 3
                or not all(math.isfinite(v) for v in (*origin, *direction))):
            return self._ability_ray(vehicle)
        norm = math.hypot(*direction)
        if norm <= 1e-6 or math.dist(origin, vehicle.pose.position) > 60.:
            return self._ability_ray(vehicle)
        return tuple(origin), tuple(v / norm for v in direction)

    def _camera_graviton_view(self, vehicle, aim_ray):
        if aim_ray is None:
            return None
        origin, direction = self._camera_ability_ray(vehicle, aim_ray)
        shell = self.shell_for(vehicle)
        distance = shell.max_distance if shell is not None else 720.
        return origin, tuple(a + b * distance for a, b in zip(origin, direction))

    def _valid_ability_target(self, vehicle, target, *, play_dead_now=None):
        return (target is not None and target.entity_id not in self.practice_slots
                and target.alive and target.team != vehicle.team
                and self._player_attached(target) and not mad_games.concealed(target, vehicle.team)
                and (play_dead_now is None or not uprising.active(target, uprising.PLAY_DEAD, play_dead_now)))

    def _targeted_ability_hit(self, vehicle, requested=None, *, aim_ray=None, play_dead_now=None):
        ray = self._camera_ability_ray(vehicle, aim_ray)
        entity, point = self.aim_hit(vehicle, ray=ray)
        if requested is not None:
            target = self.vehicles.get(requested)
            if not self._valid_ability_target(vehicle, target, play_dead_now=play_dead_now):
                return None, None, ray
            if entity == requested and point is not None:
                return requested, point, ray
            return requested, target.pose.position, ray
        target = self.vehicles.get(entity)
        if self._valid_ability_target(vehicle, target, play_dead_now=play_dead_now):
            return entity, point, ray
        if aim_ray is not None:
            origin, direction = ray
            shell = self.shell_for(vehicle)
            max_distance = shell.max_distance if shell is not None else 720.
            best = None
            best_cos = math.cos(math.radians(6.0))
            for candidate in self.vehicles.values():
                if not self._valid_ability_target(vehicle, candidate, play_dead_now=play_dead_now):
                    continue
                px, py, pz = candidate.pose.position
                best_point = None
                cand_cos = best_cos
                for lift in (1.2, 2.1, 0.6):
                    probe = (px, py + lift, pz)
                    offset = tuple(c - o for c, o in zip(probe, origin))
                    distance = math.hypot(*offset)
                    if not (1e-3 < distance <= max_distance):
                        continue
                    cos_angle = sum(o * d for o, d in zip(offset, direction)) / distance
                    if cos_angle <= cand_cos:
                        continue
                    if self.world is not None:
                        hit_body, _, _ = self.world.static_segment(origin, probe)
                        if hit_body is not None:
                            continue
                    cand_cos = cos_angle
                    best_point = probe
                if best_point is not None:
                    best_cos = cand_cos
                    best = (candidate.entity_id, best_point)
            if best is not None:
                return best[0], best[1], ray
            gun_ray = self._ability_ray(vehicle)
            # Only fall back to the gun ray when camera and gun are roughly aligned
            # (normal arcade view offset), never during free-look away from the gun.
            if sum(a * b for a, b in zip(direction, gun_ray[1])) > math.cos(math.radians(15.0)):
                gun_entity, gun_point = self.aim_hit(vehicle, ray=gun_ray)
                gun_target = self.vehicles.get(gun_entity)
                if self._valid_ability_target(vehicle, gun_target, play_dead_now=play_dead_now):
                    return gun_entity, gun_point, gun_ray
            if (locked := self.vehicles.get(vehicle.autoaim_target)) is not None:
                if self._valid_ability_target(vehicle, locked, play_dead_now=play_dead_now):
                    px, py, pz = locked.pose.position
                    probe = (px, py + 1.2, pz)
                    if self.world is None or self.world.static_segment(origin, probe)[0] is None:
                        return locked.entity_id, probe, ray
        return None, None, ray

    def shell_for(self, vehicle):
        shell = (next(s for s in vehicle.definition.weapon.shells if s.compact_id == vehicle.shell_id)
                 if vehicle.definition else self.shell)
        return gravity.projectile(shell) if self.gravity_mode else shell

    def _select_a10_weapon(self, vehicle, now):
        """The belt, missile rails and rocket pods reload independently."""
        # A shell selection can arrive before the polling frame that
        # releases the old trigger. Never fire a new store on that click.
        if vehicle.autocannon is not None:
            control = self._active_sandbox_control(vehicle, now)
            if control is not None and control.held & sandbox.FIRE_HELD:
                vehicle._jet_trigger_latched = True
        saved = getattr(vehicle, '_a10_magazines', {}).pop(vehicle.shell_id, None)
        clip, until, kind, total = saved or (vehicle.clip_size, 0., 'interval', 0.)
        if not clip and until <= now:
            clip = vehicle.clip_size
        vehicle.clip = min(clip, vehicle.ammo, vehicle.clip_size)
        vehicle.reload_kind = kind
        vehicle.reload_at = until if until > now else 0.
        vehicle.reload_total = total if until > now else 0.
        vehicle.next_shell = 0
        self.emit('shell_selected', vehicle.entity_id, shell=vehicle.shell_id)
        self.emit('ammo', vehicle.entity_id)
        self.emit('reload', vehicle.entity_id, delay=max(0., until-now), total=vehicle.reload_total)

    def select_shell(self, account_id, setting, shell_id, now=None):
        self.step(time.monotonic() if now is None else now)
        vehicle = self.vehicle_for(account_id)
        if setting == 17 and shell_id == 0:
            return self.reload_magazine(account_id)
        if (not self.started or self.finished_at or not vehicle.alive or setting not in (0,1)
                or type(shell_id) is not int or vehicle.ammo_by_shell.get(shell_id,0)<=0):
            return False
        dual_weapon_switch = (
            vehicle.autocannon is not None
            and shell_id != vehicle.shell_id
            and (
                (self.shell_for(vehicle) is not None and self.shell_for(vehicle).missile is not None)
                or (vehicle.definition is not None and any(
                    s.compact_id == shell_id and s.missile is not None for s in vehicle.definition.weapon.shells
                ))
            )
        )
        a10 = getattr(vehicle.definition, 'name', '') == _A10
        if setting==1 and not dual_weapon_switch and not a10:
            vehicle.next_shell = shell_id
            return True
        if shell_id==vehicle.shell_id:
            vehicle.next_shell = 0
            vehicle.burst_switch_shell = 0
            self.emit('shell_selected',vehicle.entity_id,shell=shell_id)
            return True
        if vehicle.burst_pending:
            # Finish the already accepted group with its snapshotted shell.
            # Apply the new type immediately after its last scheduled round.
            vehicle.next_shell = 0
            vehicle.burst_switch_shell = shell_id
            return True
        if a10:
            if not hasattr(vehicle, '_a10_magazines'):
                vehicle._a10_magazines = {}
            vehicle._a10_magazines[vehicle.shell_id] = (
                vehicle.clip, vehicle.reload_at, vehicle.reload_kind, vehicle.reload_total)
            switch_shell(vehicle, shell_id)
            self._select_a10_weapon(vehicle, self.simulation_time)
            return True
        old_clip, old_reload_at = vehicle.clip, vehicle.reload_at
        switch_shell(vehicle, shell_id)
        vehicle.next_shell = 0
        if vehicle.pump_times:
            # Keep any intershot and refill already in progress.
            if not (vehicle.reload_at or vehicle.pump_waiting or vehicle.pump_at):
                self._pump_segment(vehicle,self.simulation_time)
            self.emit('shell_selected',vehicle.entity_id,shell=shell_id)
            self.emit('ammo',vehicle.entity_id)
            if vehicle.reload_at:
                self.emit('reload', vehicle.entity_id,
                          delay=max(0., vehicle.reload_at-self.simulation_time),
                          total=vehicle.reload_total)
            elif not vehicle.clip:
                self._emit_pump_gate(vehicle,self.simulation_time)
            self._emit_pump(vehicle,self.simulation_time)
            return True
        if dual_weapon_switch:
            vehicle.reload_at = 0.
            vehicle.reload_total = 0.
            vehicle.clip = min(vehicle.clip_size, vehicle.ammo)
            self.emit('shell_selected', vehicle.entity_id, shell=shell_id)
            self.emit('ammo', vehicle.entity_id)
            self.emit('reload', vehicle.entity_id, delay=0., total=0.)
            return True
        # Sandbox rule: selecting another available type changes the loaded
        # rounds without restarting an existing reload or intershot clock.
        # Counts include loaded rounds, so the new clip cannot exceed stock.
        vehicle.clip = min(old_clip if old_clip else (vehicle.clip_size if not old_reload_at else 0),
                           vehicle.ammo)
        self.emit('shell_selected',vehicle.entity_id,shell=shell_id)
        self.emit('ammo',vehicle.entity_id)
        self.emit('reload',vehicle.entity_id,
                  delay=max(0.,old_reload_at-self.simulation_time) if old_reload_at else 0.,
                  total=vehicle.reload_total)
        return True

    def _start_magazine_reload(self, vehicle, now):
        """Start a manual partial-magazine reload for a player or bot."""
        if (not self.started or self.finished_at or not vehicle.alive
                or vehicle.pump_times or vehicle.burst_pending
                or not magazine_reload_allowed(vehicle)):
            return False
        vehicle.clip = 0
        vehicle.reload_kind = 'reload'
        vehicle.reload_total = self._magazine_duration(vehicle, 'reload')
        vehicle.reload_at = now + vehicle.reload_total
        self.emit('ammo', vehicle.entity_id)
        self.emit('reload', vehicle.entity_id, delay=vehicle.reload_total)
        return True

    def reload_magazine(self, account_id):
        """Reload a partially spent magazine without spending stored shells."""
        vehicle = self.vehicle_for(account_id)
        player = self.players[account_id]
        if not player.attached or not player.loaded:
            return False
        return self._start_magazine_reload(vehicle, self.simulation_time)

    def aim_hit(self, vehicle, *, ray=None):
        origin,direction = self.shot_ray(vehicle) if ray is None else ray
        if self.world is not None:
            # The collision scene is shared immutable geometry; controller
            # rows belong to each arena Vehicle and are snapshotted here for
            # the immediate aim query.
            armor_states = {entity: target.movable_armor_state
                            for entity,target in self.vehicles.items()
                            if target.movable_armor_state is not None}
            concealed = ({entity for entity, target in self.vehicles.items()
                          if mad_games.concealed(target, vehicle.team)}
                         if self.team_spotting or self.sense_match is not None else ())
            if self.proving_ground:
                concealed = set(concealed) | {entity for entity, other in self.vehicles.items()
                                               if not self.proving_ground.can_hit(vehicle, other)}
            options = {'ignore_entities': concealed} if concealed else {}
            body,point,_ = self.world.shot_path(origin,direction,self.shell_for(vehicle).max_distance,
                                                ignore_entity=vehicle.entity_id,
                                                movable_armor_states=armor_states or None, **options)
            entity = next((e for e,b in self.world.bodies.items() if b==body),None)
            return entity,point
        # Flat-world tests only. Production always has the installed collision scene.
        for distance in range(2,251,2):
            point = tuple(a+b*distance for a,b in zip(origin,direction))
            if point[1] <= self.terrain.height(point[0],point[2]):
                return None,point
        return None,tuple(a+b*250 for a,b in zip(origin,direction))

    def fire(self, account_id, now=None):
        self.step(time.monotonic() if now is None else now)
        vehicle = self.vehicle_for(account_id)
        if getattr(self, 'football_rules', None) is not None:
            return self.football_rules.dash(self, vehicle, self.simulation_time)
        return self._fire_vehicle(vehicle, self.simulation_time)

    def _step_autocannon(self, vehicle, now, dt):
        barrel = vehicle.autocannon
        if barrel is None or not vehicle.alive:
            return
        player = self.players.get(vehicle.account_id)
        held = player is not None and player.attached and player.loaded and now < barrel.held_until
        # Pilot frames include the current trigger state every 40 ms. Use
        # one fire path after projectile integration, never a second shot
        # from the longer-lived generic autocannon lease after mouse-up.
        if getattr(vehicle.definition, 'name', '') == _A10 and player is not None:
            ctl = self._active_sandbox_control(vehicle, now)
            # Blitz can suppress its tank fire RPC when the marker is
            # outside the tank map. The pilot trigger also drives the
            # rails and pods. _fire_vehicle debounces the native RPC and
            # latches a Maverick until release, including the last rail.
            if ctl is not None:
                held = player.loaded and bool(ctl.held & sandbox.FIRE_HELD)
            elif self.shell_for(vehicle).tag != _AVENGER:
                held = False
            # The stock fire RPC can lead the corresponding pilot frame.
            # Once its press was observed, the next release is authoritative.
            if held and ctl is not None:
                vehicle._maverick_release_at = 0.
            elif not held and now >= getattr(vehicle, '_maverick_release_at', 0.):
                vehicle._jet_trigger_latched = False
        if barrel.locked or (barrel.heat and (
                player is not None and not held or barrel.last_round is None
                or now - barrel.last_round > .22)):
            barrel.cool(dt)
        if held and not (self.sense_equipment and self.sense_equipment.equipped(vehicle)):
            if getattr(self, 'football_rules', None) is not None:
                self.football_rules.dash(self, vehicle, now)
            else:
                self._fire_vehicle(vehicle, now)
        if player is not None and player.attached:
            indicator = barrel.indicator
            if indicator != barrel.published:
                barrel.published = indicator
                self.emit('autocannon_heat', vehicle.entity_id, indicator=indicator)

    _SALVO_PREP_TIME = 2.65
    _SALVO_DELAY = 0.06

    def _cancel_salvo(self, vehicle, now=None):
        if vehicle.salvo_ready_at > 0.0:
            vehicle.salvo_ready_at = 0.0
            at = self.simulation_time if now is None else now
            self.emit('salvo_hud', vehicle.entity_id, state=READY, remaining=0.0, total=0.0, at=at,
                      equipment=self.equipment_state(vehicle, at))

    def _step_double_barrel_salvo(self, now):
        if self.football_rules is not None or self.sense_lobby or not self.started or self.finished_at:
            return
        for vehicle in self.vehicles.values():
            if vehicle.account_id is None or vehicle.definition is None:
                continue
            if getattr(vehicle.definition, 'name', None) not in sandbox.DOUBLE_BARREL_TAGS:
                continue
            control = self._active_sandbox_control(vehicle, now)
            held = bool(control and (control.held & sandbox.SALVO_HOLD))
            can_charge = (
                vehicle.alive and vehicle.clip >= 2 and vehicle.ammo >= 2
                and not vehicle.reload_at and not vehicle.burst_pending
                and not self.gun_destroyed(vehicle)
            )
            if held and can_charge:
                if vehicle.salvo_ready_at <= 0.0:
                    vehicle.salvo_ready_at = now + self._SALVO_PREP_TIME
                    self.emit('salvo_hud', vehicle.entity_id, state=ACTIVE,
                              remaining=self._SALVO_PREP_TIME, total=self._SALVO_PREP_TIME, at=now,
                              equipment=self.equipment_state(vehicle, now))
                elif now >= vehicle.salvo_ready_at:
                    self._cancel_salvo(vehicle, now)
                    self._fire_vehicle(vehicle, now, salvo=True)
            else:
                self._cancel_salvo(vehicle, now)

    def _fire_vehicle(self, vehicle, now, *, salvo=False):
        """Fire at the current simulation step for a player or opt-in bot."""
        self._cancel_salvo(vehicle, now)
        if self.sense_equipment is not None and self.sense_equipment.fire(self, vehicle, now):
            return
        if (self.sense_lobby or not self.started or self.finished_at or not vehicle.alive or vehicle.reload_at or vehicle.ammo<=0
                or vehicle.clip<=0 or vehicle.burst_pending):
            return
        barrel = vehicle.autocannon
        if (barrel is not None and barrel.locked
                and (getattr(vehicle.definition, 'name', '') != _A10 or self.shell_for(vehicle).tag == _AVENGER)):
            return
        if self.gun_destroyed(vehicle):
            # Native 0x182c050 refuses a destroyed gun; never trust the client.
            self.emit('fire_rejected',vehicle.entity_id,reason='gun_destroyed',at=now)
            return
        shell = self.shell_for(vehicle)
        if shell is None:
            raise ValueError('No shell configuration for this vehicle')
        if getattr(vehicle, '_jet_trigger_latched', False):
            return
        # Sandbox rule: an ACTIVE Tungsten Rounds snapshots its damage range into
        # this projectile's own Shell now; the impact still draws one uniform
        # roll. Its shot effect is only the tracer visual, carried by the shot
        # event: the Shell keeps its base effect_index for the impact/explosion.
        # Penetration, device damage and later shells are unchanged. One active
        # effect applies; duplicates never stack.
        boost = next((v for v in (s.state_at(now) for s in vehicle.consumables if s)
                      if v.damage_factors is not None or v.shot_effect is not None), None)
        shot_effect = shell.effect_index
        if boost is not None:
            shell = dataclasses.replace(shell,
                damage_factors=shell.damage_factors if boost.damage_factors is None else boost.damage_factors)
            if boost.shot_effect is not None and shell.missile is None:
                shot_effect = boost.shot_effect
        if self._is_boss(vehicle):
            shell = dataclasses.replace(shell, damage=shell.damage * big_boss.SHELL_DAMAGE)
        is_flight = bool(getattr(vehicle.definition, 'flight_kind', ''))
        is_rocket = is_flight and _flight_rocket(shell)
        pod_origin = None
        tag = getattr(shell, 'tag', '')
        if tag == _MAVERICK:
            # L08, R08, L09, R09, L10, R10. The middle pair sits lower.
            slots = _maverick_slots(vehicle)
            if not slots:
                return
            slot = slots[0]
            side = 1. if slot % 2 else -1.
            rail = min(2, slot // 2)
            pod_origin = self._flight_pod_origin(vehicle, side * (4.02 - .37 * rail),
                                                 1.494, 1.451 if rail == 1 else 1.731)
            vehicle._jet_trigger_latched = True
            control = self._active_sandbox_control(vehicle, now)
            pressed = control is not None and control.held & sandbox.FIRE_HELD
            # Allow three 40 ms pilot reports if the RPC arrived first.
            vehicle._maverick_release_at = 0. if pressed else now + .12
        elif tag == _HYDRA:
            lost = airframe.missing_stores(vehicle)
            if lost == 3:
                return
            pod_origin = self._flight_pod_origin(vehicle, 4.733 if lost == 1 else -4.733, .874, 1.737)
        elif is_flight and shell.missile is not None:
            side = -getattr(vehicle, '_vikhr_side', -1.0)
            vehicle._vikhr_side = side
            pod_origin = self._flight_pod_origin(vehicle, side * 2.74, 1.35, 1.05)
        elif is_rocket:
            pod_origin = self._flight_pod_origin(vehicle, -2.01, 1.85, 1.05)
        salvo_pair = bool(salvo and vehicle.clip >= 2 and vehicle.ammo >= 2)
        tandem_state = (voidbreaker.active_tandem_state(vehicle, now)
                        if not salvo and not is_flight and vehicle.clip >= 2 and vehicle.ammo >= 2 else None)
        tandem_fired = tandem_state is not None
        tandem_base_shell = shell
        if tandem_fired:
            voidbreaker.stop_salvo_prep(self, vehicle)
            tandem_state.stop(now)
            self._consumables(vehicle, now)
            shell = dataclasses.replace(shell, damage=shell.damage * voidbreaker.TANDEM_FIRST_DAMAGE_SCALE)
        is_avenger = getattr(shell, 'tag', '') == _AVENGER
        origin,velocity,fired_shell = self._launch(
            vehicle, shell, now, keep_aim=salvo_pair or tandem_fired or is_rocket or is_avenger,
            origin_override=pod_origin,
            dispersion_scale=2.6 if is_rocket else (1.65 if is_avenger else 1.0),
        )
        if is_avenger and self.world is not None and vehicle.entity_id in self._aircraft_flights:
            spd = math.hypot(*velocity)
            if spd > 1e-3:
                recoil = -0.20 / spd
                self.world.add_flight_velocity(
                    vehicle.entity_id,
                    (velocity[0] * recoil, velocity[1] * recoil, velocity[2] * recoil),
                )
        if barrel is not None and shell.missile is None and not is_rocket:
            barrel.fired(now)
        weapon = vehicle.definition.weapon if vehicle.definition else None
        following = (min(weapon.burst_count-1,vehicle.clip,vehicle.ammo)
                     if vehicle.burst_gun else 0)
        if tandem_fired and vehicle.clip >= 1 and vehicle.ammo >= 1:
            following = max(following, 1)
            group_id = self.next_shot
            self._tandem_shots[group_id] = (group_id, 1)
            vehicle.tandem_burst_pending = True
            vehicle.tandem_group = group_id
            vehicle.tandem_first_penned = False
            speed = math.hypot(*velocity)
            vehicle.tandem_direction = tuple(v / speed for v in velocity) if speed > 1e-6 else None
        if salvo and vehicle.clip >= 1 and vehicle.ammo >= 1:
            following = max(following, 1)
            vehicle.salvo_lock_pending = True
            vehicle.salvo_burst_pending = True
            speed = math.hypot(*velocity)
            vehicle.salvo_direction = tuple(v / speed for v in velocity) if speed > 1e-6 else None
        vehicle.duplet_pending = (self.hell_effects is not None
                                  and not (barrel and barrel.locked)
                                  and self.hell_effects.has(vehicle.entity_id, self.hell_effects.duplet))
        if following or vehicle.duplet_pending:
            # Group the weapon's stock burst for native prediction. Duplet
            # adds one projectile with its own timing and firing effect.
            delay = (voidbreaker.TANDEM_DELAY if tandem_fired
                     else (self._SALVO_DELAY if salvo
                           else (self._burst_duration(vehicle) if following else self.hell_effects.duplet_delay)))
            vehicle.burst_shell,vehicle.burst_effect = (tandem_base_shell if tandem_fired else shell),shot_effect
            vehicle.burst_remaining = following + vehicle.duplet_pending
            vehicle.pump_at = vehicle.pump_total = 0.
            vehicle.pump_waiting = False
            vehicle.reload_kind = 'interval'
            vehicle.reload_at = now+delay
            vehicle.reload_total = delay
            # Server-initiated salvo has no local LMB prediction; use DUPLET_SHOOTING
            # so the client plays full recoil, muzzle flash, and firing audio on shot 1.
            first_count = (1 if tandem_fired
                           else (uprising.DUPLET_SHOOTING if salvo or barrel is not None else (following + 1)))
            self._emit_shot(vehicle, fired_shell, origin, velocity, now, shot_effect,
                            first_count)
            self.emit('ammo',vehicle.entity_id)
            self.emit('reload',vehicle.entity_id,delay=delay)
            return
        if vehicle.pump_times:
            self._fire_pump(vehicle,weapon,now,fired_shell,origin,velocity,shot_effect)
            return
        if is_rocket:
            shot_effect = 13  # hugeHighExplosive bright fiery rocket tracer + trail
            # Spend one round from each pod if both are available.
            self._emit_shot(vehicle, fired_shell, origin, velocity, now, shot_effect,
                            uprising.DUPLET_SHOOTING if barrel is not None else 1)
            if vehicle.ammo > 0 and vehicle.clip > 0 and (tag != _HYDRA or not lost):
                r_origin = (self._flight_pod_origin(vehicle, 4.733, .874, 1.737) if tag == _HYDRA
                            else self._flight_pod_origin(vehicle, 2.01, 1.85, 1.05))
                origin2, velocity2, fired_shell2 = self._launch(
                    vehicle, shell, now, keep_aim=False,
                    origin_override=r_origin, dispersion_scale=2.4,
                )
                self._emit_shot(vehicle, fired_shell2, origin2, velocity2, now, shot_effect, 0)
            self._after_magazine_shot(vehicle, now, missile_shot=False, rocket_shot=True)
            return
        if is_avenger:
            # The stock gun predicts only the first click and may reject
            # even that outside tank bounds. Trigger the pilot's Wwise
            # burst explicitly. One clip covers several physical rounds.
            seq = getattr(vehicle, '_avenger_fx_seq', 0) if now < getattr(vehicle, '_avenger_until', 0.) else 0
            vehicle._avenger_fx_seq = seq + 1
            count = uprising.DUPLET_SHOOTING if seq % 3 == 0 else 0
            self._emit_shot(vehicle, fired_shell, origin, velocity, now, shot_effect, count)
            self._after_magazine_shot(vehicle, now, missile_shot=False, rocket_shot=False)
            return
        self._emit_shot(vehicle, fired_shell, origin, velocity, now, shot_effect,
                        uprising.DUPLET_SHOOTING if barrel is not None and shell.missile is None else 1)
        self._after_magazine_shot(vehicle, now, missile_shot=shell.missile is not None, rocket_shot=False)

    def _after_magazine_shot(self, vehicle, now, switched=0, *, missile_shot=False, rocket_shot=False):
        switched = switched or switch_empty_shell(vehicle)
        a10 = getattr(vehicle.definition, 'name', '') == _A10
        if switched and a10:
            self._select_a10_weapon(vehicle, now)
            return
        if switched:
            self._report_shell_switch(vehicle, switched)
        # Berserk affects both cycles; NewAutoloader only the intershot.
        vehicle.reload_kind = 'interval' if vehicle.clip else 'reload'
        delay = self._magazine_duration(vehicle, vehicle.reload_kind)
        if vehicle.tandem_reload_override > 0.0:
            delay = vehicle.tandem_reload_override
            vehicle.tandem_reload_override = 0.0
        elif missile_shot and (a10 or vehicle.autocannon is not None):
            delay = max(delay, 1.6)
        elif rocket_shot and (a10 or vehicle.autocannon is not None):
            delay = 0.10
        elif a10 and not missile_shot and vehicle.clip > 0:
            delay = AVENGER_INTERVAL
        belt = a10 and not missile_shot and not rocket_shot and vehicle.clip > 0
        # Carry at most one tick of scheduling error. Without this, 45 ms
        # rounds up to 50 ms for every shot on a 60 Hz simulation.
        prev = getattr(vehicle, '_avenger_due', 0.)
        base = prev if belt and 0. <= now - prev < self.STEP else now
        vehicle.reload_at = base + delay
        if a10:
            vehicle._avenger_due = vehicle.reload_at if belt else 0.
        vehicle.reload_total = delay
        self.emit('ammo', vehicle.entity_id)
        if not belt:
            self.emit('reload', vehicle.entity_id, delay=delay)

    def _training_bot_fire(self, bot, target, now, ai=None):
        """Fire only when the server collision query actually sees the target."""
        controller = ai or self.training_bots.get(bot.entity_id)
        equipped = self.sense_equipment and self.sense_equipment.equipped(bot)
        barrel = getattr(bot, 'autocannon', None)
        if (controller is None or self.finished_at or not self.started
                or not bot.alive or target is None or not target.alive or mad_games.concealed(target, bot.team)
                or self.world is None or not equipped and (
                    bot.reload_at or bot.ammo <= 0 or barrel is not None and barrel.locked)
                or not controller.shot_check_due(now, ROUND_INTERVAL if barrel is not None else None)):
            return
        if bot.mad_cloaked and bot.flags & TrainingBot.REVERSE:
            return
        if self.uprising and (uprising.active(bot, uprising.PLAY_DEAD, now)
                              or uprising.active(target, uprising.PLAY_DEAD, now)):
            return
        visible,impact = self.aim_hit(bot)
        blocked = False
        gun = bot.gun
        low, high = gun.pitch_limits(gun.yaw)
        pitch = max(low, min(high, gun.desired_pitch))
        pitch_sign = 1 if gun.desired_pitch > high + .025 else -1 if gun.desired_pitch < low - .025 else 0
        aimed = abs(wrap(gun.desired_yaw - gun.yaw)) <= .08 and abs(pitch - gun.pitch) <= .06
        if not self.gun_destroyed(bot) and pitch_sign != 0 and abs(wrap(gun.desired_yaw - gun.yaw)) <= .20:
            blocked = True
        elif visible != target.entity_id and impact is not None and not self.gun_destroyed(bot):
            blocker = self.vehicles.get(visible)
            known = (blocker is None or blocker.team == bot.team
                     or visible in controller.visible or visible in controller.seen_obstacles)
            # Ignore a gun still traversing or a ray that simply missed the
            # target. The obstructed point must be in front of the target.
            blocked = (known and aimed
                       and math.dist(bot.pose.position, impact) + .75
                           < math.dist(bot.pose.position, target.pose.position))
        controller.observe_firing_lane(target.entity_id, blocked, now)
        if hasattr(controller, 'observe_pitch_limit'):
            controller.observe_pitch_limit(
                target.entity_id,
                pitch_sign if (not self.gun_destroyed(bot) and abs(wrap(gun.desired_yaw - gun.yaw)) <= .20) else 0,
                now)
        lead_on_target = False
        if (visible != target.entity_id
                and getattr(controller, 'lead_active', False) is True
                and not blocked
                and not self.gun_destroyed(bot)
                and target.entity_id in controller.visible
                and abs(wrap(gun.desired_yaw - gun.yaw)) <= .045
                and abs(pitch - gun.pitch) <= .045):
            lead_clear = True
            # Never fire a lead shot into an ally anywhere along the aim ray.
            blocker = self.vehicles.get(visible) if visible is not None else None
            if blocker is not None and blocker.team == bot.team:
                lead_clear = False
            # Independently verify static geometry all the way to lead_point so a
            # closer hidden hull cannot mask a wall behind it.
            lead_point = getattr(controller, 'lead_point', None)
            if lead_clear and lead_point is not None and hasattr(self.world, '_static_rays'):
                origin, _ = self.shot_ray(bot)
                hit, = self.world._static_rays([origin], [lead_point])
                if hit[0] >= 0 and hit[2] < .995:
                    lead_clear = False
            lead_on_target = lead_clear
        on_target = visible == target.entity_id or lead_on_target
        blind_shot = False
        if (not on_target and not blocked and barrel is None
                and controller.difficulty in ('hard', 'unicum')
                and not self.gun_destroyed(bot)
                and target.entity_id not in controller.visible
                and not controller.visible
                and abs(wrap(gun.desired_yaw - gun.yaw)) <= .045
                and abs(pitch - gun.pitch) <= .045):
            known_row = controller.known.get(target.entity_id)
            if known_row is not None and 1.0 <= now - known_row[1] <= 3.5:
                kpos, kstamp = known_row
                if controller.blind_shot_targets.get(target.entity_id) != kstamp:
                    blocker = self.vehicles.get(visible) if visible is not None else None
                    if blocker is None or blocker.team != bot.team:
                        clear = True
                        if hasattr(self.world, '_static_rays'):
                            origin, _ = self.shot_ray(bot)
                            hit, = self.world._static_rays([origin], [(kpos[0], kpos[1] + 1.0, kpos[2])])
                            if hit[0] >= 0 and hit[2] < .98:
                                clear = False
                        if clear:
                            controller.blind_shot_targets[target.entity_id] = kstamp
                            director = getattr(self, 'bot_director', None)
                            if director is not None and 'blind_shots' in director.stats:
                                director.stats['blind_shots'] += 1
                            blind_shot = True
        if (on_target or blind_shot if ai is None else
                controller.sight_confirmed(target.entity_id, on_target, now) or blind_shot):
            if not controller.reacted_to_reveal(target, now):
                return
            # Aim discipline: on hard/unicum at long range, wait briefly for the
            # gun to finish settling before firing instead of snapping on the move.
            if (barrel is None and controller.difficulty in ('hard', 'unicum')
                    and math.dist(bot.pose.position, target.pose.position) >= 85.
                    and getattr(bot, 'health', 1) > getattr(bot, 'max_health', 1) * .25):
                moving_or_slewing = (abs(getattr(bot, 'speed', 0.)) > 2.5
                                     or abs(wrap(gun.desired_yaw - gun.yaw)) > .028
                                     or abs(pitch - gun.pitch) > .028)
                if moving_or_slewing:
                    if getattr(controller, 'aim_hold_target', None) != target.entity_id:
                        controller.aim_hold_target = target.entity_id
                        controller.aim_hold_until = now + .55
                    if now < getattr(controller, 'aim_hold_until', 0.):
                        director = getattr(self, 'bot_director', None)
                        if director is not None and 'aim_discipline_holds' in director.stats:
                            director.stats['aim_discipline_holds'] += 1
                        return
            controller.aim_hold_target = None
            if self.mad_games_mode:
                self._training_bot_mad_attack(bot, target, now)
            elif self.uprising is not None:
                ability = next((slot for slot in bot.consumables if slot and slot.spec in uprising.ALL_ACTIVE_ABILITIES), None)
                if ability is not None and now >= ability.ready_at:
                    if ability.spec in uprising.TARGETED_ABILITIES:
                        self._activate_uprising_targeted(bot, ability, now, target.entity_id)
                    elif ability.spec is uprising.BERSERK and bot.health > bot.max_health * .3:
                        self._activate_consumable(bot, ability, now)
                    elif ability.spec is uprising.PLAY_DEAD and bot.health < bot.max_health * .75:
                        if self._activate_uprising_play_dead(bot, ability, now):
                            return
                    elif ability.spec is uprising.TIME_JUMP:
                        frame = self.uprising.rewind_frame(bot.entity_id, now)
                        if frame is not None and frame.health - bot.health >= bot.max_health * .15:
                            if self._activate_uprising_time_jump(bot, ability, now):
                                return
            self._training_bot_choose_shell(bot, target, controller, now)
            self._fire_vehicle(bot,now)

    def _training_bot_choose_shell(self, bot, target, controller, now):
        """Select the next magazine without changing a loaded round or a timer."""
        definition = getattr(bot, 'definition', None)
        if (definition is None or bot.autocannon is not None or bot.burst_pending
                or bot.burst_switch_shell or getattr(definition, 'flight_kind', None)
                or self.sense_match is not None or self.football_rules is not None
                or bot.account_id is not None):
            return
        weapon = definition.weapon
        if len(weapon.shells) < 2 or not bot.ammo_by_shell:
            return
        normal = [s for s in weapon.shells if _bot_standard_shell(s)]
        if (not any(s.compact_id == bot.shell_id for s in normal)
                or bot.next_shell and not any(s.compact_id == bot.next_shell for s in normal)):
            return
        if controller.difficulty == 'easy' or bot.clip > max(1, getattr(weapon, 'burst_count', 1)):
            bot.next_shell = 0
            return
        available = [s for s in normal if bot.ammo_by_shell.get(s.compact_id, 0) > 0]
        if not available:
            bot.next_shell = 0
            return
        piercing = [s for s in available if s.kind != 'HIGH_EXPLOSIVE']
        base = piercing[0] if piercing else available[0]
        wanted = base
        if target is not None and target.health > 0:
            distance = math.dist(bot.pose.position, target.pose.position)
            he = next((s for s in available if s.kind == 'HIGH_EXPLOSIVE'
                       and s.max_distance >= distance), None)
            threshold = 1 if controller.difficulty in ('hard', 'unicum') else 2
            if he is not None and target.health <= he.damage * .42:
                wanted = he
            elif controller.recent_bounces(target.entity_id, now) >= threshold:
                # Shell.penetration is the (100m, 500m) pair, not a scalar.
                best = max((s for s in piercing if s.max_distance >= distance),
                           key=lambda s: s.power(distance), default=base)
                if best.power(distance) > base.power(distance) + 10.:
                    wanted = best
        bot.next_shell = wanted.compact_id if wanted.compact_id != bot.shell_id else 0

    def _report_shell_switch(self, vehicle, shell_id):
        if self.bot_director is not None and vehicle.entity_id in self.training_bots:
            self.bot_director.stats['shell_switches'] += 1
        self.emit('shell_selected', vehicle.entity_id, shell=shell_id)

    def _training_bot_reload(self, bot, controller, now):
        # The previous projectile may have bounced after firing. The target
        # may also have died, gone dark, or changed during a long reload.
        eid = controller.target_id
        target = self.vehicles.get(eid) if eid in controller.visible else None
        if target is not None and (not target.alive or mad_games.concealed(target, bot.team)
                                   or getattr(self, 'uprising', None) is not None
                                   and uprising.active(target, uprising.PLAY_DEAD, now)):
            target = None
        self._training_bot_choose_shell(bot, target, controller, now)

    def _training_bot_consumables(self, bot, target, now):
        """Use repair/medkit/extinguisher/adrenaline for bots at decision cadence."""
        if not bot.alive or self.finished_at or not self.started:
            return
        on_fire = self._fire_active(bot)
        tracks_broken = any(t.broken for t in bot.tracks.values())
        gun_or_rack_damaged = self.gun_destroyed(bot) or (
            (rack := self.ammo_racks.get(bot.entity_id)) is not None and rack.damaged
        )
        needs_repair = tracks_broken or gun_or_rack_damaged
        needs_heal = bool(self.injured_crew(bot))
        in_duel = (target is not None and target.alive
                   and math.dist(bot.pose.position, target.pose.position) <= 140.
                   and bot.health > bot.max_health * .2)
        for slot in bot.consumables:
            if slot is None or now < slot.ready_at:
                continue
            action = slot.spec.action
            if action == 'extinguish' and on_fire:
                if self._activate_consumable(bot, slot, now):
                    on_fire = False
            elif action == 'repair' and needs_repair:
                if self._activate_consumable(bot, slot, now):
                    needs_repair = False
            elif action == HEAL and needs_heal:
                if self._activate_consumable(bot, slot, now):
                    needs_heal = False
            elif action == RESTORE and (on_fire or needs_repair or needs_heal):
                if self._activate_consumable(bot, slot, now):
                    on_fire = needs_repair = needs_heal = False
            elif (action == BOOST and in_duel
                  and slot.spec.reload_speed_factor > 1.
                  and getattr(bot, 'clip_size', 1) <= 1
                  and not getattr(bot, 'pump_times', ())
                  and slot.spec not in mad_games.ACTIVE_SPECS
                  and slot.spec not in uprising.ALL_ACTIVE_ABILITIES
                  and slot.spec not in big_boss.ACTIVE_SPECS):
                self._activate_consumable(bot, slot, now)
                in_duel = False
        # Press 'C' to reload a partially spent drum during a lull in combat.
        controller = getattr(self, 'training_bots', {}).get(bot.entity_id)
        if (controller is not None and controller.difficulty != 'easy'
                and not controller.visible and not bot.pump_times
                and magazine_reload_allowed(bot)
                and now - getattr(controller, 'last_shot_at', -999.) >= 5.0):
            nearby_known = any(
                now - stamp < 8.0 and math.dist(bot.pose.position, pos) <= 45.
                for pos, stamp in controller.known.values()
            )
            idle_long = now - getattr(controller, 'last_shot_at', -999.) >= 10.0
            if (not nearby_known and bot.clip <= bot.clip_size // 2) or (not nearby_known and idle_long):
                if self._start_magazine_reload(bot, now):
                    if self.bot_director is not None and 'clip_resets' in self.bot_director.stats:
                        self.bot_director.stats['clip_resets'] += 1

    def _training_bot_closing_speed(self, bot, target):
        """Relative horizontal approach speed from real motion, in m/s."""
        dx = target.pose.position[0]-bot.pose.position[0]
        dz = target.pose.position[2]-bot.pose.position[2]
        distance = math.hypot(dx,dz)
        if distance < 1e-9:
            return 0.
        def velocity(vehicle):
            motion = getattr(self.world,'motion',{}).get(vehicle.entity_id) if self.world else None
            values = getattr(motion,'velocity',None)
            if values is not None and len(values) == 3 and all(math.isfinite(v) for v in values):
                return values[0],values[2]
            return (vehicle.speed*math.sin(vehicle.pose.yaw),
                    vehicle.speed*math.cos(vehicle.pose.yaw))
        bx,bz = velocity(bot)
        tx,tz = velocity(target)
        return max(0.,((bx-tx)*dx+(bz-tz)*dz)/distance)

    def _training_bot_braking_acceleration(self, bot):
        """Conservative estimate of available horizontal braking on this slope."""
        braking = self._braking_acceleration(bot)
        pitch = self._drive_pitch(bot)
        gravity = getattr(self.world,'GRAVITY',None) if self.world else None
        if (not isinstance(pitch,(int,float)) or isinstance(pitch,bool)
                or not math.isfinite(pitch)):
            return braking
        surface = max(.05,math.cos(pitch))
        if isinstance(gravity,(int,float)) and not isinstance(gravity,bool) and math.isfinite(gravity) and gravity > 0:
            assets = self.world.assets_for(bot.entity_id)
            grip = self._slope_grip_acceleration(assets,pitch,gravity)
            if grip is not None:
                braking = min(braking,grip)
            # Taking either slope direction as adverse deliberately leaves an
            # extra safety margin; the actual physics remains untouched.
            return max(.5,braking*surface-abs(gravity*math.sin(pitch)*math.cos(pitch)))
        return braking*surface

    def _flight_pod_origin(self, vehicle, lateral: float, forward: float, up: float):
        """Transform the hardpoint into the same frame as the rendered airframe."""
        if getattr(vehicle.definition, 'name', '') == _A10:
            p = vehicle.pose
            offset = matrix(p.yaw, p.pitch, p.roll) @ (lateral, up, forward)
            return tuple(float(x + d) for x, d in zip(p.position, offset))
        px, py, pz = vehicle.pose.position
        sy, cy = math.sin(vehicle.pose.yaw), math.cos(vehicle.pose.yaw)
        return (
            px + cy * lateral + sy * forward,
            py + up,
            pz - sy * lateral + cy * forward,
        )

    def _launch(self, vehicle, shell, now, *, bonus=False, keep_aim=False,
                anchor_direction=None, dispersion_scale=1.0, origin_override=None):
        """Spend one round and spawn its projectile from the live pose."""
        if self.sense_match:
            shell = big_boss.sense_shell(shell, vehicle.consumables, now)
        if self.sense_match or self._is_boss(vehicle):
            charge = next((s for s in vehicle.consumables if s and s.spec is big_boss.MEGASHOT), None)
            if charge is not None and charge.activate(now):
                shell = big_boss.megashot(shell, native_effect=self.sense_match is None)
        elif self.big_boss is not None:
            role = self.big_boss.roles.get(vehicle.entity_id)
            level = self.big_boss.levels.get(vehicle.entity_id, 0)
            poisoned = role == big_boss.CATALYST and any(
                s.uses and now < s.active_until for s in vehicle.consumables
                if s and s.spec in big_boss.ROLE_ACTIVE[role])
            shell = big_boss.role_shell(shell, role, level, poisoned=poisoned)
        factor = (self.hell_effects.shell_damage_factor(vehicle.entity_id, self.rng.random)
                  if self.hell_effects is not None else 1.)
        if self.hell_effects and uprising.active(vehicle, uprising.BERSERK, now):
            factor *= uprising.BERSERK_OUTGOING
        if factor != 1.:
            shell = dataclasses.replace(shell, damage=shell.damage * factor)
        factor = sandbox.stat_bonus(vehicle, sandbox.STAT_DAMAGE)
        if factor != 1.:
            shell = dataclasses.replace(shell, damage=shell.damage * factor)
        vehicle.shots += 1
        director = getattr(self, 'bot_director', None)
        if director is not None:
            director.observe_shot(vehicle, now)
        if not bonus:
            spend_round(vehicle, self.unlimited_ammo or self.practice and vehicle.account_id is not None)
        self.next_shot += 1
        if self.proving_ground:
            self.proving_ground.fired(vehicle, self.next_shot)
        origin,barrel_direction = self.shot_ray(vehicle)
        sight_origin = origin
        if origin_override is not None:
            origin = origin_override
        base_direction = anchor_direction if anchor_direction is not None else barrel_direction
        dispersion = self.shot_dispersion(vehicle, now) * dispersion_scale
        direction = disperse_shot(base_direction, dispersion, self.dispersion_rng,
                                  vehicle.gun.aim_progress)
        if not keep_aim:
            vehicle.gun.aim_progress = 0.
            vehicle.last_shot_at = now
        velocity = tuple(v*shell.speed for v in direction)
        self.projectiles[self.next_shot] = Projectile(self.next_shot,vehicle.entity_id,
            shell,origin,velocity,now,recon_tracking=self.recon is not None)
        if getattr(shell, 'tag', '') == _MAVERICK:
            projectile = self.projectiles[self.next_shot]
            projectile.fnf_entity, projectile.fnf_pos = self._maverick_lock(
                vehicle, shell, (sight_origin, base_direction))
            if projectile.fnf_entity is not None:
                projectile.fnf_generation = self.vehicles[projectile.fnf_entity].generation
        if self.gravity_mode and shell.missile is None:
            self._gravity_shell_impulse(vehicle, shell, barrel_direction, recoil=True)
        return origin,velocity,shell

    def _gravity_shell_impulse(self, vehicle, shell, direction, *, recoil=False, strength=1.):
        if self.world is None:
            return
        entity = vehicle.entity_id
        mass = getattr(vehicle.definition, 'mass', None)
        length = math.hypot(*direction)
        if not mass or length <= 1e-8 or strength <= 0.:
            return
        # Airborne impulses follow the barrel or incoming shot, without
        # extra lift. Missiles and ground separation retain the local model.
        scale = strength * max(.6, min(1.45, math.sqrt(40_000. / mass)))
        if not recoil and shell.missile is not None:
            speed, lift = 12. * scale, 3.2 * scale
        else:
            speed = strength * gravity.impulse_speed(shell.caliber, shell.speed, mass, recoil=recoil)
            lift = (1.25 if recoil else 1.6) * scale * max(.55, min(1.4, shell.caliber / 120.))
        sign = -1. if recoil else 1.
        x, y, z = (sign * speed * axis / length for axis in direction)
        angular_delta = None
        if recoil:
            yaw, pitch = vehicle.pose.yaw, vehicle.pose.pitch
            lateral = x * math.cos(yaw) - z * math.sin(yaw)
            roll_rate = -.45 * lateral
            angular_delta = tuple(roll_rate * axis for axis in
                                  (math.sin(yaw) * math.cos(pitch), -math.sin(pitch),
                                   math.cos(yaw) * math.cos(pitch)))
        if not self.world.motion[entity].grounded:
            self.world.add_airborne_velocity(entity, (x, y, z), angular_delta=angular_delta)
            return
        # Give the hull time to move before ground braking takes over.
        y = max(y, lift)
        if not self.world.add_flight_velocity(entity, (x, y, z), angular_delta=angular_delta):
            self.world.add_ground_velocity(entity, x, z)

    def _gravity_air_control(self, vehicle, flags, dt):
        """Use sandbox attitude control without changing linear momentum."""
        entity = vehicle.entity_id
        if self.world._unified_physics is None and entity not in self.world.dynamic_bodies:
            return
        velocity = self.world.motion[entity].velocity
        tilt = int(bool(flags & 1)) - int(bool(flags & 2))
        turn = int(bool(flags & 8)) - int(bool(flags & 4))
        landing = None
        if velocity[1] < 0.:
            reach = min(7., max(3., -.55 * velocity[1]))
            landing = self.world.landing_attitude(entity, vehicle.pose, reach)
        spin = sandbox.flight_attitude(vehicle.pose, velocity, self.world.flight_spin(entity),
                                      tilt, turn, dt, angular_acceleration=12., landing=landing)
        self.world.set_flight_spin(entity, spin)

    def _emit_shot(self, vehicle, shell, origin, velocity, now, shot_effect, shooting_count=1):
        self._end_vehicle_cloak(vehicle, now)
        tag = getattr(shell, 'tag', '')
        if tag == _AVENGER:
            vehicle._avenger_until = now + .18
        # A missile or pod launch shouldn't also play the gun's firing event.
        launch = tag in (_MAVERICK, _HYDRA) and shooting_count != 0
        if launch:
            shooting_count = 0
        if getattr(shell, 'railgun', False):
            shot_effect = big_boss.MEGASHOT_EFFECT
        self.projectiles[self.next_shot].trace_effect = shot_effect
        self.emit('shot',vehicle.entity_id,shot=self.next_shot,origin=origin,
                  velocity=velocity,gravity=shell.gravity,at=now,
                  shell_id=shell.compact_id,effect_index=shot_effect,
                  ammo_after=vehicle.ammo,
                  **({'a10_gun': True} if tag == _AVENGER else {}),
                  **({'a10_launch': 1 if tag == _MAVERICK else 2} if launch else {}),
                  **({'shooting_count':shooting_count} if shooting_count != 1 else {}),
                  **({'guided':True} if shell.missile is not None else {}))

    def _airburst(self, projectile, start, start_time, before, after):
        """Resolve the Pantsir game shell against the same frame as the armor check."""
        shell = projectile.shell
        if shell.tag != '_30mm_2A38M_ATGM' or not shell.explosion_radius:
            return None
        team = self.vehicles[projectile.shooter].team
        nearest = None
        for eid, state in before.items():
            other = self.vehicles[eid]
            if other.team == team or not other.alive or not other.definition.flight_kind:
                continue
            # A server tick may cross the whole trigger volume. Use relative
            # positions at both frame boundaries so moving bots are included.
            a = tuple(x-y for x,y in zip(start, state.pose.position))
            b = tuple(x-y for x,y in zip(projectile.position, after[eid].pose.position))
            delta = tuple(y-x for x,y in zip(a,b))
            length2 = sum(v*v for v in delta)
            t = max(0., min(1., -sum(x*v for x,v in zip(a,delta))/length2)) if length2 else 0.
            if sum((x+t*v)**2 for x,v in zip(a,delta)) <= shell.explosion_radius**2:
                nearest = t if nearest is None else min(nearest,t)
        if nearest is None:
            return None
        point = tuple(x+nearest*(y-x) for x,y in zip(start,projectile.position))
        speed = math.hypot(*projectile.velocity) or 1.
        return projectile.impact(point, tuple(v/speed for v in projectile.velocity),
                                 at=start_time+nearest*(projectile.time-start_time), collision=True)

    @staticmethod
    def _maverick_point(target):
        x, y, z = target.pose.position
        return x, y + 1.1, z

    def _maverick_lock(self, shooter, shell, ray=None):
        """One boresight query for both the pilot's preview and launch snapshot."""
        origin, direction = ray if ray is not None else self.shot_ray(shooter)
        limit = min(950., shell.max_distance)
        threshold = math.cos(math.radians(15.))
        suspended = self._suspended_entities()
        best = None
        for entity, target in self.vehicles.items():
            if (not target.alive or target.team == shooter.team or entity in suspended
                    or entity in self.observer_entities or mad_games.concealed(target, shooter.team)
                    or entity in self.practice_slots and entity not in self.practice_spawned
                    or target.account_id is not None and not self._player_attached(target)
                    or self.proving_ground and not self.proving_ground.can_hit(shooter, target)):
                continue
            point = self._maverick_point(target)
            delta = tuple(t - o for t, o in zip(point, origin))
            distance = math.hypot(*delta)
            if not 15. <= distance <= limit:
                continue
            cosine = sum(a*b for a, b in zip(delta, direction)) / distance
            if cosine < threshold:
                continue
            rank = (entity == shooter.autoaim_target, cosine, -distance)
            if best is not None and best[0] >= rank:
                continue
            if self.world is not None and self.world.static_segment(origin, point)[0] is not None:
                continue
            best = rank, entity, point
        if best is not None:
            return best[1], best[2]
        if self.world is not None:
            end = tuple(o + limit*d for o, d in zip(origin, direction))
            obstacle, _, point = self.world.static_segment(origin, end)
            if obstacle is not None:
                return None, point
        return None, None  # sky: fly straight without silently acquiring a later target

    def _missile_target(self, projectile):
        if projectile.shell.tag == _MAVERICK:
            # Never follow the pilot's subsequent gun motion or a fresh vehicle
            # that reused the locked entity ID. Coast to the last observed point.
            target = self.vehicles.get(projectile.fnf_entity)
            if target is not None and target.alive and target.generation == projectile.fnf_generation:
                projectile.fnf_pos = self._maverick_point(target)
            else:
                projectile.fnf_entity = None
            return projectile.fnf_pos

        shooter = self.vehicles[projectile.shooter]
        player = self.players.get(shooter.account_id)
        if not (player and self._player_attached(shooter) and shooter.alive):
            return None
        camera = None
        if self.sandbox_enabled:
            control = self._active_sandbox_control(shooter, self.simulation_time)
            if control and control.held & sandbox.MISSILE_VIEW and control.shot == projectile.shot:
                camera = control.direction()
        return missile_guidance_target(projectile, shooter.gun, shooter.pose.position,
                                       lambda: self.shot_ray(shooter), locked=bool(shooter.autoaim_target),
                                       camera=camera)

    def _fire_burst_next(self, vehicle, now):
        shell,shot_effect = vehicle.burst_shell,vehicle.burst_effect
        vehicle.reload_at = 0.
        weapon = vehicle.definition.weapon if vehicle.definition else None
        if self.gun_destroyed(vehicle):
            # Same refusal as Fire; all unfired group rounds are unloaded with
            # the rest of the clip, while their rack ammunition stays intact.
            self.emit('fire_rejected',vehicle.entity_id,reason='gun_destroyed',at=now)
            self._cancel_burst(vehicle)
            vehicle.clip = 0
            self._reload_interrupted_gun(vehicle, now)
            return
        extra = vehicle.duplet_pending and vehicle.burst_remaining == 1
        salvo_second = vehicle.salvo_burst_pending and vehicle.burst_remaining == 1
        tandem_second = vehicle.tandem_burst_pending and vehicle.burst_remaining == 1
        if tandem_second:
            shell = dataclasses.replace(shell, damage=shell.damage * voidbreaker.TANDEM_SECOND_DAMAGE_SCALE)
            if vehicle.tandem_first_penned:
                shell = voidbreaker.boosted_penetration_shell(shell)
        shooting_count = uprising.DUPLET_SHOOTING if (extra or salvo_second or tandem_second) else 0
        origin,velocity,shell = self._launch(
            vehicle,shell,now,bonus=extra,
            anchor_direction=(vehicle.tandem_direction if tandem_second
                              else (vehicle.salvo_direction if salvo_second else None)),
            dispersion_scale=0.35 if (salvo_second or tandem_second) else 1.0,
        )
        if salvo_second:
            vehicle.salvo_direction = None
        if tandem_second:
            self._tandem_shots[self.next_shot] = (vehicle.tandem_group, 2)
            vehicle.tandem_direction = None
            voidbreaker.play_tandem_second_audio(self, vehicle, now)
        vehicle.burst_remaining -= 1
        if vehicle.burst_remaining:
            delay = (self.hell_effects.duplet_delay if vehicle.duplet_pending and vehicle.burst_remaining == 1
                     else self._burst_duration(vehicle))
            vehicle.reload_kind = 'interval'
            vehicle.reload_at = now+delay
            vehicle.reload_total = delay
            self._emit_shot(vehicle, shell, origin, velocity, now, shot_effect, shooting_count)
            self.emit('ammo', vehicle.entity_id)
            self.emit('reload', vehicle.entity_id, delay=delay)
            return
        vehicle.burst_shell,vehicle.burst_effect = None,0
        vehicle.duplet_pending = False
        vehicle.salvo_burst_pending = False
        vehicle.tandem_burst_pending = False
        if vehicle.pump_times:
            self._fire_pump(vehicle, weapon, now, shell, origin, velocity, shot_effect,
                            shooting_count=shooting_count, finished_group=True)
            return
        self._emit_shot(vehicle, shell, origin, velocity, now, shot_effect, shooting_count)
        self._after_magazine_shot(vehicle, now, apply_burst_shell_switch(vehicle))

    def _reload_interrupted_gun(self, vehicle, now):
        if not vehicle.pump_times:
            self._after_magazine_shot(vehicle, now)
            return
        switched = apply_queued_shell(vehicle) or switch_empty_shell(vehicle)
        if switched:
            self._report_shell_switch(vehicle, switched)
        self._pump_segment(vehicle, now)
        self.emit('ammo', vehicle.entity_id)
        self._emit_pump_gate(vehicle, now)
        self._emit_pump(vehicle, now)

    def _fire_pump(self, vehicle, weapon, now, shell, origin, velocity, shot_effect, *,
                   shooting_count=1, finished_group=False):
        self._emit_shot(vehicle, shell, origin, velocity, now, shot_effect, shooting_count)
        switched = apply_burst_shell_switch(vehicle) if finished_group else 0
        # Firing discards the old partial refill. An empty pump starts loading
        # the selected type immediately, including an automatic shell switch.
        vehicle.pump_at = vehicle.pump_total = 0.
        if vehicle.clip:
            delay = self._reload_duration(vehicle, 'interval', weapon.interval)
            vehicle.reload_kind = 'interval'
            vehicle.reload_at = now+delay
            vehicle.reload_total = delay
            vehicle.pump_waiting = True
        else:
            switched = switched or apply_queued_shell(vehicle) or switch_empty_shell(vehicle)
            vehicle.reload_at = 0.
            self._pump_segment(vehicle,now)
        if switched:
            self._report_shell_switch(vehicle, switched)
        self.emit('ammo',vehicle.entity_id)
        if vehicle.clip:
            self.emit('reload',vehicle.entity_id,delay=vehicle.reload_total)
        else:
            self._emit_pump_gate(vehicle,now)
        self._emit_pump(vehicle,now)

    def _has_damaged_modules(self, vehicle):
        return (getattr(vehicle, '_a10_damage', 0) != 0
                or any(s.critical for s in vehicle.tracks.values())
                or (vehicle.entity_id in self.guns and self.guns[vehicle.entity_id].damaged)
                or (vehicle.entity_id in self.engines and self.engines[vehicle.entity_id].health
                    < self.engines[vehicle.entity_id].spec.max_health)
                or (vehicle.entity_id in self.ammo_racks and self.ammo_racks[vehicle.entity_id].damaged)
                or (vehicle.entity_id in self.fuels and self.fuels[vehicle.entity_id].damaged))

    def _needs_restoration(self, vehicle):
        return bool(self._has_damaged_modules(vehicle) or self.injured_crew(vehicle)
                    or self.state_modifiers(vehicle))

    def use_consumable(self, account_id, ident, extra=b'', now=None, *, aim_ray=None):
        if self.sense_lobby:
            return False
        self.step(time.monotonic() if now is None else now)
        vehicle = self.vehicle_for(account_id)
        player = self.players[account_id]
        now = self.simulation_time
        reason = ''
        state = next((s for s in vehicle.consumables if s and s.spec.ident == ident), None)
        # The pinned HUD can keep sending the original role's item ID after
        # respawn. Always resolve that slot to the server's current ability.
        role_input = (type(ident) is int and self.big_boss is not None
                      and vehicle.entity_id in self.big_boss.roles and ident in big_boss.ROLE_INPUT_IDS)
        if state is None and role_input:
            state = next((s for s in vehicle.consumables if s and s.spec in big_boss.ACTIVE_SPECS), None)
        if not self.started or self.finished_at or not player.attached or not player.loaded or not vehicle.alive:
            reason = 'Vehicle cannot use consumables now'
        elif self.sense_abilities and state and state.spec in self.sense_abilities.specs(vehicle):
            assigned = self.sense_abilities.specs(vehicle)
            return self.sense_abilities.activate(self, vehicle, assigned.index(state.spec), now, aim_ray=aim_ray)
        elif (type(ident) is not int or state is None or extra and not (
                role_input and ident in big_boss.GRAVITON_INPUT_IDS
                or state.spec is mad_games.IRRADIATOR and len(extra) == 4
                or state.spec in uprising.TARGETED_ABILITIES)):
            reason = 'Consumable is not installed or extra arguments are unsupported'
        elif state.spec is mad_games.URANIUM_SHIELD:
            reason = 'Uranium Shield activates automatically'
        elif state.spec in uprising.RESPAWN_CLOAKS:
            reason = 'Respawn cloak activates automatically'
        elif state.spec is big_boss.MEGASHOT or state.spec in big_boss.SHIELD_SPECS:
            reason = 'This ability activates on firing'
        elif state.spec.action == 'extinguish' and not self._fire_active(vehicle):
            reason = 'Vehicle is not burning'
        elif state.spec.interval_factor != 1 and vehicle.clip_size <= 1:
            reason = 'Consumable requires a magazine gun'
        elif state.spec.action == 'repair' and not self._has_damaged_modules(vehicle):
            reason = 'No damaged modules to repair'
        elif state.spec.action == HEAL and not self.injured_crew(vehicle):
            reason = 'No injured crew to heal'
        elif state.spec.action == RESTORE and not self._needs_restoration(vehicle):
            reason = 'No damaged modules, injured crew or fire to restore'
        if reason:
            self.emit('consumable_rejected', vehicle.entity_id, ident=ident, reason=reason, at=now)
            return False
        if state.spec is GRAVITY_JUMP_SPEC:
            return self._gravity_jump(vehicle)
        if state.spec is mad_games.ACCELERATOR:
            return self._activate_mad_dash(vehicle, state, now)
        if state.spec is mad_games.IRRADIATOR:
            requested = int.from_bytes(extra, 'little') if extra else None
            return self._activate_mad_irradiator(vehicle, state, now, requested, aim_ray=aim_ray)
        if state.spec is uprising.TIME_JUMP:
            return self._activate_uprising_time_jump(vehicle, state, now)
        if state.spec is uprising.PLAY_DEAD:
            return self._activate_uprising_play_dead(vehicle, state, now)
        if state.spec in uprising.TARGETED_ABILITIES:
            try:
                requested = decode_uprising_target(ident, extra)
            except ValueError:
                self.emit('consumable_rejected', vehicle.entity_id, ident=ident,
                          reason='Invalid Uprising ability target', at=now)
                return False
            return self._activate_uprising_targeted(vehicle, state, now, requested, aim_ray=aim_ray)
        if state.spec is big_boss.BLAST_WAVE:
            return self._boss_blast(vehicle)
        if state.spec in big_boss.ACTIVE_SPECS:
            view = None
            if state.spec.ident in big_boss.GRAVITON_INPUT_IDS:
                try:
                    view = decode_graviton_aim(extra)
                except ValueError as error:
                    self.emit('consumable_rejected', vehicle.entity_id, ident=ident, reason=str(error), at=now)
                    return False
                if view is None and aim_ray is not None:
                    view = self._camera_graviton_view(vehicle, aim_ray)
            return self._activate_boss_role_ability(vehicle, state, now, view)
        if not self._activate_consumable(vehicle, state, now):
            self.emit('consumable_rejected', vehicle.entity_id, ident=ident,
                      reason='Consumable is cooling down or has no live target', at=now)
            return False
        return True

    def _update_drowning(self, now, phased):
        submerged = getattr(type(self.world), 'is_submerged', None)
        if submerged is None:
            return
        for vehicle in self.vehicles.values():
            if vehicle.entity_id == phased:
                if vehicle.submerged_since is not None:
                    vehicle.submerged_since += self.STEP
                continue
            if (not vehicle.alive or vehicle.sandbox_god_mode
                    or not submerged(self.world, vehicle.entity_id)):
                vehicle.submerged_since = None
            elif vehicle.submerged_since is None:
                vehicle.submerged_since = now
            elif now + 1e-9 >= vehicle.submerged_since + _DROWNING_SECONDS:
                self._damage_health(vehicle, vehicle.health, None, now, shell_hit=False)

    def _set_hazard_warning(self, vehicle, warning):
        previous = vehicle.hazard_warning
        if previous != warning:
            vehicle.hazard_warning = warning
            self.emit('hazard_warning', vehicle.entity_id, previous=previous, warning=warning)

    def _update_hazard_warnings(self, now, phased):
        recovery = getattr(type(self.world), 'auto_recovery_remaining', None)
        for player in self.players.values():
            vehicle = self.vehicles[player.vehicle_id]
            warning = None
            if (vehicle.alive and vehicle.entity_id != phased
                    and player.account_id not in self.hangar_players):
                if vehicle.submerged_since is not None:
                    remaining = _DROWNING_SECONDS - (now - vehicle.submerged_since)
                    warning = ('drowning', max(1, math.ceil(remaining - 1e-9)))
                elif recovery is not None:
                    showing = (vehicle.hazard_warning is not None and vehicle.hazard_warning[0] == 'recovery')
                    remaining = recovery(self.world, vehicle.entity_id, showing=showing)
                    if remaining is not None:
                        warning = ('recovery', max(1, math.ceil(remaining - 1e-9)))
            self._set_hazard_warning(vehicle, warning)

    @staticmethod
    def _spotting_fired_recently(vehicle, now):
        return (vehicle.last_shot_at is not None
                and 0. <= now - vehicle.last_shot_at < _SHOT_CONCEALMENT_SECONDS)

    def _spotting_concealment(self, vehicle, now):
        profile = getattr(vehicle.definition, 'spotting', None)
        if profile is None:
            return 0.
        concealment = profile.moving if vehicle.spotting_moving else profile.still
        if 115 in vehicle.definition.optional_devices:
            still_since = vehicle.spotting_last_motion_at
            if still_since is None:
                still_since = self.started if self.started is not None else now
            stationary_net = (not vehicle.spotting_moving and
                              now - still_since >= profile.net_still_time)
            concealment += profile.net_bonus * (profile.net_still_factor if stationary_net else 1.)
        if self._spotting_fired_recently(vehicle, now):
            concealment *= profile.at_shot
        return max(0., min(1., concealment))

    def _update_team_spotting(self, now):
        phased = getattr(self.time_stop, 'entity', None) if self.sense_match else None
        living = tuple(v for v in self.vehicles.values()
                       if v.alive and v.entity_id != phased and self._player_attached(v))
        targets = tuple(v for v in living if v.entity_id not in self.practice_slots)
        observers = tuple(v for v in living if v.account_id not in self.hangar_players)
        if self.practice_gunners:
            observers += tuple(self.vehicles[entity] for entity in self.practice_gunners
                               if self.vehicles[entity].alive)
        self._update_mad_spotting(observers, now, targets)

    def _activate_consumable(self, vehicle, state, at, *, fire_advanced=False):
        """Private non-reentrant activation shared by UI and automatic use."""
        if not self.started or self.finished_at:
            return False
        if state.spec.action in ('extinguish', RESTORE):
            if not fire_advanced:
                self._advance_fire(vehicle, at)
        if not vehicle.alive:
            return False
        if state.spec.action == 'extinguish' and not self._fire_active(vehicle):
            return False
        if state.spec.action == 'repair' and not self._has_damaged_modules(vehicle):
            return False
        if state.spec.action == HEAL and not self.injured_crew(vehicle):
            return False
        if state.spec.action == RESTORE:
            # A due tick, natural expiry, or a ready automatic extinguisher
            # may have removed the last live target (or killed the vehicle).
            if not self._needs_restoration(vehicle):
                return False
            self._consumables(vehicle, max(vehicle.consumable_clock, self.simulation_time, at))
        if state.spec is mad_games.URANIUM_SHIELD:
            return False
        cost = (max(1, round(vehicle.max_health * mad_games.DISCHARGE_HP_COST))
                if state.spec is mad_games.DISCHARGE else 0)
        # The stock client rejects manual Shadow during spawn protection.
        # Apply the same exclusion to bots and direct activation requests.
        if (state.spec is uprising.GRAVITIZING_MOONWALK
                and uprising.active(vehicle, uprising.GRAVITIZING_RESPAWN, at)):
            return False
        if vehicle.health <= cost or not state.activate(at):
            return False
        if cost:
            vehicle.health -= cost
            self.emit('health', vehicle.entity_id, vehicle.entity_id, health=vehicle.health)
            self.emit('provision_effect', vehicle.entity_id, compact_id=state.spec.compact_id,
                      argument=2 if self.sense_match else 0,
                      visible_teams=mad_games.visible_teams(vehicle))
        if state.spec.action == 'repair':
            self._repair_tracks(vehicle, at)
        elif state.spec.action == HEAL:
            self._heal_crew(vehicle, at)
        elif state.spec.action == 'extinguish':
            self._stop_fire(vehicle, at, 'extinguisher', fire_advanced=True)
        elif state.spec.action == RESTORE:
            # One activation and one cooldown for the composite action. Full
            # module repair reuses existing sandbox rules, never tank HP.
            self._repair_tracks(vehicle, at)
            self._heal_crew(vehicle, at)
            self._stop_fire(vehicle, at, 'recoverkit', fire_advanced=True)
        elif state.spec.tag == voidbreaker.TANDEM_TAG and voidbreaker.is_voidbreaker(vehicle):
            state.set_cooldown_limit(at, voidbreaker.TANDEM_COOLDOWN)
            voidbreaker.stop_salvo_prep(self, vehicle)
            vehicle.tandem_prep_cue = voidbreaker.play_salvo_prep(self, vehicle, at)
        self._consumables(vehicle, max(vehicle.consumable_clock, self.simulation_time, at))
        self.emit('consumable_used', vehicle.entity_id, ident=state.spec.ident, uses=state.uses,
                  active_until=state.active_until, ready_at=state.ready_at, at=at,
                  engine_factor=vehicle.engine_factor, reload_speed_factor=vehicle.reload_speed_factor,
                  interval_factor=vehicle.interval_factor)
        return True

    def _set_vehicle_cloak(self, vehicle, active, now):
        if vehicle.mad_cloaked == active:
            return
        vehicle.mad_cloaked = active
        if not active:
            vehicle.mad_revealed_at = now
            return
        for entity, controller in self.training_bots.items():
            if self.vehicles[entity].team != vehicle.team:
                controller.forget_cloaked_target(vehicle.entity_id)

    def _end_vehicle_cloak(self, vehicle, at):
        if vehicle.mad_cloaked or self.hell_effects is not None and any(
                uprising.active(vehicle, spec, at) for spec in uprising.CLOAKS):
            at = max(at, vehicle.consumable_clock)
            for state in vehicle.consumables:
                if state and (state.spec in uprising.CLOAKS or state.spec is mad_games.CHAMELEON):
                    state.stop(at)
            self._consumables(vehicle, at)

    def _consumables(self, vehicle, now, *, sync_movable=True, refresh_cooldowns=False):
        # Fast path for standard battles when no consumables are active/cooling
        # and no special mode modifiers or pending pump refills are in play.
        clock = vehicle.consumable_clock
        if (not refresh_cooldowns
                and self.hell_effects is None and self.big_boss is None
                and self.boss_effects is None and not self.sense_equipment
                and not self.sense_match and self.uprising is None
                and not vehicle.mad_coordinator_allies and not self.time_stop
                and not vehicle.pump_at and vehicle.reload_speed_factor == 1.
                and vehicle.interval_factor == 1.
                and vehicle.rotation_factor == 1.
                and vehicle.forward_speed_bias == 0.
                and vehicle.reverse_speed_bias == 0.
                and vehicle.consumable_aiming_time_factor == 1.
                and vehicle.consumable_dispersion_factor == 1.
                and not getattr(vehicle, 'sandbox_stats', None)
                and vehicle.consumable_status):
            idle = True
            for s in vehicle.consumables:
                if s is None:
                    continue
                if s.uses and (clock < s.active_until or now < s.active_until):
                    idle = False
                    break
                if s._status(now) != vehicle.consumable_status.get(s.spec.ident):
                    idle = False
                    break
            if idle:
                eid = vehicle.entity_id
                rack = self.ammo_racks.get(eid)
                new_ammo = rack.reload_speed_factor if rack is not None else 1.
                new_crew = self._crew_role_factor(vehicle, 'loader')
                engine = self.engines.get(eid)
                want_eng = engine.power_factor if engine is not None else 1.
                if (new_ammo == self.applied_ammo_reload_factors.get(eid, 1.)
                        and new_crew == self.applied_crew_reload_factors.get(eid, 1.)
                        and vehicle.engine_factor == want_eng
                        and vehicle.gun.yaw_factor == self._crew_role_factor(vehicle, 'gunner')
                        and vehicle.gun.pitch_factor == 1.):
                    if sync_movable:
                        self._sync_movable_armor(vehicle, now)
                    vehicle.consumable_clock = now
                    return
        # Fixed steps cross expiry by at most STEP. Split the rate change at
        # the exact simulation timestamp, preserving completed reload work.
        # The interval factor only rescales an intershot (or its ready total);
        # a magazine reload keeps its timer through NewAutoloader changes.
        expiries = None
        for s in vehicle.consumables:
            if s and s.uses and clock < s.active_until <= now:
                if expiries is None:
                    expiries = {s.active_until}
                else:
                    expiries.add(s.active_until)
        timestamps = (*sorted(expiries), now) if expiries is not None else (now,)
        # Pump refills complete up to each split first; the running refill then
        # rescales by the reload rate only, never by the intershot factor.
        boss = self._is_boss(vehicle)
        amplifier = self.sense_rules.has_provision(vehicle, big_boss.TECH_AMPLIFIER)
        role_rate = big_boss.RELOAD_RATE if boss or amplifier else 1.
        catalyst = self._sense_boss_rank(vehicle, big_boss.CATALYST_BOOST)
        if catalyst is not None:
            role_rate /= big_boss.CATALYST_RELOAD[catalyst]
        if self.big_boss is not None and self.big_boss.roles.get(vehicle.entity_id) == big_boss.CATALYST:
            role_rate = 1. / big_boss.CATALYST_RELOAD[self.big_boss.levels[vehicle.entity_id]]
        if self.boss_effects is not None and vehicle.entity_id in self.boss_effects.supply_bonuses:
            role_rate /= big_boss.SUPPLY_RELOAD[self.boss_effects.supply_bonuses[vehicle.entity_id]]
        if vehicle.mad_coordinator_allies:
            role_rate *= 1. + vehicle.mad_coordinator_allies * mad_games.COORDINATOR_BONUS
        engine_bonus, speed_bonus = 1., 0.
        if self.hell_effects is not None:
            role_rate /= self.hell_effects.upgrade(vehicle.entity_id, 'reload').reload
            mobility = self.hell_effects.upgrade(vehicle.entity_id, 'engine')
            engine_bonus = mobility.engine
            speed_bonus = mobility.speed_kmh
        item_mobility = self.sense_equipment and self.sense_equipment.mobility(vehicle)
        item_engine = item_mobility.engine if item_mobility else 1.
        item_traverse = item_mobility.traverse if item_mobility else 1.
        for at in timestamps:
            self._advance_pump(vehicle, at, now)
            manual_cloak = self.hell_effects is not None and any(
                uprising.active(vehicle, spec, at) for spec in uprising.MANUAL_CLOAKS)
            # Modifiers come from active specs. Ready and cooling slots
            # contribute only identity factors and need no view or timer.
            active = None
            for state in vehicle.consumables:
                if (state and state.uses and at < state.active_until
                        and not (manual_cloak and state.spec in uprising.RESPAWN_CLOAKS)):
                    if active is None:
                        active = [state.spec]
                    else:
                        active.append(state.spec)
            if active is None:
                active = ()
                rate = role_rate
                interval = 1.
            else:
                rate = math.prod((spec.reload_speed_factor for spec in active), start=role_rate)
                interval = math.prod(spec.interval_factor for spec in active)
            old_ammo_factor = self.applied_ammo_reload_factors.get(vehicle.entity_id, 1.)
            old_crew_factor = self.applied_crew_reload_factors.get(vehicle.entity_id, 1.)
            rack = self.ammo_racks.get(vehicle.entity_id)
            new_ammo_factor = rack.reload_speed_factor if rack is not None else 1.
            new_crew_factor = self._crew_role_factor(vehicle, 'loader')
            rate_scale = vehicle.reload_speed_factor/rate
            # Conservative loader boundary: full loading/refilling is known;
            # crew influence on burst/intra-clip mechanical delays is unproven.
            full_scale = ((vehicle.reload_speed_factor * old_ammo_factor * old_crew_factor)
                          / (rate * new_ammo_factor * new_crew_factor))
            scale = rate_scale
            pump_scale = full_scale
            if vehicle.reload_kind == 'interval':
                scale *= interval/vehicle.interval_factor
            else:
                scale = full_scale
            if vehicle.sandbox_fast_reload:
                pump_scale = 1.
                if not vehicle.burst_pending:
                    scale = 1.
            if vehicle.duplet_pending and vehicle.burst_remaining == 1:
                scale = 1.
            if scale != 1:
                vehicle.reload_total *= scale
                if vehicle.reload_at > at:
                    vehicle.reload_at = at + (vehicle.reload_at-at)*scale
                    self.emit('reload', vehicle.entity_id, delay=max(0.,vehicle.reload_at-now),
                              total=vehicle.reload_total)
                elif (not vehicle.reload_at and vehicle.alive and not self.finished_at
                      and (vehicle.clip or not vehicle.pump_times)):
                    self.emit('reload', vehicle.entity_id, delay=0., total=vehicle.reload_total)
            if pump_scale != 1 and vehicle.pump_at > at:
                vehicle.pump_total *= pump_scale
                vehicle.pump_at = at + (vehicle.pump_at-at)*pump_scale
                if not vehicle.clip:
                    self._emit_pump_gate(vehicle, now)
                self._emit_pump(vehicle, now)
            elif scale != 1 and vehicle.pump_at > at:
                # Interval-only change: the refill keeps its exact timer, but the
                # reload event above clears the native secondary timer, so resend
                # the unchanged pump snapshot after it.
                self._emit_pump(vehicle, now)
            vehicle.reload_speed_factor = rate
            vehicle.interval_factor = interval
            self.applied_ammo_reload_factors[vehicle.entity_id] = new_ammo_factor
            self.applied_crew_reload_factors[vehicle.entity_id] = new_crew_factor
            engine = self.engines.get(vehicle.entity_id)
            role_mobility = self._boss_mobility(vehicle)
            vehicle.engine_factor = math.prod((spec.engine_factor for spec in active),
                                             start=item_engine * role_mobility * engine_bonus
                                             * (big_boss.ENGINE_POWER if boss or amplifier else 1.)) * (
                engine.power_factor if engine is not None else 1.)
            vehicle.rotation_factor = math.prod((spec.rotation_factor for spec in active), start=item_traverse)
            vehicle.forward_speed_bias = (speed_bonus + sum(spec.forward_bias_kmh for spec in active))/3.6
            vehicle.reverse_speed_bias = sum(spec.reverse_bias_kmh for spec in active)/3.6
        targeting_changed = vehicle.gun.set_factors(self._crew_role_factor(vehicle, 'gunner')
                                                   * sandbox.stat_bonus(vehicle, sandbox.STAT_TURRET)
                                                   * item_traverse, 1.)
        aim_factor = math.prod(spec.aiming_time_factor for spec in active)
        if catalyst is not None:
            aim_factor *= big_boss.CATALYST_AIM[catalyst]
        dispersion_factor = math.prod(spec.dispersion_factor for spec in active)
        targeting_changed |= (aim_factor, dispersion_factor) != (vehicle.consumable_aiming_time_factor,
                                                                vehicle.consumable_dispersion_factor)
        vehicle.consumable_aiming_time_factor = aim_factor
        vehicle.consumable_dispersion_factor = dispersion_factor
        if self.hell_effects is not None:
            # Only the ordinary Duplet carries aim and dispersion penalties.
            duplet = self.hell_effects.has(vehicle.entity_id, uprising.DUPLET)
            aim_factor = uprising.DUPLET_AIM_FACTOR if duplet else 1.
            dispersion_factor = uprising.DUPLET_DISPERSION_FACTOR if duplet else 1.
            if uprising.active(vehicle, uprising.BERSERK, now):
                dispersion_factor *= uprising.BERSERK_DISPERSION_FACTOR
            targeting_changed |= (aim_factor, dispersion_factor) != (vehicle.aiming_time_factor,
                                                                    vehicle.shot_dispersion_factor)
            vehicle.aiming_time_factor = aim_factor
            vehicle.shot_dispersion_factor = dispersion_factor
        if targeting_changed:
            self.emit('targeting',vehicle.entity_id,yaw_rate=vehicle.gun.yaw_rate,
                      pitch_rate=vehicle.gun.pitch_rate)
        if sync_movable:
            self._sync_movable_armor(vehicle, now)
        vehicle.consumable_clock = now
        if self.sense_match:
            self.sense_hell.update_cloak(self, vehicle, now)
        elif self.uprising is not None:
            was_cloaked = vehicle.mad_cloaked
            was_hidden = was_cloaked or vehicle.mad_unspotted
            exposed = self.hell_effects.exposes(vehicle.entity_id, now)
            cloak = uprising.active_cloak(vehicle, now)
            vehicle.mad_cloaked = cloak is not None and not exposed
            if exposed:
                vehicle.mad_unspotted = False
            if vehicle.mad_cloaked != was_cloaked:
                if cloak is None:
                    cloak = next((spec for spec in reversed(uprising.CLOAKS)
                                  if vehicle.consumable_status.get(spec.ident) == ACTIVE),
                                 self.uprising.respawn_cloak)
                clock = next((s for s in vehicle.consumables if s and s.spec is cloak), None)
                duration = clock.duration if clock else cloak.duration
                if self.uprising.gravitizing and not vehicle.mad_cloaked and clock:
                    duration = clock.ready_at - clock.active_until
                self.emit('uprising_cloak_fx', vehicle.entity_id, compact_id=cloak.compact_id,
                          active=vehicle.mad_cloaked, at=now, duration=duration)
            self._publish_mad_visibility(vehicle, was_hidden, now)
        phased = bool(self.time_stop and self.time_stop.entity == vehicle.entity_id)
        for state in vehicle.consumables:
            if state is None:
                continue
            status = state._status(now)
            previous = vehicle.consumable_status.get(state.spec.ident)
            if (self.sense_match
                    and (state.spec in (mad_games.REFLECTOR, uprising.BERSERK) or state.spec in mad_games.SENSE_BOOST_FX)
                    and (previous == ACTIVE) != (status == ACTIVE)):
                self.emit('sense_timed_ability_fx', vehicle.entity_id, compact_id=state.spec.compact_id,
                          active=status == ACTIVE, skip_owner=phased)
            if (state.spec is uprising.PLAY_DEAD and (previous == ACTIVE) != (status == ACTIVE)
                    and not (self.uprising and self.uprising.gravitizing)):
                self.emit('uprising_play_dead_fx', vehicle.entity_id, active=status == ACTIVE, health=vehicle.health)
            if state.spec is uprising.RESPAWN_CLOAK and not self.sense_match:
                vehicle.consumable_status[state.spec.ident] = status
                continue
            if previous != status or (refresh_cooldowns and status == COOLDOWN):
                vehicle.consumable_status[state.spec.ident] = status
                role = (self.uprising and self.uprising.gravitizing
                        and state.spec.ident in uprising.GRAVITIZING_INDICATORS)
                if role and state.spec.ident in uprising.TIMED_MODIFIERS and (previous == ACTIVE) != (status == ACTIVE):
                    self._publish_state_modifiers(vehicle)
                if self.sense_match and state.spec is big_boss.MEGASHOT and previous != status:
                    self._publish_state_modifiers(vehicle)
                if not self.sense_match and state.spec is mad_games.CHAMELEON and vehicle.mad_cloaked != (status == ACTIVE):
                    was_hidden = vehicle.mad_cloaked or vehicle.mad_unspotted
                    self._set_vehicle_cloak(vehicle, status == ACTIVE, now)
                    if vehicle.mad_cloaked:
                        self.emit('mad_chameleon_fx', vehicle.entity_id, active=True, spotted=not was_hidden)
                        vehicle.mad_unspotted = True
                        vehicle.mad_spotted_until = 0.
                        self._clear_mad_irradiator(vehicle)
                    self._publish_mad_visibility(vehicle, was_hidden, now)
                    if not vehicle.mad_cloaked and vehicle.alive:
                        observers = tuple(v for v in self.vehicles.values()
                                          if v.alive and self._player_attached(v))
                        self._update_mad_spotting(observers, now, targets=(vehicle,), force=True)
                        self.emit('mad_chameleon_fx', vehicle.entity_id, active=False,
                                  spotted=not vehicle.mad_unspotted)
                if (ACTIVE in (previous, status)
                        and (state.spec in big_boss.ROLE_ACTIVE[big_boss.CATALYST]
                             or state.spec is mad_games.REFLECTOR)):
                    self._publish_state_modifiers(vehicle)
                    if state.spec is mad_games.REFLECTOR:
                        self.emit('mad_reflector_fx', vehicle.entity_id, active=status == ACTIVE,
                                  visible_teams=mad_games.visible_teams(vehicle), skip_owner=phased)
                view = state.state_at(now)
                # Rewind, Dust Devil and Blood Trail send a zero-length
                # ACTIVE edge immediately followed by COOLDOWN.
                instant = role and not state.duration and status == COOLDOWN and previous != COOLDOWN
                self.emit('consumable_state', vehicle.entity_id, ident=state.spec.ident,
                          **({'instant': True} if instant else {}),
                          compact_id=state.spec.compact_id, state=status,
                          remaining=view.remaining, total=view.total, at=now,
                          equipment=self.equipment_state(vehicle, now))

    def _movable_armor_snapshot_at(self, vehicle, now):
        """Return the complete controller configuration effective at ``now``."""
        controller = getattr(getattr(vehicle, 'definition', None),
                             'armor_states_controller', None)
        if controller is None:
            return None
        if any(getattr(row, 'kind', None) == 'health' for row in controller.states):
            hp_pct = (vehicle.health * 100.0 / vehicle.max_health) if vehicle.max_health > 0 else 0.0
            chosen = None
            for row in controller.states:
                cond = getattr(row, 'condition', None)
                if cond is None:
                    continue
                if cond.operation == 'more' and hp_pct > cond.health_percent:
                    chosen = row.ident
                    break
                if cond.operation == 'less' and hp_pct <= cond.health_percent:
                    chosen = row.ident
                    break
            if chosen is None:
                default_row = next((row for row in controller.states if row.is_default), controller.states[0])
                chosen = default_row.ident
            return MovableArmorStateSnapshot(tuple((row.ident, row.ident == chosen) for row in controller.states))
        active = tuple(state for state in vehicle.consumables if state
                       and state.spec.armor_activate_state is not None
                       and state.state_at(now).state == ACTIVE)
        if len(active) > 1:
            raise ValueError('Multiple movable armor consumables are active')
        if any(getattr(row, 'kind', None) != 'default' for row in controller.states):
            raise ValueError('Movable armor controller has no fixed defaults')
        values = {row.ident: row.enabled for row in controller.states}
        if (any(type(value) is not bool for value in values.values())
                or sum(values.values()) != 1):
            raise ValueError('Movable armor controller has no fixed defaults')
        if active:
            spec = active[0].spec
            activate,deactivate = spec.armor_activate_state,spec.armor_deactivate_state
            if (type(activate) is not int or type(deactivate) is not int
                    or activate == deactivate or activate not in values or deactivate not in values):
                raise ValueError('Invalid movable armor consumable states')
            # Property16 represents independent flags, but the collision
            # contract accepts one selected supplemental group. Any future
            # controller rows must consequently be explicit disabled here.
            values = dict.fromkeys(values, False)
            values[activate] = True
        return MovableArmorStateSnapshot(tuple(values.items()))

    def _sync_movable_armor(self, vehicle, now):
        """Publish a changed ArmorMover controller state at its sim timestamp."""
        # Reserved scenario slots are parked at zero HP. On Titan H-Nd this
        # would trigger the low-health plates (and sound) before createEntity.
        if (vehicle.entity_id in getattr(self, 'practice_slots', ())
                and vehicle.entity_id not in self.practice_active):
            return
        snapshot = self._movable_armor_snapshot_at(vehicle, now)
        if snapshot is None:
            return
        previous = vehicle.movable_armor_state
        if previous != snapshot:
            vehicle.movable_armor_state = snapshot
            self.emit('armor_states', vehicle.entity_id, states=snapshot, at=now)
            if previous is not None and getattr(self, 'started', False):
                from .sense_leakage.media import Media, Mount, Sound
                if self.sense_media is None:
                    self.sense_media = Media()
                controller = getattr(getattr(vehicle, 'definition', None), 'armor_states_controller', None)
                is_health = (controller is not None
                             and any(getattr(row, 'kind', None) == 'health' for row in controller.states))
                activated = any(ident == 1 and enabled for ident, enabled in snapshot.states)
                if is_health:
                    # Native movable_armor.bnk (814572545) -> play_mov_armor_oth28_sturmfeur (2456164762)
                    sound = Sound(814572545, 2456164762, mount=Mount.HULL, gain=1.0, clip_duration_ms=1700)
                    duration = 1750
                elif activated:
                    # Native ability_halloween_2021.bnk (1662939741) -> play_hlwn_2021_abl_shield_on (1238221359)
                    sound = Sound(1662939741, 1238221359, mount=Mount.HULL, gain=1.0, lifetime_ms=2500)
                    duration = 2500
                else:
                    # Native ability_halloween_2021.bnk (1662939741) -> play_hlwn_2021_abl_shield_off (1441309443)
                    sound = Sound(1662939741, 1441309443, mount=Mount.HULL, gain=1.0, clip_duration_ms=700)
                    duration = 750
                self.sense_media.cue(self, owner=vehicle, sounds=(sound,), duration_ms=duration, now=now)

    def _armor_state_segments(self, start, end):
        """Fractions split at ArmorMover expiries strictly inside one sim step."""
        if not end > start:
            raise ValueError('Invalid armor-state time interval')
        transitions = set()
        for vehicle in self.vehicles.values():
            for state in vehicle.consumables:
                if (state and state.spec.armor_activate_state is not None and state.uses
                        and start < state.active_until < end):
                    transitions.add(state.active_until)
        points = (start, *sorted(transitions), end)
        span = end-start
        return tuple(((left-start)/span, (right-start)/span)
                     for left,right in zip(points,points[1:]))

    def _armor_frame_state(self, vehicle, before, after, fraction, at):
        """Interpolate motion while taking the controller snapshot at one time."""
        snapshot = self._movable_armor_snapshot_at(vehicle, at)
        # A full interval already has both motion endpoints. The controller
        # still uses the interval's armor state, including at an expiry.
        if fraction == 0:
            state = before
        elif fraction == 1:
            state = after
        else:
            state = interpolate(before, after, fraction)
        armor_state = snapshot if snapshot is not None else (
            before.armor_state if before.armor_state == after.armor_state else None)
        return state if state.armor_state == armor_state else dataclasses.replace(
            state, armor_state=armor_state)

    def _armor_frame_states(self, before, after, fraction, at):
        suspended = self._suspended_entities()
        return {entity:self._armor_frame_state(self.vehicles[entity], before[entity], after[entity],
                                                fraction, at)
                for entity in before if entity not in suspended}

    def equipment_state(self, vehicle, now=None):
        """Immutable start/stop snapshot, independent of network serialization."""
        now = self.simulation_time if now is None else now
        # With fast cooldowns a running boost may go straight to READY.
        # The client's public indicator needs the item ID to remove its icon.
        rows = []
        if self.uprising and self.uprising.gravitizing:
            for slot in vehicle.consumables:
                if not slot or not slot.uses or slot.spec not in uprising.GRAVITIZING_ABILITIES:
                    continue
                status = slot._status(now)
                if status == ACTIVE:
                    rows.append((slot.spec.ident, ACTIVE, slot.activated_at, slot.duration))
                elif status == COOLDOWN:
                    rows.append((slot.spec.ident, COOLDOWN, slot.active_until, slot.ready_at - slot.active_until))
        return tuple(rows) + tuple((s.spec.ident, view.state, s.activated_at, s.active_until-s.activated_at)
                     for s in vehicle.consumables
                     if s and s.spec not in (GRAVITY_JUMP_SPEC, big_boss.BLAST_WAVE, big_boss.MEGASHOT)
                     and not (self.sense_abilities and s.spec not in mad_games.ACTIVE_SPECS
                              and s.spec in self.sense_abilities.specs(vehicle))
                     and s.spec not in big_boss.ROLE_SPECS
                     and s.spec not in uprising.RESPAWN_CLOAKS and s.spec not in uprising.ALL_ACTIVE_ABILITIES
                     and s.spec.action == 'boost'
                     and ((view := s.state_at(now)).state in (ACTIVE, COOLDOWN) or s.uses))

    def _stop_consumables(self, vehicle):
        # A dead or finished vehicle has no future weapon state.  In
        # particular, do this before recomputing stopped consumable effects so
        # their expiry cannot rescale, complete, or announce a stale reload.
        vehicle.reload_at = 0.
        vehicle.next_shell = 0
        vehicle.burst_shell,vehicle.burst_effect,vehicle.burst_remaining = None,0,0
        vehicle.burst_switch_shell = 0
        vehicle.duplet_pending = False
        vehicle.reload_kind = 'reload'
        self._stop_pump(vehicle)
        for state in vehicle.consumables:
            if state:
                state.stop(self.simulation_time)
        self._consumables(vehicle, self.simulation_time)

    def finish(self, winner=0, reason='timeout', now=None):
        if self.finished_at:
            return
        timeline = getattr(self, 'time_stop', None)
        if timeline is not None:
            if timeline.defer_finish(winner, reason, now):
                return
            timeline.abort(battle_ended=True)
        at = self.simulation_time if now is None else now
        for vehicle in self.vehicles.values():
            if vehicle.alive:
                self._advance_fire(vehicle, at)
        if self.finished_at:
            return
        self.finished_at = at
        if self.sense_media is not None:
            self.sense_media.clear(self)
        if self.sense_match:
            winner = self.sense_match.winner(self.vehicles)
            self.respawn_at.clear()
            self.sense_abilities.pending.clear()
        self.winner,self.finish_reason = winner,reason
        for vehicle in self.vehicles.values():
            vehicle.flags = 0
            if vehicle.alive:
                vehicle.speed = 0.
            vehicle.engine_mode = (1,0) if vehicle.alive else (0,0)
            self._set_hazard_warning(vehicle, None)
            self._stop_fire(vehicle, at, 'battle_end')
            self._stop_consumables(vehicle)
            if self.sense_abilities is not None:
                self.sense_abilities.remove(self, vehicle, at)
        for projectile in self.projectiles.values():
            self.emit('shot_end',projectile.shooter,shot=projectile.shot,point=projectile.position,
                      **({'guided':True} if projectile.shell.missile is not None else {}))
        self.projectiles.clear()
        if self.hell_effects is not None:
            self.hell_effects.protected_shots.clear()
            self.hell_effects.history.clear()
            self.hell_effects.lightning_hits.clear()
            for entity in tuple(self.hell_effects.marks):
                self._clear_uprising_mark(entity)
            for entity in tuple(self.hell_effects.curses):
                self._clear_uprising_curse(entity)
        for entity in tuple(self.mad_irradiated):
            self._clear_mad_irradiator(self.vehicles[entity])
        if self.boss_effects is not None:
            self.boss_effects.impulses.clear()
            self.boss_effects.blast_landings.clear()
            for entity in tuple(self.boss_effects.supply_auras):
                del self.boss_effects.supply_auras[entity]
                self._publish_state_modifiers(self.vehicles[entity])
            for entity in self.boss_effects.supply_bonuses:
                self.emit('supply_bonus', entity, level=None)
            self.boss_effects.supply_bonuses.clear()
            for entity in tuple(self.boss_effects.heal_waves):
                del self.boss_effects.heal_waves[entity]
                self._publish_state_modifiers(self.vehicles[entity])
            effect_targets = self.boss_effects.shields.keys() | self.boss_effects.poison.keys()
            self.boss_effects.shields.clear()
            self.boss_effects.poison.clear()
            for entity in sorted(effect_targets):
                self._emit_boss_vehicle_effects(self.vehicles[entity])
        if self.boss_effects is not None and self.boss_effects.traps:
            self.boss_effects.traps.clear()
            self.emit('gravitrap_expired', traps=())
        self._recon_point_probe = None
        if self.recon is not None:
            self._recon_contacts.clear()
            self._recon_camouflage_still.clear()
            for entity in self.vehicles:
                self.recon.remove_vehicle(entity)
        self.emit('period',period=4,seconds=self.POSTBATTLE_SECONDS,winner=winner)

    def leave(self, account_id, now=None, *, reason='disconnect'):
        player = self.players[account_id]
        if not player.attached:
            return
        self.cancel_time_stop(account_id)
        player.attached = False
        self.hangar_players.discard(account_id)
        player.departure_reason = reason
        self._sandbox_inputs.pop(account_id, None)
        if self._recon_point_probe is not None:
            self._recon_point_probe['points'].pop(account_id, None)
            self._recon_point_probe['next'].pop(account_id, None)
        vehicle = self.vehicle_for(account_id)
        if vehicle.autocannon is not None:
            vehicle.autocannon.held_until = 0.
        if self.sense_abilities is not None:
            at = self.simulation_time if now is None else now
            self.sense_media.stop_owner(self, vehicle.entity_id)
            self.sense_abilities.remove(self, vehicle, at, detach=True)
            self._clear_boss_vehicle(vehicle, at)
            self._clear_sense_hell_life(vehicle.entity_id)
            self._clear_mad_irradiator(vehicle)
            self._clear_owned_irradiation(vehicle)
            vehicle.mad_revenge.clear()
        if self.proving_ground and reason == 'leave' and self.world is not None:
            self._clear_practice_targets(vehicle)
        vehicle.sandbox_god_mode = False
        vehicle.sandbox_boost = False
        vehicle.sandbox_boost_strength = None
        if vehicle.alive and not self.finished_at:
            self._set_fast_reload(vehicle, False)
        vehicle.sandbox_fast_reload = False
        vehicle.sandbox_reload_override = None
        self._clear_sandbox_stats(vehicle)
        if self.recon is not None:
            self.recon.remove_vehicle(vehicle.entity_id)
            self._recon_camouflage_still.pop(vehicle.entity_id, None)
        vehicle.flags = 0
        vehicle.speed = 0.
        vehicle.engine_mode = (1,0) if vehicle.alive else (0,0)
        interrupted_reload = (vehicle.burst_pending and not vehicle.clip and vehicle.alive
                              and not self.finished_at)
        self._cancel_burst(vehicle)
        if interrupted_reload:
            self._reload_interrupted_gun(vehicle, self.simulation_time)
        self._lose_target(vehicle.entity_id)
        if not self.finished_at:
            if self.sense_lobby or self.sense_match:
                if any(p.attached for p in self.players.values()):
                    self._start_if_ready(now)
                else:
                    self.finish(0, reason, now)
            elif self.solo:
                self.finish(self.solo_victory_team or 2,reason,now)
            elif self.room_settings is not None or self.proving_ground:
                if any(p.attached for p in self.players.values()):
                    self._start_if_ready(now)
                else:
                    self.finish(0, reason, now)
            else:
                active = {p.team for p in self.players.values()
                          if p.attached and self.vehicles[p.vehicle_id].alive}
                if len(active)<2:
                    self.finish(next(iter(active),0),reason,now)
                else:
                    self._start_if_ready(now)

    @property
    def postbattle_complete(self):
        return bool(self.finished_at and
                    self.simulation_time >= self.finished_at + self.POSTBATTLE_SECONDS)

    def results(self):
        if self.sense_lobby or self.practice or not self.started or not self.finished_at:
            return []
        rows = list(self.players.values())
        if self.sense_match:
            rows.extend(stints[-1][0] for aid, stints in self.sense_departed.items() if aid not in self.players)
        results = []
        for player in rows:
            vehicle = self.vehicle_for(player.account_id)
            won = self.winner == player.team
            inventory = None if player.account_id in self.training_swappers else player.inventory_id
            results.append(BattleResult(self.result_id, player.account_id, won, vehicle.shots, vehicle.hits,
                                        vehicle.damage, self.finish_reason, inventory, reward=vehicle.battle_reward(won)))
        return results

    def _impact(self, event, states=None, *, detonate_ammo_rack=False, fire_at=None):
        if event.shot in self.resolved_shots:
            return
        if self.recon is not None:
            if event.result.hit is not None:
                self._recon_impact(event.shot, self.vehicles.get(event.shooter),
                                   self.vehicles.get(event.target), event.at)
            self._recon_contacts.pop(event.shot, None)
        self.resolved_shots.add(event.shot)
        shooter = self.vehicles[event.shooter]
        if event.obstacle is not None:
            shell = event.shell or self.shell_for(shooter)
            self.world.destroy(event.obstacle,event.direction[::2],damage=shell.damage)
        shell = event.shell or self.shell_for(shooter)
        target = self.vehicles.get(event.target)
        heals_ally = shell is not None and (shell.healing_level is not None or
            mad_games.has_passive(shooter, mad_games.REGENERATOR) and shell.kind in mad_games.HEALING_SHELLS)
        if (heals_ally and event.result.hit is not None
                and target is not None and target.alive and target.team == shooter.team
                and target is not shooter):
            self._apply_impact(event, event.result, event.target, direct=True, shell=shell, fire_at=fire_at)
            return
        if target is not None and target.sandbox_god_mode and target.team != shooter.team and event.result.hit is not None:
            event = dataclasses.replace(event, result=dataclasses.replace(
                event.result, outcome='not_penetrated', damage=0))
        if (shell and shell.missile is not None and shell.kind!='HIGH_EXPLOSIVE'
                and event.collision and event.result.hit is None):
            self.emit('explosion',event.shooter,shot=event.shot,effect_index=shell.effect_index,
                      shell_id=shell.compact_id,material=0,point=event.point,
                      direction=event.direction,at=event.at)
        if shell and shell.kind=='HIGH_EXPLOSIVE' and (event.collision or event.result.hit is not None):
            self.emit('explosion',event.shooter,shot=event.shot,effect_index=shell.effect_index,
                      shell_id=shell.compact_id,material=3 if event.result.hit else 0,
                      point=event.point,direction=event.direction,at=event.at)
            # A penetrating HE bursts inside the vehicle. Its blast does not
            # also damage neighbouring tanks. Otherwise evaluate every living
            # enemy at this collision time, never at the fire-time position.
            if event.result.outcome!='penetrated' and self.world is not None:
                primary = None
                extra = []
                suspended = self._suspended_entities()
                for target in self.vehicles.values():
                    if not target.alive or target.team==shooter.team or target.entity_id in suspended:
                        continue
                    state = states[target.entity_id] if states else None
                    pose = state.pose if state else target.pose
                    yaw = state.turret if state else target.gun.yaw
                    pitch = state.pitch if state else target.gun.pitch
                    armor_state = (event.target_armor_state
                                   if target.entity_id==event.target and event.target_armor_state is not None
                                   else state.armor_state if state is not None
                                   else target.movable_armor_state)
                    blast = self.world.assets_for(target.entity_id).armor.blast(
                        event.point,shell,pose,yaw,pitch,self.rng,
                        contact=event.result.hit if target.entity_id==event.target else None,
                        rotation=state.rotation if state else None,
                        movable_state=armor_state)
                    if target.entity_id==event.target:
                        primary = blast if blast.damage else event.result
                    elif blast.damage:
                        extra.append((target.entity_id,blast))
                self._apply_impact(event,primary or event.result,event.target,direct=True,
                                   shell=shell,fire_at=fire_at,
                                   hit_state=states.get(event.target) if states else None)
                for target,result in extra:
                    self._apply_impact(event,result,target,direct=False,shell=shell,fire_at=fire_at,
                                       hit_state=states.get(target) if states else None)
                self._apply_uprising_inferno(shooter, event, fire_at)
                return
        self._apply_impact(event,event.result,event.target,direct=True,shell=shell,
                           detonate_ammo_rack=detonate_ammo_rack,fire_at=fire_at)
        self._apply_uprising_inferno(shooter, event, fire_at)

    def _apply_impact(self, event, result, target_id, *, direct, shell=None,
                      detonate_ammo_rack=False, fire_at=None, hit_state=None):
        shooter = self.vehicles[event.shooter]
        target = self.vehicles.get(target_id)
        scenario_target = target is not None and target.entity_id in self.practice_slots
        if self.proving_ground and not self.proving_ground.can_hit(shooter, target, event.shot):
            if direct:
                self.emit('shot_end', event.shooter, shot=event.shot, point=event.point,
                          guided=shell is not None and shell.missile is not None)
            return
        enemy = target is not None and target.team!=shooter.team
        # Fixed-step callers bound projectile floating-point drift to their
        # containing grid interval. Standalone callers retain event time.
        fire_at = max(self.module_clock, event.at if fire_at is None else fire_at)
        if (direct and target is not None and target.alive and not enemy and target is not shooter
                and shell is not None and shell.healing_level is not None and result.hit is not None):
            self._boss_healing_shot(shooter, target, shell, fire_at)
            self.emit('shot_end', event.shooter, shot=event.shot, point=event.point,
                      guided=shell.missile is not None)
            return
        if (direct and target is not None and target.alive and not enemy and target is not shooter
                and shell is not None and shell.kind in mad_games.HEALING_SHELLS
                and mad_games.has_passive(shooter, mad_games.REGENERATOR) and result.hit is not None):
            self._mad_heal(shooter, target, shell.damage * mad_games.ALLY_HEAL)
            self.emit('shot_end', event.shooter, shot=event.shot, point=event.point,
                      guided=shell.missile is not None)
            return
        if enemy and target.alive:
            self._advance_fire(target, fire_at)
        # Local spall liner rule: the target's own factor scales the final rolled
        # HE HP damage (direct or splash) once, half-up, before the HP cap. A
        # copied result carries it; penetration, modules and the shell stay.
        # Reactive Armor does the same for AP/APCR/HEAT only. ArmorMover raw73
        # is separately documented by the pinned client as all-shell protection,
        # including direct and splash HE; its own catalog filter has no overlap
        # with ShieldKit or the implemented anti-HE provision.
        he = shell is not None and shell.kind=='HIGH_EXPLOSIVE'
        factor = self._armor_mover_factor(target,event.at) if enemy and shell is not None else 1.
        if enemy and not scenario_target and shell is not None and self.boss_effects is not None:
            factor *= self._boss_damage_factor(target)
        if enemy and not scenario_target and shell is not None and self.hell_effects is not None:
            factor *= self.hell_effects.mark_damage_factor(shooter, target, event.at)
        if (enemy and shell is not None and not scenario_target and self.hell_effects
                and uprising.active(target, uprising.BERSERK, event.at)):
            factor *= uprising.BERSERK_INCOMING
        anti_he_factor = 1.
        if enemy and he:
            anti_he_factor = getattr(target.definition,'he_damage_factor',1.)
            factor *= anti_he_factor
        elif (not detonate_ammo_rack and enemy and shell is not None
              and shell.kind in SHIELDED_SHELL_KINDS):
            factor *= self._shield_factor(target,event.at)
        raw = result.damage
        armor_outcome = result.outcome
        reflected = 0.
        if (self.mad_games_mode or self.sense_match) and enemy and not scenario_target and target.alive:
            factor *= self._mad_outgoing_factor(shooter, target, event.at)
            if direct and (result.hit is not None or raw > 0):
                expiry = shooter.mad_revenge.pop((target.entity_id, target.generation), None)
                if expiry is not None:
                    if event.at < expiry:
                        factor *= mad_games.REVENGE_DAMAGE
                    self._publish_mad_revenge(shooter)
            if (shell is not None and (raw > 0 or direct and result.hit is not None)
                    and mad_games.active(target, mad_games.REFLECTOR, event.at)):
                reflected = shell.damage * mad_games.REFLECTED_DAMAGE
        mitigated = factor!=1 and raw>0 and target.alive
        if mitigated:
            result = dataclasses.replace(result,damage=int(factor*raw+.5))
        if (enemy and not scenario_target and self.hell_effects is not None and shell is not None and target.alive
                and (raw > 0 or direct and result.hit is not None)
                and self._uprising_blocks_shell(target, event.shot, event.at)):
            result = dataclasses.replace(result, outcome='not_penetrated', damage=0)
            detonate_ammo_rack = False
        if enemy and target.sandbox_god_mode:
            result = dataclasses.replace(result, outcome='not_penetrated', damage=0)
            detonate_ammo_rack = False
        # Voidbreaker Tandem Salvo: if 1st shell penetrates, grant +20% pen to 2nd shell.
        tandem_info = self._tandem_shots.pop(event.shot, None)
        if (tandem_info is not None and tandem_info[1] == 1 and direct and enemy
                and result.outcome == 'penetrated'):
            group_id = tandem_info[0]
            if shooter.tandem_group == group_id:
                shooter.tandem_first_penned = True
            for shot_id, info in tuple(self._tandem_shots.items()):
                if info == (group_id, 2) and (proj := self.projectiles.get(shot_id)) is not None:
                    proj.shell = voidbreaker.boosted_penetration_shell(proj.shell)
        # Voidbreaker built-in frontal APS (VB-01 50% cut / 0x207 Bit-Flip APS)
        vb_aps = None
        if enemy and not scenario_target and target.alive and shell is not None:
            vb_aps = voidbreaker.try_aps(self, target, shooter, shell, event, result, direct=direct)
            if vb_aps is not None:
                result = vb_aps.result
                if vb_aps.bitflip:
                    detonate_ammo_rack = False
                voidbreaker.play_aps_audio(self, target, event.at, bitflip=vb_aps.bitflip)
                self.emit('explosion', target.entity_id, shot=event.shot, effect_index=shell.effect_index,
                          shell_id=shell.compact_id, material=3, point=event.point,
                          direction=event.direction, at=event.at)
                if vb_aps.mode == 'deflect' and vb_aps.deflect_direction is not None:
                    self.next_shot += 1
                    dv = tuple(c * max(350.0, shell.speed * 0.6) for c in vb_aps.deflect_direction)
                    self.emit('shot', target.entity_id, shot=self.next_shot, origin=event.point,
                              velocity=dv, gravity=shell.gravity, at=event.at,
                              shell_id=shell.compact_id, effect_index=shell.effect_index,
                              ammo_after=target.ammo, shooting_count=0)
                elif vb_aps.mode == 'heal' and vb_aps.heal_amount and target.health < target.max_health:
                    target.health = min(target.max_health, target.health + vb_aps.heal_amount)
                    self.emit('health', target.entity_id, target.entity_id, health=target.health,
                              healed=vb_aps.heal_amount, at=fire_at)
                elif vb_aps.mode == 'reflect' and vb_aps.reflect_amount and shooter.alive:
                    self._damage_health(shooter, vb_aps.reflect_amount, target.entity_id,
                                        fire_at, shell_hit=False, reflected=True)
                ev_code = {'base': 1, 'deflect': 2, 'heal': 3, 'reflect': 4}.get(vb_aps.mode, 1)
                ev_val = (vb_aps.heal_amount if vb_aps.mode == 'heal'
                          else vb_aps.reflect_amount if vb_aps.mode == 'reflect'
                          else 50 if vb_aps.mode == 'base' else 0)
                target.aps_event_seq = (target.aps_event_seq + 1) & 0xFFFF or 1
                target.aps_last_event = ev_code
                target.aps_last_value = int(ev_val)
                if target.account_id is not None and self._player_attached(target):
                    self._emit_aps_hud(target, event.at, force=True)
        if (not scenario_target and self.hell_effects is not None and direct and enemy and target.alive and shooter.alive
                and shell is not None and result.outcome == 'penetrated' and result.damage > 0):
            limit = sandbox.reload_limit(shooter)
            triggered = self.hell_effects.trigger_shot_upgrades(shooter.entity_id, 'lightning', event.at, limit)
            for upgrade, cooldown in triggered:
                self._queue_uprising_lightning(shooter, target, shell, upgrade, cooldown, event, fire_at)
                bonus = int(shell.damage * upgrade.damage_factors[0] * factor + .5)
                result = dataclasses.replace(result, damage=result.damage + bonus)
        damage = (target.health if detonate_ammo_rack and enemy and target.alive
                  else result.damage if enemy else 0)
        if (self.mad_games_mode or self.sense_match) and enemy and not scenario_target and target.alive and not detonate_ammo_rack:
            shielded = self._mad_shield_damage(target, damage, fire_at)
            if shielded != damage:
                result = dataclasses.replace(result, damage=shielded)
                damage = shielded
        if enemy:
            damage = min(target.health, damage)
        if not scenario_target and damage > 0 and self._consume_boss_shield(target, fire_at):
            damage = 0
            result = dataclasses.replace(result, damage=0, outcome='not_penetrated')
        blocked = (int(shell.damage+.5) if direct and enemy and target.alive
                   and result.hit is not None and not result.hit.external and shell is not None
                   and shell.kind != 'HIGH_EXPLOSIVE'
                   and result.outcome in ('ricochet','not_penetrated') else 0)
        if (direct and enemy and target.alive and not scenario_target
                and self.bot_director is not None and result.hit is not None):
            self.bot_director.observe_incoming_hit(target, shooter, event.at, event.direction)
            if (not target.sandbox_god_mode and shell is not None and _bot_standard_shell(shell)
                    and not he and not result.hit.external):
                # Shield/APS effects may turn a penetration into a synthetic block.
                if armor_outcome in ('ricochet', 'not_penetrated') and not damage:
                    self.bot_director.observe_bounce(shooter, target, event.at)
                elif damage and shooter.entity_id in self.training_bots:
                    self.training_bots[shooter.entity_id].bounces_on_target.pop(target_id, None)
        track_blocked = 0
        if (direct and enemy and target.alive and not damage and shell is not None
                and result.hit is not None and result.hit.external
                and result.hit.part in _TRACK_EXTRAS
                and result.outcome in ('external', 'not_penetrated')):
            track_blocked = int(shell.damage + .5)
        hit_effect = None
        hit_marks_snapshot = None
        state = (event.target_state if target_id == event.target and event.target_state is not None
                 else hit_state)
        if (target is not None and result.hit is not None and shell is not None
                and state is not None and self.world is not None):
            frames = getattr(self.world.assets_for(target_id),'hit_effects',None)
            if frames is not None:
                direction = ((event.contact_direction or event.direction) if direct else
                             tuple(a-b for a,b in zip(result.hit.point,event.point)))
                segment = frames.encode(result.hit.part,result.hit.point,direction,state)
                if segment is not None:
                    hit_effect = (shell.effect_index,segment)
                    if direct:
                        hit_marks_snapshot = self._record_hit_mark(
                            target, segment, result, shell, direction, damage)
        self.emit('impact' if direct else 'splash',event.shooter,target_id or 0,shot=event.shot,point=event.point,
                  result=result,applied_damage=damage,at=event.at,**({'raw_damage':raw} if mitigated else {}),
                  **({'blocked_damage':blocked} if blocked else {}),
                  **({'track_blocked_damage':track_blocked} if track_blocked else {}),
                  **({'hit_effect':hit_effect} if hit_effect is not None else {}),
                  **({'reflector_hit':True} if reflected and hit_effect is not None else {}),
                  **({'guided':True} if direct and shell and shell.missile is not None else {}))
        if hit_marks_snapshot is not None:
            self.emit('hit_marks', event.shooter, target.entity_id, marks=hit_marks_snapshot)
        if mitigated and damage and he and anti_he_factor != 1:
            # Semantic FX only: no timer or invulnerability; wire framing is root-owned.
            self.emit('provision_effect',target.entity_id,event.shooter,shot=event.shot,ident=ANTI_HE_PROVISION,
                      compact_id=(ANTI_HE_PROVISION<<8)|0xfd,duration=target.definition.he_effect_duration,
                      at=event.at)
        if result.hit is not None and target and target.alive and enemy:
            if self.gravity_mode and shell is not None and not target.sandbox_god_mode:
                if direct:
                    self._gravity_shell_impulse(target, shell, event.contact_direction or event.direction)
                elif he and raw > 0:
                    radius = shell.explosion_radius
                    direction = tuple(a - b for a, b in zip(result.hit.point, event.point))
                    strength = .75 * (1. - math.hypot(*direction) / radius)
                    self._gravity_shell_impulse(target, shell, direction, strength=strength)
            if direct and not scenario_target:
                shooter.direct_hits += 1
                target.hits_received += 1
                if blocked:
                    target.blocked_damage += blocked
                    self.emit('blocked_statistics',target.entity_id,damage=target.blocked_damage)
            if not scenario_target and result.outcome=='penetrated':
                shooter.piercings += 1
                target.piercings_received += 1
            self.emit('feedback', event.shooter, target.entity_id, outcome=result.outcome,
                      damage=damage, direct_he=direct and he)
        if damage:
            damage = self._damage_health(target, damage, event.shooter, fire_at, shell_hit=True,
                                         hit_effect=hit_effect, reflector_hit=bool(reflected and hit_effect),
                                         ammo_bay_exploded=bool(detonate_ammo_rack and enemy))
            if getattr(target.definition, 'name', '') == _A10 and result.hit is not None:
                self._apply_a10_part_damage(target, result.hit.point, damage,
                                            hit_state=getattr(event, 'target_state', None) if direct else hit_state)
            if (self.sense_match and direct and damage and enemy and shooter.alive
                    and shell is not None and shell.healing_level is not None):
                level = shell.healing_level
                amount = shell.damage * (big_boss.HEAL_SHOT[level] + self.rng.uniform(-.15, .15))
                if self._boss_heal(shooter, shooter, amount):
                    self.emit('boss_role_effect', shooter.entity_id, compact_id=big_boss.HEAL_SHOT_EFFECTS[level])
            if (not scenario_target and target.alive and shell is not None
                    and shell.poison_level is not None):
                self._boss_poison(shooter, target, shell.poison_level, fire_at)
            if (not scenario_target and direct and target.alive and shooter.alive
                    and mad_games.has_passive(target, mad_games.TOXIC_STARE)):
                key = (shooter.entity_id, shooter.generation)
                already_marked = key in target.mad_revenge
                target.mad_revenge[key] = fire_at + mad_games.REVENGE_DURATION
                if not already_marked:
                    self._publish_mad_revenge(target)
        if (self.proving_ground and target is not None
                and self.proving_ground.owners.get(target.entity_id) == shooter.entity_id):
            series = self.proving_ground.series.get(shooter.entity_id)
            if series is not None:
                hit = direct and result.hit is not None
                series.contact(event.shot, direct=hit, penetrated=hit and result.outcome=='penetrated',
                               damage=damage)
        if reflected and not scenario_target:
            self._apply_mad_reflected_damage(target, shooter,
                damage * mad_games.REFLECTED_DAMAGE if damage else reflected, fire_at)
        if (not scenario_target and self.mad_games_mode and enemy and direct and shell is not None
                and target.entity_id in self.training_bots and target.alive
                and (damage or result.hit is not None and not result.hit.external)):
            # React to the completed hit. Only later projectiles can be
            # reflected, even if the first hit arrived during our reload.
            state = next((slot for slot in target.consumables
                          if slot and slot.spec is mad_games.REFLECTOR), None)
            if state is not None:
                self._activate_consumable(target, state, fire_at)

    def _damage_health(self, target, amount, source, at, *, shell_hit, hit_effect=None,
                       kinetic=False, manual_respawn=False, reflected=False, reflector_hit=False,
                       ram_blast_energy=0., ammo_bay_exploded=False, reason=0):
        if self.sense_lobby:
            return 0
        """True clamped HP damage, shared death/stats, no invented impact RPC."""
        if not target.alive or target.entity_id in self._suspended_entities():
            return 0
        if target.sandbox_god_mode and not manual_respawn:
            return 0
        if kinetic and self.boss_effects is not None:
            amount = int(amount * self._boss_damage_factor(target) + .5)
        shooter = self.vehicles[source] if source is not None else None
        if self.proving_ground and not self.proving_ground.can_hit(shooter, target):
            return 0
        if target.entity_id in self.practice_slots:
            return self._damage_scenario_target(
                target, amount, source, at, shell_hit=shell_hit,
                hit_effect=hit_effect, reflector_hit=reflector_hit)
        scenario_source = shooter is not None and shooter.entity_id in self.practice_slots
        enemy = shooter is not None and shooter.team != target.team
        if (self.mad_games_mode or self.sense_match) and enemy and not (shell_hit or kinetic or reflected):
            amount = int(amount * self._mad_outgoing_factor(shooter, target, at) + .5)
        if self.hell_effects is not None and not shell_hit and amount > 0:
            if self._end_uprising_play_dead(target, at) and enemy and not kinetic:
                return 0
        if self.hell_effects and enemy and not shell_hit:
            factor = self.hell_effects.mark_damage_factor(shooter, target, at)
            if uprising.active(shooter, uprising.BERSERK, at):
                factor *= uprising.BERSERK_OUTGOING
            if uprising.active(target, uprising.BERSERK, at):
                factor *= uprising.BERSERK_INCOMING
            amount = int(amount * factor + .5)
        if scenario_source:
            # Return fire is useful pressure, but an auxiliary tank must never
            # decide a round by delivering the lethal point of damage.
            amount = min(amount, max(0, target.health - 1))
        if (self.uprising and self.uprising.gravitizing and amount >= target.health
                and not (manual_respawn or ammo_bay_exploded)
                and self.uprising.save_lethal_hit(target.entity_id)):
            amount = target.health - 1
        damage = min(target.health, amount)
        if damage <= 0:
            return 0
        self._end_vehicle_cloak(target, at)
        if shell_hit and enemy:
            shooter.hits += 1
        if enemy:
            shooter.damage += damage
            self.emit('damage_statistics',shooter.entity_id,damage=shooter.damage)
            if self.uprising is not None:
                reward = self.uprising.damage_reward(shooter, damage, killed=damage == target.health)
                self._award_elixir(shooter, reward)
            sources = [row for part,row in target.track_assist_sources.items()
                       if part in target.tracks and target.tracks[part].broken
                       and row[0] != source and row[0] in self.vehicles
                       and self.vehicles[row[0]].team == shooter.team]
            if sources:
                helper = self.vehicles[max(sources,key=lambda row:row[1])[0]]
                helper.assisted_damage += damage
                if self.uprising is not None and self.uprising.gravitizing:
                    step = uprising.GRAVITIZING_ASSIST_HP
                    reward = helper.assisted_damage // step - (helper.assisted_damage - damage) // step
                    self._award_elixir(helper, reward)
                self.emit('assisted_statistics',helper.entity_id,damage=helper.assisted_damage)
        health_before_hit = target.health
        target.health -= damage
        ammo_detonated = bool(ammo_bay_exploded and not target.alive)
        if ram_blast_energy and not target.alive:
            self.emit('ram_detonated', source, target.entity_id, energy=ram_blast_energy,
                      position=target.pose.position, at=at)
        elif ammo_detonated:
            self.emit('ammo_bay_exploded', source or 0, target.entity_id, at=at)
        self._reset_base_capture(target, source)
        target.damage_received += damage
        visible_teams = mad_games.visible_teams(target)
        if not target.alive:
            was_hidden = target.mad_cloaked or target.mad_unspotted
            target.mad_cloaked = target.mad_unspotted = False
            target.sense_spotted_by = None
            self._publish_mad_visibility(target, was_hidden, at)
        self.emit('health', source or 0, target.entity_id, health=target.health,
                  visible_teams=visible_teams,
                  **({'health_reason': reason} if reason else {}),
                  **({'ammo_bay_exploded': True} if ammo_detonated else {}),
                  **({'received_damage': damage} if shell_hit and shooter is not None
                     and shooter.entity_id != target.entity_id else {}),
                  **({'reflector_hit':True} if reflector_hit else {}),
                  **({'hit_effect':hit_effect} if hit_effect is not None else {}))
        self._damage_mode_rules(target, damage, source, at, shell_hit=shell_hit)
        if enemy and not kinetic and mad_games.has_passive(shooter, mad_games.REGENERATOR):
            self._mad_heal(shooter, shooter, damage * mad_games.LIFESTEAL)
        if enemy and self.big_boss is not None and shooter.entity_id in self.big_boss.roles:
            entity = shooter.entity_id
            progress = self.big_boss.role_progress(entity, shooter.max_health)
            leveled_up = self.big_boss.advance_level(entity, damage, shooter.max_health)
            if leveled_up and shooter.alive:
                self._emit_boss_role(entity, self._set_boss_role_ability(shooter))
                self._consumables(shooter, max(shooter.consumable_clock, at))
                self.emit('targeting', entity, yaw_rate=shooter.gun.yaw_rate,
                          pitch_rate=shooter.gun.pitch_rate)
            else:
                updated = self.big_boss.role_progress(entity, shooter.max_health)
                if leveled_up or updated != progress:
                    self.emit('boss_role_progress', entity, role=self.big_boss.roles[entity],
                              level=self.big_boss.levels[entity], progress=updated)
        if not target.alive:
            if self.sense_abilities is not None:
                self.sense_media.stop_owner(self, target.entity_id)
                self.sense_abilities.remove(self, target, at)
                self._clear_owned_irradiation(target)
                self._clear_sense_hell_life(target.entity_id)
            if self.mad_games_mode or self.sense_match:
                self._set_mad_spotted(target, True, at)
                if target.mad_revenge:
                    target.mad_revenge.clear()
                    self._publish_mad_revenge(target)
                self._clear_mad_irradiator(target)
            death_blast = None
            if not manual_respawn and self.boss_effects is not None and self.world is not None:
                for level in reversed(range(big_boss.ROLE_LEVEL_COUNT)):
                    spec = big_boss.ROLE_ACTIVE[big_boss.BOMBER][level]
                    state = next((slot for slot in target.consumables if slot and slot.spec == spec), None)
                    if state and state.activate(at):
                        death_blast = level
                        break
            if self.recon is not None:
                self.recon.remove_vehicle(target.entity_id)
                self._recon_camouflage_still.pop(target.entity_id, None)
            target.flags = 0
            target.engine_mode = (0,0)
            if enemy:
                shooter.kills += 1
            target.killer = source or 0
            target.death_at = at
            target.submerged_since = None
            self._set_hazard_warning(target, None)
            if self.proving_ground and target.account_id is not None:
                self.proving_ground.arena_deaths.add(target.entity_id)
                if enemy and shooter.account_id is not None:
                    self.proving_ground.score[shooter.team] += 1
            if self.hell_effects is not None:
                self._clear_uprising_mark(target.entity_id)
                self._clear_uprising_curse(target.entity_id)
                self.hell_effects.history.pop(target.entity_id, None)
            self._stop_fire(target, at, 'death')
            self._stop_consumables(target)
            if self.boss_effects is not None:
                self._clear_boss_vehicle(target, at)
            self.boss_aura_at.pop(target.entity_id, None)
            respawning = ((self.unlimited_lives or (self.practice and target.account_id is not None))
                          and target.account_id not in self.hangar_players and self._player_attached(target))
            if self.big_boss is not None and not manual_respawn:
                respawning = self.big_boss.destroyed(target) and respawning
                if target.entity_id in self.big_boss.bosses:
                    self._publish_state_modifiers(target)
                    self.emit('boss_lives', target.entity_id, lives=self.big_boss.lives[target.entity_id])
                if self.big_boss.tickets:
                    self.emit('boss_score', tickets=tuple(self.big_boss.tickets))
            elif self.boss_effects is not None and self._is_boss(target):
                self._publish_state_modifiers(target)
            if self.uprising is not None:
                lives = self.uprising.destroyed(target.entity_id)
                respawning = (lives > 0 and target.account_id not in self.hangar_players
                              and self._player_attached(target))
            if self.proving_ground and target.account_id is None:
                respawning = False
            if respawning:
                delay = sense_rules.RESPAWN_DELAY if self.sense_match else 3.
                if self.uprising is not None:
                    if self.uprising.gravitizing:
                        self._award_elixir(target, uprising.GRAVITIZING_DEATH_REWARD)
                        delay = uprising.GRAVITIZING_CHOICE_SECONDS
                    elif target.account_id is not None:
                        delay = uprising.CHOICE_SECONDS
                    self.uprising.prepare_offers(target.entity_id, getattr(target.definition, 'tier', 10))
                elif self.boss_role_picker and target.account_id is not None:
                    delay = 8.
                self.respawn_at[target.entity_id] = at + delay
            self.emit('killed', source or 0, target.entity_id,
                      keep_roster=respawning and (self.unlimited_lives or self.uprising is not None),
                      **({'ammo_bay_exploded': True} if ammo_detonated else {}))
            if ammo_detonated and self.terrain is not None:
                aiming = getattr(target.definition, 'aiming', None)
                if aiming is None or aiming.yaw_limits is None:
                    self._detach_ram_turret(target, shooter or target, at)
            if respawning and self.sense_match:
                generation, ids = self.sense_abilities.prepare_respawn(target)
                self.emit('sense_respawn', target.entity_id, seconds=delay,
                          draw_generation=generation, draw_ids=ids)
            if respawning and self.uprising is not None:
                self.emit('uprising_respawn', target.entity_id, source or 0, seconds=delay,
                          offers=self.uprising.offers(target.entity_id))
            if self.boss_role_picker and target.account_id is not None:
                self.emit('boss_picker', target.entity_id, state=2 if respawning else 0)
            if (self.supremacy is not None and not self.finished_at
                    and self.supremacy.finished_winner is None):
                before = self.supremacy.state()
                self.supremacy.destroyed(target.team, enemy)
                self.emit('supremacy', state=self.supremacy.state(), previous=before)
                winner = self.supremacy.winner()
                if winner is not None and self._combat_can_finish():
                    self.finish(winner, 'supremacy', at)
            if self.bot_director is not None:
                self.bot_director.observe_death(target, at)
                self.bot_director.orders.forget_enemy(target.entity_id)
            self._lose_target(target.entity_id)
            if death_blast is not None:
                self._bomber_blast(target, death_blast, health_before_hit, at)
        return damage

    def _apply_a10_part_damage(self, vehicle, world_point, value, *, is_impact=False,
                               local_point=None, hit_state=None):
        """Detach A-10A wing/tail structure based on 3D hit/impact location."""
        if getattr(vehicle.definition, 'name', '') != _A10:
            return 0
        dmg = getattr(vehicle, '_a10_damage', 0)
        if not vehicle.alive:
            self._set_airframe_damage(vehicle, 0x0F)
            return 0x0F
        if ((world_point is None and local_point is None) or getattr(vehicle, 'sandbox_god_mode', False)
                or value < (14. if is_impact else 160.)):
            return 0
        if local_point is None:
            p = vehicle.pose if hit_state is None else hit_state.pose
            rot = getattr(hit_state, 'rotation', None)
            if rot is None:
                rot = matrix(p.yaw, p.pitch, p.roll)
            local_point = (np.asarray(world_point) - p.position) @ rot
        bit = airframe.section(local_point[0], local_point[2], impact=True)
        if not bit or dmg & bit:
            return 0
        stores = bit & 3 and getattr(vehicle.definition, 'weapon', None)
        if stores:
            self._discard_wing_stores(vehicle, bit)
        self._set_airframe_damage(vehicle, dmg | bit)
        if stores:
            if switch_empty_shell(vehicle):
                self._select_a10_weapon(vehicle, self.simulation_time)
            else:
                self.emit('ammo', vehicle.entity_id)
        return bit

    def _discard_wing_stores(self, vehicle, bit):
        """Remove the occupied rails and pod before changing the wing mask."""
        missing = airframe.missing_stores(vehicle)
        if missing & bit:
            return
        rails = _maverick_slots(vehicle)
        mags = getattr(vehicle, '_a10_magazines', {})
        unlimited = self.unlimited_ammo or self.practice and vehicle.account_id is not None
        for shell in vehicle.definition.weapon.shells:
            per_side = airframe.PER_WING.get(shell.tag)
            if not per_side:
                continue
            sid = shell.compact_id
            stock = vehicle.ammo_by_shell.get(sid, 0)
            if not stock:
                continue
            saved = mags.get(sid)
            selected = sid == vehicle.shell_id
            clip = vehicle.clip if selected else (saved[0] if saved else stock)
            if shell.tag == _MAVERICK:
                lost = sum(1 for i in rails if bit == 1 << (i % 2))
            else:  # LAU-61 pods fire in pairs until a wing is lost.
                lost = clip if missing else (clip + int(bit == 2)) // 2
            capacity = 0 if missing else per_side
            remaining = min(capacity, stock if unlimited else max(0, stock - lost))
            vehicle.ammo_by_shell[sid] = remaining
            clip = min(remaining, max(0, clip - lost))
            if selected:
                vehicle.clip, vehicle.ammo = clip, remaining
            elif saved:
                mags[sid] = (clip, *saved[1:])

    def _fall_impacts(self, impacts, at):
        """Apply contact-episode fractions through the normal HP/death path."""
        if self.gravity_mode or getattr(self, 'football_rules', None) is not None:
            return
        peaks = getattr(self, '_fall_impact_peaks', None)
        if peaks is None:
            peaks = self._fall_impact_peaks = {}
        for impact in impacts:
            vehicle = self.vehicles[impact['entity']]
            if not vehicle.alive or self._protected_jump_contact(vehicle.entity_id):
                continue
            fraction = float(impact['fraction'])
            if getattr(vehicle.definition, 'flight_kind', ''):
                effective_fraction = fraction
            else:
                prev_at, prev_peak = peaks.get(vehicle.entity_id, (-1e9, 0.0))
                if at - prev_at <= 0.35:
                    if fraction <= prev_peak:
                        continue
                    effective_fraction = fraction - prev_peak
                    peaks[vehicle.entity_id] = (at, fraction)
                else:
                    effective_fraction = fraction
                    peaks[vehicle.entity_id] = (at, fraction)
            clipped = 0
            if getattr(vehicle.definition, 'name', '') == _A10:
                clipped = self._apply_a10_part_damage(
                    vehicle, impact.get('point'), float(impact.get('speed', 0.0)), is_impact=True,
                    local_point=impact.get('local_point'),
                )
            raw = vehicle.max_health*effective_fraction + self.fall_hp_carry.get(vehicle.entity_id,0.)
            damage = math.floor(raw+.5)
            # Carry only fractional HP. A structural damage cap forgives
            # the excess, it must never become debt on the next contact.
            self.fall_hp_carry[vehicle.entity_id] = raw-damage
            flight_kind = getattr(vehicle.definition, 'flight_kind', '')
            if clipped in (1, 2):
                damage = min(damage, int(vehicle.max_health * 0.32))
            elif clipped in (4, 8):
                damage = min(damage, int(vehicle.max_health * 0.22))
            elif flight_kind in ('jet', 'helicopter') and float(impact.get('fraction', 0.0)) >= 0.05:
                impact_speed = float(impact.get('speed', 0.0))
                impact_side = impact.get('kind', '')
                lethal_speed = 22.0 if flight_kind == 'jet' else 18.0
                side_lethal = 16.0 if flight_kind == 'jet' else 13.0
                if impact_speed >= lethal_speed or (impact_side in ('side', 'top') and impact_speed >= side_lethal):
                    damage = vehicle.max_health
                else:
                    damage = max(damage, int(damage * 2.0))
            source = None
            if self.boss_effects is not None:
                if self._is_boss(vehicle):
                    damage = min(damage, round(vehicle.max_health * .2))
                pushed_by, expires = self.boss_effects.impulses.get(vehicle.entity_id, (None, 0.))
                if at < expires:
                    source = pushed_by
                if impact['kind'] == 'terrain' or at >= expires:
                    self.boss_effects.impulses.pop(vehicle.entity_id, None)
            applied = self._damage_health(vehicle,damage,source,at,shell_hit=False,kinetic=True)
            if getattr(vehicle.definition, 'name', '') == _A10 and not vehicle.alive:
                self._set_airframe_damage(vehicle, 0x0F)
            self.emit('fall_impact',vehicle.entity_id,side=impact['kind'],
                      speed=impact['speed'],damage_speed=impact.get('damage_speed',impact['speed']),
                      point=impact['point'],
                      normal=impact['normal'],damage=applied,at=at)

    def _track_fall_impacts(self, impacts, at):
        """Apply measured belt contacts through the ordinary module lifecycle."""
        if self.gravity_mode or getattr(self, 'football_rules', None) is not None:
            return
        for impact in impacts:
            vehicle = self.vehicles.get(impact['entity'])
            if (vehicle is None or not vehicle.alive or vehicle.sandbox_god_mode
                    or self._protected_jump_contact(vehicle.entity_id)):
                continue
            part = impact['track']
            track = vehicle.tracks.get(part)
            if track is None:
                continue
            fraction = evaluate_track_fall(impact['speed'],impact['height'])
            episode = impact.get('episode')
            key = vehicle.entity_id,part
            previous_episode,peak = self.track_fall_peaks.get(key,(None,0.))
            previous = peak if episode is not None and episode == previous_episode else 0.
            if episode is not None:
                self.track_fall_peaks[key] = episode,max(previous,fraction)
            if fraction <= previous:
                continue
            # Quantize the cumulative peak, then take its difference. Rounding
            # every tiny contact increment upward would drain one HP on each
            # solver substep of a single soft landing.
            amount = (math.ceil(track.spec.max_health*fraction)
                      - math.ceil(track.spec.max_health*previous))
            if amount <= 0:
                continue
            self._advance_tracks(vehicle,at)
            before = track.broken,track.critical
            if fraction >= 1.:
                # A new severe peak breaks the belt even if a few repair HP
                # regenerated since the earlier contact in this episode.
                amount = max(track.health, amount)
            amount = mad_games.track_damage(vehicle, amount, at)
            applied = min(track.health,amount)
            track.damage(amount,at)
            if applied:
                self.emit('module_hit',0,vehicle.entity_id,shot=0,part=part,
                          damage=applied,health=track.health,at=at,cause='fall')
            if before != (track.broken,track.critical) or track.broken and applied:
                self._module_changed(vehicle, part, 15 if track.broken else 14, at,
                                     track_just_broke=track.broken and not before[0])

    def _protected_jump_contact(self, entity):
        if self.sense_match is None or self.world is None:
            return False
        state = self.world.motion.get(entity)
        return state is not None and state.protect_jump_landing

    def _finish_jump_landings(self, phased):
        # A rigid hull may bounce before settling. Keep the protection until
        # the same step has delivered both hull and belt contacts.
        if self.sense_match is not None:
            for entity, state in self.world.motion.items():
                if entity != phased and state.grounded:
                    state.protect_jump_landing = False

    def _ground_impact(self, impact, at):
        """Emit a ground or airborne tank impact and apply its ram HP damage.

        Both hulls take the same simultaneous impact: each loses HP for its
        own absorbed energy share and credits the other. Allies and wrecks
        take or deal none; shell mitigation factors do not apply to rams.
        """
        details = dict(impact)
        actor = details.pop('entity_a')
        target = details.pop('entity_b')
        damage = {}
        healing = []
        reflectors = set()
        reflected = []
        detonations = []
        if self.proving_ground and not self.proving_ground.can_hit(self.vehicles[actor], self.vehicles[target]):
            return
        if details.get('ram'):
            a, b = self.vehicles[actor], self.vehicles[target]
            if (not self.gravity_mode and self.football_rules is None and a.alive and b.alive
                    and (a.team != b.team or self.mad_games_mode)):
                if self.mad_games_mode or self.sense_match:
                    self._end_vehicle_cloak(a, at)
                    self._end_vehicle_cloak(b, at)
                for vehicle, other, energy in ((a, b, details['ram_energy_a']),
                                               (b, a, details['ram_energy_b'])):
                    protection = getattr(getattr(vehicle.definition,
                                                 'module_protection', None),
                                         'ramming_absorption_percent', 0.)
                    nominal = self.RAM_DAMAGE_PER_KILOJOULE*energy/1000 * (1-protection/100)
                    if vehicle.team == other.team:
                        if mad_games.has_passive(other, mad_games.REGENERATOR):
                            healing.append((other, vehicle, nominal * mad_games.ALLY_HEAL))
                        continue
                    if mad_games.has_passive(other, mad_games.RAMMER):
                        nominal *= mad_games.RAM_OUTGOING
                    if mad_games.has_passive(vehicle, mad_games.RAMMER):
                        nominal *= mad_games.RAM_INCOMING
                    if self.hell_effects is not None:
                        nominal *= self.hell_effects.upgrade(other.entity_id, 'ram').ram_out
                        nominal *= self.hell_effects.upgrade(vehicle.entity_id, 'ram').ram_in
                    # Driving can end the dash at the same tick as the collision.
                    if mad_games.active(vehicle, mad_games.ACCELERATOR, math.nextafter(at, -math.inf)):
                        nominal *= mad_games.DASH_RAM_DAMAGE_FACTOR
                    if self.mad_games_mode or self.sense_match:
                        nominal *= self._mad_outgoing_factor(other, vehicle, at)
                    amount = int(nominal+.5)
                    if self.mad_games_mode or self.sense_match:
                        amount = self._mad_shield_damage(vehicle, amount, at)
                        if mad_games.active(vehicle, mad_games.REFLECTOR, at):
                            reflectors.add(vehicle.entity_id)
                    damage[vehicle.entity_id] = min(vehicle.health, amount)
            details.update(ram_damage_a=damage.get(actor, 0),
                           ram_damage_b=damage.get(target, 0))
        if damage.get(actor) or damage.get(target):
            self.emit('ground_impact', actor, target, **details)
        else:
            pair = (actor, target) if actor < target else (target, actor)
            throttle = getattr(self, '_ground_impact_logged_at', None)
            if throttle is None:
                throttle = self._ground_impact_logged_at = {}
            if at - throttle.get(pair, -1e9) >= .5:
                throttle[pair] = at
                self.emit('ground_impact', actor, target, **details)
        for entity, source in ((actor, target), (target, actor)):
            if damage.get(entity):
                defender = self.vehicles[entity]
                energy = details['ram_energy_a' if entity == actor else 'ram_energy_b']
                blast_energy = (energy if (self.mad_games_mode or self.sense_match)
                                and -details.get('closing_speed', 0.) >= mad_games.RAM_BLAST_MIN_CLOSING_SPEED
                                and energy >= mad_games.RAM_BLAST_MIN_ENERGY else 0.)
                applied = self._damage_health(defender, damage[entity], source, at,
                                              shell_hit=False, kinetic=True,
                                              ram_blast_energy=blast_energy)
                attacker = self.vehicles[source]
                if blast_energy and applied and not defender.alive:
                    detonations.append((defender, attacker))
                if mad_games.has_passive(attacker, mad_games.REGENERATOR):
                    healing.append((attacker, attacker, applied * mad_games.LIFESTEAL))
                if entity in reflectors:
                    reflected.append((defender, attacker, applied * mad_games.REFLECTED_DAMAGE))
        for wreck, attacker in detonations:
            self._detach_ram_turret(wreck, attacker, at)
            self._ram_shockwave(wreck, at)
        for defender, attacker, amount in reflected:
            self._apply_mad_reflected_damage(defender, attacker, amount, at)
        for source, receiver, amount in healing:
            self._mad_heal(source, receiver, amount)

    def _detach_ram_turret(self, wreck, attacker, at):
        pose = wreck.pose
        x, y, z = pose.position
        dx, dz = x - attacker.pose.position[0], z - attacker.pose.position[2]
        distance = math.hypot(dx, dz)
        if distance < 1e-6:
            dx, dz, distance = math.sin(pose.yaw), math.cos(pose.yaw), 1.
        lx, lz = x + 7. * dx / distance, z + 7. * dz / distance
        parent = wreck.entity_id
        self._retire_ram_turret(parent)
        turret = mad_games.RamTurret(self.next_ram_turret, at, (x, y + 1.6, z),
                                    (lx, self.terrain.height(lx, lz) + .6, lz),
                                    pose.yaw, pose.pitch, pose.roll)
        self.next_ram_turret += 1
        self.ram_turrets[parent] = turret
        self.ram_detached_hulls.add(parent)
        self.emit('ram_turret_created', parent, turret=turret)

    def _retire_ram_turret(self, parent):
        turret = self.ram_turrets.pop(parent, None)
        if turret is not None:
            self.emit('ram_turret_removed', parent, turret_id=turret.entity)

    def _ram_shockwave(self, wreck, at):
        if self.world is None:
            return
        origin = wreck.pose.position
        affected = []
        for vehicle in self.vehicles.values():
            if not vehicle.alive or not self._player_attached(vehicle):
                continue
            distance = math.dist(vehicle.pose.position, origin)
            dx = vehicle.pose.position[0] - origin[0]
            dz = vehicle.pose.position[2] - origin[2]
            horizontal = math.hypot(dx, dz)
            if distance >= mad_games.RAM_BLAST_RADIUS or horizontal < 1e-6:
                continue
            mass = getattr(vehicle.definition, 'mass', 30_000.) or 30_000.
            mass_factor = min(1.4, math.sqrt(30_000. / mass))
            speed = mad_games.RAM_BLAST_SPEED * mass_factor * (1. - distance / mad_games.RAM_BLAST_RADIUS)
            push = (speed * dx / horizontal, 0., speed * dz / horizontal)
            entity = vehicle.entity_id
            if (self.world.add_ground_velocity(entity, push[0], push[2])
                    or self.world.add_airborne_velocity(entity, push)):
                affected.append(entity)
        self.emit('ram_shockwave', wreck.entity_id, position=origin, targets=tuple(affected), at=at)

    @staticmethod
    def _shield_factor(vehicle, at):
        # Window activated_at <= at < active_until at the impact itself, never
        # the firing time or tick end; stop() on death/battle end truncates it.
        return min((s.state_at(at).damage_taken_factor for s in vehicle.consumables
                    if s and s.activated_at<=at), default=1.)

    @staticmethod
    def _armor_mover_factor(vehicle, at):
        """ArmorMover raw73 protects from every shell at impact time only."""
        return min((s.state_at(at).all_shell_damage_factor for s in vehicle.consumables
                    if s and s.activated_at<=at), default=1.)

    @staticmethod
    def _powered_acceleration(vehicle, forward, *, speed=None, resistance=1., mode_power=1.):
        if forward not in (-1, 1):
            return None
        # Installed power includes permanent fuel/oil. Only timed boosts apply here.
        factor = getattr(vehicle, 'engine_factor', 1.) * sandbox.boost_factor(vehicle, sandbox.BOOST_POWER)
        speed = vehicle.speed if speed is None else speed
        acceleration = powered_acceleration(getattr(vehicle, 'definition', None), speed, resistance, factor * mode_power)
        return forward * acceleration if acceleration is not None else None

    def _terrain_mobility(self, vehicle):
        mobility = terrain_at(self.terrain, vehicle.definition, vehicle.pose.position)
        if (self.mad_games_mode or self.range_abilities or self.sense_match) and mad_games.active(
                vehicle, mad_games.HIGH_OCTANE, self.simulation_time):
            mobility = dataclasses.replace(mobility, resistance=mobility.resistance*mad_games.TERRAIN_RESISTANCE_FACTOR)
        return mobility

    def _drive_pitch(self, vehicle):
        """Road slope for forces, independent of suspension body lean."""
        sampler = getattr(self.world,'drive_pitch',None) if self.world else None
        return sampler(vehicle.entity_id) if callable(sampler) else vehicle.pose.pitch

    @staticmethod
    def _braking_acceleration(vehicle):
        return braking_acceleration(getattr(vehicle, 'definition', None))

    @staticmethod
    def _slope_grip_acceleration(assets, pitch, gravity):
        return slope_grip_acceleration(assets, pitch, gravity, Arena.SLOPE_GRIP_FACTOR)

    def _player_attached(self, vehicle):
        if (timeline := getattr(self, 'time_stop', None)) is not None and timeline.entity == vehicle.entity_id:
            return False
        player = self.players.get(vehicle.account_id)
        return bool(player and player.attached or vehicle.entity_id in self.training_bots
                    or getattr(self, 'proving_ground', None) and vehicle.entity_id in self.proving_ground.routes)

    def _vehicle_airborne(self, vehicle):
        return bool(self.world is not None
                    and not self.world.motion[vehicle.entity_id].grounded)

    def _observe_landing(self, vehicle, now):
        """Start a landing skid from the actual touchdown tangent velocity.

        Idempotent per tick. A flight is timed from the first tick it is
        seen airborne; a brief re-hop during a skid only reseeds its velocity.
        """
        if self.world is None:
            return
        entity = vehicle.entity_id
        if self._vehicle_airborne(vehicle):
            self._landing_airborne_since.setdefault(entity,now)
            return
        since = self._landing_airborne_since.pop(entity,None)
        if since is None:
            return
        if (any(recovered == entity for recovered,*_ in
                getattr(self.world,'dynamic_recoveries',()))
                or any(getattr(vehicle.tracks.get(part),'broken',False)
                       for part in ('chassis_track_L','chassis_track_R'))):
            self._landing_skids.pop(entity,None)
            return
        vx,_,vz = self.world.motion[entity].velocity
        skid = touchdown_skid((vx,vz),vehicle.pose.yaw,now-since)
        current = self._landing_skids.get(entity)
        if skid is not None:
            self._landing_skids[entity] = skid
        elif current is not None:
            current.velocity = (vx,vz)

    def _update_airborne_control_episode(self, vehicle, airborne, now):
        """Give a held key a bounded lease across flight and touchdown.

        The pinned client usually repeats control-state RPCs, but a jump can
        outlast the normal input lease.  In-air controls do not add track
        force; preserving the last held state lets the drivetrain restart on
        touchdown.  Explicit key-up, session detach, and the normal lease still
        stop the hull, while the episode grace is capped at eight seconds.
        """
        if not airborne:
            if (vehicle.airborne_control_active and vehicle.flags and vehicle.alive
                    and self._player_attached(vehicle)):
                # A long fall can outlast the flight lease before the first
                # grounded drive tick. Keep a continuously held key alive for
                # one bounded grace interval after touchdown; key-up still
                # clears flags in control() and does not receive this renewal.
                vehicle.airborne_input_until = max(
                    vehicle.airborne_input_until, now+self.AIRBORNE_CONTROL_GRACE)
            vehicle.airborne_control_active = False
            return
        if not vehicle.airborne_control_active:
            vehicle.airborne_control_active = True
            if vehicle.flags and vehicle.alive and self._player_attached(vehicle):
                vehicle.airborne_input_until = now + self.AIRBORNE_CONTROL_GRACE

    def _active_control_flags(self, vehicle, now):
        player_active = self._player_attached(vehicle)
        fresh = now - vehicle.last_input < self.CONTROL_INPUT_TIMEOUT
        airborne_grace = now < vehicle.airborne_input_until
        return (vehicle.flags if vehicle.alive and player_active
                and (fresh or airborne_grace) else 0)

    def _drive_speed_factor(self, vehicle):
        factor = self._crew_role_factor(vehicle, 'driver')
        if self._is_boss(vehicle) or self.sense_rules.has_provision(vehicle, big_boss.TECH_AMPLIFIER):
            factor *= big_boss.TOP_SPEED
        factor *= self._boss_mobility(vehicle)
        if self.gravity_mode:
            factor *= 1.35
        if (self.mad_games_mode or self.range_abilities or self.sense_match) and mad_games.active(
                vehicle, mad_games.HIGH_OCTANE, self.simulation_time):
            factor *= mad_games.SPEED_FACTOR
        if mad_games.active(vehicle, mad_games.CHAMELEON, self.simulation_time):
            factor *= mad_games.CHAMELEON_SPEED_FACTOR
        factor *= sandbox.boost_factor(vehicle, sandbox.BOOST_SPEED)
        if item := self.sense_equipment and self.sense_equipment.mobility(vehicle):
            factor *= item.speed
        return factor

    def _drive_observability(self, vehicle, now=None):
        """Return trace-only inputs to the local longitudinal model.

        This intentionally mirrors the current sandbox controller without
        changing it. Native traces can therefore distinguish a client-derived
        fact from a value selected by the local fallback.
        """
        definition = getattr(vehicle, 'definition', None)
        drive = getattr(definition, 'drive', None)
        mass = getattr(definition, 'mass', None)
        power_hp = getattr(drive, 'engine_power_hp', None)
        brake_force = getattr(drive, 'brake_force', None)
        finite_mass = (isinstance(mass, (int, float)) and not isinstance(mass, bool)
                       and math.isfinite(mass) and mass > 0)
        finite_brake = (isinstance(brake_force, (int, float)) and not isinstance(brake_force, bool)
                        and math.isfinite(brake_force) and brake_force > 0)
        raw_brake = 9.81 * brake_force / mass if finite_mass and finite_brake else None
        brake_fallback = raw_brake is None or not 1. <= raw_brake <= 20.
        flags = vehicle.flags if vehicle.alive else 0
        active_flags = self._active_control_flags(vehicle, now) if now is not None else flags
        forward = int(bool(flags & 1)) - int(bool(flags & 2))
        active_forward = int(bool(active_flags & 1)) - int(bool(active_flags & 2))
        assets = self.world.assets_for(vehicle.entity_id) if self.world else None
        driver_factor = self._drive_speed_factor(vehicle)
        top_forward = ((assets.forward_speed if assets else 11.5)
                       + vehicle.forward_speed_bias) * driver_factor
        top_reverse = ((assets.reverse_speed if assets else 5.)
                       + vehicle.reverse_speed_bias) * driver_factor
        gravity = getattr(self.world, 'GRAVITY', None) if self.world else None
        pitch = self._drive_pitch(vehicle)
        surface_cos = max(.05,math.cos(pitch))
        mobility = self._terrain_mobility(vehicle)
        slope = 0.
        if (isinstance(gravity, (int, float)) and not isinstance(gravity, bool)
                and math.isfinite(gravity) and gravity > 0):
            slope = gravity * math.sin(pitch) * math.cos(pitch)
        powered = self._powered_acceleration(vehicle,forward,
            speed=vehicle.speed/surface_cos,resistance=mobility.resistance,
            mode_power=2.2 if getattr(self, 'football_rules', None) is not None else 1.5 if self.gravity_mode else 1.) if forward else None
        surface_code = None
        sampler = getattr(self.terrain, 'surface_code', None)
        if callable(sampler):
            surface_code = sampler(vehicle.pose.position[0], vehicle.pose.position[2])
        return dict(mass=mass if finite_mass else None,
                    engine_power_hp=(power_hp if isinstance(power_hp, (int, float))
                                     and not isinstance(power_hp, bool) and math.isfinite(power_hp)
                                     else None),
                    forward_input=forward,
                    effective_input_flags=active_flags,
                    effective_forward_input=active_forward,
                    input_age_seconds=(max(0., now - vehicle.last_input)
                                       if now is not None else None),
                    airborne_grace_seconds=(max(0., vehicle.airborne_input_until - now)
                                            if now is not None else None),
                    powered_acceleration=(powered*surface_cos if powered is not None else None),
                    raw_brake_acceleration=raw_brake,
                    brake_acceleration=self._braking_acceleration(vehicle),
                    brake_fallback=brake_fallback,
                    forward_cap=top_forward, reverse_cap=top_reverse,
                    driver_factor=driver_factor, slope_acceleration=slope,
                    road_pitch=pitch,surface_speed=vehicle.speed/surface_cos,
                    engine_mode=vehicle.engine_mode,
                    terrain_resistance=mobility.resistance,
                    terrain_class=mobility.surface_index,surface_source=mobility.source,
                    surface_code=surface_code)

    def _drive(self, vehicle, dt, now):
        """Original synchronous entry point, also used by focused fixtures."""
        flow = self._drive_steps(vehicle,dt,now)
        try:
            args,options = next(flow)
        except StopIteration as done:
            return done.value
        result = self.world.move(*args,**options)
        try:
            flow.send(result)
        except StopIteration as done:
            return done.value
        raise RuntimeError('Drive yielded more than one movement request')

    def _drive_steps(self, vehicle, dt, now):
        initial_yaw = vehicle.pose.yaw
        airborne = self._vehicle_airborne(vehicle)
        self._update_airborne_control_episode(vehicle, airborne, now)
        self._observe_landing(vehicle, now)
        player = self.players.get(vehicle.account_id)
        controlled = self._player_attached(vehicle)
        ground_mode = (self.world is not None and
                       getattr(self.world, 'experimental_ground_impacts', False))
        flags = (self._active_control_flags(vehicle, now)
                 if controlled or not ground_mode else 0)
        pull = (self.boss_effects.pull(vehicle.team, vehicle.pose.position,
                                  getattr(vehicle.definition, 'mass', big_boss.BLAST_REFERENCE_MASS),
                                  now=now)
                if self.boss_effects is not None and self.boss_effects.traps and vehicle.alive and self.world
                else None)
        if pull is not None:
            trap_response = -math.expm1(-big_boss.TRAP_RESPONSE*dt)
            if airborne:
                vx, _, vz = self.world.motion[vehicle.entity_id].velocity
                self.world.add_flight_velocity(vehicle.entity_id,
                    ((pull[0]-vx)*trap_response, 0., (pull[1]-vz)*trap_response))
        if ((self.gravity_mode or getattr(self, 'football_rules', None) is not None
                or (self.world is not None and getattr(self.world.motion[vehicle.entity_id], 'protect_jump_landing', False)))
                and airborne and vehicle.alive):
            self._gravity_air_control(vehicle, flags, dt)
        turn = int(bool(flags&8))-int(bool(flags&4))
        forward = int(bool(flags&1))-int(bool(flags&2))
        if forward<0:
            turn = -turn
        ground_motion = (self.world.ground_motion.get(vehicle.entity_id)
                         if ground_mode and not airborne else None)
        ground_motion_active = bool(ground_motion and ground_motion.active
                                    and ground_motion.velocity is not None)
        if ground_motion_active:
            forward_axis = (math.sin(vehicle.pose.yaw), math.cos(vehicle.pose.yaw))
            vehicle.speed = (ground_motion.velocity[0]*forward_axis[0]
                             + ground_motion.velocity[1]*forward_axis[1])
        left_broken = bool(getattr(vehicle.tracks.get('chassis_track_L'),'broken',False))
        right_broken = bool(getattr(vehicle.tracks.get('chassis_track_R'),'broken',False))
        broken = left_broken or right_broken
        track_motion = self._track_drive_motion.get(vehicle.entity_id)
        if airborne:
            # Re-seed from the physical landing velocity, never a stale
            # pre-flight planar episode. No contact damping acts in flight.
            self._track_drive_motion.pop(vehicle.entity_id,None)
            track_motion = None
        elif broken and track_motion is None:
            fx,fz = math.sin(vehicle.pose.yaw),math.cos(vehicle.pose.yaw)
            physical = self.world.motion[vehicle.entity_id].velocity if self.world else (0.,0.,0.)
            lateral = physical[0]*fz-physical[2]*fx
            velocity = (ground_motion.velocity if ground_motion_active else
                        (fx*vehicle.speed+fz*lateral,fz*vehicle.speed-fx*lateral))
            yaw_rate = self._track_drive_yaw_rates.get(vehicle.entity_id,0.)
            if ground_motion_active:
                yaw_rate = ground_motion.yaw_rate+self._track_drive_track_rates.get(vehicle.entity_id,0.)
            track_motion = TrackDriveMotion(velocity,yaw_rate)
            self._track_drive_motion[vehicle.entity_id] = track_motion
        else:
            if track_motion is not None and ground_motion_active:
                track_motion.velocity = ground_motion.velocity
                track_motion.yaw_rate = ground_motion.yaw_rate
        if track_motion is not None:
            fx,fz = math.sin(vehicle.pose.yaw),math.cos(vehicle.pose.yaw)
            vehicle.speed = track_motion.velocity[0]*fx+track_motion.velocity[1]*fz
        # Broken-belt contact owns its own momentum; flight owns Bullet's.
        if broken or track_motion is not None:
            self._landing_skids.pop(vehicle.entity_id,None)
        landing = None if airborne else self._landing_skids.get(vehicle.entity_id)
        if landing is not None:
            if ground_motion_active:
                landing.velocity = ground_motion.velocity
            vehicle.speed = (landing.velocity[0]*math.sin(vehicle.pose.yaw)
                             + landing.velocity[1]*math.cos(vehicle.pose.yaw))
        previous_speed = vehicle.speed
        internal_fwd = float(getattr(vehicle.definition, 'internal_track_forward', 0.0) or 0.0)
        internal_bwd = float(getattr(vehicle.definition, 'internal_track_backward', 0.0) or 0.0)
        emergency_drive = False
        if broken:
            turn = 0
            if forward < 0 and internal_bwd > 0.:
                emergency_drive = True
            elif forward > 0 and internal_fwd > 0.:
                emergency_drive = True
            else:
                forward = 0
        engine = self.engines.get(vehicle.entity_id)
        engine_off = bool(getattr(vehicle, '_engine_off', False))
        if (engine is not None and engine.destroyed) or engine_off:
            # A destroyed or shut-down engine is immobilized on the ground. In flight,
            # retain Bullet's existing momentum/gravity path without a snap.
            forward = turn = 0
            emergency_drive = False
            if vehicle.alive and not airborne and not ground_motion_active and landing is None:
                vehicle.speed = 0.
        # Held track input still drives engine audio during flight.
        drive_mask = flags & 15 if forward or turn else 0
        vehicle.engine_mode = ((0,0) if not vehicle.alive or (engine is not None and engine.destroyed) or engine_off
                               else (3,drive_mask) if drive_mask else (1,0))
        track_yaw_delta = yaw_delta = drive_acceleration = 0.
        planar_displacement = planar_velocity = None
        damped_ground_yaw_rate = 0.
        instant_brake = False
        if not airborne:
            assets = self.world.assets_for(vehicle.entity_id) if self.world else None
            pitch = self._drive_pitch(vehicle)
            surface_cos = max(.05, math.cos(pitch))
            mobility = self._terrain_mobility(vehicle)
            # Timed speed biases add once to the permanent caps (which already
            # carry gear oil); shared assets and the definition are never changed.
            # The pinned client exposes crew injury state. The official client
            # support rule explicitly halves a shell-shocked driver's top speed;
            # it does not provide a numeric acceleration or turn-rate multiplier.
            # Apply only the documented cap here. The factor is queried from the
            # per-vehicle CrewState on every fixed step, so a medkit restores the
            # current drive without mutating shared assets.
            driver_factor = self._drive_speed_factor(vehicle)
            top_forward = ((assets.forward_speed if assets else 11.5) + vehicle.forward_speed_bias) * driver_factor
            top_reverse = (((assets.reverse_speed if assets else 5.) + vehicle.reverse_speed_bias) *
                           driver_factor * sandbox.stat_bonus(vehicle, sandbox.STAT_REVERSE))
            if getattr(self, 'football_rules', None) is not None:
                top_forward *= 1.45
                top_reverse *= 1.55
            if emergency_drive:
                top_forward *= internal_fwd
                top_reverse *= internal_bwd
            target = forward*(top_forward if forward>0 else top_reverse)*surface_cos
            # Turn rate takes only the timed rotation factor, never the engine one.
            turn_rate = ((assets.rotation_speed if assets else math.radians(35))
                         *vehicle.effective_hull_rotation_factor*mobility.turn_factor)
            if getattr(self, 'football_rules', None) is not None:
                turn_rate *= 1.45
            if pull is not None:
                pull_speed = math.hypot(*pull)
                intensity = 1. if pull_speed < 1e-6 else min(1., pull_speed / 5.)
                capped = math.copysign(min(abs(target)*big_boss.TRAP_DRIVE_SPEED_FACTOR,
                                           big_boss.TRAP_DRIVE_SPEED_CAP), target)
                target = target + (capped - target) * intensity
                turn_rate *= 1. + (big_boss.TRAP_TURN_FACTOR - 1.) * intensity
            # A complete native definition uses the bounded local P/v drivetrain.
            # Braking now has a separate guarded force/mass approximation; neither
            # branch changes gravity or collision response.
            drive = getattr(vehicle.definition, 'drive', None)
            fuel = drive.power_bonus_factor if drive is not None else 1.
            acceleration = (self._braking_acceleration(vehicle)
                            if not forward or vehicle.speed*forward<0 else None)
            if acceleration is None:
                mode_power = 2.2 if getattr(self, 'football_rules', None) is not None else 1.5 if self.gravity_mode else 1.
                powered = self._powered_acceleration(vehicle,forward,
                    speed=vehicle.speed/surface_cos,resistance=mobility.resistance,mode_power=mode_power)
                acceleration = (abs(powered) if powered is not None else
                                5*fuel*vehicle.engine_factor*mode_power*sandbox.boost_factor(vehicle, sandbox.BOOST_POWER))
            if not vehicle.alive:
                acceleration = 5.
            elif broken and not emergency_drive:
                # An input lease expiring is not a brake impulse. The broken
                # belts supply their passive contact drag below, including when
                # both are torn; they cannot power or pivot a stopped hull.
                acceleration = 0.
            # Engine/brake forces act along the road. `speed` is horizontal,
            # while engine power and the stock speed cap describe surface speed.
            acceleration *= surface_cos
            wheeled = is_wheeled_vehicle(vehicle.definition)
            effective_turn_rate = (
                turn_rate * wheeled_steering_scale(vehicle.speed, can_pivot=wheeled_can_pivot(vehicle.definition))
                if wheeled else turn_rate
            )
            track_yaw_delta = turn*effective_turn_rate*dt
            yaw_delta = track_yaw_delta
            if ground_motion_active and track_motion is None:
                damped_ground_yaw_rate = (ground_motion.yaw_rate *
                    math.exp(-self.world.GROUND_YAW_DAMPING*dt))
                yaw_delta += damped_ground_yaw_rate*dt
            # `speed` is horizontal metres/second along the hull heading.  The
            # support solver already fitted the hull's pitch from its four
            # carrying points, so gravity's matching horizontal longitudinal
            # component is g*sin(pitch)*cos(pitch). The ground momentum layer
            # handles turning slip separately from these longitudinal forces.
            slope = 0.
            rolling_step = 0.
            gravity = getattr(self.world, 'GRAVITY', None)
            if (isinstance(pitch, (int, float)) and not isinstance(pitch, bool)
                    and math.isfinite(pitch) and isinstance(gravity, (int, float))
                    and not isinstance(gravity, bool) and math.isfinite(gravity) and gravity > 0):
                slope = gravity*math.sin(pitch)*math.cos(pitch)
                grip = self._slope_grip_acceleration(assets, pitch, gravity)
                if grip is not None:
                    acceleration = min(acceleration, grip)
                rolling_step = rolling_acceleration(mobility.resistance,pitch,gravity)*dt
                if (broken and abs(vehicle.speed) < .05
                        and abs(track_motion.yaw_rate) < .02 and grip is None):
                    # A torn belt dissipates a moving hull's momentum, but a
                    # stopped hull still has static brake contact. Do not let
                    # an arbitrarily gentle grade start a perpetual pivot.
                    rolling_step += min(abs(slope), self._braking_acceleration(vehicle))*dt
            if not broken and not (engine and engine.destroyed) and vehicle.alive:
                target, acceleration, instant_brake = sandbox.brake_assist(
                    sandbox.stat_percent(vehicle, sandbox.STAT_BRAKE),
                    vehicle.speed, forward, target, acceleration, slope, dt)
            vehicle.speed, drive_acceleration = advance_speed(
                vehicle.speed, target, acceleration, slope, rolling_step, dt)
            if instant_brake:
                vehicle.speed = 0.
        passive = None
        if track_motion is not None and not emergency_drive:
            before_drag = vehicle.speed
            passive = passive_track_step(vehicle.speed,track_motion.yaw_rate,
                                         left_broken,right_broken,dt)
            vehicle.speed = passive.speed
            drive_acceleration += (vehicle.speed-before_drag)/dt
            yaw_delta = track_yaw_delta+passive.yaw_delta
            track_motion.yaw_rate = passive.yaw_rate
            # Contact changes the existing world momentum, rather than
            # rotating its entire magnitude along with the hull in one tick.
            fx,fz = math.sin(vehicle.pose.yaw),math.cos(vehicle.pose.yaw)
            lateral = track_motion.velocity[0]*fz-track_motion.velocity[1]*fx
            rate = BOTH_DRAG_RATE if left_broken and right_broken else COAST_DRAG_RATE if broken else 0.
            lateral *= math.exp(-rate*dt)
            velocity = (fx*vehicle.speed+fz*lateral,fz*vehicle.speed-fx*lateral)
            middle_yaw = vehicle.pose.yaw+yaw_delta*.5
            along = velocity[0]*math.sin(middle_yaw)+velocity[1]*math.cos(middle_yaw)
            grip = getattr(self.world,'GROUND_LATERAL_GRIP',17.658) if self.world else 17.658
            planar_velocity,residual_slip = skid_velocity(
                velocity,middle_yaw,along,grip*dt)
            planar_displacement = tuple(v*dt for v in planar_velocity)
        elif track_motion is not None and emergency_drive:
            fx, fz = math.sin(vehicle.pose.yaw), math.cos(vehicle.pose.yaw)
            planar_velocity = (fx * vehicle.speed, fz * vehicle.speed)
            planar_displacement = (planar_velocity[0] * dt, planar_velocity[1] * dt)
            track_motion.velocity = planar_velocity
            track_motion.yaw_rate = 0.
            residual_slip = 0.
        effort = getattr(self.world,'set_drive_effort',None) if self.world else None
        if callable(effort):
            effort(vehicle.entity_id,
                   drive_acceleration,
                   0. if airborne else vehicle.speed*yaw_delta/dt,
                   forward)
        if track_motion is None:
            residual_slip = 0.
        if landing is not None:
            # Drivetrain, slope and rolling act along the hull as an impulse
            # on the touchdown momentum; reduced side grip then removes the
            # lateral part. Turning cannot re-label sideways speed as forward.
            fx,fz = math.sin(vehicle.pose.yaw),math.cos(vehicle.pose.yaw)
            push = vehicle.speed-previous_speed
            velocity = (landing.velocity[0]+fx*push,landing.velocity[1]+fz*push)
            middle_yaw = vehicle.pose.yaw+yaw_delta*.5
            along = velocity[0]*math.sin(middle_yaw)+velocity[1]*math.cos(middle_yaw)
            grip = getattr(self.world,'GROUND_LATERAL_GRIP',17.658) if self.world else 17.658
            grip *= sandbox.stat_bonus(vehicle, sandbox.STAT_GRIP, maximum=3.)
            planar_velocity,residual_slip = skid_velocity(velocity,middle_yaw,
                0. if instant_brake else along,
                math.inf if instant_brake else grip*grip_fraction(landing.elapsed)*dt)
            planar_displacement = (planar_velocity[0]*dt,planar_velocity[1]*dt)
        elif ground_mode and not airborne and track_motion is None:
            old_velocity = (ground_motion.velocity if ground_motion_active else
                (math.sin(vehicle.pose.yaw)*previous_speed,
                 math.cos(vehicle.pose.yaw)*previous_speed))
            grip = self.world.GROUND_LATERAL_GRIP * sandbox.stat_bonus(vehicle, sandbox.STAT_GRIP, maximum=3.)
            if is_wheeled_vehicle(vehicle.definition):
                grip *= WHEELED_LATERAL_GRIP_FACTOR
            if (self.mad_games_mode or self.range_abilities or self.sense_match) and mad_games.active(
                    vehicle, mad_games.HIGH_OCTANE, self.simulation_time):
                grip *= mad_games.HIGH_OCTANE_LATERAL_GRIP
            planar_velocity,residual_slip = steering_skid(
                old_velocity, vehicle.pose.yaw, yaw_delta, vehicle.speed,
                math.inf if instant_brake else grip*dt, mobility.turn_factor)
            planar_displacement = (planar_velocity[0]*dt,planar_velocity[1]*dt)
        if pull is not None and not airborne:
            # The field damps incoming momentum toward its pull plus the
            # reduced track input. Contacts still resolve the resulting move.
            heading = vehicle.pose.yaw+yaw_delta*.5
            fx, fz = math.sin(heading), math.cos(heading)
            vx, vz = planar_velocity if planar_velocity is not None else (
                fx*vehicle.speed, fz*vehicle.speed)
            vx += (pull[0]+fx*target-vx)*trap_response
            vz += (pull[1]+fz*target-vz)*trap_response
            planar_velocity = (vx, vz)
            planar_displacement = (vx*dt, vz*dt)
            residual_slip = abs(vx*fz-vz*fx)
        if self.world:
            start_pose = vehicle.pose
            if ground_mode or track_motion is not None or landing is not None or pull is not None:
                vehicle.pose,moved = yield ((vehicle.speed*dt,yaw_delta),
                    dict(entity=vehicle.entity_id,dt=dt,
                         planar_displacement=planar_displacement,
                         planar_velocity=planar_velocity,
                         track_yaw_rate=track_yaw_delta/dt))
            else:
                vehicle.pose,moved = yield ((vehicle.speed*dt,yaw_delta),
                    dict(entity=vehicle.entity_id,dt=dt))
            state = self.world.motion[vehicle.entity_id]
            self._update_airborne_control_episode(vehicle, not state.grounded, now)
            if airborne != (not state.grounded):
                self.emit('landed' if state.grounded else 'airborne',vehicle.entity_id,
                          position=vehicle.pose.position,velocity=state.velocity,at=now)
            if airborne or not state.grounded:
                # Tracks have no traction in flight. Keep the physical
                # horizontal velocity, including any loss against an obstacle.
                vx,_,vz = state.velocity
                vehicle.speed = vx*math.sin(vehicle.pose.yaw)+vz*math.cos(vehicle.pose.yaw)
            elif ground_mode:
                if callable(getattr(self.world,'drive_pitch',None)):
                    # The support solver rotates physical velocity at road
                    # curvature. A mean position delta would reinsert energy
                    # removed at the start of a ramp or a blocked contact.
                    actual_velocity = state.velocity[0],state.velocity[2]
                else:
                    actual_velocity = ((vehicle.pose.position[0]-start_pose.position[0])/dt,
                                       (vehicle.pose.position[2]-start_pose.position[2])/dt)
                actual_yaw_rate = (track_motion.yaw_rate if track_motion is not None
                                   else damped_ground_yaw_rate)
                ground_motion.velocity = actual_velocity
                ground_motion.yaw_rate = actual_yaw_rate
                ground_motion.active = (
                    residual_slip > .001 or abs(actual_yaw_rate) > .01)
                if not ground_motion.active:
                    ground_motion.velocity = (0.,0.)
                    ground_motion.yaw_rate = 0.
                vehicle.speed = (actual_velocity[0]*math.sin(vehicle.pose.yaw)
                                 + actual_velocity[1]*math.cos(vehicle.pose.yaw))
            elif callable(getattr(self.world,'drive_pitch',None)):
                vehicle.speed = (state.velocity[0]*math.sin(vehicle.pose.yaw)
                                 + state.velocity[2]*math.cos(vehicle.pose.yaw))
            elif not moved and vehicle.speed:
                vehicle.speed = 0.
        else:
            pose = vehicle.pose
            yaw = (pose.yaw+yaw_delta+math.pi)%math.tau-math.pi
            dx,dz = (planar_displacement if planar_displacement is not None
                     else (math.sin(yaw)*vehicle.speed*dt,math.cos(yaw)*vehicle.speed*dt))
            x,z = pose.position[0]+dx,pose.position[2]+dz
            vehicle.pose = Pose((x,self.terrain.height(x,z),z),yaw)
            moved = True
        actual_yaw_rate = wrap(vehicle.pose.yaw-initial_yaw)/dt
        self._track_drive_yaw_rates[vehicle.entity_id] = actual_yaw_rate
        self._track_drive_track_rates[vehicle.entity_id] = actual_yaw_rate-damped_ground_yaw_rate
        if track_motion is not None:
            # A wall that blocks this turn must also remove its stored yaw
            # momentum. Do not accumulate an invisible turn behind geometry.
            expected = yaw_delta/dt
            if passive is not None and abs(actual_yaw_rate-expected) > 1e-5:
                # Keep the end-of-step damping. A partially blocked turn
                # scales that end rate, rather than replacing it with this
                # slice's larger average angular rate.
                passive_average = passive.yaw_delta/dt
                observed = actual_yaw_rate-track_yaw_delta/dt
                fraction = (max(0., min(1., observed/passive_average))
                            if abs(passive_average) > 1e-9 else 0.)
                track_motion.yaw_rate = passive.yaw_rate*fraction
                if ground_motion is not None:
                    ground_motion.yaw_rate = track_motion.yaw_rate
            if self.world:
                state = self.world.motion[vehicle.entity_id]
                track_motion.velocity = (state.velocity[0],state.velocity[2])
            else:
                track_motion.velocity = planar_velocity
            vehicle.speed = (track_motion.velocity[0]*math.sin(vehicle.pose.yaw)
                             +track_motion.velocity[1]*math.cos(vehicle.pose.yaw))
            if not broken and abs(track_motion.yaw_rate) < .01 and residual_slip < .001:
                self._track_drive_motion.pop(vehicle.entity_id,None)
        if landing is not None:
            # Keep only the momentum that survived contact (walls, slopes).
            if self.world:
                state = self.world.motion[vehicle.entity_id]
                landing.velocity = (state.velocity[0],state.velocity[2])
            else:
                landing.velocity = planar_velocity
            landing.elapsed += dt
            if residual_slip < .001 or landing.elapsed >= LANDING_MAX_DURATION:
                self._landing_skids.pop(vehicle.entity_id,None)
        # Swept short flights can land inside move(), without dynamic_commit.
        self._observe_landing(vehicle, now)
        return moved

    def _drive_vehicles(self, vehicles, dt, now, *, piloted=()):
        if self.world is not None and getattr(self.world, '_unified_physics', None) is not None:
            self._last_drive_parallel = False
            flows = []
            requests = {}
            results = {}
            for v in vehicles:
                flow = self._drive_steps(v, dt, now)
                try:
                    (distance, yaw_delta), options = next(flow)
                except StopIteration as done:
                    results[v.entity_id] = done.value
                    continue
                flows.append((v, flow))
                requests[v.entity_id] = (
                    distance,
                    yaw_delta,
                    options.get('planar_displacement'),
                    options.get('planar_velocity'),
                    options.get('track_yaw_rate'),
                )
            outcomes = self.world._unified_physics.step_world(
                self.world, requests, dt, piloted=piloted
            )
            for v, flow in flows:
                try:
                    flow.send(outcomes[v.entity_id])
                except StopIteration as done:
                    results[v.entity_id] = done.value
                    continue
                raise RuntimeError('Drive yielded more than one movement request')
            driven_ids = {v.entity_id for v, _ in flows}
            for eid, vehicle in self.vehicles.items():
                if eid not in driven_ids and eid in outcomes:
                    vehicle.pose = self.world.poses[eid]
                    vx, _, vz = self.world.motion[eid].velocity
                    vehicle.speed = vx * math.sin(vehicle.pose.yaw) + vz * math.cos(vehicle.pose.yaw)
            return results
        self._last_drive_parallel = False
        return {v.entity_id: self._drive(v, dt, now) for v in vehicles}

    def _step_hydropneumatic(self, vehicle, dt):
        """Auto-hydropneumatic hull pitch & smooth mouse-follow hull traverse for Swedish TDs."""
        limits = getattr(vehicle.definition, 'hydropneumatic_pitch', (0.0, 0.0))
        if not limits or (limits[0] == 0.0 and limits[1] == 0.0):
            return
        p = vehicle.pose
        if self.world is not None and vehicle.entity_id in self.world.poses:
            base_pitch = self.world.poses[vehicle.entity_id].pitch
        else:
            # In unit tests without a physics world, caller may either reset pose.pitch
            # each tick or leave the previous hydro-adjusted pitch in place.
            base_pitch = p.pitch - vehicle.hydro_pitch if abs(p.pitch) > 1e-6 and abs(p.pitch - vehicle.hydro_pitch) < 1e-5 else p.pitch
        airborne = (self.world is not None and vehicle.entity_id in self.world.motion
                    and not self.world.motion[vehicle.entity_id].grounded)
        active = bool(vehicle.alive and not airborne and abs(vehicle.speed) <= 6.0)
        vehicle.hydro_active = active

        yaw_lo, yaw_hi = vehicle.gun.yaw_limits
        fixed_mount = (abs(yaw_lo) < 0.02 and abs(yaw_hi) < 0.02)

        desired_pitch = 0.0
        yaw_err = 0.0
        if active:
            if vehicle.gun.point is not None:
                px, py, pz = vehicle.gun.point
                if not vehicle.gun.local:
                    px -= p.position[0]
                    py -= p.position[1]
                    pz -= p.position[2]
                lx, ly, lz = matrix(p.yaw, base_pitch, p.roll).T @ (px, py, pz)
                lx -= vehicle.gun.TURRET[0]
                ly -= vehicle.gun.TURRET[1]
                lz -= vehicle.gun.TURRET[2]
                horiz = math.hypot(lx, lz)
                if horiz > 0.2:
                    yaw_err = math.atan2(lx, lz)
                    fwd = max(0.2, horiz - vehicle.gun.GUN[2])
                    raw_pitch = math.atan2(vehicle.gun.GUN[1] - ly, fwd)
                    # Full pitch within ±35 deg forward cone; taper smoothly when looking sideways/back.
                    ay = abs(yaw_err)
                    align = 1.0 if ay <= 0.61 else max(0.0, 1.0 - (ay - 0.61) / 0.96)
                    desired_pitch = max(limits[0], min(limits[1], raw_pitch * align))
            elif fixed_mount:
                # Right-click free-look sends set_angles (clearing gun.point): freeze current hull aim.
                desired_pitch = vehicle.hydro_pitch
            else:
                desired_pitch = max(limits[0], min(limits[1], vehicle.gun.pitch))

        new_yaw = p.yaw
        manual_drive = bool(vehicle.flags & 15)
        tracks_ok = not any(t.broken for t in vehicle.tracks.values())
        if active and fixed_mount and not manual_drive and tracks_ok and abs(yaw_err) > 0.001:
            base_rot = (self.world.assets_for(vehicle.entity_id).rotation_speed
                        if self.world is not None else vehicle.definition.drive.rotation)
            yaw_rate = min(base_rot, math.radians(68.0)) * vehicle.effective_hull_rotation_factor
            max_yaw_step = yaw_rate * dt
            # Smooth exponential damping as the hull approaches the aim azimuth
            smooth_yaw = yaw_err * min(1.0, 9.0 * dt)
            step_yaw = max(-max_yaw_step, min(max_yaw_step, smooth_yaw))
            new_yaw = wrap(p.yaw + step_yaw)
            if self.world is not None and vehicle.entity_id in self.world.poses:
                wp = self.world.poses[vehicle.entity_id]
                new_ground = Pose(wp.position, new_yaw, wp.pitch, wp.roll)
                self.world.poses[vehicle.entity_id] = new_ground
                unified = getattr(self.world, '_unified_physics', None)
                if unified is not None:
                    motion = self.world.motion.get(vehicle.entity_id)
                    vel = motion.velocity if motion is not None else (0.0, 0.0, 0.0)
                    unified.relocate(vehicle.entity_id, new_ground, velocity=vel, grounded=True)

        max_pitch_step = math.radians(34.0) * dt
        delta = desired_pitch - vehicle.hydro_pitch
        if abs(delta) <= 0.0005:
            vehicle.hydro_pitch = desired_pitch
        else:
            # Downward aim in sniper view is bounded by client pitchLimits (+0.8 deg),
            # so use a higher gain when depressing (delta > 0) so depression feels as snappy as elevation.
            gain = 22.0 if delta > 0.0 else 8.5
            smooth_delta = delta * min(1.0, gain * dt) if fixed_mount else delta
            if abs(smooth_delta) < 0.0005:
                smooth_delta = math.copysign(min(abs(delta), 0.0005), delta)
            vehicle.hydro_pitch += max(-max_pitch_step, min(max_pitch_step, smooth_delta))
        vehicle.pose = Pose(p.position, new_yaw, base_pitch + vehicle.hydro_pitch, p.roll)
        if self.world is not None:
            if not hasattr(self.world, 'hydro_pitches'):
                self.world.hydro_pitches = {}
            self.world.hydro_pitches[vehicle.entity_id] = vehicle.hydro_pitch

        # Notify client HUD (TFS1HDRO): bit0=present, bit1=active, bits8..15=signed pitch_deg (+up/-down), bits16..23=max_deg
        pitch_deg = int(round(-math.degrees(vehicle.hydro_pitch)))
        max_deg = int(round(math.degrees(max(abs(limits[0]), abs(limits[1])))))
        code = 1 | (2 if active else 0) | ((pitch_deg & 0xFF) << 8) | ((max_deg & 0xFF) << 16)
        if code != vehicle.hydro_hud_code:
            vehicle.hydro_hud_code = code
            self.emit('hydro_hud', vehicle.entity_id, code=code)

    def _aim(self, vehicle, dt, previous_yaw=None):
        if vehicle.autoaim_target:
            target = self.vehicles.get(vehicle.autoaim_target)
            if (target is None or not target.alive or mad_games.concealed(target, vehicle.team) or
                    self.proving_ground and not self.proving_ground.can_hit(vehicle, target) or
                    target.account_id is not None and not self.players[target.account_id].attached):
                lost = vehicle.autoaim_target
                vehicle.autoaim_target,vehicle.autoaim_offset = 0,None
                vehicle.gun.set_angles(vehicle.gun.yaw,vehicle.gun.pitch)
                self.emit('autoaim_lost',vehicle.entity_id,lost)
            else:
                p = target.pose
                offset = matrix(p.yaw,p.pitch,p.roll) @ vehicle.autoaim_offset
                vehicle.gun.set_point(tuple(a+b for a,b in zip(p.position,offset)),False)
        pose = vehicle.pose
        # Actual hull turn of this fixed step, after collisions, bounded by
        # the vehicle's own traverse so impulses cannot spin the turret.
        omega = 0.
        if (previous_yaw is not None and dt > 0
                and not (self.world is not None and vehicle.entity_id in
                         getattr(self.world, 'dynamic_bodies', ()))):
            cap = (self.world.assets_for(vehicle.entity_id).rotation_speed if self.world
                   else math.radians(35))*vehicle.effective_hull_rotation_factor  # same bound as _drive
            omega = max(-cap,min(cap,wrap(pose.yaw-previous_yaw)/dt))
        vehicle.gun.tick(dt,pose.position,pose.yaw,pose.pitch,pose.roll,omega)
        hydro_limits = getattr(vehicle.definition, 'hydropneumatic_pitch', (0.0, 0.0))
        yaw_lo, yaw_hi = vehicle.gun.yaw_limits
        if (hydro_limits and (hydro_limits[0] != 0.0 or hydro_limits[1] != 0.0)
                and abs(yaw_lo) < 0.02 and abs(yaw_hi) < 0.02):
            # Fixed hull-mounted gun: keep reticle locked to hull pitch & yaw so aim syncs with suspension.
            vehicle.gun.yaw = 0.0
            vehicle.gun.pitch = 0.0
        if self.world:
            self.world.set_turret(vehicle.gun.yaw,vehicle.entity_id,vehicle.gun.pitch)

    def _spawn_mode_rules(self, vehicle, *, now):
        for rules in self.mode_rules:
            rules.on_spawn(self, vehicle, now=now)

    def _step_mode_rules(self, dt, now):
        for rules in self.mode_rules:
            rules.on_step(self, dt, now)

    def _damage_mode_rules(self, target, amount, source, now, *, shell_hit=True):
        for rules in self.mode_rules:
            rules.on_damage(self, target, amount, source, now, shell_hit=shell_hit)

    def step(self, now, *, deadline=None, budget=None):
        if getattr(self, '_input_only', False):
            return
        if not math.isfinite(now):
            raise ValueError('Invalid simulation time')
        if now < self.last_tick or self.closed or self.retiring or self.building:
            return
        if deadline is not None and (isinstance(deadline, bool) or
                not isinstance(deadline, (int, float)) or not math.isfinite(deadline)):
            raise ValueError('Invalid simulation work deadline')
        if budget is not None and (isinstance(budget, bool) or
                not isinstance(budget, (int, float)) or not math.isfinite(budget) or budget < 0):
            raise ValueError('Invalid simulation work budget')
        work_budget = None
        if budget is not None:
            work_budget = budget
        elif deadline is not None:
            work_budget = max(0., deadline - time.monotonic())
        if self.step_budget is not None:
            work_budget = self.step_budget if work_budget is None else min(work_budget, self.step_budget)
        perf_deadline = None if work_budget is None else time.perf_counter() + work_budget
        elapsed = now-self.last_tick
        self.last_tick = now
        if not self.started:
            self.simulation_time = now
            if any(p.attached for p in self.players.values()) or (self.sense_match or self.sense_lobby) and not self.players:
                self._start_if_ready(now)
            return
        # Bound work after a stalled event loop. Excess wall time is reported,
        # never integrated as one large physics jump. Battle clocks use sim time.
        elapsed_bounded = min(elapsed,self.MAX_CATCHUP)
        self.dropped_time += elapsed-elapsed_bounded
        self.accumulator += elapsed_bounded
        steps_done = 0
        while self.accumulator + 1e-9 >= self.STEP:
            # A fixed step and its motion sample are atomic. Never start another
            # step after the local perf_counter budget, but always allow at least
            # one step so coarse OS clocks (e.g. 15.6 ms GetTickCount64 on Windows
            # Python 3.12) or IPC jitter cannot starve the simulation to 0 steps.
            if steps_done and perf_deadline is not None and time.perf_counter() >= perf_deadline:
                break
            self.accumulator = max(0.,self.accumulator-self.STEP)
            self.step_count += 1
            steps_done += 1
            self.simulation_time = self.started+self.step_count*self.STEP
            self._fixed_step(self.simulation_time)
            if self.time_stop is not None and not self.finished_at:
                # Return effects belong to the completed boundary. A rigid
                # hull launched here first moves in the next physics step.
                self.time_stop.tick(self.simulation_time)
            self._record_motion_frame(self.simulation_time)
        if perf_deadline is not None and self.accumulator > self.MAX_CATCHUP:
            # Deferred work must not grow without bound during an overload.
            # Report only wall time that will never be integrated; retaining
            # the rest preserves the next fixed-step sequence and sim clock.
            self.dropped_time += self.accumulator-self.MAX_CATCHUP
            self.accumulator = self.MAX_CATCHUP

    def shot_dispersion(self, vehicle, now):
        shot_age = None if vehicle.last_shot_at is None else now - vehicle.last_shot_at
        gun_state = self.guns.get(vehicle.entity_id)
        barrel = vehicle.autocannon
        if (barrel and getattr(vehicle.definition, 'name', '') == _A10
                and self.shell_for(vehicle).tag != _AVENGER):
            barrel = None
        return dispersion_tangent(getattr(vehicle.definition, 'aiming', None), shot_age=shot_age,
                                  factor=vehicle.effective_dispersion_factor * (barrel.dispersion if barrel else 1.),
                                  aim_factor=vehicle.effective_aiming_time_factor,
                                  movement_factor=vehicle.gun.movement_dispersion,
                                  gun_damaged=gun_state is not None and gun_state.damaged)

    def aim_marker(self, vehicle, now):
        origin, direction = self.shot_ray(vehicle)
        dispersion = self.shot_dispersion(vehicle, now)
        if not dispersion:
            return origin, direction, 0.
        shell = self.shell_for(vehicle)
        speed = shell.speed if shell is not None else 0.
        if (self.sense_match or self._is_boss(vehicle)) and any(
                s and s.spec is big_boss.MEGASHOT and s.state_at(now).state == READY
                for s in vehicle.consumables):
            speed = big_boss.MEGASHOT_SPEED
        return origin, tuple(axis * speed for axis in direction), dispersion

    def _record_motion_frame(self, now):
        """Capture the first complete simulation state for each 30 Hz label."""
        tick = game_tick(now,self.epoch)
        if self.motion_frame is not None and self.motion_frame.tick == tick:
            return
        timeline = getattr(self, 'time_stop', None)
        phased = timeline.entity if timeline is not None else None
        samples = {}
        for vehicle in self.vehicles.values():
            marker = None
            player = self.players.get(vehicle.account_id)
            if vehicle.alive and vehicle.entity_id != phased and player is not None and player.attached:
                marker = self.aim_marker(vehicle, now)
            samples[vehicle.entity_id] = MotionSample(vehicle.pose,vehicle.gun.packed(),
                vehicle.gun.yaw,marker,vehicle.engine_mode if vehicle.alive else (0,0),
                aim_time_remaining(getattr(vehicle.definition, 'aiming', None),
                    shot_age=None if vehicle.last_shot_at is None else now-vehicle.last_shot_at,
                    aim_factor=vehicle.effective_aiming_time_factor,
                    movement_factor=vehicle.gun.movement_dispersion) if vehicle.alive else 0.)
        self.motion_frame = MotionFrame(tick,now,self.step_count,samples)

    def _fixed_step(self, now):
        dt = self.STEP
        for parent, turret in tuple(self.ram_turrets.items()):
            if (now >= turret.launched_at + mad_games.RAM_TURRET_LIFETIME
                    or self.vehicles[parent].alive):
                self._retire_ram_turret(parent)
        phased = self.time_stop.entity if getattr(self, 'time_stop', None) is not None else None
        self._advance_supremacy(now)
        self._step_mode_rules(dt, now)
        if (self.mad_games_mode or self.sense_match) and not self.finished_at and self.step_count % 6 == 0:
            self._update_mad_games(now)
        for vehicle in self.vehicles.values():
            if vehicle.entity_id == phased:
                continue
            if not self.finished_at and vehicle.alive:
                # A state expiry can lie inside this projectile frame. Delay
                # its public property16 event until every earlier contact has
                # been resolved; segment-local snapshots below still select
                # the exact configuration for each flight interval.
                self._consumables(vehicle, now, sync_movable=False)
            if vehicle.reload_at and now>=vehicle.reload_at and vehicle.pump_times and not vehicle.burst_pending:
                # Intershot end; _consumables already started the refill at it.
                vehicle.reload_at = 0.
                if vehicle.clip and vehicle.alive and not self.finished_at:
                    self.emit('reload',vehicle.entity_id,delay=0.,total=vehicle.reload_total)
                self._emit_pump(vehicle,now)
            elif vehicle.reload_at and now + 1e-9 >= vehicle.reload_at and not vehicle.burst_pending:
                if (vehicle.clip and vehicle.reload_kind == 'interval'
                        and getattr(vehicle.definition, 'name', '') == _A10
                        and self.shell_for(vehicle).tag == _AVENGER):
                    # Only the full belt reload should cause an Avatar 12
                    # transition. The HUD count was sent with the shot.
                    vehicle.reload_at = 0.
                    continue
                controller = self.training_bots.get(vehicle.entity_id)
                if not vehicle.clip and controller is not None and vehicle.alive:
                    self._training_bot_reload(vehicle, controller, now)
                switched = finish_magazine_reload(vehicle)
                if switched:
                    self._report_shell_switch(vehicle, switched)
                if vehicle.clip_size > 1:
                    vehicle.reload_kind = 'interval' if vehicle.clip > 1 else 'reload'
                    vehicle.reload_total = self._magazine_duration(vehicle, vehicle.reload_kind)
                self.emit('ammo',vehicle.entity_id)
                self.emit('reload',vehicle.entity_id,delay=0.,total=vehicle.reload_total)
        if self.practice and not self.finished_at:
            self._advance_practice(now)
        if (not self.practice_clock_repeats and not self.endless and not self.finished_at
                and not self.solo_victory_team
                and now-self.started>=self.battle_seconds):
            reason = 'timeout'
            if self.uprising and self.uprising.gravitizing:
                # The last op 21 can include lives cleared at match end.
                # Compare the live scoreboard before removing pending spawns.
                first, second = (self.uprising_team_lives(team) for team in TEAMS)
                winner = 1 if first > second else 2 if second > first else 0
                if winner:
                    reason = 'gravitizing_lives'
            elif self.football_rules is not None:
                s1, s2 = self.football_rules.score
                winner = 1 if s1 > s2 else 2 if s2 > s1 else 0
                reason = 'football_timeout'
            elif self.supremacy is not None:
                winner, reason = self.supremacy.timeout_winner(), 'supremacy_timeout'
            else:
                winner = self.big_boss.leading_team() if self.big_boss is not None else 0
            self.finish(winner, reason, now)
        if not self.finished_at:
            if self.uprising is not None:
                self._advance_uprising_income(now)
            self._advance_respawns(now)
            self._refresh_boss_picker(now)
            if self.boss_effects is not None:
                self._advance_boss_roles(now)
            if self.boss_effects is not None and self.boss_effects.traps:
                remaining = [trap for trap in self.boss_effects.traps if now < trap.expires_at]
                if len(remaining) != len(self.boss_effects.traps):
                    self.boss_effects.traps[:] = remaining
                    self.emit('gravitrap_expired', traps=tuple(remaining))
            before = body_states(self.vehicles)
            drive_results = {}
            if getattr(self, 'football_rules', None) is not None:
                bot_targets = self.football_rules.step_bots(self, now)
            else:
                bot_targets = self.bot_director.step(now) if self.bot_director is not None else {}
            if (self.world is not None and
                    getattr(self.world, 'experimental_ground_impacts', False)):
                self.world.begin_ground_step()
            has_aircraft = any(getattr(v.definition, 'flight_kind', '') for v in self.vehicles.values())
            flying, piloted = self._sandbox_frame(now, dt) if (self.sandbox_enabled or has_aircraft) else ((), ())
            self._step_double_barrel_salvo(now)
            loop_entity = None
            if self.proving_ground:
                loop_entity = self._advance_proving_loop(now, dt, flying)
                for entity, route in self.proving_ground.routes.items():
                    vehicle = self.vehicles[entity]
                    if vehicle.alive:
                        vehicle.flags = route.flags(vehicle, now)
                        vehicle.last_input = now
            driving = []
            for vehicle in self.vehicles.values():
                if (vehicle.account_id is not None and vehicle.alive
                        and self._player_attached(vehicle) and voidbreaker.is_voidbreaker(vehicle)):
                    self._emit_aps_hud(vehicle, now)
                if has_aircraft and getattr(vehicle.definition, 'flight_kind', '') == 'helicopter':
                    self._emit_rotor_state(vehicle, now)
                elif has_aircraft and getattr(vehicle.definition, 'flight_kind', '') == 'jet':
                    self._emit_jet_state(vehicle, now)
                if (vehicle.entity_id in flying or vehicle.entity_id == loop_entity
                        or vehicle.entity_id in self.observer_entities):
                    continue
                attached = self._player_attached(vehicle)
                airborne = self.world is not None and not self.world.motion[vehicle.entity_id].grounded
                skidding = (self.world is not None and
                    getattr(self.world, 'experimental_ground_impacts', False) and
                    self.world.ground_motion[vehicle.entity_id].active)
                self._observe_landing(vehicle, now)
                coasting = not vehicle.alive and abs(vehicle.speed) > .001
                if attached or airborne or skidding or coasting or vehicle.entity_id in self._landing_skids:
                    # An abandoned hull must finish falling, too.
                    driving.append(vehicle)
            drive_results = self._drive_vehicles(driving,dt,now,piloted=piloted)
            if self.world is not None and getattr(self.world, '_unified_physics', None) is not None:
                if self.boss_effects is not None and self.boss_effects.blast_landings:
                    self._recover_blast_landings()
                for entity, recovery_start, recovery_end in self.world.dynamic_recoveries:
                    self._landing_airborne_since.pop(entity, None)
                    self._landing_skids.pop(entity, None)
                    recovered_pose = self.world.poses[entity]
                    self.emit('auto_recovered', entity, from_position=recovery_start,
                              position=recovery_end, yaw=recovered_pose.yaw,
                              pitch=recovered_pose.pitch, roll=recovered_pose.roll, at=now)
                self.world.dynamic_recoveries.clear()
                for entity, reset_pose in self.world.dynamic_orientation_resets:
                    self.emit('orientation_rebased', entity, position=reset_pose.position,
                              yaw=reset_pose.yaw, pitch=reset_pose.pitch, roll=reset_pose.roll, at=now)
                self.world.dynamic_orientation_resets.clear()
            elif (self.world is not None
                    and (getattr(self.world, 'dynamic_bodies', ())
                         or getattr(self.world, 'pending_dynamics', ()))):
                # Experimental airborne bodies are deliberately integrated
                # once only after every vehicle has queued this fixed step.
                # Moving this into `_drive` would advance the first airborne
                # tank again for each later participant in the same arena.
                was_airborne = {entity:not state.grounded
                                for entity,state in self.world.motion.items()}
                if piloted:
                    self.world.dynamic_commit(dt, piloted=piloted)
                else:
                    self.world.dynamic_commit(dt)
                if self.boss_effects is not None and self.boss_effects.blast_landings:
                    self._recover_blast_landings()
                for entity, recovery_start, recovery_end in self.world.dynamic_recoveries:
                    # A recovery placement is not a touchdown to skid from.
                    self._landing_airborne_since.pop(entity,None)
                    self._landing_skids.pop(entity,None)
                    recovered_pose = self.world.poses[entity]
                    self.emit('auto_recovered',entity,from_position=recovery_start,
                              position=recovery_end,yaw=recovered_pose.yaw,
                              pitch=recovered_pose.pitch,roll=recovered_pose.roll,at=now)
                self.world.dynamic_recoveries.clear()
                orientation_resets = getattr(self.world, 'dynamic_orientation_resets', ())
                for entity, reset_pose in orientation_resets:
                    # A coordinate-branch change preserves physical rotation;
                    # the client must not interpolate its numerical full turn.
                    self.emit('orientation_rebased',entity,position=reset_pose.position,
                              yaw=reset_pose.yaw,pitch=reset_pose.pitch,roll=reset_pose.roll,at=now)
                if orientation_resets:
                    orientation_resets.clear()
                for entity, vehicle in self.vehicles.items():
                    state = self.world.motion[entity]
                    if not was_airborne.get(entity, False) and state.grounded:
                        continue
                    vehicle.pose = self.world.poses[entity]
                    vx, _, vz = state.velocity
                    vehicle.speed = (vx*math.sin(vehicle.pose.yaw)
                                     + vz*math.cos(vehicle.pose.yaw))
                    self._observe_landing(vehicle, now)
                    if was_airborne.get(entity, False) and state.grounded:
                        self.emit('landed', entity, position=vehicle.pose.position,
                                  velocity=state.velocity, at=now)
            if self.world is not None:
                for impact in getattr(self.world, 'air_ram_impacts', {}).values():
                    self._ground_impact(impact, now)
                # Swept short hops can land without ever creating a Bullet
                # body, and must deliver their module contacts as well.
                impacts = getattr(self.world,'fall_impacts',[])
                self._fall_impacts(impacts,now)
                impacts.clear()
                track_impacts = getattr(self.world,'track_impacts',[])
                self._track_fall_impacts(track_impacts,now)
                track_impacts.clear()
                self._finish_jump_landings(phased)
            for vehicle in self.vehicles.values():
                self._step_hydropneumatic(vehicle, dt)
            if (self.world is not None and
                    getattr(self.world, 'experimental_ground_impacts', False)):
                ground_states = {}
                for entity, motion in self.world.ground_motion.items():
                    ground_states[entity] = (
                        motion.velocity if motion.active and motion.velocity is not None
                        else (0.,0.),
                        motion.yaw_rate if motion.active else 0.)
                updates = self.world.resolve_ground_impacts(ground_states)
                for entity, (velocity,yaw_rate) in updates.items():
                    motion = self.world.ground_motion[entity]
                    motion.velocity = velocity
                    motion.yaw_rate = yaw_rate-self.world.ground_track_rates.get(entity,0.)
                    motion.active = (math.hypot(*velocity) > .03 or
                                     abs(motion.yaw_rate) > .01)
                    if not motion.active:
                        motion.velocity = (0.,0.)
                        motion.yaw_rate = 0.
                    yaw = self.world.poses[entity].yaw
                    vehicle = self.vehicles[entity]
                    # Pair impulses own the latest momentum, including an
                    # exact stop below GroundMotion's active threshold. A
                    # landing cache must never undo that loss next tick.
                    self._observe_landing(vehicle, now)
                    landing = self._landing_skids.get(entity)
                    if landing is not None:
                        landing.velocity = motion.velocity
                    vehicle.speed = velocity[0]*math.sin(yaw)+velocity[1]*math.cos(yaw)
                for impact in self.world.last_ground_impacts:
                    self._ground_impact(impact, now)
            if self.drive_trace:
                for vehicle in self.vehicles.values():
                    if vehicle.account_id is None or not self.players[vehicle.account_id].attached:
                        continue
                    motion = self.world.motion[vehicle.entity_id] if self.world else None
                    self.emit('drive_trace', vehicle.entity_id, at=now,
                              step_count=self.step_count, speed=vehicle.speed,
                              flags=vehicle.flags, position=vehicle.pose.position,
                              yaw=vehicle.pose.yaw, roll=vehicle.pose.roll,
                              pitch=vehicle.pose.pitch,
                              vehicle=f'{vehicle.definition.nation}/{vehicle.definition.name}',
                              grounded=(motion.grounded if motion is not None else True),
                              motion_velocity=(motion.velocity if motion is not None else None),
                              contact=(self.world.last_contact if self.world else None),
                              drive_reject_reason=(self.world.last_reject_reason
                                                   if self.world else None),
                              dynamic_body_active=(vehicle.entity_id in self.world.dynamic_bodies
                                                   if self.world else False),
                              dynamic_contacts=(self.world.dynamic_contact_trace.get(
                                  vehicle.entity_id, ()) if self.world else ()),
                              drive_moved=drive_results.get(vehicle.entity_id),
                              step_distance=(math.dist(before[vehicle.entity_id].pose.position,
                                                       vehicle.pose.position)
                                             if vehicle.entity_id in drive_results else None),
                              **self._drive_observability(vehicle, now))
            for player in self.players.values():
                if player.attached and player.vehicle_id != phased:
                    self._aim(self.vehicles[player.vehicle_id],dt,before[player.vehicle_id].pose.yaw)
            for eid, target in bot_targets.items():
                bot = self.vehicles[eid]
                # A patrol look has no visible fire target, but still needs
                # the same physical gun slew and published joint angles.
                if bot.alive and (target is not None or self.training_bots[eid].travel_look_active):
                    self._aim(bot,dt,before[eid].pose.yaw)
            for bot, gunner, target in self._practice_gunner_pairs():
                bot.gun.set_point(gunner.aim_point(target.entity_id, target.pose.position, now), False)
                self._aim(bot, dt, before[bot.entity_id].pose.yaw)
            if self._recon_point_probe is not None:
                self._recon_point_probe_update(now)
            if self._recon_client_aims:
                self._recon_client_aim_update()
            if self.hell_effects is not None:
                self._advance_uprising_targeted(now, before)
            after = body_states(self.vehicles)
            if self.recon is not None:
                for vehicle in self.vehicles.values():
                    self._update_recon_camouflage(vehicle, now)
            for entity,vehicle in self.vehicles.items():
                previous, current = before[entity].pose, after[entity].pose
                distance = math.dist(previous.position, current.position)
                vehicle.distance += distance
                if vehicle.alive and entity != phased:
                    vehicle.gun.update_dispersion(getattr(vehicle.definition, 'aiming', None),
                                                  previous, current, before[entity].turret, dt,
                                                  vehicle.effective_aiming_time_factor,
                                                  previous_pitch=before[entity].pitch,
                                                  shot_age=None if vehicle.last_shot_at is None else now-vehicle.last_shot_at)
                if self.team_spotting and vehicle.alive and entity != phased:
                    vehicle.spotting_moving = (
                        distance >= self.RECON_CAMOUFLAGE_STILL_SPEED * dt or
                        abs(wrap(current.yaw - previous.yaw)) >= self.RECON_CAMOUFLAGE_STILL_YAW_RATE * dt)
                    if vehicle.spotting_moving:
                        vehicle.spotting_last_motion_at = now
            contacts = []
            frame_start = now-dt
            armor_segments = self._armor_state_segments(frame_start, now) if self.projectiles else ()
            armor_frames = {}
            armor_sweeps = {}
            share_sweeps = len(self.projectiles) > 1 and not self.proving_ground
            for shot,projectile in list(self.projectiles.items()):
                impact = None
                guided = projectile.shell.missile is not None
                target = self._missile_target(projectile) if guided else None
                for left,right in armor_segments:
                    segment_start = frame_start+dt*left
                    segment_end = frame_start+dt*right
                    # The live vehicle may already contain the endpoint state:
                    # snapshots below are reconstructed at this interval's
                    # midpoint so an expiry never reaches backward in time.
                    midpoint = (segment_start+segment_end)/2
                    # No impact side effects are committed until every shell
                    # has advanced. These immutable observations belong to the
                    # segment, including an exact armor-controller expiry.
                    key = (left,right)
                    if key not in armor_frames:
                        armor_frames[key] = (
                            self._armor_frame_states(before,after,left,midpoint),
                            self._armor_frame_states(before,after,right,midpoint))
                    segment_before,segment_after = armor_frames[key]
                    if self.proving_ground:
                        shooter = self.vehicles[projectile.shooter]
                        allowed = [eid for eid in segment_before if eid == shooter.entity_id
                                   or self.proving_ground.can_hit(shooter, self.vehicles[eid], shot)]
                        segment_before = {eid: segment_before[eid] for eid in allowed}
                        segment_after = {eid: segment_after[eid] for eid in allowed}
                    if share_sweeps and key not in armor_sweeps:
                        armor_sweeps[key] = SweepCache(segment_before,segment_after)
                    start, start_time = projectile.position, projectile.time
                    impact = advance(projectile,self.world,segment_before,segment_after,
                                     segment_end-segment_start,self.rng,sweep_cache=armor_sweeps.get(key),
                                     missile_target=target,
                                     segment_limit=self.proving_ground.shot_limit if self.proving_ground else None)
                    if impact is None and guided:
                        impact = self._airburst(projectile, start, start_time, segment_before, segment_after)
                    if impact:
                        break
                contacts.extend((event.at,event.shot,0,event) for event in projectile.drain_track_contacts())
                if self.recon is not None:
                    contacts.extend((event.at,event.shot,0,event) for event in projectile.drain_recon_contacts())
                if impact:
                    contacts.append((impact.at,impact.shot,1,impact))
                    del self.projectiles[shot]
                elif guided and self.step_count % self.MISSILE_UPDATE_STEPS == 0:
                    self.emit('missile_move',projectile.shooter,shot=shot,origin=projectile.position,
                              velocity=projectile.velocity,effect_index=projectile.shell.effect_index,at=now)
            # All shells from this interval resolve before selecting a winner.
            # A shooter killed in this step still owns its already-fired shell.
            for _,_,_,impact in sorted(contacts,key=lambda event:event[:3]):
                if isinstance(impact,ReconContact):
                    self._recon_impact(impact.shot, self.vehicles.get(impact.shooter),
                                       self.vehicles.get(impact.target), impact.at)
                    continue
                if isinstance(impact,TrackContact):
                    self._track_contact(impact,now)
                    continue
                target = self.vehicles.get(impact.target)
                if target is not None and target.alive:
                    # LOCAL deterministic tie: due fire ticks precede an
                    # impact at the same timestamp, including its module hit.
                    self._advance_fire(target, max(self.module_clock, min(now, impact.at)))
                states = None
                if impact.shell and impact.shell.kind=='HIGH_EXPLOSIVE':
                    fraction = max(0.,min(1.,(impact.at-(now-dt))/dt))
                    states = self._armor_frame_states(before, after, fraction, impact.at)
                detonate_ammo_rack = False
                shield = self.boss_effects.active_shield(target.entity_id, impact.at) if self.boss_effects and target else None
                if (shield is None
                        and self._internal_candidate(impact)):
                    fraction = max(0.,min(1.,(impact.at-(now-dt))/dt))
                    detonate_ammo_rack = self._internal_contact(
                        impact,self._armor_frame_state(self.vehicles[impact.target],before[impact.target],
                                                       after[impact.target],fraction,impact.at),now)
                self._impact(impact,states,detonate_ammo_rack=detonate_ammo_rack,
                             fire_at=max(self.module_clock, min(now, impact.at)))
                if target is not None:
                    self._start_pending_fire(target)
            if self.hell_effects is not None and self.hell_effects.protected_shots:
                self.hell_effects.protected_shots = {
                    key for key in self.hell_effects.protected_shots if key[0] in self.projectiles}
            if self.recon is not None:
                # Contacts for a shell may span frames; retain only shots still
                # in flight and discard expired markers on simulation time.
                for shot in tuple(self._recon_contacts):
                    if shot not in self.projectiles:
                        del self._recon_contacts[shot]
                self.recon.expire(now)
            for vehicle in self.vehicles.values():
                if vehicle.entity_id == phased:
                    continue
                if vehicle.alive:
                    self._advance_fire(vehicle, now)
                if vehicle.alive:
                    self._advance_tracks(vehicle,now)
                self._sync_movable_armor(vehicle, now)
            self._update_drowning(now, phased)
            self._update_hazard_warnings(now, phased)
            self.module_clock = now
            if self.hell_effects is not None and self.step_count % uprising.REWIND_SAMPLE_STEPS == 0:
                self._record_uprising_rewinds(now)
            if self.team_spotting and not self.mad_games_mode and self.world is not None:
                spacing = uprising.SPOTTING_SAMPLE_STEPS if self.uprising is not None else 6
                if self.step_count % spacing == 0:
                    self._update_team_spotting(now)
            teams = {v.team for v in self.vehicles.values()
                     if v.entity_id not in self.practice_slots and (v.alive or self.uprising is not None and (
                         v.entity_id in self.respawn_at or v.account_id in self.hangar_players
                         and self.uprising.remaining(v.entity_id) > 0)) and
                     (v.account_id is None or self.players[v.account_id].attached)}
            # An accepted burst is one trigger, not independent future input.
            # Let its already committed partner leave the barrel before the
            # elimination result clears reload state.  Direct leave/timeout
            # still finishes immediately and explicitly cancels the burst.
            if self.proving_ground:
                self.proving_ground.finish_frame(self.projectiles)
            pending_burst = any(v.entity_id not in self.practice_slots
                                and v.entity_id != phased and v.alive and v.burst_pending and
                                (v.account_id is None or self.players[v.account_id].attached)
                                for v in self.vehicles.values())
            if (self.solo and not self.practice and not self.training_bots and teams == {1}
                    and self._combat_can_finish()
                    and self.base_capture is None and self.supremacy is None):
                self.solo_victory_team = 1
            if (not self.practice and not self.solo_victory_team and len(teams)<=1
                    and not pending_burst and self._combat_can_finish()):
                winner = next(iter(teams),0)
                # Abandoned live hulls remain collidable, but cannot keep a
                # defeated team in the match. Do not invent a kill for leaving.
                departed = next((p for p in self.players.values() if not p.attached
                    and p.team!=winner and self.vehicles[p.vehicle_id].alive),None)
                self.finish(winner,departed.departure_reason if departed else 'elimination',now)
            if not self.finished_at:
                if self.boss_aura_at:
                    for eid, due in tuple(self.boss_aura_at.items()):
                        if now >= due:
                            self.boss_aura_at.pop(eid, None)
                            v = self.vehicles.get(eid)
                            if v is not None and v.alive:
                                self._publish_state_modifiers(v, reapply_boss_aura=True)
                for vehicle in self.vehicles.values():
                    if vehicle.autocannon is not None and vehicle.entity_id != phased:
                        self._step_autocannon(vehicle, now, dt)
            # Fire after projectile integration. A newly spawned shell must not
            # be advanced over the already completed fixed-step interval.
            for eid, target in bot_targets.items():
                bot = self.vehicles[eid]
                if (not self.finished_at and self.big_boss is not None and bot.alive and target is not None
                        and target.alive and math.dist(bot.pose.position, target.pose.position) < 26.):
                    if self._is_boss(bot):
                        self._boss_blast(bot)
                    elif eid in self.big_boss.roles:
                        state = next(slot for slot in bot.consumables
                                     if slot and slot.spec in big_boss.ACTIVE_SPECS)
                        role = self.big_boss.roles[eid]
                        if now >= state.ready_at and (role != big_boss.BOMBER
                                                      or self.aim_hit(bot)[0] == target.entity_id):
                            self._activate_boss_role_ability(bot, state, now)
                decision_due = (
                    self.bot_director is not None
                    and self.step_count % self.bot_director.decision_ticks == self.bot_director.phases[eid]
                )
                if decision_due and bot.alive and not self.finished_at:
                    self._training_bot_consumables(bot, target, now)
                if self.sense_abilities and bot.alive and not self.finished_at:
                    if eid == getattr(self.time_stop, 'entity', None):
                        continue
                    if (target is not None and not mad_games.concealed(target, bot.team)
                            and self.training_bots[eid].reacted_to_reveal(target, now)
                            and decision_due):
                        self.sense_abilities.think(self, bot, target, now)
                    if eid == getattr(self.time_stop, 'entity', None):
                        continue
                self._training_bot_fire(bot,target,now,self.training_bots[eid])
            for bot, gunner, target in self._practice_gunner_pairs():
                self._training_bot_fire(bot, target, now, gunner)
        elif self.world is not None:
            # Let a wreck settle during the final battle countdown as well.
            wrecks = [vehicle for vehicle in self.vehicles.values()
                      if not vehicle.alive and abs(vehicle.speed) > .001
                      and self.world.motion[vehicle.entity_id].grounded]
            if wrecks:
                self.world.begin_ground_step()
                for vehicle in wrecks:
                    self._drive(vehicle, dt, now)
        for vehicle in self.vehicles.values():
            if vehicle.entity_id == phased or not vehicle.burst_pending:
                continue
            attached = vehicle.account_id is None or self.players[vehicle.account_id].attached
            if self.finished_at or not vehicle.alive or not attached:
                self._cancel_burst(vehicle)
            elif now>=vehicle.reload_at:
                self._fire_burst_next(vehicle,now)
        if self.big_boss is not None and 0 in self.big_boss.tickets and not self.finished_at:
            self.finish(self.big_boss.leading_team(), 'boss_score', now)
        self._advance_base_capture(now)
        if self.world:
            for obj,yaw,angle in self.world.destruction_events:
                if obj.client_registered:
                    self.destructions[obj.key] = (yaw,angle)
                    self.emit('destruction',key=obj.key,yaw=yaw,angle=angle)
            self.world.destruction_events.clear()


class ArenaManager:
    def __init__(self, terrain, collision_scene, descriptor, *, retire=None, can_retire=None,
                 map_spec=None, recon_enabled=False, recon_game=None, recon_point_tolerance=None,
                 step_budget=None, sandbox_enabled=False):
        self.step_budget = _step_budget(step_budget)
        self.sandbox_enabled = sandbox_enabled
        if type(recon_enabled) is not bool:
            raise ValueError('Invalid recon mode')
        if recon_point_tolerance is not None and (not recon_enabled or
                isinstance(recon_point_tolerance, bool) or
                not isinstance(recon_point_tolerance, (int, float)) or
                not math.isfinite(recon_point_tolerance) or not 0 <= recon_point_tolerance <= 5):
            raise ValueError('Invalid experimental aim-point tolerance')
        self.terrain,self.collision_scene,self.descriptor = terrain,collision_scene,descriptor
        self.map_spec = map_spec
        self.recon_enabled, self.recon_game = recon_enabled, recon_game
        self.recon_point_tolerance = recon_point_tolerance
        self.arenas = {}
        self.next_space = 1
        self.retire = retire
        self.can_retire = can_retire

    def create(self, accounts, *, solo=True, incremental=False, collision_scene=None, descriptor=None,
               vehicle_scenes=None, terrain=None, map_spec=None, bot_enabled=False, training=None,
               build_world=True, result_id=None, bot_roster=None, bot_game=None, bot_scene_settings=(),
               custom_bot_slots=False,
               prebattle_seconds=0., room_mode='encounter', room_settings=None,
               scenario_editor_accounts=None):
        space = self.next_space
        self.next_space += 1
        terrain = self.terrain if terrain is None else terrain
        map_spec = self.map_spec if map_spec is None else map_spec
        arena = Arena(accounts,self.descriptor if descriptor is None else descriptor,
                      terrain,self.collision_scene if collision_scene is None else collision_scene,
                      space_id=space,entity_base=(space-1)*1000,solo=solo,incremental=incremental,
                      vehicle_scenes=vehicle_scenes,map_spec=map_spec,bot_enabled=bot_enabled,training=training,
                      recon_enabled=self.recon_enabled, recon_game=self.recon_game,
                      step_budget=self.step_budget, build_world=build_world, result_id=result_id,
                      bot_roster=bot_roster, bot_game=bot_game, bot_scene_settings=bot_scene_settings,
                      custom_bot_slots=custom_bot_slots,
                      prebattle_seconds=prebattle_seconds, sandbox_enabled=self.sandbox_enabled,
                      room_mode=room_mode, room_settings=room_settings,
                      scenario_editor_accounts=scenario_editor_accounts)
        if self.recon_point_tolerance is not None and arena.recon is not None:
            arena.enable_recon_point_probe(tolerance=self.recon_point_tolerance)
        self.arenas[arena.result_id] = arena
        return arena

    def get(self, arena_id):
        return self.arenas.get(arena_id)

    def remove_if_empty(self, arena):
        if self.can_retire is not None and not self.can_retire(arena):
            return
        if not any(p.attached for p in arena.players.values()):
            if self.retire is not None:
                self.retire(arena)
            else:
                arena.close()
            self.arenas.pop(arena.result_id,None)

    def close(self):
        for arena in self.arenas.values():
            arena.close()
        self.arenas.clear()
