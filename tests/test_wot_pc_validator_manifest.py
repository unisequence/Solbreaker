"""Unit tests for wot_pc post-export validator and rollback manifest."""
from pathlib import Path
import tempfile
import unittest

from solbreaker import dvpl
from solbreaker.wot_pc.manifest import InstallManifest
from solbreaker.wot_pc.validator import validate_installed_vehicle


class TestWotPcValidatorAndManifest(unittest.TestCase):
    def test_manifest_tracks_created_modified_and_symlinks_with_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client = root / 'client'
            pinned = root / 'pinned'
            (client / 'Data').mkdir(parents=True)
            pinned.mkdir(parents=True)

            # Existing regular file
            orig = client / 'Data/list.xml.dvpl'
            orig.write_bytes(b'ORIGINAL_LIST')
            # Existing symlink into pinned game dir
            pinned_file = pinned / 'IS.yaml.dvpl'
            pinned_file.write_bytes(b'PINNED_IS_YAML')
            sym = client / 'Data/IS.yaml.dvpl'
            sym.symlink_to(pinned_file)

            m = InstallManifest(client, 'test_branch')
            m.write_bytes(client / 'Data/new_tank.sc2.dvpl', b'NEW_SC2')
            m.write_bytes(orig, b'MODIFIED_LIST')
            m.write_bytes(sym, b'MODIFIED_IS_YAML')
            m.save()

            self.assertTrue((client / 'Data/new_tank.sc2.dvpl').exists())
            self.assertEqual(orig.read_bytes(), b'MODIFIED_LIST')
            self.assertFalse(sym.is_symlink())
            self.assertEqual(pinned_file.read_bytes(), b'PINNED_IS_YAML')

            res = InstallManifest.rollback(client, 'test_branch')
            self.assertEqual(res, {'removed': 1, 'restored': 2})
            self.assertFalse((client / 'Data/new_tank.sc2.dvpl').exists())
            self.assertEqual(orig.read_bytes(), b'ORIGINAL_LIST')
            self.assertTrue(sym.is_symlink())
            self.assertEqual(sym.read_bytes(), b'PINNED_IS_YAML')

    def test_validator_catches_bad_shadow_offset_empty_mechanics_and_missing_parent_yaml_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Path(tmp)
            (client / 'Data/XML/item_defs/vehicles/ussr/components').mkdir(parents=True)
            (client / 'Data/3d/Tanks/Parameters/ussr').mkdir(parents=True)
            (client / 'Data/Configs/TechTree/ussr').mkdir(parents=True)

            (client / 'Data/XML/item_defs/vehicles/ussr/list.xml.dvpl').write_bytes(
                dvpl.encode(b'<root><R999_Test><id>220</id></R999_Test></root>')
            )
            (client / 'Data/XML/item_defs/vehicles/ussr/IS.xml.dvpl').write_bytes(
                dvpl.encode(b'<root><turrets0><t><guns><g><unlocks><vehicle>R999_Test<cost>1</cost></vehicle></unlocks></g></guns></t></turrets0></root>')
            )
            (client / 'Data/Configs/TechTree/ussr/IS.yaml.dvpl').write_bytes(
                dvpl.encode(b'modules:\n    "#vehicle:IS-3":\n        position: [4, 2]\n')
            )
            bad_params = (
                'resourcesPath:\n'
                '    blitzModelPath: "Tanks/USSR/R999_Test.sc2"\n'
                '    collisionMesh: "CollisionMeshes/ussr-R999_Test.sc2"\n'
                '    bigIconPath: "~res:/Gfx/UI/BigTankIcons/ussr-R999_Test"\n'
                '    smallIconPath: "~res:/Gfx/UI/BattleScreenHUD/SmallTankIcons/ussr-R999_Test"\n'
                'shadowDecal:\n'
                '    offset: [0.0, 0.0]\n'
                'mechanics: []\n'
            )
            (client / 'Data/3d/Tanks/Parameters/ussr/R999_Test.yaml.dvpl').write_bytes(
                dvpl.encode(bad_params.encode())
            )

            issues = validate_installed_vehicle(client, 'ussr', 'R999_Test')
            codes = {i.code for i in issues}
            self.assertIn('SHADOW_OFFSET_BAD', codes)
            self.assertIn('EMPTY_MECHANICS', codes)
            self.assertIn('COLLISION_BBOX_MISSING', codes)
            self.assertIn('PARENT_TECHTREE_YAML_MISSING_SLOT', codes)


if __name__ == '__main__':
    unittest.main()
