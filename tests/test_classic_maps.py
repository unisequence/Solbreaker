"""No Blitz resources are required for these scene and installer regressions."""
import hashlib
import io
import json
import math
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from solbreaker import classic_maps as classic, classic_map_sprites as art
from solbreaker import client_classic_maps as client, dava_classic_scene, dvpl
from solbreaker.collision_scene import batches
from solbreaker.dava_proving_scene import _Table, _entity
from solbreaker.dava_scene import active_nodes, scene
from solbreaker.map_catalog import (
    _spawn_points, expose_training_maps, load_map_spec, map_camouflage_slot, training_map_catalog,
)
from solbreaker.training_config import TrainingConfig


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def document(value):
    return dvpl.encode(yaml.safe_dump(value, allow_unicode=True).encode())


def fake_row(key):
    ident, stem = classic.MAPS[key]
    size = 7 if key == 'lake' else 5

    def waves(z):
        return [{'respawnNumber': 2, 'points': [[x, z] for x in (100, 120, 140)]},
                {'respawnNumber': 1, 'points': [[10*x, z] for x in range(size)]}]

    row = dict(id=ident, localName=f'{stem}/{stem}.sc2', levels=[1, 2],
               assaultRespawnPoints=dict(allies=waves(40), enemies=waves(-40)))
    if key == 'ordeal':
        row['tags'] = 'ordeal'
    else:
        row['avaliableInTrainingRoom'] = True
    return row


def legacy_scene(border=True):
    bbox = struct.pack('<6f', -300., -300., 0., 300., 300., 60.)
    render = {'rc.renderObj': (8, {'bbox': (6, bbox), 'hmap': (4, 'land.heightmap')})}
    nodes = [_entity('Landscape', 1, [('RenderComponent', render)])]
    if border:
        rect = struct.pack('<4f', -220., -210., 220., 210.)
        nodes.append(_entity('Border', 2, [('MapBorderComponent', {'mbc.rect': (6, rect)})]))
    fields = {'#hierarchy': (27, nodes), '#dataNodes': (27, [(8, {
        '##name': (4, 'SceneRenderConfig'), 'properties': (8, {}), 'flags': (8, {})})])}
    header = struct.pack('<4sII4sII12x', b'SFV2', 30, len(nodes), b'KA\x01\0', 0, 12)
    return dvpl.encode(header + _Table().encode(fields))


class ClassicMapTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_pinned_inventory_has_only_depot_paths(self):
        files = classic.inventory()
        self.assertEqual(len(files), 397)
        self.assertEqual(sum(r.size for r in files.values()), 92373292)
        self.assertEqual(sum(bool(r.fallback) for r in files.values()), 40)
        for name, row in files.items():
            self.assertTrue(classic._safe_path(name))
            self.assertRegex(row.digest, r'^[0-9a-f]{40}$' if row.fallback else r'^[0-9a-f]{64}$')
        for bad in ('Data/../outside.dvpl', '/Data/foo.dvpl', 'Data//item.dvpl',
                    'Data/x\\y.dvpl', 'Data/C:/danger.dvpl', 'Data/name\nother.dvpl'):
            self.assertFalse(classic._safe_path(bad))

    def test_v30_and_v41_have_matching_hierarchy(self):
        path = self.root/'scene.sc2.dvpl'
        original = legacy_scene()
        converted = dava_classic_scene.convert(original)
        self.assertEqual(dvpl.decode(converted)[4:8], struct.pack('<I', 41))
        self.assertEqual(scene(write(path, original)), scene(write(path, converted)))
        broken = dvpl.encode(dvpl.decode(original).replace(b'SFV2', b'FAIL', 1))
        with self.assertRaises(ValueError):
            dava_classic_scene.convert(broken)

    def test_legacy_tag_and_batch_switch_are_scoped_to_classics(self):
        node = {'components': {'0': {'comp.typename': 'CustomPropertiesComponent',
                                     'cpc.properties.archive': {'tags': 'tutorial'}}}}
        self.assertEqual(list(active_nodes([node], 'ordeal', classic=True)), [])
        self.assertEqual(len(list(active_nodes([node], 'ordeal'))), 1)
        obj = {'ro.batches': {'0': {'rb.datasource': 1}, '1': {'rb.datasource': 2}},
               'rb0.switchIndex': 0, 'rb1.switchIndex': 1}
        comps = {'SwitchComponent': {'sc.switchindex': 0}, 'RenderComponent': {'rc.renderObj': obj}}
        self.assertEqual(list(batches(comps, classic=True)), [{'rb.datasource': 1}])
        self.assertEqual(len(list(batches(comps))), 2)

    def test_7v7_and_invalid_reinforcements(self):
        for key in classic.MAPS:
            teams = _spawn_points(key, fake_row(key))
            self.assertEqual([len(team) for team in teams], [7, 7])
        self.assertEqual(_spawn_points('asia', fake_row('asia'))[0][-2:], ((100., 40.), (120., 40.)))
        row = fake_row('ordeal')
        row['assaultRespawnPoints']['enemies'][0]['points'] = []
        with self.assertRaises(ValueError):
            _spawn_points('ordeal', row)

    def test_missing_optional_map_does_not_break_saved_settings(self):
        self.assertIsNone(TrainingConfig(map='asia').map_id({6: 'rudniki'}))
        self.assertEqual(TrainingConfig(map='lake').map_id({24: 'lake'}), 24)
        with self.assertRaises(ValueError):
            TrainingConfig(map='unknown').map_id({6: 'rudniki'})
        self.assertEqual(map_camouflage_slot(24), map_camouflage_slot(2))

    def test_legacy_terrain_without_terrain_component(self):
        rows = {key: fake_row(key) for key in classic.MAPS}
        write(self.root/'Data/maps.yaml.dvpl', document({'maps': rows}))
        self.assertFalse(expose_training_maps({'maps': rows}))
        self.assertEqual(training_map_catalog(self.root), {})
        for key, (ident, stem) in classic.MAPS.items():
            root = self.root/'Data/3d/Maps'/stem
            write(root/f'{stem}.sc2.dvpl', legacy_scene(border=key != 'ordeal'))
            write(root/f'{stem}.scg.dvpl', dvpl.encode(b'SCPG'))
            heightmap = write(root/'land.heightmap.dvpl', dvpl.encode(struct.pack('<II8x', 2, 1)))
            write(root/'blitz/map_effects.yaml.dvpl', document({}))
            index = stem + ('.ordeal' if key == 'ordeal' else '') + '.lka.dvpl'
            write(root/'blitz'/index, dvpl.encode(b'index'))
            write(root/'blitz'/f'{stem}.mkm.dvpl',
                  dvpl.encode(struct.pack('<4s5I1x', b'kkm\0', 1, 2, 1, 0, 0)))
            spec = load_map_spec(self.root, key)
            self.assertEqual(spec.map_id, ident)
            self.assertEqual(spec.heightmap_path, heightmap)
            self.assertEqual(spec.lka_path.name, index)
            self.assertEqual(spec.bounds, (-300, -300, 300, 300) if key == 'ordeal'
                             else (-220, -210, 220, 210))
        # One partial folder cannot advertise a playable install.
        self.assertEqual(training_map_catalog(self.root), {})

    def test_catalog_guards_against_reusing_an_id_or_scene_name(self):
        row = fake_row('asia')
        for other in ({'alien': {'id': 17}}, {'asia': dict(row, localName='../oops.sc2')}):
            with self.assertRaisesRegex(ValueError, 'already in use'):
                client._catalog(document({'maps': other}), {'asia': row}, ['asia'])
        with self.assertRaisesRegex(ValueError, 'metadata'):
            client._catalog(document({'maps': {}}), {'asia': dict(row, id=22)}, ['asia'])

    def test_temple_donor_keeps_dds_header_and_changes_only_the_copy(self):
        raw = bytearray(699192)
        struct.pack_into('<4s8xII', raw, 0, b'DDS ', 1024, 1024)
        raw[84:88] = b'DXT1'
        src = 128 + (200*256+128)*8
        raw[src:src+8] = b'roof-tex'
        content = dvpl.encode(bytes(raw))
        result = dvpl.decode(dava_classic_scene.temple_tiles(content))
        self.assertEqual(len(result), len(raw))
        self.assertEqual(result[:128], bytes(raw[:128]))
        self.assertEqual(result[src-1024:src-1016], b'roof-tex')
        self.assertEqual(dvpl.decode(content), bytes(raw))
        with self.assertRaisesRegex(ValueError, 'donor'):
            dava_classic_scene.temple_tiles(dvpl.encode(b'invalid'))


