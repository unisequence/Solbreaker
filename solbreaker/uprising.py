"""Rules for the pinned client's Uprising battle mode."""

from collections import deque
from dataclasses import dataclass, replace

from .consumables import GRAVITY_JUMP_SPEC, ConsumableSpec, ConsumableState
from .mad_games import active, vehicle_abilities
from .vehicle_data import MAX_VEHICLE_TIER

MODE = 'uprising'
GRAVITIZING = 'gravitizing'
MODES = (MODE, GRAVITIZING)
GRAVITIZING_CLIENT_MODE = 42
GRAVITIZING_DURATION = 540
GRAVITIZING_CHOICE_SECONDS = 15.
GRAVITIZING_DEATH_REWARD = 100
# The local garage has no booster inventory. Match the replay owners'
# +30% cooldown booster. It stacks additively with Equipment Delivery
# System (+17%). Other vehicles in those battles also show unboosted CDs.
GRAVITIZING_COOLDOWN_BOOSTER = .30
CLIENT_GAME_MODE = 23
CLIENT_GAMEPLAY = b'hellgames'
STARTING_LIVES = 3
CHOICE_SECONDS = 10.
OFFER_COUNT = 3
MAX_ELIXIR = 0xffff

# Pinned respawnMoonwalk is a hidden automatic Moonwalk consumable.
RESPAWN_CLOAK = ConsumableSpec('respawnMoonwalk', 40, (40 << 8) | 0xfb, 10., 1.,
                               engine_factor=4., forward_bias_kmh=20.)

MOONWALK = ConsumableSpec('moonwalkHellgames', 41, (41 << 8) | 0xfb, 10., 35.,
                          engine_factor=4., forward_bias_kmh=30.)
BERSERK = ConsumableSpec('berserkHellgames', 74, (74 << 8) | 0xfb, 15., 50.,
                         reload_speed_factor=1. / .7)
HUNTERS_MARK = ConsumableSpec('huntersMarkHellgames', 42, (42 << 8) | 0xfb, 10., 30.)
CURSE = ConsumableSpec('curse', 36, (36 << 8) | 0xfb, 10., 45.)
TORNADO = ConsumableSpec('tornadoHellgames', 43, (43 << 8) | 0xfb, 0., 40.)
TIME_JUMP = ConsumableSpec('returnInTime', 37, (37 << 8) | 0xfb, 0., 40.)
PLAY_DEAD = ConsumableSpec('pretendDead', 38, (38 << 8) | 0xfb, 15., 35.)
GRAVITIZING_CURSE = ConsumableSpec('gravitizing_curse', 77, 0x4dfb, 10., 45.)
GRAVITIZING_MOONWALK = ConsumableSpec('moonwalkGravitizing', 78, 0x4efb, 10., 35., engine_factor=1.2)
GRAVITIZING_RESPAWN = ConsumableSpec('respawnMoonwalkGravitizing', 79, 0x4ffb, 10., 1.)
# Vehicle property 10 uses the caster's indicator, property 7 the
# persistent modifier on the affected vehicle. For targeted abilities
# these are different. Avatar18 supplies the separate Dust Devil cue.
REWIND_FX_MODIFIER = 87
GRAVITIZING_INDICATORS = {
    TIME_JUMP.ident: REWIND_FX_MODIFIER, PLAY_DEAD.ident: 88,
    HUNTERS_MARK.ident: 96, TORNADO.ident: 97, BERSERK.ident: 170,
    GRAVITIZING_CURSE.ident: 183, GRAVITIZING_MOONWALK.ident: 187,
    GRAVITIZING_RESPAWN.ident: 188,
}
TIMED_MODIFIERS = {spec.ident: GRAVITIZING_INDICATORS[spec.ident]
                   for spec in (PLAY_DEAD, BERSERK, GRAVITIZING_MOONWALK, GRAVITIZING_RESPAWN)}
CURSE_MODIFIER = 86
MARK_MODIFIER = 98
CURSE_EFFECT = 6  # Vehicle.clientEffects, property 17
GRAVITIZING_CURSE_DAMAGE = .035
REWIND_SECONDS = 4.
REWIND_SAMPLE_STEPS = 6
SPOTTING_SAMPLE_STEPS = 3

