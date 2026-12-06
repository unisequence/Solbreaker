"""Shared synthetic physics fixtures and native physics library loader tests."""
from array import array
import math
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from solbreaker.collision import Destructible
from solbreaker.mesh_files import MeshFiles
from solbreaker.native_physics import height_grid, library_path, load_library
from solbreaker.physics_proxy import vehicle_proxies
from solbreaker.terrain import MapTerrain


def box(low, high):
    return np.asarray([(x, y, z) for x in (low[0], high[0])
        for y in (low[1], high[1]) for z in (low[2], high[2])], dtype=float)


FACES = np.asarray(((0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5),
    (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)), dtype=np.int32)
LIBRARY = Path(__file__).resolve().parents[1]/'solbreaker/native/physics_core'/(
    'solbreaker_physics_core.dll' if os.name == 'nt' else 'libsolbreaker_physics_core.so')


class QueryAssets:
    def __init__(self, scenario):
        self.mesh_files = MeshFiles()
        self.vertices = np.empty((0, 3))
        self.triangles = np.empty((0, 3), dtype=np.int32)
        if scenario in ('wall', 'rock'):
            self.vertices = box((-5., 0., 4.), (5., 3. if scenario == 'wall' else .2, 4.25))
            self.triangles = FACES
        self.destructibles = {}
        if scenario == 'prop':
            self.destructibles[7] = Destructible(7, 'prop', 3, 100,
                box((-1., 0., 4.), (1., 2., 5.)), FACES)
        self.tank_shapes = (
            ('hull', box((-.7, .45, -1.8), (.7, 1.5, 1.8))),
            ('chassis_track_L', box((-1.1, 0., -2.), (-.7, .6, 2.))),
            ('chassis_track_R', box((.7, 0., -2.), (1.1, .6, 2.))),
            ('turret', box((-.55, 0., -.7), (.55, .55, .7))))
        self.turret_node = 'turret'
        self.hull_center = (0., .975, 0.)
        self.support, self.max_slope = (1., 2.), math.radians(35)
        self.forward_speed, self.reverse_speed, self.rotation_speed = 20., 8., 1.
        self.bounds = (-100., -100., 100., 100.)
        self.definition = SimpleNamespace(mass=10000.,
            hull=SimpleNamespace(mass=3000.), chassis=SimpleNamespace(mass=3000.),
            turret=SimpleNamespace(mass=1000.), gun=SimpleNamespace(mass=500.),
            engine=SimpleNamespace(mass=1500.), fuel=SimpleNamespace(mass=500.),
            radio=SimpleNamespace(mass=500.), aiming=SimpleNamespace(turret_position=(.3, 1.5, .2)))
        self.contact_proxies = vehicle_proxies(self.tank_shapes, self.turret_node, self.support)

    def prepare_terrain(self, terrain):
        return ()


def terrain():
    result = object.__new__(MapTerrain)
    result.size = 64
    result.MIN = result.MIN_Z = -64.
    result.WIDTH = result.DEPTH = 128.
    result.HEIGHT_MIN, result.HEIGHT = -8., 16.
    result.heights = [32768]*(result.size*result.size)
    return result


class MassModelTests(unittest.TestCase):
    def test_cache_keeps_the_exact_mass_model_at_different_turret_angles(self):
        from solbreaker.mass_properties import VehicleMassModel, from_named_meshes
        from solbreaker.orientation import matrix

        assets = QueryAssets('flat')
        self.addCleanup(assets.mesh_files.close)
        model = VehicleMassModel(assets.definition, assets.tank_shapes, assets.turret_node)
        masses = {'hull': 5500., 'chassis_track_L': 1500., 'chassis_track_R': 1500.,
                  'turret': 1500.}
        for yaw in (0., .32, -1.7, 2.9, 0.):
            with self.subTest(yaw=yaw):
                pivot = np.asarray(assets.definition.aiming.turret_position)
                shapes = tuple((name, vertices @ matrix(yaw).T + pivot
                                if name == assets.turret_node else vertices)
                               for name, vertices in assets.tank_shapes)
                self.assertEqual(model.at_yaw(yaw), from_named_meshes(shapes, masses))
        self.assertIs(model.at_yaw(0.), model.at_yaw(0.))


class NativeLibraryTests(unittest.TestCase):
    def test_height_grid_packs_uint16_from_map_terrain(self):
        t = terrain()
        actual = height_grid(t)
        self.assertIsNotNone(actual)
        self.assertEqual(actual.dtype, np.uint16)
        self.assertEqual(actual.shape, (64 * 64,))
        self.assertIsNone(height_grid(SimpleNamespace(height=lambda x, z: 0.)))

    def test_platform_selection(self):
        with patch('solbreaker.native_physics.sys.platform', 'win32'):
            self.assertEqual(library_path().name, 'solbreaker_physics_core.dll')
        with patch('solbreaker.native_physics.sys.platform', 'linux'):
            self.assertEqual(library_path().name, 'libsolbreaker_physics_core.so')

    def test_missing_library_raises_runtime_error(self):
        with patch('solbreaker.native_physics._LIBRARY', None), \
             patch('solbreaker.native_physics.C.CDLL', side_effect=OSError('missing library')):
            with self.assertRaisesRegex(RuntimeError, 'Missing native physics library'):
                load_library()

    def test_abi_mismatch_raises_runtime_error(self):
        fake = MagicMock()
        fake.solbreaker_unified_abi_sizes.return_value = 0
        with patch('solbreaker.native_physics._LIBRARY', None), \
             patch('solbreaker.native_physics.C.CDLL', return_value=fake):
            with self.assertRaisesRegex(RuntimeError, 'Incompatible native physics ABI'):
                load_library()
