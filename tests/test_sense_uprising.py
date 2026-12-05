import math
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from solbreaker import mad_games, uprising as up
from solbreaker.arena import Arena
from solbreaker.armor import ShotResult
from solbreaker.ballistics import Impact, body_states
from solbreaker.collision import Pose
from solbreaker.consumables import ConsumableState, COOLDOWN
from solbreaker.sense_leakage import hellgames, match
from solbreaker.sense_leakage.ability import Activation
from solbreaker.time_stop import AbilityEffect
from solbreaker.vehicle_data import Shell


class HellgamesTests(TestCase):
    def setUp(self):
        accounts = [dict(id=i, nickname=f'Pilot{i}', team=1 + i % 2)
                    for i in range(1, match.CAPACITY + 1)]
        self.arena = arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.),
                                   now=1., solo=False, room_mode=match.MODE)
        self.addCleanup(arena.close)
        for i in arena.players:
            arena.ready(i, now=1.)
        self.owner, self.target, self.third = (arena.vehicle_for(i) for i in (1, 3, 5))
        for i, tank in enumerate(arena.vehicles.values()):
            self.assign(tank)
            tank.pose = Pose((1000. * i, 0., 0.), 0.)
        arena.drain_events()

    def assign(self, tank, *ids):
        abilities = [self.arena.sense_abilities.by_id[i] for i in ids]
        slots = tuple(ConsumableState(a.spec) for a in abilities)
        tank.consumables = (None, None, None, *slots)
        for a, slot in zip(abilities, slots):
            if a.on_spawn:
                a.on_spawn(Activation(self.arena, tank, slot, 1.))
        return slots

    def test_hellgames_pool_uses_highest_upgrades_without_a_second_cloak(self):
        registry = self.arena.sense_abilities
        self.assertEqual(len(hellgames.ABILITIES), 16)
        self.assertTrue(all(registry.by_id[spec.ident].spec is spec for spec in up.ACTIVE_ABILITIES
                            if spec is not up.MOONWALK))
        self.assertNotIn(up.MOONWALK.ident, registry.by_id)
        self.assertIs(registry.by_id[mad_games.CHAMELEON.ident].spec, mad_games.CHAMELEON)
        self.assertNotIn(up.RESPAWN_CLOAK.ident, registry.by_id)
        self.assertNotIn(163, registry.by_id)
        self.assertEqual(set(hellgames.UPGRADE_BY_ID.values()), {
            max((item for item in up.UPGRADES if item.family == family), key=lambda item: item.grade)
            for family in {item.family for item in up.UPGRADES}
        })
        self.assign(self.owner, 183, 189, 192)
        state = self.arena.hell_effects
        self.assertIsNone(self.arena.uprising)
        self.assertTrue(state.has(self.owner.entity_id, up.GHOST))
        self.assertAlmostEqual(state.shell_damage_factor(self.owner.entity_id, lambda: .2), 1.4 * 1.25)
        self.assertEqual(state.shell_damage_factor(self.target.entity_id, lambda: .2), 1.)
        self.assign(self.owner, 181, 185)
        self.arena._consumables(self.owner, 2.)
        self.assertAlmostEqual(self.owner.engine_factor, 3.1)
        self.assertAlmostEqual(self.owner.forward_speed_bias, 20. / 3.6)
        self.assertAlmostEqual(self.owner.reload_speed_factor, 1. / .65)
        self.assertEqual(state.shell_damage_factor(self.owner.entity_id, lambda: .2), 1.)

    def test_same_lobby_side_mark_and_source_cleanup(self):
        a, owner, target, stranger = self.arena, self.owner, self.target, self.third
        self.assign(owner, up.HUNTERS_MARK.ident)
        with patch.object(a, 'aim_hit', return_value=(target.entity_id, target.pose.position)):
            self.assertTrue(a.sense_abilities.activate(a, owner, 0, 2.))
        self.assertEqual(a.hell_effects.mark_damage_factor(owner, target, 3.), up.MARK_DAMAGE)
        self.assertEqual(a.hell_effects.mark_damage_factor(stranger, target, 3.), 1.)
        self.assertEqual(a._damage_health(target, 10, owner.entity_id, 3., shell_hit=False), 16)
        a._damage_health(owner, owner.health, stranger.entity_id, 4., shell_hit=False)
        self.assertFalse(a.hell_effects.marks)

    def test_two_ffa_sources_can_mark_the_same_target_independently(self):
        a, owner, target, other = self.arena, self.owner, self.target, self.third
        self.assign(owner, up.HUNTERS_MARK.ident)
        self.assign(other, up.HUNTERS_MARK.ident)
        with patch.object(a, 'aim_hit', return_value=(target.entity_id, target.pose.position)):
            self.assertTrue(a.sense_abilities.activate(a, owner, 0, 2.))
            self.assertTrue(a.sense_abilities.activate(a, other, 0, 3.))
        state = a.hell_effects
        self.assertEqual(state.mark_damage_factor(owner, target, 4.), up.MARK_DAMAGE)
        self.assertEqual(state.mark_damage_factor(other, target, 4.), up.MARK_DAMAGE)
        self.assertEqual(hellgames.mark_remaining(a, other, target, 4.), up.HUNTERS_MARK.duration - 1.)
        a._clear_sense_hell_life(owner.entity_id)
        self.assertEqual(state.mark_damage_factor(owner, target, 4.), 1.)
        self.assertEqual(state.mark_damage_factor(other, target, 4.), up.MARK_DAMAGE)
        self.assertTrue(state.vehicle_effects(target.entity_id))
        a._advance_uprising_targeted(4. + up.HUNTERS_MARK.duration, body_states(a.vehicles))
        self.assertFalse(state.vehicle_effects(target.entity_id))

    def test_chain_lightning_ii_chooses_ffa_targets_and_honors_cooldown(self):
        a, owner, target, third = self.arena, self.owner, self.target, self.third
        target.pose, third.pose = Pose((0., 0., 10.), 0.), Pose((0., 0., 15.), 0.)
        chain, = self.assign(owner, 195)
        shell = Shell(1, 100., 100., (200., 200.), 0., 70., 600., 0., 500.)
        def impact(at, shot):
            a._impact(Impact(at, shot, ShotResult('penetrated', None, 100), target.pose.position, None,
                (0., 0., 1.), owner.entity_id, target.entity_id, shell, collision=True))
        before, other = target.health, third.health
        impact(1., 1)
        self.assertEqual(target.health, before - 145)
        impact(1.05, 2)
        self.assertEqual(target.health, before - 245)
        self.assertEqual(chain.uses, 1)
        self.assertEqual({e[2] for e in a.hell_effects.lightning_hits}, {third.entity_id})
        self.assertEqual(len(a.hell_effects.lightning_hits), 1)
        a._advance_uprising_targeted(1.3, body_states(a.vehicles))
        self.assertEqual(third.health, other - 35)
        self.assertEqual(chain.state_at(1.3).state, COOLDOWN)
        self.assertEqual(owner.health, owner.max_health)

    def test_chameleon_restores_visibility_when_it_expires(self):
        a, owner = self.arena, self.owner
        chameleon, = self.assign(owner, mad_games.CHAMELEON.ident)
        self.assertTrue(a.sense_abilities.activate(a, owner, 0, 2.))
        self.assertTrue(owner.mad_cloaked)
        a._consumables(owner, chameleon.active_until)
        self.assertFalse(owner.mad_cloaked)
        events = [e.data['enabled'] for e in a.drain_events() if e.kind == 'mad_cloak' and e.actor == owner.entity_id]
        self.assertEqual(events, [True, False])

    def test_branch_marks_use_the_same_real_effect(self):
        a, owner, target = self.arena, self.owner, self.target
        effect = AbilityEffect('hellgames:' + up.HUNTERS_MARK.tag, (up.HUNTERS_MARK.duration,))
        self.assertTrue(a.sense_abilities.apply_branch_effect(a, owner, target, effect, 4.))
        self.assertFalse(a.sense_abilities.apply_branch_effect(a, owner, target, effect, 5.))
        self.assertEqual(a.hell_effects.mark_damage_factor(owner, target, 6.), up.MARK_DAMAGE)

    def test_camera_reticle_targeting_works_in_free_look_and_honors_walls(self):
        from solbreaker import big_boss, sandbox

        a, owner, target, third = self.arena, self.owner, self.target, self.third
        owner.pose = Pose((0., 0., 0.), 0.)
        # Gun barrel points backward (-Z), while camera Free Look aims forward (+Z) at target.
        owner.gun.set_angles(math.pi, 0.)
        target.pose = Pose((0., 0., 60.), 0.)
        third.pose = Pose((40., 0., 60.), 0.)
        camera_origin = (0., 6., -12.)
        to_target = (target.pose.position[0] - camera_origin[0],
                     target.pose.position[1] + 1.2 - camera_origin[1],
                     target.pose.position[2] - camera_origin[2])
        shot, origin = sandbox.pack_ability_camera(0, camera_origin, to_target)
        raw = sandbox.INPUT.pack(sandbox.token(a), 1, sandbox.OP_USE_ABILITY, 0, 0, shot, *origin)
        decoded = sandbox.Control.decode(raw)
        self.assertEqual(decoded.ability_slot(), 0)
        ray = decoded.ability_camera_ray()
        self.assertIsNotNone(ray)
        self.assertAlmostEqual(ray[0][1], 6., places=5)
        dot = sum(x * y for x, y in zip(ray[1], (v / math.hypot(*to_target) for v in to_target)))
        self.assertGreater(dot, 0.99999)

        # Direct camera ray hits target even though gun points the opposite direction.
        self.assign(owner, up.HUNTERS_MARK.ident, up.CURSE.ident, big_boss.ROLE_ACTIVE[big_boss.GRAVITON][-1].ident)
        def fake_aim_hit(vehicle, *, ray=None):
            if ray is not None and ray[1][2] > .5:
                return target.entity_id, target.pose.position
            return None, (0., 0., -200.)
        with patch.object(a, 'aim_hit', side_effect=fake_aim_hit):
            a.sandbox_control(1, decoded)
        self.assertIn(target.entity_id, a.hell_effects.marks)

        # Unobstructed reticle assist within 2 deg hits when exact ray grazes past mesh; wall blocks it.
        shot1, origin1 = sandbox.pack_ability_camera(1, camera_origin, to_target)
        ctrl1 = sandbox.Control.decode(sandbox.INPUT.pack(sandbox.token(a), 2, sandbox.OP_USE_ABILITY, 0, 0, shot1, *origin1))
        wall_world = SimpleNamespace(static_segment=lambda s, e: (1, .5, (0., 3., 20.)))
        clear_world = SimpleNamespace(static_segment=lambda s, e: (None, 1., e))
        with patch.object(a, 'aim_hit', return_value=(None, (0., 0., 200.))):
            with patch.object(a, 'world', wall_world):
                a.sandbox_control(1, ctrl1)
            self.assertNotIn(target.entity_id, a.hell_effects.curses)
            with patch.object(a, 'world', clear_world):
                a.sandbox_control(1, ctrl1)
            self.assertIn(target.entity_id, a.hell_effects.curses)

        # Irradiator also accepts camera ray when gun barrel points away.
        irradiator = ConsumableState(mad_games.IRRADIATOR)
        with patch.object(a, 'aim_hit', side_effect=fake_aim_hit):
            self.assertTrue(a._activate_mad_irradiator(owner, irradiator, 2., None, aim_ray=ray))
        self.assertIn(target.entity_id, a.mad_irradiated)

        # Graviton uses camera view ray when triggered via USE_ABILITY.
        shot2, origin2 = sandbox.pack_ability_camera(2, camera_origin, to_target)
        ctrl2 = sandbox.Control.decode(sandbox.INPUT.pack(sandbox.token(a), 3, sandbox.OP_USE_ABILITY, 0, 0, shot2, *origin2))
        ground_world = SimpleNamespace(static_segment=lambda s, e: (1, .2, (0., 0., 60.)))
        with patch.object(a, 'world', ground_world), patch.object(
                a, 'shell_for', return_value=SimpleNamespace(max_distance=500.)):
            a.sandbox_control(1, ctrl2)
        self.assertTrue(a.boss_effects.traps)
        self.assertEqual(a.boss_effects.traps[-1].center, (0., 0., 60.))

    def test_native_requested_target_works_in_free_look_while_rejecting_invalid(self):
        a, owner, target = self.arena, self.owner, self.target
        owner.pose = Pose((0., 0., 0.), 0.)
        target.pose = Pose((0., 0., 50.), 0.)
        slot = ConsumableState(up.CURSE)
        owner.consumables = (slot,)
        with patch.object(a, 'aim_hit', return_value=(None, (0., 0., -100.))):
            self.assertFalse(a._activate_uprising_targeted(owner, slot, 2., owner.entity_id))
            self.assertTrue(a._activate_uprising_targeted(owner, slot, 2., target.entity_id))
        self.assertIn(target.entity_id, a.hell_effects.curses)


