"""Initial account sync can yield without replying to a stale session."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from solbreaker.base import BaseEndpoint, Client


class AccountSyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.address = ('127.0.0.1', 21518)
        self.client = Client(key=b'key', session=1)
        self.started = asyncio.Event()
        self.ready = asyncio.Event()
        self.garage = {'vehicles': []}
        self.inventory = {'descriptor': ''}
        self.endpoint = BaseEndpoint.__new__(BaseEndpoint)
        self.endpoint.clients = {self.address: self.client}
        self.endpoint.matchmaking_enabled = True
        self.endpoint.definition = None
        self.endpoint.server = SimpleNamespace(
            manifest={'game': 'test'},
            accounts=SimpleNamespace(store=Mock(inventory=Mock(return_value=self.inventory))))
        self.endpoint.progression = SimpleNamespace(
            needs_reconciliation=lambda account_id: True,
            prepare_login=self.prepare_login)
        self.endpoint._send_account_sync = Mock()

    async def prepare_login(self, account_id):
        self.started.set()
        await self.ready.wait()
        return self.garage

    def test_command_100_preserves_the_native_revision_after_a_battle(self):
        endpoint = self.endpoint
        endpoint.server.accounts.get = Mock(return_value=SimpleNamespace(
            progress={'revision': 18, 'credits': 10}))
        endpoint.send = Mock()
        endpoint.choosing_training_tank = Mock(return_value=False)
        endpoint.garage_bot_rules = Mock(return_value=None)
        endpoint.locked_vehicle_ids = Mock(return_value=set())
        inventory = {'descriptor': '01', 'shells': []}
        for previous, training, expected in ((0, False, None), (17, False, 17),
                                             (18, False, 18), (0, True, 0)):
            with self.subTest(previous=previous, training=training):
                client = Client(key=b'key', session=1, training_hangar_sync=training)
                client.vehicle_locks = {42}
                with patch('solbreaker.base.account_sync_response', return_value=b'') as response:
                    BaseEndpoint._send_account_sync(endpoint, self.address, client, 222,
                                                    previous, inventory, None)
                snapshot = response.call_args.args[1]
                self.assertEqual(snapshot['rev'], 18)
                if expected is None:
                    self.assertNotIn('prevRev', snapshot)
                    self.assertEqual(snapshot['cache']['vehsLock'], {})
                else:
                    self.assertEqual(snapshot['prevRev'], expected)
                    self.assertEqual(snapshot['cache']['vehsLock'], {42: None})
                self.assertEqual(client.account_revision, 18)
                self.assertFalse(client.training_hangar_sync)

    async def test_duplicate_request_waits_for_one_preparation(self):
        self.endpoint._handle_account_sync(self.address, self.client, 222, 0)
        task = self.client.account_sync_task
        await self.started.wait()
        self.endpoint._handle_account_sync(self.address, self.client, 222, 0)
        self.assertIs(self.client.account_sync_task, task)
        self.endpoint._send_account_sync.assert_not_called()
        self.ready.set()
        await task
        self.endpoint._send_account_sync.assert_called_once_with(
            self.address, self.client, 222, 0, self.inventory, self.garage)
        self.assertIsNone(self.client.account_sync_task)

    async def test_replaced_client_does_not_receive_pending_sync(self):
        self.endpoint._handle_account_sync(self.address, self.client, 222, 0)
        task = self.client.account_sync_task
        await self.started.wait()
        self.endpoint.clients[self.address] = Client(key=b'next', session=2)
        self.ready.set()
        await task
        self.endpoint._send_account_sync.assert_not_called()
        self.assertEqual(self.client.account_sync_requests, {})
