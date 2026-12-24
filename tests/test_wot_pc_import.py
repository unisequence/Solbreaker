"""Unit tests for WoT PC -> Blitz SC2/SCG importer."""
from contextlib import nullcontext
import os
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np

from solbreaker import dava_scene, dvpl
from solbreaker.wot_pc_import import _build_sc2_scg, _bw_to_dava_pos, _bw_to_dava_norm


class TankIconTests(unittest.TestCase):
    @staticmethod
    def _part(length, height):
        positions = np.array([(0, 0, 0), (0, length, 0), (0, length, height), (0, 0, height)],
                             dtype=np.float32)
        normals = np.tile([0., 0., 1.], (4, 1))
        return (positions, normals, np.zeros((4, 2)), np.array([[0, 1, 2], [0, 2, 3]]),
                np.full((2, 2, 4), 255, dtype=np.uint8))

    def test_packed_icons_use_native_frames_and_bound_the_entire_hud_rim(self):
        from io import BytesIO
        from PIL import Image
        from solbreaker.wot_pc.icons import render_tank_icons

        with tempfile.TemporaryDirectory() as tmp:
            for length, height in ((12, 1), (4, 3), (2, 6)):
                paths = render_tank_icons(Path(tmp), 'test', [self._part(length, height)],
                                          pad_big=1.5, pad_small=1.5)
                for key, path in paths.items():
                    data = dvpl.read(path)
                    self.assertEqual(struct.unpack_from('<I', data, 4)[0], len(data) - 8)
                    img = Image.open(BytesIO(data)).convert('RGBA')
                    size = (128, 32) if key.startswith('small') else (160, 100)
                    factor = 2 if key.endswith('2x') else 1
                    self.assertEqual(img.size, tuple(v * factor for v in size))
                    x, y, right, bottom = img.getchannel('A').getbbox()
                    header = data[data.rindex(b'extr') + 8:].decode('ascii').splitlines()
                    logical = (76 * factor, 24 * factor) if key.startswith('small') else img.size
                    self.assertEqual(header[2], f'{logical[0]} {logical[1]}')
                    frame = list(map(int, header[4].split()[:7]))
                    self.assertEqual(frame[:4], [x, y, right - x, bottom - y])
                    if key.startswith('small'):
                        self.assertEqual(data[12:16], b'VP8X')
                        self.assertEqual(data[30:34], b'ALPH')
                        self.assertEqual((x, y), (0, 0))
                        self.assertLessEqual(right - x, img.width * .65)
                        self.assertLessEqual(bottom - y, img.height * .60)
                        self.assertEqual(frame[4:6], [0, logical[1] - (bottom - y)])
                        self.assertLessEqual(right - x, 68 * factor)
                        if length == 4:
                            self.assertEqual(bottom - y, 19 * factor)
                        self.assertEqual(frame[5] + frame[3], 24 * factor)
                    else:
                        self.assertTrue(x > 0 and y > 0 and right < img.width and bottom < img.height)
                        pixels = np.asarray(img)
                        self.assertLess(pixels[pixels[..., 3] >= 128, :3].max(), 250)

    def test_invisible_rotor_pivots_do_not_change_framing(self):
        from solbreaker.wot_pc.icons import _rasterize_tank_view

        part = self._part(8, 2)
        marker = self._part(1, 1)
        marker[0][:] = (100., -100., 2.)
        empty = tuple(field[:0] for field in part)
        for hud in (False, True):
            def render(parts):
                return _rasterize_tank_view(parts, 152, 48, 34, 41, silhouette=hud).tobytes()
            self.assertEqual(render([part]), render([empty, marker, part]))


