"""Voidbreaker (VB-01 / 0x207) unique mechanics: Tandem Salvo and frontal APS."""
from __future__ import annotations

import dataclasses
import math

from .consumables import ACTIVE
from .sense_leakage.custom_audio import wwise_id
from .sense_leakage.media import Media, Mount, Sound

VEHICLE_NAME = 'Oth_Voidbreaker'
VEHICLE_FULL_NAME = 'other:Oth_Voidbreaker'
CAMO_0X207_ID = 5207

# Custom Wwise bank packaged inside Voidbreaker-v1.1-11.22.sbpack
BANK = wwise_id('Solbreaker_Voidbreaker')
EV_SALVO_PREP = wwise_id('SB_VB01_Salvo_Prep')
EV_SHOT_TANDEM_2ND = wwise_id('SB_VB01_Shot_Tandem_2nd')
EV_SHOT_SINGLE_3D = wwise_id('SB_VB01_Shot_Single_3D')
EV_APS_BASE = wwise_id('SB_VB01_APS_Base')
EV_APS_BITFLIP = wwise_id('SB_VB01_APS_BitFlip')
EV_APS_BASE_3D = wwise_id('SB_VB01_APS_Base_3D')
EV_APS_BITFLIP_3D = wwise_id('SB_VB01_APS_BitFlip_3D')

# Tandem Salvo consumable ability (dedicated free native active-slot id=32 in wotblitz.exe)
TANDEM_TAG = 'tandemSalvo'
TANDEM_IDENT = 32
TANDEM_COOLDOWN = 38.0
TANDEM_PREP_MS = 1940
TANDEM_DELAY = 0.30
TANDEM_FIRST_DAMAGE_SCALE = 400.0 / 480.0
TANDEM_SECOND_DAMAGE_SCALE = 600.0 / 480.0
TANDEM_SECOND_PEN_BONUS = 1.20

# Built-in frontal APS
APS_MAX_CHARGES = 2
APS_COOLDOWN = 40.0
APS_FRONT_DOT = 0.35  # ~±70° frontal arc
APS_BASE_DAMAGE_FACTOR = 0.50
APS_BITFLIP_HEAL_FACTOR = 0.25
APS_BITFLIP_REFLECT_FACTOR = 0.50
APS_SHELL_KINDS = frozenset(('HOLLOW_CHARGE', 'HIGH_EXPLOSIVE'))


def is_voidbreaker(vehicle) -> bool:
    defn = getattr(vehicle, 'definition', None)
    if defn is None:
        return False
    name = getattr(defn, 'name', '')
    nation = getattr(defn, 'nation', '')
    return name == VEHICLE_FULL_NAME or (name == VEHICLE_NAME and nation in ('', 'other'))


def is_0x207(vehicle) -> bool:
    if not is_voidbreaker(vehicle):
        return False
    camo = int(getattr(vehicle, 'camouflage', 0) or 0)
    return camo == CAMO_0X207_ID or (camo >> 8) == CAMO_0X207_ID


def active_tandem_state(vehicle, now: float):
    """Return the active Tandem Salvo ConsumableState on Voidbreaker if ACTIVE, else None."""
    if not is_voidbreaker(vehicle):
        return None
    for state in getattr(vehicle, 'consumables', ()):
        if state is not None and state.spec.tag == TANDEM_TAG and state.state_at(now).state == ACTIVE:
            return state
    return None


def _ensure_media(arena):
    if arena.sense_media is None:
        arena.sense_media = Media()
    return arena.sense_media


def play_salvo_prep(arena, vehicle, now: float):
    if not getattr(arena, 'started', False):
        return None
    media = _ensure_media(arena)
    sound = Sound(
        BANK, EV_SALVO_PREP,
        mount=Mount.HULL, gain=1.6, spatial=False,
        clip_duration_ms=TANDEM_PREP_MS, owner_only=True,
    )
    return media.cue(arena, owner=vehicle, sounds=(sound,), duration_ms=TANDEM_PREP_MS + 120, now=now)


def stop_salvo_prep(arena, vehicle) -> None:
    handle = getattr(vehicle, 'tandem_prep_cue', None)
    if handle is not None and arena.sense_media is not None:
        arena.sense_media.stop(arena, handle)
    vehicle.tandem_prep_cue = None


def play_tandem_second_audio(arena, vehicle, now: float) -> None:
    if not getattr(arena, 'started', False):
        return
    media = _ensure_media(arena)
    # 2nd shot plays native recoil/muzzle FX + 1p/3p gun audio via DUPLET_SHOOTING;
    # layer the personal concussion tail only for the VB-01 player.
    owner_sound = Sound(
        BANK, EV_SHOT_TANDEM_2ND,
        mount=Mount.HULL, gain=1.6, spatial=False,
        clip_duration_ms=5040, owner_only=True,
    )
    media.cue(arena, owner=vehicle, sounds=(owner_sound,), duration_ms=5200, now=now)


