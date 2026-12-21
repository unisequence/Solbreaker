"""Per-life ability assignments shared by local, worker and reconnect paths."""
import math
import random

from ..gravity import PRACTICE_COOLDOWN
from ..consumables import ConsumableSpec, ConsumableState, GRAVITY_JUMP_SPEC, READY
from ..consumables import gravity_jump
from .ability import Ability, Activation
from .banana import BANANA_ABILITY
from .banhammer import BANHAMMER_ABILITY
from .madness import ABILITIES as MAD_ABILITIES, apply_branch_effect as apply_mad_effect
from .boss import ABILITIES as BOSS_ABILITIES
from .clapper import CLAPPER_ABILITY
from .fish import FISH_ABILITY
from .items import DEMO_ITEM, Notice
from .hellgames import ABILITIES as HELL_ABILITIES, apply_branch_effect as apply_hell_effect
from .megaphone import MEGAPHONE_ABILITY
from .plunger import PLUNGER_ABILITY
from .swapper import SWAPPER_ABILITY


def _jump(ctx):
    return ctx.arena._gravity_jump(ctx.vehicle)


def _time_stop(ctx):
    timeline = ctx.arena.time_stop
    return bool(timeline and timeline.activate_vehicle(ctx.vehicle))


def _bot_wants_time_stop(ctx):
    from ..arena_time_stop import equipment_blocks_time_stop
    timeline = ctx.arena.time_stop
    return bool(timeline and timeline.ready and timeline.entity is None and timeline.pending is None
                and not ctx.arena._fire_active(ctx.vehicle) and ctx.distance() < 160.
                and not equipment_blocks_time_stop(ctx.arena, ctx.vehicle, ctx.now))


def _branch_jump(branch):
    mass = branch.tanks[branch.entity].mass
    return gravity_jump(branch.world, branch.entity, branch.speed, branch.pose.yaw, mass,
                        protect_landing=True) is not None


TIME_STOP = ConsumableSpec('senseTimeStop', 250, (250 << 8) | 0xfb, 15., 30.)
_SPRITES = '~res:/Gfx/Shared/tank-supply/consumables/'
CATALOG = (
    Ability(GRAVITY_JUMP_SPEC, _SPRITES + '2021_Lunar/normal/consumable_jump_s',
            '#artefacts:jump/name', _jump, lambda c: c.distance() < 65., _branch_jump),
    *MAD_ABILITIES,
    Ability(TIME_STOP, '~res:/SolbreakerTimeStop/clock', '#solbreaker:TimeStop/Name',
            _time_stop, _bot_wants_time_stop),
    *HELL_ABILITIES,
    *BOSS_ABILITIES,
    CLAPPER_ABILITY,
    FISH_ABILITY,
    BANHAMMER_ABILITY,
    PLUNGER_ABILITY,
    BANANA_ABILITY,
    MEGAPHONE_ABILITY,
    SWAPPER_ABILITY,
)
DEMO_ABILITY = Ability(ConsumableSpec('senseImpulseTool', DEMO_ITEM.ident, (DEMO_ITEM.ident << 8) | 0xfb,
                                     0., 0.),
                       BOSS_ABILITIES[0].icon, 'Local/Sense/ImpulseTool/Name', item=DEMO_ITEM)
BRANCH_ACTIONS = {a.spec.ident: a.in_branch for a in CATALOG if a.in_branch}
BRANCH_EFFECTS = {
    'mad': apply_mad_effect,
    'hellgames': apply_hell_effect,
}
ACTIVE_COUNT = 3
PASSIVE_COUNT = 2
CLOSE_IDS = frozenset((21, 46, 62, 246, 247, 248))
RANGED_IDS = frozenset((26, 36, 42, 43, 67, 72, 245, 252))
# Redundant passive families that should not be dealt together in one life:
# ramming (161/187) and on-hit lifesteal (160/222).
PASSIVE_EXCLUSIONS = (
    frozenset((161, 187)),
    frozenset((160, 222)),
)


def _excluded_passives(ident):
    blocked = {ident}
    for group in PASSIVE_EXCLUSIONS:
        if ident in group:
            blocked.update(group)
    return blocked


def active_slot(ident):
    if ident in CLOSE_IDS:
        return 0
    if ident in RANGED_IDS:
        return 1
    return 2


DEBUG_PERKS_ENV = 'SOLBREAKER_SENSE_DEBUG_PERKS'


