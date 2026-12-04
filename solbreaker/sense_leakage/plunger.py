"""Plunger (Yoink), the long-range pull item in Sense Leakage (slot 8)."""
import math

from ..consumables import ConsumableSpec
from . import items
from .ability import Ability
from .clapper import _kick
from .custom_audio import wwise_id

MODEL, RING, POP = range(440, 443)
BANK = wwise_id('Solbreaker_Plunger')
EQUIP, USE, HIT = map(wwise_id, ('SB_Plunger_Equip', 'SB_Plunger_Use', 'SB_Plunger_Hit'))
REACH = 75.0
AIM_CONE_RAD = 0.015
DAMAGE = 90


def _trace_target(use, forward):
    origin = use.origin()
    hit = use.raycast(REACH, origin=origin, direction=forward)
    if hit is not None:
        return hit
    x, y, z = forward
    horiz = math.hypot(x, z)
    right = (z / horiz, 0., -x / horiz) if horiz else (1., 0., 0.)
    up = (y * right[2], horiz, -y * right[0])
    hits = []
    for step in range(8):
        angle = step * math.pi / 4.
        lateral, vertical = AIM_CONE_RAD * math.cos(angle), AIM_CONE_RAD * math.sin(angle)
        direction = tuple(a + lateral * r + vertical * u for a, r, u in zip(forward, right, up))
        candidate = use.raycast(REACH, origin=origin, direction=direction)
        if candidate is not None:
            hits.append(candidate)
    return min(hits, key=lambda item: math.dist(origin, item.point), default=None)


def _yoink(use):
    from .media import Keyframe, Mount, Sound, Visual

    arena, actor = use.arena, use.vehicle
    forward = arena.shot_ray(actor)[1]
    hit = _trace_target(use, forward)
    if hit is None:
        return False
    target = hit.target
    ax, ay, az = actor.pose.position
    tx, ty, tz = target.pose.position
    dx, dz = ax - tx, az - tz
    horiz = max(.01, math.hypot(dx, dz))
    nx, nz = dx / horiz, dz / horiz
    # Pull campers off ridges with a noticeable tumble without cross-map orbit launches.
    pull_speed = min(38., max(20., horiz * .85))
    lift = min(15., max(8.5, 8. + horiz * .10 + max(0., ay - ty) * .4))
    _kick(arena, target, (nx * pull_speed, lift, nz * pull_speed),
          (nz * 1.25, 1.05, -nx * 1.25))
    arena._damage_health(target, DAMAGE, actor.entity_id, use.now, shell_hit=False)
    media = getattr(arena, 'sense_media', None)
    if media is not None:
        origin = use.origin()
        pos = tuple(map(float, hit.point))
        yaw = math.atan2(pos[0] - origin[0], pos[2] - origin[2])
        # Flying plunger zipping out to stick on the victim, plus suction pop & ring.
        media.cue(arena, now=use.now, duration_ms=420, visual=Visual(MODEL, (
                Keyframe(position=origin, rotation=(0., yaw, 0.), scale=(1.1,) * 3),
                Keyframe(120, pos, rotation=(0., yaw, 0.), scale=(1.35,) * 3),
                Keyframe(320, pos, rotation=(0., yaw, 0.), scale=(1.25,) * 3, opacity=.9),
                Keyframe(400, pos, rotation=(0., yaw, 0.), scale=(.5,) * 3, opacity=0.)),
                Mount.WORLD))
        media.cue(arena, now=use.now, duration_ms=740, visual=Visual(POP, (
                Keyframe(position=pos, scale=(.4,) * 3),
                Keyframe(160, pos, rotation=(.2, 1.1, .3), scale=(4.2,) * 3),
                Keyframe(580, pos, scale=(5.8,) * 3, opacity=0.))),
                sounds=(Sound(BANK, HIT, position=pos, gain=1.0, clip_duration_ms=697),))
        media.cue(arena, now=use.now, duration_ms=480, visual=Visual(RING, (
                Keyframe(position=pos, scale=(.3,) * 3),
                Keyframe(170, pos, scale=(3.6,) * 3),
                Keyframe(450, pos, scale=(5.6,) * 3, opacity=0.))))
    return True


def _equip(use):
    from .media import Mount, Sound

    media = getattr(use.arena, 'sense_media', None)
    if media is not None:
        media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=380,
                  sounds=(Sound(BANK, EQUIP, mount=Mount.MUZZLE, position=(0., 0., 1.4),
                                gain=.70, clip_duration_ms=340),))


def _fire(use):
    from .media import Mount, Sound

    media = getattr(use.arena, 'sense_media', None)
    if media is not None:
        media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=280,
                  sounds=(Sound(BANK, USE, mount=Mount.MUZZLE, position=(0., 0., 1.4),
                                gain=.88, clip_duration_ms=260),))


def _bot_wants(use, target):
    if target is None:
        return False
    dist = math.dist(use.vehicle.pose.position, target.pose.position)
    if not 12. <= dist <= REACH:
        return False
    hit = use.raycast(REACH)
    return hit is not None and hit.target is target


ITEM = items.Item(245, items.Attachment(MODEL, items.Mount.MUZZLE, position=(0., 0., -.04)),
                  _yoink, windup=.08, duration=.34, reload=9.0, animation=2,
                  bot_wants=_bot_wants, on_equip=_equip, on_fire=_fire,
                  mobility=items.Mobility(engine=1.25, speed=1.12, traverse=1.20))
PLUNGER_ABILITY = Ability(
    ConsumableSpec('plunger', ITEM.ident, (ITEM.ident << 8) | 0xfb, 0., round(ITEM.duration + ITEM.reload, 2)),
    '~res:/SolbreakerPlunger/icon', 'Local/Sense/Plunger/Name', item=ITEM)
