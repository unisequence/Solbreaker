"""Adapters for the pinned Hellgames abilities and elixir upgrade catalog."""
from copy import copy
from dataclasses import replace
import math

from .. import mad_games, uprising as up
from ..consumables import ConsumableSpec
from .ability import Ability

_ACTIVE_ART = '~res:/Gfx/Shared/tank-supply/consumables/2019_Halloween/consumable_'
_PASSIVE_ART = '~res:/Gfx/Shared/tank-supply/provisions/2019_Halloween/provision_'


def _activate(ctx):
    return ctx.arena._activate_consumable(ctx.vehicle, ctx.state, ctx.now)


def _rewind(ctx):
    return ctx.arena._activate_uprising_time_jump(ctx.vehicle, ctx.state, ctx.now)


def _play_dead(ctx):
    return ctx.arena._activate_uprising_play_dead(ctx.vehicle, ctx.state, ctx.now)


def _branch_play_dead(branch):
    return branch.queue_ability_effect(branch.tanks[branch.entity], 'hellgames:' + up.PLAY_DEAD.tag, ())


def active_play_dead(vehicle, at):
    return next((s.uses for s in vehicle.consumables if s and s.spec is up.PLAY_DEAD
                 and s.activated_at <= at < s.active_until), 0)


def mark_remaining(arena, owner, vehicle, at):
    status = up.effects(arena)
    if status:
        mark = status.mark_for(vehicle.entity_id, owner.team)
        if mark and mark.team == owner.team and mark.start <= at < mark.end:
            return mark.end - at
    return 0.


def _target(ctx):
    return ctx.arena._activate_uprising_targeted(ctx.vehicle, ctx.state, ctx.now, None, aim_ray=ctx.aim_ray)


def _branch_target(spec):
    def invoke(branch):
        target = branch.target_ahead(up.CURSE_RANGE if spec is up.CURSE else None)
        if target is None or target.identity in branch.play_dead:
            return False
        if spec is up.HUNTERS_MARK:
            if branch.time < branch.hellgames_marks.get(target.identity, 0.):
                return False
            branch.hellgames_marks[target.identity] = branch.time + spec.duration
        branch.queue_ability_effect(target, 'hellgames:' + spec.tag, (spec.duration,))
        return True
    return invoke


def _branch_rewind(branch):
    frames = getattr(branch, 'hellgames_rewinds', ())
    frame = next((f for f in reversed(frames) if f[0] <= branch.time - up.REWIND_SECONDS), None)
    if frame is None:
        return False
    _, pose, motion, speed, health = frame
    if not branch.world.can_resume_pose(branch.entity, pose, grounded=motion.grounded):
        return False
    branch.world.relocate_training_body(branch.entity, pose, motion=copy(motion))
    branch.speed = speed
    branch.health[branch.entity] = health
    branch.queue_ability_effect(branch.tanks[branch.entity], 'hellgames:' + up.TIME_JUMP.tag, (health,))
    return True


def record_branch_rewind(branch):
    if up.TIME_JUMP.ident not in branch.consumables or branch.steps % up.REWIND_SAMPLE_STEPS:
        return
    if not hasattr(branch, 'hellgames_rewinds'):
        from collections import deque
        branch.hellgames_rewinds = deque(maxlen=48)
    branch.hellgames_rewinds.append((branch.time, branch.pose, copy(branch.world.motion[branch.entity]),
                                     branch.speed, branch.health[branch.entity]))


def branch_shell_factor(branch):
    factor = 1.
    for ident in branch.consumables:
        upgrade = UPGRADE_BY_ID.get(ident)
        if upgrade is not None:
            factor *= upgrade.damage
            if upgrade.fortune_chance and branch.rng.random() < upgrade.fortune_chance:
                factor *= 1.25
    return factor


