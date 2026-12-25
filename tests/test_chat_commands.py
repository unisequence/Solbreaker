"""Tests for battle chat slash commands and hashed secret codes."""
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from solbreaker import battle_chat, chat_commands, sandbox
from solbreaker.arena import Arena
from solbreaker.arena_owner import Command
from solbreaker.arena_owner_game import GameArenaHandler
from solbreaker.mercury import packed_blob


def _chat_body(text: str, channel: int = battle_chat.COMMON_CHANNEL) -> bytes:
    header = battle_chat.REQUEST_HEADER.pack(1, battle_chat.TEXT_COMMAND, channel, 0, 0, 0)
    return header + packed_blob(text.encode('utf-8')) + packed_blob(b'')


class ChatCommandsTests(unittest.TestCase):
    def _arena(self, *, sandbox_enabled=True, editor=True):
        accounts = [dict(id=1, nickname='Pilot', team=1), dict(id=2, nickname='Peer', team=2)]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.),
                      now=1., solo=False, sandbox_enabled=sandbox_enabled)
        self.addCleanup(arena.close)
        arena.started = True
        for p in arena.players.values():
            p.attached = p.loaded = True
        arena.scenario_editor_allowed = lambda aid: editor and aid == 1
        return arena

    def test_slash_commands_execute_and_validate_arguments(self):
        arena = self._arena()
        vehicle = arena.vehicle_for(1)
        vehicle.health = 100
        vehicle.max_health = 500

        help_reply = chat_commands.execute(arena, 1, '/help')
        self.assertIn('/god', help_reply)
        self.assertIn('/stats', help_reply)
        self.assertNotIn('Чит', help_reply)

        self.assertIn('включено', chat_commands.execute(arena, 1, '/god on'))
        self.assertTrue(vehicle.sandbox_god_mode)
        self.assertEqual(vehicle.health, 500)
        self.assertIn('выключено', chat_commands.execute(arena, 1, '/god off'))
        self.assertFalse(vehicle.sandbox_god_mode)

        vehicle.health = 200
        self.assertIn('восстановлены', chat_commands.execute(arena, 1, '/heal'))
        self.assertEqual(vehicle.health, 500)

        self.assertIn('Boost: 75%', chat_commands.execute(arena, 1, '/stats boost 75'))
        self.assertEqual(vehicle.sandbox_boost_strength, 75)
        self.assertIn('от 0 до 100', chat_commands.execute(arena, 1, '/stats boost 150'))
        self.assertIn('сброшены', chat_commands.execute(arena, 1, '/stats reset'))
        self.assertEqual(vehicle.sandbox_boost_strength, 0)

        # Path traversal in /tank is rejected.
        self.assertIn('Некорректное', chat_commands.execute(arena, 1, '/tank ../etc/passwd'))

        # /ai dispatches to _set_enemy_ai with encoded level + all bit.
        arena.world = Mock()
        with patch.object(arena, '_set_enemy_ai') as set_ai:
            reply = chat_commands.execute(arena, 1, '/ai hard all')
            self.assertIn('hard', reply)
            set_ai.assert_called_once_with(vehicle, 3 | sandbox.AI_APPLY_ALL)
            for command, selection in (('/ai unicum', 8), ('/ai unicum all', 9), ('/ai off all', 4)):
                chat_commands.execute(arena, 1, command)
                set_ai.assert_called_with(vehicle, selection)

    def test_pvp_room_silences_commands_and_never_broadcasts(self):
        arena = self._arena(editor=False)
        endpoint = SimpleNamespace(clients={}, send=Mock(), _report_fault=Mock())
        c1 = SimpleNamespace(account_id=1, arena_id=arena.result_id, phase='battle',
                             battle_spawned=True, reconnect_replay=False,
                             battle_chat_after=0., reliable_window_used=0)
        c2 = SimpleNamespace(account_id=2, arena_id=arena.result_id, phase='battle',
                             battle_spawned=True, reconnect_replay=False,
                             battle_chat_after=0., reliable_window_used=0)
        endpoint.clients[('127.0.0.1', 1)] = c1
        endpoint.clients[('127.0.0.1', 2)] = c2
        chat = battle_chat.BattleChat(endpoint)

        chat.receive(c1, arena, _chat_body('/god on'))
        self.assertFalse(arena.vehicle_for(1).sandbox_god_mode)
        self.assertEqual(len(chat.pending), 0)
        endpoint.send.assert_not_called()

    def test_command_reply_sent_only_to_author_and_not_broadcast(self):
        arena = self._arena(editor=True)
        endpoint = SimpleNamespace(clients={}, send=Mock(), _report_fault=Mock())
        c1 = SimpleNamespace(account_id=1, arena_id=arena.result_id, phase='battle',
                             battle_spawned=True, reconnect_replay=False,
                             battle_chat_after=0., reliable_window_used=0)
        c2 = SimpleNamespace(account_id=2, arena_id=arena.result_id, phase='battle',
                             battle_spawned=True, reconnect_replay=False,
                             battle_chat_after=0., reliable_window_used=0)
        endpoint.clients[('127.0.0.1', 1)] = c1
        endpoint.clients[('127.0.0.1', 2)] = c2
        chat = battle_chat.BattleChat(endpoint)

        chat.receive(c1, arena, _chat_body('/help'))
        self.assertEqual(len(chat.pending), 0)
        endpoint.send.assert_called_once()
        self.assertEqual(endpoint.send.call_args[0][0], ('127.0.0.1', 1))

    def test_secret_code_matches_both_layouts_and_hides_from_chat(self):
        arena = self._arena(editor=True)
        secret_en = 'solbreaker secret test'
        secret_ru = 'ыщдикуфлук ыускуе еуые'  # exact ЙЦУКЕН typing of secret_en
        self.assertEqual(chat_commands.normalize_secret(secret_en),
                         chat_commands.normalize_secret(secret_ru))
        digest = chat_commands.secret_hash(secret_en)
        called = []

        def fake_handler(a, aid):
            called.append(aid)

        with patch.dict(chat_commands.SECRET_HANDLERS, {digest: fake_handler}):
            self.assertEqual(chat_commands.execute(arena, 1, '  SOLBREAKER   SECRET test '), 'Чит активирован')
            self.assertEqual(chat_commands.execute(arena, 1, secret_ru), 'Чит активирован')
            self.assertEqual(called, [1, 1])

    def test_logging_escapes_control_characters(self):
        arena = self._arena(editor=True)
        with self.assertLogs(chat_commands.LOG, level='INFO') as logs:
            chat_commands.execute(arena, 1, '/help \x1b[31m\r\ninjected')
        joined = '\n'.join(logs.output)
        self.assertNotIn('\x1b', joined)
        self.assertIn('\\x1b', joined)

    def test_owner_ipc_chat_command_routes_reply_to_author(self):
        arena = self._arena(editor=True)
        handler = GameArenaHandler(arena, None)
        payload = struct.pack('<I', battle_chat.COMMON_CHANNEL) + b'/help'
        out = handler.apply(Command('chat_command', 2., 1, payload))
        self.assertEqual(len(out.events), 1)
        self.assertEqual(out.events[0].account_id, 1)
