"""Mad Games modifiers for the pinned Blitz build."""
from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path
import xml.etree.ElementTree as ET

import yaml

from .dvpl import read
from .consumables import ConsumableSpec, ConsumableState
from .vehicle_data import MAX_VEHICLE_TIER

MODE = 'mad_games'
CLIENT_GAME_MODE = 8
CLIENT_GAMEPLAY = b'arcade'
FUEL_ID = 24
HIGH_OCTANE = ConsumableSpec('afterburner_ability', FUEL_ID, (FUEL_ID << 8) | 0xfb,
                             15., 30., engine_factor=6., rotation_factor=1.60)
HIGH_OCTANE_LATERAL_GRIP = .30
DASH_ID = 21
ACCELERATOR = ConsumableSpec('dash', DASH_ID, (DASH_ID << 8) | 0xfb, 1.15, 15.)
CHAMELEON_ID = 25
CHAMELEON = ConsumableSpec('moonwalk', CHAMELEON_ID, (CHAMELEON_ID << 8) | 0xfb,
                           10., 45., engine_factor=4.)
CHAMELEON_SPEED_FACTOR = 1.4
DISCHARGE = ConsumableSpec('sacrifice', 22, (22 << 8) | 0xfb, 20., 35.)
DISCHARGE_HP_COST = .10
DISCHARGE_DAMAGE = 1.50
URANIUM_SHIELD = ConsumableSpec('shield', 23, (23 << 8) | 0xfb, 0., 15.)
SHIELD_THRESHOLD = .05
SHIELD_DAMAGE = .70
IRRADIATOR = ConsumableSpec('hunters_mark', 26, (26 << 8) | 0xfb, 10., 30.)
IRRADIATED_MODIFIER = 59
IRRADIATED_EFFECT = 4
IRRADIATED_DAMAGE = 1.60
COORDINATOR = 'coordinator'
SABOTEUR = 'saboteur'
SPOT_RETENTION = 10.
SABOTEUR_RETENTION_FACTOR = .015
OBSERVATION_WARNING_DELAY = 3.
SABOTEUR_WARNING_DELAY = .15
PROXIMITY_RANGE = 50.
COORDINATOR_MODIFIER = 52
COORDINATOR_RADIUS = 50.
COORDINATOR_BONUS = .20
COORDINATOR_LIMIT = 3
REFLECTOR = ConsumableSpec('reflectionAbility', 75, (75 << 8) | 0xfb, 12., 50.)
REFLECTOR_MODIFIER = 174
REFLECTED_DAMAGE = .35
TOXIC_STARE = 'toxic_stare'
TOXIC_STARE_MODIFIER = 175
REVENGE_DAMAGE = 1.20
REVENGE_DURATION = 30.
ACTIVE_SPECS = (HIGH_OCTANE, ACCELERATOR, CHAMELEON, DISCHARGE, IRRADIATOR, REFLECTOR)
SENSE_BOOST_FX = (HIGH_OCTANE, ACCELERATOR)
DASH_VELOCITY_BOOST = 50. / ACCELERATOR.duration
DASH_RAM_DAMAGE_FACTOR = .15
RAM_BLAST_MIN_CLOSING_SPEED = 32.  # metres per second along the contact normal
RAM_BLAST_MIN_ENERGY = 4_000_000.  # joules absorbed by the destroyed hull
RAM_BLAST_RADIUS = 18.
RAM_BLAST_SPEED = 16.
RAM_TURRET_LIFETIME = 8.
RAM_TURRET_ENTITY_BASE = 1 << 28
SPEED_FACTOR = 3.
TERRAIN_RESISTANCE_FACTOR = .4
HIGH_OCTANE_CHASSIS_HEALTH = 15.
RAM_OUTGOING = 1.65
RAM_INCOMING = .30
RAMMER = 'rammer'
REGENERATOR = 'armor_regenerator'
LIFESTEAL = .25
ALLY_HEAL = .60
HEALING_SHELLS = frozenset(('ARMOR_PIERCING', 'HIGH_EXPLOSIVE'))
# Raw IDs in the pinned common/provisions/madgames.xml.
PASSIVE_PROVISIONS = {
    REGENERATOR: 23,
    RAMMER: 24,
    COORDINATOR: 25,
    SABOTEUR: 26,
    TOXIC_STARE: 114,
}
REGENERATOR_EFFECT = (PASSIVE_PROVISIONS[REGENERATOR] << 8) | 0xfd


@dataclass(frozen=True)
class RamTurret:
    entity: int
    launched_at: float
    origin: tuple[float, float, float]
    landing: tuple[float, float, float]
    yaw: float
    pitch: float
    roll: float

    def pose_at(self, at):
        fraction = min(1., max(0., (at - self.launched_at) / 2.1))
        x, y, z = (a + (b - a) * fraction for a, b in zip(self.origin, self.landing))
        height = 24. * fraction * (1. - fraction)
        # End with the turret on its side after a full roll in flight.
        eased = fraction * (2. - fraction)
        return ((x, y + height, z), self.yaw + math.pi * eased,
                self.pitch * (1. - eased), self.roll + 2.5 * math.pi * eased)


@dataclass(frozen=True)
class Irradiated:
    team: int
    start: float
    end: float
    source: int | None = None


