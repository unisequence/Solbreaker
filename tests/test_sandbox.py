"""Sandbox negotiation and flight controls through the arena owner."""
from collections import Counter
from dataclasses import replace
import json
import math
import struct
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import UUID

import numpy as np

from solbreaker import sandbox
from solbreaker.battle_settings import decode, packed_recipe
from solbreaker.battle_settings_wire import RULES_SHIFT, TITLE
from solbreaker.arena import Arena
from solbreaker.consumables import ACTIVE, COOLDOWN, GRAVITY_JUMP_SPEC, READY, ConsumableSpec, ConsumableState
from solbreaker.arena_owner import Command
from solbreaker.arena_owner_game import GameArenaHandler
from solbreaker.battle import (VOICE_ENEMY_KILLED, VOICE_TRACK_DESTROYED,
                               aim_time_message, arena_update, avatar_method,
                               crew_voice_message, event_messages, health_changed, initial_messages, pb_blob, pb_int,
                               present_vehicles, provision_effect_message, reconnect_message_parts, shot_feedback, state_modifiers_message, team_kill_score,
                               vehicle_info, vehicle_property)
from solbreaker.collision import CollisionWorld, GroundMotion, Motion, Pose
from solbreaker.modules import TrackSpec, TrackState
from solbreaker.practice_catalog import Module, Modules
from solbreaker.recon_snapshot import build_team_spotting_snapshot, encode_arena_recon_snapshot
from solbreaker.recon_wire import decode as decode_recon
from solbreaker.training_config import RoomBattleSettings, TrainingConfig


def report(token, sequence=1, flags=0, shot=0, direction=(0., 0., 0.), *, op=0):
    return sandbox.PREFIX+sandbox.INPUT.pack(token, sequence, op, 0, flags, shot, *direction)+b'\1'


