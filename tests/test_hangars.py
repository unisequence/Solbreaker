"""Synthetic hangars exercise both client resource policies without shipping a game."""
from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from solbreaker import (client_branding, client_hangar as switch, client_setup, client_ui,
                        dava_hangar, dvpl, hangar_depot as depot, hangars, packs)
from solbreaker.archives import portable_name
from solbreaker.build_info import BUILD_SHA256, VERSION
from solbreaker.client_lock import ClientConfigurationBusy, client_configuration_access
from solbreaker.connection import ensure_lab
from solbreaker.dava_proving_scene import _Table, _archive1, _i, _u, _u32, polygon_stream_id
from solbreaker.dava_scene import Archive, rotation


SCENE = '3d/Maps/hangar_main_2022'
PRESET = '3d/Configs/Presets/hangar_main_2022/presets.yaml.dvpl'
MAIN = SCENE+'/hv_main.sc2.dvpl'
SLOT = SCENE+'/slotobjects/banner_slot.sc2.dvpl'


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def scene(name='private', version=48):
    header = b'SFV2'+_u32(version)+_u32(0)+_archive1({})+_u32(20)+bytes(20)
    top = {'#dataNodes': (27, []), '#hierarchy': (27, []), 'description': (4, name),
           '#sceneComponentSets': (8, {'Default': (27, [])})}
    return dvpl.encode(header + _Table().encode(top))


GEOMETRY = dvpl.encode(b'SCPG'+_u32(1)+bytes(8))


def fixture(root):
    data = root/'Data'
    write(root/'wotblitz.exe', b'unchanged')
    for rel, names in client_branding.SCENES.items():
        raw = b'SFV2' + _u32(49)
        for old in names:
            raw += struct.pack('<H', len(old)) + old.encode()
        write(data/rel, dvpl.encode(raw))
    write(data/SCENE/'hv_main.scg.dvpl', GEOMETRY)
    write(data/PRESET, dvpl.encode(b'standard: {}'))
    write(data/SCENE/'old/standard.dds.dvpl', dvpl.encode(b'only here'))
    for key, name in list(hangars.BUILTINS.items())[1:]:
        base = 'hv1' if key == 'classic' else name
        folder = data/'3d/Maps'/name
        write(folder/(base+'.sc2.dvpl'), scene(key))
        write(folder/(base+'.scg.dvpl'), GEOMETRY)
        write(folder/'env/texture.dx11.dds.dvpl', dvpl.encode(key.encode()))
        item = {'classic': 'Customization.yaml.dvpl', 'halloween_2026': hangars.ITEMS}.get(
            key, 'items_'+name+'.yaml.dvpl')
        write(folder/item, dvpl.encode(b'- Name: '+key.encode()))
        if key != 'classic':
            write(data/'3d/Configs/Presets'/name/hangars.PRESETS, dvpl.encode(key.encode()+b': {}'))


def snapshot(root):
    return {f.relative_to(root): (hashlib.sha256(f.read_bytes()).digest(), f.stat().st_mtime_ns)
            for f in root.rglob('*') if f.is_file()}


def prepare(lab, game, linked=False):
    data = lab/'client/Data'
    data.mkdir(parents=True)
    (lab/'private').mkdir()
    if linked:
        (data/'3d').symlink_to(game/'Data/3d', target_is_directory=True)
    else:
        shutil.copytree(game/'Data/3d', data/'3d')
    shutil.copyfile(game/'wotblitz.exe', lab/'client/wotblitz.exe')
    overrides = {'other': 'untouched'}
    for rel, content in client_branding.scene_patches(game).items():
        folder = data
        for part in Path(rel).parts[:-1]:
            folder /= part
            client_ui.local_directory(folder, game)
        (data/rel).unlink()
        write(data/rel, content)
        overrides[rel] = hashlib.sha256(content).hexdigest()
    manifest = dict(game=str(game), client=str(lab/'client'), ui_overrides=overrides,
                    resource_policy='links' if linked else 'copy', client_only=True,
                    version=VERSION, exe_sha256=BUILD_SHA256, client_exe_sha256=BUILD_SHA256)
    write(lab/'manifest.json', json.dumps(manifest).encode())
    return data


class HangarTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.game = self.root/'steam'
        fixture(self.game)
        self.lab = self.root/'lab'
        self.data = prepare(self.lab, self.game)
        self.enterContext(patch('solbreaker.client_hangar.require_executable_idle'))

    def test_roundtrip_exact_branding_and_no_first_run_download(self):
        before = snapshot(self.game)
        original = snapshot(self.data)
        with patch.object(depot, 'download', side_effect=AssertionError):
            for key in ('classic', 'dune_2026', 'halloween_2026', 'classic'):
                result = switch.apply(self.lab, key)
                self.assertEqual(result, {'hangar': key, 'changed': True})
                self.assertEqual((self.data/MAIN).read_bytes(), scene(key))
                self.assertFalse((self.data/SLOT).exists())
                self.assertFalse((self.data/SCENE/'old').exists())
                self.assertEqual(dvpl.read(self.data/SCENE/'env/texture.dx11.dds.dvpl'), key.encode())
                self.assertIn(key.encode(), dvpl.read(self.data/SCENE/hangars.ITEMS))
                self.assertEqual(dvpl.read(self.data/PRESET).strip(), b'{}' if key == 'classic'
                                 else key.encode()+b': {}')
                self.assertEqual(ensure_lab(self.lab)[1]['ui_overrides'], {'other': 'untouched'})
            self.assertFalse(switch.apply(self.lab, 'classic')['changed'])
            switch.apply(self.lab, 'default')
            self.assertFalse(switch.apply(self.lab, 'default')['changed'])
        self.assertEqual(snapshot(self.data), original)
        self.assertEqual(snapshot(self.game), before)
        self.assertFalse((self.lab/'private/hangar-stock').exists())
        self.assertFalse((self.lab/'private/hangars').exists())
        self.assertEqual((self.lab/'client/wotblitz.exe').read_bytes(), b'unchanged')
        for rel, expected in client_branding.scene_patches(self.game).items():
            self.assertEqual((self.data/rel).read_bytes(), expected)
            self.assertEqual(ensure_lab(self.lab)[1]['ui_overrides'][rel],
                             hashlib.sha256(expected).hexdigest())

    @unittest.skipIf(os.name == 'nt', 'Linux linked-client policy')
    def test_linked_source_never_receives_overlay_presets_or_backups(self):
        lab = self.root/'links'
        data = prepare(lab, self.game, linked=True)
        before = snapshot(self.game)
        self.assertTrue((data/'3d/Configs').is_symlink())
        for key in ('classic', 'dune_2026', 'default'):
            switch.apply(lab, key)
            self.assertEqual(snapshot(self.game), before)
            self.assertEqual((data/MAIN).resolve(), data/MAIN)
            if key != 'default':
                self.assertEqual((data/PRESET).resolve(), data/PRESET)
        self.assertEqual((data/SLOT).read_bytes(), client_branding.scene_patches(self.game)[SLOT])

    @unittest.skipIf(os.name == 'nt', 'Requires directory symlinks')
    def test_unexpected_destination_link_and_cache_redirect_fail_closed(self):
        before = snapshot(self.game)
        path = self.data/'3d/Configs'
        shutil.rmtree(path)
        path.symlink_to(self.game/'Data/3d/Maps', target_is_directory=True)
        with self.assertRaises(ValueError):
            switch.apply(self.lab, 'classic')
        (self.lab/'private/hangars').symlink_to(self.game, target_is_directory=True)
        with self.assertRaises(ValueError):
            depot.resources(self.lab, 'premium_2018')
        self.assertEqual(snapshot(self.game), before)

    def test_standalone_copy_works_after_source_removed_and_hardlinks_are_safe(self):
        for rel in (PRESET, SCENE+'/hv_main.scg.dvpl'):
            (self.data/rel).unlink()
            os.link(self.game/'Data'/rel, self.data/rel)
        before = snapshot(self.game)
        switch.apply(self.lab, 'classic')
        self.assertEqual(snapshot(self.game), before)
        self.game.rename(self.root/'gone')
        switch.apply(self.lab, 'halloween_2026')
        switch.apply(self.lab, 'default')
        self.assertEqual(snapshot(self.root/'gone'), before)

    def test_busy_or_failed_change_preserves_manifest_and_both_directories(self):
        with client_configuration_access(self.lab):
            with self.assertRaises(ClientConfigurationBusy):
                switch.apply(self.lab, 'classic')
        original = switch.atomic_write
        def fail(path, content):
            if path.name == 'manifest.json':
                raise OSError('disk full')
            original(path, content)
        for key in ('classic', 'dune_2026', 'default'):
            before = snapshot(self.data)
            manifest = (self.lab/'manifest.json').read_bytes()
            with patch.object(switch, 'atomic_write', side_effect=fail), self.assertRaises(OSError):
                switch.apply(self.lab, key)
            self.assertEqual(snapshot(self.data), before)
            self.assertEqual((self.lab/'manifest.json').read_bytes(), manifest)
            self.assertFalse((self.lab/'private/hangar-change').exists())
            switch.apply(self.lab, key)

    def test_interruption_between_trees_can_be_recovered_on_next_launch(self):
        before = snapshot(self.data)
        rename = Path.rename
        def interrupted(path, target):
            if path.name == 'presets' and path.parent.name == 'new':
                raise OSError('interrupted')
            return rename(path, target)
        with (patch.object(Path, 'rename', interrupted), patch.object(switch, 'recover'),
              self.assertRaises(OSError)):
            switch.apply(self.lab, 'classic')
        self.assertTrue((self.lab/'private/hangar-change').exists())
        switch.recover(*ensure_lab(self.lab))
        self.assertEqual(snapshot(self.data), before)
        self.assertFalse((self.lab/'private/hangar-stock').exists())

    def test_custom_folder_and_sbpack_reapply_without_original(self):
        donor = self.root/'fan'
        write(donor/'old.sc2', dvpl.decode(scene('custom')))
        write(donor/'old.scg', dvpl.decode(GEOMETRY))
        write(donor/'presets.yaml', b'fan: {}')
        switch.apply(self.lab, 'custom', source=donor)
        self.assertEqual(dvpl.read(self.data/PRESET), b'fan: {}')
        self.assertIn(b'custom', dvpl.read(self.data/MAIN))
        prefix = 'Data/3d/Maps/Fan/'
        pack = packs.build_pack(self.root/'fan.sbpack', pack_id='fan', name='Fan', files={
            prefix+'name.sc2.dvpl': scene('fanpack'), prefix+'name.scg.dvpl': GEOMETRY,
            prefix+'env/sky.dx11.dds.dvpl': dvpl.encode(b'sky')})
        switch.apply(self.lab, 'custom', source=pack)
        pack.unlink()
        shutil.rmtree(donor)
        manifest = ensure_lab(self.lab)[1]
        new = self.root/'next'
        incoming = prepare(new, self.game)
        switch.reapply(self.lab, manifest, new)
        self.assertEqual(ensure_lab(new)[1]['hangar'], 'custom')
        self.assertIn(b'fanpack', dvpl.read(incoming/MAIN))
        self.assertEqual(dvpl.read(incoming/SCENE/'env/sky.dx11.dds.dvpl'), b'sky')
        switch.apply(new, 'default')
        self.assertEqual((incoming/SLOT).read_bytes(), client_branding.scene_patches(self.game)[SLOT])

    def test_invalid_custom_archive_never_installs_a_general_mod(self):
        archive = self.root/'unsafe.sbpack'
        prefix = 'Data/3d/Maps/mod/'
        before = snapshot(self.data)
        for bad in ('Data/XML/settings.yaml.dvpl', prefix+'code.dll', 'Data/3d/Maps/other/two.sc2'):
            packs.build_pack(archive, pack_id='bad', name='Bad', files={
                prefix+'name.sc2.dvpl': scene(), prefix+'name.scg.dvpl': GEOMETRY, bad: b'payload'})
            with self.assertRaises(ValueError):
                switch.apply(self.lab, 'custom', source=archive)
        with zipfile.ZipFile(archive, 'a') as bundle:
            bundle.writestr('../outside', b'not allowed')
        with self.assertRaises(ValueError):
            switch.apply(self.lab, 'custom', source=archive)
        self.assertEqual(snapshot(self.data), before)
        self.assertFalse((self.lab/'private/packs').exists())

    def test_bad_geometry_or_scene_in_pack_keeps_current_selection(self):
        switch.apply(self.lab, 'dune_2026')
        before = snapshot(self.data)
        name = 'Data/3d/Maps/Fan/hv'
        other = bytearray(dvpl.decode(scene('wrong geometry')))
        other[28:36] = (123).to_bytes(8, 'little')
        for content in (dvpl.encode(other), dvpl.encode(b'SFV2'), dvpl.encode(b'not a scene')):
            archive = packs.build_pack(self.root/'broken.sbpack', pack_id='broken', name='Broken',
                                       files={name+'.sc2.dvpl': content, name+'.scg.dvpl': GEOMETRY})
            with self.assertRaises(ValueError):
                switch.apply(self.lab, 'custom', source=archive)
            self.assertEqual(snapshot(self.data), before)
            self.assertEqual(ensure_lab(self.lab)[1]['hangar'], 'dune_2026')

    @unittest.skipIf(os.name == 'nt', 'Requires directory symlinks')
    def test_custom_resources_do_not_follow_links(self):
        root = self.root/'fan'
        write(root/'name.sc2.dvpl', scene('bad link'))
        write(root/'name.scg.dvpl', GEOMETRY)
        (root/'slotobjects').symlink_to(self.game/'Data'/SCENE, target_is_directory=True)
        original = snapshot(self.game)
        with self.assertRaises((OSError, ValueError)):
            switch.apply(self.lab, 'custom', source=root)
        self.assertEqual(snapshot(self.game), original)

    def test_committed_switch_recovers_after_interrupted_cleanup(self):
        original = switch.recover
        def terminate(lab, manifest):
            if manifest.get('hangar') == 'classic':
                raise InterruptedError
            return original(lab, manifest)
        with patch.object(switch, 'recover', side_effect=terminate), self.assertRaises(InterruptedError):
            switch.apply(self.lab, 'classic')
        switch.recover(*ensure_lab(self.lab))
        self.assertEqual(ensure_lab(self.lab)[1]['hangar'], 'classic')
        self.assertEqual((self.data/MAIN).read_bytes(), scene('classic'))
        switch.apply(self.lab, 'default')
        self.assertEqual((self.data/SLOT).read_bytes(), client_branding.scene_patches(self.game)[SLOT])

    def test_steam_filelist_is_scoped_verified_and_download_does_not_apply(self):
        key = 'premium_2018'
        prefix = f'Data/3d/Maps/{hangars.HISTORY[key]}/'
        fixture_files = {prefix+'hv1.sc2.dvpl': scene('premium'), prefix+'hv1.scg.dvpl': GEOMETRY}
        row = dict(manifest='1186116999894887093', files=[
            [name, len(data), hashlib.sha1(data, usedforsecurity=False).hexdigest()]
            for name, data in fixture_files.items()])
        self.enterContext(patch.object(depot, 'inventory', return_value={key: row}))
        self.enterContext(patch.object(depot.steam_depot, 'bundled_downloader', return_value='Downloader'))
        dirs = []
        def run(args, cwd, env):
            def value(flag):
                return args[args.index(flag)+1]
            dirs.append(cwd)
            self.assertEqual(value('-app'), '444200')
            self.assertEqual(value('-depot'), '444202')
            self.assertEqual(value('-manifest'), row['manifest'])
            self.assertEqual(Path(value('-filelist')).read_text().splitlines(), list(fixture_files))
            self.assertIn('-qr', args)
            self.assertNotIn('-remember-password', args)
            self.assertEqual(env['HOME'], str(cwd))
            for name, data in fixture_files.items():
                write(Path(value('-dir'))/name, data)
            write(Path(value('-dir'))/'other', b'ignore me')
        original = snapshot(self.data)
        result = depot.download(self.lab, key, run=run)
        self.assertEqual(result['files'], 2)
        self.assertFalse(dirs[0].exists())
        self.assertTrue(depot.cached(self.lab, key))
        self.assertFalse((self.lab/'private/hangars'/key/'other').exists())
        self.assertEqual(snapshot(self.data), original)
        switch.apply(self.lab, key)
        self.assertIn(b'premium', dvpl.read(self.data/MAIN))
        switch.apply(self.lab, 'default')
        broken = self.root/'bad-depot'
        for name, content in fixture_files.items():
            write(broken/name, bytes(len(content)))
        with self.assertRaisesRegex(ValueError, 'checksum'):
            depot.download(self.lab, key, source=broken)
        self.assertEqual(depot.resources(self.lab, key), fixture_files)
        target = self.lab/'private/hangars'/key/(prefix+'hv1.scg.dvpl')
        target.write_bytes(bytes(target.stat().st_size))
        with self.assertRaisesRegex(ValueError, 'checksum'):
            switch.apply(self.lab, key)
        self.assertEqual(snapshot(self.data), original)

    def test_cli_and_prepare_replacement_rebuild_builtin(self):
        from solbreaker.cli import main
        from types import SimpleNamespace
        def cli(*args):
            result = io.StringIO()
            with redirect_stdout(result):
                main(['hangar', *args, '--lab', str(self.lab)])
            return json.loads(result.getvalue())
        self.assertEqual(cli('list')['hangar'], 'default')
        self.assertTrue(cli('apply', 'classic')['changed'])
        manifest = dict(ensure_lab(self.lab)[1], server_id='local')
        folder = self.root/'stage'
        folder.mkdir()
        with (patch('solbreaker.connection.profile_from_installation', return_value=dict(server_id='local')),
              patch.object(client_setup, 'prepare', side_effect=lambda g, dest, *_a, **_kw: prepare(dest, g)),
              patch.object(depot, 'download', side_effect=AssertionError)):
            incoming = client_setup.prepare_replacement(
                self.lab, manifest, self.game, folder, SimpleNamespace(map_lighting='original'))
        self.assertEqual(ensure_lab(incoming)[1]['hangar'], 'classic')
        self.assertEqual((incoming/'client/Data'/MAIN).read_bytes(), scene('classic'))
        self.assertEqual(cli('reset')['hangar'], 'default')