class TestWotPcImporter(unittest.TestCase):
    def _sample_tri(self):
        pos = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype='<f4')
        nrm = np.array([[0.0, 0.0, 1.0], [0.0, 0.0, 1.0], [0.0, 0.0, 1.0]], dtype='<f4')
        uvs = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]], dtype='<f4')
        idx = np.array([[0, 1, 2]], dtype='<u2')
        return pos, nrm, uvs, idx

    def test_coord_conversion_and_gun_flip(self):
        pts = np.array([[1.0, 2.0, -3.0]], dtype='<f4')
        out = _bw_to_dava_pos(pts, (0.5, 1.0, 0.0), rot_y_180=True)
        # rot_y_180 -> (-1, 2, 3), + (0.5, 1.0, 0.0) -> (-0.5, 3.0, 3.0), DAVA (x, z, y) -> (-0.5, 3.0, 3.0)
        np.testing.assert_allclose(out, [[-0.5, 3.0, 3.0]], atol=1e-5)
        nrm = _bw_to_dava_norm(np.array([[0.0, 0.0, -1.0]], dtype='<f4'), rot_y_180=True)
        np.testing.assert_allclose(nrm, [[0.0, 1.0, 0.0]], atol=1e-5)

    def test_track_shoes_face_outward_on_a_closed_spline(self):
        from solbreaker.wot_pc.bigworld import PrimitiveMesh
        from solbreaker.wot_pc.tracked import _assemble_track_links

        pos = np.array([[0, .05, 0], [.2, 0, -.07], [-.2, 0, -.07]])
        norms = np.tile([0., 1., 0.], (3, 1))
        link = PrimitiveMesh(pos, norms, np.zeros((3, 2)), np.array([[0, 1, 2]]), ())
        points = np.array([
            [-1, 0, 0], [-1, 0, 1], [-1, .5, 1.5], [-1, 1, 1],
            [-1, 1, 0], [-1, 1, -1], [-1, .5, -1.5], [-1, 0, -1],
        ])
        mesh = _assemble_track_links(link, points, .13, 0)
        np.testing.assert_allclose(mesh.positions[0], [-1, -.05, 0], atol=1e-6)
        np.testing.assert_allclose(mesh.normals[0], [0, -1, 0], atol=1e-6)
        self.assertGreater(mesh.normals[mesh.positions[:, 1].argmax(), 1], .99)
        np.testing.assert_array_equal(mesh.indices.ravel(), np.arange(len(mesh.positions)))

    def test_damaged_belt_unseats_rear_wheel_and_leaves_front_intact(self):
        from solbreaker.wot_pc.sc2_patcher import _break_track_belt

        vertices = np.array([
            [1., -3., 0.], [1.4, -3., 0.], [1.4, -3., 1.], [1., -3., 1.],
            [1., 3., 0.], [1.4, 3., 0.], [1.4, 3., 1.], [1., 3., 1.],
        ], dtype='<f4')
        triangles = np.array([
            [0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7],
            [0, 4, 5], [0, 5, 1], [3, 7, 6], [3, 6, 2],
        ], dtype='<u2')
        cut_vertices, faces = _break_track_belt(vertices, triangles)
        np.testing.assert_array_equal(faces[:2], triangles[2:4])
        np.testing.assert_array_equal(cut_vertices[4:8], vertices[4:8])
        loose = cut_vertices[len(vertices):]
        self.assertGreater(float(loose[:, 1].min()), -2.3)
        self.assertGreater(float(loose[:, 0].max()), 1.65)
        self.assertLess(float(loose[loose[:, 1] < 0., 2].max()), .35)

    def test_wheel_faces_follow_the_original_bone(self):
        from solbreaker.wot_pc.bigworld import parse_primitive_pair
        from solbreaker.wot_pc.tracked import _bound_wheel_components

        vertices = np.zeros((12, 40), dtype='u1')
        # Rear idler, roadwheel rim, detached roadwheel cap, blended mounting bracket.
        positions = vertices[:, :12].view('<f4')
        positions[:, 2] = np.repeat([-2., 1., 1., 0.], 3)
        vertices[:, 26] = np.repeat([3, 6, 6, 6], 3)
        vertices[:, 30] = np.repeat([255, 255, 255, 204], 3)
        payload = struct.pack('<64sI64sI', b'BPVT', 0, b'set3/xyznuviiiwwtbpc', len(vertices))
        indices = struct.pack('<64sII', b'list', 12, 0) + np.arange(12, dtype='<u2').tobytes()
        mesh = parse_primitive_pair(indices, payload + vertices.tobytes())
        wheels = _bound_wheel_components(mesh, ('V_BlendBone', 'WD_R0_BlendBone', 'W_R0_BlendBone'))
        self.assertEqual([(t.tolist(), follows_ground) for t, follows_ground in wheels], [
            ([1, 2], True), ([0], False),
        ])

    def test_reflected_chassis_swaps_ends_without_swapping_tracks(self):
        from solbreaker.wot_pc.bigworld import PrimitiveMesh
        from solbreaker.wot_pc.tracked import _reflect_chassis_longitudinal

        pos = np.array([[1., .5, 2.5], [1.2, .5, 2.5], [1.2, .8, 2.5]])
        norms = np.tile([0., 0., 1.], (3, 1))
        tri = np.array([[0, 1, 2]])
        mesh = PrimitiveMesh(pos, norms, np.zeros((3, 2)), tri, ())
        aligned = _reflect_chassis_longitudinal(mesh)
        np.testing.assert_array_equal(aligned.positions[:, :2], pos[:, :2])
        np.testing.assert_array_equal(aligned.positions[:, 2], -pos[:, 2])
        np.testing.assert_array_equal(aligned.normals[:, 2], -norms[:, 2])
        np.testing.assert_array_equal(aligned.indices, [[0, 2, 1]])

    def test_articulated_lods_survive_template_roundtrip(self):
        from solbreaker.wot_pc.sc2_patcher import _build_tank_sc2_from_template

        pos, nrm, uv, idx = self._sample_tri()
        name = 'chassis_wheel_L_11'
        node = dict(name=name, mat_name='wing', albedo_tex='images/wing.tex',
                    positions=pos, normals=nrm, uvs=uv, indices=idx)
        sc2, scg = _build_sc2_scg('Plane', [node], flat_root=False, collision_mode=False)
        with tempfile.TemporaryDirectory() as td:
            model, data = (Path(td) / ('Plane.' + ext + '.dvpl') for ext in ('sc2', 'scg'))
            # Start from one M103-style wheel batch. A second import must
            # replace the two added LODs in place without accumulating copies.
            for scale in (.5, .75):
                model.write_bytes(dvpl.encode(sc2))
                data.write_bytes(dvpl.encode(scg))
                levels = {lod: dict(node, positions=pos * scale ** lod) for lod in (1, 2)}
                sc2, scg = _build_tank_sc2_from_template(
                    model, data, 'Plane', [dict(node, lod_meshes=levels)],
                )
                model.write_bytes(dvpl.encode(sc2))
                data.write_bytes(dvpl.encode(scg))
                root = dava_scene.scene(model)['#hierarchy'][0]
                self.assertEqual([x['name'] for x in root['#hierarchy']], [name])
                comps = root['#hierarchy'][0]['components']
                ro = next(c['rc.renderObj'] for c in comps.values()
                          if isinstance(c, dict) and 'rc.renderObj' in c)
                geo = dava_scene.geometry(data)
                self.assertEqual(len(geo), 3)
                self.assertEqual(ro['ro.batchCount'], 3)
                batches = ro['ro.batches']
                self.assertEqual(len({b['rb.nmatname'] for b in batches.values()}), 1)
                for lod in range(3):
                    self.assertEqual(ro[f'rb{lod}.lodIndex'], lod)
                    batch = batches[f'{lod:04d}']
                    mesh = geo[batch['rb.datasource']]
                    np.testing.assert_array_equal(mesh.vertices, pos * scale ** lod)

    def test_visual_and_collision_sc2_scg_roundtrip(self):
        pos, nrm, uvs, idx = self._sample_tri()
        vis_sc2, vis_scg = _build_sc2_scg(
            'TestTank',
            [{
                'name': 'hull',
                'positions': pos,
                'normals': nrm,
                'uvs': uvs,
                'indices': idx,
                'mat_name': 'test_mat',
                'albedo_tex': 'images/test.tex',
            }],
            flat_root=False,
            collision_mode=False,
        )
        coll_sc2, coll_scg = _build_sc2_scg(
            'france-TestTank',
            [{
                'name': 'hull',
                'positions': pos,
                'normals': nrm,
                'uvs': uvs,
                'indices': idx,
                'mat_name': 'armor_1',
                'armor_id': 1,
            }],
            flat_root=True,
            collision_mode=True,
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / 'vis.sc2.dvpl').write_bytes(dvpl.encode(vis_sc2))
            (root / 'vis.scg.dvpl').write_bytes(dvpl.encode(vis_scg))
            (root / 'coll.sc2.dvpl').write_bytes(dvpl.encode(coll_sc2))
            (root / 'coll.scg.dvpl').write_bytes(dvpl.encode(coll_scg))

            v_sc = dava_scene.scene(root / 'vis.sc2.dvpl')
            v_geo = dava_scene.geometry(root / 'vis.scg.dvpl')
            self.assertEqual(v_sc['#hierarchy'][0]['name'], 'TestTank')
            self.assertEqual(v_sc['#hierarchy'][0]['#hierarchy'][0]['name'], 'hull')
            v_mesh = next(iter(v_geo.values()))
            self.assertEqual(v_mesh.vertices.shape, (3, 3))
            self.assertIsNone(v_mesh.material_ids)

            c_sc = dava_scene.scene(root / 'coll.sc2.dvpl')
            c_geo = dava_scene.geometry(root / 'coll.scg.dvpl')
            self.assertEqual(c_sc['#hierarchy'][0]['name'], 'hull')
            c_mesh = next(iter(c_geo.values()))
            self.assertIsNotNone(c_mesh.material_ids)
            np.testing.assert_array_equal(c_mesh.material_ids, [1, 1, 1])


