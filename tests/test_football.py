"""Unit tests for Tank Football stadium map, 3D ball physics, shot kicks and scoring."""
import math
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from solbreaker import sandbox
from solbreaker.arena import Arena
from solbreaker.ballistics import Projectile
from solbreaker.battle_events import event_messages
from solbreaker.collision import Pose
from solbreaker.entities import Vehicle
from solbreaker.football import (
    BallState,
    FootballRules,
    apply_shot_kick,
    check_goal,
    step_ball,
)
from solbreaker.football_map import (
    BALL_RADIUS,
    FIELD_HALF_X,
    FIELD_HALF_Z,
    GOAL_HALF_W,
    KEY,
    MAP_ID,
    NET_HEIGHT,
    SPAWNS,
    WALL_HEIGHT,
    ball_model,
    geometry,
    goal_vfx_model,
)
from solbreaker.map_catalog import MapSpec
from solbreaker.training_config import TrainingConfig


class Pitch:
    key = KEY
    map_id = MAP_ID
    team_spawns = SPAWNS
    spawn = MapSpec.spawn
    yaw = MapSpec.yaw


class FootballTests(unittest.TestCase):
    def _vehicle(self, eid=1, team=1, pos=(0., 0., -30.), yaw=0., speed=0.):
        v = Vehicle(eid, eid, 'T62A', team, b'', Pose(pos, yaw),
                    definition=SimpleNamespace(name='T62A'))
        v.speed = speed
        v.health = v.max_health = 1950
        return v

    def test_stadium_and_ball_assets_build(self):
        objs = geometry()
        self.assertTrue(any(o['name'].startswith('fb_pitch') for o in objs))
        self.assertTrue(any(o['name'].startswith('fb_wall') and o['solid'] for o in objs))
        self.assertTrue(any(o['name'].startswith('fb_goal') and o['solid'] for o in objs))
        sc2, scg = ball_model()
        self.assertGreater(len(sc2), 500)
        self.assertGreater(len(scg), 1000)
        gsc2, gscg = goal_vfx_model()
        self.assertGreater(len(gsc2), 200)
        self.assertGreater(len(gscg), 200)

    def test_jump_boundary_covers_stands_and_leaves_goal_open(self):
        net, = (o for o in geometry() if o.get('collision_only'))
        self.assertTrue(net['solid'])
        vertices = net['vertices']
        self.assertEqual(min(h for _, _, h in vertices), WALL_HEIGHT)
        self.assertEqual(max(h for _, _, h in vertices), NET_HEIGHT)
        edges = [(vertices[tri[i]], vertices[tri[i-1]]) for tri in net['triangles'] for i in range(3)]
        for axis, extent in enumerate((FIELD_HALF_X, FIELD_HALF_Z)):
            for side in (-1, 1):
                for height in (WALL_HEIGHT, NET_HEIGHT):
                    self.assertTrue(any(
                        a[axis] == b[axis] == side * extent and a[2] == b[2] == height
                        and a[1-axis] * b[1-axis] <= 0 for a, b in edges))

    def test_ball_bounces_off_ground_walls_and_corner_bevel(self):
        b = BallState(x=0., y=BALL_RADIUS + 4., z=0., vx=0., vy=-10., vz=0.)
        for _ in range(40):
            step_ball(b, 0.016, ())
        self.assertGreaterEqual(b.y, BALL_RADIUS - 1e-4)

        # East wall bounce
        b = BallState(x=FIELD_HALF_X - BALL_RADIUS + 0.5, y=BALL_RADIUS, z=0., vx=18., vy=0., vz=0.)
        step_ball(b, 0.016, ())
        self.assertLess(b.vx, 0.)
        self.assertLessEqual(b.x, FIELD_HALF_X - BALL_RADIUS + 1e-3)

        # Corner bevel reflection (approaching the 45-deg bevel squarely without hitting side wall first)
        b = BallState(x=FIELD_HALF_X - 5.5, y=BALL_RADIUS, z=FIELD_HALF_Z - 5.5, vx=15., vy=0., vz=15.)
        step_ball(b, 0.016, ())
        self.assertLess(b.vx, 0.)
        self.assertLess(b.vz, 0.)

    def test_tank_ram_and_shot_kick_ball(self):
        v = self._vehicle(pos=(0., 0., -4.0), yaw=0., speed=14.0)
        b = BallState(x=0., y=BALL_RADIUS, z=0., vx=0., vy=0., vz=0.)
        step_ball(b, 0.016, (v,))
        self.assertGreater(b.vz, 5.0)

        # Distant shot straight at the ball
        shooter = self._vehicle(pos=(0., 0., -30.), yaw=0.)
        b2 = BallState(x=0., y=BALL_RADIUS, z=0.)
        self.assertTrue(apply_shot_kick(b2, shooter))
        self.assertGreater(b2.vz, 15.0)
        self.assertGreater(b2.vy, 2.0)

        # Shot aimed sideways misses
        shooter_miss = self._vehicle(pos=(0., 0., -30.), yaw=math.pi / 2)
        b3 = BallState(x=0., y=BALL_RADIUS, z=0.)
        self.assertFalse(apply_shot_kick(b3, shooter_miss))

    def test_goal_detection_and_kickoff_reset(self):
        b = BallState(x=0., y=BALL_RADIUS, z=FIELD_HALF_Z + BALL_RADIUS)
        self.assertEqual(check_goal(b), 1)
        b.z = -(FIELD_HALF_Z + BALL_RADIUS)
        self.assertEqual(check_goal(b), 2)
        b.x = GOAL_HALF_W + 5.
        self.assertEqual(check_goal(b), 0)

        arena = self._arena()
        rules = arena.football_rules
        rules.ball.z = FIELD_HALF_Z + BALL_RADIUS + 0.5
        rules.ball.vz = 5.0
        rules.on_step(arena, 0.016, 1.0)
        self.assertEqual(rules.score, {1: 1, 2: 0})
        self.assertIsNotNone(rules.reset_at)
        events = arena.drain_events()
        for account, score in ((1, (1, 0)), (2, (0, 1))):
            wire = event_messages(arena, arena.players[account], events)
            self.assertIn(b'TFS1FRAG' + struct.pack('<II', *score), wire)
        rules.on_step(arena, 0.016, 3.99)
        self.assertIsNotNone(rules.reset_at)
        rules.on_step(arena, 0.016, 4.)
        self.assertIsNone(rules.reset_at)
        self.assertEqual(rules.ball, BallState(y=BALL_RADIUS))
        self.assertEqual(rules.score, {1: 1, 2: 0})
        self.assertFalse(any(e.kind == 'football_goal' for e in arena.drain_events()))

    def _arena(self, *, bots=False):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        accounts = [dict(id=1, nickname='Home', team=1)]
        training = None
        if bots:
            training = TrainingConfig(mode='bots', map=KEY, enemies=7, allies=6)
        else:
            accounts.append(dict(id=2, nickname='Away', team=2))
        arena = Arena(accounts, b'', terrain, map_spec=Pitch(), now=1.,
                      solo=bots, training=training, sandbox_enabled=True)
        self.addCleanup(arena.close)
        for account in accounts:
            arena.ready(account['id'], 1.)
        arena.drain_events()
        return arena

    def test_live_projectile_kicks_once_and_updates_visual(self):
        arena = self._arena()
        rules = arena.football_rules
        self.assertEqual(rules.ball.y, BALL_RADIUS)
        shooter = arena.vehicle_for(1)
        arena.projectiles[1] = Projectile(1, shooter.entity_id, None, (0., 2., -41.), (0., 0., 840.), 1.)
        # Shell 41 m away must not teleport-kick the ball before arriving
        rules.on_step(arena, arena.STEP, 1.)
        self.assertEqual(rules.ball.vz, 0.)
        # Once the projectile travels through the ball sphere, it kicks once with impact VFX
        arena.projectiles[1].position = (0., 2., 4.)
        rules.on_step(arena, arena.STEP, 1.05)
        speed = rules.ball.vz
        self.assertGreater(speed, 30.)
        self.assertGreater(rules.ball.vy, 0.)
        arena.drain_events()
        rules.on_step(arena, arena.STEP, 1.15)
        self.assertLess(rules.ball.vz, speed)
        events = arena.drain_events()
        visual = next(e.data['cue'].visual for e in events if e.kind == 'sense_media_start')
        self.assertGreater(visual.frames[0].position[2], 0.)
        self.assertGreater(visual.frames[1].position[2], visual.frames[0].position[2])
        arena.projectiles.clear()
        rules.on_step(arena, arena.STEP, 1.25)
        self.assertFalse(rules.seen_projectiles)

    def test_full_bot_roster_uses_field_slots_at_spawn_and_kickoff(self):
        arena = self._arena(bots=True)
        self.assertEqual(len(arena.training_bots), 13)
        self.assertTrue(arena.practice_slots.isdisjoint(arena.training_bots))
        expected = {}
        for eid, (team, slot) in arena.spawn_slots.items():
            x, z = SPAWNS[team - 1][slot]
            expected[eid] = (x, 0., z)
        self.assertEqual(len(set(expected.values())), 14)
        for eid, position in expected.items():
            vehicle = arena.vehicles[eid]
            self.assertEqual(vehicle.pose.position, position)
            vehicle.pose = Pose((0., 0., 0.), 0.)
        arena.football_rules._reset_kickoff(arena, 5.)
        for eid, position in expected.items():
            self.assertEqual(arena.vehicles[eid].pose.position, position)

    def test_lmb_triggers_dash_cooldown_and_ball_strike(self):
        from solbreaker.consumables import GRAVITY_JUMP_SPEC
        from solbreaker.football import DASH_COOLDOWN

        arena = self._arena()
        player = arena.vehicle_for(1)
        # Every player in Tank Football gets the Jump consumable attached
        self.assertTrue(any(c is not None and c.spec == GRAVITY_JUMP_SPEC for c in player.consumables))

        # Place player right behind the ball facing +Z and press LMB (arena.fire)
        player.pose = Pose((0., 0., -8.), 0.)
        player.speed = 0.
        arena.football_rules.ball = BallState(x=0., y=BALL_RADIUS, z=0.)

        t = 1.1
        self.assertTrue(arena.fire(1, t))
        self.assertFalse(arena.projectiles)
        self.assertGreater(player.speed, 15.0)
        self.assertGreater(arena.football_rules.ball.vz, 20.0)
        self.assertGreater(arena.football_rules.ball.vy, 3.0)

        # Immediately pressing LMB again is blocked by dash cooldown
        self.assertFalse(arena.fire(1, t + 0.1))

        # Advance simulation time past DASH_COOLDOWN in normal step increments
        now = t + 0.1
        while arena.simulation_time < arena.football_rules.dash_ready_at[player.entity_id] + 0.05:
            now += 0.1
            arena.step(now)
        self.assertTrue(arena.fire(1, now))

    def test_jump_key_and_three_second_hud_without_sandbox(self):
        arena = self._arena()
        arena.sandbox_enabled = False
        player = arena.vehicle_for(1)
        player.definition = SimpleNamespace(mass=25000.)
        world = Mock(motion={player.entity_id: SimpleNamespace(grounded=True)})
        arena.world = world
        client = SimpleNamespace(account_id=1, battle_spawned=True, reconnect_replay=False,
                                 sandbox_input=None, reliable_window_used=0)
        endpoint = Mock()

        def report(token, sequence, op, now):
            control = sandbox.Control(token, sequence, op, 0, 0, 0., 0., 0.)
            sandbox.receive(endpoint, None, client, arena, sandbox.PREFIX + control.encode() + b'\x01', now)
            return control

        report(0, 0, sandbox.OP_STATE, 1.)
        advert = endpoint.send.call_args.args[-1]
        flags = struct.unpack_from('<I', advert, advert.index(b'TFS1SBOX') + 13)[0]
        self.assertTrue(flags & sandbox.GRAVITY_KEY)
        report(sandbox.token(arena), 1, sandbox.OP_RESTORE_HP, 1.1)
        endpoint.queue_arena_input.assert_not_called()
        jump = report(sandbox.token(arena), 2, sandbox.OP_GRAVITY_JUMP, 1.2)
        endpoint.queue_arena_input.assert_called_once()
        arena.sandbox_control(1, jump)
        arena.sandbox_control(1, jump)
        world.add_flight_velocity.assert_called_once()
        slot = player.consumables[3]
        self.assertEqual(slot.state_at(arena.simulation_time).total, 3)
        self.assertEqual(slot.ready_at, arena.simulation_time + 3.)

    def test_bot_saves_dash_until_in_strike_range_and_facing_ball(self):
        arena = self._arena(bots=True)
        rules = arena.football_rules
        goalie, attacker = sorted(e for e in arena.training_bots if arena.vehicles[e].team == 1)[:2]
        arena.vehicles[goalie].pose = Pose((0., 0., -FIELD_HALF_Z + 22.), 0.)
        bot = arena.vehicles[attacker]
        for distance, yaw in ((16., 0.), (14., 0.), (12., math.pi)):
            bot.pose = Pose((0., 0., -distance), yaw)
            rules.step_bots(arena, 5.)
            self.assertNotIn(attacker, rules.dash_ready_at)
            self.assertEqual(arena.vehicles[goalie].flags, 0)
        bot.pose = Pose((0., 0., -12.), 0.)
        rules.step_bots(arena, 5.1)
        self.assertGreater(rules.ball.vz, 30.)
        self.assertEqual(rules.dash_ready_at[attacker], 7.6)

    def test_football_bots_chase_ball_and_guard_goal_without_shooting(self):
        arena = self._arena(bots=True)
        rules = arena.football_rules
        rules.ball = BallState(x=10., y=BALL_RADIUS, z=0.)

        bot_targets = rules.step_bots(arena, 5.0)
        self.assertEqual(bot_targets, {})
        self.assertFalse(arena.projectiles)
        # Bots actively set movement flags (forward/reverse/left/right) to chase the ball / cover goal
        active_bots = [
            arena.vehicles[eid] for eid in arena.training_bots
            if arena.vehicles[eid].flags != 0
        ]
        self.assertGreaterEqual(len(active_bots), 10)

    def test_stadium_descriptor_is_registered_and_checked_once(self):
        import hashlib
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from solbreaker import dev_map
        from solbreaker.football_map import DESCRIPTOR

        with TemporaryDirectory() as tmp:
            lab = Path(tmp).resolve()
            client = lab / 'client'
            client.mkdir()
            descriptor = lab / DESCRIPTOR
            descriptor.parent.mkdir()
            manifest = {'client': str(client)}
            self.assertEqual(dev_map.dev_map_specs_for_lab(manifest, lab), ())
            resources = {}
            for name in ('scene', 'geometry', 'heightmap'):
                (client / name).write_bytes(name.encode())
                resources[name] = hashlib.sha256(name.encode()).hexdigest()
            descriptor.write_text(json.dumps(dict(format='solbreaker-dev-map/v1', name=KEY,
                base_key=KEY, wire_id=MAP_ID, files=resources, team_spawns=SPAWNS)))
            spec = MapSpec(KEY, MAP_ID, '', '', client, client/'scene', client/'geometry',
                           None, client/'heightmap', None, None, (-190, -190, 190, 190), (), (), '')
            with (patch.object(dev_map, 'load_map_spec', return_value=spec),
                  patch.object(dev_map, '_check_landscape_heightmap')):
                for explicit in (False, True):
                    if explicit:
                        manifest['dev_map_manifests'] = [DESCRIPTOR]
                    loaded, = dev_map.dev_map_specs_for_lab(manifest, lab)
                    self.assertEqual((loaded.key, loaded.map_id, loaded.team_spawns), (KEY, 110, SPAWNS))
                (client/'geometry').write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
                    dev_map.dev_map_specs_for_lab(manifest, lab)

    def test_explicit_stadium_does_not_inherit_gravitizing(self):
        arena = Arena([dict(id=1, nickname='Home')], b'', SimpleNamespace(height=lambda x, z: 0.),
                      map_spec=Pitch(), now=1., solo=True, training=TrainingConfig(
                          mode='bots', battle_mode='gravitizing', map=KEY, enemies=3, allies=2))
        self.addCleanup(arena.close)
        self.assertTrue(arena.football_mode)
        self.assertFalse(arena.gravity_mode)
        self.assertIsNone(arena.uprising)
        self.assertEqual(arena.battle_mode, 'encounter')

    def test_stadium_card_and_gravitizing_battle_use_distinct_routes(self):
        from solbreaker import battle, profile
        from solbreaker.training_config import FOOTBALL_ID, FOOTBALL_QUEUE

        state = {'revision': 1, 'credits': 0}
        inv = {'descriptor': '01', 'shells': []}
        cfg = TrainingConfig(mode='bots', battle_mode='gravitizing', enemies=7, allies=6)
        cache = profile.account_snapshot(None, None, state, inv, proving_ground=True,
                                         bot_rules=cfg.battle_mode)['cache']['gameModes']
        self.assertEqual(FOOTBALL_QUEUE, 42)
        self.assertEqual(cache[42]['description'], profile.FOOTBALL_DESCRIPTION)
        self.assertFalse(cache[42].get('arcadeAbilities'))
        self.assertEqual(cache[7]['arcadeAbilities'], 'gravitizing')
        self.assertEqual(cfg.for_game_mode(7), cfg)
        self.assertEqual(cfg.for_game_mode(42).map_id({FOOTBALL_ID: KEY}), 110)
        for queue, pitch, mode, size in ((42, Pitch(), 1, 6), (7, None, 42, 14)):
            with self.subTest(queue=queue):
                arena = Arena([dict(id=1, nickname='One')], b'', SimpleNamespace(height=lambda x, z: 0.),
                              map_spec=pitch, now=1., solo=True, training=cfg.for_game_mode(queue))
                self.addCleanup(arena.close)
                self.assertEqual(arena.football_mode, queue == FOOTBALL_QUEUE)
                self.assertEqual(arena.gravity_mode, queue == 7)
                self.assertEqual(arena.uprising is not None, queue == 7)
                self.assertEqual(len(arena.vehicles), size)
                p = arena.players[1]
                avatar = battle.create_avatar({'nickname': p.nickname}, p.avatar_id, arena.unique_id,
                                              arena.client_map_id, game_mode=mode)
                payload = battle.initial_messages(arena, p)
                self.assertTrue(payload.startswith(avatar))
                self.assertEqual(b'gravitizing' in payload, queue == 7)

    def test_football_queue_mode_defaults_to_3v3_on_stadium(self):
        from solbreaker.training_config import FOOTBALL_KEY, FOOTBALL_QUEUE
        cfg = TrainingConfig().for_game_mode(FOOTBALL_QUEUE)
        self.assertEqual(cfg.mode, 'bots')
        self.assertEqual(cfg.map, FOOTBALL_KEY)
        self.assertEqual((cfg.enemies, cfg.allies), (3, 2))
        self.assertTrue(cfg.unlimited_lives)
        self.assertEqual(cfg.minutes, 0)


if __name__ == '__main__':
    unittest.main()
