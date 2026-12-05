"""Fish, the spammable low-damage knockback melee item in Sense Leakage."""
from dataclasses import dataclass
import math
import os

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

# Anime flash-step fish beatdown when slapping a low-HP enemy:
# 1) Opening slap -> 2) victim panics and turns hull+turret ->
# 3) attacker flash-steps around victim with accelerating rhythm (4 teleports + slaps) ->
# 4) teleport behind victim's rear + dramatic zoom pause ->
# 5) final mega-slap launching victim into the sky while camera tracks the flight.
FINISHER_HP_RATIO = .25
FINISHER_HP_MIN = 280
FINISHER_DURATION = 3.55
FINISHER_CHIP_DAMAGE = 20
# Accelerating anime rhythm: (teleport_at, hit_at, relative_angle_deg_from_target_front, distance_m)
_FLASH_STEPS = (
    (.60, .70, 105., 5.2),
    (1.06, 1.15, -105., 5.2),
    (1.42, 1.50, 42., 4.9),
    (1.72, 1.80, -142., 5.0),
)
FINISHER_REAR_TELEPORT_AT = 2.05
FINISHER_FINAL_AT = 2.45


@dataclass
class FishBeatdown:
    actor_id: int
    target_id: int
    target_yaw: float
    started_at: float
    ends_at: float
    step_teleported: int = 0
    step_hit: int = 0
    rear_teleported: bool = False
    finished: bool = False
    chase_pos: tuple[float, float, float] = (0., 0., 0.)
    pending_chase_pos: tuple[float, float, float] = (0., 0., 0.)
    chase_switch_at: float = 0.


def _beatdowns(arena):
    active = getattr(arena, '_fish_beatdowns', None)
    if active is None:
        active = []
        arena._fish_beatdowns = active
    return active


def in_beatdown(arena, entity_id):
    return any(entity_id in (bd.actor_id, bd.target_id) for bd in getattr(arena, '_fish_beatdowns', ()))


def _can_finish(arena, actor, target):
    if not getattr(arena, 'sense_match', None) or not target.alive or not actor.alive:
        return False
    if getattr(target, 'sandbox_god_mode', False):
        return False
    if getattr(arena, 'time_stop', None) and arena.time_stop.entity in (actor.entity_id, target.entity_id):
        return False
    if in_beatdown(arena, actor.entity_id) or in_beatdown(arena, target.entity_id):
        return False
    from ..runtime_config import RuntimeConfig
    if RuntimeConfig.from_env().fish_always_finish:
        return True
    threshold = max(FINISHER_HP_MIN, int(target.max_health * FINISHER_HP_RATIO))
    return target.health <= threshold


def _aim_turret_at(vehicle, target_pos):
    if vehicle.gun is None:
        return
    vx, vy, vz = vehicle.pose.position
    tx, ty, tz = target_pos
    dx, dz = tx - vx, tz - vz
    if math.hypot(dx, dz) < 1e-4:
        return
    world_yaw = math.atan2(dx, dz)
    rel_yaw = math.remainder(world_yaw - vehicle.pose.yaw, math.tau)
    vehicle.gun.set_angles(rel_yaw, 0.)


def _spawn_afterimage(arena, pos, now):
    from .media import Keyframe, Visual

    media = getattr(arena, 'sense_media', None)
    if media is None:
        return
    x, y, z = map(float, pos)
    floor = (x, float(arena.terrain.height(x, z) + .35), z) if arena.terrain is not None else (x, y + .35, z)
    media.cue(arena, now=now, duration_ms=340, visual=Visual(RING, (
        Keyframe(position=floor, scale=(.5,) * 3, opacity=.95),
        Keyframe(150, floor, scale=(4.4,) * 3, opacity=.75),
        Keyframe(320, floor, scale=(6.2,) * 3, opacity=0.))))
    media.cue(arena, now=now, duration_ms=280, visual=Visual(BUBBLE, (
        Keyframe(position=(x, y + 1.1, z), scale=(.9,) * 3, opacity=.9),
        Keyframe(260, (x, y + 2.4, z), scale=(2.2,) * 3, opacity=0.))))


