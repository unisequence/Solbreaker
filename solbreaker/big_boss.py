"""Big Boss roles, tickets and Blast Wave tuning."""
from dataclasses import dataclass, replace
import math
import random
from typing import NamedTuple

from .consumables import ConsumableSpec


MODE = 'big_boss'
DEFAULT_BATTLE_SECONDS = 20 * 60
TICKETS = 30
LIVES = 3
LARGE_BOSSES_PER_TEAM = 3
HEALTH_MULTIPLIER = 4
RELOAD_RATE = 2.
SHELL_DAMAGE = 1.4
ENGINE_POWER = 1.3
TOP_SPEED = 1.3
COUNTDOWN_SECONDS = 10.
BLAST_RADIUS = 50.
BLAST_DAMAGE = .10
BLAST_REFERENCE_MASS = 25000.
BLAST_BASE_SPEED = 44.
LIGHT_BLAST_AIR_DAMPING = .0017
CLIENT_GAME_MODE = 27
# Vehicle.publicStateModifiers key. The client maps this to particle extra 23.
BOSS_AURA_MODIFIER = 129
# Per-level public vehicle extras.
MEGASHOT_CHARGED_MODIFIER = 128
# All five native healing modifiers use the same visual callbacks.
# Reuse the fourth visual for a level-five healer and reserve 122 for Supply.
HEAL_AURA_MODIFIERS = (118, 119, 120, 121, 121)
SUPPLY_AURA_MODIFIER = 122
POISONED_SHELL_MODIFIERS = tuple(range(123, 128))
BLAST_WAVE = ConsumableSpec('gravityBurst', 46, (46 << 8) | 0xfb, 0., 40.)
MEGASHOT = ConsumableSpec('railgunCharger', 47, (47 << 8) | 0xfb, 0., 40.)
MEGASHOT_INITIAL_COOLDOWN = 30.
MEGASHOT_DAMAGE = 1.3
MEGASHOT_SPEED = 1000.
# Index in the pinned shot_effects.xml. The client uses its railgun tracer.
MEGASHOT_EFFECT = 22
BOSS_BOOST = (47 << 8) | 0xfd
GRAVITON, BOMBER = 'graviton', 'bomber'
REGENERATOR, CATALYST = 'regenerator', 'catalyst'
SUPPLIER = 'supplier'
HEAL_RADIUS = 50.
HEAL_INTERVAL = 3.
HEAL_FRACTION = .04
HEAL_ENEMY_FRACTION = HEAL_FRACTION / 2
SUPPLY_RADIUS = 50.
SUPPLY_DURATION = 12.
SUPPLY_INTERVAL = 3.
SUPPLY_COOLDOWN = 40.
SUPPLY_RELOAD = (.85, .80, .75, .70, .65)
HEAL_SHOT = (.40, .50, .50, .50, .60)
SHIELD_DURATION = (10., 15., 20., 25., 30.)
POISON_DAMAGE = (.05, .07, .07, .07, .10)
POISON_INTERVAL = 2.
POISON_TICKS = 3
CATALYST_DAMAGE = (1.15, 1.20, 1.25, 1.30, 1.35)
CATALYST_RELOAD = (.95, .90, .85, .80, .75)
CATALYST_AIM = (.75, .75, .75, .75, .50)
TRAP_DURATION = 7.
TRAP_ACTIVATION_DELAY = 1.5
TRAP_RADIUS = (60., 65., 70., 75., 80.)
TRAP_MASS = (70., 75., 80., 90., 100.)
TRAP_SHIELD = (.10, .15, .20, .25, .30)
BOMB_RADIUS = 50.
BOMB_DAMAGE = (.20, .30, .30, .40, .50)
BOMB_MOBILITY = (1.15, 1.25, 1.25, 1.35, 1.40)
TRAP_MAX_SPEED = 18.
TRAP_EDGE_WIDTH = 10.
TRAP_RESPONSE = 8.
TRAP_DRIVE_SPEED_FACTOR = .35
TRAP_DRIVE_SPEED_CAP = 5.
TRAP_TURN_FACTOR = .55
# The pinned client defines per-level specs. Other modes do not load these slots.
ROLE_ACTIVE = {
    role: tuple(ConsumableSpec(f'{tag}L{level+1}', base+level,
                               ((base+level) << 8) | 0xfb, durations[level], cooldown)
                for level, cooldown in enumerate(cooldowns))
    for role, tag, base, durations, cooldowns in (
        (GRAVITON, 'gravityShot', 68, (0.,)*5, (45., 45., 40., 40., 35.)),
        (BOMBER, 'kamikazeAbility', 58, (0.,)*5, (40., 40., 35., 35., 30.)),
        (REGENERATOR, 'healingAura', 48, (6., 9., 12., 15., 18.), (45., 45., 40., 40., 35.)),
        (CATALYST, 'poisonedShell', 63, (10., 10., 10., 15., 20.), (35., 35., 30., 30., 25.)),
        (SUPPLIER, 'supplyAura', 240, (SUPPLY_DURATION,)*5, (SUPPLY_COOLDOWN,)*5),
    )
}
SHIELD_SPECS = tuple(ConsumableSpec(f'shieldGiverAbilityL{level+1}', 53+level,
                                    ((53+level) << 8) | 0xfb, 0., cooldown)
                     for level, cooldown in enumerate((40., 35., 35., 30., 30.)))
