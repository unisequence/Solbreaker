"""Regressions for issues #25 (AE Phase I tracks, Waffen F1.0 gun) and #27 (stat presets)."""
import unittest
from types import SimpleNamespace

from solbreaker import sandbox
from solbreaker.arena import Arena


class PresetRegressionTests(unittest.TestCase):
    def test_sandbox_preset_requires_sandbox_enabled(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        preset = tuple(100 for _ in sandbox.TANK_STAT_NAMES)
        arena_off = Arena(
            [dict(id=1, nickname='Pilot', sandbox_preset=preset)],
            b'', terrain, now=1., sandbox_enabled=False,
        )
        v_off = arena_off.vehicle_for(1)
        self.assertFalse(v_off.sandbox_fast_reload)
        self.assertEqual(v_off.max_health, 280)

        arena_on = Arena(
            [dict(id=1, nickname='Pilot', sandbox_preset=preset)],
            b'', terrain, now=1., sandbox_enabled=True,
        )
        v_on = arena_on.vehicle_for(1)
        self.assertTrue(v_on.sandbox_fast_reload)
        self.assertAlmostEqual(v_on.sandbox_reload_override, 0.5)
        self.assertAlmostEqual(v_on.reload_total, 0.5)
        self.assertTrue(v_on.sandbox_boost)
        self.assertEqual(v_on.sandbox_boost_strength, 100)
        self.assertEqual(v_on.sandbox_stats[sandbox.STAT_HEALTH], 100)
        self.assertEqual(v_on.sandbox_stats[sandbox.STAT_DAMAGE], 100)
        self.assertEqual(v_on.max_health, 560)

    def test_sandbox_preset_applies_in_shared_room_arena_when_sandbox_enabled(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        preset = tuple(100 if i in (sandbox.STAT_RELOAD, sandbox.STAT_HEALTH, sandbox.STAT_DAMAGE) else 0
                       for i in range(len(sandbox.TANK_STAT_NAMES)))
        arena = Arena(
            [dict(id=1, nickname='Host', team=1, sandbox_preset=preset),
             dict(id=2, nickname='Guest', team=2)],
            b'', terrain, now=1., solo=False, sandbox_enabled=True,
        )
        host = arena.vehicle_for(1)
        guest = arena.vehicle_for(2)
        self.assertTrue(host.sandbox_fast_reload)
        self.assertAlmostEqual(host.reload_total, 0.5)
        self.assertEqual(host.max_health, 560)
        self.assertFalse(guest.sandbox_fast_reload)
        self.assertEqual(guest.max_health, 280)


if __name__ == '__main__':
    unittest.main()