def _teleport_actor_around(arena, actor, target, world_angle, distance, now):
    """Flash-step actor to a clear position around target facing directly at target."""
    from ..collision import Pose

    old_pos = actor.pose.position
    tx, ty, tz = map(float, target.pose.position)
    face_yaw = math.remainder(world_angle + math.pi, math.tau)
    placed = None
    if arena.world is not None:
        for deg_offset in (0., 18., -18., 38., -38., 65., -65.):
            ang = world_angle + math.radians(deg_offset)
            cx = tx + math.sin(ang) * distance
            cz = tz + math.cos(ang) * distance
            fy = math.remainder(ang + math.pi, math.tau)
            pose = arena.world.training_placement(actor.entity_id, cx, cz, fy, stationary=True)
            if pose is not None:
                placed = pose
                break
        if placed is not None:
            arena.world.relocate_training_body(actor.entity_id, placed)
            actor.pose = arena.world.poses[actor.entity_id]
    else:
        cx = tx + math.sin(world_angle) * distance
        cz = tz + math.cos(world_angle) * distance
        placed = Pose((cx, ty, cz), face_yaw)
        actor.pose = placed
    if placed is not None:
        _spawn_afterimage(arena, old_pos, now)
        actor.speed = 0.
        actor.flags = 0
        _aim_turret_at(actor, target.pose.position)
        arena.emit('orientation_rebased', actor.entity_id, position=actor.pose.position,
                   yaw=actor.pose.yaw, pitch=actor.pose.pitch, roll=actor.pose.roll)


def _swing_actor_fish(arena, actor, now, duration_ms=260):
    """Trigger the native slap swing animation on the attacker's mounted fish."""
    from .media import Mount, Sound

    equip = getattr(arena, 'sense_equipment', None)
    if equip is not None:
        snap = equip.snapshot(actor, now)
        if snap is not None:
            snap = dict(snap, animation=ITEM.animation, animation_ms=duration_ms, elapsed_ms=0)
            arena.emit('sense_item', actor.entity_id, state=snap)
    media = getattr(arena, 'sense_media', None)
    if media is not None:
        media.cue(arena, owner=actor, now=now, item=True, duration_ms=220,
                  sounds=(Sound(BANK, USE, mount=Mount.MUZZLE, position=(0., 0., 1.2),
                                gain=.92, clip_duration_ms=200),))


def _slap_vfx_and_chip(arena, actor, target, now, *, scale_mult=1.0, chip_damage=FINISHER_CHIP_DAMAGE, gain=0.92):
    from .media import Keyframe, Sound, Visual

    ax, ay, az = map(float, actor.pose.position)
    tx, ty, tz = map(float, target.pose.position)
    dx, dz = tx - ax, tz - az
    dist = max(.01, math.hypot(dx, dz))
    dx, dz = dx / dist, dz / dist
    yaw = math.atan2(dx, dz)
    # Give the victim a live physical jolt from each slap so the hull visibly rocks.
    if arena.world is not None and arena.world.motion[target.entity_id].grounded:
        arena.world.add_ground_velocity(target.entity_id, dx * 3.8, dz * 3.8)
    media = getattr(arena, 'sense_media', None)
    if media is not None:
        start = (ax + dx * 1.4, ay + 1.85, az + dz * 1.4)
        impact = (tx - dx * .45, ty + 1.35, tz - dz * .45)
        media.cue(arena, now=now, duration_ms=240, visual=Visual(MODEL, (
            Keyframe(position=start, rotation=(-.25, yaw - .55, .35), scale=(1.4 * scale_mult,) * 3, opacity=1.),
            Keyframe(95, impact, rotation=(.45, yaw + .55, -.55), scale=(1.95 * scale_mult,) * 3, opacity=1.),
            Keyframe(230, impact, rotation=(.75, yaw + 1.15, -.85), scale=(.5 * scale_mult,) * 3, opacity=0.),
        )))
        floor = (tx, float(arena.terrain.height(tx, tz) + .45), tz) if arena.terrain is not None else (tx, ty + .45, tz)
        media.cue(arena, now=now, duration_ms=340, visual=Visual(SPLASH, (
                Keyframe(position=impact, scale=(.55 * scale_mult,) * 3),
                Keyframe(110, impact, rotation=(.2, 1.7, .35), scale=(4.2 * scale_mult,) * 3),
                Keyframe(330, impact, scale=(5.6 * scale_mult,) * 3, opacity=0.))),
                sounds=(Sound(BANK, HIT, position=impact, gain=gain, clip_duration_ms=320),))
        media.cue(arena, now=now, duration_ms=280, visual=Visual(RING, (
                Keyframe(position=floor, scale=(.4,) * 3),
                Keyframe(120, floor, scale=(4.4 * scale_mult,) * 3),
                Keyframe(270, floor, scale=(6.0 * scale_mult,) * 3, opacity=0.))))
    chip = min(chip_damage, max(0, target.health - 1))
    if chip > 0:
        arena._damage_health(target, chip, actor.entity_id, now, shell_hit=False)