class TestSteamPackages(unittest.TestCase):
    @staticmethod
    def write_package(path):
        with ZipFile(path, 'w') as archive:
            archive.writestr('asset', b'fixture')

    def test_steam_uses_current_manifest_validates_cache_and_accepts_new_part_numbers(self):
        from solbreaker.wot_pc import depot

        with tempfile.TemporaryDirectory() as temporary:
            cache = Path(temporary).resolve()
            packages = cache/depot.PACKAGE_PATH
            packages.mkdir(parents=True)
            self.write_package(packages/'scripts.pkg')

            def download(argv):
                patterns = Path(argv[argv.index('-filelist') + 1]).read_text().splitlines()
                self.assertIn('regex:^(?:[a-z0-9_-]+/)?res/packages/vehicles_level_06(?:-part\\d+)?\\.pkg$', patterns)
                self.assertNotIn('-depot', argv)
                self.assertNotIn('-manifest', argv)
                self.assertIn('-validate', argv)
                self.assertIn('-qr', argv)
                self.assertTrue((packages/'scripts.pkg').is_file())
                for family in set(depot.PACKAGE_GROUPS)-{'scripts'}:
                    self.write_package(packages/f'{family}-part27.pkg')
                return 0

            self.assertEqual(depot.download_packages(cache, downloader='DepotDownloader',
                                                    run_command=download), packages)

    def test_steam_accepts_non_ru_regional_package_folders(self):
        from solbreaker.wot_pc import depot

        with tempfile.TemporaryDirectory() as temporary:
            cache = Path(temporary).resolve()
            packages = cache/'eu/res/packages'

            def download(argv):
                self.assertNotIn('-depot', argv)
                packages.mkdir(parents=True, exist_ok=True)
                for family in depot.PACKAGE_GROUPS:
                    self.write_package(packages/f'{family}.pkg')
                return 0

            self.assertEqual(depot.download_packages(cache, downloader='DepotDownloader',
                                                    run_command=download), packages)

    def test_downloader_never_validates_through_a_hardlink_to_installed_packages(self):
        from solbreaker.wot_pc import depot

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root/'scripts.pkg'
            self.write_package(original)
            cache = root/'cache'
            packages = cache/depot.PACKAGE_PATH
            packages.mkdir(parents=True)
            os.link(original, packages/'scripts.pkg')
            runner = Mock()
            with self.assertRaisesRegex(ValueError, 'Linked path'):
                depot.download_packages(cache, downloader='DepotDownloader', run_command=runner)
            runner.assert_not_called()

    def test_incomplete_or_corrupt_current_packages_do_not_reach_the_importer(self):
        from solbreaker.wot_pc import depot

        with tempfile.TemporaryDirectory() as temporary:
            packages = Path(temporary)/depot.PACKAGE_PATH
            packages.mkdir(parents=True)
            for family in set(depot.PACKAGE_GROUPS)-{'scripts'}:
                self.write_package(packages/f'{family}.pkg')
            (packages/'scripts.pkg').write_bytes(b'incomplete')
            with self.assertRaisesRegex(ValueError, 'scripts'):
                depot.download_packages(temporary, downloader='DepotDownloader',
                                        run_command=lambda _: 0)