ROLE_PROVISION = {GRAVITON: 48, BOMBER: 63, REGENERATOR: 53, CATALYST: 58}
ROLE_HUD = {GRAVITON: 6, BOMBER: 5, REGENERATOR: 2, CATALYST: 4, SUPPLIER: 3}
BOSS = 'boss'
PICKABLE_ROLES = (BOSS, GRAVITON, BOMBER, REGENERATOR, CATALYST)
ROLE_LEVEL_COUNT = len(ROLE_ACTIVE[GRAVITON])
SUPPLY_SPECS = frozenset(ROLE_ACTIVE[SUPPLIER])
SUPPLY_LEVELS = {spec.compact_id: level for level, spec in enumerate(ROLE_ACTIVE[SUPPLIER], 1)}
# Registered native card for the equipment slot. The server keeps separate Supply state.
SUPPLY_HUD_ID = ROLE_ACTIVE[REGENERATOR][0].compact_id
SUPPLIER_PICK = len(PICKABLE_ROLES) * (ROLE_LEVEL_COUNT + 1) + 1
ACTIVE_SPECS = frozenset(spec for specs in ROLE_ACTIVE.values() for spec in specs)
ROLE_SPECS = ACTIVE_SPECS.union(SHIELD_SPECS)
ROLE_INPUT_IDS = frozenset(spec.ident for spec in ACTIVE_SPECS)
GRAVITON_INPUT_IDS = frozenset(spec.ident for spec in ROLE_ACTIVE[GRAVITON])
ROLE_EFFECTS = frozenset(spec.compact_id for role in (BOMBER, REGENERATOR)
                         for spec in ROLE_ACTIVE[role])
HEAL_SHOT_EFFECTS = tuple(((53+level) << 8) | 0xfd for level in range(5))


# Provisions share native item numbers with consumables. Their separate input
# IDs keep a life containing both unambiguous in the three ability slots.
def _provision(tag, ident, native):
    return ConsumableSpec(tag, ident, (native << 8) | 0xfd, 0., 0.)


TECH_AMPLIFIER = _provision('bigBoss', 210, 47)
KINETIC_SHIELD = _provision('permanentDamageShieldL1', 211, 48)
HEALING_SHOT = _provision('healingShotL1', 212, 53)
CATALYST_BOOST = _provision('killerPassiveL1', 213, 58)
BOMBER_BOOST = _provision('kamikazePassiveL1', 214, 63)


# Original provision numbers occupy consecutive ranges. Input IDs above
# the native consumable range leave all five grades independently routable.
RANKED_PROVISIONS = {
    base: (base, *(_provision(base.tag[:-1] + str(level+1), 215 + family*4 + level-1,
                             (base.compact_id >> 8) + level) for level in range(1, ROLE_LEVEL_COUNT)))
    for family, base in enumerate((KINETIC_SHIELD, HEALING_SHOT, CATALYST_BOOST, BOMBER_BOOST))
}
_RANKS = {spec.ident: (base.ident, level)
          for base, family in RANKED_PROVISIONS.items() for level, spec in enumerate(family)}
