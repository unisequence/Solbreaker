"""Tests for procedural internal module volume generation and fire/rack hits."""
import math
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from solbreaker.arena import Arena
from solbreaker.ballistics import BodyState, Impact
from solbreaker.armor import ShotResult
from solbreaker.collision import Pose
from solbreaker.fire import FirePolicy
from solbreaker.internal_geometry import PreparedInternalGeometry
from solbreaker.modules import AmmoRackSpec, EngineSpec, FuelTankSpec
from solbreaker.procedural_internals import (
    DEFAULT_PROCEDURAL_FIRE,
    generate_internal_geometry_from_points,
)
from solbreaker.vehicle_data import Shell, VehicleConfiguration


def _box_cloud(x0, y0, z0, x1, y1, z1, steps=5):
    xs = np.linspace(x0, x1, steps)
    ys = np.linspace(y0, y1, steps)
    zs = np.linspace(z0, z1, steps)
    grid = np.stack(np.meshgrid(xs, ys, zs, indexing='ij'), axis=-1).reshape(-1, 3)
    return grid


def _fake_definition(name='Test_Medium', *, turret_pos=(0., 1.6, 0.2), gun_pos=(0., 0.25, 0.9)):
    return SimpleNamespace(
        nation='ussr',
        name=name,
        configuration=VehicleConfiguration('Chassis_01', 'Turret_01', 'Gun_01', 'Engine_01', 'Fuel_01', 'Radio_01'),
        aiming=SimpleNamespace(turret_position=turret_pos, gun_position=gun_pos),
    )


