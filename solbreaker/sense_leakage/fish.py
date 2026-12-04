"""Fish, the spammable low-damage knockback melee item in Sense Leakage."""
import math

from ..consumables import ConsumableSpec
from . import items
from .ability import Ability
from .clapper import _contact, _kick
from .custom_audio import wwise_id

MODEL, RING, SPLASH, BUBBLE = range(420, 424)
BANK = wwise_id('Solbreaker_Fish')
EQUIP, USE, HIT = map(wwise_id, ('SB_Fish_Equip', 'SB_Fish_Use', 'SB_Fish_Hit'))
REACH = 4.60
TIP_DISTANCE = 2.15
DAMAGE = 90


def _slap(use):
    from .media import Keyframe, Sound, Visual

    arena, actor = use.arena, use.vehicle
    forward = arena.shot_ray(actor)[1]
    hit = _contact(use, forward)
    if hit is None:
        return False
    x, _, z = forward
    length = max(.01, math.hypot(x, z))
    x, z = x / length, z / length
    target = hit.target
    # Light damage, huge horizontal yeet and comedic spin — zero self-damage.
    _kick(arena, target, (x * 44., 12.5, z * 44.), (z * 1.35, 1.85, -x * 1.35))
    arena._damage_health(target, DAMAGE, actor.entity_id, use.now, shell_hit=False)
    media = getattr(arena, 'sense_media', None)
    if media is not None:
        pos = tuple(map(float, hit.point))
        floor = (pos[0], float(arena.terrain.height(pos[0], pos[2]) + .45), pos[2])
        media.cue(arena, now=use.now, duration_ms=980, visual=Visual(SPLASH, (
                Keyframe(position=pos, scale=(.5,) * 3),
                Keyframe(180, pos, rotation=(.2, 1.4, .35), scale=(4.6,) * 3),
                Keyframe(520, (pos[0], pos[1] - .4, pos[2]), scale=(6.2,) * 3, opacity=0.))),
                sounds=(Sound(BANK, HIT, position=pos, gain=1.0, clip_duration_ms=940),))
        media.cue(arena, now=use.now, duration_ms=460, visual=Visual(RING, (
                Keyframe(position=floor, scale=(.25,) * 3),
                Keyframe(160, floor, scale=(3.4,) * 3),
                Keyframe(440, floor, scale=(5.8,) * 3, opacity=0.))))
    return True


def _equip(use):
    from .media import Mount, Sound

    media = getattr(use.arena, 'sense_media', None)
    if media is not None:
        media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=460,
                  sounds=(Sound(BANK, EQUIP, mount=Mount.MUZZLE, position=(0., 0., 1.2),
                                gain=.70, clip_duration_ms=420),))
    use.runtime['next_bubble'] = use.now + .45
    use.runtime['phase'] = 0


def _fire(use):
    from .media import Mount, Sound

    media = getattr(use.arena, 'sense_media', None)
    if media is not None:
        media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=250,
                  sounds=(Sound(BANK, USE, mount=Mount.MUZZLE, position=(0., 0., 1.2),
                                gain=.88, clip_duration_ms=220),))


def _tick(use):
    from .media import Keyframe, Mount, Visual

    media = getattr(use.arena, 'sense_media', None)
    if media is None or use.now < use.runtime.get('next_bubble', 0.):
        return
    phase = use.runtime.get('phase', 0)
    use.runtime['phase'] = (phase + 1) % 12
    use.runtime['next_bubble'] = use.now + .55
    origin = use.origin()
    forward = use.arena.shot_ray(use.vehicle)[1]
    side = ((phase % 3) - 1) * .32
    tip = (origin[0] + forward[0] * TIP_DISTANCE + forward[2] * side,
           origin[1] + forward[1] * TIP_DISTANCE + .20,
           origin[2] + forward[2] * TIP_DISTANCE - forward[0] * side)
    top = (tip[0], tip[1] + 1.15, tip[2])
    media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=520,
              visual=Visual(BUBBLE, (
                  Keyframe(position=tip, scale=(.22,) * 3, opacity=.75),
                  Keyframe(260, (tip[0], tip[1] + .65, tip[2]), scale=(.42,) * 3, opacity=.68),
                  Keyframe(500, top, scale=(.50,) * 3, opacity=0.),
              ), Mount.WORLD))


def _bot_wants(use, target):
    if target is None or math.dist(use.vehicle.pose.position, target.pose.position) > 13.:
        return False
    hit = use.raycast(REACH)
    return hit is not None and hit.target is target


ITEM = items.Item(247, items.Attachment(MODEL, items.Mount.MUZZLE, position=(0., 0., -.04)),
                  _slap, windup=.13, duration=.36, reload=.45, animation=3,
                  bot_wants=_bot_wants, on_equip=_equip, on_fire=_fire, on_tick=_tick,
                  mobility=items.Mobility(engine=1.70, speed=1.32, traverse=1.45))
FISH_ABILITY = Ability(
    ConsumableSpec('slapFish', ITEM.ident, (ITEM.ident << 8) | 0xfb, 0., round(ITEM.duration + ITEM.reload, 2)),
    '~res:/SolbreakerFish/icon', 'Local/Sense/Fish/Name', item=ITEM)
