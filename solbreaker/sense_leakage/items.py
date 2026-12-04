"""Authoritative equipment, item actions, and attachment coordinates for Sense Leakage."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
import math
from typing import TYPE_CHECKING, Callable

from .. import big_boss, mad_games
from ..orientation import matrix

if TYPE_CHECKING:
    from ..arena import Arena
    from ..entities import Vehicle

Vector = tuple[float, float, float]
ZERO: Vector = (0., 0., 0.)
MAX_TIMING = 60.
TOGGLE_DELAY = 1.


class Mount(IntEnum):
    HULL = 1
    TURRET = 2
    MUZZLE = 3


class Notice(IntEnum):
    TOGGLE_WAIT = 1
    BUSY = 2
    RELOADING = 3
    NO_TARGET = 4


@dataclass(frozen=True)
class Attachment:
    model: int
    mount: Mount
    position: Vector = ZERO
    rotation: Vector = ZERO
    scale: Vector = (1., 1., 1.)

    def __post_init__(self):
        if type(self.model) is not int or not 1 <= self.model <= 65535:
            raise ValueError('The model must be registered under a nonzero 16-bit identifier')
        if not isinstance(self.mount, Mount):
            raise ValueError('Unsupported attachment mount')
        for vector in (self.position, self.rotation, self.scale):
            if (not isinstance(vector, tuple) or len(vector) != 3
                    or any(type(value) not in (int, float) or not math.isfinite(value) for value in vector)):
                raise ValueError('Attachment transforms must contain three finite numbers')
        if any(value <= 0. for value in self.scale):
            raise ValueError('Attachment scale must be positive')


@dataclass(frozen=True)
class Mobility:
    engine: float
    speed: float
    traverse: float

    def __post_init__(self):
        if any(not math.isfinite(factor) or factor <= 0.
               for factor in (self.engine, self.speed, self.traverse)):
            raise ValueError('Item mobility multipliers must be positive and finite')


@dataclass(frozen=True)
class Item:
    ident: int
    attachment: Attachment
    apply: Callable[[ItemUse], bool]
    windup: float
    duration: float
    reload: float
    animation: int
    bot_wants: Callable[[ItemUse, Vehicle], bool] | None = None
    on_equip: Callable[[ItemUse], None] | None = None
    on_fire: Callable[[ItemUse], None] | None = None
    on_tick: Callable[[ItemUse], None] | None = None
    hit_reload: float | None = None
    mobility: Mobility | None = None

    def __post_init__(self):
        if type(self.ident) is not int or not 1 <= self.ident <= 255:
            raise ValueError('Item identifier must fit its ability slot')
        if type(self.animation) is not int or not 1 <= self.animation <= 255:
            raise ValueError('An item animation must use a nonzero 8-bit identifier')
        if not all(type(value) in (float, int) and math.isfinite(value)
                   for value in (self.windup, self.duration, self.reload)):
            raise ValueError('Item timing must be finite')
        if not (0. <= self.windup < self.duration <= MAX_TIMING and 0. <= self.reload <= MAX_TIMING):
            raise ValueError('Invalid item windup, duration or reload')
        if self.hit_reload is not None and (type(self.hit_reload) not in (int, float)
                                          or not 0 <= self.hit_reload <= MAX_TIMING):
            raise ValueError('Invalid reload after a successful hit')


@dataclass(frozen=True)
class ItemHit:
    target: Vehicle
    point: Vector


@dataclass(frozen=True)
class ItemUse:
    arena: Arena
    vehicle: Vehicle
    item: Item
    now: float
    runtime: dict | None = None

    def origin(self) -> Vector:
        """Resolve the current attachment point from authoritative vehicle transforms."""
        vehicle, attachment = self.vehicle, self.item.attachment
        pose = vehicle.pose
        hull_rotation = self.arena.world._dynamic_rotation(vehicle.entity_id)
        if hull_rotation is None:
            hull_rotation = matrix(pose.yaw, pose.pitch, pose.roll)
        parent_position, parent_rotation = pose.position, hull_rotation
        if attachment.mount == Mount.TURRET:
            parent_rotation = hull_rotation @ matrix(vehicle.gun.yaw)
            parent_position = tuple(pose.position + hull_rotation @ vehicle.gun.TURRET)
        elif attachment.mount == Mount.MUZZLE:
            pivot, direction = self.arena.shot_ray(vehicle)
            length = _barrel_length(self.arena.world, vehicle)
            parent_position = tuple(start + axis * length for start, axis in zip(pivot, direction))
            parent_rotation = hull_rotation @ matrix(vehicle.gun.yaw, vehicle.gun.pitch)
        return tuple(map(float, parent_position + parent_rotation @ attachment.position))

    def raycast(self, reach: float, *, origin: Vector | None = None,
                direction: Vector | None = None) -> ItemHit | None:
        """Check static occlusion and actual armor triangles before accepting a target."""
        if not math.isfinite(reach) or reach <= 0.:
            raise ValueError('Item ray reach must be positive and finite')
        world = self.arena.world
        origin = self.origin() if origin is None else origin
        direction = self.arena.shot_ray(self.vehicle)[1] if direction is None else direction
        length = math.hypot(*direction)
        if not math.isfinite(length) or length <= 1e-8:
            return None
        direction = tuple(axis / length for axis in direction)
        armor = {entity: target.movable_armor_state for entity, target in self.arena.vehicles.items()
                 if entity in world.poses and target.movable_armor_state is not None}
        body, point, hits = world.shot_path(origin, direction, reach, ignore_entity=self.vehicle.entity_id,
                                            movable_armor_states=armor)
        if hits:
            target = next((self.arena.vehicles.get(entity) for entity, handle in world.bodies.items()
                           if body == handle), None)
            if target is not None and self._opponent(target):
                return ItemHit(target, point)
        return None

    def area(self, radius: float, *, center: Vector | None = None,
             visible_only: bool = True) -> tuple[Vehicle, ...]:
        """Get living opponents in a sphere, ordered by proximity then entity."""
        if not math.isfinite(radius) or radius <= 0.:
            raise ValueError('Item radius must be positive and finite')
        center = self.vehicle.pose.position if center is None else center
        candidates = []
        for target in self.arena.vehicles.values():
            if self._opponent(target, visible_only=visible_only):
                distance = math.dist(center, target.pose.position)
                if distance <= radius:
                    candidates.append((distance, target.entity_id, target))
        return tuple(target for _, _, target in sorted(candidates))

    def impulse(self, target: Vehicle, delta: Vector) -> bool:
        """Add a velocity impulse through existing flight and ground dynamics."""
        if (len(delta) != 3 or not all(map(math.isfinite, delta))
                or not self._opponent(target, visible_only=False)):
            return False
        world = self.arena.world
        entity = target.entity_id
        if not world.motion[entity].grounded:
            return world.add_airborne_velocity(entity, delta)
        if delta[1] > 0. and world.add_flight_velocity(entity, delta):
            return True
        return world.add_ground_velocity(entity, delta[0], delta[2])

    def effect(self, compact_id: int, *, argument: int = 0):
        """Trigger existing item/provision visual and audio for the current audience."""
        self.arena.emit('provision_effect', self.vehicle.entity_id, compact_id=compact_id,
                        argument=argument, visible_teams=mad_games.visible_teams(self.vehicle))

    def _opponent(self, target, *, visible_only=True):
        return (target.team != self.vehicle.team and target.alive
                and target.entity_id in self.arena.world.bodies
                and target.entity_id not in self.arena.world.suspended_entities
                and self.arena._player_attached(target)
                and (not visible_only or not mad_games.concealed(target, self.vehicle.team)))


def _barrel_length(world, vehicle):
    armor = world.assets_for(vehicle.entity_id).armor
    name = getattr(getattr(vehicle.definition, 'gun', None), 'geometry', None)
    if name is None:
        return 0.
    # Gun triangles are stored relative to the gun pivot, with +Z forward.
    return max((max(0., float(triangles[:, :, 2].max()))
                for part, triangles, *_ in armor.parts if part == name and triangles.size), default=0.)


@dataclass
class UseState:
    started: float
    hits_at: float
    ends_at: float
    hit_pending: bool = True


@dataclass
class Loadout:
    generation: int
    item: Item | None = None
    toggle_at: float = 0.
    action: UseState | None = None
    ready_at: dict[int, float] = field(default_factory=dict)
    runtime: dict = field(default_factory=dict)


class Equipment:
    """One per arena. Runtime state belongs to an entity generation."""

    def __init__(self):
        self._loadouts: dict[int, Loadout] = {}
        self._world_effects: list = []

    def add_world_effect(self, callback):
        self._world_effects.append(callback)

    def _state(self, vehicle):
        state = self._loadouts.get(vehicle.entity_id)
        return state if state is not None and state.generation == vehicle.generation else None

    def equipped(self, vehicle) -> Item | None:
        state = self._state(vehicle)
        return None if state is None else state.item

    def mobility(self, vehicle):
        item = self.equipped(vehicle)
        return item.mobility if item is not None and vehicle.alive else None

    @staticmethod
    def _refresh_mobility(arena, vehicle, now, old, new=None):
        before = old.mobility if old is not None else None
        after = new.mobility if new is not None else None
        if before != after and vehicle.alive:
            arena._consumables(vehicle, max(now, vehicle.consumable_clock))

    def snapshot(self, vehicle, now) -> dict | None:
        state = self._state(vehicle)
        if state is None or state.item is None:
            return None
        item = state.item
        attachment = item.attachment
        action = state.action if state.action is not None and state.action.ends_at > now else None
        return dict(item=item.ident, model=attachment.model, mount=int(attachment.mount),
                    generation=state.generation, position=attachment.position, rotation=attachment.rotation,
                    scale=attachment.scale, animation=item.animation if action is not None else 0,
                    animation_ms=round(item.duration * 1000.) if action is not None else 0,
                    elapsed_ms=round(max(0., now - action.started) * 1000.) if action is not None else 0,
                    reload_ms=round(max(0., state.ready_at.get(item.ident, 0.) - now) * 1000.))

    def _publish(self, arena, vehicle, now):
        arena.emit('sense_item', vehicle.entity_id, state=self.snapshot(vehicle, now))

    @staticmethod
    def _notify(arena, vehicle, reason):
        if vehicle.account_id is not None:
            arena.emit('sense_item_notice', vehicle.entity_id, reason=int(reason))

    @staticmethod
    def _eligible(arena, vehicle):
        return (arena.started and not arena.finished_at and arena.world is not None
                and vehicle.alive and arena._player_attached(vehicle))

    def toggle(self, arena, vehicle, item, now) -> bool:
        if not self._eligible(arena, vehicle):
            return False
        state = self._state(vehicle)
        if state is None:
            state = Loadout(vehicle.generation)
            self._loadouts[vehicle.entity_id] = state
        if now < state.toggle_at:
            self._notify(arena, vehicle, Notice.TOGGLE_WAIT)
            return False
        if vehicle.burst_pending:
            self._notify(arena, vehicle, Notice.BUSY)
            return False
        if state.item is not None and (media := getattr(arena, 'sense_media', None)) is not None:
            media.stop_owner(arena, vehicle.entity_id, item_only=True)
        state.toggle_at = now + TOGGLE_DELAY
        previous = state.item
        state.item = None if previous == item else item
        state.action = None
        state.runtime.clear()
        self._refresh_mobility(arena, vehicle, now, previous, state.item)
        self._publish(arena, vehicle, now)
        if state.item is not None and item.on_equip is not None:
            item.on_equip(ItemUse(arena, vehicle, item, now, state.runtime))
        return True

    @staticmethod
    def _sync_slot_cooldown(arena, vehicle, item, ready_at, now):
        if item.reload <= 0. and not item.hit_reload:
            return
        consumables = getattr(vehicle, 'consumables', ())
        slot = next((s for s in consumables[3:] if s is not None and s.spec.ident == item.ident), None)
        if slot is None or ready_at <= now:
            return
        slot.uses += 1
        slot.activated_at = now
        slot.active_until = now
        slot.ready_at = ready_at
        arena._consumables(vehicle, max(now, vehicle.consumable_clock), refresh_cooldowns=True)

    def fire(self, arena, vehicle, now) -> bool:
        """Consume the trigger whenever an item is equipped, including rejected uses."""
        state = self._state(vehicle)
        if state is None or state.item is None:
            return False
        if not self._eligible(arena, vehicle):
            return True
        item = state.item
        if state.action is not None:
            if state.action.ends_at > now:
                self._notify(arena, vehicle, Notice.BUSY)
                return True
            self._advance_action(arena, vehicle, state, now)
            if self._state(vehicle) is not state or state.item is not item:
                return True
        if state.ready_at.get(item.ident, 0.) > now:
            self._notify(arena, vehicle, Notice.RELOADING)
            return True
        state.action = UseState(now, now + item.windup, now + item.duration)
        ready_at = now + item.duration + item.reload
        state.ready_at[item.ident] = ready_at
        self._publish(arena, vehicle, now)
        self._sync_slot_cooldown(arena, vehicle, item, ready_at, now)
        if item.on_fire is not None:
            item.on_fire(ItemUse(arena, vehicle, item, now, state.runtime))
        if not item.windup:
            self._advance_action(arena, vehicle, state, now)
        return True

    def _advance_action(self, arena, vehicle, state, now):
        action = state.action
        if action.hit_pending and action.hits_at <= now:
            action.hit_pending = False
            item = state.item
            hit = item.apply(ItemUse(arena, vehicle, item, now, state.runtime))
            if not hit:
                self._notify(arena, vehicle, Notice.NO_TARGET)
            elif (item.hit_reload is not None and self._state(vehicle) is state
                  and state.action is action and state.item is item):
                ready_at = action.ends_at + item.hit_reload
                state.ready_at[item.ident] = ready_at
                self._publish(arena, vehicle, now)
                self._sync_slot_cooldown(arena, vehicle, item, ready_at, now)
        if self._state(vehicle) is state and state.action is action and action.ends_at <= now:
            state.action = None
            self._publish(arena, vehicle, now)

    def cancel_action(self, arena, vehicle, now):
        """Stop an in-progress action on transport loss, retaining equipment and cooldown."""
        state = self._state(vehicle)
        if state is not None and state.action is not None:
            state.action = None
            self._publish(arena, vehicle, now)

    def stow_for_branch(self, arena, vehicle, now):
        """Keep cooldowns on this life while removing the model and pending hit."""
        state = self._state(vehicle)
        if state is not None and state.item is not None:
            previous = state.item
            state.item = state.action = None
            state.runtime.clear()
            self._refresh_mobility(arena, vehicle, now, previous)
            if (media := getattr(arena, 'sense_media', None)) is not None:
                media.stop_owner(arena, vehicle.entity_id, item_only=True)
            state.toggle_at = max(state.toggle_at, now + TOGGLE_DELAY)
            self._publish(arena, vehicle, now)

    def tick(self, arena, now):
        for entity, state in tuple(self._loadouts.items()):
            if self._loadouts.get(entity) is not state:
                continue
            vehicle = arena.vehicles.get(entity)
            if vehicle is None or vehicle.generation != state.generation:
                del self._loadouts[entity]
                if state.item is not None:
                    arena.emit('sense_item', entity, state=None)
            elif not vehicle.alive or arena.finished_at or arena.world is None:
                self.clear(arena, vehicle)
            elif entity == getattr(getattr(arena, 'time_stop', None), 'entity', None):
                self.stow_for_branch(arena, vehicle, now)
            elif state.action is not None:
                if not arena._player_attached(vehicle):
                    # An interrupted action cannot hit while the owner is absent.
                    # Retain the equipment and current cooldown on this life.
                    state.action.hit_pending = False
                self._advance_action(arena, vehicle, state, now)
            if (vehicle is not None and self._state(vehicle) is state and (item := state.item) is not None
                    and item.on_tick is not None and arena._player_attached(vehicle)):
                item.on_tick(ItemUse(arena, vehicle, item, now, state.runtime))
        if self._world_effects and not arena.finished_at and arena.world is not None:
            self._world_effects[:] = [effect for effect in self._world_effects if effect(arena, now)]

    def clear(self, arena, vehicle):
        state = self._state(vehicle)
        if state is not None:
            del self._loadouts[vehicle.entity_id]
            if state.item is not None:
                self._refresh_mobility(arena, vehicle, arena.simulation_time, state.item)
                if (media := getattr(arena, 'sense_media', None)) is not None:
                    media.stop_owner(arena, vehicle.entity_id, item_only=True)
                arena.emit('sense_item', vehicle.entity_id, state=None)

    def think(self, arena, vehicle, item, target, now):
        """Equip when a bot has a usable target, or put its normal gun back in play."""
        if item.bot_wants is None or not self._eligible(arena, vehicle):
            return
        wants = item.bot_wants(ItemUse(arena, vehicle, item, now), target)
        current = self.equipped(vehicle)
        if (wants and current is None) or (not wants and current == item):
            self.toggle(arena, vehicle, item, now)


DEMO_REACH = 8.


def _demo_apply(use):
    hit = use.raycast(DEMO_REACH)
    if hit is None:
        return False
    direction = use.arena.shot_ray(use.vehicle)[1]
    length = math.hypot(direction[0], direction[2])
    if length <= 1e-8:
        return False
    if not use.impulse(hit.target, (18. * direction[0] / length, 2.8, 18. * direction[2] / length)):
        return False
    use.effect(big_boss.BLAST_WAVE.compact_id)
    return True


def _demo_wants(use, target):
    hit = use.raycast(DEMO_REACH) if target is not None else None
    return hit is not None and hit.target is target


DEMO_ITEM = Item(249, Attachment(1, Mount.MUZZLE, position=(0., 0., .15)),
                 _demo_apply, windup=.22, duration=.68, reload=1.6, animation=1, bot_wants=_demo_wants)