def _start_beatdown(arena, actor, target, direction, now):
    target_yaw = float(target.pose.yaw)
    bd = FishBeatdown(
        actor.entity_id, target.entity_id, target_yaw,
        started_at=now, ends_at=now + FINISHER_DURATION,
        chase_pos=tuple(map(float, actor.pose.position)),
        pending_chase_pos=tuple(map(float, actor.pose.position)),
        chase_switch_at=now,
    )
    _beatdowns(arena).append(bd)
    target.speed = 0.
    target.flags = 0
    actor.speed = 0.
    actor.flags = 0
    _aim_turret_at(actor, target.pose.position)
    # 1) Opening slap right at contact.
    _slap_vfx_and_chip(arena, actor, target, now, scale_mult=1.15, chip_damage=25, gain=1.0)
    arena.emit('sense_cutscene', actor.entity_id, target.entity_id,
               cutscene_kind=1, duration_ms=int(round(FINISHER_DURATION * 1000)),
               attacker_pos=tuple(map(float, actor.pose.position)),
               target_pos=tuple(map(float, target.pose.position)),
               launch_yaw=target_yaw)


def _finish_beatdown(arena, actor, target, bd, now):
    from .media import Keyframe, Sound, Visual

    dx, dz = math.sin(bd.target_yaw), math.cos(bd.target_yaw)
    tx, ty, tz = map(float, target.pose.position)
    media = getattr(arena, 'sense_media', None)
    if media is not None:
        start = (tx - dx * 3.8, ty + 2.3, tz - dz * 3.8)
        impact = (tx - dx * 0.3, ty + 1.4, tz - dz * 0.3)
        yaw = bd.target_yaw
        media.cue(arena, now=now, duration_ms=480, visual=Visual(MODEL, (
            Keyframe(position=start, rotation=(-.3, yaw, .2), scale=(2.5,) * 3, opacity=1.),
            Keyframe(110, impact, rotation=(.5, yaw + .8, -.6), scale=(3.4,) * 3, opacity=1.),
            Keyframe(460, (impact[0] + dx * 2.5, impact[1] + 1.6, impact[2] + dz * 2.5),
                     rotation=(.9, yaw + 2.2, -1.1), scale=(.6,) * 3, opacity=0.),
        )))
        floor = (tx, float(arena.terrain.height(tx, tz) + .45), tz) if arena.terrain is not None else (tx, ty + .45, tz)
        media.cue(arena, now=now, duration_ms=980, visual=Visual(SPLASH, (
                Keyframe(position=impact, scale=(1.0,) * 3),
                Keyframe(180, impact, rotation=(.2, 2.4, .5), scale=(8.0,) * 3),
                Keyframe(680, (impact[0], impact[1] - .4, impact[2]), scale=(9.6,) * 3, opacity=0.))),
                sounds=(Sound(BANK, HIT, position=impact, gain=1.0, clip_duration_ms=940),))
        media.cue(arena, now=now, duration_ms=560, visual=Visual(RING, (
                Keyframe(position=floor, scale=(.5,) * 3),
                Keyframe(180, floor, scale=(6.5,) * 3),
                Keyframe(540, floor, scale=(9.5,) * 3, opacity=0.))))
    if arena.world is not None:
        _kick(arena, target, (dx * 54., 28., dz * 54.), (dz * 3.5, 5.0, -dx * 3.5))
    arena._damage_health(target, max(DAMAGE, target.health), actor.entity_id, now, shell_hit=False)