def debug_perk_slots(value, catalog=CATALOG):
    """Parse optional overrides in 7, 8, 9, passive, passive order."""
    if not value:
        return ()
    entries = value.split(',')
    if len(entries) > ACTIVE_COUNT + PASSIVE_COUNT:
        raise ValueError(f'{DEBUG_PERKS_ENV} accepts at most five slots')
    by_id = {str(a.spec.ident): a for a in catalog}
    by_tag = {a.spec.tag: a for a in catalog}
    slots = []
    for index, key in enumerate(map(str.strip, entries)):
        if key in ('', '-'):
            slots.append(None)
            continue
        ability = by_id.get(key) or by_tag.get(key)
        if (ability is None or ability in slots
                or ability.passive != (index >= ACTIVE_COUNT)
                or not ability.passive and active_slot(ability.spec.ident) != index):
            slot = str(7 + index) if index < ACTIVE_COUNT else f'passive {index - ACTIVE_COUNT + 1}'
            raise ValueError(f'{DEBUG_PERKS_ENV}: invalid or duplicate perk {key!r} in slot {slot}')
        slots.append(ability)
    return tuple(slots) + (None,) * (ACTIVE_COUNT + PASSIVE_COUNT - len(slots))


class AbilityLoadouts:
    def __init__(self, battle_seed, catalog=CATALOG, branch_effects=BRANCH_EFFECTS, *, demo=False, debug_perks=""):
        self.seed = battle_seed
        self.catalog = tuple(catalog)
        self.by_id = {ability.spec.ident: ability for ability in self.catalog}
        self.demo = demo
        self.active_pool = tuple(ability for ability in self.catalog if not ability.passive)
        slots = [[] for _ in range(ACTIVE_COUNT)]
        for ability in self.active_pool:
            slots[active_slot(ability.spec.ident)].append(ability)
        self.active_slots = tuple(tuple(slot) for slot in slots)
        self.passive_pool = tuple(ability for ability in self.catalog if ability.passive)
        if len(self.by_id) != len(self.catalog):
            raise ValueError('Registered ability identifiers must be unique')
        if len(self.active_pool) < ACTIVE_COUNT or len(self.passive_pool) < PASSIVE_COUNT:
            raise ValueError('At least three active and two passive abilities are required')
        if any(type(ident) is not int or not 1 <= ident <= 255 for ident in self.by_id):
            raise ValueError('Ability identifiers must fit the native slot registry')
        if demo:
            self.by_id[DEMO_ITEM.ident] = DEMO_ABILITY
        self.branch_effects = dict(branch_effects)
        self.pending = {}
        self.debug_slots = debug_perk_slots(debug_perks, self.catalog)

    def _draw(self, vehicle, generation):
        rng = random.Random(f'{self.seed}:abilities:{vehicle.entity_id}:{generation}')
        actives = [rng.choice(slot) if slot else None for slot in self.active_slots]
        pinned = self.debug_slots if self.debug_slots and vehicle.account_id is not None else ()
        for index, perk in enumerate(pinned[:ACTIVE_COUNT]):
            if perk is not None:
                actives[index] = perk
        if None in actives:
            # Custom catalogs need not provide an ability for every role.
            remaining = tuple(ability for ability in self.active_pool if ability not in actives)
            fallback = iter(rng.sample(remaining, actives.count(None)))
            actives = [next(fallback) if ability is None else ability for ability in actives]
        if self.demo and vehicle.account_id is not None and (not pinned or pinned[0] is None):
            actives[0] = DEMO_ABILITY
        pinned_passives = pinned[ACTIVE_COUNT:]
        chosen_passives = [None] * PASSIVE_COUNT
        blocked_ids = set()
        for index, perk in enumerate(pinned_passives):
            if perk is not None:
                chosen_passives[index] = perk
                blocked_ids.update(_excluded_passives(perk.spec.ident))
        for index in range(PASSIVE_COUNT):
            if chosen_passives[index] is not None:
                continue
            pool = tuple(perk for perk in self.passive_pool if perk.spec.ident not in blocked_ids)
            if not pool:
                pool = tuple(perk for perk in self.passive_pool if perk not in chosen_passives)
            pick = rng.choice(pool)
            chosen_passives[index] = pick
            blocked_ids.update(_excluded_passives(pick.spec.ident))
        return (*actives, *chosen_passives)

    def prepare_respawn(self, vehicle):
        generation = vehicle.generation + 1
        self.pending[vehicle.entity_id] = (generation, self._draw(vehicle, generation))
        return self.preview(vehicle)

    def preview(self, vehicle):
        pending = self.pending.get(vehicle.entity_id)
        if pending is None or pending[0] != vehicle.generation + 1:
            return None
        generation, abilities = pending
        return generation, tuple(ability.spec.ident for ability in abilities)

    def spawn(self, vehicle, *, arena=None):
        # The owner and its mirror construct each life independently.
        if self.specs(vehicle) and getattr(vehicle, 'sense_ability_life', None) == vehicle.generation:
            return
        vehicle.sense_mad_passives = frozenset()
        equipment = vehicle.consumables[:3]
        pending = self.pending.pop(vehicle.entity_id, None)
        chosen = (pending[1] if pending and pending[0] == vehicle.generation
                  else self._draw(vehicle, vehicle.generation))
        vehicle.consumables = (*equipment, *((None,) * (3 - len(equipment))),
                               *(ConsumableState(a.spec, cooldown_limit=PRACTICE_COOLDOWN
                                                 if a.spec is GRAVITY_JUMP_SPEC else None) for a in chosen))
        vehicle.sense_ability_life = vehicle.generation
        for ability, state in zip(chosen, vehicle.consumables[3:]):
            if ability.on_spawn:
                ability.on_spawn(Activation(arena, vehicle, state, arena.simulation_time if arena else 0.))

    def specs(self, vehicle):
        return tuple(slot.spec for slot in vehicle.consumables[3:] if slot is not None
                     and slot.spec.ident in self.by_id)

    def remove(self, arena, vehicle, now, *, detach=False):
        if (equipment := getattr(arena, 'sense_equipment', None)) is not None:
            equipment.clear(arena, vehicle)
        for state in vehicle.consumables[3:3 + ACTIVE_COUNT + PASSIVE_COUNT]:
            if state is None:
                continue
            ability = self.by_id.get(state.spec.ident)
            state.stop(now)
            if ability and ability.on_remove and not detach:
                ability.on_remove(Activation(arena, vehicle, state, now))
        if detach and vehicle.alive:
            arena._consumables(vehicle, max(now, vehicle.consumable_clock))

    def apply_branch_effect(self, arena, source, target, effect, now):
        family, _, name = effect.name.partition(':')
        apply = self.branch_effects.get(family)
        return bool(apply and apply(arena, source, target, name, effect.data, now))

    def passive(self, ident):
        ability = self.by_id.get(ident)
        return bool(ability and ability.passive)

    def activate(self, arena, vehicle, slot, now, *, aim_ray=None):
        if (type(slot) is not int or not 0 <= slot < ACTIVE_COUNT or not vehicle.alive
                or not arena.started or arena.finished_at or slot + 3 >= len(vehicle.consumables)):
            return False
        state = vehicle.consumables[slot + 3]
        ability = self.by_id.get(state.spec.ident) if state is not None else None
        if ability is None or ability.passive:
            return False
        branch = getattr(arena, 'time_stop', None)
        if ability.item is not None:
            if branch and branch.entity == vehicle.entity_id:
                if arena.sense_equipment.equipped(vehicle) is ability.item:
                    return arena.sense_equipment.toggle(arena, vehicle, ability.item, now)
                arena.emit('sense_item_notice', vehicle.entity_id, reason=int(Notice.BUSY))
                return False
            return arena.sense_equipment.toggle(arena, vehicle, ability.item, now)
        if branch and branch.entity == vehicle.entity_id:
            return branch.request_ability(state.spec.ident, aim_ray=aim_ray)
        if ability.invoke is None or state.state_at(now).state != READY:
            return False
        return ability.invoke(Activation(arena, vehicle, state, now, aim_ray=aim_ray))

    def think(self, arena, vehicle, target, now):
        if not vehicle.alive or target is None or not target.alive:
            return
        for i, state in enumerate(vehicle.consumables[3:3 + ACTIVE_COUNT]):
            ability = self.by_id.get(state.spec.ident) if state else None
            if ability and ability.item:
                arena.sense_equipment.think(arena, vehicle, ability.item, target, now)
            if (ability and ability.bot_wants and state.state_at(now).state == READY and
                    ability.bot_wants(Activation(arena, vehicle, state, now, target))):
                self.activate(arena, vehicle, i, now)