MARK_EFFECT = 5  # VehicleClientEffect.huntersMarkHellgamesEffect
MARK_DAMAGE = 1.6
CURSE_RANGE = 100.
CURSE_DISTANCE = 10.
CURSE_DAMAGE = .1
CURSE_DAMAGE_INTERVAL = .1
BERSERK_OUTGOING = 1.5
BERSERK_INCOMING = 1.4
RESPAWN_CLOAKS = (RESPAWN_CLOAK, GRAVITIZING_RESPAWN)
MANUAL_CLOAKS = (MOONWALK, GRAVITIZING_MOONWALK)
CLOAKS = (*RESPAWN_CLOAKS, *MANUAL_CLOAKS)
CURSES = (CURSE, GRAVITIZING_CURSE)
TARGETED_ABILITIES = (HUNTERS_MARK, *CURSES, TORNADO)
ACTIVE_ABILITIES = (MOONWALK, BERSERK, TIME_JUMP, PLAY_DEAD, HUNTERS_MARK, CURSE, TORNADO)
GRAVITIZING_ABILITIES = (GRAVITIZING_MOONWALK, BERSERK, TIME_JUMP, PLAY_DEAD, HUNTERS_MARK,
                         GRAVITIZING_CURSE, TORNADO)
ALL_ACTIVE_ABILITIES = frozenset((*ACTIVE_ABILITIES, *GRAVITIZING_ABILITIES))


def gravitizing_timers(slot, definition):
    """Apply the combined rules once, preserving spec identity for role dispatch."""
    boost = getattr(definition, 'equipment_reload_boost', 0.)
    ability = slot.spec in GRAVITIZING_ABILITIES or slot.spec is GRAVITIZING_RESPAWN
    # Garage consumables already include the device. Recover their raw
    # cooldown before adding the local booster. Role specs are still raw.
    base = slot.spec.cooldown * (1. if ability else 1. + boost)
    slot.cooldown = base / (1. + GRAVITIZING_COOLDOWN_BOOSTER + boost)
    slot.cooldown_after_effect = True
    if ability:
        # Blood Trail affects the victim for 10 s but the caster immediately
        # transitions to cooldown. Rewind and Tornado are also instantaneous.
        factor = getattr(definition, 'equipment_duration_factor', 1.)
        slot.duration = 0. if slot.spec is GRAVITIZING_CURSE else slot.spec.duration * factor


def active_cloak(vehicle, now):
    return next((spec for spec in reversed(CLOAKS) if active(vehicle, spec, now)), None)


def install_ability(vehicle, game, *, mode=MODE, cooldown_limit=None):
    slots = tuple(slot for slot in vehicle.consumables
                  if slot is None or (slot.spec not in ALL_ACTIVE_ABILITIES and slot.spec is not GRAVITY_JUMP_SPEC))
    tier = getattr(vehicle.definition, 'tier', None)
    if tier is None or not 5 <= tier <= MAX_VEHICLE_TIER:
        vehicle.consumables = slots
        return
    catalog = GRAVITIZING if mode == GRAVITIZING else 'hellgames'
    abilities = vehicle_abilities(game, vehicle.definition, mode=catalog)
    if mode == GRAVITIZING:
        # Three entries in the 11.22 lists still use the base role keys
        # (Churchill VII BP, Cobra, Chaffee BP). Use the combined variants.
        aliases = {CURSE.tag: GRAVITIZING_CURSE.tag, MOONWALK.tag: GRAVITIZING_MOONWALK.tag}
        abilities = tuple(aliases.get(name, name) for name in abilities)
    for spec in GRAVITIZING_ABILITIES if mode == GRAVITIZING else ACTIVE_ABILITIES:
        if (spec.tag in abilities and (spec is not PLAY_DEAD
                or getattr(getattr(vehicle.definition, 'weapon', None), 'clip', 1) <= 1)):
            role = ConsumableState(spec, cooldown_limit=cooldown_limit)
            vehicle.consumables = slots + (None,) * max(0, 3-len(slots)) + (role,)
            return
    vehicle.consumables = slots


# The original client describes the sources of elixir but does not define
# the server reward rates. Keep the Solbreaker rates together for tuning.
ELIXIR_PER_SECOND = 2
HP_PER_ELIXIR = 10
# Approximate 11.22 prop19 deltas per 100 damage in single-source windows.
# No observations below tier VIII. Keep Uprising's rate for those vehicles.
GRAVITIZING_PER_100_HP = {8: 7, 9: 6, 10: 5}
GRAVITIZING_PER_KILL = 20
GRAVITIZING_ASSIST_HP = 40
ELIXIR_PER_KILL = 30
ELIXIR_PER_SPOT = 20