def advance_beatdowns(arena, now):
    active = getattr(arena, '_fish_beatdowns', None)
    if not active:
        return
    remaining = []
    for bd in active:
        actor = arena.vehicles.get(bd.actor_id)
        target = arena.vehicles.get(bd.target_id)
        if (arena.finished_at or actor is None or target is None
                or not actor.alive or (not bd.finished and not target.alive)
                or now >= bd.ends_at):
            continue
        elapsed = now - bd.started_at
        if not bd.finished:
            actor.speed = 0.
            actor.flags = 0
            # Victim panics and turns both hull and turret toward where the attacker just was.
            if now >= bd.chase_switch_at:
                bd.chase_pos = bd.pending_chase_pos
            tx, _, tz = target.pose.position
            cx, _, cz = bd.chase_pos
            if math.hypot(cx - tx, cz - tz) > 1e-3:
                desired = math.remainder(math.atan2(cx - tx, cz - tz) - target.pose.yaw, math.tau)
                if target.gun is not None:
                    target.gun.set_angles(desired, 0.)
                # Pivot hull in place toward the old spot (4=left, 8=right), never driving away.
                target.speed = 0.
                target.flags = 8 if desired > .12 else 4 if desired < -.12 else 0
            else:
                target.speed = 0.
                target.flags = 0
            while bd.step_teleported < len(_FLASH_STEPS) and elapsed >= _FLASH_STEPS[bd.step_teleported][0]:
                _, _, deg, dist = _FLASH_STEPS[bd.step_teleported]
                _teleport_actor_around(arena, actor, target, bd.target_yaw + math.radians(deg), dist, now)
                _swing_actor_fish(arena, actor, now, duration_ms=240)
                # Delay victim reaction so it's always chasing the attacker's previous spot.
                bd.pending_chase_pos = tuple(map(float, actor.pose.position))
                bd.chase_switch_at = now + .20
                bd.step_teleported += 1
            while bd.step_hit < bd.step_teleported and elapsed >= _FLASH_STEPS[bd.step_hit][1]:
                _aim_turret_at(actor, target.pose.position)
                _slap_vfx_and_chip(arena, actor, target, now, scale_mult=1.05 + bd.step_hit * .12)
                bd.step_hit += 1
            if not bd.rear_teleported and elapsed >= FINISHER_REAR_TELEPORT_AT:
                bd.rear_teleported = True
                _teleport_actor_around(arena, actor, target, bd.target_yaw + math.pi, 4.8, now)
                _swing_actor_fish(arena, actor, now, duration_ms=420)
                bd.pending_chase_pos = tuple(map(float, actor.pose.position))
                bd.chase_switch_at = now + .18
            if elapsed >= FINISHER_FINAL_AT:
                bd.finished = True
                _aim_turret_at(actor, target.pose.position)
                _finish_beatdown(arena, actor, target, bd, now)
        remaining.append(bd)
    active[:] = remaining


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
    if _can_finish(arena, actor, target):
        _start_beatdown(arena, actor, target, (x, z), use.now)
        return True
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
