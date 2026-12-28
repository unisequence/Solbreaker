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
    check_pack_compatibility,
    inspect_pack,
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

    def test_shop_image_edits_preserve_live_strings_and_overlapping_packs(self):
        from unittest.mock import patch
        with TemporaryDirectory() as tmp:
            lab = _make_fake_lab(Path(tmp)/'lab')
            (lab/'documents').mkdir()
            (lab/'manifest.json').write_text('{}')
            client = lab/'client'
            locale = 'Data/Strings/ru.yaml.dvpl'
            old = client/locale
            icon = 'Data/SolbreakerShop/3006.webp'
            extra = 'Data/SolbreakerShop/6644.png'
            (client/icon).parent.mkdir()
            (client/icon).write_bytes(b'original')
            mixed = build_pack(Path(tmp)/'mixed.sbpack', pack_id='mixed', name='Mixed',
                               files={icon: b'first'}, strings={locale: {'local': 'first'}})
            first = install_pack(lab, mixed)
            # Later UI updates are absent from the older shared pack's backup.
            current = dvpl.encode(b'local: first\nrecent: true\n')
            old.write_bytes(current)
            art = build_pack(Path(tmp)/'art.sbpack', pack_id='art', name='Art',
                             files={icon: b'second', extra: b'certificate'})
            update = build_pack(Path(tmp)/'update.sbpack', pack_id='art', name='Update',
                                files={icon: b'new'})
            top = build_pack(Path(tmp)/'top.sbpack', pack_id='top', name='Top', files={icon: b'last'})
            with patch('solbreaker.client_practice_picker.install') as picker:
                install_pack(lab, art)
                install_pack(lab, top)
                install_pack(lab, update)
                self.assertEqual(old.read_bytes(), current)
                self.assertFalse((client/extra).exists())
                self.assertEqual((client/icon).read_bytes(), b'last')
                uninstall_pack(lab, 'top')
                self.assertEqual((client/icon).read_bytes(), b'new')
                empty = build_pack(Path(tmp)/'empty.sbpack', pack_id='art', name='Empty')
                install_pack(lab, empty)
                self.assertEqual((client/icon).read_bytes(), b'first')
                self.assertEqual(list_packs(lab)[1]['created_files'], [])
                install_pack(lab, art)
                uninstall_pack(lab, 'art')
                self.assertEqual((client/icon).read_bytes(), b'first')
                self.assertEqual(old.read_bytes(), current)
                self.assertEqual(list_packs(lab), [first])
                picker.assert_not_called()
            uninstall_pack(lab, 'mixed')
            self.assertEqual((client/icon).read_bytes(), b'original')

    def test_failed_install_keeps_shared_backup_and_releases_new_backups_after_restore(self):
        with TemporaryDirectory() as tmp:
            lab = _make_fake_lab(Path(tmp)/'lab')
            skin = 'Data/3d/Tanks/USA/images_pbr/M103_BC.dx11.dds.dvpl'
            listing = 'Data/XML/item_defs/vehicles/usa/list.xml.dvpl'
            first = build_pack(Path(tmp)/'first.sbpack', pack_id='first', name='First',
                               version='1.0.0', scope='client', files={skin: b'first'})
            install_pack(lab, first)
            original = (lab/'client'/listing).read_bytes()
            second = build_pack(Path(tmp)/'second.sbpack', pack_id='second', name='Second',
                                version='1.0.0', scope='client', files={skin: b'second'},
                                xml_patches=[{'target': listing, 'parent': 'missing',
                                              'tag': 'item', 'xml': '<item/>'}])
            with self.assertRaises(PackError):
                install_pack(lab, second)
            backups = lab/'private/packs/backups'
            self.assertEqual((lab/'client'/skin).read_bytes(), b'first')
            self.assertEqual((lab/'client'/listing).read_bytes(), original)
            self.assertFalse((backups/listing).exists())
            self.assertEqual((backups/skin).read_bytes(), b'ORIG_M103_BC')
            self.assertEqual([item['id'] for item in list_packs(lab)], ['first'])
            uninstall_pack(lab, 'first')
            self.assertEqual((lab/'client'/skin).read_bytes(), b'ORIG_M103_BC')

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

    def test_wwise_patches_install_and_uninstall(self):
        import json
        import struct
        from solbreaker.wot_pc.wwise_patcher import _build_hirc, bank_has_event, build_bnk_chunks, fnv1_32

        with TemporaryDirectory() as tmp:
            lab = _make_fake_lab(Path(tmp) / 'lab')
            ww = lab / 'client/Data/WwiseSound'
            ww.mkdir(parents=True, exist_ok=True)

            # Minimal valid BKHD v135 bank: Event -> Play Action -> Sound (with embedded WEM)
            donor_name = 'tanks/pc/engine/eng_donor'
            new_name = 'tanks/pc/engine/eng_custom'
            ev_id = fnv1_32(donor_name)
            act_id = 0x10000001
            snd_id = 0x20000002
            media_id = 0x30000003
            donor_wem = b'RIFF' + struct.pack('<I', 16) + b'WAVEfmt ' + b'\x00' * 8
            custom_wem = b'RIFF' + struct.pack('<I', 16) + b'WAVEfmt ' + b'\x01' * 8

            ev_body = struct.pack('<BI', 1, act_id)
            act_body = struct.pack('<HI', 0x0403, snd_id) + b'\x00' * 8
            # Leaf Sound (type 2): plugin_id(4), stream_type(1), source_id(4), in_mem_size(4), bits(1)
            snd_body = struct.pack('<IBIIB', 0x00040001, 0, media_id, len(donor_wem), 0) + b'\x00' * 8

            bkhd = struct.pack('<II', 135, 1)
            didx = struct.pack('<III', media_id, 0, len(donor_wem))
            hirc = _build_hirc([(4, ev_id, ev_body), (3, act_id, act_body), (2, snd_id, snd_body)])
            bank_bytes = build_bnk_chunks([(b'BKHD', bkhd), (b'DIDX', didx), (b'DATA', donor_wem), (b'HIRC', hirc)])
            bank_path = ww / 'engine.bnk.dvpl'
            bank_path.write_bytes(dvpl.encode(bank_bytes))

            info_doc = {
                'SoundBanksInfo': {
                    'SoundBanks': [{
                        'ShortName': 'engine',
                        'IncludedEvents': [{
                            'Id': str(ev_id),
                            'Name': donor_name.replace('/', '_'),
                            'ObjectPath': f'\\Events\\{donor_name.replace("/", "_")}',
                            'DurationType': 'Infinite',
                        }],
                    }]
                }
            }
            info_path = ww / 'SoundbanksInfo.json.dvpl'
            info_path.write_bytes(dvpl.encode(json.dumps(info_doc).encode('utf-8')))

            pack = build_pack(
                Path(tmp) / 'audio.sbpack',
                pack_id='custom-audio',
                name='Custom Audio',
                wwise_patches=[{
                    'bank': 'engine',
                    'donor': donor_name,
                    'event': new_name,
                    'wems': ['Wwise/custom.wem'],
                }],
                extra_entries={'Wwise/custom.wem': custom_wem},
            )
            install_pack(lab, pack)
            self.assertTrue(bank_has_event(bank_path, new_name))
            patched_info = json.loads(dvpl.read(info_path).decode('utf-8'))
            ev_names = {e['Name'] for e in patched_info['SoundBanksInfo']['SoundBanks'][0]['IncludedEvents']}
            self.assertIn(new_name.replace('/', '_'), ev_names)

            uninstall_pack(lab, 'custom-audio')
            self.assertFalse(bank_has_event(bank_path, new_name))
            restored_info = json.loads(dvpl.read(info_path).decode('utf-8'))
            ev_names_after = {e['Name'] for e in restored_info['SoundBanksInfo']['SoundBanks'][0]['IncludedEvents']}
            self.assertNotIn(new_name.replace('/', '_'), ev_names_after)

    def test_compatibility_version_checks(self):
        with TemporaryDirectory() as tmp:
            lab = _make_fake_lab(Path(tmp) / 'lab')
            compatible = build_pack(
                Path(tmp) / 'compat.sbpack',
                pack_id='compat-pack',
                name='Compatible Pack',
                version='1.0.0',
                compatibility={'solbreaker': '>=0.8.0-alpha.2, <0.9.0', 'blitz': '11.22'},
                files={'Data/3d/Tanks/USA/extra.bin': b'ok'},
            )
            manifest = inspect_pack(compatible)
            self.assertEqual(manifest['schema'], 2)
            self.assertIsNone(check_pack_compatibility(manifest, solbreaker_version='0.8.0a2', blitz_build='11.22.0.1379_7407169'))
            self.assertIsNone(check_pack_compatibility(manifest, solbreaker_version='0.8.0', blitz_build='11.22.0.1379_7407169'))
            self.assertIsNotNone(check_pack_compatibility(manifest, solbreaker_version='0.7.2', blitz_build='11.22.0.1379_7407169'))
            self.assertIsNotNone(check_pack_compatibility(manifest, solbreaker_version='0.9.0a1', blitz_build='11.22.0.1379_7407169'))
            self.assertIsNotNone(check_pack_compatibility(manifest, solbreaker_version='0.8.0a2', blitz_build='11.21.0.1235_7376187'))
            rec = install_pack(lab, compatible)
            self.assertEqual(rec['compatibility'], {'solbreaker': '>=0.8.0-alpha.2, <0.9.0', 'blitz': '11.22'})

            too_new = build_pack(
                Path(tmp) / 'future.sbpack',
                pack_id='future-pack',
                name='Future Pack',
                version='1.0.0',
                compatibility={'solbreaker': '>=9.0.0'},
                files={'Data/3d/Tanks/USA/future.bin': b'future'},
            )
            with self.assertRaisesRegex(PackError, 'requires Solbreaker >=9.0.0'):
                install_pack(lab, too_new)

            wrong_blitz = build_pack(
                Path(tmp) / 'old-blitz.sbpack',
                pack_id='old-blitz',
                name='Old Blitz Pack',
                version='1.0.0',
                compatibility={'blitz': ['11.20', '11.21']},
                files={'Data/3d/Tanks/USA/old.bin': b'old'},
            )
            with self.assertRaisesRegex(PackError, 'requires Blitz 11.20 / 11.21'):
                install_pack(lab, wrong_blitz)

            with self.assertRaises(PackError):
                build_pack(
                    Path(tmp) / 'bad-compat.sbpack',
                    pack_id='bad-compat',
                    name='Bad Compat',
                    compatibility={'solbreaker': 'not-a-version'},
                )

    def test_gun_effects_xml_patch_mirrors_to_yaml_and_rolls_back(self):
        with TemporaryDirectory() as tmp:
            lab = _make_fake_lab(Path(tmp) / 'lab')
            common = lab / 'client/Data/XML/item_defs/vehicles/common'
            common.mkdir(parents=True, exist_ok=True)
            xml_path = common / 'gun_effects.xml.dvpl'
            yaml_path = lab / 'client/Data/XML/gun_effects.yaml.dvpl'
            xml_path.write_bytes(dvpl.encode(b'<root><shot_a><blitz><sound1p>s1</sound1p></blitz></shot_a></root>'))
            orig_yaml = (
                'keyedArchive:\n'
                '    shot_a:\n'
                '        keyedArchive:\n'
                '            sound1p:\n'
                '                string: "s1"\n'
            )
            yaml_path.write_bytes(dvpl.encode(orig_yaml.encode('utf-8')))
            pack = build_pack(
                Path(tmp) / 'gunfx.sbpack',
                pack_id='gunfx',
                name='Gun FX',
                xml_patches=[{
                    'target': 'Data/XML/item_defs/vehicles/common/gun_effects.xml.dvpl',
                    'op': 'upsert_child',
                    'parent': '.',
                    'tag': 'wpn_shot_custom',
                    'xml': '<wpn_shot_custom><blitz><sound1p>play_custom_1p</sound1p></blitz></wpn_shot_custom>',
                }],
            )
            install_pack(lab, pack)
            patched_yaml = dvpl.read(yaml_path).decode('utf-8')
            self.assertIn('wpn_shot_custom:', patched_yaml)
            self.assertIn('"play_custom_1p"', patched_yaml)

            uninstall_pack(lab, 'gunfx')
            self.assertEqual(dvpl.read(yaml_path).decode('utf-8'), orig_yaml)

    def test_xml_id_collision_blocks_conflicting_packs_and_rolls_back(self):
        with TemporaryDirectory() as tmp:
            lab = _make_fake_lab(Path(tmp) / 'lab')
            comp = lab / 'client/Data/XML/item_defs/vehicles/usa/components'
            comp.mkdir(parents=True, exist_ok=True)
            shells_path = comp / 'shells.xml.dvpl'
            guns_path = comp / 'guns.xml.dvpl'
            orig_shells = b'<root><_105mm_AP><id>412</id></_105mm_AP></root>'
            orig_guns = b'<root><ids><_105mm_M68>901</_105mm_M68></ids><shared/></root>'
            shells_path.write_bytes(dvpl.encode(orig_shells))
            guns_path.write_bytes(dvpl.encode(orig_guns))

            bad_shell_pack = build_pack(
                Path(tmp) / 'bad-shell.sbpack',
                pack_id='bad-shell-pack',
                name='Bad Shell Pack',
                scope='shared',
                xml_patches=[{
                    'target': 'Data/XML/item_defs/vehicles/usa/components/shells.xml.dvpl',
                    'op': 'upsert_child',
                    'parent': '.',
                    'tag': '_Custom_Shell',
                    'xml': '<_Custom_Shell><id>412</id></_Custom_Shell>',
                }],
            )
            with self.assertRaisesRegex(PackError, "XML ID collision.*'_Custom_Shell'.*id=412.*'_105mm_AP'"):
                install_pack(lab, bad_shell_pack)
            self.assertEqual(dvpl.read(shells_path), orig_shells)
            self.assertEqual(list_packs(lab), [])

            bad_gun_pack = build_pack(
                Path(tmp) / 'bad-gun.sbpack',
                pack_id='bad-gun-pack',
                name='Bad Gun Pack',
                scope='shared',
                xml_patches=[{
                    'target': 'Data/XML/item_defs/vehicles/usa/components/guns.xml.dvpl',
                    'op': 'upsert_child',
                    'parent': 'ids',
                    'tag': '_Custom_Gun',
                    'xml': '<_Custom_Gun>901</_Custom_Gun>',
                }],
            )
            with self.assertRaisesRegex(PackError, "XML ID collision.*'_Custom_Gun'.*id=901.*'_105mm_M68'"):
                install_pack(lab, bad_gun_pack)
            self.assertEqual(dvpl.read(guns_path), orig_guns)

            good_pack = build_pack(
                Path(tmp) / 'good-shell.sbpack',
                pack_id='good-shell-pack',
                name='Good Shell Pack',
                scope='shared',
                xml_patches=[{
                    'target': 'Data/XML/item_defs/vehicles/usa/components/shells.xml.dvpl',
                    'op': 'upsert_child',
                    'parent': '.',
                    'tag': '_Custom_Shell_A',
                    'xml': '<_Custom_Shell_A><id>5001</id></_Custom_Shell_A>',
                }],
            )
            install_pack(lab, good_pack)
            clash_pack = build_pack(
                Path(tmp) / 'clash-shell.sbpack',
                pack_id='clash-shell-pack',
                name='Clash Shell Pack',
                scope='shared',
                xml_patches=[{
                    'target': 'Data/XML/item_defs/vehicles/usa/components/shells.xml.dvpl',
                    'op': 'upsert_child',
                    'parent': '.',
                    'tag': '_Custom_Shell_B',
                    'xml': '<_Custom_Shell_B><id>5001</id></_Custom_Shell_B>',
                }],
            )
            with self.assertRaisesRegex(PackError, "XML ID collision.*'_Custom_Shell_B'.*id=5001.*'_Custom_Shell_A'"):
                install_pack(lab, clash_pack)
            self.assertEqual([p['id'] for p in list_packs(lab)], ['good-shell-pack'])

    def test_pack_replay_refreshes_stale_solbreaker_strings_backup(self):
        with TemporaryDirectory() as tmp:
            lab = _make_fake_lab(Path(tmp) / 'lab')
            (lab / 'manifest.json').write_text('{"battle_settings_ui_version": 87}\n', encoding='utf-8')
            (lab / 'client/Data/Strings/ru.yaml.dvpl').write_bytes(
                dvpl.encode(b'"M103": "M103"\n"Local/BattleSettings/Easy": "Easy"\n'),
            )
            p1 = build_pack(
                Path(tmp) / 'p1.sbpack',
                pack_id='p1',
                name='P1',
                version='1.0.0',
                scope='shared',
                strings={'Data/Strings/ru.yaml.dvpl': {'#custom:Tank1': 'Tank 1'}},
            )
            install_pack(lab, p1)
            # Simulate a backup snapshot captured before newer Solbreaker UI keys existed.
            backup = lab / 'private/packs/backups/Data/Strings/ru.yaml.dvpl'
            backup.write_bytes(dvpl.encode(b'"M103": "M103"\n"Local/BattleSettings/Easy": "Easy"\n'))
            p2 = build_pack(
                Path(tmp) / 'p1-v2.sbpack',
                pack_id='p1',
                name='P1',
                version='1.0.1',
                scope='shared',
                strings={'Data/Strings/ru.yaml.dvpl': {'#custom:Tank1': 'Tank 1 v2'}},
            )
            install_pack(lab, p2)
            text = dvpl.read(lab / 'client/Data/Strings/ru.yaml.dvpl').decode('utf-8')
            self.assertIn('Local/BattleSettings/Unicum: УНИКУМ', text)
            self.assertIn('Local/SbSetupUseTeam:', text)
            self.assertIn('Tank 1 v2', text)

            uninstall_pack(lab, 'p1')
            text_after = dvpl.read(lab / 'client/Data/Strings/ru.yaml.dvpl').decode('utf-8')
            self.assertIn('Local/BattleSettings/Unicum: УНИКУМ', text_after)
            self.assertNotIn('Tank 1 v2', text_after)


if __name__ == '__main__':
    unittest.main()