class ImportUpgradeTests(unittest.TestCase):
    def test_all_import_catalogs_register_against_1122_without_id_collisions(self):
        from solbreaker.client_upgrade import _restore_imports
        from solbreaker.wot_pc import pipeline, required
        from solbreaker.wot_pc.branches.czech_lt import SQUALL

        source = Path(__file__).resolve().parents[1]/'runtime/sense/pilot/client'
        if not source.is_dir():
            self.skipTest('pilot client not present')
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        specs = [v for branch, _ in required.branches().values() for v in branch.values()] + [SQUALL]
        vehicles = Path('Data/XML/item_defs/vehicles')
        for nation in {v.nation for v in specs}:
            src = source/vehicles/nation
            dest = root/'client'/vehicles/nation
            (dest/'components').mkdir(parents=True)
            shutil.copyfile(src/'list.xml.dvpl', dest/'list.xml.dvpl')
            for name in ('guns', 'shells', 'chassis', 'turrets', 'engines'):
                rel = Path('components')/f'{name}.xml.dvpl'
                shutil.copyfile(src/rel, dest/rel)
        # Catalog-only test. No PC archives, rendered models or localization files needed.
        self.enterContext(patch.object(required, '_missing_vehicles', return_value=set()))
        for name in ('ensure_string_localization', 'ensure_unlock_vehicle', 'register_tech_tree_entries'):
            self.enterContext(patch.object(pipeline, name))
        self.assertEqual(_restore_imports(root/'old', root), 28)
        for nation in {v.nation for v in specs}:
            dest = root/'client'/vehicles/nation
            guns = ET.fromstring(dvpl.read(dest/'components/guns.xml.dvpl'))
            shells = ET.fromstring(dvpl.read(dest/'components/shells.xml.dvpl'))
            listing = ET.fromstring(dvpl.read(dest/'list.xml.dvpl'))
            for spec in (v for v in specs if v.nation == nation):
                self.assertEqual(listing.findtext(spec.tag+'/id'), str(spec.vehicle_id))
                for gun in (spec, spec.stock, getattr(spec, 'alt_gun', None)):
                    if not gun or not gun.custom_shells:
                        continue
                    shots = guns.findall('shared/'+gun.gun_tag+'/shots/*')
                    self.assertEqual([s.tag for s in shots], [s.tag for s in gun.custom_shells])
                    for shot, expected in zip(shots, gun.custom_shells, strict=True):
                        self.assertIsNone(shot.find('piercingPower'))
                        shell = shells.find(shot.tag)
                        self.assertEqual(shell.findtext('id'), str(expected.shell_id))
                        self.assertEqual(shell.findtext('damage/armor'), str(expected.damage))
                        self.assertEqual(int(shell.findtext('piercingPower').split()[0]), expected.pen100)


