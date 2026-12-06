"""Portable native library selection and spawned owner socket transport."""
import asyncio
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from solbreaker.arena_owner import ArenaOwner, AsyncArenaOwner, Command, OwnerError
from solbreaker.owner_channel import FramedChannel, configured_ipc


class EchoHandler:
    def apply(self, command):
        return command.payload, ()

    def close(self):
        pass


class SlowHandler(EchoHandler):
    def __init__(self):
        time.sleep(0.25)

    def apply(self, command):
        time.sleep(0.5)
        return super().apply(command)


class FailingHandler(EchoHandler):
    def apply(self, command):
        raise NameError('failed while refilling the magazine')


def failing_factory():
    raise RuntimeError('failed to build vehicle collision shape')


class NativeWindowsTests(unittest.TestCase):
    def test_socket_transport_is_available_on_windows(self):
        with patch('solbreaker.owner_channel.os.name', 'nt'):
            self.assertEqual(configured_ipc('socket'), 'socket')

    def test_spawned_owner_transfers_socket_handles(self):
        with ArenaOwner(EchoHandler, ipc='socket', timeout=10) as owner:
            result = owner.apply(Command('control', 1., 1, b'\x01\x00'))
            self.assertEqual(result.state, b'\x01\x00')

    def test_startup_reports_the_factory_exception(self):
        for ipc in ('socket', 'queue'):
            with self.subTest(ipc=ipc), self.assertRaisesRegex(
                    OwnerError, 'owner failed to initialize: RuntimeError: failed to build vehicle collision shape'):
                ArenaOwner(failing_factory, ipc=ipc)

    def test_startup_timeout_does_not_extend_command_timeout(self):
        async def run_owner():
            async with await AsyncArenaOwner.create(SlowHandler, timeout=0.15, startup_timeout=5) as owner:
                with self.assertRaisesRegex(OwnerError, 'TimeoutError'):
                    await owner.apply(Command('motion', 1., 1))

        with patch.dict('os.environ', {'SOLBREAKER_OWNER_IPC': 'socket'}):
            asyncio.run(run_owner())

    def test_socket_transport_reports_the_workers_exception(self):
        async def run_owner():
            async with await AsyncArenaOwner.create(FailingHandler, timeout=5) as owner:
                with self.assertRaisesRegex(OwnerError, 'motion: NameError: failed while refilling'):
                    await owner.apply(Command('motion', 1., 1))

        with patch.dict('os.environ', {'SOLBREAKER_OWNER_IPC': 'socket'}):
            asyncio.run(run_owner())

    def test_tcp_fallback_disables_nagle_for_frame_delivery(self):
        fallback = socket._fallback_socketpair
        with patch('solbreaker.owner_channel.socket.socketpair', fallback):
            channel = FramedChannel(max_message=64)
        self.addCleanup(channel.close)
        self.assertEqual(channel.writer.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY), 1)
        channel.put(b'frame', timeout=1)
        self.assertEqual(channel.get(timeout=1), b'frame')
