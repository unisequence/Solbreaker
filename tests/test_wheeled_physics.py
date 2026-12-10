"""Unit tests for server-side wheeled vehicle steering and grip physics."""
from types import SimpleNamespace
import unittest

from solbreaker.mobility import (
    WHEELED_LATERAL_GRIP_FACTOR,
    is_wheeled_vehicle,
    wheeled_can_pivot,
    wheeled_steering_scale,
)


class TestWheeledPhysics(unittest.TestCase):
    def test_wheeled_detection(self):
        self.assertTrue(is_wheeled_vehicle(SimpleNamespace(name='F108_Panhard_EBR_105')))
        self.assertTrue(is_wheeled_vehicle(SimpleNamespace(name='F109_AMD_Panhard_178B')))
        self.assertTrue(is_wheeled_vehicle(SimpleNamespace(name='Custom_Wheeled', tags=('lightTank', 'wheeled'))))
        self.assertFalse(is_wheeled_vehicle(SimpleNamespace(name='Bat_Chatillon25t', tags=('mediumTank',))))
        self.assertFalse(is_wheeled_vehicle(None))

    def test_steering_scale_curve(self):
        # Near-zero speed suppresses tracked-style pivot turning without soft-locking
        s0 = wheeled_steering_scale(0.0)
        self.assertAlmostEqual(s0, 0.12, places=3)
        # Moving at medium speed gives agile cornering (>1.0)
        s_mid = wheeled_steering_scale(10.0)
        self.assertAlmostEqual(s_mid, 1.18, places=3)
        # Symmetry for reverse speeds
        self.assertAlmostEqual(wheeled_steering_scale(-10.0), s_mid, places=6)
        # High speed tapers smoothly for stability at 90 km/h
        s_top = wheeled_steering_scale(25.0)
        self.assertAlmostEqual(s_top, 0.85, places=3)
        self.assertGreater(s_mid, s_top)
        self.assertGreater(WHEELED_LATERAL_GRIP_FACTOR, 1.0)

    def test_uk_wheeled_pivot_physics(self):
        concept5 = SimpleNamespace(name='GB120_Concept_No_5')
        ebr105 = SimpleNamespace(name='F108_Panhard_EBR_105')
        self.assertTrue(is_wheeled_vehicle(concept5))
        self.assertTrue(wheeled_can_pivot(concept5))
        self.assertFalse(wheeled_can_pivot(ebr105))
        # UK wheeled MTs pivot in place at 0 km/h and widen their arc at high speed
        self.assertAlmostEqual(wheeled_steering_scale(0.0, can_pivot=True), 0.85, places=3)
        self.assertAlmostEqual(wheeled_steering_scale(8.0, can_pivot=True), 0.95, places=3)
        self.assertAlmostEqual(wheeled_steering_scale(18.0, can_pivot=True), 0.75, places=3)


if __name__ == '__main__':
    unittest.main()
