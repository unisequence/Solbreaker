"""Regression tests for Tier XI readiness and unknown-RPC resilience (Blitz 2.0 prep)."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from solbreaker.arena_owner import ArenaOwner, Command, CommandRejected
from solbreaker.base import BaseEndpoint
from solbreaker.battle_setup import validate_slots
from solbreaker.catalog import maps_configuration, supply_credits
from solbreaker.loadouts import CONSUMABLE
from solbreaker.vehicle_data import MAX_VEHICLE_TIER
from solbreaker.workshop.recipe import STATS as WORKSHOP_STATS


class TierXIAndProtocolCompatTests(unittest.TestCase):
    def test_max_tier_is_eleven(self):
        self.assertEqual(MAX_VEHICLE_TIER, 11)
        self.assertEqual(WORKSHOP_STATS['tier'], (1, 11, True))

    def test_battle_setup_accepts_tier_11_and_rejects_12(self):
        # random filter encoding: low nibble 2, bits 4..7 = tier, bits 8..11 = class
        validate_slots((2 | (11 << 4),))
        with self.assertRaises(ValueError):
            validate_slots((2 | (12 << 4),))

    def test_supply_credits_supports_tier_11_table_and_overrides(self):
        table_item = SimpleNamespace(kind=CONSUMABLE, category='potent', extras=(), tag='test_consumable')
        self.assertEqual(supply_credits(table_item, 10), supply_credits(table_item, 11))

        ten_tier_override = SimpleNamespace(
            kind=CONSUMABLE, category='common', tag='override10',
            extras=tuple((f'price/level{t}', t * 100) for t in range(1, 11)),
        )
        self.assertEqual(supply_credits(ten_tier_override, 11), 1000)

        eleven_tier_override = SimpleNamespace(
            kind=CONSUMABLE, category='common', tag='override11',
            extras=tuple((f'price/level{t}', t * 100) for t in range(1, 12)),
        )
        self.assertEqual(supply_credits(eleven_tier_override, 11), 1100)

        with self.assertRaises(ValueError):
            supply_credits(table_item, 12)

    def test_maps_configuration_includes_tier_11(self):
        encoded = maps_configuration('rudniki')
        self.assertIn(bytes(range(1, 12)), encoded)

    def test_unknown_account_command_logs_preview_without_crashing(self):
        events = []
        with tempfile.TemporaryDirectory() as tmp:
            proto = object.__new__(BaseEndpoint)
            proto.server = SimpleNamespace(
                lab=Path(tmp),
                event=lambda name, **kwargs: events.append((name, kwargs)),
            )
            payload = b'\xde\xad\xbe\xef' + b'\x42' * 80
            resp = proto.research_response(77, 99999, kind=149, body=payload, account_id=5)
            self.assertIsInstance(resp, bytes)
            self.assertTrue(resp)
            self.assertEqual(len(events), 1)
            name, fields = events[0]
            self.assertEqual(name, 'unknown_account_command')
            self.assertEqual(fields['command_id'], 99999)
            self.assertEqual(fields['kind'], 149)
            self.assertEqual(fields['account_id'], 5)
            self.assertEqual(fields['size'], len(payload))
            self.assertEqual(fields['payload_preview'], payload[:64].hex())

    def test_inline_owner_mode_runs_in_process_and_enforces_preflight(self):
        closed = []

        class DummyHandler:
            startup_metrics = {'mode': 'inline-test'}

            def preflight(self, command):
                if command.op == 'fire':
                    raise CommandRejected('blocked in preflight')

            def apply(self, command):
                return (b'state:' + command.op.encode(), ())

            def close(self):
                closed.append(True)

        with ArenaOwner(DummyHandler, ipc='inline') as owner:
            self.assertEqual(owner.ipc_backend, 'inline')
            self.assertIsNone(owner._process)
            self.assertEqual(owner.startup_metrics, {'mode': 'inline-test'})
            res = owner.apply(Command('step', 1.0, 0))
            self.assertEqual(res.sequence, 1)
            self.assertEqual(res.state, b'state:step')
            with self.assertRaises(CommandRejected):
                owner.apply(Command('fire', 1.1, 1))
            res2 = owner.apply(Command('step', 1.2, 0))
            self.assertEqual(res2.sequence, 3)
        self.assertEqual(closed, [True])


if __name__ == '__main__':
    unittest.main()
