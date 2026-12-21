"""11.22 combined mode. All fixtures are synthetic."""
from dataclasses import replace
import math
import random
import struct
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from unittest import TestCase
from unittest.mock import Mock, patch

from solbreaker import battle, gravity, results, sandbox, uprising as up
from solbreaker.arena import Arena, TrainingBot
from solbreaker.arena_commands import apply_at_tick, decode_input, decode_uprising_target
from solbreaker.ballistics import body_states
from solbreaker.battle_settings import TITLE, decode, packed_recipe
from solbreaker.collision import CollisionWorld, Motion, Pose
from solbreaker.consumables import (ACTIVE, COOLDOWN, READY, ConsumableSpec, ConsumableState,
                                   GRAVITY_JUMP_SPEC, derive_consumable)
from solbreaker.native_rooms import room_options
from solbreaker.profile import game_mode_descriptions
from solbreaker.training_config import BATTLE_MODES, TrainingConfig
from solbreaker.vehicle_data import Shell, Weapon


def definition(tier=8, mass=25000.):
    return SimpleNamespace(tier=tier, mass=mass, aiming=None, weapon=SimpleNamespace(
        shells=(), ammunition=(), ammo=40, clip=1, reload=6.))


def ability(arena, slot=1):
    return sandbox.Control(sandbox.token(arena), 1, sandbox.OP_USE_ABILITY, 0, slot, 0., 0., 0.)


class GravityPhysicsTests(TestCase):
    def test_thruster_cooldown_and_launch_apex(self):
        self.assertEqual((gravity.GRAVITY, gravity.PITCH_ACCELERATION), (3.53, 5.))
        self.assertEqual(GRAVITY_JUMP_SPEC.cooldown, 25.)
        _, lift, forward = gravity.jump_velocity(0., 0., 25000., low_gravity=True)
        self.assertAlmostEqual(lift ** 2 / (2 * 3.53), (2.25 * 5.8) ** 2 / 5.)
        self.assertEqual(forward, 11.25)
        self.assertLess(gravity.jump_velocity(0., 0., 45000., low_gravity=True)[1], lift)
        self.assertAlmostEqual(gravity.jump_velocity(0., 0., 25000., low_gravity=False)[1], 13.05)

    def test_normal_and_arcade_shell_speeds_do_not_compound(self):
        base = Shell(10, 120., 400., (250., 240.), None, None, 1000., 9.81, 720.)
        tank = SimpleNamespace(definition=None)
        for enabled, expected in ((True, 800.), (False, 1000.)):
            arena = SimpleNamespace(shell=base, gravity_mode=enabled)
            for _ in range(2):
                projectile = Arena.shell_for(arena, tank)
                self.assertEqual(projectile.speed, expected)
                self.assertAlmostEqual(projectile.gravity, 6.2784 if enabled else 9.81)
        self.assertEqual(base.speed, 1000.)
        guided = replace(base, missile=SimpleNamespace(max_speed=1000.))
        self.assertIs(gravity.projectile(guided), guided)

    def test_airborne_impulses_follow_direction_caliber_speed_and_mass(self):
        world = Mock(motion={1: Motion(grounded=False)})
        tank = SimpleNamespace(entity_id=1, definition=definition(mass=40000.), pose=Pose((0., 10., 0.), 0.))
        shell = SimpleNamespace(caliber=120., speed=800., missile=None)
        for recoil, k in ((True, -.016), (False, .053)):
            Arena._gravity_shell_impulse(SimpleNamespace(world=world), tank, shell, (0., -3., 4.), recoil=recoil)
            dv = world.add_airborne_velocity.call_args.args[1]
            self.assertAlmostEqual(dv[1], -.6 * k * 120**2 * 800 / 40000)
            self.assertAlmostEqual(dv[2], .8 * k * 120**2 * 800 / 40000)
            for caliber, speed, mass, ratio in ((60., 800., 40000., .25), (120., 1000., 40000., 1.25),
                                                (120., 800., 20000., 2.)):
                self.assertAlmostEqual(gravity.impulse_speed(caliber, speed, mass, recoil=recoil),
                                       math.hypot(*dv) * ratio)
        world.add_flight_velocity.assert_not_called()