def irradiation_effects(mark):
    if mark is None:
        return ()
    # VehicleClientEffect.huntersMarkEffect, stable key on the marked vehicle.
    return ((IRRADIATED_EFFECT, IRRADIATED_EFFECT, mark.start, mark.end),)


@lru_cache(maxsize=4)
def _role_abilities(game):
    path = game/'Data/XML/item_defs/vehicles/common/combat_roles.yaml.dvpl'
    return {role: tuple(data['default_abilities']) for role, data in yaml.safe_load(read(path)).items()}


@lru_cache(maxsize=80)
def _vehicle_roles(game, nation, mode):
    path = game/'Data/XML/item_defs/vehicles'/nation/'list.xml.dvpl'
    return {item.tag: role.strip() for item in ET.fromstring(read(path))
            if (role := item.findtext(f'combatRole/{mode}'))}


def vehicle_abilities(game, definition, *, mode='arcade'):
    if game is None or definition is None:
        return ()
    path = Path(game)
    try:
        role = _vehicle_roles(path, definition.nation, mode).get(definition.name)
        return _role_abilities(path).get(role, ())
    except (OSError, ET.ParseError, yaml.YAMLError, ValueError):
        return ()


def install_ability(vehicle, vehicle_class, game=None, *, cooldown_limit=None):
    # Keep the first three loadout slots in their stock positions.
    slots = tuple(slot for slot in vehicle.consumables
                  if slot is None or (slot.spec not in ACTIVE_SPECS and slot.spec is not URANIUM_SHIELD))
    # The stock arcade catalog assigns roles even below the shared V–X
    # vehicle filter in the Mad Games consumables and provisions.
    tier = getattr(vehicle.definition, 'tier', None)
    if tier is not None and not 5 <= tier <= MAX_VEHICLE_TIER:
        vehicle.consumables = slots
        vehicle.mad_passive = None
        return
    light = vehicle_class == 'lightTank'
    abilities = vehicle_abilities(game, vehicle.definition)
    spec = next((item for item in ACTIVE_SPECS if item.tag in abilities),
                ACCELERATOR if light else HIGH_OCTANE)
    if abilities:
        vehicle.mad_passive = next((passive for tag, passive in (
            ('ramming_damage', RAMMER), ('lifesteal_heal', REGENERATOR),
            ('ally_buff', COORDINATOR), ('revengeAbility', TOXIC_STARE),
            ('stealth', SABOTEUR)) if tag in abilities), None)
    else:
        vehicle.mad_passive = REGENERATOR if light else RAMMER
    vehicle.consumables = slots + (None,) * max(0, 3-len(slots)) + (ConsumableState(spec, cooldown_limit=cooldown_limit),)
    if URANIUM_SHIELD.tag in abilities:
        vehicle.consumables += (ConsumableState(URANIUM_SHIELD, cooldown_limit=cooldown_limit),)


def has_passive(vehicle, role):
    return (getattr(vehicle, 'mad_passive', None) == role
            or role in getattr(vehicle, 'sense_mad_passives', ()))


def concealed(vehicle, viewer_team):
    if viewer_team == vehicle.team:
        return False
    if getattr(vehicle, 'mad_cloaked', False):
        return True
    individual = getattr(vehicle, 'sense_spotted_by', None)
    if individual is not None:
        return viewer_team not in individual
    return getattr(vehicle, 'mad_unspotted', False)


def visible_teams(vehicle):
    """Freeze the audience for an event produced before the next spotting pass."""
    if not concealed(vehicle, None):
        return None
    individual = getattr(vehicle, 'sense_spotted_by', None)
    return (vehicle.team, *sorted(individual)) if individual and not vehicle.mad_cloaked else (vehicle.team,)


def view_range(vehicle):
    radius = getattr(vehicle.definition, 'view_range', 250.)
    return radius * (1. + vehicle.mad_coordinator_allies * COORDINATOR_BONUS)


def irradiator_state(vehicle):
    return next((slot for slot in vehicle.consumables if slot and slot.spec is IRRADIATOR), None)


def dash_velocity(flags, yaw):
    speed = -DASH_VELOCITY_BOOST if flags & 2 and not flags & 1 else DASH_VELOCITY_BOOST
    return speed, math.sin(yaw) * speed, math.cos(yaw) * speed


def ground_dash(motion, slides, dx, dz):
    vx, vy, vz = motion.velocity
    motion.velocity = vx + dx, vy, vz + dz
    for slide in slides:
        if slide is not None:
            vx, vz = slide.velocity
            slide.velocity = vx + dx, vz + dz


def active(vehicle, spec, now):
    return any(slot and slot.spec is spec and slot.uses and slot.activated_at <= now < slot.active_until
               for slot in vehicle.consumables)


def discharge_factor(vehicle, at):
    return DISCHARGE_DAMAGE if active(vehicle, DISCHARGE, at) else 1.


def track_damage(vehicle, damage, at):
    # Store track HP in base units across the temporary chassis HP bonus.
    # Hits still accumulate; entering or leaving the window does not repair a track.
    return damage / HIGH_OCTANE_CHASSIS_HEALTH if active(vehicle, HIGH_OCTANE, at) else damage


def charge_shield(vehicle, at):
    for slot in vehicle.consumables:
        if slot and slot.spec is URANIUM_SHIELD:
            slot.start_cooldown(at, slot.spec.cooldown)