class ProceduralInternalsTests(TestCase):
    def test_classical_layout_places_engine_rear_ammo_mid_driver_front_and_turret_crew(self):
        defn = _fake_definition('IS-7', turret_pos=(0., 1.6, 0.35), gun_pos=(0., 0.2, 0.9))
        hull = _box_cloud(-1.5, 0.5, -3.2, 1.5, 1.6, 3.2)
        turret = _box_cloud(-1.1, 0.0, -1.2, 1.1, 0.9, 1.1)
        crew = ('crew_commander', 'crew_driver', 'crew_gunner', 'crew_loader_1', 'crew_loader_2')

        model = generate_internal_geometry_from_points(defn, hull, turret, crew_names=crew)
        self.assertIsInstance(model, PreparedInternalGeometry)
        by_key = {(m.name, m.anchor): m for m in model.geometry.meshes}
        self.assertIn(('engine', 'hull'), by_key)
        self.assertIn(('fuel', 'hull'), by_key)
        self.assertIn(('ammo', 'hull'), by_key)
        self.assertIn(('ammo', 'turret'), by_key)
        self.assertIn(('crew_driver', 'hull'), by_key)
        self.assertIn(('crew_commander', 'turret'), by_key)
        self.assertIn(('crew_gunner', 'turret'), by_key)
        self.assertIn(('crew_loader_1', 'turret'), by_key)
        self.assertIn(('crew_loader_2', 'turret'), by_key)

        pose = Pose((0., 0., 0.), 0.)
        # Shot straight into the rear bay hits engine.
        rear_hits = model.volume_segment((0., 1.0, -3.5), (0., 1.0, -1.5), pose)
        self.assertTrue(any(h.mesh == 'engine' for h in rear_hits))
        # Shot into rear side bay hits fuel tank.
        fuel_hits = model.volume_segment((-1.8, 1.0, -2.0), (-0.8, 1.0, -2.0), pose)
        self.assertTrue(any(h.mesh == 'fuel' for h in fuel_hits))
        # Shot into side hull under turret ring hits ammo rack.
        ammo_hits = model.volume_segment((-1.8, 1.0, 0.35), (-0.5, 1.0, 0.35), pose)
        self.assertTrue(any(h.mesh == 'ammo' for h in ammo_hits))
        # Shot into front-left glacis hits driver.
        driver_hits = model.volume_segment((-0.45, 1.0, 3.5), (-0.45, 1.0, 1.4), pose)
        self.assertTrue(any(h.mesh == 'crew_driver' for h in driver_hits))
        # Shot into turret bustle hits turret ammo, respecting turret yaw rotation.
        bustle_hits = model.volume_segment((0., 2.0, -1.2), (0., 2.0, 0.2), pose, turret_yaw=0.)
        self.assertTrue(any(h.mesh == 'ammo' for h in bustle_hits))

    def test_rear_turret_moves_engine_forward_and_ammo_to_rear(self):
        defn = _fake_definition('GB13_FV215b', turret_pos=(0., 1.7, -1.6), gun_pos=(0., 0.25, 0.8))
        hull = _box_cloud(-1.6, 0.5, -3.5, 1.6, 1.7, 3.5)
        turret = _box_cloud(-1.1, 0.0, -1.0, 1.1, 0.9, 1.0)
        model = generate_internal_geometry_from_points(defn, hull, turret, crew_names=('crew_driver', 'crew_commander'))
        pose = Pose((0., 0., 0.), 0.)
        # Engine is in front/mid hull (+Z).
        front_mid_hits = model.volume_segment((0., 1.0, 3.0), (0., 1.0, 0.0), pose)
        self.assertTrue(any(h.mesh == 'engine' for h in front_mid_hits))
        # Ammo sits under the rear turret (-Z).
        rear_side_hits = model.volume_segment((-1.8, 1.0, -1.8), (-0.5, 1.0, -1.8), pose)
        self.assertTrue(any(h.mesh == 'ammo' for h in rear_side_hits))

    def test_casemate_places_all_crew_inside_hull(self):
        defn = _fake_definition('JagdPz_E100', turret_pos=(0., 1.8, -1.4), gun_pos=(0., 0.2, 0.8))
        hull = _box_cloud(-1.7, 0.5, -3.8, 1.7, 2.5, 3.8)
        model = generate_internal_geometry_from_points(
            defn, hull, None, crew_names=('crew_commander', 'crew_driver', 'crew_gunner', 'crew_loader'))
        self.assertTrue(all(m.anchor == 'hull' for m in model.geometry.meshes))
        self.assertEqual({m.name for m in model.geometry.meshes if m.name.startswith('crew_')},
                         {'crew_commander', 'crew_driver', 'crew_gunner', 'crew_loader'})

    def test_soviet_medium_adds_forward_right_fuel_tank(self):
        defn = _fake_definition('R97_Object_140', turret_pos=(0., 1.4, 0.2), gun_pos=(0., 0.2, 0.8))
        hull = _box_cloud(-1.5, 0.4, -3.0, 1.5, 1.4, 3.0)
        turret = _box_cloud(-1.0, 0.0, -0.9, 1.0, 0.8, 0.9)
        model = generate_internal_geometry_from_points(defn, hull, turret, crew_names=('crew_driver',))
        pose = Pose((0., 0., 0.), 0.)
        # Front-right glacis penetration reaches forward fuel tank.
        front_right = model.volume_segment((0.75, 0.9, 3.2), (0.75, 0.9, 1.2), pose)
        self.assertTrue(any(h.mesh == 'fuel' for h in front_right))

    def test_arena_internal_contact_ignites_engine_and_detonates_ammo_rack(self):
        defn = _fake_definition('IS-7', turret_pos=(0., 1.6, 0.35), gun_pos=(0., 0.2, 0.9))
        hull = _box_cloud(-1.5, 0.5, -3.2, 1.5, 1.6, 3.2)
        turret = _box_cloud(-1.1, 0.0, -1.2, 1.1, 0.9, 1.1)
        model = generate_internal_geometry_from_points(defn, hull, turret)

        terrain = SimpleNamespace(height=lambda x, z: 0.)
        arena = Arena([dict(id=1, nickname='Shooter', team=1), dict(id=2, nickname='Target', team=2)],
                      b'', terrain, now=1., solo=False)
        self.addCleanup(arena.close)
        for account in arena.players:
            arena.ready(account, 1.)
        shooter, target = arena.vehicle_for(1), arena.vehicle_for(2)
        target.pose = Pose((0., 0., 0.), 0.)
        engine_spec = EngineSpec(260., 130., 1.0, 1.0, 31)
        rack_spec = AmmoRackSpec(200., 100., 1.0, 32)
        fuel_spec = FuelTankSpec(150., 75., 1.0, 33)
        policy = FirePolicy(
            initial_hp_damage_per_second=target.max_health * DEFAULT_PROCEDURAL_FIRE['hp_fraction_per_second'],
            initial_module_damage_per_second=DEFAULT_PROCEDURAL_FIRE['module_damage_per_second'],
            duration=DEFAULT_PROCEDURAL_FIRE['duration'],
        )
        scene = SimpleNamespace(
            definition=defn,
            internal_geometry=model,
            engine_spec=engine_spec,
            ammo_rack_spec=rack_spec,
            fuel_tank_spec=fuel_spec,
            fire_policy=policy,
            fire_min_damage=1.0,
            crew_specs=None,
            crew_bindings=None,
        )
        arena._configure_engine(target, scene)
        arena._configure_ammo_rack(target, scene)
        arena._configure_fuel_fire(target, scene)
        world = SimpleNamespace(assets_for=lambda eid: scene)
        state = BodyState(target.pose, 0., 0.)
        shell = Shell(1, 122., 400., (250., 250.), 5., 70., 900., 0., 500., damage_devices=250.)

        with patch.object(arena, 'world', world):
            # Rear shot into engine triggers ignition.
            rear_impact = Impact(2., 1, ShotResult('penetrated', None, 400),
                                 (0., 1.0, -3.1), None, (0., 0., 1.),
                                 shooter.entity_id, target.entity_id, shell,
                                 relative_direction=(0., 0., 1.))
            detonated = arena._internal_contact(rear_impact, state, 2.)
            self.assertFalse(detonated)
            self.assertIn(target.entity_id, arena.pending_ignitions)
            arena._start_pending_fire(target)
            self.assertTrue(arena._fire_active(target))

            # Side shot into hull ammo rack with 250 device damage > 200 HP detonates rack.
            side_impact = Impact(2.5, 2, ShotResult('penetrated', None, 400),
                                 (-1.45, 1.0, 0.35), None, (1., 0., 0.),
                                 shooter.entity_id, target.entity_id, shell,
                                 relative_direction=(1., 0., 0.))
            detonated = arena._internal_contact(side_impact, state, 2.5)
            self.assertTrue(detonated)
