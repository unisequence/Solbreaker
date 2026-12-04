"""Banana Peel, the throwable slip-trap item in Sense Leakage (slot 9)."""
import math

from ..consumables import ConsumableSpec
from . import items
from .ability import Ability
from .clapper import _kick
from .custom_audio import wwise_id

MODEL, PEEL_WORLD, STARS = range(450, 453)
BANK = wwise_id('Solbreaker_Banana')
EQUIP, DROP, SLIP = map(wwise_id, ('SB_Banana_Equip', 'SB_Banana_Drop', 'SB_Banana_Slip'))
TOSS_DISTANCE = 6.2
TRIGGER_RADIUS = 3.4
LIFETIME = 25.0
MAX_PER_OWNER = 3
DAMAGE = 50


def _drop_point(use):
    origin = use.origin()
    forward = use.arena.shot_ray(use.vehicle)[1]
    px = origin[0] + forward[0] * TOSS_DISTANCE
    pz = origin[2] + forward[2] * TOSS_DISTANCE
    terrain = getattr(use.arena, 'terrain', None)
    ground_y = float(terrain.height(px, pz)) if terrain is not None else float(origin[1] - .8)
    drop_y = max(ground_y, float(origin[1]) - 1.8)
    return (float(px), drop_y, float(pz))


class _BananaTrap:
    __slots__ = ('owner_id', 'owner_team', 'position', 'expires_at', 'cue_id', 'active')

    def __init__(self, owner_id, owner_team, position, expires_at, cue_id):
        self.owner_id = owner_id
        self.owner_team = owner_team
        self.position = position
        self.expires_at = expires_at
        self.cue_id = cue_id
        self.active = True

    def stop_visual(self, arena):
        media = getattr(arena, 'sense_media', None)
        if media is not None and self.cue_id is not None:
            media.stop(arena, self.cue_id)
            self.cue_id = None

    def __call__(self, arena, now):
        from .media import Keyframe, Sound, Visual

        if not self.active or now >= self.expires_at:
            self.active = False
            return False
        world = arena.world
        if world is None:
            return False
        px, py, pz = self.position
        victim = None
        best_dist = TRIGGER_RADIUS
        for target in arena.vehicles.values():
            if (target.team == self.owner_team or not target.alive
                    or target.entity_id not in world.bodies
                    or target.entity_id in world.suspended_entities
                    or not arena._player_attached(target)):
                continue
            dist = math.dist(self.position, target.pose.position)
            if dist <= best_dist:
                best_dist = dist
                victim = target
        if victim is None:
            return True

        self.active = False
        self.stop_visual(arena)
        # Launch victim in their facing/travel direction (or away from peel) with chaotic spin!
        motion = world.motion.get(victim.entity_id)
        velocity = getattr(motion, 'velocity', None)
        vx, vz = (velocity[0], velocity[2]) if velocity and len(velocity) >= 3 else (0., 0.)
        speed = math.hypot(vx, vz)
        if speed > 1.5:
            nx, nz = vx / speed, vz / speed
        else:
            nx, nz = math.sin(victim.pose.yaw), math.cos(victim.pose.yaw)
        _kick(arena, victim, (nx * 38., 14.5, nz * 38.), (2.6, 5.5, 2.2))
        arena._damage_health(victim, DAMAGE, self.owner_id, now, shell_hit=False)
        media = getattr(arena, 'sense_media', None)
        if media is not None:
            pos = (px, py + .65, pz)
            media.cue(arena, now=now, duration_ms=760, visual=Visual(STARS, (
                    Keyframe(position=pos, scale=(.5,) * 3),
                    Keyframe(180, pos, rotation=(.4, 2.4, .6), scale=(4.8,) * 3),
                    Keyframe(700, (px, py + 1.4, pz), rotation=(.8, 5.2, 1.1), scale=(6.4,) * 3, opacity=0.))),
                    sounds=(Sound(BANK, SLIP, position=pos, gain=1.0, clip_duration_ms=720),))
        return False


def _drop_peel(use):
    from .media import Keyframe, Mount, Sound, Visual

    arena, actor, now = use.arena, use.vehicle, use.now
    equipment = getattr(arena, 'sense_equipment', None)
    if equipment is None:
        return False
    # Cap active peels per player so nobody floods the map.
    owned = [fx for fx in equipment._world_effects
             if isinstance(fx, _BananaTrap) and fx.owner_id == actor.entity_id and fx.active]
    while len(owned) >= MAX_PER_OWNER:
        oldest = owned.pop(0)
        oldest.active = False
        oldest.stop_visual(arena)

    point = _drop_point(use)
    yaw = actor.pose.yaw + .4
    cue_id = None
    media = getattr(arena, 'sense_media', None)
    if media is not None:
        origin = use.origin()
        mid = ((origin[0] + point[0]) * .5, max(origin[1], point[1]) + 1.6, (origin[2] + point[2]) * .5)
        cue_id = media.cue(
            arena, now=now, duration_ms=round(LIFETIME * 1000.),
            visual=Visual(PEEL_WORLD, (
                Keyframe(position=origin, rotation=(0., yaw, 0.), scale=(.55,) * 3),
                Keyframe(150, mid, rotation=(.4, yaw + 1.4, .3), scale=(.85,) * 3),
                Keyframe(300, point, rotation=(0., yaw + 2.8, 0.), scale=(1.0,) * 3),
                Keyframe(round((LIFETIME - .2) * 1000.), point, rotation=(0., yaw + 2.8, 0.), scale=(1.0,) * 3),
            ), Mount.WORLD),
            sounds=(Sound(BANK, DROP, position=point, gain=.85, clip_duration_ms=280),),
        )
    equipment.add_world_effect(_BananaTrap(actor.entity_id, actor.team, point, now + LIFETIME, cue_id))
    return True


def _equip(use):
    from .media import Mount, Sound

    media = getattr(use.arena, 'sense_media', None)
    if media is not None:
        media.cue(use.arena, owner=use.vehicle, now=use.now, item=True, duration_ms=340,
                  sounds=(Sound(BANK, EQUIP, mount=Mount.MUZZLE, position=(0., 0., 1.0),
                                gain=.70, clip_duration_ms=300),))


def _bot_wants(use, target):
    if target is None:
        return False
    return math.dist(use.vehicle.pose.position, target.pose.position) < 22.


ITEM = items.Item(251, items.Attachment(MODEL, items.Mount.MUZZLE, position=(0., 0., -.04)),
                  _drop_peel, windup=.10, duration=.32, reload=4.5, animation=2,
                  bot_wants=_bot_wants, on_equip=_equip,
                  mobility=items.Mobility(engine=1.20, speed=1.10, traverse=1.15))
BANANA_ABILITY = Ability(
    ConsumableSpec('bananaPeel', ITEM.ident, (ITEM.ident << 8) | 0xfb, 0., round(ITEM.duration + ITEM.reload, 2)),
    '~res:/SolbreakerBanana/icon', 'Local/Sense/Banana/Name', item=ITEM)