_RANKS.update((spec.ident, (family[0].ident, level))
              for family in (*ROLE_ACTIVE.values(), SHIELD_SPECS) for level, spec in enumerate(family))


def rank(slots, family, at=None):
    """Strongest installed grade, optionally limited to a currently active use."""
    best = None
    for state in slots:
        if state is None or at is not None and (not state.uses or at >= state.active_until):
            continue
        grade = _RANKS.get(state.spec.ident)
        if grade and grade[0] == family.ident and (best is None or grade[1] > best):
            best = grade[1]
    return best


def carries(slots, spec):
    return any(slot is not None and slot.spec.ident == spec.ident for slot in slots)


def healing_wave(slots, due):
    family = ROLE_ACTIVE[REGENERATOR][0].ident
    active = [s for s in slots if s and s.uses and s.activated_at < due <= s.active_until + 1e-8
              and _RANKS.get(s.spec.ident, (None,))[0] == family]
    if not active:
        return None
    ends = max(s.active_until for s in active)
    count = 1 + math.floor((ends - due + 1e-8) / HEAL_INTERVAL)
    return count, max(_RANKS[s.spec.ident][1] for s in active)


def sense_shell(shell, slots, now):
    """Snapshot independent provisions and poison when firing a FFA round."""
    damage = shell.damage
    if carries(slots, TECH_AMPLIFIER):
        damage *= SHELL_DAMAGE
    catalyst = rank(slots, CATALYST_BOOST)
    if catalyst is not None:
        damage *= CATALYST_DAMAGE[catalyst]
    poison = rank(slots, ROLE_ACTIVE[CATALYST][0], now)
    heal = rank(slots, HEALING_SHOT)
    if damage != shell.damage or poison is not None or heal is not None:
        return replace(shell, damage=damage, poison_level=poison if poison is not None else shell.poison_level,
                       healing_level=heal if heal is not None else shell.healing_level)
    return shell


def hud_consumable_id(compact_id):
    return SUPPLY_HUD_ID if compact_id in SUPPLY_LEVELS else compact_id


def role_shell(shell, role, level, *, poisoned=False):
    if role == REGENERATOR:
        return replace(shell, healing_level=level)
    if role == CATALYST:
        return replace(shell, damage=shell.damage*CATALYST_DAMAGE[level],
                       poison_level=level if poisoned else None)
    return shell


def megashot(shell, *, native_effect=True):
    # Sense uses the railgun tracer on the projectile separately from the
    # original shell's impact effect. Guided and specialised shell effects
    # need the ordinary impact fallback when fired as a railgun.
    effect = MEGASHOT_EFFECT if native_effect else shell.effect_index
    if not native_effect and (shell.missile is not None or not 0 <= effect <= 15):
        effect = 4  # mediumArmorPiercing in the pinned shot_effects.xml
    return replace(shell, kind='ARMOR_PIERCING', railgun=True,
                   damage=shell.damage*MEGASHOT_DAMAGE, speed=MEGASHOT_SPEED,
                   gravity=0., missile=None, effect_index=effect)


class Poison(NamedTuple):
    damage: int
    next_tick: float
    remaining: int
    started: float


class RegeneratorShield(NamedTuple):
    ident: int
    started: float
    expires: float


class GravityTrap(NamedTuple):
    ident: int
    owner: int
    team: int
    center: tuple[float, float, float]
    level: int
    expires_at: float
    activates_at: float = 0.


@dataclass(slots=True)
class SupplyAura:
    ends: float
    level: int
    next_pulse: float


def effects(arena):
    """Combat state on an authoritative arena or a role-only replay/test mirror."""
    return getattr(arena, 'boss_effects', None) or getattr(arena, 'big_boss', None)


def branch_supply(slots, branch_time, now, next_pulse):
    """Move a personal supply aura between world clocks without an extra pulse."""
    active = [s for s in slots if s.spec.compact_id in SUPPLY_LEVELS and s.uses and s.active_until > branch_time]
    if active:
        return SupplyAura(now + max(s.active_until for s in active) - branch_time,
                          max(SUPPLY_LEVELS[s.spec.compact_id] - 1 for s in active),
                          now + max(0., next_pulse - branch_time))
    return None


