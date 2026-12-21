"""Regression tests for 0.8.0-alpha.2 fixes (#30, #31)."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from solbreaker.arena import Arena
from solbreaker.desktop_depot import DepotDialog, friendly_depot_error
from solbreaker.management import friendly_error


class Alpha2FixesTests(TestCase):
    def test_arena_step_always_runs_at_least_one_step_on_expired_budget(self):
        players = [dict(id=1, nickname='Driver')]
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena(players, b'', terrain, solo=True, now=1., step_budget=0.008)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        # Simulate coarse Windows Python 3.12 GetTickCount64() jumping past the 8 ms
        # cross-process deadline before Arena.step() begins.
        arena.step(1. + arena.STEP * 4, budget=0.)
        self.assertEqual(arena.step_count, 1)
        self.assertEqual(arena.dropped_time, 0.)

    def test_arena_step_owner_relative_budget_executes_multiple_steps(self):
        players = [dict(id=1, nickname='Driver')]
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena(players, b'', terrain, solo=True, now=1., step_budget=0.05)
        self.addCleanup(arena.close)
        arena.ready(1, 1.)
        arena.step(1. + arena.STEP * 3, budget=0.05)
        self.assertEqual(arena.step_count, 3)

    def test_friendly_depot_error_recognizes_region_lock_and_missing_license(self):
        for line in (
            'App 444200 (World of Tanks Blitz) is not available from this account.',
            'Depot download failed : missing license for depot (No subscription)',
        ):
            with self.subTest(line=line):
                hint = friendly_depot_error(line)
                self.assertIsNotNone(hint)
                self.assertIn('Steam', hint)

    def test_friendly_error_avoids_windows_defender_on_linux(self):
        with patch('solbreaker.management.sys.platform', 'linux'):
            linux_msg = friendly_error('Native library missing or incompatible: solbreaker.sim_native')
        self.assertIn('tools/build_native.py', linux_msg)
        self.assertNotIn('Защитник Windows', linux_msg)
        with patch('solbreaker.management.sys.platform', 'win32'):
            win_msg = friendly_error('Native library missing or incompatible: solbreaker.sim_native')
        self.assertIn('Защитник Windows', win_msg)