@dataclass
class TargetAbility:
    source: int
    team: int
    start: float
    end: float
    distance: float = 0.
    damage_carry: float = 0.
    last_damage_at: float | None = None


@dataclass(frozen=True)
class RewindFrame:
    at: float
    pose: object
    motion: object
    speed: float
    health: int
    tracked: tuple
    modules: tuple
    crew: tuple


@dataclass(frozen=True)
class Upgrade:
    compact_id: int
    family: str
    grade: int
    cost: int
    engine: float = 1.
    speed_kmh: float = 0.
    damage: float = 1.
    reload: float = 1.
    ram_out: float = 1.
    ram_in: float = 1.
    fortune_chance: float = 0.
    minimum_tier: int = 5
    radius: float = 0.
    cooldown: float = 0.
    damage_factors: tuple[float, ...] = ()


_UNOWNED = Upgrade(0, '', 0, 0)
ENEMY_RELOAD = Upgrade(0x21fd, 'enemy_reload', 1, 100)
DUPLET = Upgrade(0x22fd, 'duplet', 3, 400, minimum_tier=1)
DUPLET_DELAY = .3
DUPLET_SHOOTING = -1  # Server effect marker for a shot the owner did not predict.
DUPLET_DISPERSION_FACTOR = 2.2
DUPLET_AIM_FACTOR = 1.6
BERSERK_DISPERSION_FACTOR = .67
GHOST = Upgrade(0x23fd, 'ghost', 1, 100)
GHOST_WARNING_DELAY = .15
GHOST_RETENTION_FACTOR = .015
INFERNO = Upgrade(0x22fb, 'inferno', 3, 400, radius=25., cooldown=30., damage_factors=(.3,))
CHAIN_LIGHTNING = Upgrade(0x23fb, 'lightning', 2, 200, radius=60., cooldown=6.,
                          damage_factors=(.25, .15, .1))
CHAIN_LIGHTNING_II = Upgrade(0x27fb, 'lightning', 3, 400, radius=70., cooldown=6.,
                             damage_factors=(.45, .35, .25))
SHOT_UPGRADE_START_COOLDOWN = 5.
CHAIN_HOP_SECONDS = .2


# Raw provision IDs, grades, costs and modifiers from the pinned Hellgames
# catalog. An enhanced grade takes the place of its basic grade.
_UPGRADES = (
    Upgrade(0x1efd, 'engine', 1, 100, engine=2.1, speed_kmh=10., minimum_tier=1),
    Upgrade(0x27fd, 'engine', 2, 200, engine=3.1, speed_kmh=20.),
    Upgrade(0x1ffd, 'damage', 1, 100, damage=1.2),
    Upgrade(0x25fd, 'damage', 2, 200, damage=1.4),
    Upgrade(0x20fd, 'reload', 1, 100, reload=.8),
    Upgrade(0x26fd, 'reload', 2, 200, reload=.65),
    Upgrade(0x24fd, 'ram', 1, 100, ram_out=1.6, ram_in=.65),
    Upgrade(0x28fd, 'ram', 2, 200, ram_out=2.1, ram_in=.35),
    Upgrade(0x6ffd, 'fortune', 1, 100, fortune_chance=.5),
    Upgrade(0x70fd, 'fortune', 2, 200, fortune_chance=.75),
    ENEMY_RELOAD,
    DUPLET,
    GHOST,
    INFERNO,
    CHAIN_LIGHTNING,
    CHAIN_LIGHTNING_II,
)
UPGRADES = _UPGRADES