class SandboxTests(TestCase):
    def test_tank_stats_sliders_apply_and_restore_the_live_vehicle(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        vehicle = arena.vehicle_for(1)
        for sequence, (kind, percent) in enumerate(((0, 50), (1, 50), (1, 100)), 1):
            payload = sandbox.INPUT.pack(sandbox.token(arena), sequence, sandbox.OP_TANK_STATS,
                                         0, 0, kind*256+percent, 0.,0.,0.)
            arena.sandbox_control(1, sandbox.Control.decode(payload))
        self.assertAlmostEqual(sandbox.boost_factor(vehicle, sandbox.BOOST_POWER), 1.7)
        self.assertAlmostEqual(sandbox.reload_limit(vehicle), .5)
        arena.sandbox_control(1, sandbox.Control(sandbox.token(arena), 4, sandbox.OP_STATE, 0, 0, 0.,0.,0.))
        self.assertAlmostEqual(sandbox.reload_limit(vehicle), .5)
        for kind in range(2):
            arena.sandbox_control(1, sandbox.Control(sandbox.token(arena), 5+kind,
                sandbox.OP_TANK_STATS, 0, kind*256, 0.,0.,0.))
        self.assertEqual(sandbox.boost_factor(vehicle, sandbox.BOOST_POWER), 1.)
        self.assertIsNone(sandbox.reload_limit(vehicle))

    def test_extended_tank_sliders_affect_live_vehicle_and_keep_damage_fraction(self):
        arena = Arena([dict(id=1, nickname='Pilot')], b'',
                      SimpleNamespace(height=lambda x, z: 0.), now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        vehicle = arena.vehicle_for(1)
        base_health, base_yaw = vehicle.max_health, vehicle.gun.yaw_rate
        vehicle.health = base_health // 2
        starting_health = vehicle.health
        stats = (sandbox.STAT_AIM, sandbox.STAT_ACCURACY, sandbox.STAT_TURRET,
                 sandbox.STAT_HULL, sandbox.STAT_DAMAGE, sandbox.STAT_HEALTH)

        def update_stat(stat, percent, sequence):
            payload = sandbox.INPUT.pack(sandbox.token(arena), sequence, sandbox.OP_TANK_STATS, 0, 0,
                                         stat*256+percent, 0., 0., 0.)
            arena.sandbox_control(1, sandbox.Control.decode(payload))

        for sequence, stat in enumerate(stats, 1):
            update_stat(stat, 100, sequence)
        self.assertEqual(vehicle.effective_aiming_time_factor, .5)
        self.assertEqual(vehicle.effective_dispersion_factor, .5)
        self.assertEqual(vehicle.gun.yaw_rate, base_yaw * 2)
        self.assertEqual(vehicle.effective_hull_rotation_factor, 2.)
        from solbreaker.vehicle_data import Shell
        stock_shell = Shell(1, 76., 200., (100., 80.), None, None, 500., 0., 500.)
        _, _, shot = arena._launch(vehicle, stock_shell, 1.)
        self.assertEqual(shot.damage, stock_shell.damage * 2)
        self.assertEqual(vehicle.health, starting_health * 2)
        self.assertEqual(vehicle.max_health, base_health * 2)
        for sequence, stat in enumerate(stats, 7):
            update_stat(stat, 0, sequence)
        self.assertFalse(vehicle.sandbox_stats)
        self.assertEqual(vehicle.gun.yaw_rate, base_yaw)
        self.assertEqual(vehicle.health, starting_health)
        self.assertEqual(vehicle.max_health, base_health)

    def test_instant_braking_stops_before_reversing_and_zero_restores_stock(self):
        arena = Arena([dict(id=1, nickname='Pilot')], b'',
                      SimpleNamespace(height=lambda x, z: 0.), now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        vehicle = arena.vehicle_for(1)

        def brake_setting(percent, sequence):
            report = sandbox.INPUT.pack(sandbox.token(arena), sequence, sandbox.OP_TANK_STATS, 0, 0,
                                        sandbox.STAT_BRAKE*256+percent, 0., 0., 0.)
            arena.sandbox_control(1, sandbox.Control.decode(report))

        vehicle.last_input = 1.
        vehicle.speed = 15.
        brake_setting(50, 1)
        arena._drive(vehicle, arena.STEP, 1.)
        self.assertGreater(vehicle.speed, 0.)
        self.assertLess(vehicle.speed, 10.)
        brake_setting(100, 2)
        start = vehicle.pose.position
        arena._drive(vehicle, arena.STEP, 1.)
        self.assertEqual(vehicle.speed, 0.)
        self.assertEqual(vehicle.pose.position, start)

        vehicle.flags = 2
        vehicle.speed = 15.
        arena._drive(vehicle, arena.STEP, 1.)
        self.assertEqual(vehicle.speed, 0.)
        arena._drive(vehicle, arena.STEP, 1.)
        self.assertLess(vehicle.speed, 0.)

        brake_setting(0, 3)
        vehicle.flags = 0
        vehicle.speed = 15.
        arena._drive(vehicle, arena.STEP, 1.)
        self.assertGreater(vehicle.speed, 14.)

    def test_aim_hud_reports_remaining_settle_time_with_calibration(self):
        aiming = SimpleNamespace(aiming_time=2., dispersion_radius=.35)
        for progress, tenths in ((0., 24), (.5, 12), (1., 0)):
            message = aim_time_message(aiming, .8, progress)
            self.assertEqual(message[-14:], b'\x03TFS1AIMT'+struct.pack('<I',tenths)+b'\0')

    def test_map_border_toggle_stays_inside_the_last_terrain_sample(self):
        world = CollisionWorld.__new__(CollisionWorld)
        world.assets = SimpleNamespace(
            bounds=(-10., -10., 10., 10.), turret_node='turret',
            tank_shapes=[('hull', np.array([(-1., -1., -1.), (1., 1., 1.)]))])
        world.terrain = SimpleNamespace(MIN=-20., MIN_Z=-20., MAX_X=20., MAX_Z=20.,
                                        WIDTH=40., DEPTH=40., size=40)
        world.vehicle_assets = {}
        world._chassis_bounds = {}
        world.primary_id = 1
        original = Pose((8., 0., 0.), 0.)
        outside = Pose((12., 0., 0.), 0.)
        inside_terrain = Pose((17., 0., 0.), 0.)
        off_terrain = Pose((18.8, 0., 0.), 0.)
        vehicle = SimpleNamespace(entity_id=1, pose=original)
        arena = SimpleNamespace(world=world, emit=Mock())
        self.assertFalse(world._inside(outside, 1))
        Arena._toggle_map_border(arena, vehicle)
        self.assertTrue(world._inside(outside, 1))
        self.assertTrue(world._inside(inside_terrain, 1))
        self.assertFalse(world._inside(off_terrain, 1))
        self.assertFalse(world._inside(outside, 2))
        self.assertLess(world._border_pose(off_terrain, 1).position[0], 18.)
        vehicle.pose = outside
        Arena._toggle_map_border(arena, vehicle)
        arena.emit.assert_called_with('sandbox_map_border', 1, notice=sandbox.MAP_BORDER_OUTSIDE)
        self.assertIn(1, world.open_map_borders)
        vehicle.pose = original
        Arena._toggle_map_border(arena, vehicle)
        self.assertFalse(world._inside(outside, 1))

    def test_solo_battle_recipe_carries_the_room_rules(self):
        catalog = {101: 'rudniki_evening'}
        config = decode(TITLE, 'SolbreakerBots/2/1/2/1/0/1/0/1', 101, catalog)
        self.assertEqual(config.battle_settings, RoomBattleSettings(True, 0, True, bot_difficulty='normal'))
        self.assertEqual(packed_recipe(config, catalog) >> RULES_SHIFT, 7)
        self.assertEqual(packed_recipe(config, catalog, include_rules=False), 1010121)
        self.assertEqual(TrainingConfig.from_dict(config.to_dict()), config)
        self.assertEqual(TrainingConfig.from_dict({'mode': 'bots'}).battle_settings,
                         RoomBattleSettings())
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., training=config)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        self.assertTrue(arena.endless)
        self.assertTrue(arena.unlimited_lives)
        self.assertTrue(arena.unlimited_ammo)
        self.assertFalse(arena._combat_can_finish())

    def test_large_solo_recipe_round_trips_and_builds_15v15(self):
        config = decode(TITLE, 'SolbreakerBots/2/14/15/2/1/1/10/1/1', 0, {})
        self.assertEqual(config, TrainingConfig(mode='bots', allies=14, enemies=15,
            difficulty='hard', battle_mode='encounter', unlimited_lives=True,
            minutes=10, unlimited_ammo=True, large_teams=True))
        flags = packed_recipe(config, {}) >> RULES_SHIFT
        self.assertEqual(flags, 256 + 11*4 + 1 + 2)
        self.assertEqual((packed_recipe(config, {}) % (1 << RULES_SHIFT)) % 100, 14)
        self.assertEqual(packed_recipe(config, {}, include_rules=False) >> RULES_SHIFT, 256)
        with self.assertRaisesRegex(ValueError, 'exactly 29 bots'):
            TrainingConfig(mode='bots', allies=13, enemies=15, large_teams=True)

        uneven = decode(TITLE, 'SolbreakerBots/2/1/28/2/4/0/-1/0/1', 0, {})
        self.assertEqual((uneven.allies, uneven.enemies), (1, 28))
        self.assertEqual((packed_recipe(uneven, {}) % (1 << RULES_SHIFT)) % 100, 1)
        self.assertEqual(TrainingConfig.from_dict(uneven.to_dict()), uneven)

        class Spec:
            key, map_id = 'rudniki', 6
            capture_point, strategic_points = None, ()
            team_spawns = (
                tuple((float(i*14), -100.) for i in range(29)),
                tuple((float(i*14), 100.) for i in range(29)),
            )

            def spawn(self, team, slot):
                return self.team_spawns[team-1][slot]

            def yaw(self, team, slot):
                return 0. if team == 1 else math.pi

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        for settings, expected in ((config, (15, 15)), (uneven, (2, 28))):
            with self.subTest(teams=expected):
                arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1.,
                              training=settings, map_spec=Spec())
                self.addCleanup(arena.close)
                self.assertTrue(arena.large_teams)
                self.assertEqual(len(arena.vehicles), 30)
                self.assertEqual(tuple(sum(v.team == team for v in arena.vehicles.values())
                                       for team in (1, 2)), expected)

    def test_shared_room_applies_selected_bot_difficulty(self):
        from solbreaker.bot_roster import BotVehicle

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        roster = (BotVehicle(2, 0, None, 'heavyTank'),)
        arena = Arena([dict(id=1, nickname='Pilot', team=1)], b'', terrain,
                      now=1., solo=False, bot_roster=roster, build_world=False,
                      room_settings=RoomBattleSettings(bot_difficulty='hard'))
        self.addCleanup(arena.close)
        self.assertEqual({bot.difficulty for bot in arena.training_bots.values()}, {'hard'})

    def test_solo_bot_skirmish_finishes_after_the_last_enemy(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        for minutes in (None, 0):
            with self.subTest(minutes=minutes):
                config = TrainingConfig(mode='bots', battle_mode='elimination', enemies=2,
                                        minutes=minutes)
                arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., training=config)
                try:
                    arena.ready(1, 1.)
                    player = arena.vehicle_for(1)
                    first, last = (v for v in arena.vehicles.values() if v.team != player.team)
                    arena._damage_health(first, first.health, player.entity_id, 2., shell_hit=False)
                    arena._fixed_step(2.)
                    self.assertFalse(arena.finished_at)
                    arena.drain_events()

                    arena._damage_health(last, last.health, player.entity_id, 3., shell_hit=False)
                    arena._fixed_step(3.)
                    periods = [event.data['period'] for event in arena.drain_events()
                               if event.kind == 'period']
                    if minutes is None:
                        self.assertEqual((arena.finished_at, arena.winner, arena.finish_reason),
                                         (3., player.team, 'elimination'))
                        self.assertEqual(periods, [4])
                    else:
                        self.assertFalse(arena.finished_at)
                        self.assertEqual(periods, [])
                finally:
                    arena.close()

    def test_target_menu_buttons_have_client_actions(self):
        from solbreaker import client_practice_picker
        root = {'components': {'UIDataLocalVarsComponent': {'data': []}}, 'children': []}
        client_practice_picker.patch_menu({'ImportedPackages': []}, root, [])
        menu, = (panel for panel in root['children'] if panel.get('name') == 'SolTargetMenu')
        actions = client_practice_picker.actions()
        for control in menu['children'][1]['children']:
            event = control.get('components', {}).get('UIInputEventComponent', {})
            if command := event.get('onTouchUpInside'):
                self.assertIn(f'action {command}()', actions)

    def test_practice_menu_actions_manage_only_the_selected_dummy(self):
        arena = Arena([dict(id=1, nickname='Pilot')], b'',
                      SimpleNamespace(height=lambda x, z: 0.), now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        player = arena.vehicle_for(1)
        first, second = sorted(arena.practice_slots)[:2]
        target, other = arena.vehicles[first], arena.vehicles[second]
        for vehicle in (target, other):
            vehicle.health = 50
        arena.practice_active.update((first, second))
        arena.practice_spawned.update((first, second))
        arena.world = Mock(assets=SimpleNamespace(bounds=(0., 0., 100., 100.)))

        def menu(action, entity, sequence):
            wire = sandbox.INPUT.pack(sandbox.token(arena), sequence, sandbox.OP_PRACTICE_MENU, 0, 0,
                                      action, 0., 0., 0.)
            with patch.object(arena, '_ability_ray'), patch.object(
                    arena, 'aim_hit', return_value=(entity, target.pose.position)):
                arena.sandbox_control(1, sandbox.Control.decode(wire))

        menu(sandbox.MENU_HEAL, first, 1)
        self.assertEqual(target.health, target.max_health)
        self.assertEqual(other.health, 50)
        menu(sandbox.MENU_DESTROY, first, 2)
        self.assertFalse(target.alive)
        self.assertIn(first, arena.practice_active)
        self.assertEqual(player.kills, 0)
        menu(sandbox.MENU_REMOVE, first, 3)
        self.assertEqual(arena.practice_active, {second})
        self.assertEqual(arena.practice_reuse_slot, first)
        menu(sandbox.MENU_DESTROY, player.entity_id, 4)
        self.assertTrue(player.alive)
        arena.scenario_editor = False
        menu(sandbox.MENU_DESTROY, second, 5)
        self.assertEqual(other.health, 50)
        self.assertEqual([event.data['notice'] for event in arena.drain_events()
                          if event.kind == 'practice_feedback'],
                         [sandbox.MENU_HEALED, sandbox.MENU_DESTROYED,
                          sandbox.MENU_REMOVED, sandbox.MENU_MISS])

    def test_shared_scenario_editor_is_owner_only_and_separate_from_practice(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Guest', team=1),
                       dict(id=2, nickname='Owner', team=2)], b'', terrain,
                      now=1., solo=False, sandbox_enabled=True,
                      scenario_editor_accounts=(2,), room_settings=RoomBattleSettings())
        self.addCleanup(arena.close)
        self.assertFalse(arena.practice)
        self.assertTrue(arena.scenario_editor)
        self.assertEqual(len(arena.practice_slots), arena.SCENARIO_TARGET_SLOTS)
        self.assertFalse(arena.scenario_editor_allowed(1))
        self.assertTrue(arena.scenario_editor_allowed(2))
        guest_caps = struct.unpack('<I', sandbox.advertisement(arena, account_id=1)[-4:])[0]
        owner_caps = struct.unpack('<I', sandbox.advertisement(arena, account_id=2)[-4:])[0]
        self.assertFalse(guest_caps & sandbox.PLACE_TARGET_KEY)
        self.assertTrue(owner_caps & sandbox.PLACE_TARGET_KEY)
        self.assertFalse(sandbox.target_ai_available(arena, 1))
        self.assertTrue(sandbox.target_ai_available(arena, 2))
        arena.ready(1, 1.)
        arena.ready(2, 1.)
        control = sandbox.Control(sandbox.token(arena), 1, sandbox.OP_SPAWN_TARGET, 0,
                                  0, 0., 0., 0.)
        with patch.object(arena, '_spawn_practice_target') as spawn:
            arena.sandbox_control(1, control)
            spawn.assert_not_called()
            arena.sandbox_control(2, control)
            spawn.assert_called_once_with(arena.vehicle_for(2))

    def test_scenario_targets_do_not_hold_elimination_or_award_mode_score(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='One', team=1),
                       dict(id=2, nickname='Two', team=2)], b'', terrain,
                      now=1., solo=False, sandbox_enabled=True,
                      scenario_editor_accounts=(1,), room_settings=RoomBattleSettings())
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.ready(2, 1.)
        owner = arena.vehicle_for(1)
        opponent = arena.vehicle_for(2)
        target = arena.vehicles[min(arena.practice_slots)]
        target.health = target.max_health = 100
        target.team = opponent.team
        arena.practice_active.add(target.entity_id)
        arena._damage_health(target, target.health, owner.entity_id, 2., shell_hit=False)
        self.assertEqual((owner.damage, owner.kills), (0, 0))
        target.health = 100
        arena._damage_health(opponent, opponent.health, owner.entity_id, 2., shell_hit=False)
        arena._fixed_step(2.)
        self.assertEqual((arena.winner, arena.finish_reason), (1, 'elimination'))

    def test_scenario_return_fire_cannot_deliver_lethal_damage(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain,
                      now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        player = arena.vehicle_for(1)
        target = arena.vehicles[min(arena.practice_slots)]
        target.health = target.max_health = 100
        player.health = 10
        applied = arena._damage_health(player, 50, target.entity_id, 2., shell_hit=False)
        self.assertEqual((applied, player.health), (9, 1))

    def test_remove_only_the_aimed_practice_target_and_reuse_its_slot(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.drain_events()
        player = arena.vehicle_for(1)
        first, second = sorted(arena.practice_slots)[:2]
        arena.practice_active.update((first, second))
        arena.practice_spawned.update((first, second))
        for entity in (first, second):
            arena.vehicles[entity].health = 100
        arena.practice_gunners.update({first: object(), second: object()})
        arena.respawn_at[first] = 3.
        arena.practice_next_spawn = 4.
        world = Mock(assets=SimpleNamespace(bounds=(0., 0., 100., 100.)))
        arena.world = world
        control = sandbox.Control.decode(sandbox.INPUT.pack(
            sandbox.token(arena), 1, sandbox.OP_REMOVE_TARGET, 0, 0, 0, 0., 0., 0.))

        with patch.object(arena, 'aim_hit', return_value=(player.entity_id, player.pose.position)):
            arena.sandbox_control(1, control)
        world.relocate_training_body.assert_not_called()

        with patch.object(arena, 'aim_hit', return_value=(first, arena.vehicles[first].pose.position)):
            arena.sandbox_control(1, control)
        self.assertEqual(arena.practice_active, {second})
        self.assertEqual(arena.practice_gunners.keys(), {second})
        self.assertNotIn(first, arena.respawn_at)
        self.assertEqual(arena.practice_next_spawn, 0.)
        self.assertFalse(arena.vehicles[first].alive)
        self.assertTrue(arena.vehicles[second].alive)
        world.relocate_training_body.assert_called_once_with(first, arena.vehicles[first].pose)
        events = arena.drain_events()
        self.assertEqual([(event.actor, event.kind) for event in events if event.kind == 'practice_clear'],
                         [(first, 'practice_clear')])
        self.assertIn(vehicle_property(first, 1, b'\0'), event_messages(arena, arena.players[1], events))

        arena.practice_types = {0: [first, second]}
        pose = Pose((30., 1., 35.), 0.)
        world.training_placement.return_value = pose
        with patch.object(arena, 'aim_hit', return_value=(None, pose.position)), \
             patch.object(arena, '_restore_vehicle') as restore:
            arena._spawn_practice_target(player)
        restore.assert_called_once_with(first, pose)

    def test_quick_targets_keep_the_opening_aim_and_reject_a_reused_slot(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.drain_events()
        player = arena.vehicle_for(1)
        first, second = sorted(arena.practice_slots)[:2]
        arena.practice_active.update((first, second))
        target, other = arena.vehicles[first], arena.vehicles[second]
        target.descriptor, other.descriptor = b'\x11\x01', b'\x21\x02'
        target.health = other.health = 10
        point = (15., 0., 20.)
        player.gun.point = point
        player.gun.local = False
        arena.world = Mock(assets=SimpleNamespace(bounds=(0., 0., 100., 100.)), _dynamic_rotation=None)

        def action(op, session=1):
            payload = sandbox.INPUT.pack(sandbox.token(arena), op, sandbox.OP_PRACTICE_MENU,
                                         0, 0, (session << 8) | op, 0., 0., 0.)
            arena.sandbox_control(1, sandbox.Control.decode(payload))

        with patch.object(arena, 'aim_hit', return_value=(first, point)):
            action(sandbox.QUICK_OPEN)
        advertisement, notice = (
            int.from_bytes(sandbox.advertisement(arena, account_id=1, notice=flags)[-4:], 'little')
            for flags in (0, sandbox.PRACTICE_FEEDBACK | (sandbox.MENU_HEALED << 11)))
        self.assertTrue(advertisement & sandbox.CAP_QUICK_TARGETS)
        self.assertEqual((notice >> 11) & 7, sandbox.MENU_HEALED)
        messages = event_messages(arena, arena.players[1], arena.drain_events())
        self.assertIn(b'TFS1QTRG' + struct.pack('<IIHHI', sandbox.token(arena), 1, 0, 0x111, 0),
                      messages)
        player.gun.point = (50., 0., 55.)
        with patch.object(arena, 'aim_hit', return_value=(second, player.gun.point)) as aim, \
             patch.object(arena, '_spawn_practice_target') as spawn:
            action(sandbox.QUICK_OPEN)
            action(sandbox.QUICK_SPAWN)
            spawn.assert_called_once_with(player, point=point)
            action(sandbox.QUICK_HEAL)
            action(sandbox.QUICK_RETURN_FIRE)
            self.assertEqual(set(arena.practice_gunners), {first})
            action(sandbox.QUICK_RETURN_FIRE)
            self.assertFalse(arena.practice_gunners)
            aim.assert_not_called()
        self.assertEqual((target.health, other.health), (target.max_health, 10))
        action(sandbox.QUICK_REMOVE, session=2)
        self.assertIn(first, arena.practice_active)
        arena.vehicles[first] = replace(target)
        action(sandbox.QUICK_REMOVE)
        self.assertEqual(arena.practice_active, {first, second})

    def test_practice_replacement_reuses_removed_slot_with_a_new_client_entity(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.drain_events()
        player = arena.vehicle_for(1)
        other, slot = sorted(arena.practice_slots)[:2]
        target = arena.vehicles[slot]
        target.nickname = 'dummy 2'
        target.health = 100
        arena.practice_numbers.update({other: 1, slot: 2})
        arena.practice_spawned.update((other, slot))
        arena.practice_active.add(slot)

        pose = Pose((30., 1., 35.), 0.)
        old_model = SimpleNamespace(descriptor=target.descriptor)
        new_model = SimpleNamespace(descriptor=b'other model', optional_devices=())
        old_scene = SimpleNamespace(definition=old_model)
        new_scene = Mock(definition=new_model)
        scenes = {slot: old_scene}
        world = arena.world = Mock(assets=SimpleNamespace(bounds=(0., 0., 100., 100.)))
        world.assets_for.side_effect = scenes.__getitem__

        def place(entity, scene, points):
            scenes[entity] = scene
            return pose

        def restore(entity, placement, *, replacement):
            vehicle = arena.vehicles[entity]
            vehicle.pose = placement
            vehicle.descriptor = replacement[0]
            vehicle.definition = new_model
            vehicle.health = 280

        world.replace_training_body.side_effect = place
        with patch.object(arena, 'aim_hit', return_value=(slot, target.pose.position)):
            arena.sandbox_control(1, sandbox.Control(sandbox.token(arena), 1,
                                  sandbox.OP_REMOVE_TARGET, 0, 0, 0., 0., 0.))
        arena.practice_target = new_model
        with patch.object(arena, 'aim_hit', return_value=(None, pose.position)), \
             patch.object(arena, '_make_practice_scene', return_value=new_scene), \
             patch.object(arena, '_restore_vehicle', side_effect=restore):
            arena._spawn_practice_target(player)

        self.assertEqual(arena.practice_active, {slot})
        self.assertEqual(arena.vehicles[slot].nickname, 'dummy 2')
        self.assertEqual(arena.vehicles[slot].descriptor, new_model.descriptor)
        new_id = sandbox.vehicle_wire_id(arena, slot)
        self.assertNotEqual(new_id, slot)
        self.assertEqual(sandbox.vehicle_arena_id(arena, new_id), slot)
        self.assertEqual(sandbox.vehicle_arena_id(arena, slot), -1)
        events = arena.drain_events()
        self.assertEqual([e.kind for e in events], ['practice_clear', 'practice_retire', 'practice_spawn'])
        self.assertEqual(events[-1].client_actor, new_id)
        wire = event_messages(arena, arena.players[1], events)
        cleared = vehicle_property(slot, 1, b'\0')
        added = health_changed(new_id, 280, 0)
        self.assertLess(wire.index(cleared), wire.index(added))

    def test_enemy_ai_menu_can_change_one_target_or_all(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.world = Mock()
        player = arena.vehicle_for(1)
        first, second = sorted(arena.practice_slots)[:2]
        arena.practice_active.update((first, second))
        for entity in (first, second):
            arena.vehicles[entity].health = 100

        def select(value):
            request = sandbox.INPUT.pack(sandbox.token(arena), 1, sandbox.OP_TARGET_AI, 0, 0, value, 0., 0., 0.)
            arena.sandbox_control(1, sandbox.Control.decode(request))

        with patch.object(arena, 'aim_hit', return_value=(first, player.pose.position)):
            select(3)
            self.assertEqual({eid: ai.difficulty for eid, ai in arena.practice_gunners.items()}, {first: 'hard'})
            select(8)
            self.assertEqual({eid: ai.difficulty for eid, ai in arena.practice_gunners.items()}, {first: 'unicum'})
            select(9)
            self.assertEqual({eid: ai.difficulty for eid, ai in arena.practice_gunners.items()},
                             {first: 'unicum', second: 'unicum'})
            with self.assertRaisesRegex(ValueError, 'Invalid target AI'):
                select(10)
            select(5)
            self.assertEqual({eid: ai.difficulty for eid, ai in arena.practice_gunners.items()},
                             {first: 'easy', second: 'easy'})
            with patch.object(arena, '_update_mad_spotting') as spotting:
                arena._update_team_spotting(1.)
            self.assertEqual(spotting.call_args.args[0], (player, arena.vehicles[first], arena.vehicles[second]))
            select(0)
            self.assertEqual(set(arena.practice_gunners), {second})
        with patch.object(arena, 'aim_hit', return_value=(player.entity_id, player.pose.position)):
            select(3)
        self.assertEqual(arena.events[-1].data['count'], 0)
        select(4)
        self.assertFalse(arena.practice_gunners)
        self.assertNotIn(1, arena._sandbox_inputs)

    def test_recon_7v7_excludes_reserved_targets_and_tracks_the_current_model(self):
        from solbreaker.base import ClientSession
        from solbreaker.recon_binding import ReconBindings

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1.,
                      training=TrainingConfig(mode='bots', allies=6, enemies=7),
                      sandbox_enabled=True, recon_enabled=True)
        self.addCleanup(arena.close)
        self.assertEqual(len(arena.vehicles), 14 + arena.SCENARIO_TARGET_SLOTS)
        arena.started = 1.
        arena.players[1].loaded = True
        addr = ('127.0.0.1', 20000)
        client = ClientSession(b'', 1, account_created=True, account_id=1,
                               arena_id=arena.result_id, phase='battle', battle_spawned=True)
        endpoint = SimpleNamespace(clients={addr: client}, arenas={arena.result_id: arena})
        bindings = ReconBindings(endpoint, clock=lambda: 2.)
        token = bindings.issue_trusted(addr, client)
        handler = GameArenaHandler(arena, None)

        def markers():
            local = decode_recon(bindings.snapshot(token))
            command = Command('recon_snapshot', 2., 1, struct.pack('<I', local.sequence))
            self.assertEqual(local, decode_recon(handler.apply(command).recon))
            return local.markers

        self.assertEqual(markers(), ())
        observer = arena.vehicle_for(1)
        enemy = next(v for v in arena._mode_vehicles() if v.team != observer.team)
        target = min(arena.practice_slots)
        arena.practice_spawned.add(target)
        arena.practice_active.add(target)
        arena.vehicles[target].health = 100
        self.assertEqual(markers(), ())
        for now, entity in ((2., enemy.entity_id), (4., target)):
            arena.recon.aim(observer.entity_id, entity, now)
            arena.recon.aim(observer.entity_id, entity, now + 2.)
            arena.simulation_time = now + 2.
            if entity == enemy.entity_id:
                self.assertEqual(markers(), (entity,))
        self.assertEqual(markers(), (enemy.entity_id, target))
        arena.practice_client_ids[target] = sandbox.PRACTICE_ENTITY_BASE
        self.assertEqual(markers(), (enemy.entity_id, sandbox.PRACTICE_ENTITY_BASE))
        arena.practice_active.clear()
        self.assertEqual(markers(), (enemy.entity_id,))

    def test_recon_large_rosters_keep_standard_and_large_limits_separate(self):
        from solbreaker.recon import ReconState
        from solbreaker.recon_snapshot import RosterVehicle, build_recon_snapshot

        roster = [RosterVehicle(i, 1 if i == 1 else 2, True) for i in range(1, 31)]
        kwargs = dict(battle_id=UUID(int=1), sequence=1, now=2.)
        with self.assertRaises(ValueError):
            build_recon_snapshot(ReconState(), roster, 1, **kwargs)
        view = build_recon_snapshot(ReconState(), roster, 1, large_teams=True, **kwargs)
        self.assertEqual(view.markers, ())
        with self.assertRaises(ValueError):
            build_recon_snapshot(ReconState(), roster + [RosterVehicle(31, 1, True)], 1,
                                 large_teams=True, **kwargs)

    def test_practice_target_is_spotted_under_its_current_client_id(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        observer = arena.vehicle_for(1)
        target = arena.vehicles[min(arena.practice_slots)]
        target.health = 100
        arena.practice_active.add(target.entity_id)
        client_id = sandbox.PRACTICE_ENTITY_BASE
        arena.practice_client_ids[target.entity_id] = client_id
        self.assertFalse(arena._player_attached(target))

        def markers():
            view = build_team_spotting_snapshot(
                arena, observer.entity_id, battle_id=UUID(arena.result_id), sequence=1)
            return decode_recon(encode_arena_recon_snapshot(arena, view, observer.entity_id)).markers

        self.assertEqual(markers(), (client_id,))
        arena.practice_active.clear()
        self.assertEqual(markers(), ())

    def test_practice_pick_decodes_modules_and_obeys_turret_compatibility(self):
        track = Module('standard_track', 'Standard tracks')
        engine = Module('stock_engine', 'Stock engine')
        basic = Module('small_turret', 'Small turret')
        large = Module('large_turret', 'Large turret')
        standard = Module('stock_gun', 'Stock gun')
        heavy = Module('heavy_gun', 'Heavy gun')
        choices = Modules((track,), (basic, large), ((standard,), (standard, heavy)), (engine,))
        selection = (0x0110 << 16) | 0x0101
        report = sandbox.Control.decode(sandbox.INPUT.pack(1, 1, sandbox.OP_PICK_TARGET, 0, 0, selection, 0., 0., 0.))
        self.assertEqual(report.shot & 0xffff, 0x0101)
        configuration = choices.configuration(report.shot >> 16)
        self.assertEqual((configuration.turret, configuration.gun), ('large_turret', 'heavy_gun'))
        with self.assertRaisesRegex(ValueError, 'Incompatible'):
            choices.configuration(0x0100)

    def test_teleport_requires_sandbox_and_a_clear_destination(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.drain_events()
        vehicle = arena.vehicle_for(1)
        world = Mock()
        arena.world = world
        world.motion = {vehicle.entity_id: Motion((2., 0., -7.))}
        world.ground_motion = {}
        world._dynamic_rotation.return_value = None
        vehicle.pose = Pose(vehicle.pose.position, 0.)
        vehicle.gun.set_angles(math.pi/2, 0.)
        pose = Pose((20., 1., 30.), vehicle.pose.yaw, 0., 0.)
        world.training_placement.side_effect = (None, pose)
        control = sandbox.Control(sandbox.token(arena), 1, sandbox.OP_TELEPORT, 0, 0, 0., 0., 0.)
        with patch.object(arena, 'aim_hit', return_value=(None, (20., 0., 30.))) as aim_hit:
            arena.practice = False
            arena.sandbox_enabled = False
            arena.sandbox_control(1, control)
            world.training_placement.assert_not_called()
            arena.sandbox_enabled = True
            arena.sandbox_control(1, control)
            world.relocate_training_body.assert_not_called()
            arena.sandbox_control(1, control)
        self.assertGreater(aim_hit.call_args.kwargs['ray'][1][0], .99)
        self.assertGreater(arena.shot_ray(vehicle)[1][2], .99)
        world.training_placement.assert_called_with(
            vehicle.entity_id, 20., 30., pose.yaw, stationary=True)
        world.relocate_training_body.assert_called_once_with(
            vehicle.entity_id, pose, motion=Motion((2.,0.,-7.)))
        self.assertEqual(world.ground_motion[vehicle.entity_id], GroundMotion((2.,-7.), active=True))
        self.assertEqual(vehicle.speed, -7.)
        self.assertEqual(vehicle.pose, pose)
        self.assertIn(sandbox.advertisement(arena, notice=sandbox.TELEPORTED),
                      event_messages(arena, arena.players[1], arena.drain_events()))

    def test_gravity_jump_works_without_sandbox_and_rejects_heavies_and_repeats(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        config = TrainingConfig(mode='bots', battle_mode='gravity')
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., training=config)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.drain_events()
        vehicle = arena.vehicle_for(1)
        vehicle.definition = SimpleNamespace(mass=25000.)
        world = Mock(motion={vehicle.entity_id: SimpleNamespace(grounded=True)})
        arena.world = world
        control = sandbox.Control(sandbox.token(arena), 1, sandbox.OP_GRAVITY_JUMP, 0, 0, 0., 0., 0.)
        arena.sandbox_control(1, control)
        world.add_flight_velocity.assert_not_called()
        vehicle.consumables = (ConsumableState(GRAVITY_JUMP_SPEC),)
        arena.sandbox_control(1, control)
        arena.sandbox_control(1, control)
        world.add_flight_velocity.assert_called_once_with(
            vehicle.entity_id, (0., 5.8 * 2.25 * math.sqrt(3.53 / 2.5), 11.25))
        self.assertEqual(vehicle.consumables[0].state_at(1.).state, COOLDOWN)
        self.assertEqual(arena.equipment_state(vehicle), ())
        fx = provision_effect_message(vehicle.entity_id, GRAVITY_JUMP_SPEC.compact_id)
        self.assertIn(fx, event_messages(arena, arena.players[1], arena.drain_events()))
        lunar = pb_blob(5, b'Lunar') + pb_blob(7, b'lunar') + pb_blob(8, b'lunar')
        self.assertIn(lunar, initial_messages(arena, arena.players[1]))

    def test_gravity_defender_burst_keeps_momentum_and_only_lifts_on_takeoff(self):
        # FVE Defender 11.22, ten shots. Keep both integration paths real,
        # replacing only the native body's velocity setter and collision query.
        pose = Pose((0., 0., 0.), 0.)
        vehicle = SimpleNamespace(entity_id=1, definition=SimpleNamespace(mass=60400.), pose=pose)
        world = CollisionWorld.__new__(CollisionWorld)
        motion = Motion(velocity=(2., 0., -3.))
        world.poses, world.motion, world._synced = {1: pose}, {1: motion}, {}
        angular = {}
        def set_velocity(entity, velocity, spin, **options):
            angular[entity] = spin
        world._unified_physics = SimpleNamespace(angular_velocities=angular, _synced_kinematics={},
            pose_clear=lambda *_: True, set_velocity=Mock(side_effect=set_velocity))
        arena = SimpleNamespace(world=world)
        scale = math.sqrt(40000. / 60400.) * 100. / 120.
        for shots in range(1, 11):
            Arena._gravity_shell_impulse(arena, vehicle, SimpleNamespace(caliber=100., speed=2160., missile=None),
                                         (1., 0., 0.), recoil=True)
            self.assertFalse(motion.grounded)
            x, y, z = motion.velocity
            self.assertAlmostEqual(x, 2. - shots * .016 * 100**2 * 2160. / 60400.)
            self.assertAlmostEqual(y, scale * 1.25)
            self.assertEqual(z, -3.)
            self.assertAlmostEqual(world.flight_spin(1)[2], shots * .45 * .016 * 100**2 * 2160. / 60400.)
        self.assertEqual(world._unified_physics.set_velocity.call_count, 10)

    def test_gravity_collisions_do_not_damage_hp_or_tracks(self):
        arena = Arena([dict(id=1, nickname='Pilot'), dict(id=2, nickname='Peer')], b'',
                      SimpleNamespace(height=lambda x, z: 0.), now=1., solo=False, room_mode='gravity')
        self.addCleanup(arena.close)
        first, second = (arena.vehicle_for(i) for i in (1, 2))
        part = 'chassis_track_L'
        track = first.tracks[part] = TrackState(TrackSpec(100., 60., 25., 10.))
        health = (first.health, second.health)

        arena._fall_impacts([dict(entity=first.entity_id, fraction=1., kind='terrain', speed=20.,
                                  point=(0., 0., 0.), normal=(0., 1., 0.))], 2.)
        arena._track_fall_impacts([dict(entity=first.entity_id, track=part, speed=20., height=30.)], 2.)
        arena._ground_impact(dict(entity_a=first.entity_id, entity_b=second.entity_id,
                                  ram=True, ram_energy_a=500000., ram_energy_b=700000.), 2.)

        self.assertEqual((first.health, second.health), health)
        self.assertEqual(track.health, track.spec.max_health)
        impact = next(event for event in arena.drain_events() if event.kind == 'ground_impact')
        self.assertEqual((impact.data['ram_damage_a'], impact.data['ram_damage_b']), (0, 0))

    def test_restore_hp_updates_players_and_requires_sandbox_and_a_living_tank(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')],
                      b'', terrain, now=1., solo=False, sandbox_enabled=False)
        self.addCleanup(arena.close)
        arena.gravity_mode = True
        arena.ready(1, 1.)
        arena.ready(2, 1.)
        arena.drain_events()
        vehicle = arena.vehicle_for(1)
        vehicle.health = 1
        body = report(sandbox.token(arena), op=sandbox.OP_RESTORE_HP)
        control = sandbox.Control.decode(body[len(sandbox.PREFIX):-1])
        arena.sandbox_control(1, control)
        self.assertEqual(vehicle.health, 1)
        self.assertEqual(arena.drain_events(), [])

        arena.sandbox_enabled = True
        arena.sandbox_control(1, control)
        self.assertEqual(vehicle.health, vehicle.max_health)
        events = arena.drain_events()
        self.assertEqual([event.kind for event in events], ['sandbox_restore_hp'])
        notice = sandbox.advertisement(arena, notice=sandbox.HP_RESTORED)
        for player_id in (1, 2):
            result = event_messages(arena, arena.players[player_id], events)
            self.assertIn(vehicle_property(vehicle.entity_id, 3, struct.pack('<h', vehicle.health)), result)
            self.assertIn(health_changed(vehicle.entity_id, vehicle.health, 0), result)
            self.assertEqual(notice in result, player_id == 1)

        arena.sandbox_control(1, control)
        self.assertEqual(arena.drain_events(), [])
        vehicle.health = 0
        arena.sandbox_control(1, control)
        self.assertEqual(vehicle.health, 0)
        self.assertEqual(arena.drain_events(), [])

    def test_practice_starts_empty_and_keeps_running_past_the_clock(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.drain_events()
        self.assertEqual([vehicle.entity_id for _, vehicle in present_vehicles(arena)], [200])
        self.assertEqual(len(arena.practice_slots), 7)
        reconnect = reconnect_message_parts(arena, arena.players[1])
        self.assertIn(vehicle_property(200, 1, b'\1'), reconnect)
        self.assertNotIn(vehicle_property(201, 1, b'\0'), reconnect)

        arena._fixed_step(1.+arena.battle_seconds)
        self.assertFalse(arena.finished_at)
        self.assertFalse(arena.solo_victory_team)
        self.assertEqual([event.data['period'] for event in arena.drain_events()
                          if event.kind == 'period'], [3])
        arena.leave(1, reason='leave')
        self.assertTrue(arena.finished_at)
        self.assertEqual(arena.results(), [])

    def test_practice_target_selection_fire_and_clear_reuse_the_same_slot(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.drain_events()
        player = arena.vehicle_for(1)
        entity = min(arena.practice_slots)
        alternate = entity + 1
        arena.practice_types = {0: [entity], 1: [alternate]}
        world = Mock(assets=SimpleNamespace(bounds=(0., 0., 100., 100.)))
        arena.world = world
        pose = Pose((30., 1., 35.), 0.)
        world.training_placement.return_value = pose

        def action(*ops):
            for op in ops:
                arena.sandbox_control(1, sandbox.Control(sandbox.token(arena), 1, op, 0, 0, 0., 0., 0.))

        def restore(ident, placement):
            vehicle = arena.vehicles[ident]
            vehicle.pose = placement
            vehicle.health = 280

        with patch.object(arena, 'aim_hit', return_value=(None, pose.position)), \
             patch.object(arena, '_restore_vehicle', side_effect=restore):
            action(sandbox.OP_NEXT_TARGET, sandbox.OP_TOGGLE_TARGET_FIRE, sandbox.OP_SPAWN_TARGET)
            self.assertEqual(arena.practice_selection, 1)
            self.assertEqual(set(arena.practice_gunners), {alternate})
            world.set_tracked_presence.assert_called_with(alternate, True)
            self.assertTrue(arena.vehicles[alternate].alive)
            self.assertFalse(arena.vehicles[entity].alive)
            self.assertEqual(arena.vehicles[alternate].nickname, 'dummy 1')
            self.assertFalse(arena.vehicles[alternate].mad_unspotted)
            self.assertTrue(next(e for e in arena.drain_events() if e.kind == 'practice_spawn').data['first'])

            action(sandbox.OP_CLEAR_TARGETS)
            world.set_tracked_presence.assert_called_with(alternate, False)
            self.assertFalse(arena.vehicles[alternate].alive)
            self.assertFalse(arena.practice_gunners)
            self.assertNotEqual(arena.vehicles[alternate].pose, pose)
            self.assertIn('practice_clear', [e.kind for e in arena.drain_events()])
            self.assertEqual(arena.vehicle_for(1), player)

            world.training_placement.return_value = None
            action(sandbox.OP_SPAWN_TARGET)
            world.set_tracked_presence.assert_called_with(alternate, False)
            self.assertFalse(arena.vehicles[alternate].alive)
            world.training_placement.return_value = pose
            arena.simulation_time += .5
            action(sandbox.OP_TOGGLE_TARGET_FIRE, sandbox.OP_SPAWN_TARGET)
            world.set_tracked_presence.assert_called_with(alternate, True)
            self.assertTrue(arena.vehicles[alternate].alive)
            self.assertFalse(arena.practice_gunners)
            self.assertFalse(next(e for e in arena.drain_events() if e.kind == 'practice_spawn').data['first'])

    def test_training_room_waits_for_last_player_even_if_one_team_leaves(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')],
                      b'', terrain, now=1., solo=False, room_settings=RoomBattleSettings())
        self.addCleanup(arena.close)
        owner = GameArenaHandler(arena, None)
        owner.apply(Command('ready', 1., 1))
        owner.apply(Command('ready', 1., 2))
        owner.apply(Command('leave', 2., 1))
        arena._fixed_step(2.)
        self.assertFalse(arena.finished_at)
        owner.apply(Command('leave', 3., 2))
        self.assertEqual((arena.finished_at, arena.winner, arena.finish_reason), (3., 0, 'leave'))

    def test_training_room_lives_and_clock_are_independent(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        for minutes in (0, 1):
            with self.subTest(minutes=minutes):
                arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')],
                              b'', terrain, now=1., solo=False,
                              room_settings=RoomBattleSettings(True, minutes))
                self.addCleanup(arena.close)
                arena.ready(1, 1.)
                arena.ready(2, 1.)
                self.assertEqual(next(e.data['seconds'] for e in arena.events if e.kind == 'period'),
                                 60 * minutes)
                vehicle = arena.vehicle_for(1)
                arena._damage_health(vehicle, vehicle.health, None, 2., shell_hit=False)
                arena._fixed_step(2.)
                self.assertEqual(arena.respawn_at, {vehicle.entity_id: 5.})
                self.assertFalse(arena.finished_at)
                arena._fixed_step(700.)
                self.assertEqual(arena.finish_reason, 'timeout' if minutes else '')

    def test_respawn_restores_the_native_roster_before_notifying_the_avatar(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        player = arena.players[1]
        vehicle = arena.vehicle_for(1)
        arena.emit('practice_spawn', vehicle.entity_id, first=False, repaired=[])
        data = event_messages(arena, player, arena.drain_events())
        info = vehicle_info(vehicle.entity_id, 'Pilot', 1, 1, b'')
        roster_update = arena_update(11, pb_blob(10, pb_blob(1, info)))
        resurrection = arena_update(20, pb_blob(6, pb_int(1, vehicle.entity_id)))
        self.assertIn(health_changed(vehicle.entity_id, vehicle.health, 0) +
                      roster_update + resurrection, data)
        notice = sandbox.advertisement(arena, notice=sandbox.TARGET_PLACED)
        self.assertNotIn(notice, data)
        arena.emit('practice_spawn', vehicle.entity_id, first=False, repaired=[],
                   placed_by=player.vehicle_id)
        events = arena.drain_events()
        self.assertIn(notice, event_messages(arena, player, events))
        self.assertNotIn(notice, event_messages(
            arena, SimpleNamespace(vehicle_id=999, team=2), events))

    def test_fast_reload_is_separate_from_room_ammunition(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        for enabled in (False, True):
            with self.subTest(sandbox=enabled):
                arena = Arena([dict(id=1, nickname='One', ammo=1),
                               dict(id=2, nickname='Two')], b'', terrain,
                              now=1., solo=False, sandbox_enabled=enabled,
                              room_settings=RoomBattleSettings(unlimited_ammo=True))
                self.addCleanup(arena.close)
                arena.ready(1, 1.)
                arena.ready(2, 1.)
                vehicle = arena.vehicle_for(1)
                self.enterContext(patch.object(arena, 'shell_for', return_value=SimpleNamespace(
                    effect_index=0, speed=500., gravity=0., compact_id=vehicle.shell_id,
                    missile=None, max_distance=100.)))
                arena._fire_vehicle(vehicle, 1.)
                self.assertEqual((vehicle.clip, vehicle.ammo, vehicle.reload_at), (0, 1, 7.))
                control = sandbox.Control(sandbox.token(arena), 1, sandbox.OP_STATE, sandbox.FAST_RELOAD, 0, 0., 0., 0.)
                arena.sandbox_control(1, control)
                self.assertEqual(vehicle.reload_at, 1.5 if enabled else 7.)
                if enabled:
                    arena._fixed_step(1.5)
                    arena._fire_vehicle(vehicle, 1.5)
                    self.assertEqual((vehicle.clip, vehicle.ammo, vehicle.reload_at), (0, 1, 2.))
                    arena.sandbox_control(1, sandbox.Control(sandbox.token(arena), 2, sandbox.OP_STATE, 0, 0, 0., 0., 0.))
                    self.assertEqual(vehicle.reload_total, 6.)

    def test_fast_autoreloader_keeps_the_first_refill_when_switching_rounds(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')],
                      b'', terrain, now=1., solo=False, sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.ready(2, 1.)
        vehicle = arena.vehicle_for(1)
        vehicle.definition = SimpleNamespace(weapon=SimpleNamespace(
            reload=15., interval=2., pump_reload_times=(4., 5., 6.)))
        vehicle.ammo_by_shell[vehicle.shell_id] = vehicle.ammo = 8
        other_shell = vehicle.shell_id+1
        vehicle.ammo_by_shell[other_shell] = 6
        vehicle.clip = 0
        arena._pump_segment(vehicle, 1.)
        control = sandbox.Control(sandbox.token(arena), 1, sandbox.OP_STATE, sandbox.FAST_RELOAD, 0, 0., 0., 0.)
        arena.sandbox_control(1, control)
        self.assertEqual(vehicle.pump_at, 1.5)
        arena.drain_events()

        self.assertTrue(arena.select_shell(1, 0, other_shell, now=1.25))
        self.assertEqual((vehicle.shell_id, vehicle.clip, vehicle.pump_at), (other_shell, 0, 1.5))
        body = event_messages(arena, arena.players[1], arena.drain_events())
        self.assertIn(avatar_method(12, struct.pack('<IBf', vehicle.entity_id, 6, .25)), body)
        arena.step(1.5)
        self.assertEqual((vehicle.clip, vehicle.ammo, vehicle.pump_at), (1, 6, 2.))
        self.assertTrue(any(event.kind == 'reload' and event.data['delay'] == 0.
                            and event.data['total'] == .5 for event in arena.drain_events()))

    def test_god_mode_converts_shell_damage_to_non_penetration(self):
        from solbreaker.armor import ShotResult

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        for enabled in (False, True):
            with self.subTest(sandbox=enabled):
                arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')],
                              b'', terrain, now=1., solo=False, sandbox_enabled=enabled)
                self.addCleanup(arena.close)
                arena.ready(1, 1.)
                arena.ready(2, 1.)
                shooter, target = (arena.vehicle_for(i) for i in (1, 2))
                control = sandbox.Control(sandbox.token(arena), 1, sandbox.OP_STATE, sandbox.GOD_MODE, 0, 0., 0., 0.)
                arena.sandbox_control(2, sandbox.Control.decode(control.encode()))
                health = target.health
                event = SimpleNamespace(shooter=shooter.entity_id, target=target.entity_id,
                                        shot=1, at=1., point=(0., 0., 0.), target_state=None)
                hit = SimpleNamespace(external=False)
                shell = SimpleNamespace(kind='ARMOR_PIERCING', damage=100, missile=None, poison_level=None)
                arena._apply_impact(event, ShotResult('penetrated', hit, 100), target.entity_id,
                                    direct=True, shell=shell)
                self.assertEqual(target.health, health if enabled else health - 100)
                feedback = [row.data['outcome'] for row in arena.events if row.kind == 'feedback']
                self.assertEqual(feedback, ['not_penetrated' if enabled else 'penetrated'])

    def test_penetrating_hit_without_hp_loss_uses_no_damage_voice(self):
        from solbreaker.armor import ShotResult

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')],
                      b'', terrain, now=1., solo=False)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.ready(2, 1.)
        shooter, target = (arena.vehicle_for(i) for i in (1, 2))
        event = SimpleNamespace(shooter=shooter.entity_id, target=target.entity_id,
                                shot=1, at=1., point=(0., 0., 0.), target_state=None)
        hit = SimpleNamespace(external=False)
        shell = SimpleNamespace(kind='ARMOR_PIERCING', damage=100, missile=None, poison_level=None)
        health = target.health
        with patch.object(arena, '_shield_factor', return_value=0.):
            arena._apply_impact(event, ShotResult('penetrated', hit, 100), target.entity_id,
                                direct=True, shell=shell)
        self.assertEqual(target.health, health)
        wire = event_messages(arena, arena.players[1], arena.drain_events())
        self.assertIn(avatar_method(38, struct.pack('<II', target.entity_id, 0x20) + b'\0\0'), wire)
        self.assertNotIn(shot_feedback(target.entity_id, 'penetrated'), wire)
        self.assertEqual(shot_feedback(target.entity_id, 'splash', damage=20, direct_he=True),
                         avatar_method(38, struct.pack('<II', target.entity_id, 0x1000) + b'\0\0'))

    def test_fast_reload_rescales_equipment_and_boss_cooldowns(self):
        from solbreaker import big_boss

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')], b'', terrain,
                      now=1., solo=False, sandbox_enabled=True, room_mode='big_boss')
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.ready(2, 1.)
        vehicle = arena.vehicle_for(1)
        charge = next(slot for slot in vehicle.consumables if slot and slot.spec is big_boss.MEGASHOT)
        self.assertEqual(charge.ready_at, 31.)
        equipment = ConsumableState(ConsumableSpec('afterburning', 14, 0x0efb, 3., 20.))
        vehicle.consumables = (equipment, *vehicle.consumables[1:])
        self.assertTrue(equipment.activate(1.))
        token = sandbox.token(arena)
        arena.sandbox_control(1, sandbox.Control(token, 1, sandbox.OP_STATE, sandbox.FAST_RELOAD, 0, 0., 0., 0.))
        self.assertEqual((equipment.ready_at, charge.ready_at), (1.5, 1.5))
        self.assertTrue(any(event.kind == 'consumable_state' and event.data['ident'] == charge.spec.ident
                            and event.data['total'] == 1 for event in arena.events))
        self.assertTrue(charge.activate(1.5))
        self.assertEqual(charge.ready_at, 2.)
        self.assertEqual(equipment.state_at(1.5).state, ACTIVE)
        self.assertFalse(equipment.activate(1.5))
        self.assertEqual(equipment.state_at(4.).state, READY)
        arena.simulation_time = 1.75
        arena.sandbox_control(1, sandbox.Control(token, 2, sandbox.OP_STATE, 0, 0, 0., 0., 0.))
        self.assertEqual(charge.ready_at, 21.75)
        arena.simulation_time = 1.8
        arena.sandbox_control(1, sandbox.Control(token, 3, sandbox.OP_STATE, sandbox.FAST_RELOAD, 0, 0., 0., 0.))
        arena._consumables(vehicle, 4.)
        expiry = next(event for event in reversed(arena.events)
                      if event.kind == 'consumable_state' and event.data['ident'] == 14)
        self.assertEqual(expiry.data['state'], READY)
        self.assertEqual(expiry.data['equipment'], ((14, READY, 1., 3.),))

    def test_unlimited_lives_keep_roster_active_and_send_kill_statistics(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        for unlimited in (False, True):
            with self.subTest(unlimited=unlimited):
                arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')],
                              b'', terrain, now=1., solo=False,
                              room_settings=RoomBattleSettings(unlimited))
                self.addCleanup(arena.close)
                killer, target = arena.vehicle_for(1), arena.vehicle_for(2)
                arena._damage_health(target, target.health, killer.entity_id, 2., shell_hit=False)
                events = arena.drain_events()
                data = event_messages(arena, arena.players[1], events)
                victim, source = pb_int(1, target.entity_id), pb_int(2, killer.entity_id)
                roster_death = arena_update(6, pb_blob(6, victim + source))
                kills = arena_update(5, pb_blob(5, pb_blob(1, pb_int(1, killer.entity_id) + pb_int(2, 1))))
                self.assertIn(vehicle_property(target.entity_id, 1, b'\0'), data)
                self.assertIn(kills, data)
                self.assertEqual(roster_death in data, not unlimited)
                self.assertEqual(team_kill_score(arena, arena.players[1]) in data, unlimited)
                cue = crew_voice_message(VOICE_ENEMY_KILLED)
                self.assertEqual(data.count(cue), 1)
                self.assertNotIn(cue, event_messages(arena, arena.players[2], events))

    def test_track_voice_goes_to_the_driver_once_per_break(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')],
                      b'', terrain, now=1., solo=False)
        self.addCleanup(arena.close)
        vehicle = arena.vehicle_for(1)
        for broken in (True, False):
            arena.emit('module_state', vehicle.entity_id, critical=(), destroyed=(34,),
                       reason=1, extra=34, track_just_broke=broken)
        events = arena.drain_events()
        cue = crew_voice_message(VOICE_TRACK_DESTROYED)
        self.assertEqual(event_messages(arena, arena.players[1], events).count(cue), 1)
        self.assertNotIn(cue, event_messages(arena, arena.players[2], events))

    def test_ally_death_does_not_play_teamkill_voice(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        accounts = [dict(id=i, nickname=str(i), team=team)
                    for i, team in ((1, 1), (2, 2), (3, 2), (4, 1))]
        for source in (1, 3, None):
            with self.subTest(source=source):
                arena = Arena(accounts, b'', terrain, now=1., solo=False,
                              room_settings=RoomBattleSettings(unlimited_lives=True))
                self.addCleanup(arena.close)
                victim = arena.vehicle_for(2)
                killer = arena.vehicle_for(source).entity_id if source is not None else None
                arena._damage_health(victim, victim.health, killer, 2., shell_hit=False)
                events = arena.drain_events()
                cue = crew_voice_message(0x23)
                for player in arena.players.values():
                    self.assertNotIn(cue, event_messages(arena, player, events))

    def test_negotiation_uses_current_arena_and_rejects_replayed_input(self):
        arena = Mock(unique_id=123, sandbox_enabled=False, owner_backed=True)
        client = SimpleNamespace(reconnect_replay=False, battle_spawned=True, sandbox_input=None,
                                 reliable_window_used=0, account_id=1)
        endpoint = Mock()
        address = ('127.0.0.1', 1234)
        self.assertTrue(sandbox.receive(endpoint, address, client, arena, report(0), 1.))
        endpoint.send.assert_not_called()
        arena.sandbox_enabled = True
        sandbox.receive(endpoint, address, client, arena, report(0), 1.1)
        endpoint.send.assert_called_once_with(address, client, sandbox.advertisement(arena))
        for stamp, token, sequence in ((1.2, 999, 2), (1.3, 123, 2), (1.4, 123, 2)):
            sandbox.receive(endpoint, address, client, arena, report(token, sequence, sandbox.BOOST), stamp)
        endpoint.owner_service.sandbox.assert_called_once()

    def test_regular_jet_camera_cannot_enable_sandbox_actions(self):
        arena = Arena([dict(id=1, nickname='Pilot')], b'',
                      SimpleNamespace(height=lambda x, z: 0.), now=1.)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        jet = arena.vehicle_for(1)
        jet.definition = SimpleNamespace(name='USA_A_10A_Late', flight_kind='jet')
        client = SimpleNamespace(reconnect_replay=False, battle_spawned=True, sandbox_input=None,
                                 reliable_window_used=0, account_id=1)
        endpoint = Mock()
        address = ('127.0.0.1', 1234)
        sandbox.receive(endpoint, address, client, arena, report(0), 1.)
        self.assertTrue(endpoint.send.call_args.args[2].endswith(b'\x01' + bytes(4)))
        ident = sandbox.token(arena)
        held = sandbox.ASCEND | sandbox.RUDDER_LEFT | sandbox.AIRBRAKE | sandbox.FIRE_HELD
        sandbox.receive(endpoint, address, client, arena,
                        report(ident, flags=held, direction=(.6, 0., .8)), 1.1)
        accepted = endpoint.queue_arena_input.call_args.args[3].arguments[0]
        arena.sandbox_control(1, accepted)
        self.assertEqual(arena._active_sandbox_control(jet, arena.simulation_time).held, held)
        self.assertAlmostEqual(accepted.direction()[0], .6)
        for i, blocked in enumerate((sandbox.GOD_MODE, sandbox.FAST_RELOAD, sandbox.FLIGHT,
                                     sandbox.SALVO_HOLD, sandbox.MISSILE_VIEW), 2):
            sandbox.receive(endpoint, address, client, arena,
                            report(ident, sequence=i, flags=blocked), 1.+i*.1)
        sandbox.receive(endpoint, address, client, arena,
                        report(ident, sequence=7, op=sandbox.OP_RESTORE_HP), 1.7)
        jet.definition = SimpleNamespace(name='unrelated', flight_kind='')
        sandbox.receive(endpoint, address, client, arena,
                        report(ident, sequence=8, flags=held), 1.8)
        self.assertEqual(endpoint.queue_arena_input.call_count, 1)

    def test_regular_battle_accepts_only_salvo_input_for_double_barrel_vehicle(self):
        arena = Arena([dict(id=1, nickname='Pilot')], b'',
                      SimpleNamespace(height=lambda x, z: 0.), now=1.)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        vehicle = arena.vehicle_for(1)
        vehicle.definition = SimpleNamespace(name='R169_ST_II')
        client = SimpleNamespace(reconnect_replay=False, battle_spawned=True, sandbox_input=None,
                                 reliable_window_used=0, account_id=1)
        endpoint = Mock()
        address = ('127.0.0.1', 1234)
        sandbox.receive(endpoint, address, client, arena, report(0), 1.)
        sent = endpoint.send.call_args.args[2]
        self.assertTrue(sent.endswith(b'\1'+bytes(4)))
        token = sandbox.token(arena)
        sandbox.receive(endpoint, address, client, arena,
                        report(token, flags=sandbox.SALVO_HOLD | sandbox.GOD_MODE), 1.1)
        endpoint.queue_arena_input.assert_not_called()
        sandbox.receive(endpoint, address, client, arena,
                        report(token, flags=sandbox.SALVO_HOLD), 1.2)
        accepted = endpoint.queue_arena_input.call_args.args[3].arguments[0]
        arena.sandbox_control(1, accepted)
        self.assertEqual(arena._active_sandbox_control(vehicle, arena.simulation_time).held, sandbox.SALVO_HOLD)
        self.assertFalse(vehicle.sandbox_god_mode)
        sandbox.receive(endpoint, address, client, arena, report(token, sequence=2), 1.3)
        released = endpoint.queue_arena_input.call_args.args[3].arguments[0]
        arena.sandbox_control(1, released)
        self.assertEqual(arena._active_sandbox_control(vehicle, arena.simulation_time).held, 0)
        vehicle.definition = SimpleNamespace(name='not_a_double_barrel_tank')
        sandbox.receive(endpoint, address, client, arena,
                        report(token, sequence=3, flags=sandbox.SALVO_HOLD), 1.4)
        self.assertEqual(endpoint.queue_arena_input.call_count, 2)

    def test_owner_enables_boost_and_expires_lost_controls(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        handler = GameArenaHandler(arena, None)
        packet = report(sandbox.token(arena), flags=sandbox.BOOST)
        handler.apply(Command('sandbox', 1., 1, packet[len(sandbox.PREFIX):-1]))
        arena.step(1.02)
        self.assertTrue(arena.vehicle_for(1).sandbox_boost)
        for index in range(1, 7):
            arena.step(1.02+index/5)
        self.assertFalse(arena.vehicle_for(1).sandbox_boost)

    def test_flight_accelerates_and_banks_with_limited_response(self):
        flight = sandbox.Flight(5.)
        pose = Pose((0., 5., 0.), 0.)
        velocity, spin = sandbox.flight_velocity(flight, pose, (0.,0.,0.), (0.,0.,0.), 0.,
            9, sandbox.FLIGHT | sandbox.ASCEND, 9.81, 1/60, bounds=(-100.,-100.,100.,100.))
        self.assertGreater(flight.height, 5.)
        self.assertGreater(velocity[2], 0.)
        self.assertLess(velocity[2], .2)
        self.assertGreater(spin[1], 0.)
        self.assertLess(spin[2], 0.)

    def test_flight_brakes_at_map_edge_and_can_reverse(self):
        flight = sandbox.Flight(5.)
        pose = Pose((0., 5., 92.), 0.)
        for drive, speed in ((1, 10.), (2, 0.)):
            with self.subTest(drive=drive):
                velocity, _ = sandbox.flight_velocity(flight, pose, (0.,0.,speed), (0.,0.,0.),
                    0., drive, sandbox.FLIGHT, 9.81, 1/60, bounds=(-100.,-100.,100.,100.))
                self.assertLess(velocity[2], speed)

    def test_toggling_flight_off_releases_gravity_without_spin(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        vehicle = arena.vehicle_for(1)
        entity = vehicle.entity_id
        vehicle.pose = Pose((0., 20., 0.), 0.)
        arena.world = Mock(supports_flight=True, motion={
            entity: SimpleNamespace(grounded=False, velocity=(1., 5., 2.))})
        arena.world.GRAVITY = 9.81
        arena.world.flight_spin.return_value = (0.,0.,0.)
        arena.world.movement_bounds.return_value = (-100.,-100.,100.,100.)
        arena._sandbox_flights[entity] = sandbox.Flight(20.)
        arena._sandbox_inputs[1] = (1., sandbox.Control(
            sandbox.token(arena), 1, sandbox.OP_STATE, sandbox.FLIGHT | sandbox.ASCEND, 0, 0., 0., 0.))
        self.assertEqual(arena._sandbox_frame(3., 1/60), ({entity}, {entity}))
        self.assertEqual(arena._sandbox_flights[entity].height, 20.)
        arena.world.set_flight_velocity.reset_mock()
        arena._sandbox_inputs[1] = (3.01, sandbox.Control(
            sandbox.token(arena), 2, sandbox.OP_STATE, 0, 0, 0., 0., 0.))
        self.assertEqual(arena._sandbox_frame(3.01, 1/60), (set(), set()))
        self.assertEqual(arena._sandbox_frame(3.03, 1/60), (set(), set()))
        arena.world.set_flight_velocity.assert_called_once_with(
            entity, (1., -4., 2.), (0., 0., 0.), sandbox_landing=True)

    def test_big_boss_mode_decodes_in_both_battle_forms(self):
        from solbreaker.native_rooms import room_options
        config = decode(TITLE, 'SolbreakerBots/2/1/7/1/4/0/-1/0', 0, {})
        self.assertEqual(config.battle_mode, 'big_boss')
        self.assertEqual(packed_recipe(config, {}), 4171)
        _, _, mode, _ = room_options('[mode big_boss] [bots 1:2] [notes] Test')
        self.assertEqual(mode, 'big_boss')

    def test_big_boss_clock_defaults_to_twenty_minutes_and_respects_overrides(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        for solo in (True, False):
            for minutes, seconds in ((None, 1200), (15, 900), (0, 0)):
                with self.subTest(solo=solo, minutes=minutes):
                    accounts = [dict(id=1, nickname='One')]
                    if solo:
                        options = {'training': TrainingConfig(mode='bots', battle_mode='big_boss',
                                                              minutes=minutes)}
                    else:
                        accounts.append(dict(id=2, nickname='Two'))
                        options = {'room_mode': 'big_boss', 'room_settings': RoomBattleSettings(minutes=minutes)}
                    arena = Arena(accounts, b'', terrain, now=1., solo=solo, **options)
                    self.addCleanup(arena.close)
                    for account in accounts:
                        arena.ready(account['id'], 1.)
                    self.assertEqual(next(event.data['seconds'] for event in arena.events
                                          if event.kind == 'period'), seconds)
                    arena._fixed_step(arena.started + (seconds - 1 if seconds else 1200))
                    self.assertFalse(arena.finished_at)
                    if seconds:
                        arena._fixed_step(arena.started + seconds)
                        self.assertEqual(arena.finish_reason, 'timeout')

    def test_large_big_boss_selects_up_to_three_bosses_per_team(self):
        from solbreaker import big_boss

        vehicles = {
            entity: SimpleNamespace(entity_id=entity, team=1 if entity <= 15 else 2,
                                    account_id=entity if entity % 2 else None)
            for entity in range(1, 31)
        }
        battle = big_boss.BigBoss(vehicles, 'large-room', bosses_per_team=3)
        counts = tuple(sum(entity in battle.bosses for entity in range(first, last))
                       for first, last in ((1, 16), (16, 31)))
        self.assertEqual(counts, (3, 3))
        self.assertEqual(battle.tickets, [90, 90])
        self.assertEqual(len(battle.roles), 24)
        self.assertTrue(all(vehicles[entity].account_id is not None for entity in battle.bosses))

        uneven = {entity: SimpleNamespace(entity_id=entity, team=1 if entity <= 2 else 2,
                                          account_id=entity)
                  for entity in range(1, 31)}
        battle = big_boss.BigBoss(uneven, '2v28', bosses_per_team=3)
        self.assertEqual(sum(entity in battle.bosses for entity in (1, 2)), 2)
        self.assertEqual(sum(entity in battle.bosses for entity in range(3, 31)), 3)

        class LargeSpec:
            key, map_id = 'synthetic', 7
            capture_point, strategic_points, native_strategic_points = None, (), ()
            team_spawns = (tuple((float(slot * 12), -100.) for slot in range(29)),
                           tuple((float(slot * 12), 100.) for slot in range(29)))

            def spawn(self, team, slot):
                return self.team_spawns[team-1][slot]

            def yaw(self, team, slot):
                return 0.

        accounts = [dict(id=entity, nickname=str(entity), team=1 if entity <= 15 else 2)
                    for entity in range(1, 31)]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.), now=1., solo=False,
                      room_mode='big_boss', room_settings=RoomBattleSettings(large_teams=True),
                      map_spec=LargeSpec(), build_world=False)
        self.addCleanup(arena.close)
        self.assertEqual(tuple(sum(arena.vehicles[entity].team == team
                                   for entity in arena.big_boss.bosses)
                               for team in (1, 2)), (3, 3))
        self.assertEqual(arena.big_boss.tickets, [90, 90])

    def test_big_boss_wave_passes_through_cover_and_respects_mass_and_cooldown(self):
        from solbreaker.big_boss import BLAST_WAVE, GRAVITON, blast_impulse
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        accounts = [dict(id=i, nickname=str(i), team=team) for i, team in enumerate((1, 1, 2, 2), 1)]
        arena = Arena(accounts, b'', terrain, now=1., solo=False, room_mode='big_boss',
                      room_settings=RoomBattleSettings())
        self.addCleanup(arena.close)
        for account in accounts:
            arena.ready(account['id'], 1.)
        by_team = {team: [v for v in arena.vehicles.values() if v.team == team] for team in (1, 2)}
        boss = next(v for v in by_team[1] if v.entity_id in arena.big_boss.bosses)
        ally = next(v for v in by_team[1] if v is not boss)
        target, covered = by_team[2]
        minion = next(v for v in by_team[2] if not arena._is_boss(v))
        arena.big_boss.roles[minion.entity_id] = GRAVITON
        arena._set_boss_role_ability(minion)
        for vehicle, x in ((boss, 0.), (ally, 6.), (target, 8.), (covered, 12.)):
            vehicle.pose = Pose((x, 0., 0.), 0.)
            vehicle.definition = SimpleNamespace(mass=25000., weapon=SimpleNamespace())
        world = Mock()
        world._static_ray.side_effect = lambda _start, end: (100 if end[0] >= 10. else -1,)
        world.motion = {enemy.entity_id: SimpleNamespace(grounded=True)
                        for enemy in (target, covered)}
        arena.world = world
        world.advance_close.return_value = True
        self.assertFalse(arena._boss_blast(ally))
        old_hp = [v.health for v in (boss, ally, target, covered)]
        self.assertTrue(arena._boss_blast(boss))
        self.assertFalse(arena._boss_blast(boss))
        self.assertEqual([v.health for v in (boss, ally, target, covered)],
                         [old_hp[0], old_hp[1],
                          *(hp - int(round(enemy.max_health * .1) *
                                      arena.big_boss.damage_factor(enemy.entity_id) + .5)
                            for hp, enemy in zip(old_hp[2:], (target, covered)))])
        impacts = world.add_flight_velocity.call_args_list
        self.assertEqual([impact.args[0] for impact in impacts], [target.entity_id, covered.entity_id])
        for impact in impacts:
            self.assertGreater(impact.args[1][1], 0.)
            self.assertGreater(math.hypot(*impact.kwargs['angular_delta']), 0.)
        state = next(s for s in boss.consumables if s and s.spec is BLAST_WAVE)
        self.assertEqual(state.ready_at, 41.)
        self.assertEqual(arena.equipment_state(boss), ())
        origin, near = (0., 0., 0.), (8., 0., 0.)
        close, light_spin = blast_impulse(origin, near, 25000., 0., 'lightTank')
        medium, medium_spin = blast_impulse(origin, near, 45000., 0., 'mediumTank')
        heavy, heavy_spin = blast_impulse(origin, near, 45000., 0., 'heavyTank')
        edge, _ = blast_impulse(origin, (49., 0., 0.), 25000., 0.)
        self.assertGreater(close[0], 90.)
        self.assertGreater(heavy[0], 28.)
        self.assertEqual(heavy[1], 0.)
        self.assertIsNone(heavy_spin)
        self.assertGreater(medium[1], 10.)
        self.assertGreater(math.hypot(*light_spin), math.hypot(*medium_spin))
        self.assertGreater(close[0], heavy[0])
        self.assertLess(edge[0], heavy[0])
        self.assertIsNone(blast_impulse(origin, (50., 0., 0.), 25000., 0.))
        from solbreaker.battle import provision_effect_message
        wave_visual = provision_effect_message(boss.entity_id, BLAST_WAVE.compact_id)
        wave_event, = (event for event in arena.events if event.kind == 'boss_blast')
        self.assertEqual(wave_event.data['targets'], (target.entity_id, covered.entity_id))
        for player in arena.players.values():
            self.assertEqual(event_messages(arena, player, (wave_event,)), wave_visual)

    def test_blast_landing_recovers_a_hull_thrown_over_the_map_edge(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        config = TrainingConfig(mode='bots', battle_mode='big_boss', enemies=1)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., training=config)
        self.addCleanup(arena.close)
        hull = arena.vehicle_for(1)
        entity = hull.entity_id
        outside = Pose((52., 5., 0.), 0.)
        inside = Pose((45., 0., 0.), 0.)
        world = arena.world = Mock(assets=SimpleNamespace(bounds=(-50., -50., 50., 50.)),
                                   poses={entity: outside}, dynamic_recoveries=[],
                                   motion={entity: SimpleNamespace(grounded=False)})
        world.advance_close.return_value = True
        world.training_placement.return_value = inside
        arena.big_boss.blast_landings[entity] = hull.pose
        arena._recover_blast_landings()
        world.training_placement.assert_called_once_with(entity, 45., 0., 0., stationary=True)
        world.relocate_training_body.assert_called_once_with(entity, inside)
        self.assertEqual(world.dynamic_recoveries, [(entity, outside.position, inside.position)])
        self.assertNotIn(entity, arena.big_boss.blast_landings)

    def test_big_boss_has_three_lives_and_weighted_tickets(self):
        from solbreaker.battle import boss_lives_message, team_points_message
        from solbreaker.big_boss import BOSS_AURA_MODIFIER
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        config = TrainingConfig(mode='bots', battle_mode='big_boss', enemies=2)
        arena = Arena([dict(id=1, nickname='Pilot')], b'', terrain, now=1., training=config)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        boss = next(v for v in arena.vehicles.values() if v.team == 2 and v.entity_id in arena.big_boss.bosses)
        regular = next(v for v in arena.vehicles.values() if v.team == 2 and v is not boss)
        player = arena.vehicle_for(1)
        self.assertEqual(player.max_health, 1120)
        self.assertIn(BOSS_AURA_MODIFIER, arena.state_modifiers(boss))
        self.assertNotIn(BOSS_AURA_MODIFIER, arena.state_modifiers(regular))
        for life in (2, 1, 0):
            arena._damage_health(boss, boss.max_health, player.entity_id, 1., shell_hit=False)
            self.assertEqual(arena.big_boss.lives[boss.entity_id], life)
            self.assertNotIn(BOSS_AURA_MODIFIER, arena.state_modifiers(boss))
            self.assertEqual(boss.entity_id in arena.respawn_at, life > 0)
            if life:
                arena.respawn_at.pop(boss.entity_id)
                boss.health = boss.max_health
        arena._damage_health(regular, regular.max_health, player.entity_id, 1., shell_hit=False)
        self.assertIn(regular.entity_id, arena.respawn_at)
        self.assertEqual(arena.big_boss.tickets, [30, 14])
        data = event_messages(arena, arena.players[1], arena.events)
        self.assertIn(team_points_message(1, 30), data)
        self.assertIn(team_points_message(2, 14), data)
        self.assertNotIn(boss_lives_message(2), data)
        arena._damage_health(player, player.max_health, None, 1., shell_hit=False)
        lives_event, = (event for event in arena.events
                        if event.kind == 'boss_lives' and event.actor == player.entity_id)
        self.assertEqual(event_messages(arena, arena.players[1], (lives_event,)), b'\x13\xb2\x01')
        for _ in range(14):
            regular.health = regular.max_health
            arena._damage_health(regular, regular.max_health, player.entity_id, 1., shell_hit=False)
        arena._fixed_step(2.)
        self.assertEqual((arena.winner, arena.finish_reason), (1, 'boss_score'))

    def test_endless_big_boss_has_no_ticket_limit(self):
        from solbreaker.battle import initial_messages, spawn_message_parts, team_points_message

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='One', team=1), dict(id=2, nickname='Two', team=2)],
                      b'', terrain, now=1., solo=False, room_mode='big_boss',
                      room_settings=RoomBattleSettings(minutes=0))
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.ready(2, 1.)
        player = arena.players[1]
        attacker, boss = arena.vehicle_for(1), arena.vehicle_for(2)
        for _ in range(7):
            arena._damage_health(boss, boss.health, attacker.entity_id, 1., shell_hit=False)
            self.assertIn(boss.entity_id, arena.respawn_at)
            arena.respawn_at.pop(boss.entity_id)
            boss.health = boss.max_health
        arena._fixed_step(2.)
        self.assertFalse(arena.finished_at)
        self.assertFalse(arena.big_boss.tickets)
        self.assertFalse(any(event.kind == 'boss_score' for event in arena.events))
        self.assertNotIn(pb_int(10, 30) + pb_int(11, 30), initial_messages(arena, player))
        for team in (1, 2):
            score = team_points_message(team, 30)
            self.assertNotIn(score, spawn_message_parts(arena, player))
            self.assertNotIn(score, reconnect_message_parts(arena, player))
        arena.leave(1, now=3.)
        self.assertFalse(arena.finished_at)
        arena.leave(2, now=4.)
        self.assertEqual(arena.finished_at, 4.)

    def test_big_boss_cards_and_performance_match_the_active_role(self):
        from solbreaker import big_boss
        from solbreaker.battle import initial_messages
        from solbreaker.big_boss import BLAST_WAVE, BOSS_BOOST, MEGASHOT
        from solbreaker.vehicle_data import Shell

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        accounts = [dict(id=i, nickname=str(i), team=team, ammo=1)
                    for i, team in enumerate((1, 1, 2), 1)]
        shell = Shell(1, 76., 200., (100., 80.), None, None, 500., 0., 500.)
        arena = Arena(accounts, b'', terrain, now=1., solo=False, room_mode='big_boss', shell=shell)
        self.addCleanup(arena.close)
        cards = b'\x03' + struct.pack('<IBIBIB', BOSS_BOOST, 0, BLAST_WAVE.compact_id, 0,
                                      MEGASHOT.compact_id, 0)
        for account in accounts:
            arena.ready(account['id'], 1.)
        for player in arena.players.values():
            vehicle = arena.vehicles[player.vehicle_id]
            boss = vehicle.entity_id in arena.big_boss.bosses
            self.assertEqual(cards in initial_messages(arena, player), boss)
            arena._consumables(vehicle, 1.)
            mobility = 1.3 if boss else arena.big_boss.mobility(vehicle.entity_id)
            self.assertEqual(arena._drive_speed_factor(vehicle), mobility)
            self.assertEqual(vehicle.engine_factor, mobility)
            arena._fire_vehicle(vehicle, 1.)
            catalyst = arena.big_boss.roles.get(vehicle.entity_id) == big_boss.CATALYST
            self.assertAlmostEqual(vehicle.reload_at - 1., 3. if boss else 5.7 if catalyst else 6.)
            self.assertAlmostEqual(arena.projectiles[arena.next_shot].shell.damage,
                                   280. if boss else 230. if catalyst else 200.)
        self.assertEqual(shell.damage, 200.)

    def test_training_boss_picker_allows_duplicate_roles_and_changes_on_respawn(self):
        from solbreaker import big_boss

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        accounts = [dict(id=i, nickname=str(i), team=1 if i <= 7 else 2) for i in range(1, 15)]
        arena = Arena(accounts, b'', terrain, now=1., solo=False, room_mode='big_boss',
                      room_settings=RoomBattleSettings(), prebattle_seconds=10.)
        self.addCleanup(arena.close)
        token = sandbox.token(arena)
        for account in accounts:
            arena.ready(account['id'], 1.)
        for account in accounts:
            arena.sandbox_control(account['id'], sandbox.Control(token, 1, sandbox.OP_BOSS_PICK_ROLE, 0, 1, 0, 0, 0))
        self.assertEqual(arena.big_boss.bosses, set(arena.vehicles))
        self.assertEqual(sum(e.kind == 'boss_picker' and e.data['state'] == 2
                             for e in arena.events), len(accounts))
        arena._start_if_ready(2.)
        self.assertEqual(sum(e.kind == 'boss_picker' and e.data['state'] == 2
                             for e in arena.events), len(accounts))
        arena._start_if_ready(11.)
        player = arena.players[1]
        tank = arena.vehicle_for(1)
        arena.sandbox_control(1, sandbox.Control(token, 2, sandbox.OP_BOSS_PICK_ROLE, 0, 2, 0, 0, 0))
        self.assertEqual(arena.big_boss.selected[tank.entity_id], big_boss.BOSS)

        before = tuple(arena.big_boss.tickets)
        arena.world = Mock()
        try:
            arena.sandbox_control(1, sandbox.Control(token, 3, sandbox.OP_BOSS_RESPAWN, 0, 0, 0, 0, 0))
        finally:
            arena.world = None
        self.assertFalse(tank.alive)
        self.assertEqual(tuple(arena.big_boss.tickets), before)
        self.assertEqual(arena.big_boss.lives[tank.entity_id], big_boss.LIVES)
        # Role index two plus the fifth explicit level block.
        packet = report(token, 4, 0, 27, op=sandbox.OP_BOSS_PICK_ROLE)
        arena.sandbox_control(1, sandbox.Control.decode(packet[len(sandbox.PREFIX):-1]))
        self.assertEqual(arena.boss_pending_roles, {player.vehicle_id: (big_boss.GRAVITON, 4)})
        arena._pin_boss_role(tank, *arena.boss_pending_roles.pop(player.vehicle_id))
        arena.big_boss.assign_role(player.vehicle_id)
        self.assertEqual(arena.big_boss.roles[player.vehicle_id], big_boss.GRAVITON)
        self.assertNotIn(player.vehicle_id, arena.big_boss.bosses)
        self.assertEqual(arena.big_boss.levels[player.vehicle_id], 4)
        self.assertEqual(tank.consumables[-1].spec, big_boss.ROLE_ACTIVE[big_boss.GRAVITON][4])
        self.assertEqual(sandbox.decode_boss_pick(big_boss.SUPPLIER_PICK + 5), (big_boss.SUPPLIER, 4))
        for invalid in (0, 6, 37):
            with self.assertRaises(ValueError):
                sandbox.decode_boss_pick(invalid)

    def test_megashot_charges_once_per_physical_round_and_bypasses_armor(self):
        from solbreaker.armor import ArmorHit, resolve_shell
        from solbreaker.big_boss import MEGASHOT, MEGASHOT_EFFECT
        from solbreaker.consumables import READY
        from solbreaker.vehicle_data import Shell

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        shell = Shell(1, 76., 200., (100., 80.), 0., math.radians(70), 500., 9.81, 500.,
                      damage_factors=(1., 1.))
        arena = Arena([dict(id=1, nickname='Boss', ammo=10), dict(id=2, nickname='Enemy')],
                      b'', terrain, now=1., solo=False, room_mode='big_boss', shell=shell)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.ready(2, 1.)
        boss = arena.vehicle_for(1)
        charge = next(s for s in boss.consumables if s and s.spec is MEGASHOT)
        self.assertEqual(charge.state_at(1.).remaining, 30)
        self.assertEqual(charge.state_at(31.).state, READY)
        self.assertFalse(arena.use_consumable(1, MEGASHOT.ident, now=1.))

        arena._fire_vehicle(boss, 30.)
        self.assertFalse(arena.projectiles[arena.next_shot].shell.railgun)
        boss.reload_at = 0.
        arena._fire_vehicle(boss, 31.)
        charged = arena.projectiles[arena.next_shot].shell
        self.assertTrue(charged.railgun)
        self.assertEqual((charged.damage, charged.speed, charged.gravity), (364., 1000., 0.))
        shot = next(event for event in reversed(arena.events) if event.kind == 'shot')
        self.assertEqual(shot.data['effect_index'], MEGASHOT_EFFECT)
        self.assertEqual(charge.ready_at, 71.)
        boss.reload_at = 0.
        arena._fire_vehicle(boss, 32.)
        self.assertFalse(arena.projectiles[arena.next_shot].shell.railgun)

        plate = ArmorHit(10., (0., 0., 10.), (0., 0., -1.), 'hull', 0, 1000., 1.)
        self.assertEqual(resolve_shell([plate], (0., 0., 1.), shell).outcome, 'not_penetrated')
        self.assertEqual(resolve_shell([plate], (0., 0., 1.), charged).damage, 364)

    def test_bomber_cover_death_blast_and_role_level_reset(self):
        from solbreaker import big_boss
        from solbreaker.consumables import READY
        terrain = SimpleNamespace(height=lambda x,z: 0.)
        accounts = [dict(id=i, nickname=str(i), team=team)
                    for i, team in enumerate((1, 1, 2, 2), 1)]
        arena = Arena(accounts, b'', terrain, now=1., solo=False, room_mode='big_boss')
        self.addCleanup(arena.close)
        for account in accounts:
            arena.ready(account['id'], 1.)
        bomber = next(v for v in arena.vehicles.values() if v.team == 1 and not arena._is_boss(v))
        enemy, covered = (v for v in arena.vehicles.values() if v.team == 2)
        for v, x in ((bomber, 0.), (enemy, 6.), (covered, 12.)):
            v.pose = Pose((x, 0., 0.), 0.)
        for v in (enemy, covered):
            v.health = v.max_health = 3000
            if not arena._is_boss(v):
                arena.big_boss.roles[v.entity_id] = big_boss.BOMBER
                arena._set_boss_role_ability(v)
        arena.big_boss.roles[bomber.entity_id] = big_boss.BOMBER
        arena._set_boss_role_ability(bomber)
        world = arena.world = Mock()
        world.advance_close.return_value = True
        world.static_segment.side_effect = lambda _start, end: (99 if end[0] > 10 else None, 1., end)
        state = bomber.consumables[-1]
        stale_graviton_id = big_boss.ROLE_ACTIVE[big_boss.GRAVITON][0].ident
        self.assertTrue(arena.use_consumable(bomber.account_id, stale_graviton_id, bytes(36), now=1.))
        self.assertEqual(enemy.health, 3000 - round(bomber.health * .20))
        self.assertEqual(covered.health, 3000)
        world.add_flight_velocity.assert_not_called()
        self.assertEqual(arena.equipment_state(bomber), ())
        ability_events = (event for event in arena.events
                          if event.kind in ('bomber_blast', 'consumable_state'))
        self.assertTrue(event_messages(arena, arena.players[bomber.account_id], ability_events))

        arena._damage_health(enemy, bomber.max_health, bomber.entity_id, 1., shell_hit=False)
        self.assertEqual(arena.big_boss.levels[bomber.entity_id], 1)
        self.assertIsNot(bomber.consumables[-1], state)
        self.assertEqual(bomber.consumables[-1].state_at(1.).state, READY)
        hp = enemy.health
        arena._damage_health(bomber, bomber.health, enemy.entity_id, 1., shell_hit=False)
        self.assertEqual(enemy.health, hp - round(bomber.max_health * .30))
        self.assertEqual(covered.health, 3000)
        blasts = sum(event.kind == 'bomber_blast' for event in arena.events)
        bomber.health = bomber.max_health
        arena._damage_health(bomber, bomber.health, enemy.entity_id, 2., shell_hit=False)
        self.assertEqual(sum(event.kind == 'bomber_blast' for event in arena.events), blasts)

    def test_gravitrap_stacks_without_pulling_allies_and_caps_speed(self):
        from solbreaker import big_boss
        state = big_boss.BigBoss({}, 'test')
        trap = big_boss.GravityTrap(1, 200, 1, (10., 0., 0.), 4, 7.)
        state.traps.append(trap)
        self.assertIsNone(state.pull(1, (0., 0., 0.), 25000.))
        self.assertIsNone(state.pull(2, (-70., 0., 0.), 25000.))
        self.assertEqual(state.pull(2, (-69., 0., 0.), 25000.), (1., 0.))
        self.assertEqual(state.pull(2, (0., 0., 0.), 25000.), (10., 0.))
        delayed = big_boss.GravityTrap(2, 200, 1, (10., 0., 0.), 4, 10., activates_at=4.5)
        self.assertIsNone(big_boss.gravity_pull((delayed,), 2, (0., 0., 0.), 25000., now=3.0))
        self.assertIsNone(big_boss.gravity_pull((delayed,), 2, (0., 0., 0.), 25000., now=4.49))
        self.assertEqual(big_boss.gravity_pull((delayed,), 2, (0., 0., 0.), 25000., now=4.5), (10., 0.))
        state.traps.extend([trap] * 3)
        self.assertEqual(state.pull(2, (0., 0., 0.), 25000.), (big_boss.TRAP_MAX_SPEED, 0.))

    def test_regenerator_zone_and_healing_shot_clear_poison_and_grant_shield(self):
        from solbreaker import big_boss
        from solbreaker.vehicle_data import Shell

        accounts = [dict(id=i, nickname=str(i), team=team)
                    for i, team in enumerate((1, 1, 2, 2), 1)]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.),
                      now=1., solo=False, room_mode='big_boss')
        self.addCleanup(arena.close)
        boss = arena.big_boss
        healer = next(v for v in arena.vehicles.values() if v.team == 1 and not arena._is_boss(v))
        ally = next(v for v in arena.vehicles.values() if v.team == 1 and v is not healer)
        enemy = next(v for v in arena.vehicles.values() if v.team == 2)
        for v in (healer, ally, enemy):
            v.pose = Pose((0., 0., 0.), 0.)
            v.health, v.max_health = 500, 1000
        boss.roles[healer.entity_id] = big_boss.REGENERATOR
        arena._set_boss_role_ability(healer)
        arena.world = Mock()
        arena.world.advance_close.return_value = True
        self.assertTrue(arena._activate_boss_role_ability(healer, healer.consumables[-2], 1.))
        self.assertIn(big_boss.HEAL_AURA_MODIFIERS[0], arena.state_modifiers(healer))
        arena._boss_poison(enemy, ally, 0, 2.)
        arena._advance_boss_roles(4.)
        self.assertEqual((healer.health, ally.health, enemy.health), (520, 540, 480))
        healed, = (e for e in arena.events if e.kind == 'health' and e.target == ally.entity_id)
        payload = b'TFS1HEAL' + struct.pack('<I', 40)
        self.assertIn(payload, event_messages(arena, arena.players[healer.account_id], (healed,)))
        self.assertIn(payload, event_messages(arena, arena.players[ally.account_id], (healed,)))
        self.assertNotIn(payload, event_messages(arena, arena.players[enemy.account_id], (healed,)))
        from solbreaker.battle import health_changed
        marker = health_changed(ally.entity_id, 540, healer.entity_id, healing_marker=True)
        self.assertIn(marker, event_messages(arena, arena.players[healer.account_id], (healed,)))
        self.assertNotIn(marker, event_messages(arena, arena.players[ally.account_id], (healed,)))
        self.assertNotIn(marker, event_messages(arena, arena.players[enemy.account_id], (healed,)))
        self.assertNotIn(ally.entity_id, boss.poison)
        arena._boss_poison(enemy, ally, 0, 5.)
        shell = Shell(1, 76., 200., (100., 80.), None, None, 500., 0., 500., healing_level=0)
        arena._boss_healing_shot(healer, ally, shell, 5.)
        self.assertGreater(ally.health, 540)
        self.assertNotIn(ally.entity_id, boss.poison)
        self.assertTrue(arena._consume_boss_shield(ally, 6.))
        self.assertFalse(arena._consume_boss_shield(ally, 6.))
        arena._advance_boss_roles(7.)
        self.assertNotIn(big_boss.HEAL_AURA_MODIFIERS[0], arena.state_modifiers(healer))

    def test_supplier_uses_the_native_role_slot_and_restores_its_level(self):
        from solbreaker import big_boss
        from solbreaker.base import BaseEndpoint
        from solbreaker.server import LocalServer
        from solbreaker.battle import consumable_message, initial_messages
        from solbreaker.consumables import ACTIVE, READY

        arena = Arena([dict(id=1, team=1, nickname='Ally'), dict(id=2, team=2, nickname='Enemy')],
                      b'', SimpleNamespace(height=lambda x, z: 0.), now=1., solo=False, room_mode='big_boss')
        self.addCleanup(arena.close)
        player, enemy = arena.players[1], arena.players[2]
        source = arena.vehicle_for(1)
        previous = arena._pin_boss_role(source, big_boss.SUPPLIER, 2)
        arena._emit_boss_role(source.entity_id, previous)
        for account in arena.players:
            arena.ready(account, 1.)
        marker = sandbox.ability_slot_message(arena, 4, 3, 0)
        ready = consumable_message(big_boss.SUPPLY_HUD_ID, READY)
        events = arena.drain_events()
        own = event_messages(arena, player, events)
        self.assertIn(marker, own)
        self.assertIn(ready, own)
        self.assertNotIn(marker, event_messages(arena, enemy, events))
        self.assertIn(struct.pack('<IB', big_boss.SUPPLY_HUD_ID, 0), initial_messages(arena, player))
        reconnect = b''.join(reconnect_message_parts(arena, player))
        self.assertIn(marker, reconnect)
        self.assertIn(ready, reconnect)
        arena.started = 1.
        arena.world = Mock()
        arena.step = Mock()
        self.assertTrue(arena.use_consumable(1, big_boss.SUPPLY_HUD_ID >> 8, now=1.))
        events = arena.drain_events()
        active = consumable_message(big_boss.SUPPLY_HUD_ID, ACTIVE, 12, 12)
        self.assertIn(active, event_messages(arena, player, events))
        self.assertFalse(arena.use_consumable(1, big_boss.SUPPLY_HUD_ID >> 8, now=1.1))
        previous = arena._pin_boss_role(source, big_boss.SUPPLIER, 3)
        arena._emit_boss_role(source.entity_id, previous)
        role_event, = (event for event in arena.drain_events() if event.kind == 'boss_role')
        server = LocalServer.__new__(LocalServer)
        server.counters = Counter()
        with self.assertLogs('solbreaker', 'INFO') as log:
            BaseEndpoint.log_arena_events(SimpleNamespace(server=server), arena, (role_event,))
        logged = json.loads(log.records[0].getMessage())
        self.assertEqual(logged['event'], 'training_boss_role')
        self.assertEqual(logged['level'], 3)
        self.assertEqual(logged['supply'], {'state': ACTIVE, 'remaining': 12, 'total': 12})
        self.assertIn(active, event_messages(arena, player, (role_event,)))
        arena.world = None
        previous = arena._pin_boss_role(source, big_boss.CATALYST, 0)
        arena._emit_boss_role(source.entity_id, previous)
        own = event_messages(arena, player, arena.drain_events())
        self.assertIn(sandbox.ability_slot_message(arena, 4, 0, 0), own)
        self.assertIn(consumable_message(big_boss.SUPPLY_HUD_ID, 255), own)

    def test_white_supplier_markers_only_include_other_live_allies(self):
        from solbreaker import big_boss
        from solbreaker.battle import motion_messages, vehicle_wire_id

        accounts = [dict(id=i, team=team, nickname=str(i))
                    for i, team in ((1, 1), (2, 1), (3, 1), (4, 2))]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.),
                      now=1., solo=False, room_mode='big_boss')
        self.addCleanup(arena.close)
        for i in range(1, 5):
            vehicle = arena.vehicle_for(i)
            arena._pin_boss_role(vehicle, big_boss.SUPPLIER, 0)
            vehicle.pose = Pose((float(i), 0., float(i)), 0.)
        arena.vehicle_for(3).health = 0
        packet = motion_messages(arena, arena.players[1], world_messages=b'')
        self.assertEqual(packet.count(b'TFS1SRID'), 1)
        entity = vehicle_wire_id(arena, arena.vehicle_for(2).entity_id)
        self.assertIn(sandbox.supplier_team_markers(arena, [entity]), packet)

    def test_supplier_refills_reserve_and_only_strongest_nearby_aura_affects_reload(self):
        from solbreaker import big_boss

        accounts = [dict(id=i, nickname=str(i), team=team, ammo=10)
                    for i, team in enumerate((1, 1, 1, 2), 1)]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.),
                      now=1., solo=False, room_mode='big_boss')
        self.addCleanup(arena.close)
        arena.world = Mock()
        source, strong, ally, enemy = (arena.vehicle_for(i) for i in range(1, 5))
        for v in (source, strong, ally, enemy):
            v.pose = Pose((0., 0., 0.), 0.)
            v.ammo_by_shell[v.shell_id] = v.ammo = 2
            v.clip = 0
        arena._pin_boss_role(source, big_boss.SUPPLIER, 0)
        arena._pin_boss_role(strong, big_boss.SUPPLIER, 4)
        viewer = arena.players[enemy.account_id]
        source.mad_unspotted = True
        for vehicle, reserve in ((source, (10, 2)), (ally, (10, 2, 1)), (enemy, (10, 2, 1))):
            shells = (vehicle.shell_id, 101, 102)[:len(reserve)]
            vehicle.starting_ammo = tuple(zip(shells, reserve))
            for shell, count in zip(shells[1:], (0, 1)):
                vehicle.ammo_by_shell[shell] = count
        ally.pose = Pose((50., 0., 0.), 0.)
        self.assertTrue(arena._activate_boss_role_ability(source, source.consumables[-1], 1.))
        self.assertEqual((source.ammo, ally.ammo, enemy.ammo), (3, 3, 2))
        self.assertEqual([source.ammo_by_shell[shell] for shell, _ in source.starting_ammo], [3, 1])
        self.assertEqual([ally.ammo_by_shell[shell] for shell, _ in ally.starting_ammo], [3, 1, 1])
        self.assertEqual([enemy.ammo_by_shell[shell] for shell, _ in enemy.starting_ammo], [2, 0, 1])
        self.assertEqual(ally.clip, 0)
        self.assertGreater(ally.reload_at, 1.)
        self.assertIn(source.entity_id, arena.big_boss.supply_auras)
        self.assertIn(big_boss.SUPPLY_AURA_MODIFIER, arena.state_modifiers(source))
        self.assertFalse(set(arena.state_modifiers(source)) & set(big_boss.HEAL_AURA_MODIFIERS))
        bonus = sandbox.supply_bonus_message(arena, 0)
        events = arena.drain_events()
        pulse = sandbox.supply_pulse_message(arena, ally.entity_id, ally.pose.position)
        show = state_modifiers_message(source.entity_id, (big_boss.SUPPLY_AURA_MODIFIER,))
        hide = state_modifiers_message(source.entity_id, ())
        ally_messages = event_messages(arena, arena.players[ally.account_id], events)
        enemy_messages = event_messages(arena, viewer, events)
        self.assertIn(show, ally_messages)
        self.assertIn(bonus, ally_messages)
        self.assertIn(pulse, ally_messages)
        self.assertNotIn(pulse, enemy_messages)
        self.assertNotIn(show, enemy_messages)
        self.assertNotIn(bonus, enemy_messages)
        arena._set_mad_spotted(source, True, 1.1)
        self.assertIn(show, event_messages(arena, viewer, arena.drain_events()))
        arena._set_mad_spotted(source, False, 1.2)
        self.assertIn(hide, event_messages(arena, viewer, arena.drain_events()))
        baseline = ally.reload_speed_factor * .85
        ally.pose = Pose((50.01, 0., 0.), 0.)
        arena._advance_supply_auras(1.3)
        self.assertAlmostEqual(ally.reload_speed_factor, baseline)
        ally.pose = Pose((0., 0., 0.), 0.)
        self.assertTrue(arena._activate_boss_role_ability(strong, strong.consumables[-1], 2.))
        self.assertAlmostEqual(ally.reload_speed_factor, baseline / .65)
        strong.pose = Pose((75., 0., 0.), 0.)
        arena._advance_supply_auras(3.)
        self.assertEqual(ally.ammo, 4)
        arena._advance_supply_auras(4.)
        arena._advance_supply_auras(4.1)
        self.assertEqual([ally.ammo_by_shell[shell] for shell, _ in ally.starting_ammo], [5, 2, 1])
        self.assertAlmostEqual(ally.reload_speed_factor, baseline / .85)
        arena._advance_supply_auras(13.)
        self.assertAlmostEqual(ally.reload_speed_factor, baseline)
        self.assertNotIn(source.entity_id, arena.big_boss.supply_auras)
        self.assertIn(hide, event_messages(arena, arena.players[ally.account_id], arena.drain_events()))
        arena.big_boss.levels[source.entity_id] = 1
        arena._set_boss_role_ability(source)
        self.assertEqual(source.consumables[-1].ready_at, 41.)

    def test_catalyst_active_extra_and_role_progress_wire(self):
        from solbreaker import big_boss

        accounts = [dict(id=i, nickname=str(i), team=team)
                    for i, team in enumerate((1, 1, 2, 2), 1)]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.),
                      now=1., solo=False, room_mode='big_boss')
        self.addCleanup(arena.close)
        catalyst = next(v for v in arena.vehicles.values() if v.team == 1 and not arena._is_boss(v))
        enemy = next(v for v in arena.vehicles.values() if v.team == 2)
        arena.big_boss.roles[catalyst.entity_id] = big_boss.CATALYST
        arena._set_boss_role_ability(catalyst)
        arena.world = Mock()
        arena.world.advance_close.return_value = True
        active = catalyst.consumables[-1]
        self.assertTrue(arena._activate_boss_role_ability(catalyst, active, 1.))
        self.assertEqual(arena.state_modifiers(catalyst), (123,))

        damage = catalyst.max_health // 2
        enemy.health = damage + 1
        arena._damage_health(enemy, damage, catalyst.entity_id, 2., shell_hit=False)
        progress, = (event for event in arena.events if event.kind == 'boss_role_progress')
        expected = (pb_int(1, catalyst.entity_id) + pb_int(2, 0x14)
                    + pb_int(3, damage) + pb_int(4, catalyst.max_health))
        self.assertEqual(event_messages(arena, arena.players[catalyst.account_id], (progress,)),
                         arena_update(24, pb_blob(21, expected)))
        arena._consumables(catalyst, active.active_until)
        self.assertEqual(arena.state_modifiers(catalyst), ())
        self.assertTrue(any(event.kind == 'state_modifiers' and event.actor == catalyst.entity_id
                            and event.data['modifiers'] == () for event in arena.events))

    def test_catalyst_poison_refreshes_per_source_and_stacks_across_sources(self):
        from solbreaker import big_boss

        accounts = [dict(id=i, nickname=str(i), team=team)
                    for i, team in enumerate((1, 1, 2), 1)]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.),
                      now=1., solo=False, room_mode='big_boss')
        self.addCleanup(arena.close)
        one, two, target = [arena.vehicle_for(i) for i in (1, 2, 3)]
        target.health = target.max_health = 1000
        arena._boss_poison(one, target, 0, 1.)
        arena._boss_poison(one, target, 4, 2.)
        arena._boss_poison(two, target, 4, 2.)
        self.assertEqual(len(arena.big_boss.vehicle_effects(target.entity_id)), 1)
        for now in range(3, 9):
            arena._advance_boss_roles(float(now))
        self.assertEqual(target.health, 550)
        self.assertFalse(arena.big_boss.vehicle_effects(target.entity_id))

    def test_protocol_v2_round_trip_all_ops(self):
        cases = (
            sandbox.Control(10, 1, sandbox.OP_STATE, sandbox.BOOST | sandbox.FLIGHT, 0, 0., 0., 0.),
            sandbox.Control(10, 2, sandbox.OP_STATE, sandbox.MISSILE_VIEW, 7, 1., 0., 0.),
            sandbox.Control(10, 3, sandbox.OP_SPAWN_TARGET, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 4, sandbox.OP_GRAVITY_JUMP, sandbox.BOOST, 0, 0., 0., 0.),
            sandbox.Control(10, 5, sandbox.OP_TELEPORT, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 6, sandbox.OP_NEXT_TARGET, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 7, sandbox.OP_TOGGLE_TARGET_FIRE, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 8, sandbox.OP_CLEAR_TARGETS, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 9, sandbox.OP_RESTORE_HP, sandbox.GOD_MODE, 0, 0., 0., 0.),
            sandbox.Control(10, 10, sandbox.OP_BOSS_PICK_ROLE, 0, 1, 0., 0., 0.),
            sandbox.Control(10, 11, sandbox.OP_BOSS_RESPAWN, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 12, sandbox.OP_CHANGE_TANK, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 13, sandbox.OP_TIME_STOP, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 14, sandbox.OP_REMOVE_TARGET, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 15, sandbox.OP_PICK_TARGET, 0, 42, 0., 0., 0.),
            sandbox.Control(10, 16, sandbox.OP_USE_ABILITY, 0, 1, 0., 0., 0.),
            sandbox.Control(10, 17, sandbox.OP_ITEM_TRIGGER, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 18, sandbox.OP_TARGET_AI, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 19, sandbox.OP_TOGGLE_MAP_BORDER, 0, 0, 0., 0., 0.),
            sandbox.Control(10, 20, sandbox.OP_TANK_STATS, 0, (1 << 8) | 50, 0., 0., 0.),
            sandbox.Control(10, 21, sandbox.OP_PRACTICE_MENU, 0, sandbox.MENU_HEAL, 0., 0., 0.),
            sandbox.Control(10, 22, sandbox.OP_AUTOCANNON, 0, 1, 0., 0., 0.),
        )
        covered_ops = set()
        for expected in cases:
            decoded = sandbox.Control.decode(expected.encode())
            self.assertEqual(decoded, expected)
            covered_ops.add(expected.op)
        self.assertEqual(covered_ops, set(sandbox.OP_ALL))
        # Legacy v1 prefix is explicitly rejected by receive().
        self.assertFalse(sandbox.receive(Mock(), ('127.0.0.1', 1), Mock(), None, b'TFS-LAB-S' + bytes(29), 1.))

    def test_protocol_v2_target_ai_off_does_not_fire_equipped_sense_item(self):
        from solbreaker.sense_leakage import match as sense_match
        accounts = [dict(id=1, nickname='Pilot', team=1)]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.),
                      now=1., solo=False, room_mode=sense_match.MODE, sandbox_enabled=True)
        self.addCleanup(arena.close)
        arena.started = True
        arena.players[1].attached = arena.players[1].loaded = True
        arena.world = Mock()
        vehicle = arena.vehicle_for(1)
        with (patch.object(arena.sense_equipment, 'equipped', return_value=object()),
              patch.object(arena.sense_equipment, 'fire') as fire_item,
              patch.object(arena, '_set_enemy_ai') as set_ai,
              patch.object(arena, 'scenario_editor_allowed', return_value=True)):
            ctrl = sandbox.Control.decode(sandbox.Control(
                sandbox.token(arena), 1, sandbox.OP_TARGET_AI, 0, 0, 0., 0., 0.).encode())
            arena.sandbox_control(1, ctrl)
            set_ai.assert_called_once_with(vehicle, 0)
            fire_item.assert_not_called()
