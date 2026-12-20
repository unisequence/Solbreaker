"""Integration with the private 11.21 vehicle definitions and collision assets."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from solbreaker.armor import MovableArmorStateSnapshot, load_movable_armor_geometry
from solbreaker.collision_scene import CollisionScene
from solbreaker.mass_properties import VehicleMassModel
from solbreaker.module_data import load_module_metadata
from solbreaker.progression import ProgressionService
from solbreaker.storage import AccountStore
from solbreaker.tech_tree import lookup_vehicle

CLIENT = Path(__file__).resolve().parents[1]/'runtime/sense/pilot/client'


@unittest.skipUnless(CLIENT.is_dir(), 'pilot client not present')
class TitanGarageTests(unittest.TestCase):
    def test_grant_select_and_load_all_titans(self):
        with TemporaryDirectory() as temporary:
            store = AccountStore(Path(temporary))
            try:
                service = ProgressionService(store, CLIENT)
                ordinary = ('Oth27_M24_AMX', 'Oth29_A15HW', 'Oth31_T150BP')
                movable = ('Oth28_Sturmfeur_HW', 'Oth30_T54MS', 'Oth44_Charioteer_T',
                           'Oth71_Titan_Strife', 'Oth92_JagdPantherII_Titan', 'Oth98_AMX_50_100_Titan')
                for name in (*ordinary, *movable):
                    with self.subTest(name=name):
                        key = 'other/' + name
                        snapshot = service.grant(1, key)
                        type_cd = lookup_vehicle(CLIENT, 'other', name).type_cd
                        row, = (v for v in snapshot['vehicles'] if v['type_cd'] == type_cd)
                        service.select(1, row['id'])
                        vehicle = service.selected_definition(1)
                        self.assertEqual(vehicle.name, name)
                        self.assertTrue(vehicle.weapon.shells)
                        load_module_metadata(CLIENT, 'other', name, vehicle.configuration)
                        scene = CollisionScene.__new__(CollisionScene)
                        scene._configure_vehicle(CLIENT, vehicle)
                        VehicleMassModel(vehicle, scene.tank_shapes, scene.turret_node)
                        if name == 'Oth92_JagdPantherII_Titan':
                            self.assertIsNone(scene.turret_node)
                        else:
                            self.assertEqual(scene.turret_node, vehicle.turret.geometry)
                        controller = vehicle.armor_states_controller
                        if name in ordinary:
                            self.assertIsNone(controller)
                        else:
                            geometry = load_movable_armor_geometry(CLIENT, 'other', name)
                            self.assertEqual({state.ident for state in controller.states},
                                             {state.ident for state in geometry.states})
                            trigger = 'health' if name == 'Oth28_Sturmfeur_HW' else 'default'
                            self.assertEqual({state.kind for state in controller.states}, {trigger})
                            for active in controller.states:
                                state = MovableArmorStateSnapshot(tuple(
                                    (s.ident, s == active) for s in controller.states))
                                parts = scene.armor._parts_for_query(state)
                                self.assertEqual({p[0] for p in parts}, {
                                    'hull', vehicle.turret.geometry, vehicle.gun.geometry,
                                    'chassis_track_L', 'chassis_track_R'})
            finally:
                store.close()
