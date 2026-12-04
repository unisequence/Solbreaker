"""Banhammer, the heavy area-slam melee item in Sense Leakage."""
import math

from ..consumables import ConsumableSpec
from . import items
from .ability import Ability
from .clapper import _kick
from .custom_audio import wwise_id

MODEL, RING, BURST, PILLAR = range(430, 434)
BANK = wwise_id('Solbreaker_Banhammer')
EQUIP, USE, HIT = map(wwise_id, ('SB_Banhammer_Equip', 'SB_Banhammer_Use', 'SB_Banhammer_Hit'))
DIRECT_REACH = 3.2
STRIKE_DISTANCE = 2.4
INNER_RADIUS = 2.6
SLAM_RADIUS = 14.0
DIRECT_DAMAGE = 700
MIN_DAMAGE = 120


def _break_tracks(arena, target, at):
    tracks = getattr(target, 'tracks', None)
    if not tracks or not target.alive or getattr(target, 'sandbox_god_mode', False):
        return
    for part, track in tracks.items():
        if not track.health:
            continue
        before = track.broken, track.critical
        track.damage(track.health, at)
        if before != (track.broken, track.critical):
            arena._module_changed(target, part, 13 if track.broken else 12, at,
                                  track_just_broke=track.broken and not before[0])


def _impact_point(use):
    hit = use.raycast(DIRECT_REACH)
    if hit is not None:
        return tuple(map(float, hit.point)), hit.target
    origin = use.origin()
    forward = use.arena.shot_ray(use.vehicle)[1]
    px = origin[0] + forward[0] * STRIKE_DISTANCE
    pz = origin[2] + forward[2] * STRIKE_DISTANCE
    terrain = getattr(use.arena, 'terrain', None)
    ground_y = float(terrain.height(px, pz)) if terrain is not None else float(origin[1] - .8)
    # Keep ground slams on bridges/decks from snapping far below the vehicle.
    impact_y = max(ground_y, float(origin[1]) - 1.8)
    return (float(px), impact_y, float(pz)), None


def _falloff_ratio(distance, *, direct=False):
    if direct or distance <= INNER_RADIUS:
        return 1.
    return max(0., min(1., 1. - (distance - INNER_RADIUS) / (SLAM_RADIUS - INNER_RADIUS)))


def _damage_for_distance(distance, *, direct=False):
    ratio = _falloff_ratio(distance, direct=direct)
    return round(MIN_DAMAGE + (DIRECT_DAMAGE - MIN_DAMAGE) * ratio)


def _slam(use):
    from .media import Keyframe, Sound, Visual

    arena, actor = use.arena, use.vehicle
    center, direct_target = _impact_point(use)
    # Emit the native blast and custom VFX right at the hammer impact point.
    arena.emit('uprising_inferno_fx', actor.entity_id, point=center)
    media = getattr(arena, 'sense_media', None)
    if media is not None:
        floor = (center[0], center[1] + .35, center[2])
        media.cue(arena, now=use.now, duration_ms=960, visual=Visual(PILLAR, (
                Keyframe(position=floor, scale=(.9, .9, .2), opacity=.95),
                Keyframe(120, floor, scale=(1.7, 1.7, 1.45), opacity=.90),
                Keyframe(450, floor, scale=(2.0, 2.0, 1.6), opacity=.55),
                Keyframe(920, floor, scale=(2.4, 2.4, 1.7), opacity=0.))),
                sounds=(Sound(BANK, HIT, position=floor, gain=1.0, clip_duration_ms=950),))
        media.cue(arena, now=use.now, duration_ms=680, visual=Visual(RING, (
                Keyframe(position=floor, scale=(.6,) * 3),
                Keyframe(180, floor, scale=(9.0,) * 3),
                Keyframe(650, floor, scale=(14.5,) * 3, opacity=0.))))
        media.cue(arena, now=use.now, duration_ms=520, visual=Visual(BURST, (
                Keyframe(position=(floor[0], floor[1] + .6, floor[2]), scale=(.6,) * 3),
                Keyframe(180, (floor[0], floor[1] + 1.0, floor[2]), rotation=(.15, .9, .2), scale=(7.4,) * 3),
                Keyframe(500, (floor[0], floor[1] + .8, floor[2]), scale=(9.2,) * 3, opacity=0.))))

    # Pure spherical area around the impact point: penetrates walls/cover.
    targets = use.area(SLAM_RADIUS, center=center, visible_only=False)
    if direct_target is not None and direct_target not in targets:
        targets = (direct_target, *targets)
    if not targets:
        return False
    cx, _, cz = center
    for target in targets:
        direct = target is direct_target
        distance = 0. if direct else math.dist(center, target.pose.position)
        ratio = _falloff_ratio(distance, direct=direct)
        damage = _damage_for_distance(distance, direct=direct)
        tx, _, tz = target.pose.position
        dx, dz = tx - cx, tz - cz
        horiz = math.hypot(dx, dz)
        if horiz < .01:
            fx, _, fz = arena.shot_ray(actor)[1]
            flen = max(.01, math.hypot(fx, fz))
            nx, nz = fx / flen, fz / flen
        else:
            nx, nz = dx / horiz, dz / horiz
        kick_scale = .45 + .55 * ratio
        _kick(arena, target,
              (nx * 26. * kick_scale, 18. * kick_scale, nz * 26. * kick_scale),
              (nz * 1.25 * kick_scale, .70 * kick_scale, -nx * 1.25 * kick_scale))
        arena._damage_health(target, damage, actor.entity_id, use.now, shell_hit=False)
        _break_tracks(arena, target, use.now)
    return True


def _equip(use):
    from .media import Mount, Sound

    media = getattr(use.arena, 'sense_media', None)
    if media is not None:
        media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=660,
                  sounds=(Sound(BANK, EQUIP, mount=Mount.MUZZLE, position=(0., 0., 1.4),
                                gain=.75, clip_duration_ms=620),))


def _fire(use):
    from .media import Mount, Sound

    media = getattr(use.arena, 'sense_media', None)
    if media is not None:
        media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=360,
                  sounds=(Sound(BANK, USE, mount=Mount.MUZZLE, position=(0., 0., 1.4),
                                gain=.92, clip_duration_ms=340),))


def _bot_wants(use, target):
    if target is None or math.dist(use.vehicle.pose.position, target.pose.position) > 16.:
        return False
    center, direct = _impact_point(use)
    return direct is not None or bool(use.area(SLAM_RADIUS, center=center, visible_only=True))


ITEM = items.Item(246, items.Attachment(MODEL, items.Mount.MUZZLE, position=(0., 0., -.06)),
                  _slam, windup=.25, duration=.54, reload=2.8, animation=4,
                  bot_wants=_bot_wants, on_equip=_equip, on_fire=_fire,
                  mobility=items.Mobility(engine=1.35, speed=1.18, traverse=1.25))
BANHAMMER_ABILITY = Ability(
    ConsumableSpec('banhammer', ITEM.ident, (ITEM.ident << 8) | 0xfb, 0., round(ITEM.duration + ITEM.reload, 2)),
    '~res:/SolbreakerBanhammer/icon', 'Local/Sense/Banhammer/Name', item=ITEM)