class RequiredWotPcAssetsTests(unittest.TestCase):
    def setUp(self):
        from solbreaker.wot_pc import required

        self.required = required
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.lab = Path(folder.name)
        self.data = self.lab/'client/Data'
        (self.lab/'WoT').mkdir()
        self.spec = SimpleNamespace(nation='usa', nation_dir='American', tag='testTank', vehicle_id=123)
        self.install = Mock(side_effect=self.write_assets)
        self.enterContext(patch.object(required, 'branches', return_value={'test': (
            {self.spec.tag: self.spec}, self.install)}))
        self.enterContext(patch.object(required, 'ensure_lab', return_value=(self.lab, {})))
        self.enterContext(patch.object(required, 'client_configuration_access', return_value=nullcontext()))
        self.enterContext(patch.object(required, 'require_executable_idle'))

    def write_assets(self, *args, **kwargs):
        listing = self.data/'XML/item_defs/vehicles/usa/list.xml.dvpl'
        listing.parent.mkdir(parents=True, exist_ok=True)
        listing.write_bytes(dvpl.encode(b'<list><testTank><id>123</id></testTank></list>'))
        for name in self.required._vehicle_files(self.spec):
            resource = self.data/name
            resource.parent.mkdir(parents=True, exist_ok=True)
            resource.write_bytes(dvpl.encode(b'asset'))
        return [{'tag': self.spec.tag}]

    def test_incomplete_files_block_launch_and_completed_import_is_reused(self):
        self.assertFalse(self.required.assets_ready(self.lab))
        self.required.install_required(self.lab, packages=self.lab/'WoT', report=lambda _: None)
        self.assertTrue(self.required.assets_ready(self.lab))
        with patch('solbreaker.wot_pc.depot.download_packages') as download:
            self.required.install_required(self.lab)
            download.assert_not_called()
        self.install.assert_called_once()
        (self.data/self.required._vehicle_files(self.spec)[-1]).unlink()
        self.assertFalse(self.required.assets_ready(self.lab))

    def test_partial_import_never_unlocks_play(self):
        self.install.side_effect = None
        self.install.return_value = []
        with self.assertRaisesRegex(ValueError, 'отсутствуют танки'):
            self.required.install_required(self.lab, packages=self.lab/'WoT', report=lambda _: None)
        self.assertFalse(self.required.assets_ready(self.lab))

    def make_cache(self, root):
        from solbreaker.wot_pc import depot

        cached = root/depot.PACKAGE_PATH
        cached.mkdir(parents=True)
        for family in depot.PACKAGE_GROUPS:
            with ZipFile(cached/f'{family}.pkg', 'w') as archive:
                archive.writestr('placeholder.txt', b'ok')
        return cached

    def test_reuses_valid_cache_without_launching_downloader(self):
        cached = self.make_cache(self.lab/'runtime/wot-pc-cache')
        with patch('solbreaker.wot_pc.depot.download_packages') as download:
            self.required.install_required(self.lab, report=lambda _: None)
            download.assert_not_called()
        self.assertTrue(self.required.assets_ready(self.lab))
        self.install.assert_called_once()
        self.assertEqual(self.install.call_args.args[0], cached.resolve())
        self.assertTrue((cached/'scripts.pkg').exists())  # No downloader metadata.

    def test_release_downloads_only_after_success_and_keep_audio_and_unrelated_files(self):
        root = self.lab/'runtime/wot-pc-cache'
        cached = self.make_cache(root)
        (root/'.DepotDownloader').mkdir()
        (root/'.DepotDownloader/depot.config').write_bytes(b'depot')
        (cached/'vehicles_level_06.pkg').rename(cached/'vehicles_level_06-part12.pkg')
        for name in ('custom.sbpack', 'vehicles_level_11.pkg', 'old.wotbreplay'):
            (cached/name).write_bytes(b'user')
        self.install.side_effect = InterruptedError()
        with self.assertRaises(InterruptedError):
            self.required.install_required(self.lab, report=lambda _: None)
        self.assertTrue((cached/'scripts.pkg').exists())
        self.install.side_effect = self.write_assets
        with patch('solbreaker.wot_pc.depot.download_packages') as download:
            self.required.install_required(self.lab, report=lambda _: None)
            download.assert_not_called()
        self.assertTrue(self.required.assets_ready(self.lab))
        self.assertEqual({p.name for p in cached.iterdir()},
                         {'audioww.pkg', 'custom.sbpack', 'vehicles_level_11.pkg', 'old.wotbreplay'})
        self.assertEqual(self.required.retire_import_packages(self.lab), 0)

    def test_upgrade_retains_incomplete_staging_and_linked_packages(self):
        root = self.lab/'runtime/wot-pc-cache'
        cached = self.make_cache(root)
        self.write_assets()
        staging = root/'.DepotDownloader/staging'
        staging.mkdir(parents=True)
        (root/'.DepotDownloader/depot.config').touch()
        (staging/'partial').write_bytes(b'resume')
        self.assertEqual(self.required.retire_import_packages(self.lab), 0)
        self.assertEqual((staging/'partial').read_bytes(), b'resume')
        (staging/'partial').unlink()
        link = self.lab/'WoT/scripts.pkg'
        os.link(cached/'scripts.pkg', link)
        self.assertEqual(self.required.retire_import_packages(self.lab), 0)
        link.unlink()
        scripts = cached/'scripts.pkg'
        original = scripts.read_bytes()
        scripts.write_bytes(b'partial')
        self.assertEqual(self.required.retire_import_packages(self.lab), 0)
        scripts.write_bytes(original)
        expected = sum(p.stat().st_size for p in cached.iterdir() if p.name != 'audioww.pkg')
        self.assertEqual(self.required.retire_import_packages(self.lab), expected)
        self.assertFalse(scripts.exists())

    def test_explicit_packages_are_never_retired_even_with_downloader_metadata(self):
        root = self.lab/'WoT'
        cached = self.make_cache(root)
        (root/'.DepotDownloader').mkdir()
        (root/'.DepotDownloader/depot.config').touch()
        self.required.install_required(self.lab, packages=cached, report=lambda _: None)
        self.assertEqual(self.required.retire_import_packages(self.lab, cache=root), 0)
        self.assertTrue((cached/'scripts.pkg').exists())

    def test_external_cache_requires_ownership_and_completed_installation(self):
        root = self.lab/'external'/self.required.CUSTOM_CACHE_SUBDIR
        cached = self.make_cache(root)
        (root/'.DepotDownloader').mkdir()
        (root/'.DepotDownloader/depot.config').touch()
        pointer = self.lab/self.required.CACHE_POINTER
        pointer.parent.mkdir()
        pointer.write_text(str(root), encoding='utf-8')
        marker = root/self.required.CUSTOM_CACHE_MARKER
        marker.write_text('solbreaker-wot-pc-cache\n', encoding='ascii')
        self.assertEqual(self.required.retire_import_packages(self.lab, cache=root), 0)
        self.write_assets()
        self.assertEqual(self.required.retire_import_packages(self.lab), 0)
        marker.write_text('foreign', encoding='ascii')
        self.assertEqual(self.required.retire_import_packages(self.lab, cache=root), 0)
        self.assertTrue((cached/'scripts.pkg').exists())
        marker.write_text('solbreaker-wot-pc-cache\n', encoding='ascii')
        self.assertGreater(self.required.retire_import_packages(self.lab, cache=root), 0)
        self.assertTrue((cached/'audioww.pkg').exists())
        self.assertFalse((cached/'scripts.pkg').exists())

    def test_selecting_a_populated_external_folder_does_not_claim_its_files(self):
        root = self.lab/'external'/self.required.CUSTOM_CACHE_SUBDIR
        cached = self.make_cache(root)
        (root/'.DepotDownloader').mkdir()
        (root/'.DepotDownloader/depot.config').touch()
        self.required.install_required(self.lab, cache_dir=root, report=lambda _: None)
        self.assertTrue(self.required.assets_ready(self.lab))
        self.assertFalse((root/self.required.CUSTOM_CACHE_MARKER).exists())
        self.assertTrue((cached/'scripts.pkg').is_file())
        self.assertEqual(self.required.clear_package_cache(self.lab), 0)
        self.assertTrue((cached/'scripts.pkg').is_file())

    def test_choose_packages_resolves_nested_res_packages(self):
        from solbreaker.wot_pc import depot

        nested = self.lab/'WoT'/'ru/res/packages'
        nested.mkdir(parents=True)
        for family in depot.PACKAGE_GROUPS:
            with ZipFile(nested/f'{family}.pkg', 'w') as archive:
                archive.writestr('placeholder.txt', b'ok')
        self.required.install_required(self.lab, packages=self.lab/'WoT', report=lambda _: None)
        self.assertEqual(self.install.call_args.args[0], nested.resolve())

    def test_catalog_update_preserves_hardlinked_original(self):
        from solbreaker.wot_pc.blitz_xml import register_shell

        folder = self.data/'XML/item_defs/vehicles/usa/components'
        folder.mkdir(parents=True)
        original = self.lab/'original.dvpl'
        content = dvpl.encode(b'<shells><Donor><id>1</id><damage><armor>25</armor></damage></Donor></shells>')
        original.write_bytes(content)
        local = folder/'shells.xml.dvpl'
        os.link(original, local)
        register_shell(self.lab/'client', 'usa', 'Custom', 2, 'Donor', damage_armor=50)
        self.assertEqual(original.read_bytes(), content)
        self.assertIn(b'<Custom>', dvpl.read(local))


    def test_completed_branch_is_not_reinstalled_when_an_update_adds_another(self):
        self.write_assets()
        new = SimpleNamespace(nation='usa', nation_dir='American', tag='newTank', vehicle_id=124)
        install_new = Mock(return_value=[])
        registry = {'old': ({self.spec.tag: self.spec}, self.install),
                    'new': ({new.tag: new}, install_new)}
        with patch.object(self.required, 'branches', return_value=registry):
            with self.assertRaisesRegex(ValueError, 'отсутствуют танки'):
                self.required.install_required(self.lab, packages=self.lab/'WoT', report=lambda _: None)
        self.install.assert_not_called()
        install_new.assert_called_once_with(self.lab/'WoT', self.lab/'client', tanks=[new.tag])


