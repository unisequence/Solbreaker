"""Tests for .sbpack mod/content pack installation, rollback and validation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from solbreaker import dvpl
from solbreaker.packs import (
    PackError,
    build_pack,
    install_pack,
    list_packs,
    uninstall_pack,
)


def _make_fake_lab(root: Path) -> Path:
    client = root / 'client'
    (client / 'Data/XML/item_defs/vehicles/usa').mkdir(parents=True)
    (client / 'Data/Configs/TechTree').mkdir(parents=True)
    (client / 'Data/Strings').mkdir(parents=True)
    (client / 'Data/3d/Tanks/USA/images_pbr').mkdir(parents=True)

    (client / 'Data/XML/item_defs/vehicles/usa/list.xml.dvpl').write_bytes(
        dvpl.encode(b'<root><M103><id>1</id></M103></root>'),
    )
    (client / 'Data/Configs/TechTree/usa_tree.yaml.dvpl').write_bytes(
        dvpl.encode(b'vehicles:\n    M103:\n        position: [9, 2]\n'),
    )
    (client / 'Data/Strings/ru.yaml.dvpl').write_bytes(
        dvpl.encode(b'"M103": "M103"\n'),
    )
    (client / 'Data/3d/Tanks/USA/images_pbr/M103_BC.dx11.dds.dvpl').write_bytes(b'ORIG_M103_BC')
    return root


class PackTests(unittest.TestCase):
    def test_client_overlay_install_and_clean_rollback(self):
        with TemporaryDirectory() as tmp:
            lab = _make_fake_lab(Path(tmp) / 'lab')
            archive = build_pack(
                Path(tmp) / 'skin.sbpack',
                pack_id='m103-skin',
                name='M103 Custom Skin',
                version='1.0.0',
                scope='client',
                files={
                    'Data/3d/Tanks/USA/images_pbr/M103_BC.dx11.dds.dvpl': b'CUSTOM_SKIN_DATA',
                    'Data/3d/Tanks/USA/images_pbr/extra.dds.dvpl': b'EXTRA_FILE',
                },
            )
            rec = install_pack(lab, archive)
            self.assertEqual(rec['id'], 'm103-skin')
            self.assertEqual((lab / 'client/Data/3d/Tanks/USA/images_pbr/M103_BC.dx11.dds.dvpl').read_bytes(), b'CUSTOM_SKIN_DATA')
            self.assertTrue((lab / 'client/Data/3d/Tanks/USA/images_pbr/extra.dds.dvpl').is_file())
            self.assertEqual(len(list_packs(lab)), 1)

            uninstall_pack(lab, 'm103-skin')
            self.assertEqual((lab / 'client/Data/3d/Tanks/USA/images_pbr/M103_BC.dx11.dds.dvpl').read_bytes(), b'ORIG_M103_BC')
            self.assertFalse((lab / 'client/Data/3d/Tanks/USA/images_pbr/extra.dds.dvpl').exists())
            self.assertEqual(list_packs(lab), [])

    def test_two_shared_vehicle_packs_replay_cleanly_on_partial_uninstall(self):
        with TemporaryDirectory() as tmp:
            lab = _make_fake_lab(Path(tmp) / 'lab')
            p1 = build_pack(
                Path(tmp) / 't58.sbpack',
                pack_id='wt-usa-t58',
                name='T58 Heavy',
                version='1.0.0',
                scope='shared',
                files={'Data/3d/Tanks/USA/A_T58.sc2.dvpl': b'SC2_T58'},
                xml_patches=[{
                    'target': 'Data/XML/item_defs/vehicles/usa/list.xml.dvpl',
                    'op': 'upsert_child',
                    'parent': '.',
                    'tag': 'A_T58',
                    'xml': '<A_T58><id>190</id></A_T58>',
                }],
                tech_tree=[{'nation': 'usa', 'tag': 'A_T58', 'tier': 10, 'row': 1}],
                strings={'Data/Strings/ru.yaml.dvpl': {'A_T58': 'T58'}},
            )
            p2 = build_pack(
                Path(tmp) / 't57b.sbpack',
                pack_id='wt-usa-t57b',
                name='T57B Heavy',
                version='1.0.0',
                scope='shared',
                files={'Data/3d/Tanks/USA/A_T57B.sc2.dvpl': b'SC2_T57B'},
                xml_patches=[{
                    'target': 'Data/XML/item_defs/vehicles/usa/list.xml.dvpl',
                    'op': 'upsert_child',
                    'parent': '.',
                    'tag': 'A_T57B',
                    'xml': '<A_T57B><id>191</id></A_T57B>',
                }],
                tech_tree=[{'nation': 'usa', 'tag': 'A_T57B', 'tier': 10, 'row': 3}],
                strings={'Data/Strings/ru.yaml.dvpl': {'A_T57B': 'T57B'}},
            )

            install_pack(lab, p1)
            install_pack(lab, p2)
            root = ET.fromstring(dvpl.read(lab / 'client/Data/XML/item_defs/vehicles/usa/list.xml.dvpl'))
            self.assertIsNotNone(root.find('A_T58'))
            self.assertIsNotNone(root.find('A_T57B'))

            # Remove first pack; second pack must survive intact
            uninstall_pack(lab, 'wt-usa-t58')
            self.assertFalse((lab / 'client/Data/3d/Tanks/USA/A_T58.sc2.dvpl').exists())
            self.assertTrue((lab / 'client/Data/3d/Tanks/USA/A_T57B.sc2.dvpl').is_file())
            root = ET.fromstring(dvpl.read(lab / 'client/Data/XML/item_defs/vehicles/usa/list.xml.dvpl'))
            self.assertIsNone(root.find('A_T58'))
            self.assertIsNotNone(root.find('A_T57B'))
            tt = dvpl.read(lab / 'client/Data/Configs/TechTree/usa_tree.yaml.dvpl').decode('utf-8')
            self.assertNotIn('A_T58:', tt)
            self.assertIn('A_T57B:', tt)

            # Remove second pack; everything returns to original state
            uninstall_pack(lab, 'wt-usa-t57b')
            root = ET.fromstring(dvpl.read(lab / 'client/Data/XML/item_defs/vehicles/usa/list.xml.dvpl'))
            self.assertIsNone(root.find('A_T57B'))
            self.assertIsNotNone(root.find('M103'))
            ru = dvpl.read(lab / 'client/Data/Strings/ru.yaml.dvpl').decode('utf-8')
            self.assertNotIn('A_T57B', ru)
            self.assertIn('"M103": "M103"', ru)

    def test_rejects_traversal_and_checksum_mismatch(self):
        with TemporaryDirectory() as tmp:
            lab = _make_fake_lab(Path(tmp) / 'lab')
            with self.assertRaises(PackError):
                build_pack(
                    Path(tmp) / 'bad.sbpack',
                    pack_id='bad-pack',
                    name='Bad',
                    files={'Data/../evil.txt': b'nope'},
                )
            good = build_pack(
                Path(tmp) / 'tampered.sbpack',
                pack_id='tampered',
                name='Tampered',
                files={'Data/3d/Tanks/USA/x.bin': b'original'},
            )
            # Corrupt file payload without updating manifest sha256
            corrupt = Path(tmp) / 'tampered_corrupt.sbpack'
            with ZipFile(good, 'r') as zin, ZipFile(corrupt, 'w') as zout:
                zout.writestr('manifest.json', zin.read('manifest.json'))
                zout.writestr('Data/3d/Tanks/USA/x.bin', b'corrupted')
            with self.assertRaises(PackError):
                install_pack(lab, corrupt)


if __name__ == '__main__':
    unittest.main()