class SceneTests(unittest.TestCase):
    def test_inventory_contains_only_manifest_paths_sizes_and_digests(self):
        rows = depot.inventory()
        self.assertEqual(len(rows), 11)
        self.assertEqual(rows.keys(), hangars.HISTORY.keys())
        self.assertEqual(rows['premium_2018']['manifest'], '1186116999894887093')
        self.assertEqual(rows['may_2017']['manifest'], '2622043564223475103')
        self.assertEqual(rows['new_year_2021']['manifest'], '5606551057348517522')
        for key, row in rows.items():
            names = [name for name, _, _ in row['files']]
            self.assertEqual(set(row), {'manifest', 'files'})
            self.assertEqual(sorted(set(names)), names)
            self.assertTrue(all(portable_name(name) and name.startswith('Data/') for name in names))
            scene_root = 'Data/3d/Maps/'+hangars.HISTORY[key]+'/'
            self.assertTrue(any(name.startswith(scene_root) and name.removesuffix('.dvpl').endswith('.sc2')
                                for name in names))
            self.assertFalse(any(name.startswith('Data/3d/Maps/') and not name.startswith(scene_root)
                                 for name in names))

    def test_v20_extracts_polygon_stream_and_rebuilds_child_hierarchy(self):
        group = _archive1({'##name': (4, 'PolygonGroup'), '#id': (6, (5).to_bytes(8, 'little')),
                           'indexCount': _i(6), 'indices': (6, bytes(12))})
        archive = _archive1({'count': _u(0)})
        def node(name, children):
            return _archive1({'##name': (4, 'Entity'), 'name': (4, name),
                              '#childrenCount': _i(children), 'components': (8, _u32(len(archive))+archive)})
        raw = (b'SFV2' + _u32(20) + _u32(2) + _archive1({}) + _u32(4) + _u32(0)
               + _u32(1) + group + _archive1({'##name': (4, 'GlobalMaterial'),
                                              'globalMaterialId': (10, bytes(8))})
               + node('root', 1) + node('child', 0))
        result, polygons = dava_hangar._scene(dvpl.encode(raw), None, {}, main=False)
        streamed = dvpl.decode(polygons)
        self.assertEqual(streamed[:16], b'SCPG'+_u32(1)*3)
        self.assertEqual(Archive(streamed[16:]).load()['primitiveCount'], 2)
        converted = dvpl.decode(result)
        self.assertEqual(converted[:12], b'SFV2'+_u32(41)+_u32(1))
        self.assertEqual(int.from_bytes(converted[28:36], 'little'), polygon_stream_id(0, 5))
        top = Archive(converted[36:]).load()
        self.assertEqual(top['#dataNodes'], [])
        self.assertEqual(top['#hierarchy'][0]['#hierarchy'][0]['name'], 'child')
        with self.assertRaises(ValueError):
            dava_hangar._legacy(raw[:-1], 20)

    def test_legacy_matrix_includes_scale_translation_and_rotated_basis(self):
        import numpy as np
        m = np.array([[0, 2, 0, 0], [-3, 0, 0, 0], [0, 0, 4, 0], [5, 6, 7, 1]], dtype='<f4')
        for sign in (-1, 1):
            m[0, 1] = 2*sign
            part = {'tc.localMatrix': (16, m.tobytes())}
            dava_hangar._transform(part)
            self.assertNotIn('tc.localMatrix', part)
            def value(key):
                return np.frombuffer(part['tc.local'+key][1], dtype='<f4')
            np.testing.assert_array_equal(value('Translation'), [5, 6, 7])
            np.testing.assert_allclose(np.diag(value('Scale')) @ rotation(value('Rotation')).T,
                                       m[:3, :3], atol=1e-6)

    def test_legacy_actions_keep_animation_and_discard_fmod_only_sound(self):
        action = {'comp.typename': (4, 'ActionComponent'), 'ac.actionCount': _u(2),
                  '0000': (8, {'act.type': _u(2)}), '0001': (8, {'act.type': _u(6)})}
        row = {'components': (8, {'count': _u(2), '0000': (8, action),
                                  '0001': (8, {'comp.typename': (4, 'SoundComponent')})})}
        dava_hangar._adapt_components({'#hierarchy': (27, [(8, row)])})
        result = row['components'][1]
        self.assertEqual(result['count'], _u(1))
        self.assertEqual(result['0000'][1]['0000'][1]['act.type'], _u(6))
        self.assertEqual(result['0000'][1]['ac.actionCount'], _u(1))


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Requires the GUI extra')
class PickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtWidgets import QLineEdit
        from solbreaker.desktop_hangars import HangarPicker
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        game, self.lab = root/'stock', root/'lab'
        fixture(game)
        prepare(self.lab, game)
        self.enterContext(patch('solbreaker.client_hangar.require_executable_idle'))
        self.msg = self.enterContext(patch('solbreaker.desktop_hangars.QMessageBox.warning'))
        self.field = QLineEdit(str(self.lab))
        self.picker = HangarPicker()
        self.picker.bind(self.field)
        self.picker.show()
        def cleanup_widgets():
            self.picker.close()
            self.picker.deleteLater()
            self.field.close()
            self.field.deleteLater()
            self.app.processEvents()
        self.addCleanup(cleanup_widgets)
        self.app.processEvents()

    def select(self, key):
        combo = self.picker.combo
        combo.setCurrentIndex(combo.findData(key))
        combo.activated.emit(combo.currentIndex())
        self.app.processEvents()

    def test_builtin_apply_and_reset_via_launcher(self):
        self.select('classic')
        self.assertEqual(ensure_lab(self.lab)[1]['hangar'], 'classic')
        self.assertTrue(self.picker.reset.isVisible())
        self.picker.reset.click()
        self.assertEqual(ensure_lab(self.lab)[1]['hangar'], 'default')
        self.select('custom')
        self.assertTrue(self.picker.pack.isVisible() and self.picker.folder.isVisible())
        self.assertFalse(self.picker.download.isVisible())
        self.msg.assert_not_called()

    def test_worker_replaces_expired_steam_code_and_clears_it_after_download(self):
        from solbreaker.desktop_hangars import HangarWorker
        worker = HangarWorker(self.picker, self.lab, 'premium_2018', True, None)
        images = []
        worker.qr_ready.connect(images.append)
        # Simulate both terminal encodings with a changing pattern, without a Steam login.
        output = (b'Use the Steam Mobile App to sign in with this QR code:\r\n'
                  + ('██' + '  '*20 + '\r\n').encode()*21
                  + b'The QR code has changed:\r\n' + (b'  '*20 + b'\xdb\xdb\r\n')*21)
        worker.fetch([sys.executable, '-c', f'import sys; sys.stdout.buffer.write({output!r})'],
                     self.lab, os.environ)
        self.assertIsNone(images[-1])
        first, second = [image for image in images if image is not None]
        self.assertEqual(first.pixelColor(0, 0).red(), 0)
        self.assertEqual(second.pixelColor(0, 0).red(), 255)
        self.assertEqual(second.pixelColor(second.width()-1, 0).red(), 0)

    def test_history_waits_for_explicit_download_then_apply_and_tracks_lab(self):
        with patch.object(depot, 'download') as fetch:
            self.select('premium_2018')
            fetch.assert_not_called()
            self.assertTrue(self.picker.download.isVisible())
            self.assertFalse(self.picker.apply.isEnabled())
            with patch.object(depot, 'cached', return_value=True):
                self.picker.download.click()
                self.assertEqual(fetch.call_args.args, (self.lab, 'premium_2018'))
                self.assertEqual(ensure_lab(self.lab)[1].get('hangar', 'default'), 'default')
                self.assertTrue(self.picker.apply.isEnabled())
                with patch.object(switch, 'apply') as apply:
                    self.picker.apply.click()
                    apply.assert_called_once_with(self.lab, 'premium_2018', source=None)
        self.field.setText(str(self.lab/'missing'))
        self.assertFalse(self.picker.combo.isEnabled())
        self.msg.assert_not_called()