# The combined catalog reuses the other Hellgames families unchanged.
GRAVITIZING_DUPLET = replace(DUPLET, compact_id=0x76fd)
GRAVITIZING_INFERNO = replace(INFERNO, compact_id=0x4cfb)
GRAVITIZING_DUPLET_DELAY = .2
INFERNO_MOMENTUM = 1_100_000.
LAST_GASP = Upgrade(0x1bfd, 'last_gasp', 1, 100)
_GRAVITIZING_REPLACEMENTS = {
    DUPLET.compact_id: GRAVITIZING_DUPLET,
    INFERNO.compact_id: GRAVITIZING_INFERNO,
    0x1efd: Upgrade(0x77fd, 'engine', 1, 100, engine=1.2, speed_kmh=5., minimum_tier=1),
    0x27fd: Upgrade(0x78fd, 'engine', 2, 200, engine=1.7, speed_kmh=10.),
    0x20fd: Upgrade(0x20fd, 'reload', 1, 100, reload=.808),
}
GRAVITIZING_UPGRADES = tuple(_GRAVITIZING_REPLACEMENTS.get(item.compact_id, item)
                             for item in UPGRADES) + (LAST_GASP,)


def effects(arena):
    """Active Hellgames effects. Only the respawn modes use the elixir economy."""
    return getattr(arena, 'uprising', None) or getattr(arena, 'sense_hell', None)