def play_aps_audio(arena, vehicle, now: float, *, bitflip: bool) -> None:
    if not getattr(arena, 'started', False):
        return
    media = _ensure_media(arena)
    owner_event = EV_APS_BITFLIP if bitflip else EV_APS_BASE
    remote_event = EV_APS_BITFLIP_3D if bitflip else EV_APS_BASE_3D
    dur = 1200 if bitflip else 1000
    owner_sound = Sound(
        BANK, owner_event,
        mount=Mount.HULL, gain=2.6, spatial=False,
        clip_duration_ms=dur, owner_only=True,
    )
    remote_sound = Sound(
        BANK, remote_event,
        mount=Mount.HULL, gain=2.2, spatial=True,
        clip_duration_ms=dur, exclude_owner=True,
    )
    media.cue(arena, owner=vehicle, sounds=(owner_sound, remote_sound), duration_ms=dur + 150, now=now)


def boosted_penetration_shell(shell):
    """Return a copy of shell with +20% penetration."""
    first, last = shell.penetration
    return dataclasses.replace(
        shell,
        penetration=(first * TANDEM_SECOND_PEN_BONUS, last * TANDEM_SECOND_PEN_BONUS),
    )


def aps_in_frontal_arc(target, incoming_direction) -> bool:
    """True if the projectile arrives from the vehicle's frontal ~±70° arc."""
    if incoming_direction is None:
        return True
    dx, _, dz = incoming_direction
    horiz = math.hypot(dx, dz)
    if horiz < 1e-6:
        return False
    # Vector pointing FROM target TOWARD the incoming projectile source.
    to_src_x = -dx / horiz
    to_src_z = -dz / horiz
    hull_yaw = target.pose.yaw
    turret_yaw = hull_yaw + getattr(target.gun, 'yaw', 0.0)
    for yaw in (hull_yaw, turret_yaw):
        fx, fz = math.sin(yaw), math.cos(yaw)
        if fx * to_src_x + fz * to_src_z >= APS_FRONT_DOT:
            return True
    return False


@dataclasses.dataclass(frozen=True)
class APSOutcome:
    mode: str  # 'base' | 'deflect' | 'heal' | 'reflect'
    bitflip: bool
    result: object
    heal_amount: int = 0
    reflect_amount: int = 0
    deflect_direction: tuple[float, float, float] | None = None


def try_aps(arena, target, shooter, shell, event, result, *, direct: bool) -> APSOutcome | None:
    """Evaluate Voidbreaker's built-in frontal APS against HEAT/HE/ATGM."""
    if not is_voidbreaker(target) or not target.alive:
        return None
    if shell is None or (shell.kind not in APS_SHELL_KINDS and shell.missile is None):
        return None
    if result.damage <= 0:
        return None
    if target.aps_charges <= 0 or event.at < target.aps_cooldown_until:
        return None
    if not aps_in_frontal_arc(target, event.direction):
        return None

    target.aps_charges -= 1
    target.aps_cooldown_until = event.at + APS_COOLDOWN
    bitflip = is_0x207(target)

    if not bitflip:
        reduced = int(result.damage * APS_BASE_DAMAGE_FACTOR + 0.5) if result.damage > 0 else 0
        new_result = dataclasses.replace(result, damage=reduced)
        return APSOutcome('base', False, new_result)

    # Legendary Voidbreaker 0x207 — Bit-Flip APS
    roll = arena.rng.random()
    zero_result = dataclasses.replace(result, outcome='not_penetrated', damage=0)
    if roll < (1.0 / 3.0):
        # Deflect upward/sideways into the sky
        dx, _, dz = event.direction if event.direction is not None else (0.0, 0.0, 1.0)
        ux, uy, uz = -dx * 0.35 + 0.25, 0.90, -dz * 0.35 - 0.15
        norm = max(1e-6, math.sqrt(ux * ux + uy * uy + uz * uz))
        return APSOutcome('deflect', True, zero_result, deflect_direction=(ux / norm, uy / norm, uz / norm))
    if roll < (2.0 / 3.0):
        heal = max(1, int(shell.damage * APS_BITFLIP_HEAL_FACTOR + 0.5))
        return APSOutcome('heal', True, zero_result, heal_amount=heal)
    reflect_factor = 1.0 if getattr(arena, 'sense_match', None) is not None else APS_BITFLIP_REFLECT_FACTOR
    reflect = max(1, int(shell.damage * reflect_factor + 0.5))
    return APSOutcome('reflect', True, zero_result, reflect_amount=reflect)
