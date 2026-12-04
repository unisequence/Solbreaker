"""Swapper, the position-and-momentum swap remote in Sense Leakage (slot 9)."""
import math

from ..collision_scene import Motion, Pose
from ..consumables import ConsumableSpec
from . import items
from .ability import Ability
from .custom_audio import wwise_id

MODEL, RING, BEAM = range(470, 473)
BANK = wwise_id('Solbreaker_Swapper')
EQUIP, SWAP = map(wwise_id, ('SB_Swapper_Equip', 'SB_Swapper_Swap'))
REACH = 180.0
AIM_CONE_RAD = 0.020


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


def _clear_transient(arena, vehicle):
    entity = vehicle.entity_id
    for attr in ('_sandbox_flights', '_landing_airborne_since', '_landing_skids',
                 '_track_drive_motion', '_track_drive_yaw_rates',
                 '_track_drive_track_rates', 'fall_hp_carry'):
        table = getattr(arena, attr, None)
        if table is not None:
            table.pop(entity, None)
    peaks = getattr(arena, 'track_fall_peaks', None)
    if peaks is not None:
        for track in getattr(vehicle, 'tracks', ()):
            peaks.pop((entity, track), None)


def _place(arena, vehicle, pose, source_motion, source_speed):
    world = arena.world
    entity = vehicle.entity_id
    grounded = bool(getattr(source_motion, 'grounded', True))
    velocity = tuple(getattr(source_motion, 'velocity', (0., 0., 0.)))
    # Slight vertical clearance on grounded swap prevents larger hulls clipping terrain.
    placed = Pose((pose.position[0], pose.position[1] + (.15 if grounded else 0.), pose.position[2]),
                  pose.yaw, pose.pitch, pose.roll)
    motion = Motion(velocity, grounded=grounded)
    if hasattr(world, 'relocate_training_body'):
        world.relocate_training_body(entity, placed, motion=motion)
    else:
        world.poses[entity] = placed
        world.motion[entity] = motion
    if not grounded and hasattr(world, 'set_flight_velocity'):
        world.set_flight_velocity(entity, velocity, (0., 0., 0.))
    vehicle.pose = placed
    vehicle.speed = source_speed
    _clear_transient(arena, vehicle)
    arena.emit('orientation_rebased', entity, position=placed.position,
               yaw=placed.yaw, pitch=placed.pitch, roll=placed.roll)


def _swap(use):
    from .media import Keyframe, Sound, Visual

    arena, actor = use.arena, use.vehicle
    forward = arena.shot_ray(actor)[1]
    hit = _trace_target(use, forward)
    if hit is None:
        return False
    target = hit.target
    world = arena.world
    pose_a, pose_b = actor.pose, target.pose
    motion_a = world.motion.get(actor.entity_id)
    motion_b = world.motion.get(target.entity_id)
    speed_a = getattr(actor, 'speed', 0.)
    speed_b = getattr(target, 'speed', 0.)

    _place(arena, actor, pose_b, motion_b, speed_b)
    _place(arena, target, pose_a, motion_a, speed_a)
    arena.motion_frame = None

    media = getattr(arena, 'sense_media', None)
    if media is not None:
        for idx, pos in enumerate((pose_a.position, pose_b.position)):
            base = (float(pos[0]), float(pos[1]) + .25, float(pos[2]))
            sounds = (Sound(BANK, SWAP, position=base, gain=1.0, clip_duration_ms=620),)
            media.cue(arena, now=use.now, duration_ms=680, visual=Visual(BEAM, (
                    Keyframe(position=base, scale=(1.2, 1.2, .25), opacity=.95),
                    Keyframe(150, base, scale=(1.7, 1.7, 1.35), opacity=.85),
                    Keyframe(640, base, scale=(.5, .5, 1.7), opacity=0.))),
                    sounds=sounds)
            media.cue(arena, now=use.now, duration_ms=540, visual=Visual(RING, (
                    Keyframe(position=base, scale=(.5,) * 3, opacity=.95),
                    Keyframe(180, base, scale=(4.2,) * 3, opacity=.80),
                    Keyframe(510, base, scale=(6.8,) * 3, opacity=0.))))
    return True


def _equip(use):
    from .media import Mount, Sound

    media = getattr(use.arena, 'sense_media', None)
    if media is not None:
        media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=360,
                  sounds=(Sound(BANK, EQUIP, mount=Mount.MUZZLE, position=(0., 0., .8),
                                gain=.70, clip_duration_ms=320),))


def _bot_wants(use, target):
    if target is None:
        return False
    dist = math.dist(use.vehicle.pose.position, target.pose.position)
    if not 25. <= dist <= REACH:
        return False
    hit = use.raycast(REACH)
    return hit is not None and hit.target is target


ITEM = items.Item(253, items.Attachment(MODEL, items.Mount.MUZZLE, position=(0., 0., -.04)),
                  _swap, windup=.08, duration=.30, reload=12.0, animation=2,
                  bot_wants=_bot_wants, on_equip=_equip,
                  mobility=items.Mobility(engine=1.18, speed=1.08, traverse=1.15))
SWAPPER_ABILITY = Ability(
    ConsumableSpec('swapper', ITEM.ident, (ITEM.ident << 8) | 0xfb, 0., round(ITEM.duration + ITEM.reload, 2)),
    '~res:/SolbreakerSwapper/icon', 'Local/Sense/Swapper/Name', item=ITEM)
