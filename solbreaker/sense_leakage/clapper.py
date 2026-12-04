"""Portable Problems, the muzzle-mounted contact ability in Sense Leakage."""
import math

from .. import big_boss
from ..consumables import ConsumableSpec
from . import items
from .ability import Ability
from .custom_audio import wwise_id

MODEL, SPARK, FLASH, RING, DUST, STAR = range(410, 416)
BANK = wwise_id('Solbreaker_Clapper')
EQUIP, USE, HIT = map(wwise_id, ('SB_Clapper_Equip', 'SB_Clapper_Use', 'SB_Clapper_Hit'))
REACH = 4.30
CONTACT_RADIUS = .90
TIP_DISTANCE = 2.62


def _kick(arena, actor, velocity, spin):
    world = arena.world
    entity = actor.entity_id
    if not world.motion[entity].grounded:
        return world.add_airborne_velocity(entity, velocity, angular_delta=spin)
    return world.add_flight_velocity(entity, velocity, angular_delta=spin)


def _contact(use, forward):
    origin = use.origin()
    hit = use.raycast(REACH, origin=origin, direction=forward)
    if hit is not None:
        return hit

    x, y, z = forward
    horizontal = math.hypot(x, z)
    right = (z / horizontal, 0., -x / horizontal) if horizontal else (1., 0., 0.)
    up = (y * right[2], horizontal, -y * right[0])
    spread = CONTACT_RADIUS / REACH
    # Trace the edges from the same muzzle so each route still respects cover.
    hits = []
    for step in range(8):
        angle = step * math.pi / 4.
        lateral, vertical = spread * math.cos(angle), spread * math.sin(angle)
        direction = tuple(a + lateral * r + vertical * u for a, r, u in zip(forward, right, up))
        hit = use.raycast(REACH, origin=origin, direction=direction)
        if hit is not None:
            hits.append(hit)
    return min(hits, key=lambda hit: math.dist(origin, hit.point), default=None)


def _strike(use):
    from .media import Keyframe, Sound, Visual

    arena, actor = use.arena, use.vehicle
    forward = arena.shot_ray(actor)[1]
    hit = _contact(use, forward)
    if hit is None:
        return False
    x, _, z = forward
    length = max(.01, math.hypot(x, z))
    x, z = x/length, z/length
    target = hit.target
    _kick(arena, target, (x*50., 15., z*50.), (z*.92, .42, -x*.92))
    _kick(arena, actor, (-x*11., 2.4, -z*11.), (-z*.68, -.27, x*.68))
    arena._damage_health(target, 800, actor.entity_id, use.now, shell_hit=False)
    arena._damage_health(actor, 65, None, use.now, shell_hit=False)
    use.effect(big_boss.BLAST_WAVE.compact_id)
    pos = tuple(map(float, hit.point))
    floor = (pos[0], float(arena.terrain.height(pos[0], pos[2]) + .55), pos[2])
    flash = (pos[0], pos[1] + 1.0, pos[2])
    media = arena.sense_media
    media.cue(arena, now=use.now, duration_ms=1400, visual=Visual(FLASH, (
            Keyframe(position=flash, scale=(2.0,)*3), Keyframe(65,flash,scale=(7.8,)*3),
            Keyframe(210,flash,scale=(8.6,)*3,opacity=.94),
            Keyframe(580,(flash[0],flash[1]+.75,flash[2]),scale=(9.4,)*3,opacity=0.))),
            sounds=(Sound(BANK,HIT,position=pos,gain=.95,clip_duration_ms=1333),))
    media.cue(arena, now=use.now, duration_ms=510, visual=Visual(RING, (
            Keyframe(position=floor,scale=(.15,)*3),
            Keyframe(150,floor,scale=(4.3,)*3),
            Keyframe(480,floor,scale=(7.8,)*3,opacity=0.))))
    media.cue(arena, now=use.now, duration_ms=960, visual=Visual(DUST, (
            Keyframe(position=floor,scale=(.4,)*3,opacity=.05),
            Keyframe(290,floor,scale=(5.6,2.,5.6),opacity=.83),
            Keyframe(930,(floor[0],floor[1]+.24,floor[2]),scale=(6.9,2.4,6.9),opacity=0.))))
    media.cue(arena, now=use.now, duration_ms=540, visual=Visual(SPARK, (
            Keyframe(position=pos,scale=(.4,)*3),
            Keyframe(220,pos,rotation=(.3,1.05,.2),scale=(13.,)*3),
            Keyframe(530,(pos[0],pos[1]-.37,pos[2]),scale=(17.,)*3,opacity=0.))))
    return True


