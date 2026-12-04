"""Megaphone, the wide-cone sonic knockback item in Sense Leakage (slot 8)."""
import math

from ..consumables import ConsumableSpec
from . import items
from .ability import Ability
from .clapper import _kick
from .custom_audio import wwise_id

MODEL, WAVE, SHOCK = range(460, 463)
BANK = wwise_id('Solbreaker_Megaphone')
EQUIP, BLAST = map(wwise_id, ('SB_Megaphone_Equip', 'SB_Megaphone_Blast'))
RANGE = 38.0
CLOSE_BUBBLE = 6.0
CONE_COS = 0.87  # ~29.5 deg half-angle
DAMAGE = 40


def _cone_targets(use, origin, forward):
    fx, fy, fz = forward
    flen = max(1e-6, math.hypot(fx, fy, fz))
    fx, fy, fz = fx / flen, fy / flen, fz / flen
    hits = []
    for target in use.area(RANGE, center=origin, visible_only=False):
        tx, ty, tz = target.pose.position
        dx, dy, dz = tx - origin[0], ty + .8 - origin[1], tz - origin[2]
        dist = math.hypot(dx, dy, dz)
        if dist <= CLOSE_BUBBLE:
            hits.append((dist, target))
            continue
        if (dx * fx + dy * fy + dz * fz) / dist >= CONE_COS:
            hits.append((dist, target))
    return tuple(hits)


def _blast(use):
    from .media import Keyframe, Mount, Sound, Visual

    arena, actor = use.arena, use.vehicle
    origin = use.origin()
    forward = arena.shot_ray(actor)[1]
    fx, fy, fz = forward
    hlen = max(.01, math.hypot(fx, fz))
    hx, hz = fx / hlen, fz / hlen
    yaw = math.atan2(fx, fz)

    media = getattr(arena, 'sense_media', None)
    if media is not None:
        mouth = (float(origin[0] + fx * 1.6), float(origin[1] + fy * 1.6), float(origin[2] + fz * 1.6))
        # Dedicated blast audio cue so the full 1.9s scream always plays cleanly.
        media.cue(arena, now=use.now, duration_ms=1950,
                  sounds=(Sound(BANK, BLAST, position=mouth, gain=1.20, clip_duration_ms=1900),))
        # Three staggered expanding supersonic wavefronts flying downrange.
        for reach, dur_ms, mid_s, end_s in (
            (22., 420, 3.6, 7.2),
            (31., 540, 4.4, 8.8),
            (38., 660, 5.2, 10.2),
        ):
            mid = (float(origin[0] + fx * (reach * .42)),
                   float(origin[1] + fy * (reach * .42)),
                   float(origin[2] + fz * (reach * .42)))
            end = (float(origin[0] + fx * reach),
                   float(origin[1] + fy * reach),
                   float(origin[2] + fz * reach))
            media.cue(arena, now=use.now, duration_ms=dur_ms,
                      visual=Visual(WAVE, (
                          Keyframe(position=mouth, rotation=(0., yaw, 0.), scale=(.85,) * 3, opacity=.92),
                          Keyframe(dur_ms // 3, mid, rotation=(0., yaw, 0.), scale=(mid_s,) * 3, opacity=.72),
                          Keyframe(dur_ms - 30, end, rotation=(0., yaw, 0.), scale=(end_s,) * 3, opacity=0.),
                      ), Mount.WORLD))
        terrain = getattr(arena, 'terrain', None)
        floor_y = float(terrain.height(origin[0] + hx * 3.5, origin[2] + hz * 3.5) + .35) if terrain is not None else float(origin[1] - .8)
        floor = (float(origin[0] + hx * 3.5), floor_y, float(origin[2] + hz * 3.5))
        media.cue(arena, now=use.now, duration_ms=820, visual=Visual(SHOCK, (
                Keyframe(position=floor, scale=(.8, .8, .5), opacity=.12),
                Keyframe(220, floor, scale=(4.8, 4.8, 2.2), opacity=.85),
                Keyframe(780, (floor[0] + hx * 2.5, floor[1] + .5, floor[2] + hz * 2.5),
                         scale=(8.2, 8.2, 3.2), opacity=0.))))

    targets = _cone_targets(use, origin, forward)
    if not targets:
        return False
    for dist, target in targets:
        ratio = max(0., min(1., 1. - dist / RANGE))
        push = 24. + 20. * ratio
        lift = 9.5 + 6.5 * ratio
        tx, _, tz = target.pose.position
        dx, dz = tx - origin[0], tz - origin[2]
        d_horiz = math.hypot(dx, dz)
        nx, nz = (dx / d_horiz, dz / d_horiz) if d_horiz > .5 else (hx, hz)
        _kick(arena, target, (nx * push, lift, nz * push),
              (nz * (1.1 + .7 * ratio), 1.4 * (.6 + .4 * ratio), -nx * (1.1 + .7 * ratio)))
        arena._damage_health(target, DAMAGE, actor.entity_id, use.now, shell_hit=False)
    return True


def _equip(use):
    from .media import Mount, Sound

    media = getattr(use.arena, 'sense_media', None)
    if media is not None:
        media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=400,
                  sounds=(Sound(BANK, EQUIP, mount=Mount.MUZZLE, position=(0., 0., 1.0),
                                gain=.70, clip_duration_ms=360),))


def _bot_wants(use, target):
    if target is None or math.dist(use.vehicle.pose.position, target.pose.position) > RANGE:
        return False
    return bool(_cone_targets(use, use.origin(), use.arena.shot_ray(use.vehicle)[1]))


ITEM = items.Item(252, items.Attachment(MODEL, items.Mount.MUZZLE, position=(0., 0., -.04)),
                  _blast, windup=.08, duration=.36, reload=7.5, animation=2,
                  bot_wants=_bot_wants, on_equip=_equip,
                  mobility=items.Mobility(engine=1.20, speed=1.10, traverse=1.18))
MEGAPHONE_ABILITY = Ability(
    ConsumableSpec('megaphone', ITEM.ident, (ITEM.ident << 8) | 0xfb, 0., round(ITEM.duration + ITEM.reload, 2)),
    '~res:/SolbreakerMegaphone/icon', 'Local/Sense/Megaphone/Name', item=ITEM)
