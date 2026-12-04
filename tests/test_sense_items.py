from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np

from solbreaker.aiming import GunAim
from solbreaker.collision import Pose
from solbreaker.sense_leakage.clapper import CLAPPER_ABILITY, ITEM as CLAPPER, REACH, _kick
from solbreaker.sense_leakage.items import Attachment, DEMO_ITEM, Equipment, ItemUse, Mount, Notice


class SenseItemsTests(unittest.TestCase):
    def setUp(self):
        def vehicle(entity, x, z):
            return SimpleNamespace(
                entity_id=entity, account_id=entity, generation=2, team=entity, alive=True,
                burst_pending=False, consumable_clock=0., movable_armor_state=None, pose=Pose((x, 0., z), 0.),
                gun=GunAim(), definition=SimpleNamespace(mass=50_000.,
                                                        gun=SimpleNamespace(geometry='gun')),
            )

        self.player = vehicle(200, 0., 0.)
        self.target = vehicle(201, 0., 6.)
        self.world = SimpleNamespace(
            bodies={200: 1, 201: 2},
            poses={200: self.player.pose, 201: self.target.pose},
            motion={200: SimpleNamespace(grounded=True), 201: SimpleNamespace(grounded=True)},
            suspended_entities=set(),
            _dynamic_rotation=Mock(return_value=None),
            assets_for=Mock(return_value=SimpleNamespace(armor=SimpleNamespace(
                parts=(('gun', np.array([[[0., 0., 2.], [1., 0., 2.5], [0., 1., 0.]]])),),
            ))),
            shot_path=Mock(return_value=(2, (0., 0., 5.), [object()])),
            add_flight_velocity=Mock(return_value=True),
            add_airborne_velocity=Mock(return_value=True),
            add_ground_velocity=Mock(return_value=True),
        )
        self.arena = SimpleNamespace(
            started=1., finished_at=0., world=self.world, emit=Mock(), simulation_time=2.,
            _consumables=Mock(),
            vehicles={200: self.player, 201: self.target},
            _player_attached=Mock(return_value=True),
            shot_ray=Mock(return_value=((0., 1., 1.), (0., 0., 1.))),
        )
        self.equipment = Equipment()

    def test_toggle_uses_its_own_cooldown_and_restores_the_gun(self):
        e, a, p = self.equipment, self.arena, self.player
        self.assertFalse(e.fire(a, p, 2.))
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 2.))
        self.assertEqual(e.snapshot(p, 2.), dict(
            item=249, model=1, mount=int(Mount.MUZZLE), generation=2,
            position=(0., 0., .15), rotation=(0., 0., 0.), scale=(1., 1., 1.),
            animation=0, animation_ms=0, elapsed_ms=0, reload_ms=0,
        ))
        self.assertFalse(e.toggle(a, p, DEMO_ITEM, 2.99))
        a.emit.assert_called_with('sense_item_notice', 200, reason=Notice.TOGGLE_WAIT)
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 3.))
        self.assertIsNone(e.snapshot(p, 3.))
        a.emit.assert_called_with('sense_item', 200, state=None)
        self.assertFalse(e.fire(a, p, 3.))

    def test_hit_resolves_at_animation_marker_and_item_reloads_separately(self):
        e, a, p = self.equipment, self.arena, self.player
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 2.))
        self.assertTrue(e.fire(a, p, 2.1))
        self.assertTrue(e.fire(a, p, 2.15))
        a.emit.assert_called_with('sense_item_notice', 200, reason=Notice.BUSY)
        snapshot = e.snapshot(p, 2.2)
        self.assertEqual((snapshot['animation'], snapshot['animation_ms'], snapshot['elapsed_ms']),
                         (1, 680, 100))
        e.tick(a, 2.31)
        self.world.add_flight_velocity.assert_not_called()
        e.tick(a, 2.33)
        e.tick(a, 2.7)
        self.world.add_flight_velocity.assert_called_once_with(201, (0., 2.8, 18.))
        self.world.shot_path.assert_called_once_with((0., 1., 3.65), (0., 0., 1.), 8.,
                                                     ignore_entity=200, movable_armor_states={})
        e.tick(a, 2.79)
        self.assertEqual(e.snapshot(p, 2.8)['animation'], 0)
        self.assertTrue(e.fire(a, p, 2.8))
        a.emit.assert_called_with('sense_item_notice', 200, reason=Notice.RELOADING)
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 3.))
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 4.))
        self.assertEqual(e.snapshot(p, 4.)['reload_ms'], 380)
        self.assertTrue(e.fire(a, p, 4.4))
        self.assertEqual(e.snapshot(p, 4.4)['animation'], 1)

    def test_obstacle_stops_the_demo_and_notifies_the_shooter(self):
        e, a, p = self.equipment, self.arena, self.player
        self.world.shot_path.return_value = (17, (0., 0., 4.5), [])
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        e.tick(a, 2.23)
        self.world.add_flight_velocity.assert_not_called()
        a.emit.assert_called_with('sense_item_notice', 200, reason=Notice.NO_TARGET)

    def test_portable_problems_can_repeat_after_each_animation(self):
        from solbreaker.sense_leakage.abilities import AbilityLoadouts

        registry = AbilityLoadouts('clapper')
        self.assertIn(CLAPPER_ABILITY, registry.active_pool)
        equipment, arena, player = self.equipment, self.arena, self.player
        arena.sense_media = Mock()
        arena.terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena._damage_health = Mock()
        miss = (17, (0., 0., 4.5), [])
        hit = self.world.shot_path.return_value
        self.world.shot_path.side_effect = [miss] * 9 + [hit]

        self.assertTrue(equipment.toggle(arena, player, CLAPPER, 2.))
        self.assertTrue(equipment.fire(arena, player, 2.))
        equipment.tick(arena, 2.117)
        arena._damage_health.assert_not_called()
        self.assertTrue(equipment.fire(arena, player, 2.341))
        self.assertEqual(equipment.snapshot(player, 2.341)['animation'], 2)
        self.assertEqual(equipment.snapshot(player, 2.341)['animation_ms'], 340)
        equipment.tick(arena, 2.46)
        self.assertEqual(arena._damage_health.call_count, 2)
        arena._damage_health.assert_any_call(self.target, 800, player.entity_id, 2.46, shell_hit=False)
        arena._damage_health.assert_any_call(player, 65, None, 2.46, shell_hit=False)
        self.assertTrue(equipment.fire(arena, player, 2.682))
        self.assertEqual(equipment.snapshot(player, 2.682)['animation'], 2)
        self.assertEqual(equipment.snapshot(player, 2.682)['elapsed_ms'], 0)

    def test_portable_problems_contacts_armor_beside_the_center_ray(self):
        equipment, arena, player = self.equipment, self.arena, self.player
        arena.sense_media = Mock()
        arena.terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena._damage_health = Mock()

        def trace(origin, direction, distance, **kwargs):
            self.assertEqual(origin, (0., 1., 3.44))
            self.assertEqual(distance, REACH)
            if direction[0] > .1:
                return 2, (.42, 1., 6.7), [object()]
            return 17, (0., 1., 5.), []

        self.world.shot_path.side_effect = trace
        self.assertTrue(equipment.toggle(arena, player, CLAPPER, 2.))
        self.assertTrue(equipment.fire(arena, player, 2.))
        equipment.tick(arena, 2.117)
        arena._damage_health.assert_any_call(self.target, 800, player.entity_id, 2.117, shell_hit=False)
        self.world.add_flight_velocity.assert_any_call(self.target.entity_id, (0., 15., 50.),
                                                       angular_delta=(.92, .42, 0.))
        self.world.add_flight_velocity.assert_any_call(player.entity_id, (0., 2.4, -11.),
                                                       angular_delta=(-.68, -.27, 0.))

    def test_portable_problems_gives_the_same_push_at_different_tank_masses(self):
        target = self.target
        target.definition.mass = 25_000.
        _kick(self.arena, target, (0., 4., 12.), (1., 2., 3.))
        self.world.add_flight_velocity.assert_called_once_with(
            target.entity_id, (0., 4., 12.), angular_delta=(1., 2., 3.))
        target.definition.mass = 100_000.
        self.world.motion[target.entity_id].grounded = False
        _kick(self.arena, target, (0., 4., 12.), (1., 2., 3.))
        self.world.add_airborne_velocity.assert_called_once_with(
            target.entity_id, (0., 4., 12.), angular_delta=(1., 2., 3.))

    def test_portable_problems_stow_clears_queued_and_published_flares(self):
        equipment, arena, player = self.equipment, self.arena, self.player
        arena.sense_media = Mock()
        self.assertTrue(equipment.toggle(arena, player, CLAPPER, 2.))
        equipment.tick(arena, 2.05)
        self.assertGreater(arena.sense_media.cue.call_count, 1)
        self.assertTrue(equipment.toggle(arena, player, CLAPPER, 3.))
        arena.sense_media.stop_owner.assert_called_once_with(arena, player.entity_id, item_only=True)
        arena.sense_media.cue.reset_mock()
        equipment.tick(arena, 3.05)
        arena.sense_media.cue.assert_not_called()
        self.assertIsNone(equipment.snapshot(player, 3.05))

    def test_death_drops_item_and_cancels_pending_impact(self):
        e, a, p = self.equipment, self.arena, self.player
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        p.alive = False
        e.tick(a, 2.3)
        a.emit.assert_called_with('sense_item', 200, state=None)
        self.world.add_flight_velocity.assert_not_called()
        p.generation += 1
        p.alive = True
        self.assertIsNone(e.snapshot(p, 2.3))
        self.assertFalse(e.fire(a, p, 2.3))
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 2.3))

    def test_reconnect_keeps_equipment_but_absence_cancels_the_hit(self):
        e, a, p = self.equipment, self.arena, self.player
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        a._player_attached.return_value = False
        e.tick(a, 2.3)
        a._player_attached.return_value = True
        self.assertEqual(e.snapshot(p, 2.3)['elapsed_ms'], 300)
        e.tick(a, 2.8)
        self.world.add_flight_velocity.assert_not_called()
        self.assertEqual(e.snapshot(p, 2.8)['animation'], 0)
        self.assertGreater(e.snapshot(p, 2.8)['reload_ms'], 0)

    def test_branch_stows_and_preserves_cooldown_without_transferring_impact(self):
        e, a, p = self.equipment, self.arena, self.player
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        a.time_stop = SimpleNamespace(entity=200)
        e.tick(a, 2.1)
        self.assertIsNone(e.snapshot(p, 2.1))
        a.time_stop.entity = None
        self.assertTrue(e.toggle(a, p, DEMO_ITEM, 3.2))
        self.assertGreater(e.snapshot(p, 3.2)['reload_ms'], 0)
        self.world.add_flight_velocity.assert_not_called()

    def test_used_item_can_query_hull_turret_muzzle_and_area(self):
        p = self.player
        p.pose = Pose((2., 3., 4.), 0.)
        p.gun.TURRET = (1., 2., 3.)
        hull = replace(DEMO_ITEM, attachment=Attachment(3, Mount.HULL, position=(1., 0., 0.)))
        turret = replace(DEMO_ITEM, attachment=Attachment(3, Mount.TURRET))
        self.assertEqual(ItemUse(self.arena, p, hull, 2.).origin(), (3., 3., 4.))
        self.assertEqual(ItemUse(self.arena, p, turret, 2.).origin(), (3., 5., 7.))
        use = ItemUse(self.arena, p, DEMO_ITEM, 2.)
        self.assertEqual(use.area(5.), (self.target,))
        self.target.mad_cloaked = True
        self.assertEqual(use.area(5.), ())
        self.assertEqual(use.area(5., visible_only=False), (self.target,))
        self.world.suspended_entities.add(201)
        self.assertEqual(use.area(5., visible_only=False), ())

    def test_bot_equips_only_with_line_of_sight(self):
        e, a, p = self.equipment, self.arena, self.player
        p.account_id = None
        e.think(a, p, DEMO_ITEM, self.target, 2.)
        self.assertIs(e.equipped(p), DEMO_ITEM)
        self.world.shot_path.return_value = (17, (0., 0., 4.5), [])
        e.think(a, p, DEMO_ITEM, self.target, 3.)
        self.assertIsNone(e.equipped(p))
        self.assertEqual([event.args[0] for event in a.emit.call_args_list], ['sense_item', 'sense_item'])

    def test_fish_slaps_with_knockback_no_self_damage_and_valid_assets(self):
        from solbreaker.sense_leakage import fish_assets
        from solbreaker.sense_leakage.fish import DAMAGE, ITEM as FISH

        models, bank, icons = fish_assets._resources()
        self.assertEqual(set(models), {420, 421, 422, 423})
        self.assertEqual(len(bank.events), 3)
        self.assertIn('icon.txt.dvpl', icons)

        e, a, p = self.equipment, self.arena, self.player
        a.sense_media = Mock()
        a.terrain = SimpleNamespace(height=lambda x, z: 0.)
        a._damage_health = Mock()
        self.assertTrue(e.toggle(a, p, FISH, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        self.assertEqual(e.snapshot(p, 2.05)['animation'], 3)
        e.tick(a, 2.14)
        a._damage_health.assert_called_once_with(self.target, DAMAGE, p.entity_id, 2.14, shell_hit=False)
        self.world.add_flight_velocity.assert_called_once_with(
            self.target.entity_id, (0., 12.5, 44.), angular_delta=(1.35, 1.85, 0.))
        e.tick(a, 2.50)
        self.assertGreaterEqual(a.sense_media.cue.call_count, 4)

    def test_banhammer_slams_area_breaks_tracks_and_has_valid_assets(self):
        from solbreaker.modules import TrackSpec, TrackState
        from solbreaker.sense_leakage import banhammer_assets
        from solbreaker.sense_leakage.banhammer import (DIRECT_DAMAGE, ITEM as BANHAMMER,
                                                        MIN_DAMAGE, _damage_for_distance)

        models, bank, icons = banhammer_assets._resources()
        self.assertEqual(set(models), {430, 431, 432, 433})
        self.assertEqual(len(bank.events), 3)
        self.assertIn('icon.txt.dvpl', icons)
        self.assertEqual(_damage_for_distance(0., direct=True), DIRECT_DAMAGE)
        self.assertEqual(_damage_for_distance(14.), MIN_DAMAGE)
        self.assertGreater(_damage_for_distance(4.), _damage_for_distance(10.))

        # Add a second distant target behind cover to verify distance falloff + wall piercing.
        far = SimpleNamespace(
            entity_id=202, account_id=202, generation=2, team=202, alive=True,
            burst_pending=False, consumable_clock=0., movable_armor_state=None, pose=Pose((0., 0., 16.), 0.),
            gun=GunAim(), definition=SimpleNamespace(mass=50_000., gun=SimpleNamespace(geometry='gun')),
        )
        self.arena.vehicles[202] = far
        self.world.bodies[202] = 3
        self.world.poses[202] = far.pose
        self.world.motion[202] = SimpleNamespace(grounded=True)

        e, a, p = self.equipment, self.arena, self.player
        a.sense_media = Mock()
        a.terrain = SimpleNamespace(height=lambda x, z: 0.)
        a._damage_health = Mock()
        a._module_changed = Mock()
        spec = TrackSpec(100., 70., 30., 10.)
        self.target.tracks = {'chassis_track_L': TrackState(spec), 'chassis_track_R': TrackState(spec)}
        self.assertTrue(e.toggle(a, p, BANHAMMER, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        self.assertEqual(e.snapshot(p, 2.05)['animation'], 4)
        e.tick(a, 2.26)
        # Explosion anchored at the direct hit point (0, 0, 5), not on the shooter.
        a.emit.assert_any_call('uprising_inferno_fx', p.entity_id, point=(0., 0., 5.))
        a._damage_health.assert_any_call(self.target, DIRECT_DAMAGE, p.entity_id, 2.26, shell_hit=False)
        far_calls = [call for call in a._damage_health.call_args_list if call.args[0] is far]
        self.assertEqual(len(far_calls), 1)
        self.assertLess(MIN_DAMAGE, far_calls[0].args[1])
        self.assertLess(far_calls[0].args[1], DIRECT_DAMAGE)
        self.assertTrue(all(track.broken for track in self.target.tracks.values()))
        self.assertEqual(a._module_changed.call_count, 2)

    def test_plunger_pulls_distant_target_toward_shooter_with_valid_assets(self):
        from solbreaker.consumables import COOLDOWN, ConsumableState
        from solbreaker.sense_leakage import plunger_assets
        from solbreaker.sense_leakage.plunger import DAMAGE, ITEM as PLUNGER, PLUNGER_ABILITY

        models, bank, icons = plunger_assets._resources()
        self.assertEqual(set(models), {440, 441, 442})
        self.assertEqual(len(bank.events), 3)
        self.assertIn('icon.txt.dvpl', icons)

        slot = ConsumableState(PLUNGER_ABILITY.spec)
        self.player.consumables = (None, None, None, None, slot, None)
        self.target.pose = Pose((0., 0., 40.), 0.)
        self.world.poses[201] = self.target.pose
        self.world.shot_path.return_value = (2, (0., 1., 39.), [object()])
        e, a, p = self.equipment, self.arena, self.player
        a.sense_media = Mock()
        a._damage_health = Mock()
        self.assertTrue(e.toggle(a, p, PLUNGER, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        view = slot.state_at(2.)
        self.assertEqual(view.state, COOLDOWN)
        self.assertEqual(view.remaining, 10)
        a._consumables.assert_any_call(p, 2., refresh_cooldowns=True)
        e.tick(a, 2.09)
        a._damage_health.assert_called_once_with(self.target, DAMAGE, p.entity_id, 2.09, shell_hit=False)
        call = self.world.add_flight_velocity.call_args
        self.assertEqual(call.args[0], self.target.entity_id)
        vx, vy, vz = call.args[1]
        self.assertLess(vz, -19.)  # pulled toward shooter at z=0
        self.assertGreater(vy, 8.)

    def test_banana_peel_drops_trap_and_flings_opponent_on_contact(self):
        from solbreaker.sense_leakage import banana_assets
        from solbreaker.sense_leakage.banana import DAMAGE, ITEM as BANANA

        models, bank, icons = banana_assets._resources()
        self.assertEqual(set(models), {450, 451, 452})
        self.assertEqual(len(bank.events), 3)
        self.assertIn('icon.txt.dvpl', icons)

        e, a, p = self.equipment, self.arena, self.player
        a.sense_equipment = e
        a.sense_media = Mock()
        a.sense_media.cue.return_value = 99
        a.terrain = SimpleNamespace(height=lambda x, z: 0.)
        a._damage_health = Mock()
        self.target.pose = Pose((0., 0., 25.), 0.)
        self.assertTrue(e.toggle(a, p, BANANA, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        e.tick(a, 2.11)
        self.assertEqual(len(e._world_effects), 1)
        a._damage_health.assert_not_called()
        # Drive opponent onto the peel (dropped around z ~ 9.6)
        self.target.pose = Pose((0., 0., 9.6), 0.)
        e.tick(a, 3.0)
        a._damage_health.assert_called_once_with(self.target, DAMAGE, p.entity_id, 3.0, shell_hit=False)
        a.sense_media.stop.assert_called_once_with(a, 99)
        self.assertEqual(len(e._world_effects), 0)
        self.world.add_flight_velocity.assert_called_once()

    def test_banana_peel_launches_along_motion_velocity_when_reversing(self):
        from solbreaker.collision_scene import Motion
        from solbreaker.sense_leakage.banana import ITEM as BANANA

        e, a, p = self.equipment, self.arena, self.player
        a.sense_equipment = e
        a.sense_media = Mock()
        a.sense_media.cue.return_value = 99
        a.terrain = SimpleNamespace(height=lambda x, z: 0.)
        a._damage_health = Mock()
        self.target.pose = Pose((0., 0., 25.), 0.)
        self.assertTrue(e.toggle(a, p, BANANA, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        e.tick(a, 2.11)
        # Facing +Z (yaw=0) while reversing along -Z.
        self.target.pose = Pose((0., 0., 9.6), 0.)
        self.world.motion[self.target.entity_id] = Motion(velocity=(0., 0., -8.0), grounded=True)
        e.tick(a, 3.0)
        self.world.add_flight_velocity.assert_called_once()
        vx, vy, vz = self.world.add_flight_velocity.call_args.args[1]
        self.assertAlmostEqual(vx, 0.)
        self.assertGreater(vy, 10.)
        self.assertLess(vz, -30.)

    def test_megaphone_blasts_targets_in_front_cone_and_ignores_behind(self):
        from solbreaker.sense_leakage import megaphone_assets
        from solbreaker.sense_leakage.megaphone import DAMAGE, ITEM as MEGAPHONE

        models, bank, icons = megaphone_assets._resources()
        self.assertEqual(set(models), {460, 461, 462})
        self.assertEqual(len(bank.events), 2)
        self.assertIn('icon.txt.dvpl', icons)

        behind = SimpleNamespace(
            entity_id=202, account_id=202, generation=2, team=202, alive=True,
            burst_pending=False, consumable_clock=0., movable_armor_state=None, pose=Pose((0., 0., -15.), 0.),
            gun=GunAim(), definition=SimpleNamespace(mass=50_000., gun=SimpleNamespace(geometry='gun')),
        )
        self.arena.vehicles[202] = behind
        self.world.bodies[202] = 3
        self.world.poses[202] = behind.pose
        self.world.motion[202] = SimpleNamespace(grounded=True)
        self.target.pose = Pose((2., 0., 16.), 0.)
        self.world.poses[201] = self.target.pose

        e, a, p = self.equipment, self.arena, self.player
        a.sense_media = Mock()
        a.terrain = SimpleNamespace(height=lambda x, z: 0.)
        a._damage_health = Mock()
        self.assertTrue(e.toggle(a, p, MEGAPHONE, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        e.tick(a, 2.09)
        a._damage_health.assert_called_once_with(self.target, DAMAGE, p.entity_id, 2.09, shell_hit=False)
        self.world.add_flight_velocity.assert_called_once()
        self.assertEqual(self.world.add_flight_velocity.call_args.args[0], self.target.entity_id)

    def test_swapper_exchanges_poses_and_airborne_momentum(self):
        from solbreaker.collision_scene import Motion
        from solbreaker.sense_leakage import swapper_assets
        from solbreaker.sense_leakage.swapper import ITEM as SWAPPER

        models, bank, icons = swapper_assets._resources()
        self.assertEqual(set(models), {470, 471, 472})
        self.assertEqual(len(bank.events), 2)
        self.assertIn('icon.txt.dvpl', icons)

        self.player.pose = Pose((1., 12., 2.), 0.3)
        self.player.speed = 15.
        self.target.pose = Pose((50., 0., 80.), 1.5)
        self.target.speed = 3.
        self.world.poses[200] = self.player.pose
        self.world.poses[201] = self.target.pose
        self.world.motion[200] = Motion((4., -9., 12.), grounded=False)
        self.world.motion[201] = Motion((0., 0., 3.), grounded=True)
        self.world.set_flight_velocity = Mock(return_value=True)
        self.world.shot_path.return_value = (2, (50., 1., 80.), [object()])

        e, a, p = self.equipment, self.arena, self.player
        a.sense_media = Mock()
        self.assertTrue(e.toggle(a, p, SWAPPER, 2.))
        self.assertTrue(e.fire(a, p, 2.))
        e.tick(a, 2.09)
        self.assertAlmostEqual(p.pose.position[0], 50.)
        self.assertAlmostEqual(p.pose.position[2], 80.)
        self.assertEqual(self.target.pose.position, (1., 12., 2.))
        self.world.set_flight_velocity.assert_called_once_with(self.target.entity_id, (4., -9., 12.), (0., 0., 0.))
        self.assertEqual(p.speed, 3.)
        self.assertEqual(self.target.speed, 15.)