class BattleState:
    independent_marks = False

    def __init__(self, rng, *, mode=MODE):
        self.mode = mode
        self.gravitizing = mode == GRAVITIZING
        self.catalog = GRAVITIZING_UPGRADES if self.gravitizing else UPGRADES
        self.respawn_cloak = GRAVITIZING_RESPAWN if self.gravitizing else RESPAWN_CLOAK
        self.curse = GRAVITIZING_CURSE if self.gravitizing else CURSE
        self.duplet = GRAVITIZING_DUPLET if self.gravitizing else DUPLET
        self.duplet_delay = GRAVITIZING_DUPLET_DELAY if self.gravitizing else DUPLET_DELAY
        self._saved_lives = set()
        # The entity ID survives respawn, while Vehicle instances are replaced.
        self._remaining = {}
        self._elixir = {}
        self._rng = rng
        self._offers = {}
        self._selected = {}
        self._upgrades = {}
        self._shot_upgrade_cooldowns = {}
        self._equipment_boosts = {}
        self.lightning_hits = []
        self.elapsed_seconds = 0
        self.marks = {}
        self._secondary_marks = {}
        self.curses = {}
        self.history = {}
        self.protected_shots = set()
        self._scouted_lives = set()

    def configure_timers(self, vehicle):
        if self.gravitizing:
            self._equipment_boosts[vehicle.entity_id] = getattr(vehicle.definition, 'equipment_reload_boost', 0.)
            for slot in vehicle.consumables:
                if slot:
                    gravitizing_timers(slot, vehicle.definition)

    def remaining(self, entity):
        return self._remaining.get(entity, STARTING_LIVES)

    def destroyed(self, entity):
        remaining = max(0, self.remaining(entity) - 1)
        self._remaining[entity] = remaining
        return remaining

    def elixir(self, entity):
        return self._elixir.get(entity, 0)

    def first_spot(self, entity):
        life = entity, self.remaining(entity)
        if life in self._scouted_lives:
            return False
        self._scouted_lives.add(life)
        return True

    def earn(self, entity, amount):
        before = self.elixir(entity)
        if amount <= 0 or before == MAX_ELIXIR or not self.remaining(entity):
            return None
        balance = min(before + amount, MAX_ELIXIR)
        self._elixir[entity] = balance
        return balance

    def prepare_offers(self, entity, tier=10):
        owned = self._upgrades.get(entity, {})
        candidates = {}
        for upgrade in self.catalog:
            if upgrade is LAST_GASP and self.remaining(entity) != 1:
                continue
            if not upgrade.minimum_tier <= tier <= MAX_VEHICLE_TIER:
                continue
            previous = owned.get(upgrade.family)
            if previous is None or previous.grade < upgrade.grade:
                candidates.setdefault(upgrade.family, []).append(upgrade)
        if self.gravitizing:
            # Avatar property 21 in mode 42 has one card of each grade,
            # in ascending order. Never offer two ranks of the same family.
            offers = []
            for grade in range(1, OFFER_COUNT + 1):
                pool = [item for items in candidates.values() for item in items if item.grade == grade]
                if pool:
                    selected = self._rng.choice(pool)
                    offers.append(selected)
                    del candidates[selected.family]
        else:
            families = self._rng.sample(tuple(candidates), min(OFFER_COUNT, len(candidates)))
            offers = [self._rng.choice(candidates[family]) for family in families]
        self._offers[entity] = {offer.compact_id: offer for offer in offers}
        self._selected.pop(entity, None)

    def offers(self, entity):
        selected = self._selected.get(entity, ())
        balance = self.elixir(entity)
        # Mode 42 transmits only a selection bit, even for expensive
        # cards. The stock client uses battlePoints to grey them out.
        return tuple((offer.compact_id, 1 if offer.compact_id in selected else
                      2 if not self.gravitizing and offer.cost > balance else 0)
                     for offer in self._offers.get(entity, {}).values())

    def select(self, entity, compact_id, selected):
        upgrade = self._offers.get(entity, {}).get(compact_id)
        if upgrade is None:
            return None
        choices = self._selected.setdefault(entity, set())
        if (compact_id in choices) == selected:
            return None
        balance = self.elixir(entity)
        if selected:
            if balance < upgrade.cost:
                return None
            choices.add(compact_id)
            balance -= upgrade.cost
        else:
            choices.remove(compact_id)
            balance = min(balance + upgrade.cost, MAX_ELIXIR)
        self._elixir[entity] = balance
        return balance

    def on_respawn(self, entity, *, bot=False, now=0., cooldown_limit=None):
        offers = self._offers.pop(entity, {})
        chosen = self._selected.pop(entity, ())
        if bot:
            for item in sorted(offers.values(), key=lambda offer: offer.cost, reverse=True):
                if item.compact_id not in chosen and self.elixir(entity) >= item.cost:
                    self._elixir[entity] -= item.cost
                    chosen = (*chosen, item.compact_id)
        if chosen:
            upgrades = self._upgrades.setdefault(entity, {})
            for compact_id in chosen:
                upgrade = offers[compact_id]
                upgrades[upgrade.family] = upgrade
        for upgrade in self._upgrades.get(entity, {}).values():
            if upgrade.cooldown:
                duration = SHOT_UPGRADE_START_COOLDOWN
                self._start_shot_upgrade_cooldown(entity, upgrade.family, now, duration, cooldown_limit)

    def trigger_shot_upgrade(self, entity, family, now, cooldown_limit=None):
        upgrade = self.upgrade(entity, family)
        ready_at, _, _ = self._shot_upgrade_cooldowns.get((entity, family), (0., 0., 0.))
        if not upgrade.cooldown or now < ready_at:
            return None
        duration = self._start_shot_upgrade_cooldown(entity, family, now, upgrade.cooldown, cooldown_limit)
        return upgrade, duration

    def trigger_shot_upgrades(self, entity, family, now, cooldown_limit=None):
        used = self.trigger_shot_upgrade(entity, family, now, cooldown_limit)
        return (used,) if used is not None else ()

    def _start_shot_upgrade_cooldown(self, entity, family, now, nominal, limit):
        if self.gravitizing:
            nominal /= 1. + GRAVITIZING_COOLDOWN_BOOSTER + self._equipment_boosts.get(entity, 0.)
        duration = nominal if limit is None else min(nominal, limit)
        self._shot_upgrade_cooldowns[entity, family] = now + duration, duration, nominal
        return duration

    def set_shot_upgrade_cooldown_limit(self, entity, now, limit):
        for family in self._upgrades.get(entity, {}):
            key = entity, family
            ready_at, previous, nominal = self._shot_upgrade_cooldowns.get(key, (0., 0., 0.))
            if ready_at > now:
                duration = nominal if limit is None else min(nominal, limit)
                self._shot_upgrade_cooldowns[key] = now + (ready_at - now) * duration / previous, duration, nominal

    def shot_upgrade_statuses(self, entity, now):
        for upgrade in self._upgrades.get(entity, {}).values():
            if upgrade.cooldown:
                ready_at, duration, _ = self._shot_upgrade_cooldowns.get((entity, upgrade.family), (0., 0., 0.))
                yield upgrade.compact_id, max(0., ready_at - now), duration

    def advance_shot_upgrades(self, now):
        for (entity, family), (ready_at, _, _) in tuple(self._shot_upgrade_cooldowns.items()):
            if now >= ready_at:
                del self._shot_upgrade_cooldowns[entity, family]
                yield entity, self.upgrade(entity, family).compact_id

    def upgrade(self, entity, family):
        owned = self._upgrades.get(entity)
        return owned.get(family, _UNOWNED) if owned else _UNOWNED

    def has(self, entity, upgrade):
        return self.upgrade(entity, upgrade.family) is upgrade

    def save_lethal_hit(self, entity):
        if not self.has(entity, LAST_GASP) or entity in self._saved_lives:
            return False
        self._saved_lives.add(entity)
        return True

    def record(self, entity, frame):
        self.history.setdefault(entity, deque(maxlen=48)).append(frame)

    def rewind_frame(self, entity, now):
        before = now - REWIND_SECONDS
        return next((frame for frame in reversed(self.history.get(entity, ())) if frame.at <= before), None)

    def mark_for(self, entity, team):
        primary = self.marks.get(entity)
        if self.independent_marks and primary is not None and primary.team != team:
            return self._secondary_marks.get(entity, {}).get(team)
        return primary

    def put_mark(self, entity, mark):
        primary = self.marks.get(entity)
        if self.independent_marks and primary is not None and primary.team != mark.team:
            self._secondary_marks.setdefault(entity, {})[mark.team] = mark
        else:
            self.marks[entity] = mark

    def iter_marks(self):
        yield from self.marks.items()
        for entity, marks in self._secondary_marks.items():
            for mark in marks.values():
                yield entity, mark

    def remove_mark(self, entity, team=None):
        primary = self.marks.get(entity)
        if primary is None:
            return False
        if team is None:
            self.marks.pop(entity)
            self._secondary_marks.pop(entity, None)
        elif primary.team == team:
            secondary = self._secondary_marks.get(entity)
            if secondary:
                _, self.marks[entity] = secondary.popitem()
                if not secondary:
                    del self._secondary_marks[entity]
            else:
                del self.marks[entity]
        else:
            secondary = self._secondary_marks.get(entity)
            if secondary is None or secondary.pop(team, None) is None:
                return False
            if not secondary:
                del self._secondary_marks[entity]
        return True

    def vehicle_effects(self, entity):
        mark = self.marks.get(entity)
        effects = []
        if mark is not None:
            for other in self._secondary_marks.get(entity, {}).values():
                if other.end > mark.end:
                    mark = other
            effects.append((MARK_EFFECT, MARK_EFFECT, mark.start, mark.end))
        if self.gravitizing and (curse := self.curses.get(entity)):
            effects.append((CURSE_EFFECT, CURSE_EFFECT, curse.start, curse.end))
        return tuple(effects)

    def exposes(self, entity, now):
        return any(mark.source == entity and now < mark.end for _, mark in self.iter_marks())

    def mark_damage_factor(self, shooter, target, at):
        mark = self.mark_for(target.entity_id, shooter.team)
        return MARK_DAMAGE if mark and mark.team == shooter.team and mark.start <= at < mark.end else 1.

    def shell_damage_factor(self, entity, random_sample):
        modifier = self.upgrade(entity, 'damage').damage
        chance = self.upgrade(entity, 'fortune').fortune_chance
        if chance and random_sample() < chance:
            modifier *= 1.25
        return modifier

    def damage_reward(self, shooter, damage, *, killed):
        if not self.gravitizing:
            return damage_reward(shooter.damage, damage) + (ELIXIR_PER_KILL if killed else 0)
        tier = getattr(shooter.definition, 'tier', None)
        rate = GRAVITIZING_PER_100_HP.get(tier, 100 // HP_PER_ELIXIR)
        # Carry fractions across hits just as in Uprising, including damage
        # spread over many small Blood Trail ticks.
        points = shooter.damage * rate // 100 - (shooter.damage - damage) * rate // 100
        return points + (GRAVITIZING_PER_KILL if killed else 0)

    def income_since_tick(self, elapsed):
        elapsed = int(elapsed)
        if elapsed <= self.elapsed_seconds:
            return 0
        # Floor the accumulated amount, not the per-tick increment. This
        # also handles skipped simulation ticks without losing fractions.
        if self.gravitizing:
            # The first prop19 sample already carries a fractional tick.
            # Uninterrupted 11.22 balances at t = 5, 10, 20, 30 are 5, 9, 17, 26.
            gained = (elapsed + 1) * 85 // 100 - (self.elapsed_seconds + 1) * 85 // 100
        else:
            gained = (elapsed - self.elapsed_seconds) * ELIXIR_PER_SECOND
        self.elapsed_seconds = elapsed
        return gained


def damage_reward(total, actual_damage):
    return total // HP_PER_ELIXIR - (total - actual_damage) // HP_PER_ELIXIR