class GravitizingTests(TestCase):
    def battle(self, solo=False, **settings):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        players = [dict(id=1, nickname='One')]
        if solo:
            options = dict(training=TrainingConfig(mode='bots', battle_mode=up.GRAVITIZING, **settings))
        else:
            players.append(dict(id=2, nickname='Two'))
            options = dict(room_mode=up.GRAVITIZING)
        arena = Arena(players, b'', terrain, now=1., solo=solo, result_id='a' * 32, **options)
        self.addCleanup(arena.close)
        for player in arena.players.values():
            arena.ready(player.account_id, 1.)
        return arena

    def test_mode_picker_and_hangar(self):
        config = decode(TITLE, 'SolbreakerBots/2/6/7/1/7/0/-1/0', 0, {})
        self.assertEqual(config, TrainingConfig(mode='bots', allies=6, enemies=7,
                                                difficulty='normal', battle_mode='gravitizing'))
        self.assertEqual(BATTLE_MODES.index(up.GRAVITIZING), 7)
        self.assertEqual(packed_recipe(config, {}) // 1000, 7)
        self.assertEqual(room_options('[mode gravitizing] [bots 6:7] Test')[:3],
                         ('Test', (6, 7), 'gravitizing'))
        self.assertEqual(game_mode_descriptions(False, 'gravitizing')[7]['arcadeAbilities'], 'gravitizing')
        self.assertEqual(game_mode_descriptions(True, 'gravitizing')[1]['arcadeAbilities'], 'gravitizing')
        self.assertEqual(self.battle(solo=True, minutes=3).battle_seconds, 180)

    def test_engine_card_matches_combined_mode_modifiers(self):
        from solbreaker import client_ui as ui, dvpl

        sample = b'<root><boost><id>119</id><description>stock</description><display_params>' \
                 b'<engine__power>110</engine__power></display_params></boost></root>'
        with TemporaryDirectory() as temp:
            path = Path(temp)/'test.xml.dvpl'
            path.write_bytes(dvpl.encode(sample))
            result = ui.patched_resource(path, ui.GRAVITIZING_PROVISIONS)
            path.write_bytes(result)
            self.assertEqual(ui.patched_resource(path, ui.GRAVITIZING_PROVISIONS), result)
            engine = ElementTree.fromstring(dvpl.decode(result)).find('boost')
            self.assertEqual(engine.findtext('display_params/engine__power'), '20')
            key = engine.findtext('description')
            self.assertIn('+5 km/h', ui._local_labels(ui.STRINGS_EN)[key])
            self.assertIn('+5 км/ч', ui._local_labels(ui.STRINGS_RU)[key])

    def test_avatar_and_mode_data(self):
        arena = self.battle()
        self.assertEqual(arena.battle_seconds, 540)
        self.assertTrue(arena.gravity_mode)
        self.assertTrue(arena.uprising.gravitizing)
        self.assertFalse(arena.time_stop_enabled)
        p = arena.players[1]
        avatar = battle.create_avatar({'nickname': p.nickname}, p.avatar_id, arena.unique_id,
                                      arena.client_map_id, game_mode=42)
        self.assertTrue(avatar.endswith(b'\x00\x2a'))
        mode = (battle.pb_int(4, 2) + battle.pb_blob(5, b'gravitizing') + battle.pb_blob(7, b'hellgames')
                + battle.pb_blob(8, b'gravitizing') + battle.pb_int(9, 1) + battle.pb_int(10, 300)
                + battle.pb_int(11, 1000) + battle.pb_int(12, 1))
        for left in (2, 1, 0):
            cell = battle.create_avatar_cell(arena.space_id, p.team, left)
            self.assertEqual(battle.initial_messages(arena, p),
                             avatar + cell + battle.arena_update(18, battle.pb_blob(17, mode)))
            arena.uprising.destroyed(p.vehicle_id)

    def test_curse_slot_and_cloak_do_not_accumulate_on_respawn(self):
        for role, expected in (('gravitizing_curse', 77), ('moonwalkGravitizing', 78),
                               ('returnInTime', 37), ('pretendDead', 38), ('berserkHellgames', 74),
                               ('huntersMarkHellgames', 42), ('tornadoHellgames', 43),
                               ('curse', 77), ('moonwalkHellgames', 78)):
            with self.subTest(role=role), patch('solbreaker.uprising.vehicle_abilities', return_value=(role,)):
                tank = SimpleNamespace(definition=definition(),
                                       consumables=(None, None, None, ConsumableState(GRAVITY_JUMP_SPEC)))
                for _ in range(3):
                    up.install_ability(tank, None, mode=up.GRAVITIZING)
                    self.assertEqual([slot.spec.ident for slot in tank.consumables if slot], [expected])
        self.assertEqual(decode_uprising_target(77, battle.pb_blob(2, battle.pb_int(1, 212))), 212)
        with self.assertRaises(ValueError):
            decode_uprising_target(77, battle.pb_blob(4, battle.pb_int(1, 212)))

    def test_combined_timers_use_additive_equipment_bonus_and_preserve_spec(self):
        arena = self.battle()
        tank = arena.vehicle_for(1)
        tank.definition = definition()
        tank.definition.equipment_reload_boost = .17
        tank.definition.equipment_duration_factor = 1.
        boost = derive_consumable(ConsumableSpec('improvedAfterburning', 27, 0x1bfb, 15., 65.), tank.definition)
        tank.consumables = (ConsumableState(boost), None, None)
        with patch.object(up, 'vehicle_abilities', return_value=(up.TIME_JUMP.tag,)):
            for _ in range(3):
                arena._install_uprising_ability(tank)
                fuel, _, _, rewind = tank.consumables
                self.assertIs(rewind.spec, up.TIME_JUMP)
                self.assertTrue(rewind.activate(1.))
                self.assertAlmostEqual(rewind.ready_at, 1 + 40 / 1.47)
                self.assertEqual(rewind.state_at(1.).total, 27)
                self.assertTrue(fuel.activate(1.))
                self.assertAlmostEqual(fuel.ready_at, 16 + 65 / 1.47)
                self.assertEqual(fuel.state_at(16.).total, 44)
                tank.consumables = tuple(ConsumableState(s.spec) if s else None for s in tank.consumables)
        state, entity = arena.uprising, tank.entity_id
        state.catalog = (up.GRAVITIZING_INFERNO,)
        state.earn(entity, 400)
        state.destroyed(entity)
        state.prepare_offers(entity)
        state.select(entity, up.GRAVITIZING_INFERNO.compact_id, True)
        state.on_respawn(entity, now=2.)
        self.assertIsNone(state.trigger_shot_upgrade(entity, 'inferno', 5.4))
        self.assertAlmostEqual(state.trigger_shot_upgrade(entity, 'inferno', 5.41)[1], 30 / 1.47)
        self.assertIn(battle.consumable_message(0x4cfb, COOLDOWN, 20, 20),
                      battle.uprising_shot_upgrade_messages(state, entity, 5.41))

    def test_spawn_cloak_excludes_manual_shadow_and_shot_starts_cooldown(self):
        arena = self.battle()
        tank = arena.vehicle_for(1)
        tank.definition = definition()
        tank.definition.equipment_duration_factor = 1.33
        with patch.object(up, 'vehicle_abilities', return_value=(up.GRAVITIZING_MOONWALK.tag,)):
            tank.consumables = ()
            arena._install_uprising_ability(tank)
        role = tank.consumables[3]
        arena._add_uprising_respawn_cloak(tank, 1.)
        spawn = tank.consumables[-1]
        arena._consumables(tank, 1.)
        self.assertAlmostEqual(spawn.active_until, 14.3)
        self.assertEqual(spawn.state_at(1.).total, 13)
        self.assertFalse(arena.use_consumable(1, 79, now=1.))
        arena.drain_events()
        self.assertFalse(arena._activate_consumable(tank, role, 4.))
        self.assertEqual(role.uses, 0)
        self.assertEqual(spawn.state_at(4.).state, ACTIVE)
        arena._end_vehicle_cloak(tank, 4.5)
        self.assertFalse(tank.mad_cloaked)
        self.assertTrue(arena._activate_consumable(tank, role, 5.))
        self.assertTrue(tank.mad_cloaked)
        self.assertEqual(spawn.state_at(5.).state, COOLDOWN)
        self.assertEqual(role.state_at(5.).state, ACTIVE)
        fx = [(e.data['compact_id'], e.data['active']) for e in arena.drain_events()
              if e.kind == 'uprising_cloak_fx']
        self.assertEqual(fx, [(0x4ffb, False), (0x4efb, True)])
        self.assertAlmostEqual(role.ready_at, 5. + 13.3 + 35 / 1.30)
        role.set_cooldown_limit(6., 1.)
        self.assertAlmostEqual(role.ready_at, 19.3)
        role.set_cooldown_limit(6., None)
        arena._end_vehicle_cloak(tank, 7.)
        self.assertFalse(tank.mad_cloaked)
        self.assertAlmostEqual(role.ready_at, 7 + 35 / 1.3)
        self.assertEqual(role.state_at(7.).total, 26)
        normal = ConsumableState(up.MOONWALK)
        self.assertTrue(normal.activate(2.))
        normal.stop(3.)
        self.assertEqual(normal.ready_at, 37.)

    def test_gravitizing_offers_and_elixir(self):
        state = up.BattleState(random.Random(0), mode='gravitizing')
        points = 0
        for t, expected in ((1, 1), (5, 5), (10, 9), (20, 17), (30, 26), (40, 34), (50, 43), (100, 85)):
            points += state.income_since_tick(t)
            self.assertEqual(points, expected)
        self.assertEqual(state.duplet_delay, .2)
        self.assertIn(up.GRAVITIZING_INFERNO, state.catalog)
        self.assertNotIn(up.INFERNO, state.catalog)
        self.assertEqual({u.compact_id for u in state.catalog if u.family == 'engine'}, {0x77fd, 0x78fd})
        self.assertEqual(state.destroyed(1), 2)
        state.catalog = (up.LAST_GASP, up.CHAIN_LIGHTNING, up.GRAVITIZING_INFERNO)
        state.prepare_offers(1)
        self.assertNotIn(up.LAST_GASP.compact_id, dict(state.offers(1)))
        self.assertEqual(state.destroyed(1), 1)
        state.earn(1, 100)
        state.prepare_offers(1)
        self.assertIn((up.LAST_GASP.compact_id, 0), state.offers(1))
        state.select(1, up.LAST_GASP.compact_id, True)
        state.on_respawn(1)
        self.assertTrue(state.save_lethal_hit(1))
        self.assertFalse(state.save_lethal_hit(1))

    def test_elixir_rates_are_independent_of_damage_packet_size(self):
        combined = up.BattleState(random.Random(0), mode='gravitizing')
        regular = up.BattleState(random.Random(0))
        for tier, expected in ((7, 10), (8, 7), (9, 6), (10, 5)):
            actor = SimpleNamespace(definition=definition(tier), damage=0)
            earned = 0
            for _ in range(100):
                actor.damage += 1
                earned += combined.damage_reward(actor, 1, killed=False)
            self.assertEqual(earned, expected)
            self.assertEqual(combined.damage_reward(actor, 100, killed=True), expected + 20)
            self.assertEqual(regular.damage_reward(actor, 100, killed=True), 40)

    def test_native_cards_are_ordered_by_grade_across_both_deaths(self):
        items = {item.compact_id: item for item in up.GRAVITIZING_UPGRADES}
        for seed in range(64):
            state = up.BattleState(random.Random(seed), mode='gravitizing')
            state.earn(1, 1400)
            for _ in range(2):
                state.destroyed(1)
                state.prepare_offers(1)
                offered = [items[cd] for cd, _ in state.offers(1)]
                self.assertEqual([u.cost for u in offered], [100, 200, 400])
                self.assertEqual(len({u.family for u in offered}), 3)
                for item in offered:
                    self.assertGreater(item.grade, state.upgrade(1, item.family).grade)
                    self.assertIsNotNone(state.select(1, item.compact_id, True))
                state.on_respawn(1)
            self.assertEqual(state.elixir(1), 0)

    def test_thruster_is_lunar_only_even_with_a_stale_slot(self):
        combined = self.battle()
        lunar = Arena([dict(id=1, nickname='One')], b'', SimpleNamespace(height=lambda x, z: 0.),
                      now=1., solo=True, training=TrainingConfig(mode='bots', battle_mode='gravity'))
        self.addCleanup(lunar.close)
        lunar.ready(1, 1.)
        lunar._gravity_game = object()
        for cls, allowed in (('lightTank', True), ('mediumTank', True), ('AT-SPG', True), ('heavyTank', False)):
            with self.subTest(cls=cls), patch('solbreaker.arena.vehicle_class', return_value=cls):
                for tier in (4, 5, 10, 11):
                    self.assertFalse(combined._has_jump(definition(tier)))
                    self.assertEqual(lunar._has_jump(definition(tier)), allowed and 5 <= tier <= 10)
        for arena, enabled in ((combined, False), (lunar, True)):
            tank = arena.vehicle_for(1)
            tank.definition = definition()
            jump = ConsumableState(GRAVITY_JUMP_SPEC)
            tank.consumables = (jump,)
            flags = sandbox.advertisement(arena).split(b'TFS1SBOX')[1]
            _, count, word = struct.unpack('<IBI', flags)
            self.assertEqual((count, bool(word & sandbox.GRAVITY_KEY)), (1, enabled))
            world = Mock(motion={tank.entity_id: Motion(grounded=False)})
            with patch.object(arena, 'world', world):
                self.assertEqual(arena._gravity_jump(tank), enabled)
                self.assertFalse(arena._gravity_jump(tank))
                self.assertEqual(jump.uses, int(enabled))
                self.assertEqual(world.add_airborne_velocity.call_count, int(enabled))
                if enabled:
                    self.assertEqual(jump.state_at(1.).state, COOLDOWN)
                    self.assertEqual(jump.state_at(26.).state, READY)

    def test_curse_counts_travel_and_does_not_charge_vertical_motion(self):
        arena = self.battle()
        source, target = arena.vehicle_for(1), arena.vehicle_for(2)
        target.pose = Pose((0., 0., 0.), 0.)
        target.max_health = target.health = 1000
        target.mad_cloaked = target.mad_unspotted = False
        curse = ConsumableState(up.GRAVITIZING_CURSE)
        source.consumables = (curse,)
        arena.uprising.configure_timers(source)
        with patch.object(arena, '_targeted_ability_hit', return_value=(
                target.entity_id, target.pose.position, ((0., 0., -1.), (0., 0., 1.)))):
            self.assertTrue(arena.use_consumable(1, curse.spec.ident, b'', 1.))
        self.assertEqual(curse.state_at(1.).state, COOLDOWN)
        self.assertAlmostEqual(curse.ready_at, 1. + 45 / 1.3)
        self.assertEqual(arena.uprising.curses[target.entity_id].end, 11.)
        for t, pos, hp in ((1.1, (0., 12., 0.), 1000), (1.2, (3., 12., 4.), 983),
                           (1.3, (0., 11., 0.), 965), (11.1, (30., 0., 0.), 965)):
            before = body_states(arena.vehicles)
            target.pose = Pose(pos, 0.)
            arena._advance_uprising_targeted(t, before)
            self.assertEqual(target.health, hp)
        self.assertEqual(source.damage, 35)
        self.assertFalse(arena.uprising.curses)
        payload = battle.event_messages(arena, arena.players[2], arena.drain_events())
        self.assertIn(battle.health_changed(target.entity_id, 965, source.entity_id, reason=1), payload)

    def test_target_clocks_survive_other_effect_expiry_and_reconnect(self):
        arena = self.battle()
        source, target = arena.vehicle_for(1), arena.vehicle_for(2)
        for tank in (source, target):
            arena._end_vehicle_cloak(tank, 1.)
            tank.mad_unspotted = False
        source.definition = definition()
        source.definition.equipment_duration_factor = 1.33
        slot = ConsumableState(up.GRAVITIZING_CURSE)
        source.consumables = (slot,)
        arena.uprising.configure_timers(source)
        target.pose = Pose((0., 0., 0.), 0.)
        entity = target.entity_id
        # A mark from another player expires before the extended Blood Trail.
        arena.uprising.put_mark(entity, up.TargetAbility(999, source.team, 1., 11.))
        arena.drain_events()
        with patch.object(arena, '_targeted_ability_hit', return_value=(
                entity, target.pose.position, ((0., 0., -1.), (0., 0., 1.)))):
            self.assertTrue(arena.use_consumable(1, 77, now=1.))
        self.assertAlmostEqual(arena.uprising.curses[entity].end, 14.3)
        self.assertEqual(set(arena.state_modifiers(target)), {86, 98})
        self.assertFalse(arena.state_modifiers(source))
        effects = ((5, 5, 1., 11.), (6, 6, 1., 14.3))
        message = battle.vehicle_client_effects_message(arena, entity, effects)
        self.assertIn(struct.pack('<f', 13.3), message)
        events = arena.drain_events()
        payload = battle.event_messages(arena, arena.players[1], events)
        self.assertIn(battle.consumable_message(0x4dfb, ACTIVE) + battle.consumable_message(
            0x4dfb, COOLDOWN, 34, 34), payload)
        self.assertIn(struct.pack('<BBdf', 183, ACTIVE, 0., 0.), payload)
        self.assertIn(struct.pack('<BBdf', 183, COOLDOWN, 0., 45 / 1.3), payload)
        self.assertIn(message, payload)
        self.assertNotIn(battle.avatar_method(18, struct.pack('<III', entity, 0x4dfb, 0)), payload)
        self.assertIn(message, battle.reconnect_message_parts(arena, arena.players[2]))
        arena._clear_uprising_mark(entity)
        payload = battle.event_messages(arena, arena.players[2], arena.drain_events())
        self.assertIn(battle.vehicle_client_effects_message(arena, entity, effects[1:]), payload)
        self.assertIn(battle.state_modifiers_message(entity, (86,)), payload)
        arena._clear_uprising_curse(entity)
        payload = battle.event_messages(arena, arena.players[2], arena.drain_events())
        self.assertIn(battle.vehicle_client_effects_message(arena, entity, ()), payload)
        self.assertIn(battle.state_modifiers_message(entity, ()), payload)

    def test_rewind_accepts_recorded_slope_contact_but_rejects_obstructions(self):
        physics = Mock()
        physics.ground_pose.return_value = Pose((0., 0., 0.), 0.)
        physics.pose_clear.return_value = True
        world = object.__new__(CollisionWorld)
        world._unified_physics = physics
        world._inside = Mock(return_value=True)
        for gap in (-.16049, -.22646):
            pose = Pose((0., gap, 0.), 0., .15)
            self.assertTrue(world.can_resume_pose(1, pose, grounded=True, recorded=True))
            self.assertFalse(world.can_resume_pose(1, pose, grounded=True))
            self.assertFalse(world.can_resume_pose(1, pose, grounded=False, recorded=True))
        for gap in (-.35, .35):
            candidate = Pose((0., gap, 0.), 0.)
            self.assertFalse(world.can_resume_pose(1, candidate, grounded=True, recorded=True))
        physics.pose_clear.return_value = False
        self.assertFalse(world.can_resume_pose(1, pose, grounded=True, recorded=True))
        physics.pose_clear.assert_called_with(1, pose)
        physics.pose_clear.return_value = True
        world._inside.return_value = False
        self.assertFalse(world.can_resume_pose(1, pose, grounded=True, recorded=True))

    def test_rewind_uses_native_hp_notice_once(self):
        arena = self.battle()
        tank = arena.vehicle_for(1)
        tank.max_health, tank.health = 1450, 1024
        arena.drain_events()
        self.assertEqual(arena._heal_health(tank, tank, 426, reason=7), 426)
        payload = battle.event_messages(arena, arena.players[1], arena.drain_events())
        self.assertEqual(payload.count(battle.health_changed(
            tank.entity_id, 1450, tank.entity_id, reason=7)), 1)
        self.assertNotIn(b'TFS1HEAL', payload)
        tank.health = 1400
        arena._heal_health(tank, tank, 50)
        payload = battle.event_messages(arena, arena.players[1], arena.drain_events())
        self.assertIn(b'TFS1HEAL' + struct.pack('<I', 50), payload)

    def test_native_play_dead_uses_modifier_and_leaves_health_intact(self):
        arena = self.battle()
        tank = arena.vehicle_for(1)
        arena._end_vehicle_cloak(tank, 1.)
        tank.mad_unspotted = False
        slot = ConsumableState(up.PLAY_DEAD)
        tank.consumables = (slot,)
        arena.uprising.configure_timers(tank)
        arena.drain_events()
        self.assertTrue(arena._activate_uprising_play_dead(tank, slot, 1.))
        payload = battle.event_messages(arena, arena.players[2], arena.drain_events())
        self.assertIn(battle.state_modifiers_message(tank.entity_id, (88,)), payload)
        self.assertIn(struct.pack('<BBdf', 88, ACTIVE, 0., 15.), payload)
        self.assertNotIn(battle.health_changed(tank.entity_id, 0, 0), payload)
        self.assertEqual(battle._observer_health(arena, arena.players[2], tank), tank.max_health)
        self.assertTrue(arena._end_uprising_play_dead(tank, 2.))
        self.assertNotIn(88, arena.state_modifiers(tank))
        self.assertTrue(tank.alive)

    def test_dust_devil_status_targets_rotated_vehicle_only(self):
        arena = self.battle()
        source, target = arena.vehicle_for(1), arena.vehicle_for(2)
        source.consumables = (ConsumableState(up.TORNADO),)
        arena.uprising.configure_timers(source)
        target.mad_cloaked = target.mad_unspotted = False
        target.pose = Pose((4., 25., 0.), 0.)
        motion = Motion(grounded=False, velocity=(2., 5., 1.))
        world = Mock(dynamic_bodies={}, motion={target.entity_id: motion})
        world.can_resume_pose.return_value = False
        arena.drain_events()
        with patch.object(arena, 'world', world):
            self.assertFalse(arena._activate_uprising_tornado(source, source.consumables[0], target, 1.))
            self.assertFalse(arena.drain_events())
            world.can_resume_pose.return_value = True
            self.assertTrue(arena._activate_uprising_tornado(source, source.consumables[0], target, 1.))
        events = arena.drain_events()
        self.assertEqual([e.actor for e in events if e.kind == 'uprising_tornado_fx'], [target.entity_id])
        self.assertEqual(world.relocate_training_body.call_args.kwargs['motion'].velocity, (0., 5., 0.))
        for player in arena.players.values():
            payload = battle.event_messages(arena, player, events)
            self.assertIn(battle.avatar_method(18, struct.pack('<III', target.entity_id, 0x2bfb, 0)), payload)
            self.assertNotIn(battle.avatar_method(18, struct.pack('<III', source.entity_id, 0x2bfb, 0)), payload)
        self.assertAlmostEqual(source.consumables[0].ready_at, 1. + 40 / 1.3)

    def test_duplet_fires_one_extra_shell_with_no_aim_penalty(self):
        arena = self.battle()
        tank = arena.vehicle_for(1)
        shell = Shell(1, 100., 100., (100.,), 0., 0., 500., 0., 500.)
        tank.definition = definition()
        tank.definition.weapon = Weapon(6, 1, 1., 6., (shell,))
        tank.definition.aiming = SimpleNamespace(dispersion_radius=.4, aiming_time=2., after_shot_dispersion=4.)
        arena._configure_ammunition(tank)
        tank.clip = 1
        state = arena.uprising
        state.catalog = (up.GRAVITIZING_DUPLET,)
        state.prepare_offers(tank.entity_id)
        state.earn(tank.entity_id, 400)
        state.select(tank.entity_id, up.GRAVITIZING_DUPLET.compact_id, True)
        state.on_respawn(tank.entity_id)
        arena._consumables(tank, 1.)
        self.assertEqual((tank.shot_dispersion_factor, tank.aiming_time_factor), (1., 1.))
        arena._fire_vehicle(tank, 1.)
        self.assertAlmostEqual(tank.reload_at, 1.2)
        arena._fire_burst_next(tank, 1.2)
        shots = [event for event in arena.drain_events() if event.kind == 'shot']
        self.assertEqual([event.data['at'] for event in shots], [1., 1.2])
        self.assertEqual(shots[-1].data['shooting_count'], up.DUPLET_SHOOTING)
        self.assertEqual(tank.ammo, 5)

    def test_last_gasp_and_team_elimination_after_three_lives(self):
        for ammo_rack in (False, True):
            with self.subTest(ammo_rack=ammo_rack):
                arena = self.battle()
                tank, enemy = arena.vehicle_for(1), arena.vehicle_for(2)
                entity = tank.entity_id
                world = Mock()
                world.training_placement.return_value = Pose((1., 0., 2.), 0.)
                world.assets_for.return_value = SimpleNamespace(
                    armor=SimpleNamespace(health=tank.max_health), definition=definition())
                for remaining in (2, 1):
                    now = 21. if remaining == 2 else 41.
                    arena.uprising.catalog = (up.LAST_GASP,) if remaining == 1 else (up.GHOST,)
                    arena._damage_health(tank, tank.health, enemy.entity_id, now, shell_hit=False)
                    arena._fixed_step(now)
                    self.assertFalse(arena.finished_at)
                    self.assertEqual(arena.uprising.remaining(entity), remaining)
                    if remaining == 1:
                        arena.uprising.select(entity, up.LAST_GASP.compact_id, True)
                    with patch.object(arena, 'world', world):
                        arena.simulation_time = now + 15.
                        arena._advance_respawns(now + 15.)
                    tank = arena.vehicle_for(1)
                    self.assertEqual(tank.health, tank.max_health)
                    self.assertEqual(sum(slot and slot.spec is up.GRAVITIZING_RESPAWN
                                         for slot in tank.consumables if slot), 1)
                arena._damage_health(tank, tank.health, enemy.entity_id, 67., shell_hit=False,
                                     ammo_bay_exploded=ammo_rack)
                if not ammo_rack:
                    self.assertEqual(tank.health, 1)
                    self.assertTrue(tank.alive)
                    arena._damage_health(tank, 1, enemy.entity_id, 68., shell_hit=False)
                arena._fixed_step(69.)
                self.assertEqual(arena.uprising.remaining(entity), 0)
                self.assertEqual(battle.gravitizing_team_lives(arena, tank.team),
                                 battle.arena_update(21, battle.pb_blob(18, battle.pb_int(1, tank.team))))
                self.assertNotIn(entity, arena.respawn_at)
                self.assertEqual((arena.winner, arena.finish_reason), (2, 'elimination'))

    def test_timeout_counts_lives_before_clearing_revivals(self):
        for killed, winner in ((1, 2), (2, 1), (None, 0)):
            with self.subTest(killed=killed):
                arena = self.battle()
                end = arena.started + arena.battle_seconds
                if killed:
                    tank, killer = arena.vehicle_for(killed), arena.vehicle_for(winner)
                    arena._damage_health(tank, tank.health, killer.entity_id, end - 2., shell_hit=False)
                    self.assertIn(tank.entity_id, arena.respawn_at)
                    self.assertEqual(arena.uprising_team_lives(killed), 2)
                arena.simulation_time = end
                arena._fixed_step(end)
                self.assertEqual(arena.winner, winner)
                self.assertEqual(arena.finish_reason, 'gravitizing_lives' if killed else 'timeout')
                report = results.snapshot(arena, 1)
                self.assertIn(battle.pb_int(4, 11 if killed else 3), results.protobuf(report))

    def test_bot_uses_cloak_once_and_never_uses_thruster(self):
        arena = self.battle(solo=True)
        target = arena.vehicle_for(1)
        bot = next(t for t in arena.vehicles.values() if t.team != target.team)
        cloak, jump = ConsumableState(up.GRAVITIZING_MOONWALK), ConsumableState(GRAVITY_JUMP_SPEC)
        bot.definition = definition()
        bot.consumables = (cloak, jump)
        bot.mad_cloaked = False
        bot.health = bot.max_health // 2
        bot.flags = TrainingBot.REVERSE
        bot.reload_at = 55.
        world = Mock(motion={bot.entity_id: Motion(grounded=True)})
        with patch.object(arena, 'world', world):
            for now in (2., 2.1, 3.):
                arena.simulation_time = now
                arena._training_bot_uprising_mobility(bot, target, now)
            self.assertEqual((cloak.uses, jump.uses), (1, 0))
            arena.simulation_time = 13.
            arena._consumables(bot, 13.)
            for _ in range(2):
                arena._training_bot_uprising_mobility(bot, target, 13.)
            self.assertEqual((cloak.uses, jump.uses), (1, 0))
            world.add_flight_velocity.assert_not_called()

    def test_recoil_role_death_perk_respawn_and_results(self):
        arena = self.battle()
        arena.drain_events()
        player = arena.players[1]
        tank, enemy = arena.vehicle_for(1), arena.vehicle_for(2)
        entity = tank.entity_id
        tank.definition = definition()
        tank.consumables = (None, None, None, ConsumableState(up.BERSERK))
        self.assertEqual(sandbox.ability_slot_snapshot(arena, tank), b'')
        world = Mock(motion={entity: Motion(grounded=False)})
        with patch.object(arena, 'world', world):
            arena.sandbox_control(1, ability(arena, 0))
            arena.sandbox_control(1, ability(arena))
            world.add_airborne_velocity.assert_not_called()
            shell = SimpleNamespace(caliber=120., speed=800., missile=None)
            arena._gravity_shell_impulse(tank, shell, (0., 0., 1.), recoil=True)
            world.add_airborne_velocity.assert_called_once()
            self.assertAlmostEqual(world.add_airborne_velocity.call_args.args[1][2], -7.3728)
        self.assertTrue(arena.use_consumable(1, 74, now=1.))
        self.assertEqual(tank.consumables[3].uses, 1)
        arena._consumables(tank, 1.)
        events = arena.drain_events()
        self.assertNotIn(b'TFS1ABIL', battle.event_messages(arena, player, events))
        self.assertNotIn(b'TFS1ABIL', battle.event_messages(arena, arena.players[2], events))
        tank.damage = 33
        arena.uprising.catalog = (up.ENEMY_RELOAD, up.CHAIN_LIGHTNING, up.GRAVITIZING_DUPLET)
        arena._damage_health(tank, tank.health, enemy.entity_id, 1., shell_hit=False)
        self.assertEqual(arena.uprising.remaining(entity), 2)
        self.assertEqual(arena.uprising.elixir(entity), 100)
        self.assertEqual(arena.respawn_at[entity], 16.)
        cards = ((0x21fd, 0), (0x23fb, 0), (0x76fd, 0))
        self.assertIsNone(arena.uprising.select(entity, 0x76fd, True))
        self.assertEqual(arena.uprising.offers(entity), cards)
        payload = battle.event_messages(arena, player, arena.drain_events())
        lives = battle.arena_update(21, battle.pb_blob(18, battle.pb_int(1, tank.team) + battle.pb_int(2, 2)))
        self.assertIn(lives, payload)
        self.assertIn(lives, battle.reconnect_message_parts(arena, player))
        self.assertIn(battle.uprising_offers_message(cards), payload)
        self.assertIn(battle.uprising_respawn_time_message(15.), payload)
        self.assertNotIn(b'TFS1ABIL', payload)
        for kind, expected in ((21, 0), (22, 100), (21, 0)):
            apply_at_tick(arena, decode_input(1, kind, struct.pack('<II', entity, 0x21fd), 1.))
            self.assertEqual(arena.uprising.elixir(entity), expected)
        self.assertFalse(arena.uprising.has(entity, up.ENEMY_RELOAD))
        world.training_placement.return_value = Pose((0., 0., 0.), 0.)
        world.assets_for.return_value = SimpleNamespace(
            armor=SimpleNamespace(health=tank.max_health), definition=tank.definition)
        with patch.object(arena, 'world', world), patch('solbreaker.uprising.vehicle_abilities',
                                                       return_value=(up.BERSERK.tag,)):
            arena.simulation_time = 16.
            arena._advance_respawns(16.)
        revived = arena.vehicle_for(1)
        self.assertEqual(revived.health, revived.max_health)
        self.assertEqual(revived.generation, tank.generation + 1)
        self.assertEqual([slot.spec.ident for slot in revived.consumables if slot], [74, 79])
        self.assertTrue(arena.uprising.has(entity, up.ENEMY_RELOAD))
        self.assertTrue(revived.mad_cloaked)
        self.assertEqual(revived.damage, 33)
        reentry = battle.event_messages(arena, player, arena.drain_events())
        self.assertNotIn(b'TFS1ABIL', reentry)
        self.assertIn(battle.health_changed(entity, revived.health, 0, reason=9), reentry)
        arena.finish(1, 'timeout', now=25.)
        report = results.snapshot(arena, 1)
        self.assertEqual((report['battle_mode'], report['bonus_type'], report['winner']), ('gravitizing', 42, 1))
        self.assertIn(battle.pb_int(9, 42), results.protobuf(report))
