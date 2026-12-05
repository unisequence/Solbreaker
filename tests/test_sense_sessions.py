from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from solbreaker.client_motion_blur import _lobby_vote_hud
from solbreaker.lobbymap import MAP_ID, VOTE_CENTERS
from solbreaker.map_catalog import WEATHER_MAPS, _SUPPORTED, map_team_capacity
from solbreaker.sense_leakage.session import (
    LOBBY_MODE, MODE, ROTATION_MAPS, Member, SenseSession, SenseSessions,
)


class SenseSessionTests(TestCase):
    def setUp(self):
        self.endpoint = Mock()
        self.endpoint.clients = {}
        self.endpoint.map_catalog = {1: 'karelia', 2: 'desert_train', 6: 'rudniki', MAP_ID: 'lobby'}
        self.endpoint.map_spec_errors = {}
        self.service = SenseSessions(self.endpoint)
        self.member = Member(7, SimpleNamespace(tier=5), None, ())
        self.session = SenseSession(5, 12, {7: self.member})
        self.service.sessions[self.session.id] = self.session
        self.service.membership[7] = self.session
        self.client = SimpleNamespace(account_id=7, phase='account', arena_id=None,
                                      battle_spawned=True, reliable_window_used=0)
        self.endpoint.clients[('local', 1234)] = self.client

    def test_handoff_waits_for_account_and_retirement(self):
        arena = SimpleNamespace(result_id='old', players={}, closed=False, room_mode=MODE)
        self.session.arena = arena
        self.session.destination = (LOBBY_MODE, MAP_ID)
        self.member.account_ready = False
        self.service._advance(self.session, 100.)
        self.endpoint.start_shared.assert_not_called()
        self.service.account_ready(self.client)
        self.service._advance(self.session, 101.)
        self.endpoint.start_shared.assert_not_called()
        arena.closed = True
        self.endpoint.start_shared.return_value = SimpleNamespace(result_id='lobby')
        self.service._advance(self.session, 102.)
        request = self.endpoint.start_shared.call_args
        self.assertEqual(request.args, ([7], [1], MAP_ID))
        self.assertEqual(request.kwargs['room_mode'], LOBBY_MODE)
        self.assertIs(request.kwargs['sense_members'][7], self.member)
        self.assertEqual(sum(request.kwargs['bot_counts']), 11)

    def test_full_session_refuses_late_join_and_queue_starts_another(self):
        self.endpoint.sense_member.side_effect = lambda aid: Member(aid, self.member.definition, None, ())
        self.session.members.update((aid, self.endpoint.sense_member(aid)) for aid in range(8, 19))
        self.assertEqual(len(self.session.members), 12)
        with self.assertRaisesRegex(ValueError, 'no available seat'):
            self.service.join_room(self.session, 19)
        self.assertEqual(self.service.available_seats(5), 12)
        with patch.object(self.service, '_advance'):
            self.service.start_queue(5, ((None, SimpleNamespace(account_id=19)),), 6)
        next_session = self.service.membership[19]
        self.assertIsNot(next_session, self.session)
        self.assertEqual(next_session.bot_target, 12)
        self.assertEqual(self.service.available_seats(5), 11)

    def test_training_room_cannot_start_with_13_tanks(self):
        with self.assertRaisesRegex(ValueError, 'up to 12 battle participants'):
            self.service.start_room(Mock(), [7], (6, 6))
        self.endpoint.start_shared.assert_not_called()

    def test_vote_moves_between_zones_and_removed_bot_vote_expires(self):
        def point(index):
            x, z = VOTE_CENTERS[index]
            return x, 0., z

        arena = SimpleNamespace(result_id='lobby', unique_id=123, training_bots={200: object()},
                                sandbox_enabled=False, players={7: SimpleNamespace(loaded=True)},
                                sense_rules=SimpleNamespace(vote_positions=Mock(return_value=((7, point(0)), (-200, point(2))))))
        self.client.arena_id = arena.result_id
        self.session.arena = arena
        self.session.ballot = (1, 2, 6)
        self.session.vote_deadline = 90.
        with patch('solbreaker.sandbox.lobby_vote_message', return_value=b'vote') as message:
            self.service._announce_votes(self.session, 1.)
            self.assertEqual(message.call_args.args[2:], ((1, 0, 1), 89))
            arena.sense_rules.vote_positions.return_value = ((7, point(1)),)
            arena.training_bots.clear()
            self.service._announce_votes(self.session, 1.)
            self.assertEqual(message.call_args.args[2:], ((0, 1, 0), 89))
            self.assertEqual(self.service._announce_votes(self.session, 90., final=True), 2)
            self.assertEqual(message.call_args.args[2:], ((0, 1, 0), 0))
            self.assertEqual(message.call_args.kwargs, {'winner': 2})

    def test_tied_maps_are_only_drawn_from_leaders(self):
        self.session.ballot = (1, 2, 6)
        self.session.votes = {7: 1, -200: 2}
        with patch('solbreaker.sense_leakage.session.random.choice', return_value=6) as draw:
            self.assertEqual(self.session.winner(), 6)
            draw.assert_called_once_with([2, 6])

    def test_disconnect_keeps_the_seat_through_a_round_boundary(self):
        self.endpoint.RECONNECT_GRACE = 90.
        self.endpoint._transport_loss.return_value = True
        self.endpoint._reconnects.return_value = {7: object()}
        self.session.arena = SimpleNamespace(finished_at=101., room_mode=MODE)
        self.session.destination = (LOBBY_MODE, MAP_ID)
        self.member.in_arena = True
        self.service.dropped(self.client, 'idle timeout', 99.)
        reconnect = SimpleNamespace(account_id=7, phase='account')
        self.assertTrue(self.service.resume_account(reconnect, 108.))
        self.assertIs(self.service.membership[7], self.session)
        self.assertEqual(reconnect.phase, 'account_pending')
        self.assertFalse(self.member.in_arena)
        self.assertFalse(self.member.account_ready)
        self.assertFalse(self.endpoint._reconnects.return_value)
        self.endpoint._claim_reconnect.assert_not_called()
        self.service.account_ready(reconnect)
        self.assertTrue(self.member.account_ready)

    def test_account_bridge_uses_native_waiting_panel_after_lobby(self):
        self.session.arena = SimpleNamespace(room_mode=LOBBY_MODE)
        self.session.destination = (MODE, 6)
        self.member.account_ready = False
        self.client.queue_pending = True
        self.service.account_ready(self.client)
        self.service.account_ready(self.client)
        self.endpoint.sense_wait_for_map.assert_called_once_with(('local', 1234), self.client)

    def test_only_automatic_return_keeps_the_member_for_handoff(self):
        arena = SimpleNamespace(room_mode=LOBBY_MODE, finished_at=0.)
        self.session.arena = arena
        self.session.destination = (MODE, 6)
        self.member.in_arena = self.member.account_ready = True
        self.assertTrue(self.service.returning(self.client, arena, transfer=True))
        self.assertFalse(self.member.in_arena)
        self.assertFalse(self.member.account_ready)
        self.assertIs(self.service.membership[7], self.session)
        self.assertFalse(self.service.returning(self.client, arena, transfer=False))
        self.assertNotIn(7, self.service.membership)

    def test_round_results_keep_the_member_without_opening_the_queue(self):
        arena = SimpleNamespace(room_mode=MODE, finished_at=100.)
        self.session.arena = arena
        self.session.destination = (LOBBY_MODE, MAP_ID)
        self.member.in_arena = self.member.account_ready = True
        self.assertFalse(self.service.returning(self.client, arena, transfer=False))
        self.assertFalse(self.member.in_arena)
        self.assertFalse(self.member.account_ready)
        self.assertIs(self.service.membership[7], self.session)

    def test_rotation_pool_excludes_5v5_maps_and_covers_vote_hud(self):
        skirmish_5v5 = set(range(44, 63))
        weather_ids = {ident for ident, _, _ in WEATHER_MAPS.values()}
        self.assertEqual(len(ROTATION_MAPS), len(set(ROTATION_MAPS)))
        self.assertFalse(skirmish_5v5.intersection(ROTATION_MAPS))
        self.assertFalse(weather_ids.intersection(ROTATION_MAPS))
        self.assertNotIn(100, ROTATION_MAPS)
        self.assertNotIn(MAP_ID, ROTATION_MAPS)
        self.assertTrue(all(map_team_capacity(mid) >= 7 for mid in ROTATION_MAPS))
        self.assertTrue({1, 3, 26, 43, 70, 71, 72, 83, 85, 89, 107} <= set(ROTATION_MAPS))
        self.endpoint.map_catalog = {mid: key for key, mid in _SUPPORTED.items()}
        self.assertEqual(self.service.map_pool(), list(ROTATION_MAPS))
        hud = _lobby_vote_hud()
        pad0 = next(child for child in hud['children'] if child.get('name') == 'Pad0')
        rendered = {child['name'] for child in pad0['children'] if child['name'].startswith('Map')}
        self.assertEqual(rendered, {f'Map{mid}' for mid in ROTATION_MAPS})

    def test_queue_picks_random_first_map_and_ballot_skips_current_map(self):
        self.endpoint.sense_member.side_effect = lambda aid: Member(aid, SimpleNamespace(tier=7), None, ())
        self.endpoint.map_catalog = {1: 'karelia', 9: 'himmelsdorf', 23: 'italy', 44: 'desert_train_02',
                                     60: 'rudniki_01', 70: 'moon', 107: 'solbreaker_proving_ground',
                                     MAP_ID: 'lobby'}
        with patch('solbreaker.sense_leakage.session.random.choice', return_value=70) as draw, \
                patch.object(self.service, '_advance'):
            self.service.start_queue(7, ((None, SimpleNamespace(account_id=42)),))
        draw.assert_called_once_with([1, 9, 23, 70, 107])
        created = self.service.membership[42]
        self.assertEqual(created.destination, (MODE, 70))
        created.arena = SimpleNamespace(map_id=70, players={})
        with patch.object(self.service, '_detach_disconnected'):
            self.service._end_round(created)
        self.assertEqual(len(created.ballot), 3)
        self.assertNotIn(70, created.ballot)
        self.assertTrue(set(created.ballot) <= {1, 9, 23, 107})