@unittest.skipUnless(os.environ.get('SOLBREAKER_HANGAR_LAB'), 'Set SOLBREAKER_HANGAR_LAB for owned depot checks')
class LocalHangarTests(unittest.TestCase):
    def test_owned_historical_scenes_and_geometry_match_all_depot_receipts(self):
        lab, _ = ensure_lab(Path(os.environ['SOLBREAKER_HANGAR_LAB']))
        data = lab/'client/Data'
        for key, folder in hangars.HISTORY.items():
            with self.subTest(key=key):
                files, _ = dava_hangar.convert(data, folder, depot.resources(lab, key))
                name, = [s for s in files if '/' not in s and s.endswith('.sc2.dvpl')]
                scene = dvpl.decode(files[name])
                self.assertEqual(scene[:8], b'SFV2'+_u32(41))
                top = Archive(scene[36:]).load()
                self.assertIn('Default', top['#sceneComponentSets'])
                self.assertTrue(top['#hierarchy'])
                scg = Archive(dvpl.decode(files[name.replace('.sc2.', '.scg.')]))
                self.assertEqual(scg.take(8), b'SCPG'+_u32(1))
                count = scg.number('I')
                self.assertEqual(count, scg.number('I'))
                stream = 0
                for _ in range(count):
                    stream = polygon_stream_id(stream, int.from_bytes(scg.load()['#id'], 'little'))
                self.assertEqual(stream, int.from_bytes(scene[28:36], 'little'))
                self.assertEqual(scg.pos, len(scg.data))
