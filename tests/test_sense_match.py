import math
from itertools import combinations
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from solbreaker import battle, mad_games, uprising
from solbreaker.ballistics import body_states
from solbreaker.arena import Arena
from solbreaker.big_boss import MEGASHOT, MEGASHOT_EFFECT
from solbreaker.arena_commands import ArenaCommand, apply_input
from solbreaker.bot_roster import BotVehicle
from solbreaker.collision import Motion, Pose
from solbreaker.consumables import ConsumableState, GRAVITY_JUMP_SPEC
from solbreaker.sense_leakage import match
from solbreaker.training_config import PROVING_GROUND_KEY, RoomBattleSettings
from solbreaker.vehicle_data import Shell
from solbreaker.modules import TrackSpec, TrackState


class SenseMatchTests(TestCase):
    def arena(self, humans, *, autopilot=False, sandbox_enabled=False, map_spec=None):
        accounts = [dict(id=i+1, nickname=f'Pilot{i}', team=i%2+1, sense_autopilot=autopilot)
                    for i in range(humans)]
        bots = tuple(BotVehicle(team, slot, None, None) for team in (2, 1)
                     for slot in range(sum(a['team'] == team for a in accounts), match.CAPACITY // 2))
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x,z: 0.),
                      map_spec=map_spec or SimpleNamespace(key=PROVING_GROUND_KEY, map_id=107),
                      now=1., solo=False, room_mode=match.MODE, bot_roster=bots,
                      result_id='1234567890abcdef'*2, room_settings=RoomBattleSettings(),
                      sandbox_enabled=sandbox_enabled)
        self.addCleanup(arena.close)
        for account in arena.players:
            arena.ready(account, now=1.)
        if not humans:
            arena.step(1.)
        return arena

    def test_debug_perks_require_explicit_server_sandbox(self):
        with patch.dict('os.environ', {'SOLBREAKER_SENSE_DEBUG_PERKS': '248,42,250,181,191'}):
            normal = self.arena(1)
            debug = self.arena(1, sandbox_enabled=True)
        self.assertEqual(normal.sense_abilities.debug_slots, ())
        perks = debug.sense_abilities.specs(debug.vehicle_for(1))
        self.assertEqual(tuple(perk.ident for perk in perks), (248, 42, 250, 181, 191))

    def test_rosters_and_private_affiliations(self):
        for humans in (0, 1, 12):
            with self.subTest(humans=humans):
                arena = self.arena(humans)
                self.assertEqual(len(arena.training_bots), 12-humans)
                self.assertEqual(len({v.team for v in arena.vehicles.values()}), 12)
                self.assertEqual(len({v.pose.position for v in arena.vehicles.values()}), 12)
                self.assertEqual((arena.started, arena.battle_seconds), (1., 600))
                self.assertFalse(arena.endless)
                self.assertFalse(arena.practice)

    def test_proving_ground_starts_are_spread_across_the_range(self):
        arena = self.arena(12)
        positions = [v.pose.position for v in arena.vehicles.values()]
        self.assertGreaterEqual(min(math.dist(a, b) for a, b in combinations(positions, 2)), 120.)

    def test_bot_reacquires_chameleon_even_between_perception_ticks(self):
        arena = self.arena(1)
        target = arena.vehicle_for(1)
        entity, ai = next(iter(arena.training_bots.items()))
        bot = arena.vehicles[entity]
        bot.reload_at = 0.
        ai.visible.add(target.entity_id)
        ai.known[target.entity_id] = (target.pose.position, 1.)
        ai.sighted = (target.entity_id, 1.)
        cloak = ConsumableState(mad_games.CHAMELEON)
        target.consumables = (*target.consumables[:3], cloak)
        self.assertTrue(arena.sense_abilities.activate(arena, target, 0, 2.))
        self.assertNotIn(target.entity_id, ai.visible)
        self.assertNotIn(target.entity_id, ai.known)
        self.assertIsNone(ai.sighted)
        arena._end_vehicle_cloak(target, 2.01)
        self.assertEqual(target.mad_revealed_at, 2.01)
        arena._set_mad_spotted(target, True, 2.01)
        with (patch.object(arena, 'aim_hit', return_value=(target.entity_id, None)),
              patch.object(arena, '_fire_vehicle') as fire):
            arena.world = Mock()
            self.addCleanup(setattr, arena, 'world', None)
            arena._training_bot_fire(bot, target, 2.01, ai)
            arena._training_bot_fire(bot, target, 2.01 + ai.profile.reaction_seconds - .01, ai)
            fire.assert_not_called()
            arena._training_bot_fire(bot, target, 2.02 + ai.profile.reaction_seconds + ai.SHOT_CHECK_SECONDS, ai)
            fire.assert_called_once()

    def test_proving_ground_spots_only_for_observer_in_line_of_sight(self):
        arena = self.arena(12)
        near, target, far = (arena.vehicle_for(account) for account in (1, 2, 3))
        near.pose, target.pose, far.pose = (Pose((x, 0., 0.), 0.) for x in (0., 90., 460.))
        arena.world = Mock()
        arena.world._visibility_rays.return_value = [(-1, None, 1.)]
        arena.sense_hell.curses[target.entity_id] = uprising.TargetAbility(near.entity_id, near.team, 1., 30.)
        arena.drain_events()
        arena._update_mad_spotting((near, far), 2., (target,))
        self.assertFalse(mad_games.concealed(target, near.team))
        self.assertTrue(mad_games.concealed(target, far.team))
        events = arena.drain_events()
        curse_start = battle.provision_effect_message(target.entity_id, uprising.CURSE.compact_id)
        self.assertIn(curse_start, battle.event_messages(arena, arena.players[1], events))
        self.assertFalse(battle.event_messages(arena, arena.players[3], events))
        arena.world._visibility_rays.return_value = [(12, None, .5)]
        arena._update_mad_spotting((near, far), 20., (target,))
        self.assertTrue(mad_games.concealed(target, near.team))
        curse_stop = battle.provision_effect_message(target.entity_id, uprising.CURSE.compact_id, argument=1)
        self.assertIn(curse_stop, battle.event_messages(arena, arena.players[1], arena.drain_events()))

    def test_bloody_trail_damages_in_small_steps_and_ignores_standing_still(self):
        arena = self.arena(12)
        hunter, target = (arena.vehicle_for(account) for account in (1, 2))
        target.pose = Pose((0., 0., 0.), 0.)
        target.health = target.max_health = 1000
        arena.sense_hell.curses[target.entity_id] = uprising.TargetAbility(hunter.entity_id, hunter.team, 2., 12.)
        for now, x, hp in ((2.05, .5, 1000), (2.1, 1., 990), (2.2, 2., 980),
                           (2.3, 2., 980), (2.4, 2.37, 977), (2.5, 2.41, 976)):
            before = body_states(arena.vehicles)
            target.pose = Pose((x, 0., 0.), 0.)
            arena._advance_uprising_targeted(now, before)
            self.assertEqual(target.health, hp)
        arena._advance_uprising_targeted(12., body_states(arena.vehicles))
        self.assertFalse(arena.hell_effects.curses)

    def test_charged_shot_uses_native_tracer_and_keeps_carrier_impact(self):
        arena = self.arena(12)
        arena.shell = Shell(1, 76., 200., (100., 80.), 0., 1., 500., 9.81, 500., effect_index=7)
        shooter = arena.vehicle_for(1)
        shooter.consumables = (*shooter.consumables[:3], ConsumableState(MEGASHOT))
        arena._fire_vehicle(shooter, 2.)
        projectile = arena.projectiles[arena.next_shot]
        self.assertTrue(projectile.shell.railgun)
        self.assertEqual((projectile.shell.damage, projectile.shell.effect_index), (260., 7))
        self.assertEqual(projectile.trace_effect, MEGASHOT_EFFECT)
        event = next(e for e in arena.events if e.kind == 'shot')
        self.assertEqual(event.data['effect_index'], MEGASHOT_EFFECT)

    def test_same_lobby_side_can_kill_and_respawn_with_new_life(self):
        arena = self.arena(12)
        killer, victim = arena.vehicle_for(1), arena.vehicle_for(3)
        arena._damage_health(victim, victim.health, killer.entity_id, 2., shell_hit=False)
        self.assertEqual(killer.kills, 1)
        self.assertEqual(arena.respawn_at[victim.entity_id], 7.)
        prepared = arena.sense_abilities.preview(victim)
        self.assertIsNotNone(prepared)
        draw = next(event for event in arena.events
                    if event.kind == 'sense_respawn' and event.actor == victim.entity_id)
        self.assertEqual(prepared, (draw.data['draw_generation'], draw.data['draw_ids']))
        self.assertIn(b'TFS1DRAW', battle.event_messages(arena, arena.players[3], (draw,)))
        self.assertNotIn(b'TFS1DRAW', battle.event_messages(arena, arena.players[1], (draw,)))
        self.assertIn(b'TFS1DRAW', b''.join(battle.reconnect_message_parts(arena, arena.players[3])))
        arena.world = Mock()
        arena.world.training_placement.side_effect = lambda eid,x,z,yaw: Pose((x, 0., z), yaw)
        with patch.object(arena, '_configure_battle_vehicle'):
            arena._advance_respawns(6.999)
            self.assertIs(arena.vehicle_for(3), victim)
            arena._advance_respawns(7.)
        restored = arena.vehicle_for(3)
        self.assertTrue(restored.alive)
        self.assertEqual(restored.generation, victim.generation+1)
        self.assertEqual((restored.descriptor, restored.team), (victim.descriptor, victim.team))
        loadouts = arena.sense_abilities
        self.assertEqual([loadouts.passive(spec.ident) for spec in loadouts.specs(restored)],
                         [False, False, False, True, True])
        self.assertFalse(arena.respawn_at)
        self.assertEqual(prepared, (restored.generation, tuple(spec.ident for spec in loadouts.specs(restored))))
        self.assertIsNone(loadouts.preview(restored))
        # A first join takes the reconnect transport for arena state, but it
        # gets a fresh intro only once, unlike a later reconnect.
        joining = arena.players[3]
        joining.sense_intro_pending = True
        arena.simulation_time = 7.
        arena.sense_rules.ready_draw(joining)
        self.assertIn(b'TFS1DRAW', b''.join(battle.reconnect_message_parts(arena, joining)))
        arena.simulation_time = 10.
        arena.sense_rules.ready_draw(joining)
        self.assertNotIn(b'TFS1DRAW', b''.join(battle.reconnect_message_parts(arena, joining)))
        # Native geometry is a fixture above. Drive the real timeout path.
        arena.world = None
        arena._fixed_step(601.)
        self.assertEqual(arena.winner, killer.team)
        self.assertEqual((arena.finish_reason, arena.finished_at), ('timeout', 601.))
        self.assertEqual(arena.sense_match.standings(arena.vehicles)[0], killer)

    def test_gravity_jump_protects_hull_and_tracks_until_landing(self):
        arena = self.arena(12)
        tank = arena.vehicle_for(1)
        tank.definition = SimpleNamespace(mass=25000.)
        tank.consumables = (ConsumableState(GRAVITY_JUMP_SPEC),)
        part = 'chassis_track_L'
        track = tank.tracks[part] = TrackState(TrackSpec(100., 60., 25., 10.))
        motion = Motion(grounded=True)
        arena.world = Mock(motion={tank.entity_id: motion})
        health = tank.health

        self.assertTrue(arena._gravity_jump(tank))
        motion.grounded = False
        arena._finish_jump_landings(None)
        motion.grounded = True
        hull = dict(entity=tank.entity_id, fraction=.2, kind='terrain', speed=20.,
                    point=(0., 0., 0.), normal=(0., 1., 0.))
        belt = dict(entity=tank.entity_id, track=part, speed=20., height=30.)
        arena._fall_impacts([hull], 2.)
        arena._track_fall_impacts([belt], 2.)
        self.assertEqual((tank.health, track.health), (health, track.spec.max_health))

        arena._finish_jump_landings(None)
        arena._fall_impacts([hull], 3.)
        arena._track_fall_impacts([belt], 3.)
        self.assertLess(tank.health, health)
        self.assertLess(track.health, track.spec.max_health)

    def test_disconnect_clears_effects_on_and_from_the_leaving_life(self):
        arena = self.arena(12)
        departing, other, third = (arena.vehicle_for(account) for account in (1, 2, 3))
        source, target, unrelated = (tank.entity_id for tank in (departing, other, third))
        hell = arena.hell_effects
        hell.marks[target] = uprising.TargetAbility(source, departing.team, 1., 10.)
        hell.curses[source] = uprising.TargetAbility(target, other.team, 1., 10.)
        hell.marks[unrelated] = uprising.TargetAbility(target, other.team, 1., 10.)
        hell.lightning_hits.append((3., source, target, other.generation, 1, 0, source, (0., 0., 0.)))
        arena.mad_irradiated[target] = mad_games.Irradiated(departing.team, 1., 10., source)
        arena.boss_effects.grant_shield(source, 1., 10.)
        arena.leave(1, now=2.)
        self.assertFalse(arena.players[1].attached)
        self.assertFalse(arena.finished_at)
        self.assertEqual(set(hell.marks), {unrelated})
        self.assertFalse(hell.curses)
        self.assertFalse(hell.lightning_hits)
        self.assertFalse(arena.mad_irradiated)
        self.assertFalse(arena.boss_effects.shields)
        arena.finish(now=3.)
        self.assertFalse(hell.marks)

    def test_autopilot_supplies_all_drivers_and_ignores_pilot_controls(self):
        arena = self.arena(1, autopilot=True)
        self.assertEqual(len(arena.training_bots), 12)
        with patch.object(arena, 'control') as control:
            apply_input(arena, ArenaCommand(1, 'control', (1,), 1.))
            control.assert_not_called()
        arena.finish(now=601.)
        self.assertEqual(arena.winner, 0)

    def test_curated_spawn_pads_cover_all_rotation_maps(self):
        from solbreaker.sense_leakage.session import ROTATION_MAPS
        from solbreaker.sense_leakage.spawn_pads import MAP_PADS, pads_for_map
        for map_id in ROTATION_MAPS:
            if map_id == 107:
                continue
            pads = pads_for_map(map_id)
            self.assertIsNotNone(pads, f'Missing curated pads for map {map_id}')
            self.assertGreaterEqual(len(pads), 36, f'Too few pads for map {map_id}')
            self.assertEqual(len(pads), len(set(pads)), f'Duplicate pads on map {map_id}')
        self.assertEqual(pads_for_map(101), MAP_PADS[6])
        self.assertEqual(pads_for_map(105), MAP_PADS[23])
        spec = SimpleNamespace(key='forgecity', map_id=40,
                               bounds=(-300., -300., 300., 300.),
                               team_spawns=(((0., 0.),), ((10., 10.),)))
        rule = match.Match('seed-40', spec)
        self.assertEqual({(x, z) for x, z, _ in rule.pads}, set(MAP_PADS[40]))
        first_twelve = [(x, z) for x, z, _ in rule.pads[:12]]
        self.assertGreaterEqual(min(math.dist(a, b) for a, b in combinations(first_twelve, 2)), 45.)

    def test_sense_spawn_clear_rejects_overhead_roof_and_water(self):
        from solbreaker.collision import CollisionWorld
        open_world = SimpleNamespace(
            assets=SimpleNamespace(environment=None),
            terrain=SimpleNamespace(height=lambda x, z: 0.),
            map_bodies={7},
            _static_rays=lambda starts, ends: [(-1, -1, 1., (0., 0., 0.), (0., 1., 0.)) for _ in starts],
        )
        self.assertTrue(CollisionWorld.sense_spawn_clear(open_world, Pose((10., 0., 10.), 0.)))

        roof_world = SimpleNamespace(
            assets=SimpleNamespace(environment=None),
            terrain=SimpleNamespace(height=lambda x, z: 0.),
            map_bodies={7},
            _static_rays=lambda starts, ends: [
                (7, -1, .5, (10., 12., 10.), (0., 1., 0.)) if i == 1 else (-1, -1, 1., (0., 0., 0.), (0., 1., 0.))
                for i in range(len(starts))
            ],
        )
        self.assertFalse(CollisionWorld.sense_spawn_clear(roof_world, Pose((10., 0., 10.), 0.)))

        water_world = SimpleNamespace(
            assets=SimpleNamespace(environment=SimpleNamespace(water=(1,), water_height=lambda x, z: 2.0)),
            terrain=SimpleNamespace(height=lambda x, z: 1.0),
            map_bodies=set(),
            _static_rays=lambda starts, ends: [],
        )
        self.assertFalse(CollisionWorld.sense_spawn_clear(water_world, Pose((10., 1., 10.), 0.)))

        arena = self.arena(1)
        vehicle = arena.vehicle_for(1)
        arena.world = Mock()
        arena.world.assets_for.return_value = SimpleNamespace(max_slope=.5)
        arena.world.training_placement.side_effect = lambda eid, x, z, yaw, stationary=False: Pose((x, 0., z), yaw)
        first_pad = arena.sense_match.respawns(vehicle, arena.vehicles)[0]
        arena.world.sense_spawn_clear.side_effect = lambda pose: (pose.position[0], pose.position[2]) != first_pad[:2]
        picked = arena.sense_rules.placement(vehicle)
        self.assertIsNotNone(picked)
        self.assertNotEqual((picked.position[0], picked.position[2]), first_pad[:2])

    def test_sense_match_publishes_recon_visibility_for_cloaked_and_time_stop_enemies(self):
        import struct
        from solbreaker.arena_owner import Command
        from solbreaker.arena_owner_game import GameArenaHandler
        from solbreaker.base import ClientSession
        from solbreaker.recon_transport import HELLO_PREFIX, ReconTransport
        from solbreaker.recon_wire import decode as decode_snapshot

        arena = self.arena(4, map_spec=SimpleNamespace(
            key='savanna', map_id=11, bounds=(-300., -300., 300., 300.),
            team_spawns=(((0., 0.),), ((10., 10.),))))
        self.assertFalse(arena.team_spotting)
        observer = arena.vehicle_for(1)
        cloaked = arena.vehicle_for(2)
        unspotted = arena.vehicle_for(3)
        phased = arena.vehicle_for(4)
        addr = ('127.0.0.1', 21000)
        client = ClientSession(b'', 1, account_created=True, account_id=1,
                               arena_id=arena.result_id, phase='battle', battle_spawned=True)
        endpoint = SimpleNamespace(send=Mock(), clients={addr: client},
                                   arenas={arena.result_id: arena})
        bridge = ReconTransport(endpoint, clock=lambda: 2.)
        hello = HELLO_PREFIX + struct.pack('<IB', 9, 1)
        self.assertTrue(bridge.receive(addr, client, hello, 2.))
        delivery = bridge._deliveries[id(client)]
        handler = GameArenaHandler(arena, None)

        cloaked.mad_cloaked = True
        unspotted.mad_unspotted = True
        arena.time_stop = SimpleNamespace(entity=phased.entity_id, account=phased.account_id,
                                          recon_snapshot=lambda *args: None, abort=lambda: True)
        local = decode_snapshot(bridge.bindings.snapshot(delivery.token))
        remote = decode_snapshot(handler.apply(
            Command('recon_snapshot', 2., 1, struct.pack('<I', local.sequence))).recon)
        self.assertEqual(local, remote)
        self.assertNotIn(cloaked.entity_id, local.markers)
        self.assertNotIn(unspotted.entity_id, local.markers)
        self.assertNotIn(phased.entity_id, local.markers)
        # Other live, visible enemies remain on the minimap/marker roster.
        visible_enemy = next(v.entity_id for v in arena.vehicles.values()
                             if v.entity_id not in (observer.entity_id, cloaked.entity_id,
                                                    unspotted.entity_id, phased.entity_id))
        self.assertIn(visible_enemy, local.markers)

        # Ending time stop while cloaked keeps the concealed enemy parked on wire.
        phased.mad_cloaked = True
        phased.pose = Pose((55., 2., 77.), .4)
        arena.emit('time_stop_end', phased.entity_id, position=phased.pose.position,
                   aborted=False, retired_traces=(), live_traces=(), missed_destructions=())
        wire = battle.event_messages(arena, arena.players[1], arena.drain_events())
        parked = battle.chameleon_pose(phased.pose)
        expected = b'\x14' + struct.pack('<III6f', phased.entity_id, arena.space_id, 0,
                                         *parked.position, parked.roll, parked.pitch, parked.yaw)
        self.assertIn(expected, wire)

    def test_mode_rules_hooks_called_for_spawn_step_and_damage(self):
        from solbreaker.mode_rules import ModeRules

        class FakeRules:
            def __init__(self):
                self.spawns = []
                self.steps = []
                self.damages = []

            def on_spawn(self, arena, vehicle, *, now):
                self.spawns.append((vehicle.entity_id, now))

            def on_step(self, arena, dt, now):
                self.steps.append((dt, now))

            def on_damage(self, arena, target, amount, source, now, *, shell_hit=True):
                self.damages.append((target.entity_id, amount, source, now, shell_hit))

        arena = self.arena(2)
        fake = FakeRules()
        self.assertIsInstance(fake, ModeRules)
        arena.mode_rules = [fake]
        arena.started = True
        arena.last_tick = 10.
        arena.simulation_time = 10.

        # on_spawn via add_player
        new_id = arena.sense_rules.add_player(dict(id=99, nickname='HookTest'), None)
        self.assertEqual([eid for eid, _ in fake.spawns], [new_id])

        # on_step via Arena.step -> _fixed_step
        arena.step(10. + arena.STEP)
        self.assertEqual(len(fake.steps), 1)
        self.assertAlmostEqual(fake.steps[0][0], arena.STEP)

        # on_damage via _damage_health
        vehicles = list(arena.vehicles.values())
        shooter, target = vehicles[0], vehicles[1]
        target.health = target.max_health = 500
        dealt = arena._damage_health(target, 120, shooter.entity_id, 11., shell_hit=True)
        self.assertEqual(dealt, 120)
        self.assertEqual(fake.damages, [(target.entity_id, 120, shooter.entity_id, 11., True)])