def _schedule_flares(use, offset=None):
    from .media import Keyframe

    arena, actor, now = use.arena, use.vehicle, use.now
    scheduled = use.runtime.setdefault('flares', [])
    origin = use.origin()
    forward = arena.shot_ray(actor)[1]
    yaw = math.atan2(forward[0], forward[2])
    right = (math.cos(yaw), -math.sin(yaw))
    tip = tuple(float(a + b*TIP_DISTANCE) for a,b in zip(origin,forward))

    def point(dx, dy, dz):
        return (tip[0] + right[0]*dx + forward[0]*dz,
                tip[1] + .24 + dy + forward[1]*dz,
                tip[2] + right[1]*dx + forward[2]*dz)

    # Spread in both axes across the barrel, with a different arc per star.
    paths = (
        (-1.65, 1.25, -.20, .53), (1.42, 1.52, -.75, .40),
        (2.12, .32, .42, .37), (-.65, 2.05, .05, .44),
        (-1.45, -.46, -.20, .31), (.96, -.55, .70, .35),
    )
    if offset is not None:
        paths = (paths[offset % len(paths)], paths[(offset+3) % len(paths)])
    for index, (x, y, z, size) in enumerate(paths):
        phase = index if offset is None else offset + index*3
        along = -.28*((phase*3 + phase//2) % 6)
        start = now + (index*.024 if offset is None else index*.046)
        turn = index*.83
        if offset is not None:
            size *= (.62,.83,1.04)[(offset+index)%3]
            turn += (offset % 16)*.45
        # Short fixed-position phases avoid DAVA keeping a prefab at its first
        # world transform. Adjacent samples share the same ballistic arc.
        steps, spacing_ms = 8, 70
        for frame in range(steps):
            t = frame / (steps - 1)
            progress = 1.4*t - .4*t*t
            size_at = size * (.32 + .79*math.sin(math.pi*t)**.62 - .12*t)
            alpha = min(1.,.52+t*3.) * (1.-max(0., t-.42)*1.52)
            pos = point(x*progress, y*progress + .90*t*(1.-t) - .25*t*t, along+z*progress)
            scheduled.append((start + frame*spacing_ms/1000., Keyframe(
                position=pos, rotation=(0.,yaw+index*.014,turn+t*.86),
                scale=(size_at,)*3, opacity=alpha)))


def _equip(use):
    from .media import Mount, Sound

    use.arena.sense_media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=3550,
        sounds=(Sound(BANK,EQUIP,mount=Mount.MUZZLE,position=(0.,0.,1.4),
                      gain=.65,clip_duration_ms=3527),))
    use.runtime.update(next_flare=use.now + .32, phase=1)
    _schedule_flares(use)


def _fire(use):
    from .media import Mount, Sound

    use.arena.sense_media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=225,
        sounds=(Sound(BANK,USE,mount=Mount.MUZZLE,position=(0.,0.,1.45),gain=.95,
                      clip_duration_ms=210),))


def _tick(use):
    from .media import Mount, Visual

    arena, actor, now, runtime = use.arena, use.vehicle, use.now, use.runtime
    if now >= runtime['next_flare']:
        runtime['next_flare'] = now + .265
        runtime['phase'] = (runtime['phase']+1) % 48
        _schedule_flares(use, runtime['phase'])
    pending = []
    for due, frame in runtime['flares']:
        if due > now:
            pending.append((due, frame))
        elif now - due < .09:
            arena.sense_media.cue(arena, owner=actor, now=now, item=True, duration_ms=83,
                                 visual=Visual(STAR, (frame,), Mount.WORLD))
    runtime['flares'] = pending


def _bot_wants(use, target):
    if target is None or math.dist(use.vehicle.pose.position, target.pose.position) > 13.:
        return False
    hit = use.raycast(REACH)
    return hit is not None and hit.target is target



ITEM = items.Item(248, items.Attachment(MODEL, items.Mount.MUZZLE,
                                           position=(0., 0., -.06)),
                  _strike, windup=.11, duration=.34, reload=0., animation=2,
                  bot_wants=_bot_wants, on_equip=_equip, on_fire=_fire, on_tick=_tick,
                  mobility=items.Mobility(engine=2.20, speed=1.55, traverse=1.60))
CLAPPER_ABILITY = Ability(
    ConsumableSpec('portableProblems', ITEM.ident, (ITEM.ident << 8) | 0xfb, 0., 0.),
    '~res:/SolbreakerClapper/icon', 'Local/Sense/PortableProblems/Name', item=ITEM)
