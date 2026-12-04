"""Mad Games abilities using the same vehicle and damage controllers as arcade."""
import math

from .ability import Ability
from .. import mad_games
from ..consumables import ConsumableSpec

_SPRITES = '~res:/Gfx/Shared/tank-supply/'
_MAD = _SPRITES + 'consumables/2020_Mad-games/normal/consumable_'


def _dash(ctx):
    return ctx.arena._activate_mad_dash(ctx.vehicle, ctx.state, ctx.now)


def _activate(ctx):
    return ctx.arena._activate_consumable(ctx.vehicle, ctx.state, ctx.now)


def _irradiator(ctx):
    return ctx.arena._activate_mad_irradiator(ctx.vehicle, ctx.state, ctx.now, None, aim_ray=ctx.aim_ray)


def _branch_dash(branch):
    if branch.drive.engine_destroyed or branch.drive.broken_track:
        return False
    speed, dx, dz = mad_games.dash_velocity(branch.engine_mode[1], branch.pose.yaw)
    motion = branch.world.motion[branch.entity]
    if not motion.grounded:
        return branch.world.add_airborne_velocity(branch.entity, (dx, 0., dz))
    ground = branch.ground_motion
    mad_games.ground_dash(motion, (ground if ground and ground.active else None,), dx, dz)
    branch.speed += speed
    return True


def _branch_irradiator(branch):
    target = branch.target_ahead()
    if target is None or branch.ability_marks.get(target.identity, 0.) > branch.time:
        return False
    branch.ability_marks[target.identity] = branch.time + mad_games.IRRADIATOR.duration
    return branch.queue_ability_effect(target, 'mad:irradiator', ())


def _branch_discharge(branch):
    amount = max(1, round(branch.tanks[branch.entity].max_health * mad_games.DISCHARGE_HP_COST))
    if branch.health[branch.entity] <= amount:
        return False
    branch.health[branch.entity] -= amount
    branch.ledger.record(branch.current_ability_action, branch.time, branch.snapshot.owner,
                         'ability_cost', amount, shell_hit=False)
    return branch.queue_ability_effect(branch.snapshot.owner, 'mad:discharge', ())


def _lined_up(ctx):
    x, _, z = ctx.vehicle.pose.position
    tx, _, tz = ctx.target.pose.position
    return (12. <= ctx.distance() <= 48. and
            abs(math.remainder(math.atan2(tx-x, tz-z) - ctx.vehicle.pose.yaw, math.tau)) < .18)


def apply_branch_effect(arena, source, target, name, data, now):
    if name == 'discharge' and target is source:
        ident = mad_games.DISCHARGE.compact_id
        timeline = getattr(arena, 'time_stop', None)
        arena.emit('provision_effect', source.entity_id, compact_id=ident, argument=2,
                   allies_only=mad_games.concealed(source, 3 - source.team),
                   skip_owner=ident in getattr(timeline, 'sense_one_shot_fx', ()))
        return True
    if name == 'uranium':
        ready = next((s for s in target.consumables if s and s.spec is mad_games.URANIUM_SHIELD), None)
        if ready is not None and ready.activate(now):
            arena._consumables(target, now)
            return True
        return False
    if name == 'reflect':
        previous_health = source.health
        arena._apply_mad_reflected_damage(target, source, data[0], now)
        return source.health != previous_health
    if name == 'toxic_stare':
        target.mad_revenge[source.entity_id, source.generation] = now + mad_games.REVENGE_DURATION
        arena._publish_mad_revenge(target)
        return True
    if (name != 'irradiator' or source.team == target.team or not arena._player_attached(target)
            or mad_games.concealed(target, source.team)):
        return False
    previous = arena.mad_irradiated.get(target.entity_id)
    if previous and now < previous.end:
        return False
    mark = mad_games.Irradiated(source.team, now, now + mad_games.IRRADIATOR.duration, source.entity_id)
    arena.mad_irradiated[target.entity_id] = mark
    arena._publish_state_modifiers(target)
    arena.emit('mad_vehicle_effects', target.entity_id, effects=mad_games.irradiation_effects(mark))
    return True


def _passive(ident, tag, role, icon):
    spec = ConsumableSpec(tag, ident, (mad_games.PASSIVE_PROVISIONS[role] << 8) | 0xfd, 0., 0.)

    def install(ctx):
        ctx.vehicle.sense_mad_passives = getattr(ctx.vehicle, 'sense_mad_passives', frozenset()) | {role}

    def remove(ctx):
        ctx.vehicle.sense_mad_passives -= {role}
        if role == mad_games.COORDINATOR:
            ctx.vehicle.mad_coordinator_allies = 0

    return Ability(spec, icon, f'#artefacts:{tag}/name', passive=True,
                   on_spawn=install, on_remove=remove)


ABILITIES = (
    Ability(mad_games.ACCELERATOR, _MAD + 'dash_s', '#artefacts:dash/name',
            _dash, _lined_up, _branch_dash),
    Ability(mad_games.HIGH_OCTANE, _MAD + 'forsage_s', '#artefacts:afterburner_ability/name',
            _activate, lambda ctx: ctx.distance() > 25., lambda branch: True),
    Ability(mad_games.CHAMELEON, _MAD + 'moonwalk_s', '#artefacts:moonwalk/name',
            _activate, lambda ctx: ctx.distance() > 55., lambda branch: True),
    Ability(mad_games.DISCHARGE, _MAD + 'victim_s', '#artefacts:sacrifice/name',
            _activate, lambda ctx: ctx.distance() < 150., _branch_discharge),
    Ability(mad_games.REFLECTOR, _MAD + 'reflection_s', '#artefacts:reflectionAbility/name',
            _activate, lambda ctx: ctx.distance() < 90., lambda branch: True),
    Ability(mad_games.URANIUM_SHIELD, _MAD + 'shield_s', '#artefacts:shield/name', passive=True),
    _passive(160, 'lifesteal_heal', mad_games.REGENERATOR, _MAD + 'vampire_s'),
    _passive(161, 'ramming_damage', mad_games.RAMMER, _MAD + 'ram_s'),
    _passive(162, 'ally_buff', mad_games.COORDINATOR, _MAD + 'buff_1_s'),
    _passive(164, 'revengeAbility', mad_games.TOXIC_STARE,
             _SPRITES + 'provisions/2020_Mad-games/provision_revenge_s'),
)
