import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
import zlib

from solbreaker import dvpl
from solbreaker.dava_proving_scene import _TypedReader, _components
from solbreaker.dava_scene import geometry
from solbreaker.sense_leakage.attachment_assets import DIRECTORY
from solbreaker.sense_leakage.vfx_assets import Mesh, build_model, demo_models, install


class SenseVfxAssetTests(unittest.TestCase):
    def test_prefabs_use_native_geometry_and_local_alpha_properties(self):
        models = demo_models()
        self.assertEqual(models, demo_models())
        with TemporaryDirectory() as path:
            scg = Path(path) / 'effect.scg'
            for model, (scene, polygons) in models.items():
                with self.subTest(model=model):
                    self.assertEqual(scene[:12], b'SFV2' + struct.pack('<II', 48, 1))
                    self.assertEqual(struct.unpack_from('<Q', scene, 36)[0], zlib.crc32(polygons))
                    archive = _TypedReader(scene[44:]).load()
                    materials = archive['#dataNodes'][1]
                    self.assertGreater(len(materials), 1)
                    for _, material in materials:
                        self.assertEqual(material['fxName'][1], f'~res:/{DIRECTORY}/Tint.material')
                        property_bytes = material['properties'][1]['flatColor'][1]
                        variant, count, *color = struct.unpack('<BI4f', property_bytes)
                        self.assertEqual((variant, count), (3, 1))
                        self.assertTrue(all(0 <= value <= 1 for value in color))
                        self.assertLess(color[-1], 1)
                    node = archive['#hierarchy'][1][0][1]
                    parts = _components(node)
                    self.assertEqual(set(parts), {'RenderComponent', 'TransformComponent'})
                    scg.write_bytes(polygons)
                    self.assertEqual(len(geometry(scg)), len(materials))

    def test_arbitrary_triangle_authoring_and_validation(self):
        part = Mesh('Panel', ((0., 0., 0.), (3., 0., 0.), (2., 4., 0.)), ((0, 1, 2),), (.5, .2, .7, .8))
        scene, scg = build_model('MyEffect', (part,))
        self.assertTrue(scene.startswith(b'SFV2'))
        self.assertTrue(scg.startswith(b'SCPG'))
        with self.assertRaisesRegex(ValueError, 'distinct'):
            build_model('Duplicates', (part, part))
        with self.assertRaisesRegex(ValueError, 'RGBA'):
            build_model('Invalid', (Mesh(part.name, part.vertices, part.triangles, (1., 1., 1., float('nan'))),))
        with self.assertRaisesRegex(ValueError, 'vertices'):
            build_model('Invalid', (Mesh(part.name, part.vertices, ((0, 1, 3),), part.color),))

    def test_private_install_writes_material_and_preserves_existing_files(self):
        with TemporaryDirectory() as path:
            root = Path(path)
            original, lab = root/'stock', root/'lab'
            (original/'Data').mkdir(parents=True)
            (lab/'client'/'Data').mkdir(parents=True)
            (lab/'private').mkdir()
            (lab/'manifest.json').write_text(json.dumps({'client': str(lab/'client'), 'game': str(original)}))
            install(lab)
            directory = lab/'client'/'Data'/DIRECTORY
            installed = sorted(directory.iterdir())
            first = {p.name: (p.stat().st_mtime_ns, dvpl.read(p)) for p in installed}
            self.assertEqual(len(first), 5)
            self.assertIn(b'FLATCOLOR', first['Tint.material.dvpl'][1])
            self.assertFalse((original/'Data'/DIRECTORY).exists())
            install(lab)
            self.assertEqual(first, {p.name: (p.stat().st_mtime_ns, dvpl.read(p)) for p in installed})


if __name__ == '__main__':
    unittest.main()
