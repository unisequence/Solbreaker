"""Unit tests for WoT PC -> Blitz 11.21 SC2/SCG importer."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from solbreaker import dava_scene, dvpl
from solbreaker.wot_pc_import import _build_sc2_scg, _bw_to_dava_pos, _bw_to_dava_norm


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
    def test_selective_download_and_verification(self):
        from solbreaker.wot_pc import depot

        data = {'cached.pkg': b'cached', 'required.pkg': b'required'}
        catalog = {name: (len(raw), hashlib.sha1(raw).hexdigest())
                   for name, raw in data.items()}

        with tempfile.TemporaryDirectory() as temporary, patch.object(depot, 'PACKAGES', catalog):
            cache = Path(temporary).resolve()
            packages = cache/depot.PACKAGE_PATH
            packages.mkdir(parents=True)
            (packages/'cached.pkg').write_bytes(data['cached.pkg'])

            def download(command, *, check):
                filelist = Path(command[command.index('-filelist') + 1])
                self.assertEqual(filelist.read_text().splitlines(), ['ru/res/packages/required.pkg'])
                self.assertEqual(command[command.index('-manifest') + 1], str(depot.MANIFEST))
                self.assertIn('-qr', command)
                (packages/'required.pkg').write_bytes(data['required.pkg'])
                return subprocess.CompletedProcess(command, 0)

            with patch.object(depot.subprocess, 'run', side_effect=download) as run:
                self.assertEqual(depot.download_packages(cache, downloader='DepotDownloader'), packages)
                self.assertEqual(depot.download_packages(cache), packages)
                run.assert_called_once()

            (packages/'required.pkg').write_bytes(b'wrong')
            with patch.object(depot.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)):
                with self.assertRaisesRegex(ValueError, 'required.pkg'):
                    depot.download_packages(cache, downloader='DepotDownloader')


if __name__ == '__main__':
    unittest.main()