def branch_drive(branch, drive):
    # Captured drive includes the cloak that was active on entry. If both are
    # assigned the regular Moonwalk takes precedence over the respawn variant.
    def active_cloak(at):
        for spec in reversed(up.CLOAKS):
            slot = branch.consumables.get(spec.ident)
            if slot and slot.uses and slot.activated_at <= at < slot.active_until:
                return spec
        return None
    if not hasattr(branch, 'initial_hellgames_cloak'):
        branch.initial_hellgames_cloak = next((s.spec for spec in reversed(up.CLOAKS)
            for s in branch.snapshot.consumables if s.spec.ident == spec.ident and s.uses
            and s.activated_at <= 0. < s.active_until), None)
    initial = branch.initial_hellgames_cloak
    current = active_cloak(branch.time)
    if initial is current:
        return drive
    power = (current.engine_factor if current else 1.) / (initial.engine_factor if initial else 1.)
    bias = (current.forward_bias_kmh if current else 0.) - (initial.forward_bias_kmh if initial else 0.)
    return replace(drive, power_factor=drive.power_factor * power,
                   speed_bias=(drive.speed_bias[0] + bias / 3.6, drive.speed_bias[1]))


def branch_impact(branch, action, impact, target):
    """Spend each unlocked shot effect on this branch and journal hits against frozen lives."""
    collision = impact.collision or impact.result.hit is not None
    penetrated = (branch._enemy(target) and not target.sandbox_god_mode and target.attached
                  and impact.result.outcome == 'penetrated' and impact.result.damage > 0
                  and (action, target.identity) not in branch.play_dead_shots)
    bonus = 0
    for ident, slot in branch.consumables.items():
        upgrade = UPGRADE_BY_ID.get(ident)
        if upgrade is None or not upgrade.cooldown:
            continue
        inferno = upgrade is up.INFERNO
        if not (collision if inferno else penetrated) or not slot.activate(impact.at):
            continue
        slot.ready_at = impact.at + (slot.ready_at - impact.at) / branch.level.cooldown_multiplier
        center = impact.point if inferno else target.body.pose.position
        nearby = []
        for tank in branch.tanks.values():
            if (not branch._enemy(tank) or not tank.attached or tank.sandbox_god_mode
                    or not inferno and tank is target):
                continue
            distance = math.dist(center, tank.body.pose.position)
            if distance <= upgrade.radius:
                nearby.append((distance, tank.identity.ident, tank))
        if inferno:
            branch.queue_shot_visual(impact.at, action, 'uprising_inferno_fx', point=impact.point)
            damage = int(branch.health[branch.entity] * upgrade.damage_factors[0] + .5)
            for _, _, tank in nearby:
                branch._damage(action, impact.at, tank, damage)
        else:
            bonus += int(impact.shell.damage * upgrade.damage_factors[0] + .5)
            origin, point = target.identity, impact.point
            for i, ((_, _, tank), factor) in enumerate(zip(sorted(nearby), upgrade.damage_factors[1:]), 1):
                at = impact.at + i * up.CHAIN_HOP_SECONDS
                x, y, z = tank.body.pose.position
                end = x, y + 1., z
                branch.queue_shot_visual(at, action, 'uprising_lightning_fx', tank.identity.ident,
                                         start_entity=origin.ident,
                                         start_generation=origin.generation,
                                         target_generation=tank.identity.generation, start=point, end=end)
                branch._damage(action, at, tank, int(impact.shell.damage * factor + .5))
                origin, point = tank.identity, end
    return replace(impact, result=replace(impact.result, damage=impact.result.damage + bonus)) if bonus else impact


def _ready_threat(ctx):
    return ctx.vehicle.health < ctx.vehicle.max_health * .75


def _want_rewind(ctx):
    state = up.effects(ctx.arena)
    frame = state.rewind_frame(ctx.vehicle.entity_id, ctx.now)
    return frame is not None and frame.health - ctx.vehicle.health >= ctx.vehicle.max_health * .15


def _remove_targeted(ctx):
    arena = ctx.arena
    status = up.effects(arena)
    source = ctx.vehicle.entity_id
    if ctx.state.spec is up.CURSE:
        for entity, item in tuple(status.curses.items()):
            if item.source == source:
                arena._clear_uprising_curse(entity)
    else:
        for entity, item in tuple(status.iter_marks()):
            if item.source == source:
                arena._clear_uprising_mark(entity, item.team)


