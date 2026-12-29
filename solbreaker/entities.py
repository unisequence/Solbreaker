"""Battle state independent of connections and client wire messages."""
from dataclasses import dataclass, field

from . import airframe
from .sandbox import STAT_ACCURACY, STAT_AIM, STAT_HULL, stat_bonus
from .battle_rewards import BattleReward, apply_boosters, calculate_rewards
from .aiming import GunAim
from .autocannon import Barrel
from .collision import Pose
from .vehicle_data import VehicleDefinition
from .consumables import ConsumableState
from .modules import TrackState


@dataclass
class Player:
    account_id: int
    nickname: str
    avatar_id: int
    vehicle_id: int
    team: int
    loaded: bool = False
    attached: bool = True
    departure_reason: str = ''
    inventory_id: int | None = None
    sense_intro_until: float = 0.
    sense_intro_pending: bool = False
    observer_mode: int = 0


@dataclass
class Vehicle:
    entity_id: int
    account_id: int | None
    nickname: str
    team: int
    descriptor: bytes
    pose: Pose
    max_health: int = 280
    health: int = 280
    ammo: int = 564
    clip: int = 4
    reload_at: float = 0.
    reload_total: float = 6.  # Current full-cycle duration, not elapsed history.
    reload_kind: str = 'reload'  # What reload_at/total time: 'reload' (magazine) or 'interval'.
    sandbox_fast_reload: bool = False
    sandbox_reload_override: float | None = None
    sandbox_boost_strength: int | None = None
    sandbox_preset: tuple[int, ...] = ()
    sandbox_stats: dict[int, int] = field(default_factory=dict)
    sandbox_base_health: int | None = None
    sandbox_god_mode: bool = False
    # Pump autoreloader refill of raw index clip, separate from the reload_at
    # fire gate. pump_at 0 is idle; pump_waiting resumes it after an intershot.
    pump_at: float = 0.
    pump_total: float = 0.
    pump_waiting: bool = False
    # Pending burst rounds: one accepted trigger can emit a group.  The Shell
    # (with any Tungsten snapshot) and effect belong to that group; the deadline
    # is reload_at, kind 'interval', so Fire stays gated between its rounds.
    burst_shell: object = None
    burst_effect: int = 0
    burst_remaining: int = 0
    burst_switch_shell: int = 0  # Apply a type change after the accepted group ends.
    duplet_pending: bool = False  # Uprising adds one shot after the normal group.
    salvo_ready_at: float = 0.0   # Twin-barrel MMB salvo charge completion timestamp.
    salvo_lock_pending: bool = False  # Extra reload lock applied after twin-barrel salvo.
    salvo_burst_pending: bool = False  # Second shell of twin-barrel salvo uses unpredicted shot FX.
    salvo_direction: tuple[float, float, float] | None = None  # Shot-1 direction anchoring salvo shot 2.
    tandem_burst_pending: bool = False  # Voidbreaker Tandem Salvo 2nd shot pending.
    tandem_direction: tuple[float, float, float] | None = None  # Shot-1 direction anchoring tandem shot 2.
    tandem_group: int = 0
    tandem_first_penned: bool = False
    tandem_reload_override: float = 0.0
    tandem_prep_cue: int | None = None
    aps_charges: int = 2
    aps_cooldown_until: float = 0.0
    aps_event_seq: int = 0
    aps_last_event: int = 0
    aps_last_value: int = 0
    autocannon: Barrel | None = None
    speed: float = 0.
    engine_mode: tuple[int, int] = (1, 0)
    flags: int = 0
    last_input: float = 0.
    airborne_input_until: float = 0.
    airborne_control_active: bool = False
    shots: int = 0
    hits: int = 0
    damage: int = 0
    blocked_damage: int = 0
    assisted_damage: int = 0
    track_assist_sources: dict = field(default_factory=dict)
    kills: int = 0
    direct_hits: int = 0
    piercings: int = 0
    damage_received: int = 0
    hits_received: int = 0
    piercings_received: int = 0
    hit_marks: list[tuple[int, int, int, int, int, int]] = field(default_factory=list)
    killer: int = 0
    distance: float = 0.
    death_at: float = 0.
    gun: GunAim = field(default_factory=GunAim)
    autoaim_target: int = 0
    autoaim_offset: tuple | None = None
    definition: VehicleDefinition | None = None
    loadout_ammo: int | None = None
    loadout_shells: tuple | None = None
    ammo_by_shell: dict[int,int] = field(default_factory=dict)
    starting_ammo: tuple[tuple[int, int], ...] = ()
    selected_shell: int = 0
    next_shell: int = 0
    consumables: tuple[ConsumableState | None, ...] = ()
    consumable_status: dict[int, int] = field(default_factory=dict)
    # Immutable controller rows for a vehicle with verified MovableArmor.  It
    # is copied into each ballistic frame; ordinary and unsupported vehicles
    # retain None and therefore never enter the state-geometry query path.
    movable_armor_state: object | None = None
    hydro_pitch: float = 0.0
    hydro_active: bool = False
    hydro_hud_code: int = -1
    mad_passive: str | None = None
    sense_mad_passives: frozenset[str] = frozenset()
    mad_revenge: dict[tuple[int, int], float] = field(default_factory=dict)
    mad_coordinator_allies: int = 0
    mad_cloaked: bool = False
    mad_revealed_at: float | None = None
    mad_unspotted: bool = False
    mad_spotted_until: float = 0.
    mad_observation_due: float | None = None
    mad_observation_warning: bool = False
    spotting_moving: bool = False
    spotting_last_motion_at: float | None = None
    sense_spotted_by: dict[int, float] | None = None
    engine_factor: float = 1.0
    rotation_factor: float = 1.0  # timed hull turn multiplier; also bounds the aim hull omega
    forward_speed_bias: float = 0.  # timed m/s added once to the forward/reverse caps
    reverse_speed_bias: float = 0.
    reload_speed_factor: float = 1.0
    aiming_time_factor: float = 1.0
    shot_dispersion_factor: float = 1.
    consumable_aiming_time_factor: float = 1.
    consumable_dispersion_factor: float = 1.
    last_shot_at: float | None = None
    _a10_damage: int = 0  # new airframe on every respawn (including a reused entity id)
    _a10_empty_wings: int = 0  # repaired panels do not bring back discarded stores
    submerged_since: float | None = None
    hazard_warning: tuple[str, int] | None = None
    interval_factor: float = 1.0
    consumable_clock: float = 0.0
    tracks: dict[str, TrackState] = field(default_factory=dict)
    capture_points: int = 0
    defense_points: float = 0.
    camouflage: int = 0
    custom_set: int = 0
    generation: int = 0
    active_boosters: tuple[str, ...] = ()
    premium_account: bool = False
    daily_x2: bool = False

    def battle_reward(self, won):
        reward = calculate_rewards(won=won, damage=self.damage,
            tier=getattr(self.definition, 'tier', 1), kills=self.kills, survived=self.alive,
            premium=self.premium_account, daily_x2=self.daily_x2)
        if self.active_boosters:
            reward = apply_boosters(reward, self.active_boosters, won=won)
        return reward

    @property
    def effective_aiming_time_factor(self):
        return self.aiming_time_factor * self.consumable_aiming_time_factor / stat_bonus(self, STAT_AIM)

    @property
    def effective_dispersion_factor(self):
        return self.shot_dispersion_factor * self.consumable_dispersion_factor / stat_bonus(self, STAT_ACCURACY)

    @property
    def effective_hull_rotation_factor(self):
        return self.rotation_factor * stat_bonus(self, STAT_HULL)

    @property
    def shell_id(self):
        return self.selected_shell or (self.definition.weapon.shells[0].compact_id if self.definition else 513066)

    @property
    def clip_size(self):
        return airframe.clip_capacity(self) if self.definition else 4

    @property
    def pump_times(self):
        return getattr(self.definition.weapon,'pump_reload_times',()) if self.definition else ()

    @property
    def burst_pending(self):
        return self.burst_remaining > 0

    @property
    def burst_gun(self):
        return bool(self.definition and getattr(self.definition.weapon,'burst_count',1) > 1)

    @property
    def alive(self):
        return self.health > 0


@dataclass(frozen=True)
class MotionSample:
    pose: Pose
    gun_packed: int
    gun_yaw: float
    marker: tuple | None = None  # (muzzle origin, unspread shell velocity, dispersion tangent).
    engine_mode: tuple[int, int] = (1, 0)
    aim_remaining: float | None = None


@dataclass(frozen=True)
class MotionFrame:
    tick: int
    at: float
    step_count: int
    samples: dict[int, MotionSample]


@dataclass(frozen=True)
class BattleEvent:
    kind: str
    actor: int = 0
    target: int = 0
    data: dict = field(default_factory=dict)
    client_actor: int | None = None
    client_target: int | None = None


@dataclass(frozen=True)
class BattleResult:
    result_id: str
    account_id: int
    won: bool
    shots: int
    hits: int
    damage: int
    reason: str
    inventory_id: int | None = None
    reward: BattleReward | None = None  # None retains legacy receipt compatibility.


class TrainingSpawnUnavailable(ValueError):
    """Every team spawn is occupied and the original hull is still intact."""

