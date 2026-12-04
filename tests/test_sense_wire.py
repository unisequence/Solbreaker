import struct
from types import SimpleNamespace
from unittest import TestCase

from solbreaker import battle, results, sandbox
from solbreaker.entities import BattleEvent
from solbreaker.sense_leakage.abilities import AbilityLoadouts


class SenseWireTests(TestCase):
    def test_marker_smoothing_is_advertised_on_proving_ground_only(self):
        from solbreaker.training_config import PROVING_GROUND_KEY

        ground = SimpleNamespace(unique_id=123, battle_mode='sense_leakage',
                                 map_spec=SimpleNamespace(key=PROVING_GROUND_KEY))
        other = SimpleNamespace(unique_id=123, battle_mode='sense_leakage',
                                map_spec=SimpleNamespace(key='rudniki'))
        def flags(arena, **options):
            return struct.unpack('<IBI', sandbox.advertisement(arena, **options).split(b'TFS1SBOX')[1])[-1]
        self.assertEqual(flags(ground), sandbox.SMOOTH_GROUND_MARKER)
        self.assertEqual(flags(ground, resume_aim=True), 0x800)
        self.assertEqual(flags(other), 0)

    def test_vote_lobby_exit_does_not_open_native_battle_results(self):
        lobby = SimpleNamespace(vehicles={}, battle_mode='sense_lobby', sense_lobby=True,
                                endless=True, finish_reason='leave')
        player = SimpleNamespace(vehicle_id=200, team=1)
        finished = BattleEvent('period', 0, 0, dict(period=4, seconds=5., winner=0))
        self.assertEqual(battle.event_messages(lobby, player, (finished,)), b'')

    def test_vote_boards_share_the_lobby_token_and_native_map_ids(self):
        arena = SimpleNamespace(unique_id=123, battle_mode='sense_lobby')
        message = sandbox.lobby_vote_message(arena, (23, 8, 2), (0, 3, 18), 4.1)
        advert = sandbox.advertisement(arena)
        self.assertTrue(message.startswith(advert))
        ballot = message[len(advert):].split(b'TFS1ABIL')[1]
        self.assertEqual(struct.unpack('<IIB3I', ballot),
                         (123, 0x564f0005, 3, 23, 8 | 3 << 16, 2 | 18 << 16))
        clear = sandbox.lobby_vote_message(arena, (), (), 0).split(b'TFS1ABIL')[1]
        self.assertEqual(struct.unpack('<IIB3I', clear), (123, 0x564f0000, 3, 0, 0, 0))
        chosen = sandbox.lobby_vote_message(arena, (23, 8, 2), (0, 3, 18), 0, winner=2)
        self.assertEqual(struct.unpack_from('<I', chosen.split(b'TFS1ABIL')[1], 4)[0], 0x564f3000)
        with self.assertRaises(ValueError):
            sandbox.lobby_vote_message(arena, (2, 2, 23), (0, 0, 0), 90)

    def test_only_joint_leaders_draw(self):
        vehicles = {entity: SimpleNamespace(kills=kills, team=entity)
                    for entity, kills in ((7, 12), (8, 12), (9, 0))}
        arena = SimpleNamespace(vehicles=vehicles, battle_mode='sense_leakage')
        report = dict(winner=0, battle_mode='sense_leakage',
                      vehicles=[{'kills': v.kills} for v in vehicles.values()])
        for entity, expected in ((7, 0), (8, 0), (9, 2)):
            viewer = SimpleNamespace(vehicle_id=entity, team=entity)
            self.assertEqual(battle.viewer_winner(arena, viewer, 0), expected)
            self.assertEqual(results._winner(report, {'kills': vehicles[entity].kills}), expected)

    def test_native_results_group_contestants_without_changing_the_outcome(self):
        stats = dict(health=1, max_health=1, shots=1, direct_hits=1, piercings=1,
                     damage=1, damage_received=0, hits_received=0, piercings_received=0,
                     vehicle_type=42, killer=0, credits=0)
        own = dict(stats, name='You', entity_id=200, account_id=10, team=1, kills=1)
        opponent = dict(stats, name='Leader', entity_id=201, account_id=11, team=2, kills=5)
        report = dict(vehicles=[own, opponent], vehicle_id=200, team=1, arena_type=107,
                      winner=2, created=1, duration=600, bonus_type=2, reason='timeout', credits=0)
        normal = results.protobuf(report)
        individual = results.protobuf(dict(report, battle_mode='sense_leakage'))
        for encoded, team in ((normal, 2), (individual, 1)):
            info = battle.pb_blob(1, b'Leader') + battle.pb_int(3, team)
            self.assertIn(battle.pb_blob(201, battle.pb_int(1, 11) + battle.pb_blob(2, info)), encoded)
            public = results._public(dict(opponent, team=team), participant_id=11)
            self.assertIn(battle.pb_blob(301, battle.pb_int(1, 201) + battle.pb_blob(2, public)), encoded)
        self.assertIn(battle.pb_int(6, 2) + battle.pb_int(9, 21), individual)
        self.assertNotIn(battle.pb_int(6, 2) + battle.pb_int(9, 21), normal)
        outcome = battle.pb_int(1, 107) + battle.pb_int(2, 1) + battle.pb_int(3, 2)
        self.assertTrue(individual.startswith(outcome))
        self.assertEqual(opponent['team'], 2)

    def test_owner_snapshot_carries_each_assignment_and_remaining_time(self):
        loadouts = AbilityLoadouts('receipt')
        vehicle = SimpleNamespace(entity_id=207, generation=2, consumables=())
        loadouts.spawn(vehicle)
        arena = SimpleNamespace(battle_mode='sense_leakage', unique_id=123,
                                sense_abilities=loadouts, simulation_time=5.)
        vehicle.consumables[3].activate(4.)
        snapshot = sandbox.ability_slot_snapshot(arena, vehicle)
        payloads = snapshot.split(b'TFS1ABIL')[1:]
        positions = (0x40, 0x41, 0x42, 0xc0, 0xc1)
        self.assertEqual(len(payloads), len(positions))
        for i, (position, payload) in enumerate(zip(positions, payloads)):
            token, slot, state, remaining, count, ident = struct.unpack_from('<IBBHBI', payload)
            installed = vehicle.consumables[3 + i]
            view = installed.state_at(5.)
            self.assertEqual((token, slot, state, remaining, count, ident),
                             (123, position, view.state, view.remaining, 1, installed.spec.ident))
        clears = sandbox.clear_ability_slots(arena).split(b'TFS1ABIL')[1:]
        self.assertEqual([struct.unpack_from('<IBBHB', entry) for entry in clears],
                         [(123, position, 0, 0, 0) for position in positions])

    def test_recipient_sees_personal_kills_against_leading_opponent(self):
        arena = SimpleNamespace(battle_mode='sense_leakage', vehicles={
            eid: SimpleNamespace(team=team, kills=kills)
            for eid, team, kills in ((210, 11, 6), (201, 2, 8), (204, 5, 3))})
        viewer = SimpleNamespace(team=11, vehicle_id=210)
        self.assertEqual([battle.viewer_team(arena, viewer, team) for team in (0, 11, 2, 5)],
                         [0, 1, 2, 2])
        self.assertIn(b'TFS1FRAG' + struct.pack('<II', 6, 8), battle.team_kill_score(arena, viewer))
