"""Independent Big Boss abilities for the free-for-all loadout."""
from .. import big_boss as boss
from .ability import Ability


_ICONS = '~res:/Gfx/Shared/tank-supply/consumables/2021_BossMode/normal/consumable_'
_ROLES = '~res:/Gfx/Shared/HUD/bossmode/icon_role-'


def _role(role, level):
    def invoke(ctx):
        view = ctx.arena._camera_graviton_view(ctx.vehicle, ctx.aim_ray) if role == boss.GRAVITON else None
        return ctx.arena._activate_boss_effect(ctx.vehicle, ctx.state, ctx.now, role, level, view)
    return invoke


def _boost_health(ctx):
    vehicle = ctx.vehicle
    if ctx.arena is None:
        return
    ctx.state.base_health = vehicle.max_health
    vehicle.max_health *= boss.HEALTH_MULTIPLIER
    vehicle.health *= boss.HEALTH_MULTIPLIER


def _remove_boost(ctx):
    vehicle = ctx.vehicle
    if getattr(ctx.state, 'base_health', None) is None:
        return
    vehicle.max_health = ctx.state.base_health
    ctx.state.base_health = None
    if vehicle.alive:
        vehicle.health = max(1, round(vehicle.health / boss.HEALTH_MULTIPLIER))


def _max_level(specs, sprite, key, *, role=None, bot_wants=None, in_branch=None):
    level = len(specs) - 1
    invoke = _role(role, level) if role is not None else None
    return Ability(specs[level], sprite, key, invoke, bot_wants, in_branch, passive=invoke is None)

ABILITIES = (
    Ability(boss.BLAST_WAVE, _ICONS + 'scatter_s', '#artefacts:gravityBurst/name',
            lambda c: c.arena._boss_blast(c.vehicle), lambda c: c.distance() < boss.BLAST_RADIUS),
    Ability(boss.MEGASHOT, _ICONS + 'enhanced-shot_s', '#artefacts:railgunCharger/name', passive=True),
    Ability(boss.TECH_AMPLIFIER, _ROLES + 'boss_s', '#solbreaker:Sense/BossBoost',
            passive=True, on_spawn=_boost_health, on_remove=_remove_boost),
    _max_level(boss.ROLE_ACTIVE[boss.GRAVITON], _ICONS + 'gravity-shot_s', '#artefacts:gravityShot/name',
             role=boss.GRAVITON, bot_wants=lambda c: c.distance() < 140.),
    _max_level(boss.ROLE_ACTIVE[boss.BOMBER], _ICONS + 'bang-boom_s', '#artefacts:kamikazeAbility/name',
             role=boss.BOMBER, bot_wants=lambda c: c.distance() < boss.BOMB_RADIUS),
    _max_level(boss.ROLE_ACTIVE[boss.REGENERATOR], _ICONS + 'aura-of-healing_s', '#solbreaker:Sense/HealingAura',
             role=boss.REGENERATOR, bot_wants=lambda c: c.vehicle.health < c.vehicle.max_health or c.distance() < boss.HEAL_RADIUS),
    _max_level(boss.ROLE_ACTIVE[boss.CATALYST], _ICONS + 'poisoned-shells_s', '#artefacts:poisonedShell/name',
             role=boss.CATALYST, bot_wants=lambda c: c.distance() < 150.),
    _max_level(boss.ROLE_ACTIVE[boss.SUPPLIER], '~res:/SolbreakerSupply/ability', '#solbreaker:Sense/SupplyAura',
             role=boss.SUPPLIER, bot_wants=lambda c: c.vehicle.reload_at > c.now or c.vehicle.ammo < 3,
             in_branch=lambda branch: True),
    _max_level(boss.RANKED_PROVISIONS[boss.KINETIC_SHIELD], _ICONS + 'damage-resistance_s',
             '#artefacts:permanentDamageShield/name'),
    _max_level(boss.RANKED_PROVISIONS[boss.HEALING_SHOT], _ROLES + 'healer_s', '#artefacts:healingShot/name'),
    _max_level(boss.RANKED_PROVISIONS[boss.CATALYST_BOOST], _ROLES + 'killer_s', '#solbreaker:Sense/CatalystBoost'),
    _max_level(boss.RANKED_PROVISIONS[boss.BOMBER_BOOST], _ROLES + 'kamikaze_s', '#solbreaker:Sense/BomberBoost'),
)