class FrozenHellgamesTests(TestCase):
    def test_frozen_mark_and_play_dead_block_only_first_shot(self):
        from tests import test_time_stop as fixtures
        from solbreaker.sense_leakage.abilities import AbilityLoadouts, TIME_STOP
        import random

        fixture = fixtures.TimeStopTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        arena, owner, enemy = fixture.arena, fixture.owner, fixture.enemy
        arena.sense_abilities = AbilityLoadouts(arena.result_id)
        arena.sense_hell = hellgames.Effects(arena.vehicles, random.Random(1))
        arena.sense_hell.marks[enemy.entity_id] = up.TargetAbility(owner.entity_id, owner.team,
                                                                   arena.simulation_time, arena.simulation_time + 9.)
        owner.consumables = (None, None, None, ConsumableState(TIME_STOP))
        slot = ConsumableState(up.PLAY_DEAD)
        enemy.consumables = (None, None, None, slot)
        slot.activate(arena.simulation_time)
        branch = fixture.fork()
        target = branch.tanks[enemy.entity_id]
        self.assertIn(target.identity, branch.play_dead)
        for action in (1, 2):
            self.assertTrue(branch.ledger.charge(action, 0))
            result = ShotResult('penetrated', None, 100)
            impact = Impact(.1 * action, action, result, enemy.pose.position, None, (0., 0., 1.),
                            owner.entity_id, enemy.entity_id, fixture.shell)
            branch._impact(action, impact, target)
        self.assertEqual([(e.kind, e.value) for e in branch.ledger.events], [
            ('ability', AbilityEffect('hellgames:breakPlayDead', (1,))), ('damage', 160)])
        health = enemy.health
        branch.ledger.merge(arena)
        self.assertEqual(enemy.health, health - 160)
        self.assertFalse(hellgames.active_play_dead(enemy, arena.simulation_time))