class Effects:
    """Temporary combat effects shared with FFA, independent of tickets and roles."""
    def __init__(self):
        self.impulses = {}
        self.blast_landings = {}
        self.traps = []
        self.next_trap = 1
        self.heal_waves = {}
        self.supply_auras = {}
        self.supply_bonuses = {}
        self.shields = {}
        self.next_shield = 1
        self.poison = {}

    def grant_shield(self, entity, now, duration):
        self.shields[entity] = RegeneratorShield(self.next_shield, now, now+duration)
        self.next_shield += 1

    def active_shield(self, entity, now):
        shield = self.shields.get(entity)
        return shield if shield is not None and shield.started <= now < shield.expires else None

    def take_shield(self, entity, now, *, ident=None):
        shield = self.active_shield(entity, now)
        if shield is None or (ident is not None and shield.ident != ident):
            return False
        del self.shields[entity]
        return True

    def vehicle_effects(self, entity):
        effects = []
        if entity in self.shields:
            shield = self.shields[entity]
            effects.append((1, 1, shield.started, shield.expires))
        poisons = self.poison.get(entity)
        if poisons:
            start = min(poison.started for poison in poisons.values())
            expires = max(poison.next_tick + (poison.remaining-1)*POISON_INTERVAL
                          for poison in poisons.values())
            effects.append((2, 2, start, expires))
        return tuple(effects)

    def pull(self, team, position, mass, *, now=None):
        return gravity_pull(self.traps, team, position, mass, now=now)


class BigBoss(Effects):
    def __init__(self, vehicles, seed, *, endless=False, bosses_per_team=1):
        if type(bosses_per_team) is not int or bosses_per_team < 1:
            raise ValueError('Big Boss requires at least one boss per team')
        rng = random.Random(seed + ':bosses')
        self.selected = {}
        self.bosses = set()
        for team in (1, 2):
            candidates = [v for v in vehicles.values() if v.team == team]
            humans = [v for v in candidates if v.account_id is not None]
            bots = [v for v in candidates if v.account_id is None]
            count = min(bosses_per_team, len(candidates))
            selected = rng.sample(humans, min(count, len(humans)))
            selected += rng.sample(bots, count-len(selected))
            self.bosses.update(vehicle.entity_id for vehicle in selected)
        self.lives = dict.fromkeys(self.bosses, LIVES)
        self.tickets = [] if endless else [TICKETS * bosses_per_team] * 2
        super().__init__()
        self._role_rng = random.Random(seed + ':minions')
        self.roles = {}
        self.levels = {}
        self.experience = {}
        for entity in sorted(vehicles):
            if entity not in self.bosses:
                self.assign_role(entity)

    def assign_role(self, entity):
        previous = self.roles.get(entity)
        choices = tuple(role for role in ROLE_ACTIVE if role != previous)
        self.roles[entity] = self.selected.get(entity) or self._role_rng.choice(choices)
        self.levels.setdefault(entity, 0)

    def advance_level(self, entity, damage, max_health):
        if entity not in self.roles:
            return False
        # Local progression pending the exact server thresholds. One level
        # per own max HP dealt, tracked across lives and role changes.
        progress = self.experience.get(entity, 0.) + damage / max_health
        self.experience[entity] = progress
        level = min(ROLE_LEVEL_COUNT - 1, int(progress))
        if level <= self.levels[entity]:
            return False
        self.levels[entity] = level
        return True

    def role_progress(self, entity, max_health):
        level = self.levels.get(entity, 0)
        if entity not in self.roles or level >= ROLE_LEVEL_COUNT - 1:
            return 0, 0
        current = round((self.experience.get(entity, 0.) - level) * max_health)
        return max(0, min(current, max_health - 1)), max_health

    def abilities(self, entity):
        if entity in self.bosses:
            return BOSS_BOOST, BLAST_WAVE.compact_id, MEGASHOT.compact_id
        role, level = self.roles[entity], self.levels[entity]
        if role == SUPPLIER:
            return (SUPPLY_HUD_ID,)
        cards = (((ROLE_PROVISION[role] + level) << 8) | 0xfd, ROLE_ACTIVE[role][level].compact_id)
        return (*cards, SHIELD_SPECS[level].compact_id) if role == REGENERATOR else cards

    def mobility(self, entity):
        return BOMB_MOBILITY[self.levels[entity]] if self.roles.get(entity) == BOMBER else 1.

    def damage_factor(self, entity):
        return 1. - TRAP_SHIELD[self.levels[entity]] if self.roles.get(entity) == GRAVITON else 1.

    def destroyed(self, vehicle):
        entity = vehicle.entity_id
        boss = entity in self.bosses
        self.impulses.pop(entity, None)
        self.blast_landings.pop(entity, None)
        if not self.tickets:
            return True
        self.tickets[vehicle.team-1] = max(0, self.tickets[vehicle.team-1] - (5 if boss else 1))
        if boss:
            self.lives[entity] -= 1
        return not boss or self.lives[entity] > 0

    def leading_team(self):
        first, second = self.tickets
        return 1 if first > second else 2 if second > first else 0