# Existing combat code recognizes the original consumable objects by identity.
ACTIVE = (
    (up.BERSERK, 'berserk', '#artefacts:berserk_hellgames/name', _activate, lambda c: c.distance() < 150., lambda b: True),
    (up.HUNTERS_MARK, 'hunters-mark', '#artefacts:hunters_mark_hellgames/name', _target, lambda c: True, _branch_target(up.HUNTERS_MARK)),
    (up.CURSE, 'curse', '#artefacts:curse/name', _target, lambda c: c.distance() <= up.CURSE_RANGE, _branch_target(up.CURSE)),
    (up.TORNADO, 'vortex', '#artefacts:tornado_hellgames/name', _target, lambda c: True, _branch_target(up.TORNADO)),
    (up.TIME_JUMP, 'return-in-time', 'consumables/returnInTime/Name', _rewind, _want_rewind, _branch_rewind),
    (up.PLAY_DEAD, 'pretend-dead', '#artefacts:pretendDead/name', _play_dead, _ready_threat, _branch_play_dead),
)

# Retain the existing HUD IDs for the highest grade in each upgrade family.
_PASSIVES = {
    181: ('engineBoostImproved', 'engine-boost_2'),
    183: ('damageBoostImproved', 'damage-boost_2'),
    185: ('reloadBoostImproved', 'reload-boost_2'),
    187: ('rammingImproved', 'ramming_2'),
    189: ('fortuneStrong', 'fortune_2'),
    190: ('enemyReloadTime', 'enemy-reload-time'),
    191: ('duplet', 'duplet'),
    192: ('ghost', 'ghost'),
    193: ('splash', 'splash'),
    195: ('lightningImproved', 'lightning_2'),
}
UPGRADE_BY_ID = {ident: up.UPGRADES[ident - 180] for ident in _PASSIVES}

def _upgrade_ability(ident, upgrade, name, art):
    shot = upgrade.cooldown > 0
    spec = ConsumableSpec(name, ident, (ident << 8) | 0xfb, 0., upgrade.cooldown)
    return Ability(spec, (_ACTIVE_ART if shot else _PASSIVE_ART) + art + '_s',
                   ('consumables/' if shot else 'provisions/') + name + '/Name', passive=True)


ABILITIES = (
    *(Ability(s, _ACTIVE_ART + art + '_s', key, activate, think, branch,
              on_remove=_remove_targeted if s in (up.CURSE, up.HUNTERS_MARK) else None)
      for s, art, key, activate, think, branch in ACTIVE),
    *(_upgrade_ability(ident, UPGRADE_BY_ID[ident], name, art)
      for ident, (name, art) in _PASSIVES.items()),
)


