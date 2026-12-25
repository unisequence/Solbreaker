from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import yaml

from solbreaker import dvpl
from solbreaker import battle_setup, bot_roster
from solbreaker.arena import Arena
from solbreaker.bot_ai import BotDirector, TrainingBot
from solbreaker.bot_navigation import Navigation
from solbreaker.bot_roster import select_room_bot_roster
from solbreaker.client_battle_setup import _lineup, settings_rows
from solbreaker.client_battle_settings import (ACTIONS, BATTLE_MENU, BOSS_ACTIONS, FORM, _counter_row, _difficulty_row,
                                               _order_settings_rows, extra_resources, upgrade_form)
from solbreaker.client_ui import STRINGS_EN, STRINGS_RU
from solbreaker.mercury import packed_blob
from solbreaker.map_catalog import room_map_spec, room_team_capacity
from solbreaker.native_rooms import NativeRooms, room_options
from solbreaker.rooms import RoomManager
from solbreaker.training_config import BATTLE_MODES, RoomBattleSettings


class TrainingRoomBotsTests(unittest.TestCase):
    def setUp(self):
        clients = {i: SimpleNamespace(account_id=i, account_created=True, phase='account',
                                      arena_id=None) for i in (1, 2)}
        accounts = SimpleNamespace(get=lambda ident: SimpleNamespace(id=ident, nickname=f'Player {ident}'))
        self.endpoint = SimpleNamespace(
            clients=clients, send=Mock(), server=SimpleNamespace(accounts=accounts, event=Mock()),
            definition=SimpleNamespace(descriptor=b'vehicle'), map_catalog={6:'rudniki', 7:'fort'},
            resolve_map_spec=lambda _ident: SimpleNamespace(strategic_points=(object(),)),
            map_spec=SimpleNamespace(map_id=6), arenas={}, start_shared=Mock(
                return_value=SimpleNamespace(result_id='battle')))
        self.endpoint.rooms = RoomManager(self.endpoint)
        self.native = NativeRooms(self.endpoint)

    def create(self, description):
        payload = (struct.pack('<IIHH', 0xFFFF0006, 420, 0, 0x3FF) + packed_blob(b'Training')
                   + packed_blob(description) + struct.pack('<BBI', 0, 1, 1))
        self.native.create(self.endpoint.clients[1], payload)
        return self.endpoint.rooms.current(1)

    def edit(self, description, client=1, *, map_selector=7):
        payload = (struct.pack('<HHB4qB', 300, 406, 4, map_selector, 0, 0, 0, 2)
                   + packed_blob(b'Training') + packed_blob(description))
        self.assertTrue(self.native.command(self.endpoint.clients[client], 149, payload, 300, 406))

    def test_room_and_solo_bot_controls_share_the_same_visual_shape(self):
        solo = _counter_row('LocalAllies', 'Local/BattleSettings/Allies', 'localAllies',
                            'LocalAllyLess', 'LocalAllyMore')
        room = _counter_row('LocalRoomBots1', 'Local/BattleSettings/Allies', 'roomBots1',
                            'LocalRoomBots1Less', 'LocalRoomBots1More', conditional=False)
        self.assertEqual(solo['children'][0], room['children'][0])
        solo_buttons = solo['children'][1]['children'][0]['children']
        room_buttons = room['children'][1]['children'][0]['children']
        self.assertEqual([button['size'] for button in solo_buttons],
                         [button['size'] for button in room_buttons])
        solo_difficulty = _difficulty_row('LocalDifficulty', 'localDifficulty', 'Solo')
        room_difficulty = _difficulty_row('LocalRoomDifficulty', 'roomDifficulty', 'Room',
                                          conditional=False)
        self.assertEqual(solo_difficulty['children'][0], room_difficulty['children'][0])
        self.assertEqual(solo_difficulty['children'][1]['children'][0]['children'][0]['size'],
                         room_difficulty['children'][1]['children'][0]['children'][0]['size'])

    def test_room_and_solo_forms_share_presets_and_lineup_position(self):
        presets, solo_lineup, room_lineup = settings_rows()
        self.assertEqual([row['children'][0]['components']['UITextComponent']['text']
                          for row in (presets, solo_lineup, room_lineup)],
                         ['Local/SbSetupPresets', 'Local/SbSetupLineup', 'Local/SbSetupLineup'])
        self.assertEqual(presets['bindings'], [['visible', 'true']])
        self.assertEqual(solo_lineup['bindings'], [['visible', 'localBotSetup']])
        self.assertEqual(room_lineup['bindings'], [['visible', 'not localBotSetup']])

    def test_lineup_page_has_eight_slots_and_clickable_navigation(self):
        dialog = _lineup()
        controls = {node['name']: node for node in dialog['children'][1]['children']}
        self.assertEqual([name for name in controls if name.startswith('Slot')],
                         [f'Slot{index:02}' for index in range(8)])
        for name, command in (('PrevPage', '117'), ('NextPage', '118')):
            action, = (node for node in controls[name]['children'] if node.get('name') == 'Action')
            self.assertTrue(action['input'])
            self.assertEqual(action['children'][-1]['text'], command)
        self.assertLess(controls['Slot07']['position'][1] + controls['Slot07']['size'][1],
                        controls['Close']['position'][1])

    def test_room_and_solo_common_tiles_have_one_order(self):
        names = ['Password', 'LocalRoomTeams', 'Map', 'LocalRoomAmmo', 'LocalRules',
                 'SolRoomLineupRow', 'Description', 'LocalEnemies', 'SolSetupPresetRow',
                 'LocalRoomDuration', 'Title', 'LocalRoomLives', 'LocalDifficulty',
                 'SolSetupLineupRow', 'LocalAllies']
        container = {'name': 'scrollContainerControl',
                     'children': [{'name': name} for name in names]}
        _order_settings_rows({'children': [container]})
        ordered = [row['name'] for row in container['children']]
        self.assertEqual(ordered[:14], [
            'Title', 'Description', 'SolSetupPresetRow', 'SolSetupLineupRow',
            'SolRoomLineupRow', 'Map', 'LocalAllies', 'LocalEnemies',
            'LocalDifficulty', 'LocalRules', 'LocalRoomDuration', 'LocalRoomLives',
            'LocalRoomAmmo', 'LocalRoomTeams'])
        self.assertEqual(ordered[-1], 'Password')

    def test_solo_team_size_action_serializes_the_15v15_counts(self):
        actions = dvpl.decode(extra_resources()[ACTIONS]).decode()
        self.assertIn('ChangeData(localAllies, 14)', actions)
        self.assertIn('ChangeData(localEnemies, 15)', actions)
        self.assertIn('/" + str(localLargeTeams)', actions)
        self.assertIn('int((localFlags % 256) / 4) - 1', actions)

    def test_big_boss_room_advertises_the_default_round_length(self):
        room = self.create(b'[mode big_boss] [notes] Boss')
        self.assertEqual(self.native.settings(room)['roundLength'], 1200)
        self.assertEqual(self.native.listing(room)[1][12], 1200)

    def test_room_creation_accepts_bot_counts_and_only_needs_ready_humans(self):
        room = self.create(b'[bots 7:2] Friends')
        self.assertEqual(room.bot_counts, (7, 2))
        self.assertEqual(room.active_bot_counts, (6, 2))
        self.assertEqual(self.native.settings(room)['comment'], '[bots 7:2] [notes] Friends')
        self.assertEqual(self.native.settings(room)['limits'][2]['minCount'], 0)
        self.assertEqual(self.native.listing(room)[1][9], '[bots 7:2] Friends')
        with self.assertRaisesRegex(ValueError, 'ready'):
            self.endpoint.rooms.start(1)
        self.endpoint.rooms.ready(1, True)
        self.endpoint.rooms.start(1)
        self.endpoint.start_shared.assert_called_once_with([1], [1], map_id=6, bot_counts=(6, 2),
                                                         room_settings=RoomBattleSettings())

    def test_large_teams_work_on_full_maps_and_every_room_mode(self):
        room = self.create(b'[room-form] [teams 15] [bots 14:14] [notes] Large room')
        self.assertTrue(room.battle_settings.large_teams)
        self.assertEqual((room.team_capacity, room.battle_capacity), (29, 30))
        self.assertEqual(room.active_bot_counts, (14, 14))
        self.assertEqual(self.native.settings(room)['limits'][2]['maxCount'], (29, 29, 29))
        self.assertIn('[teams 15]', self.native.settings(room)['comment'])
        self.endpoint.rooms.set_map(1, 7)
        for mode in BATTLE_MODES:
            self.assertEqual(room_team_capacity(7, mode, room.battle_settings), 29)
            self.endpoint.rooms.rename(1, room.title, room.description, battle_mode=mode)
            self.assertEqual(room.team_capacity, 29)
        self.endpoint.rooms.rename(1, room.title, room.description, battle_mode='encounter')
        self.endpoint.rooms.join(2, room.id, 2)
        self.endpoint.rooms.ready(1, True)
        self.endpoint.rooms.ready(2, True)
        self.endpoint.rooms.start(1)
        self.endpoint.start_shared.assert_called_once_with(
            [1, 2], [1, 2], map_id=7, bot_counts=(14, 14),
            room_settings=RoomBattleSettings(large_teams=True))

    def test_large_battle_accepts_an_asymmetric_2v28_roster(self):
        room = self.create(b'[room-form] [teams 15] [bots 1:28] [notes] Asymmetric')
        self.assertEqual(room.active_bot_counts, (1, 28))
        self.endpoint.rooms.ready(1, True)
        self.endpoint.rooms.start(1)
        self.endpoint.start_shared.assert_called_once_with(
            [1], [1], map_id=6, bot_counts=(1, 28),
            room_settings=RoomBattleSettings(large_teams=True))

    def test_large_battle_requires_exactly_30_tanks(self):
        room = self.create(b'[room-form] [teams 15] [bots 1:27] [notes] Too small')
        self.endpoint.rooms.ready(1, True)
        with self.assertRaisesRegex(ValueError, 'exactly 30 participants'):
            self.endpoint.rooms.start(1)

    def test_large_battle_clamps_excess_bots_to_30_total(self):
        room = self.create(b'[room-form] [teams 15] [bots 29:29] [notes] Full')
        self.assertEqual(room.active_bot_counts, (14, 15))
        self.assertEqual(1 + sum(room.active_bot_counts), 30)

    def test_large_battle_can_trim_bots_from_the_smaller_team(self):
        manager = self.endpoint.rooms
        room = manager.create(1, bot_counts=(0, 7), battle_settings=RoomBattleSettings(large_teams=True))
        for account in range(2, 30):
            self.endpoint.clients[account] = SimpleNamespace(account_id=account, account_created=True,
                                                             phase='account', arena_id=None)
            manager.join(account, room.id, 1 if account < 29 else 2)
        for account in room.members:
            manager.ready(account, True)

        manager.start(1)

        self.assertEqual(self.endpoint.start_shared.call_args.kwargs['bot_counts'], (0, 1))

    def test_small_5v5_map_rejects_large_team_toggle(self):
        self.endpoint.map_catalog[60] = 'rudniki_01'
        with self.assertRaisesRegex(ValueError, 'unavailable on 5×5 maps'):
            self.endpoint.rooms.create(1, map_id=60,
                battle_settings=RoomBattleSettings(large_teams=True))

    def test_large_spawn_formation_is_wide_and_uses_the_dense_native_base(self):
        @dataclass(frozen=True)
        class Spec:
            bounds: tuple
            team_spawns: tuple

        spec = Spec((-240., -240., 235., 248.), (
            ((99., -140.), (98., -190.), (89., -195.), (103., -124.),
             (114., -123.), (122., -133.), (110., -138.)),
            ((50., 186.), (58., 202.), (43., 208.), (51., 216.), (35., 204.),
             (-144., 189.), (-136., 196.), (-124., 210.), (-130., 202.)),
        ))
        large = room_map_spec(spec, 29)
        self.assertEqual(tuple(map(len, large.team_spawns)), (29, 29))
        for points in large.team_spawns:
            minimum = min(math.dist(point, other) for index, point in enumerate(points)
                          for other in points[index+1:])
            self.assertGreaterEqual(minimum, 14.-1e-9)
            self.assertTrue(all(spec.bounds[0]+10 <= x <= spec.bounds[2]-10
                                and spec.bounds[1]+10 <= z <= spec.bounds[3]-10
                                for x, z in points))
        # The second native team is split into groups of five and four. The
        # 30-tank formation stays around the larger east group instead of
        # being averaged into the empty middle of the map.
        self.assertGreater(sum(x for x, _ in large.team_spawns[1]) / 29, 20.)

    def test_large_spawn_relocation_skips_islands_without_a_patrol_route(self):
        @dataclass(frozen=True)
        class Spec:
            team_spawns: tuple

        navigation = Navigation((0., 0., 26., 2.), [[0.] * 13],
                                [[False, True, True, False, True] + [False] * 8])
        position = (1., 0., 1.)
        first_goal, reachable_goal = (7., 0., 1.), (23., 0., 1.)
        navigation.request(200, position, first_goal)
        navigation.step()
        self.assertIsNone(navigation.searches[200].route)
        arena = Arena.__new__(Arena)
        arena.map_spec = Spec((((1., 1.),), ()))
        arena.training_bots = {200: TrainingBot(200)}
        arena.spawn_slots = {200: (1, 0)}
        pose = SimpleNamespace(position=position, yaw=0.)
        arena.vehicles = {200: SimpleNamespace(entity_id=200, team=1, pose=pose)}
        arena.world = SimpleNamespace(
            poses={200: pose}, relocate_training_body=Mock(),
            training_placement=lambda entity, x, z, yaw, stationary:
                SimpleNamespace(position=(x, 0., z), yaw=yaw))
        arena.bot_director = BotDirector(arena)
        arena.bot_director.patrols[200] = (first_goal, reachable_goal)

        arena._settle_large_team_spawns(navigation)
        navigation.step()

        self.assertEqual(arena.map_spec.team_spawns[0], ((11., 1.),))
        self.assertEqual(navigation.searches[200].goal, navigation.node(reachable_goal))
        self.assertIsNotNone(navigation.searches[200].route)

    def test_large_formation_prefers_turning_room_but_keeps_a_tight_city_fallback(self):
        @dataclass(frozen=True)
        class Spec:
            team_spawns: tuple

        for width, expected in ((11, 17.), (8, 13.)):
            with self.subTest(width=width):
                nav = Navigation((0., 0., 2.*width, 2.), [[0.]*width],
                                 [[True, True] + [False]*(width-2)])
                arena = Arena.__new__(Arena)
                arena.map_spec = Spec((((3., 1.),), ()))
                arena.training_bots = {200: TrainingBot(200)}
                arena.spawn_slots = {200: (1, 0)}
                pose = SimpleNamespace(position=(3., 0., 1.), yaw=0.)
                arena.vehicles = {200: SimpleNamespace(entity_id=200, team=1, pose=pose)}
                arena.world = SimpleNamespace(
                    poses={200:pose, 201:SimpleNamespace(position=(1., 0., 1.))},
                    relocate_training_body=Mock(),
                    training_placement=lambda entity, x, z, yaw, stationary:
                        SimpleNamespace(position=(x, 0., z), yaw=yaw))
                arena._settle_large_team_spawns(nav)
                self.assertEqual(arena.map_spec.team_spawns[0], ((expected, 1.),))

    def test_editing_large_room_back_to_standard_clamps_its_bot_counts(self):
        room = self.create(b'[teams 15] [bots 14:14] Large room')
        self.edit(b'[room-form] [bots 7:7] [notes] Standard room', map_selector=6)
        self.assertEqual(room.team_capacity, 7)
        self.assertEqual(room.active_bot_counts, (6, 7))
        self.assertNotIn('[teams 15]', self.native.settings(room)['comment'])

    def test_room_search_accepts_online_friend_ids(self):
        room = self.create(b'Lobby')
        self.native.reply = Mock()
        payload = struct.pack('<HHB5qB', 300, 524, 5, 0, 1, 3, 4, 5, 1) + packed_blob(b'*')
        client = self.endpoint.clients[2]
        self.assertTrue(self.native.command(client, 149, payload, 300, 524))
        self.native.reply.assert_called_once_with(client, 300, data=[self.native.listing(room)])

    def test_edit_and_join_keep_humans_ahead_of_bots(self):
        room = self.create(b'[bots 7:7] Room')
        self.endpoint.rooms.join(2, room.id, 1)
        self.assertEqual(room.active_bot_counts, (5, 7))
        self.edit(b'[bots 2:3] New notes', client=2)
        self.assertEqual((room.map_id, room.bot_counts), (6, (7, 7)))
        self.edit(b'[bots 2:8] Bad count')
        self.assertEqual((room.map_id, room.bot_counts), (6, (7, 7)))
        self.edit(b'[bots 2:3] New notes')
        self.assertEqual((room.map_id, room.bot_counts, room.description), (7, (2, 3), 'New notes'))
        self.edit(b'Human players only')
        self.assertEqual((room.bot_counts, room.description), ((0, 0), 'Human players only'))

    def test_custom_room_lineup_survives_edit_and_humans_claim_capacity(self):
        custom = battle_setup.RoomLineup(True, (2,)*14)
        room = self.create(custom.tag().encode() + b'[room-form] [bots 2:3] [notes] Room')
        self.assertEqual(room.lineup, custom)
        self.assertEqual(room.bot_counts, (2, 3))
        self.assertEqual(room.active_bot_counts, (6, 7))
        self.endpoint.rooms.join(2, room.id, 1)
        self.assertEqual(room.active_bot_counts, (5, 7))
        self.assertEqual(battle_setup.split_room_lineup(self.native.settings(room)['comment']),
                         ('[bots 2:3] [notes] Room', custom))
        self.assertEqual(self.native.listing(room)[1][9], '[bots 5:7] Room')
        self.edit(b'[room-options] [time 12]', map_selector=0xffffffff)
        self.assertEqual(room.lineup, custom)
        self.endpoint.rooms.ready(1, True)
        self.endpoint.rooms.ready(2, True)
        self.endpoint.rooms.start(1)
        self.endpoint.start_shared.assert_called_once_with(
            [1, 2], [1, 1], map_id=6, bot_counts=(5, 7), room_lineup=custom,
            room_settings=RoomBattleSettings(False, 12))

    def test_map_change_accepts_the_native_tagged_selector(self):
        self.endpoint.map_catalog[101] = 'rudniki_evening'
        room = self.create(b'[bots 7:7] Practice')
        self.edit(b'[room-form] [lives unlimited] [ammo unlimited] [time endless] '
                  b'[bots 7:7] [notes] Practice', map_selector=0xffff0065)
        self.assertEqual(room.map_id, 101)
        self.assertEqual(room.bot_counts, (7, 7))
        self.assertEqual(room.battle_settings, RoomBattleSettings(True, 0, True))
        self.edit(b'[room-options] [time 12]', map_selector=0xffffffff)
        self.assertEqual(room.map_id, 101)

    def test_room_rules_reach_the_shared_arena_and_are_saved_on_edit(self):
        room = self.create(b'[mode gravity] [bots 0:1] Wasteland')
        self.assertEqual((room.battle_mode, room.description), ('gravity', 'Wasteland'))
        self.assertEqual(self.native.settings(room)['comment'], '[mode gravity] [bots 0:1] [notes] Wasteland')
        self.edit(b'[mode elimination] [mode gravity] [bots 0:1] New rules')
        self.assertEqual((room.battle_mode, room.description), ('elimination', 'New rules'))
        self.endpoint.rooms.ready(1, True)
        self.endpoint.rooms.start(1)
        self.endpoint.start_shared.assert_called_once_with(
            [1], [1], map_id=7, bot_counts=(0, 1), room_mode='elimination',
            room_settings=RoomBattleSettings())

    def test_native_room_lives_and_time_survive_edits_and_reach_the_arena(self):
        room = self.create(b'[lives unlimited] [time 12] [bots 0:1] Practice')
        self.assertEqual(room.battle_settings, RoomBattleSettings(True, 12))
        self.assertEqual(self.native.settings(room)['comment'],
                         '[lives unlimited] [time 12] [bots 0:1] [notes] Practice')
        self.assertEqual(self.native.listing(room)[1][9], '[bots 0:1] Practice')
        self.edit(b'[time 61] [lives unlimited]')
        self.assertEqual(room.battle_settings, RoomBattleSettings(True, 12))
        self.edit(b'[room-options] [time endless]')
        self.assertEqual(room.battle_settings, RoomBattleSettings(True, 0))
        self.assertEqual((room.description, room.bot_counts), ('Practice', (0, 1)))
        self.endpoint.rooms.ready(1, True)
        self.endpoint.rooms.start(1)
        self.endpoint.start_shared.assert_called_once_with(
            [1], [1], map_id=7, bot_counts=(0, 1), room_settings=RoomBattleSettings(True, 0))

    def test_room_bot_difficulty_survives_edits_and_reaches_the_arena(self):
        room = self.create(b'[difficulty hard] [bots 0:1] Practice')
        self.assertEqual(room.battle_settings.bot_difficulty, 'hard')
        self.assertEqual(self.native.settings(room)['comment'],
                         '[difficulty hard] [bots 0:1] [notes] Practice')
        self.edit(b'[room-options] [time 12]')
        self.assertEqual(room.battle_settings.bot_difficulty, 'hard')
        self.edit(b'[room-form] [difficulty easy] [bots 0:1] [notes] Practice')
        self.assertEqual(room.battle_settings.bot_difficulty, 'easy')
        self.endpoint.rooms.ready(1, True)
        self.endpoint.rooms.start(1)
        self.endpoint.start_shared.assert_called_once_with(
            [1], [1], map_id=7, bot_counts=(0, 1),
            room_settings=RoomBattleSettings(bot_difficulty='easy'))

    def test_room_bot_difficulty_validation_and_http_description(self):
        with self.assertRaisesRegex(ValueError, 'easy, normal, hard, unicum'):
            room_options('[difficulty impossible] [bots 0:1] Practice')
        room = self.endpoint.rooms.create(1, battle_settings=RoomBattleSettings(bot_difficulty='hard'))
        self.assertEqual(self.endpoint.rooms.describe(room)['bot_difficulty'], 'hard')

    def test_unicum_solo_recipe_and_room_round_trip(self):
        from solbreaker.battle_settings import TITLE, decode, packed_recipe
        from solbreaker.battle_settings_wire import DIFFICULTY_KEYS, RULES_SHIFT
        from solbreaker.bot_ai import DIFFICULTIES
        from solbreaker.client_battle_settings import STRINGS

        self.assertEqual(set(DIFFICULTY_KEYS), set(DIFFICULTIES))
        for index, key in enumerate(('easy', 'normal', 'hard', 'unicum')):
            recipe = decode(TITLE, f'SolbreakerBots/2/14/15/{index}/7/0/10/1/1', 6,
                            self.endpoint.map_catalog)
            self.assertEqual(recipe.difficulty, key)
            packed = packed_recipe(recipe, self.endpoint.map_catalog)
            self.assertEqual(packed % (1 << RULES_SHIFT), 67014 + 100 * index)
        for invalid in ('SolbreakerBots/2/0/1/4/0/0/0/0', 'SolbreakerBots/1/0/1/3/0'):
            with self.assertRaises(ValueError):
                decode(TITLE, invalid, 0, {})
        self.assertEqual(STRINGS['ru']['Unicum'], 'УНИКУМ')
        self.assertEqual(STRINGS['en']['Unicum'], 'UNICUM')
        actions = dvpl.decode(extra_resources()[ACTIONS]).decode()
        self.assertIn('localDifficulty >= 3', actions)
        self.assertIn('roomInitialDifficulty) >= 3', actions)
        room = self.create(b'[difficulty unicum] [bots 0:1] Practice')
        self.assertNotIn('[difficulty ', self.native.settings(room)['comment'])
        self.edit(b'[room-options] [time 12]')
        self.assertEqual(self.endpoint.rooms.describe(room)['bot_difficulty'], 'unicum')
        self.endpoint.rooms.ready(1, True)
        self.endpoint.rooms.start(1)
        self.assertEqual(self.endpoint.start_shared.call_args.kwargs['room_settings'].bot_difficulty, 'unicum')

    def test_full_room_form_can_clear_notes_without_resetting_rules(self):
        room = self.create(b'[mode gravity] [lives unlimited] [time 12] [bots 0:1] Practice')
        self.edit(b'[room-form] [mode gravity] [lives unlimited] [time 12]')
        self.assertEqual((room.description, room.bot_counts), ('', (0, 0)))
        self.assertEqual(room.battle_mode, 'gravity')
        self.assertEqual(room.battle_settings, RoomBattleSettings(True, 12))

    def test_unlimited_ammo_round_trips_and_can_be_disabled(self):
        room = self.create(b'[room-form] [ammo unlimited] [bots 0:1] [notes] Practice')
        self.assertTrue(room.battle_settings.unlimited_ammo)
        self.assertIn('[ammo unlimited]', self.native.settings(room)['comment'])
        self.edit(b'[room-form] [bots 0:1] [notes] Edited with an older client')
        self.assertTrue(room.battle_settings.unlimited_ammo)
        self.edit(b'[room-form] [ammo limited] [bots 0:1] [notes] Practice')
        self.assertFalse(room.battle_settings.unlimited_ammo)

    def test_room_form_counts_are_independent_of_notes(self):
        room = self.create(b'[room-form] [mode gravity] [time endless] [bots 2:3] [notes] [bots 7:7] Notes')
        self.assertEqual((room.bot_counts, room.description), ((2, 3), '[bots 7:7] Notes'))
        self.edit(b'[room-form] [mode gravity] [time endless] [bots 0:1] [notes] [mode gravity] Notes')
        self.assertEqual((room.bot_counts, room.description), ((0, 1), '[mode gravity] Notes'))
        self.edit(b'[room-form] [mode gravity] [time endless] [bots 0:0] [notes]')
        self.assertEqual((room.bot_counts, room.description), ((0, 0), ''))

    def test_small_map_limits_the_combined_team_size(self):
        self.endpoint.map_catalog[60] = 'rudniki_01'
        room = self.endpoint.rooms.create(1, map_id=60, bot_counts=(7, 7))
        self.assertEqual(room.active_bot_counts, (4, 5))
        self.assertEqual(self.native.settings(room)['limits'][1]['maxCount'], (5, 5, 5))

    @staticmethod
    def _tank(name, tier):
        shell = SimpleNamespace(damage=250, penetration=(220, 180))
        weapon = SimpleNamespace(clip=1, burst_count=1, reload=7., pump_reload_times=(),
                                 interval=0., burst_interval=0., shells=(shell,))
        return SimpleNamespace(nation='test', name=name, tier=tier, health=1000, weapon=weapon)

    def test_bot_recipe_uses_free_slots_after_humans(self):
        first, second, third = (self._tank('first', 8), self._tank('second', 9),
                                self._tank('third', 9))
        with patch.object(bot_roster, '_catalog', return_value=()):
            rows = select_room_bot_roster('/unused', first, teams=(1, 1, 2), bot_counts=(1, 2),
                                          seed='game', human_definitions=(first, second, third))
        self.assertEqual([(row.team, row.slot) for row in rows], [(2, 1), (2, 2), (1, 2)])
        self.assertIs(rows[0].definition, second)
        with self.assertRaises(ValueError):
            select_room_bot_roster('/unused', first, teams=(1, 2), bot_counts=(0, 7), seed='game')

    def test_bot_roster_pairs_roles_without_repeating_models(self):
        player = self._tank('player', 8)
        classes = ('heavyTank', 'mediumTank', 'AT-SPG', 'lightTank')
        candidates = [bot_roster._Candidate('test', 'player', 8, classes[0])]
        candidates += [bot_roster._Candidate('test', f'{kind}{i}', 8, kind)
                       for kind in classes for i in range(7)]

        def load(_game, _nation, name, grade):
            definition = self._tank(name, 8)
            definition.grade = grade
            return definition

        with patch.object(bot_roster, '_catalog', return_value=candidates), patch.object(
                bot_roster, '_bot_vehicle', side_effect=load):
            def choose(seed):
                return bot_roster.select_bot_roster('/unused', player, enemies=7, allies=6, seed=seed)

            for seed in range(12):
                one = choose(seed)
                self.assertEqual(one, choose(seed))
                self.assertEqual(len({row.definition.name for row in one}), 13)
                self.assertNotIn('player', {row.definition.name for row in one})
                roles = [Counter(bot_roster._role(row.vehicle_class) for row in one if row.team == side)
                         for side in (1, 2)]
                roles[0]['heavyTank'] += 1
                self.assertEqual(roles[0], roles[1])
                grades = [Counter(row.definition.grade for row in one if row.team == side)
                          for side in (1, 2)]
                self.assertIn(bot_roster.TOP, grades[0])
                self.assertIn(bot_roster.TOP, grades[1])
                self.assertGreater(len(grades[0] | grades[1]), 1)
                self.assertTrue(all(abs(grades[0][i]-grades[1][i]) <= 1 for i in range(3)))
                for side in (1, 2):
                    cls_counts = Counter(row.vehicle_class for row in one if row.team == side)
                    self.assertLessEqual(cls_counts['AT-SPG'], 2)
                    self.assertLessEqual(cls_counts['lightTank'], 2)

            # 15v15 caps TDs and LTs at 3 per team instead of 5 TDs per side.
            large_candidates = [bot_roster._Candidate('test', 'player', 8, classes[0])]
            large_candidates += [bot_roster._Candidate('test', f'{kind}{i}', 8, kind)
                                 for kind in classes for i in range(15)]
            with patch.object(bot_roster, '_catalog', return_value=large_candidates):
                large = bot_roster.select_bot_roster('/unused', player, enemies=15, allies=14, seed=7, capacity=15)
                for side in (1, 2):
                    cls_counts = Counter(row.vehicle_class for row in large if row.team == side)
                    self.assertLessEqual(cls_counts['AT-SPG'], 3)
                    self.assertLessEqual(cls_counts['lightTank'], 3)

    def test_custom_lineup_and_preset_round_trip_together(self):
        from solbreaker.storage import AccountStore
        from solbreaker.training_config import TrainingConfig

        values = (10, 25, 50, 75, 100, 0, 0, 100, 0, 0, 0)
        presets = (battle_setup.Preset(values, True),) + (battle_setup.Preset(),)*3
        slots = (battle_setup.EMPTY, 0x492, 0x43211) + (0,)*10
        setup = battle_setup.BattleSetup(True, 1, slots, presets)
        encoded = setup.encode()
        self.assertEqual(battle_setup.split_description('settings/custom1/' + encoded.hex()),
                         ('settings', setup))
        self.assertEqual(battle_setup.random_filter(slots[1]), (9, 4))
        with self.assertRaises(ValueError):
            battle_setup.BattleSetup(True, 1, (0x5b2,)*13, presets).decode(
                battle_setup.BattleSetup(True, 1, (0x5b2,)*13, presets).encode())
        with tempfile.TemporaryDirectory() as directory:
            store = AccountStore(Path(directory))
            self.addCleanup(store.close)
            config = TrainingConfig(mode='bots')
            account_id = store.db.execute('SELECT id FROM accounts LIMIT 1').fetchone()['id']
            store.save_training_config(account_id, config, setup=setup)
            store.save_training_config(account_id, config)
            self.assertEqual(store.battle_setup(account_id), setup)

    def test_large_room_transmits_last_slot_and_uses_the_configured_counts(self):
        slots = (battle_setup.EMPTY,) * (2 * battle_setup.EXTRA_PER_TEAM - 2) + (0x43211, battle_setup.EMPTY)
        lineup = battle_setup.RoomLineup(True, extra=slots)
        room = self.create(lineup.tag().encode() + b'[room-form] [teams 15] [bots 1:28] [notes] Room')
        self.assertEqual(room.lineup, lineup)
        self.assertEqual(room.active_bot_counts, (1, 28))
        self.assertEqual(room.lineup.team_slots(2, 28, fixed=True), (battle_setup.AUTOMATIC,)*27 + (0x43211,))
        self.assertEqual(battle_setup.split_room_lineup(self.native.settings(room)['comment'])[1], lineup)
        self.endpoint.rooms.ready(1, True)
        self.endpoint.rooms.start(1)
        self.assertEqual(self.endpoint.start_shared.call_args.kwargs['bot_counts'], (1, 28))

    def test_large_solo_uses_the_last_page_and_keeps_the_battle_full(self):
        from solbreaker.storage import AccountStore
        from solbreaker.training_config import TrainingConfig

        extra = (battle_setup.EMPTY,) * (2 * battle_setup.EXTRA_PER_TEAM - 2) + (0x43211, battle_setup.EMPTY)
        profile = battle_setup.BattleSetup(custom=True, extra=extra)
        config = TrainingConfig(mode='bots', allies=1, enemies=28, large_teams=True)
        player = self._tank('player', 8)
        with tempfile.TemporaryDirectory() as directory, patch.object(bot_roster, '_custom_roster') as custom:
            store = AccountStore(Path(directory))
            self.addCleanup(store.close)
            account = store.db.execute('SELECT id FROM accounts LIMIT 1').fetchone()['id']
            store.save_training_config(account, config, setup=profile)
            loaded = store.battle_setup(account)
            prefix = 'SolbreakerBots/2/1/28/1/1/0/-1/0/1/custom1/'
            from solbreaker.native_rooms import room_text
            safe_text = room_text(b'SolbreakerBotSetup', (prefix + loaded.encode().hex()).encode())[1]
            _, decoded = battle_setup.split_description(safe_text)
            bot_roster.custom_bot_roster('/unused', player, decoded, capacity=29, seed=8,
                                         large_counts=(1, 28))
            self.assertEqual(loaded, profile)
            self.assertEqual(custom.call_args.args[2], {1: (0,), 2: (0,)*27 + (0x43211,)})

    def test_custom_lineup_leaves_empty_slots_unfilled(self):
        player = self._tank('player', 8)
        stock = self._tank('random', 9)
        exact = self._tank('custom', 8)
        exact.armor_states_controller = None
        target = SimpleNamespace(installed=True, nation='test', model='custom', vehicle_class='heavyTank')
        setup = battle_setup.BattleSetup(True, 0, (battle_setup.EMPTY,)*6
                                         + (0x492, 0x43211) + (battle_setup.EMPTY,)*5)
        candidate = bot_roster._Candidate('test', 'random', 9, 'lightTank')
        with patch.object(bot_roster, '_catalog', return_value=(candidate,)), patch.object(
                bot_roster, '_bot_vehicle', return_value=stock), patch(
                'solbreaker.practice_catalog.catalog', return_value={0x3211: target}), patch(
                'solbreaker.practice_catalog.definition', return_value=exact) as load, patch.object(
                bot_roster, '_geometry_supported', return_value=True):
            roster = bot_roster.custom_bot_roster('/unused', player, setup, capacity=5, seed=8)
            load.assert_called_once_with(Path('/unused'), target, 4)
        self.assertEqual([(row.team, row.slot, row.definition.name) for row in roster],
                         [(2, 0, 'random'), (2, 1, 'custom')])

    def test_upgrade_adds_hint_and_preserves_existing_locale_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            lab = Path(directory).resolve()
            data = lab/'client/Data'
            description = {'name':'Description', 'children':[
                {'path':'Container/Caption','components':{'UITextComponent':{'text':'old caption'}}},
                {'path':'Container/TextFieldContainer/VerticalBox/Background/TextField/Hint',
                 'components':{'UITextComponent':{'text':'old hint'}}},
            ]}
            rules = {'name':'LocalRules', 'children':[
                {'path':'Caption', 'bindings':[['UITextComponent.text', 'old rules']]}]}
            documents = {FORM:{'Prototypes':[{'name':'Content','children':[description, rules]}]},
                         BATTLE_MENU:{'Prototypes':[{'children':[
                             {'name':'SolTargetAI'}, {'name':'UnrelatedButton'}]}]},
                         STRINGS_EN:{'Solbreaker':'custom name'}, STRINGS_RU:{'Custom':'Рудники'}}
            overrides = {}
            for relative, document in documents.items():
                target = data/relative
                target.parent.mkdir(parents=True, exist_ok=True)
                content = dvpl.encode(yaml.safe_dump(document).encode())
                target.write_bytes(content)
                overrides[relative] = hashlib.sha256(content).hexdigest()
            actions = data/ACTIONS
            actions.write_bytes(dvpl.encode(b'old actions'))
            overrides[ACTIONS] = hashlib.sha256(actions.read_bytes()).hexdigest()
            manifest = {'ui_overrides':overrides, 'battle_settings_ui_version':84}
            (lab/'manifest.json').write_text(json.dumps(manifest))
            updated = upgrade_form(lab, manifest, use_external_source=False)
            self.assertIs(upgrade_form(lab, updated), updated)
            self.assertEqual(updated['room_bot_hint_version'], 1)
            self.assertEqual(yaml.safe_load(dvpl.read(data/STRINGS_EN))['Solbreaker'], 'custom name')
            self.assertEqual(yaml.safe_load(dvpl.read(data/STRINGS_RU))['Custom'], 'Рудники')
            self.assertIn(b'Local/BattleSettings/RoomBotsHint', dvpl.read(data/FORM))
            self.assertIn(b'Local/BattleSettings/Gravity', dvpl.read(data/FORM))
            self.assertIn(b'ChangeData(localRules, modePreview)', dvpl.read(actions))
            self.assertIn(b'localDifficulty >= 3', dvpl.read(actions))
            self.assertEqual(yaml.safe_load(dvpl.read(data/STRINGS_RU))['Local/SbAiUnicum'], 'УНИКУМ')
            menu = dvpl.read(data/BATTLE_MENU)
            self.assertEqual([x['name'] for x in yaml.safe_load(menu)['Prototypes'][0]['children']],
                             ['SolTargetAI', 'UnrelatedButton'])
            for action in (b'SolTarget59', b'SolTarget60'):
                self.assertEqual(menu.count(action), 1)
                self.assertIn(action, dvpl.read(data/BOSS_ACTIONS))
            for relative in (BATTLE_MENU, BOSS_ACTIONS):
                self.assertEqual(updated['ui_overrides'][relative],
                                 hashlib.sha256((data/relative).read_bytes()).hexdigest())