def graviton_center(world, vehicle_position, ray, distance, view=None):
    if view is None:
        start, direction = ray
        end = tuple(a + b * distance for a, b in zip(start, direction))
    else:
        start, target = view
        camera_offset = math.dist(start, vehicle_position)
        if camera_offset > distance:
            return None
        offset = tuple(b - a for a, b in zip(start, target))
        length = math.hypot(*offset)
        if length <= 1e-6:
            return None
        # The client often sends a point exactly on the collision surface.
        reach = min(length + .5, distance + camera_offset)
        end = tuple(a + v * reach / length for a, v in zip(start, offset))
    body, _, center = world.static_segment(start, end)
    if body is not None and (view is None or math.dist(vehicle_position, center) <= distance + .5):
        return tuple(center)
    return None


def gravity_pull(traps, team, position, mass, *, now=None):
    """Combine signed directions, then amplify overlapping allied fields."""
    dx = dz = strength = overlap = 0.
    for trap in traps:
        if trap.team == team:
            continue
        if now is not None and now < trap.activates_at:
            continue
        depth = TRAP_RADIUS[trap.level] - math.dist(trap.center, position)
        if depth <= 0.:
            continue
        x, z = trap.center[0]-position[0], trap.center[2]-position[2]
        distance = math.hypot(x, z)
        # Slow near the centre so the hull does not oscillate across it.
        speed = TRAP_MASS[trap.level] / 10. * min(1., distance / 4.)
        coverage = min(1., depth / TRAP_EDGE_WIDTH)
        speed *= coverage
        if distance > 0.:
            dx += speed * x / distance
            dz += speed * z / distance
        strength += speed
        overlap += coverage
    if not overlap:
        return None
    speed = min(TRAP_MAX_SPEED, strength * 1.7**max(0., overlap-1.) *
                min(1.5, math.sqrt(BLAST_REFERENCE_MASS / max(mass, 1.))))
    if not strength:
        return (0., 0.)
    return dx / strength * speed, dz / strength * speed


def blast_impulse(origin, position, mass, yaw, vehicle_class=None):
    dx, dy, dz = (target-source for source, target in zip(origin, position))
    distance = math.hypot(dx, dy, dz)
    if distance >= BLAST_RADIUS:
        return None
    horizontal = math.hypot(dx, dz)
    x, z = (dx/horizontal, dz/horizontal) if horizontal else (math.sin(yaw), math.cos(yaw))
    mass_factor = min(1.18, math.sqrt(BLAST_REFERENCE_MASS / max(mass, 1.)))
    speed = BLAST_BASE_SPEED * mass_factor * (1. - .70 * distance / BLAST_RADIUS)
    heavy = (vehicle_class == 'heavyTank'
             or vehicle_class not in ('lightTank', 'mediumTank') and mass >= 55000.)
    if heavy:
        speed *= 1.2
        return (x * speed, 0., z * speed), None
    # Light hulls carry much farther on a close hit. Keep rotation tied to
    # the original impulse so the extra range does not multiply tumble speed.
    spin = speed * .14
    if vehicle_class == 'lightTank':
        speed *= 2.45
        lift = .55
    else:
        speed *= 1.4
        lift = .42
    return (x * speed, speed * lift, z * speed), (z * spin, 0., -x * spin)