def webp(width, height, color):
    from PIL import Image
    stream = io.BytesIO()
    Image.new('RGB', (width, height), color).save(stream, 'WEBP')
    return stream.getvalue()


def mock_stock(data):
    write(data/'maps.yaml.dvpl', document({'maps': {'rudniki': fake_row('asia') | {'id': 6}}}))
    for locale in ('en', 'ru', 'de'):
        write(data/f'Strings/{locale}.yaml.dvpl', document({'Local': 'unchanged'}))
    frames = [f'0 0 500 80 0 0 0 frame{i}' for i in range(36)]
    packed = art._frame(webp(2048, 1024, 'black'), ['1', '', '500 80', '36', *frames])
    write(data/(art.PICKER+'.packed.webp.dvpl'), dvpl.encode(packed))
    high = ['2', 'back_maps@2x0.packed.webp', 'back_maps@2x1.packed.webp', '1000 160', '36']
    write(data/(art.PICKER+'@2x.txt.dvpl'), dvpl.encode(('\n'.join(high + frames)+'\n').encode()))
    write(data/'3d/Maps/texture.dx11.dds.dvpl', dvpl.encode(b'stock'))


def mock_depot(root):
    inventory = {}

    def add(name, content, key=None):
        write(root/name, content)
        inventory[name] = classic.Resource(key, len(content), hashlib.sha256(content).hexdigest())

    add('Data/maps.yaml.dvpl', document({'maps': {key: fake_row(key) for key in classic.MAPS}}))
    for locale in ('ru', 'en'):
        add(f'Data/Strings/{locale}.yaml.dvpl', document({
            f'#maps:{key}:{stem}/{stem}.sc2': f'{locale} {key}' for key, (_, stem) in classic.MAPS.items()}))
    for key, (_, stem) in classic.MAPS.items():
        add(f'Data/3d/Maps/{stem}/{stem}.sc2.dvpl', legacy_scene(border=key != 'ordeal'), key)
        add(f'Data/3d/Maps/{stem}/{stem}.scg.dvpl', dvpl.encode(b'geometry'), key)
        for folder, atlas, sprite, width in (
                (f'Gfx/UI/BattleLoadingScreen/{key}', 'BackgroundLoading0', 'BackgroundLoading', 1024),
                (f'Gfx/UI/BattleScreenHUD/minimap/{key}', 'texture0', 'MiniMapSmall', 163),
                (f'Gfx2/UI/BattleScreenHUD/minimap/{key}', 'texture0', 'MiniMapSmall', 326)):
            add(f'Data/{folder}/{atlas}.dx11.webp.dvpl', dvpl.encode(webp(width, width, 'green')), key)
            lines = ['1', f'{atlas}.tex', f'{width} {width}', '1', f'0 0 {width} {width} 0 0 0 frame0']
            add(f'Data/{folder}/{sprite}.txt.dvpl', dvpl.encode(('\n'.join(lines)+'\n').encode()), key)
    original = dvpl.encode(b'original')
    inventory['Data/3d/Maps/00_global_content/extra.dx11.dds.dvpl'] = classic.Resource(
        'asia', len(original), hashlib.sha1(original, usedforsecurity=False).hexdigest(),
        'Data/3d/Maps/texture.dx11.dds.dvpl')
    return inventory


class ClassicInstallerTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.lab = self.root/'lab'
        self.game = self.root/'stock'
        self.source = self.root/classic.DEPOT_DIRECTORY
        self.client = self.lab/'client'
        self.data = self.client/'Data'
        self.data.mkdir(parents=True)
        mock_stock(self.game/'Data')
        for path in (self.game/'Data').iterdir():
            (self.data/path.name).symlink_to(path, target_is_directory=path.is_dir())
        self.manifest = dict(game=str(self.game), client=str(self.client), unrelated=7)
        write(self.lab/'manifest.json', json.dumps(self.manifest).encode())
        self.inventory = mock_depot(self.source)
        for module, name, result in (
                (classic, 'inventory', self.inventory),
                (dava_classic_scene, 'lighting_template', (8, {'Default': (27, [])}))):
            mock = patch.object(module, name, return_value=result)
            mock.start()
            self.addCleanup(mock.stop)

    def test_auto_install_localized_sd_and_hd_and_donor_upgrade(self):
        client.install_available(self.lab, self.manifest)
        maps = yaml.safe_load(dvpl.read(self.data/'maps.yaml.dvpl'))['maps']
        self.assertEqual(list(maps), ['rudniki', 'asia', 'ordeal', 'lake'])
        for key, (ident, stem) in classic.MAPS.items():
            self.assertTrue(maps[key]['avaliableInTrainingRoom'])
            self.assertEqual(training_map_catalog(self.client)[ident], key)
            self.assertNotIn('levels', maps[key])
            self.assertEqual(maps[key]['spriteFrame'], classic.frame_index(key))
            for folder, size in (('MiniMapSmall', 252), ('MiniMapSmall@2x', 504)):
                raw = dvpl.read(self.data/f'Gfx/UI/BattleScreenHUD/minimap/{key}/{folder}.packed.webp.dvpl')
                self.assertIn(f'0 0 {size} {size} 0 0 0 frame0'.encode(), raw)
            self.assertTrue((self.data/f'Gfx/UI/BattleLoadingScreen/{key}/BackgroundLoading.packed.webp.dvpl').is_file())
            scene_data = dvpl.read(self.data/f'3d/Maps/{stem}/{stem}.sc2.dvpl')
            self.assertEqual(scene_data[:8], b'SFV2'+struct.pack('<I', 41))
        self.assertIn(b'frame38', dvpl.read(self.data/(art.PICKER+'.packed.webp.dvpl')))
        self.assertIn(b'back_maps@2x2.packed.webp', dvpl.read(self.data/(art.PICKER+'@2x.txt.dvpl')))
        key = '#maps:ordeal:15_ordeal_ord/15_ordeal_ord.sc2'
        for locale, expected in (('ru', 'Испытание'), ('en', 'en ordeal'), ('de', 'en ordeal')):
            table = yaml.safe_load(dvpl.read(self.data/f'Strings/{locale}.yaml.dvpl'))
            self.assertEqual(table[key], expected)
            self.assertEqual(table['Local'], 'unchanged')
        extra = next(n for n, r in self.inventory.items() if r.fallback)
        self.assertEqual(dvpl.read(self.client/extra), b'stock')
        old = json.loads((self.lab/'manifest.json').read_text())
        self.assertEqual(old['unrelated'], 7)
        self.assertEqual(old['classic_maps']['substitutions'], [extra])
        with patch.object(client, 'install', side_effect=AssertionError('unexpected conversion')):
            client.install_available(self.lab, old)
        write(self.source/extra, dvpl.encode(b'original'))
        client.install_available(self.lab, old)
        self.assertEqual(dvpl.read(self.client/extra), b'original')
        self.assertEqual(json.loads((self.lab/'manifest.json').read_text())['classic_maps']['substitutions'], [])
        self.assertNotIn(17, training_map_catalog(self.game))
        self.assertFalse((self.game/extra).exists())

    def test_partial_download_and_removed_overlay_hide_only_the_missing_map(self):
        missing = 'Data/3d/Maps/15_ordeal_ord/15_ordeal_ord.scg.dvpl'
        geometry = (self.source/missing).read_bytes()
        (self.source/missing).unlink()
        client.install_available(self.lab, self.manifest)
        self.assertNotIn(22, training_map_catalog(self.client))
        self.assertEqual(training_map_catalog(self.client)[17], 'asia')
        self.assertEqual(training_map_catalog(self.client)[24], 'lake')
        write(self.source/missing, geometry)
        client.install_available(self.lab, self.manifest)
        self.assertEqual(training_map_catalog(self.client)[22], 'ordeal')
        self.source.rename(self.root/'removed')
        manifest = json.loads((self.lab/'manifest.json').read_text())
        (self.client/missing).unlink()
        self.assertNotIn(22, training_map_catalog(self.client))
        client.install_available(self.lab, manifest)
        self.assertNotIn('ordeal', yaml.safe_load(dvpl.read(self.data/'maps.yaml.dvpl'))['maps'])
        self.assertEqual(training_map_catalog(self.client)[24], 'lake')

    def test_truncated_minimap_is_hidden_then_restored_from_local_depot(self):
        client.install_available(self.lab, self.manifest)
        minimap = self.data/'Gfx/UI/BattleScreenHUD/minimap/lake/MiniMapSmall@2x.packed.webp.dvpl'
        original = minimap.read_bytes()
        minimap.write_bytes(original[:12])
        self.assertNotIn(24, training_map_catalog(self.client))
        self.assertIn(17, training_map_catalog(self.client))
        client.install_available(self.lab, self.manifest)
        self.assertEqual(minimap.read_bytes(), original)
        self.assertEqual(training_map_catalog(self.client)[24], 'lake')

    def test_checksum_error_precedes_all_writes_and_never_uses_an_invalid_texture(self):
        extra = next(n for n, r in self.inventory.items() if r.fallback)
        write(self.source/extra, dvpl.encode(b'altered!'))
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            client.install(self.lab, self.manifest, self.source)
        self.assertTrue((self.data/'maps.yaml.dvpl').is_symlink())
        self.assertFalse((self.client/extra).exists())
        self.assertEqual(json.loads((self.lab/'manifest.json').read_text()), self.manifest)
        with self.assertLogs(client.__name__, 'WARNING'):
            client.install_available(self.lab, self.manifest)
        self.assertNotIn(17, training_map_catalog(self.client))
        self.assertEqual(training_map_catalog(self.client)[22], 'ordeal')

    def test_standalone_copy_can_be_reimported_without_extending_twice(self):
        client.install(self.lab, self.manifest, self.source)
        old = json.loads((self.lab/'manifest.json').read_text())
        # Exercise the third HD page as an input, as on a migrated Windows copy.
        output = art.picker(self.data, {}, installed=self.data)
        lines = dvpl.decode(output[art.PICKER+'@2x.txt.dvpl']).decode().splitlines()
        self.assertEqual(lines.count('back_maps@2x2.packed.webp'), 1)
        self.assertEqual(lines[5], '39')
        self.assertEqual(len(lines), 45)
        self.assertFalse(client.install(self.lab, old, self.source)['changed'])

    def test_depot_next_to_original_launcher_download_survives_adoption(self):
        from solbreaker import managed_depot
        fingerprint = 'c'*64
        base = self.root/'downloads'
        folder = self.root/'cache/.solbreaker-resources'/(str(managed_depot.STEAM_MANIFEST) + '-' + fingerprint[:16])
        write(folder/managed_depot.MARKER, json.dumps({
            'source': str(base/managed_depot.DEPOT_FOLDER), 'fingerprint': fingerprint}).encode())
        base.mkdir()
        target = self.source.rename(base/classic.DEPOT_DIRECTORY)
        self.assertEqual(list(classic.depot_roots(self.lab, {'game': str(folder)})), [target])

    def test_preparation_finds_depot_next_to_final_lab(self):
        target = self.lab
        self.lab = self.lab.rename(self.root/'private-stage')
        self.client = self.lab/'client'
        self.manifest['client'] = str(self.client)
        write(self.lab/'manifest.json', json.dumps(self.manifest).encode())
        destination = self.root/'installation'
        destination.mkdir()
        self.source.rename(destination/classic.DEPOT_DIRECTORY)
        client.install_available(self.lab, self.manifest, destination=destination/target.name)
        self.assertEqual(training_map_catalog(self.client)[22], 'ordeal')

    def test_missing_classic_maps_and_standalone_download_install(self):
        from unittest.mock import patch
        from solbreaker import desktop_classic_maps

        self.assertTrue(desktop_classic_maps.missing_classic_maps(self.lab))
        self.assertFalse(desktop_classic_maps.missing_classic_maps(''))
        self.assertFalse(desktop_classic_maps.missing_classic_maps(self.root / 'nonexistent'))

        # Mark all 3 maps installed in manifest + directories present
        for _, stem in classic.MAPS.values():
            (self.client / 'Data/3d/Maps' / stem).mkdir(parents=True, exist_ok=True)
        manifest = json.loads((self.lab / 'manifest.json').read_text())
        manifest['classic_maps'] = {'revision': client.REVISION, 'maps': sorted(classic.MAPS)}
        (self.lab / 'manifest.json').write_text(json.dumps(manifest))
        self.assertFalse(desktop_classic_maps.missing_classic_maps(self.lab))

        # Verify download_and_install invokes DepotDownloader with classic manifest + calls restore
        (self.lab / 'private').mkdir(exist_ok=True)
        calls = []

        def fake_run(args, cwd, env):
            calls.append((list(args), Path(cwd), dict(env)))

        with patch('solbreaker.desktop_classic_maps.steam_depot.bundled_downloader', return_value='/bin/dd'), \
             patch('solbreaker.desktop_classic_maps.client_classic_maps.restore', return_value={'maps': ['asia']}) as restore:
            res = desktop_classic_maps.download_and_install(self.lab, run=fake_run)
        self.assertEqual(res, {'maps': ['asia']})
        self.assertEqual(len(calls), 1)
        args, _, _ = calls[0]
        self.assertIn(classic.DEPOT_MANIFEST, args)
        self.assertIn('-filelist', args)
        restore.assert_called_once_with(self.lab, self.lab.parent / classic.DEPOT_DIRECTORY)