class CzechLightTankTests(unittest.TestCase):
    def test_czech_tanks_use_levels_covered_by_selective_download(self):
        from solbreaker.autocannon import HEAT_PER_ROUND, ROUND_INTERVAL
        from solbreaker.wot_pc.branches.czech_lt import SQUALL, install_czech_lt_branch
        from solbreaker.wot_pc.depot import PACKAGE_GROUPS
        from solbreaker.wot_pc.required import branches

        specs, installer = branches()['czech-lt']
        self.assertIs(installer, install_czech_lt_branch)
        self.assertEqual([spec.tier for spec in specs.values()], [7, 8, 9, 10])
        self.assertNotIn(SQUALL.tag, specs)
        for spec in (*specs.values(), SQUALL):
            self.assertIn(f'vehicles_level_{spec.tier:02d}', PACKAGE_GROUPS)
            self.assertEqual(spec.nation, 'european')
            self.assertIsNone(spec.burst)
            if spec.gun_tag in HEAT_PER_ROUND:
                self.assertEqual(spec.clip[1], round(60 / ROUND_INTERVAL))
                self.assertEqual(spec.gun_effects, 'wpn_shot_auto')
            else:
                self.assertEqual(spec.clip, (5, 45))
        with patch('solbreaker.wot_pc.branches.czech_lt.install_tracked_vehicle') as install:
            install_czech_lt_branch(Path('packages'), Path('client'), tanks=[SQUALL.tag])
        install.assert_called_once_with(Path('packages'), Path('client'), SQUALL, render_icons=True)

    def test_prepared_czech_assets_are_refreshed_when_the_native_flag_is_missing(self):
        from solbreaker.wot_pc.required import _missing_vehicles, _vehicle_files, branches

        specs, _ = branches()['czech-lt']
        spec = next(iter(specs.values()))
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary)
            listing = data / f'XML/item_defs/vehicles/{spec.nation}/list.xml.dvpl'
            listing.parent.mkdir(parents=True)
            listing.write_bytes(dvpl.encode(
                f'<root><{spec.tag}><id>{spec.vehicle_id}</id></{spec.tag}></root>'.encode()))
            paths = [data / relative for relative in _vehicle_files(spec)]
            for path in paths:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(dvpl.encode(b'<root/>'))
            self.assertEqual(_missing_vehicles(data, [spec]), {spec.tag})
            paths[0].write_bytes(dvpl.encode(b'<root><subnation>czech</subnation></root>'))
            self.assertEqual(_missing_vehicles(data, [spec]), set())

    def test_gun_burst_is_explicit_and_component_ids_stay_unique(self):
        from xml.etree import ElementTree
        from solbreaker.wot_pc.blitz_xml import register_component

        with tempfile.TemporaryDirectory() as temporary:
            client = Path(temporary)
            guns = client/'Data/XML/item_defs/vehicles/european/components/guns.xml.dvpl'
            guns.parent.mkdir(parents=True)
            guns.write_bytes(dvpl.encode(
                b'<root><ids><Donor>1</Donor></ids><shared><Donor>'
                b'<burst><count>2</count><rate>320</rate></burst></Donor></shared></root>'))
            register_component(client, 'european', 'guns', 'Auto', 2,
                               shared_template='Donor', clip=(30, 120), burst=(5, 600))
            register_component(client, 'european', 'guns', 'Single', 3, shared_template='Donor')
            root = ElementTree.fromstring(dvpl.read(guns))
            self.assertEqual(root.findtext('shared/Auto/burst/count'), '5')
            self.assertEqual(root.findtext('shared/Auto/burst/rate'), '600')
            self.assertIsNone(root.find('shared/Single/burst'))
            with self.assertRaisesRegex(ValueError, 'already belongs to'):
                register_component(client, 'european', 'guns', 'Collision', 2)

    def test_fast_gun_media_uses_only_the_selected_short_sample_ids(self):
        import struct
        from zipfile import ZipFile
        from solbreaker.wot_pc.wwise_patcher import _FAST_GUN_MEDIA, _fast_gun_wems, build_bnk_chunks

        with tempfile.TemporaryDirectory() as temporary:
            packages = Path(temporary)
            sample = b'RIFF' + b'\0' * 4 + b'WAVEfmt ' + b'\0' * 4
            sample += struct.pack('<HHI', 0x8311, 1, 48000) + b'\0' * 8
            ids = [_FAST_GUN_MEDIA['light'][0], _FAST_GUN_MEDIA['medium'][0], 11]
            didx = b''.join(struct.pack('<III', media, offset * len(sample), len(sample))
                            for offset, media in enumerate(ids))
            with ZipFile(packages/'audioww-part2.pkg', 'w') as archive:
                archive.writestr('audioww/fast_guns.bnk',
                                 build_bnk_chunks([(b'DIDX', didx), (b'DATA', sample * 3)]))
            self.assertEqual(_fast_gun_wems(packages), {'light': [sample], 'medium': [sample]})

    def test_clear_package_cache_removes_cache_and_rejects_symlinks(self):
        from solbreaker.wot_pc.required import clear_package_cache, package_cache_size

        with tempfile.TemporaryDirectory() as temporary:
            lab = Path(temporary) / 'lab'
            cache = lab / 'runtime' / 'wot-pc-cache' / 'ru' / 'res' / 'packages'
            cache.mkdir(parents=True)
            (lab / 'client').mkdir(parents=True)
            payload = cache / 'vehicles_level_10.pkg'
            payload.write_bytes(b'x' * 4096)

            self.assertEqual(package_cache_size(lab), 4096)
            self.assertEqual(clear_package_cache(lab), 4096)
            self.assertFalse((lab / 'runtime' / 'wot-pc-cache').exists())
            self.assertEqual(package_cache_size(lab), 0)
            self.assertEqual(clear_package_cache(lab), 0)

            outside = Path(temporary) / 'outside'
            outside.mkdir()
            (outside / 'keep.bin').write_bytes(b'1234')
            (lab / 'runtime' / 'wot-pc-cache').symlink_to(outside)
            with self.assertRaises(ValueError):
                clear_package_cache(lab)
            self.assertTrue((outside / 'keep.bin').exists())

    def test_custom_cache_dir_pointer_clear_and_disk_space_check(self):
        from unittest import mock
        from solbreaker.wot_pc.required import (
            CACHE_POINTER,
            CUSTOM_CACHE_MARKER,
            CUSTOM_CACHE_SUBDIR,
            clear_package_cache,
            current_cache_dir,
            install_required,
            package_cache_size,
        )

        with tempfile.TemporaryDirectory() as temporary:
            lab = Path(temporary) / 'lab'
            (lab / 'client' / 'Data').mkdir(parents=True)
            (lab / 'private').mkdir(parents=True)
            other_drive = Path(temporary) / 'disk_d'
            other_drive.mkdir()
            user_file = other_drive / 'important.txt'
            user_file.write_text('keep me', encoding='utf-8')

            # Low disk space check fails cleanly before launching DepotDownloader
            fake_lab = lambda p: (Path(p), {})
            with mock.patch('solbreaker.wot_pc.required.ensure_lab', side_effect=fake_lab), \
                 mock.patch('solbreaker.wot_pc.required.disk_free_bytes', return_value=2 * 1024 ** 3):
                with self.assertRaisesRegex(ValueError, 'Недостаточно места на диске'):
                    install_required(lab, cache_dir=other_drive)

            managed = other_drive / CUSTOM_CACHE_SUBDIR
            self.assertTrue((managed / CUSTOM_CACHE_MARKER).is_file())
            self.assertEqual(current_cache_dir(lab), managed)

            # Put a fake downloaded file inside the custom cache and verify clear_package_cache removes only managed dir
            pkg = managed / 'vehicles_level_10.pkg'
            pkg.write_bytes(b'y' * 8192)
            self.assertGreaterEqual(package_cache_size(lab), 8192)
            freed = clear_package_cache(lab)
            self.assertGreaterEqual(freed, 8192)
            self.assertFalse(managed.exists())
            self.assertFalse((lab / CACHE_POINTER).exists())
            self.assertTrue(user_file.is_file())


if __name__ == '__main__':
    unittest.main()
