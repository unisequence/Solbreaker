"""Targeted unit tests for container bulk-open cooldown protection (SB-32)."""

import struct
from types import SimpleNamespace
from unittest import TestCase

from solbreaker.base import BaseEndpoint
from solbreaker.containers import BULK_OPEN_COOLDOWN, ContainerOpenGuard, storage_commands


class _FakeProgression:
    def __init__(self, stock):
        self.stock = dict(stock)
        self.bulk_calls = []
        self.single_calls = []

    def _make_drop(self, account_id, kind, count):
        key = (account_id, kind)
        available = self.stock.get(key, 0)
        opened = min(available, count)
        if opened <= 0:
            raise ValueError('No containers left')
        self.stock[key] = available - opened
        return {
            'kind': kind,
            'gold': 100 * opened,
            'credits': 0,
            'free_xp': 0,
            'premium_seconds': 0,
            'vehicle_cds': [],
            'xp_certificates': {},
            'tank_certificates': {},
            'boxes': {},
            'mystery_items': {},
            'charms': {},
            'duplicates': {},
            'reward_text_ru': f'x{opened}',
            'snapshot': {
                'containers': {kind: self.stock[key]},
                'vehicles': [],
                'revision': 1,
            },
        }

    def roll_containers_bulk(self, account_id, kind, max_count=10):
        self.bulk_calls.append((account_id, kind, max_count))
        return self._make_drop(account_id, kind, max_count)

    def roll_container(self, account_id, kind):
        self.single_calls.append((account_id, kind))
        return self._make_drop(account_id, kind, 1)


class ContainerOpenGuardTests(TestCase):
    def test_guard_blocks_within_cooldown_and_isolates_account_and_kind(self):
        now = [100.0]
        guard = ContainerOpenGuard(0.75, clock=lambda: now[0])
        guard.check(1, 'mystic_1')
        guard.record(1, 'mystic_1')

        # Within 0.75s: same (account, kind) is rejected.
        now[0] = 100.25
        with self.assertRaises(ValueError):
            guard.check(1, 'mystic_1')

        # Different chest kind or different account is allowed.
        guard.check(1, 'collect_all')
        guard.check(2, 'mystic_1')

        # Still rejected at +0.74s; rejection must not extend cooldown.
        now[0] = 100.74
        with self.assertRaises(ValueError):
            guard.check(1, 'mystic_1')

        # Allowed once cooldown elapses.
        now[0] = 100.75
        guard.check(1, 'mystic_1')

    def test_rapid_bulk_open_requests_do_not_drain_extra_batches(self):
        now = [500.0]
        events = []
        progression = _FakeProgression({
            (3, 'mystic_1'): 34,
            (3, 'collect_all'): 20,
            (4, 'mystic_1'): 20,
        })
        endpoint = BaseEndpoint.__new__(BaseEndpoint)
        endpoint.progression = progression
        endpoint._container_open_guard = ContainerOpenGuard(BULK_OPEN_COOLDOWN, clock=lambda: now[0])
        endpoint.server = SimpleNamespace(event=lambda name, **kw: events.append((name, kw)))
        endpoint.progression_update = lambda client, **kw: b''

        cmds = storage_commands()
        bulk_mystic = next(raw for raw, val in cmds.items() if val == ('open_bulk', 'mystic_1'))
        bulk_collect = next(raw for raw, val in cmds.items() if val == ('open_bulk', 'collect_all'))
        single_mystic = next(raw for raw, val in cmds.items() if val == ('open', 'mystic_1'))

        client3 = SimpleNamespace(
            phase='account', account_created=True, arena_id=None,
            account_revision=1, account_id=3, chest_receipts={},
        )
        client4 = SimpleNamespace(
            phase='account', account_created=True, arena_id=None,
            account_revision=1, account_id=4, chest_receipts={},
        )

        def req(req_id, payload):
            return struct.pack('<HH', req_id, 126) + payload

        # First bulk open (request 272) succeeds: 34 -> 24.
        r272 = endpoint.open_container(client3, 149, req(272, bulk_mystic), 272)
        self.assertEqual(struct.unpack_from('<Hh', r272, 3), (272, 0))
        self.assertEqual(progression.stock[(3, 'mystic_1')], 24)

        # Rapid duplicate bulk opens at +0.2s and +0.4s (requests 273, 274) are rejected.
        now[0] = 500.20
        r273 = endpoint.open_container(client3, 149, req(273, bulk_mystic), 273)
        self.assertEqual(struct.unpack_from('<Hh', r273, 3), (273, -1))
        self.assertEqual(progression.stock[(3, 'mystic_1')], 24)

        now[0] = 500.40
        r274 = endpoint.open_container(client3, 149, req(274, bulk_mystic), 274)
        self.assertEqual(struct.unpack_from('<Hh', r274, 3), (274, -1))
        self.assertEqual(progression.stock[(3, 'mystic_1')], 24)

        # Single open on the same chest during bulk cooldown is also blocked.
        r274_single = endpoint.open_container(client3, 149, req(275, single_mystic), 275)
        self.assertEqual(struct.unpack_from('<Hh', r274_single, 3), (275, -1))
        self.assertEqual(progression.stock[(3, 'mystic_1')], 24)

        # Exact request_id replay still returns the cached receipt.
        self.assertEqual(endpoint.open_container(client3, 149, req(272, bulk_mystic), 272), r272)
        self.assertEqual(progression.stock[(3, 'mystic_1')], 24)

        # Different chest kind and different account are not blocked.
        r_other_kind = endpoint.open_container(client3, 149, req(276, bulk_collect), 276)
        self.assertEqual(struct.unpack_from('<Hh', r_other_kind, 3), (276, 0))
        self.assertEqual(progression.stock[(3, 'collect_all')], 10)

        r_other_acct = endpoint.open_container(client4, 149, req(277, bulk_mystic), 277)
        self.assertEqual(struct.unpack_from('<Hh', r_other_acct, 3), (277, 0))
        self.assertEqual(progression.stock[(4, 'mystic_1')], 10)

        # After cooldown elapses (+0.8s), next bulk open succeeds: 24 -> 14.
        now[0] = 500.80
        r278 = endpoint.open_container(client3, 149, req(278, bulk_mystic), 278)
        self.assertEqual(struct.unpack_from('<Hh', r278, 3), (278, 0))
        self.assertEqual(progression.stock[(3, 'mystic_1')], 14)

        rejected = [ev for name, ev in events if name == 'container_rejected']
        self.assertEqual([ev['request_id'] for ev in rejected], [273, 274, 275])