@unittest.skipUnless(os.environ.get('SOLBREAKER_CLASSIC_DEPOT') and os.environ.get('SOLBREAKER_CLASSIC_CLIENT'),
                     'Set SOLBREAKER_CLASSIC_DEPOT and SOLBREAKER_CLASSIC_CLIENT for local map checks')
class LocalClassicIntegrationTests(unittest.TestCase):
    def test_original_and_installed_scenes_support_both_teams(self):
        from solbreaker.armor import load_battle_vehicle
        from solbreaker.collision import CollisionScene, CollisionWorld, Pose
        from solbreaker.terrain import MapTerrain

        source = Path(os.environ['SOLBREAKER_CLASSIC_DEPOT'])
        game = Path(os.environ['SOLBREAKER_CLASSIC_CLIENT'])
        vehicle = load_battle_vehicle(game, 'germany', 'Maus')
        for key, (ident, _) in classic.MAPS.items():
            reference = None
            for root in (source, game):
                with self.subTest(key=key, source=root == source):
                    self.assertEqual(training_map_catalog(root)[ident], key)
                    spec = load_map_spec(root, key)
                    self.assertEqual(dvpl.read(spec.scene_path)[:8],
                                     b'SFV2' + struct.pack('<I', 30 if root == source else 41))
                    terrain = MapTerrain(game, spec)
                    geometry = CollisionScene(game, vehicle, spec, terrain=terrain)
                    try:
                        signature = (spec.bounds, spec.team_spawns, len(geometry.object_names),
                                     len(geometry.triangles), len(geometry.destructibles),
                                     len(geometry.water_triangles))
                        self.assertTrue(all(signature[2:]))
                        if root == source:
                            reference = signature
                        else:
                            self.assertEqual(signature, reference)
                        world = CollisionWorld(geometry, terrain, vehicles={200: Pose((0, terrain.height(0, 0), 0), 0.)})
                        try:
                            for team, points in enumerate(spec.team_spawns, 1):
                                self.assertEqual(len(points), 7)
                                for slot, (x, z) in enumerate(points):
                                    self.assertTrue(all(math.dist((x, z), p) >= 10 for p in points[:slot]))
                                    pose, clear = world._unified_physics.ground_pose(
                                        200, x, z, spec.yaw(team, slot), check_clear=True)
                                    self.assertTrue(clear, (team, slot))
                                    self.assertTrue(math.isfinite(pose.position[1]))
                        finally:
                            world.close()
                    finally:
                        geometry.close()