class Effects(up.BattleState):
    """Source grades from each life. Ordinary Uprising still purchases them."""
    independent_marks = True

    def __init__(self, vehicles, rng):
        super().__init__(rng)
        self.vehicles = vehicles
        self._installed = {}
        self.cloaks = {}

    def update_cloak(self, arena, vehicle, now):
        entity = vehicle.entity_id
        was_hidden = vehicle.mad_cloaked or vehicle.mad_unspotted
        previous = self.cloaks.get((entity, vehicle.generation), ())
        exposed = self.exposes(entity, now)
        eclipse = up.active_cloak(vehicle, now)
        current = tuple(spec for spec in (eclipse, mad_games.CHAMELEON)
                        if spec and not exposed and mad_games.active(vehicle, spec, now))
        if current == previous and not exposed:
            return
        arena._set_vehicle_cloak(vehicle, bool(current), now)
        if vehicle.sense_spotted_by is None:
            vehicle.mad_unspotted = False
        if current:
            vehicle.mad_spotted_until = 0.
            arena._clear_mad_irradiator(vehicle)
            self.cloaks[entity, vehicle.generation] = current
        else:
            self.cloaks.pop((entity, vehicle.generation), None)
        for spec in dict.fromkeys((*previous, *current)):
            active = spec in current
            if active == (spec in previous):
                continue
            if spec is mad_games.CHAMELEON:
                viewers = (tuple(sorted(vehicle.sense_spotted_by))
                           if vehicle.sense_spotted_by is not None else None)
                arena.emit('mad_chameleon_fx', entity, active=active, spotted=not was_hidden if active else True,
                           viewers=viewers,
                           skip_owner=bool(arena.time_stop and arena.time_stop.entity == entity))
            else:
                arena.emit('uprising_cloak_fx', entity, compact_id=spec.compact_id, active=active, at=now)
        if vehicle.sense_spotted_by is not None:
            if current or exposed:
                arena._set_mad_spotted(vehicle, exposed, now)
        else:
            arena._publish_mad_visibility(vehicle, was_hidden, now)

    def _loadout(self, entity):
        slots = self.vehicles[entity].consumables
        cached = self._installed.get(entity)
        if cached is None or cached[0] is not slots:
            families = {}
            for slot in slots[3:]:
                upgrade = UPGRADE_BY_ID.get(slot.spec.ident) if slot else None
                if upgrade:
                    families.setdefault(upgrade.family, []).append((upgrade, slot))
            self._installed[entity] = slots, families
            return families
        return cached[1]

    def upgrade(self, entity, family):
        rows = self._loadout(entity).get(family, ())
        if not rows:
            return up._UNOWNED
        result = rows[0][0]
        for item, _ in rows[1:]:
            result = replace(result, engine=result.engine * item.engine,
                             speed_kmh=result.speed_kmh + item.speed_kmh,
                             damage=result.damage * item.damage, reload=result.reload * item.reload,
                             ram_out=result.ram_out * item.ram_out, ram_in=result.ram_in * item.ram_in)
        return result

    def shell_damage_factor(self, entity, random_sample):
        factor = self.upgrade(entity, 'damage').damage
        for item, _ in self._loadout(entity).get('fortune', ()):
            if random_sample() < item.fortune_chance:
                factor *= 1.25
        return factor

    def trigger_shot_upgrades(self, entity, family, now, cooldown_limit=None):
        return tuple((item, slot.ready_at - now) for item, slot in self._loadout(entity).get(family, ())
                     if slot.activate(now))


def apply_branch_effect(arena, owner, target, effect_name, data, at):
    state = up.effects(arena)
    if state is None or not target.alive:
        return False
    if effect_name in (up.PLAY_DEAD.tag, up.TIME_JUMP.tag):
        if target is not owner:
            return False
        if effect_name == up.TIME_JUMP.tag:
            hp, = data
            hp = min(target.max_health, max(1, hp))
            if target.health < hp:
                arena._heal_health(owner, target, hp - target.health)
            elif target.health > hp:
                target.health = hp
                arena.emit('health', target.entity_id, target.entity_id, health=hp)
        arena._stop_fire(target, at, 'time_jump' if data else 'play_dead', fire_advanced=True)
        arena._clear_uprising_mark(target.entity_id)
        arena._clear_uprising_curse(target.entity_id)
        if effect_name == up.TIME_JUMP.tag:
            timeline = getattr(arena, 'time_stop', None)
            arena.emit('uprising_rewind_fx', target.entity_id, modifiers=arena.state_modifiers(target),
                       skip_owner=up.TIME_JUMP.compact_id in getattr(timeline, 'sense_one_shot_fx', ()))
        return True
    if effect_name == 'breakPlayDead':
        return (data == (active_play_dead(target, at),) and arena._end_uprising_play_dead(target, at))
    if effect_name == up.TORNADO.tag:
        return arena._uprising_rotate_target(target, now=at)
    if effect_name not in (up.CURSE.tag, up.HUNTERS_MARK.tag):
        return False
    duration, = data
    if duration <= 0. or not math.isfinite(duration):
        return False
    curse = effect_name == up.CURSE.tag
    entity = target.entity_id
    previous = state.curses.get(entity) if curse else state.mark_for(entity, owner.team)
    if previous and at < previous.end:
        return False
    applied = up.TargetAbility(owner.entity_id, owner.team, at, at + duration)
    if curse:
        state.curses[entity] = applied
        arena.emit('uprising_curse_fx', entity, active=True)
    else:
        state.put_mark(entity, applied)
        arena.emit('uprising_mark_fx', entity, effects=state.vehicle_effects(entity))
    return True
