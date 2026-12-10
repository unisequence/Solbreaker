"""Initial account sync can yield without replying to a stale session."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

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
