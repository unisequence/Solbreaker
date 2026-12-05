import os
import pickle
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from solbreaker import battle
from solbreaker.arena import Arena
from solbreaker.arena_owner import Command
from solbreaker.arena_owner_game import GameArenaHandler, SenseJoin, snapshot
from solbreaker.bot_roster import BotVehicle
from solbreaker.collision import CollisionWorld, Pose
from solbreaker.lobbymap import KEY, MAP_ID, VOTE_CENTERS, VOTE_RADIUS
from solbreaker.results import snapshot as result_snapshot
from solbreaker.sense_leakage.match import Match, MODE, LOBBY_MODE
from solbreaker.training_config import RoomBattleSettings, PROVING_GROUND_KEY
from tests.test_native_physics import QueryAssets, terrain


class SenseArenaTests(TestCase):
    def arena(self, mode=LOBBY_MODE, bots=0, minutes=None):
        rows = [dict(id=1, nickname='One', team=1), dict(id=2, nickname='Two', team=2)]
        if mode == LOBBY_MODE:
            spec = SimpleNamespace(key=KEY, map_id=MAP_ID)
        else:
            spec = SimpleNamespace(key=PROVING_GROUND_KEY, map_id=107)
        counts = {1:1,2:1}
        roster = []
        for i in range(bots):
            team = 1 + i % 2
            roster.append(BotVehicle(team, counts[team], None, None, nickname=f'Bot{i}'))
            counts[team] += 1
        arena = Arena(rows, b'\x11\x01', terrain(), solo=False, now=10., map_spec=spec, room_mode=mode,
                      room_settings=RoomBattleSettings(minutes=minutes), bot_roster=roster)
        self.addCleanup(arena.close)
        for aid in arena.players:
            arena.ready(aid, 10.)
        return arena

    def test_global_sandbox_and_timestop_are_off_in_voting_lobby(self):
        with patch.dict(os.environ, SOLBREAKER_TIME_STOP='1'):
            arena = Arena([dict(id=1, nickname='One', team=1)], b'\x11\x01', terrain(),
                          solo=False, sandbox_enabled=True, room_mode=LOBBY_MODE)
        self.addCleanup(arena.close)
        self.assertFalse(arena.time_stop_enabled)
        self.assertFalse(arena.sandbox_enabled)

    def test_stock_map_ffa_starts_stay_inside_its_playable_rectangle(self):
        spec = SimpleNamespace(key='port', bounds=(100., 500., 600., 1200.),
                               team_spawns=(((108., 551.),), ((589., 1129.),)))
        match = Match('port-round', spec)
        points = {(x, z) for x, z, _ in match.pads}
        self.assertGreater(len(points), 18)
        self.assertTrue(all(100 < x < 600 and 500 < z < 1200 for x,z in points))
        self.assertEqual(Match('port-round', spec).pads, match.pads)
        self.assertTrue(all(xz in points for side in spec.team_spawns for xz in side))

    def test_vote_positions_loaded_and_physical_bots(self):
        arena = self.arena(bots=10)
        actor = arena.vehicle_for(1)
        self.assertEqual(len(arena.sense_rules.vote_positions()), 12)
        self.assertTrue(arena.endless)
        self.assertFalse(arena.sense_match)
        self.assertFalse(arena.sense_abilities)
        self.assertEqual(arena._damage_health(actor, 100000, 0, 11., shell_hit=True), 0)
        self.assertFalse(arena._fire_vehicle(actor, 11.))
        for frame in range(1, 1000):
            arena._fixed_step(10.+frame/60.)
        votes = dict(arena.sense_rules.vote_positions())
        for entity in arena.training_bots:
            x, _, z = votes[-entity]
            self.assertTrue(any((x-u)**2 + (z-v)**2 <= VOTE_RADIUS**2 for u,v in VOTE_CENTERS))
        arena.players[2].loaded = False
        self.assertNotIn(2, dict(arena.sense_rules.vote_positions()))
        self.assertEqual(pickle.loads(snapshot(arena))['sense_votes'], arena.sense_rules.vote_positions())
        arena.finish(now=90.)
        self.assertFalse(arena.results())

    def test_open_slot_then_bot_then_departed_human(self):
        arena = self.arena(MODE, bots=9, minutes=5)
        self.assertEqual(arena.battle_seconds, 300)
        third = dict(id=3, nickname='Three')
        free = arena.sense_rules.bot_slot()
        self.assertNotIn(free, arena.vehicles)
        self.assertEqual(arena.sense_rules.add_player(third, None), free)
        bot = arena.sense_rules.bot_slot()
        old = arena.vehicles[bot]
        old.kills, old.damage = 10, 5000
        # The controller can reserve a particular replaceable seat.
        self.assertEqual(arena.sense_rules.add_player(dict(id=4,nickname='Four'), None, entity_id=bot), bot)
        new = arena.vehicle_for(4)
        self.assertEqual((new.kills, new.damage, new.generation), (0,0,old.generation+1))
        self.assertNotEqual(new.team, old.team)
        self.assertEqual(len(arena.vehicles), 12)
        self.assertEqual(arena.sense_retired_bots[-1].kills,10)
        old_human = arena.vehicle_for(1)
        old_human.damage = 123
        arena.leave(1, 12., reason='leave')
        self.assertEqual(arena.sense_rules.add_player(dict(id=5,nickname='Five'), None),old_human.entity_id)
        arena.finish(now=310.)
        results = {r.account_id:r for r in arena.results()}
        self.assertEqual(results[1].damage,123)
        self.assertEqual(results[5].damage,0)
        report = result_snapshot(arena,1)
        self.assertEqual(next(v['damage'] for v in report['vehicles'] if v['account_id']==1),123)

    def test_lobby_collision_sensors_and_new_body(self):
        fixture = QueryAssets('wall')
        self.addCleanup(fixture.mesh_files.close)
        with patch.dict(os.environ, SOLBREAKER_NATIVE_PHYSICS='0'):
            world = CollisionWorld(fixture, terrain(), vehicles={200:Pose((0.,0.,0.),0.)},
                                   tank_collisions=False)
        self.addCleanup(world.close)
        self.assertIsNotNone(world.add_sense_body(201,fixture,[(0.,0.,0.)]))
        self.assertEqual(world.primary_id,200)
        self.assertEqual(world.target_id,201)
        self.assertFalse(world._contacts(world.poses[200],200,suspension=True))
        self.assertFalse(world._ground_contact_pairs())
        self.assertIsNone(world.training_placement(200,0.,4.,0.,stationary=True))

    def test_owner_admits_new_seat_and_sends_world_roster_to_existing_players(self):
        arena = self.arena()
        base, joined = QueryAssets('flat'), QueryAssets('flat')
        self.addCleanup(base.mesh_files.close)
        self.addCleanup(joined.mesh_files.close)
        base.for_vehicle = lambda game, definition: joined
        joined.definition.weapon = SimpleNamespace(shells=(), ammunition=(), ammo=564, clip=4, reload=6.)
        joined.definition.descriptor = b'\x11\x01'
        joined.prepare = lambda terrain: None
        joined.close = lambda: None
        arena.world = CollisionWorld(base, arena.terrain, vehicles={eid:v.pose for eid,v in arena.vehicles.items()},
                                    tank_collisions=False)
        handler = GameArenaHandler(arena, SimpleNamespace())
        arena.drain_events()
        account = dict(id=3,nickname='Three')
        command = Command('sense_join',11.,3,pickle.dumps(SenseJoin(account, None, {})))
        with patch.object(arena, '_configure_battle_vehicle', side_effect=lambda v, scene: setattr(v,'definition',None)):
            result = handler.apply(command)
        observed = pickle.loads(result.state)
        self.assertIn(3,dict(observed['sense_members']))
        self.assertIn(arena.players[3].vehicle_id,arena.world.bodies)
        self.assertIn(3,handler._joined)
        self.assertEqual({row.account_id for row in result.events}, {1,2})
        vehicle = arena.vehicle_for(3)
        for row in result.events:
            player = arena.players[row.account_id]
            info = battle.vehicle_info(vehicle.entity_id, vehicle.nickname,
                                       battle.viewer_team(arena, player, vehicle.team),
                                       vehicle.account_id, vehicle.descriptor, camouflage=vehicle.camouflage)
            added = battle.arena_update(2, battle.pb_blob(2, battle.pb_blob(1, info)))
            self.assertIn(added, row.body)
            self.assertNotIn(b'TFS1TANK', row.body)

    def test_lobby_rejoin_uses_same_seat_and_refreshes_generation(self):
        arena = self.arena()
        arena.leave(1,11.,reason='leave')
        original = arena.vehicle_for(1)
        incoming = dict(id=1,nickname='Uno')
        self.assertEqual(arena.sense_rules.add_player(incoming,None),original.entity_id)
        self.assertGreater(arena.vehicle_for(1).generation,original.generation)
        self.assertNotIn(1,dict(arena.sense_rules.vote_positions()))
        arena.ready(1,12.)
        self.assertIn(1,dict(arena.sense_rules.vote_positions()))
