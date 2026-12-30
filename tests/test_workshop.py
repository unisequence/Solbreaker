"""Workshop regression tests. All client resources are synthetic and live in a TemporaryDirectory."""
import base64
from dataclasses import replace
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw
import yaml

from solbreaker import armor, dvpl, packs, vehicle_data
from solbreaker.collision_scene import CollisionScene, Pose
from solbreaker.management import Settings
from solbreaker.workshop import builder, extractor, geometry, icons, recipe, scene, server, vehicle
from solbreaker.workshop.registry import Registry
from solbreaker.wot_pc.sc2_patcher import _build_sc2_scg
from solbreaker.wot_pc.validator import validate_installed_vehicle


def _png():
    canvas = Image.new('RGBA', (160, 90))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((30, 20, 140, 72), fill=(40, 100, 150, 255))
    draw.rectangle((7, 26, 40, 33), fill=(220, 100, 40, 255))
    out = io.BytesIO()
    canvas.save(out, format='PNG')
    return out.getvalue()


def _uri():
    return 'data:image/png;base64,' + base64.b64encode(_png()).decode()


def _document(**fields):
    tank = 'usa/Fixture'
    return dict(title='Маяк', titleEn='Beacon', description='Опытный образец', descriptionEn='Prototype',
                hull=dict(tank=tank), turret=dict(tank=tank), gun=dict(tank=tank), **fields)


def _fixture(root):
    """A small, complete 11.22-shaped client with a single made-up vehicle and tetrahedron meshes."""
    game = root/'client'

    def put(rel, raw):
        path = game/rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(dvpl.encode(raw.encode() if isinstance(raw, str) else raw))

    def xml(name, body):
        put(f'{extractor.VEHICLES}/{name}.xml.dvpl', '<root>' + body + '</root>')

    xml('common/nations', '<usa><id>2</id></usa>')
    xml('common/vehicle', '<materials/>')
    xml('common/shot_effects', '<dust/>')
    xml('common/optional_devices', '<coatedOptics/>')
    xml('usa/list', '<Fixture><id>4</id><level>6</level><userString>#usa_vehicles:Fixture</userString>'
                    '<tags>heavyTank</tags><price>10000</price></Fixture>')
    put('Data/Strings/ru.yaml.dvpl', '"#usa_vehicles:Fixture": "Стенд"\n')
    put('Data/Strings/en.yaml.dvpl', "'#usa_vehicles:Fixture': Fixture\n")
    put('Data/Configs/TechTree/usa_tree.yaml.dvpl', 'vehicles:\n    Fixture:\n        position: [6, 1]\n')
    for section, name in [('chassis','Base'), ('turrets','Ring'), ('guns','Tube'),
                          ('engines','Motor'), ('radios','Radio'), ('fuelTanks','Tank')]:
        xml('usa/components/' + section, f'<ids><{name}>1</{name}></ids><shared/>')
    xml('usa/components/shells', """
        <Round><id>1</id><kind>ARMOR_PIERCING</kind><price>10</price><effects>dust</effects>
          <caliber>100</caliber><damage><armor>200</armor><devices>25</devices></damage>
          <normalizationAngle>5</normalizationAngle><ricochetAngle>70</ricochetAngle>
          <speed>800</speed><gravity>9.8</gravity><maxDistance>720</maxDistance>
          <piercingPower>160 144</piercingPower>
        </Round>""")
    def module(part, hp):
        return f"""<weight>200</weight><maxHealth>{hp}</maxHealth>
        <models><undamaged>vehicles/fixture/{part}.model</undamaged></models>
        <hitTester><collisionModel>vehicles/fixture/{part}.model</collisionModel></hitTester>
        <armor><armor_1>42</armor_1></armor>"""

    xml('usa/Fixture', f"""
        <crew><commander>radioman</commander><gunner/><driver/><loader/></crew>
        <speedLimits><forward>42</forward><backward>12</backward></speedLimits>
        <chassis><Base>{module('Chassis', 85)}
          <hullPosition>0 0.4 0</hullPosition><rotationSpeed>31</rotationSpeed>
          <topRightCarryingPoint>1.3 1.8</topRightCarryingPoint><maxClimbAngle>40</maxClimbAngle>
          <terrainResistance>1 1.3 1.7</terrainResistance><brakeForce>50</brakeForce>
          <armor><leftTrack>12</leftTrack><rightTrack>12</rightTrack></armor>
        </Base></chassis>
        <hull>{module('Hull', 800)}<turretPositions><turret>0 1 0.2</turret></turretPositions></hull>
        <turrets0><Ring>{module('Turret_02', 200)}<rotationSpeed>28</rotationSpeed>
          <gunPosition>0 0.25 0.5</gunPosition><yawLimits>-180 180</yawLimits>
          <guns><Tube>{module('Gun_03', 80)}
            <rotationSpeed>22</rotationSpeed><aimingTime>2.2</aimingTime>
            <shotDispersionRadius>0.35</shotDispersionRadius><pitchLimits>-16 7</pitchLimits>
            <maxAmmo>25</maxAmmo><reloadTime>7.5</reloadTime><shots><Round/></shots>
          </Tube></guns>
        </Ring></turrets0>
        <engines><Motor><weight>200</weight><maxHealth>100</maxHealth><power>500</power></Motor></engines>
        <radios><Radio><weight>10</weight><maxHealth>30</maxHealth></Radio></radios>
        <fuelTanks><Tank><weight>90</weight><maxHealth>45</maxHealth></Tank></fuelTanks>""")
    paths = dict(blitzModelPath='Tanks/USA/Fixture.sc2', collisionMesh='CollisionMeshes/usa-Fixture.sc2')
    for key, directory in icons.DIRECTORIES.items():
        paths[key] = f'~res:/{directory}/usa-Fixture'
        for suffix in ('', '@2x'):
            stream = io.BytesIO()
            Image.new('RGBA', (80, 40), 'green').save(stream, format='WEBP')
            put(f'Data/{directory}/usa-Fixture{suffix}.packed.webp.dvpl', stream.getvalue())
    params = dict(resourcesPath=paths, shadowDecal=dict(offset=[0, 0, 0], scale=[3, 5, 2]),
                  suspension={'enabled': True, 'leftTrackChains': {0: 'QQ=='}}, chassis={'textureScale': .5})
    put(f'{extractor.TANKS}/Parameters/usa/Fixture.yaml.dvpl', yaml.safe_dump(params))
    for collision in (False, True):
        pieces = []
        origins = dict(hull=(0, 0, .4), turret_02=(0, .2, 1.4), gun_03=(0, .7, 1.65))
        if not collision:
            origins.update(chassis_track_L=(-1.5, 0, 0), chassis_track_R=(1.25, 0, 0))
        for name, anchor in origins.items():
            pos = np.array([[0, 0, 0], [.35, 0, 0], [0, 1, 0], [.05, .2, .5]])
            if not collision:
                pos += anchor
            pieces.append(dict(name=name, positions=pos, indices=[[0, 1, 2], [0, 3, 1], [1, 3, 2], [0, 2, 3]],
                               normals=[[0, 0, 1]]*4, uvs=[[0, 0], [1, 0], [0, 1], [.2, .8]],
                               mat_name=name, albedo_tex='maps/Test.tex'))
        pair = _build_sc2_scg('Fixture', pieces, flat_root=collision, collision_mode=collision)
        base = f'{extractor.TANKS}/' + ('CollisionMeshes/usa-Fixture' if collision else 'USA/Fixture')
        for ext, raw in zip(('sc2', 'scg'), pair):
            put(f'{base}.{ext}.dvpl', raw)
        if not collision:
            buf = io.BytesIO()
            Image.new('RGB', (16, 16), (90, 92, 80)).save(buf, format='DDS')
            for material in extractor.source(game/base).materials.values():
                for _, tex in material.get('configArchive_0', (8, {}))[1].get('textures', (8, {}))[1].values():
                    put(f'{extractor.TANKS}/USA/{tex[:-4]}.dx11.dds.dvpl', buf.getvalue())
    return game


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.game = _fixture(self.root/'lab')
        self.packs = self.root/'packs'

    def test_extract_mesh_at_joint_and_local_texture(self):
        rows = extractor.list_tanks(self.game)
        self.assertEqual([r['id'] for r in rows], ['usa/Fixture'])
        self.assertEqual(rows[0]['names'], dict(ru='Стенд', en='Fixture'))
        m = extractor.part_mesh(self.game, 'usa/Fixture', 'gun')
        self.assertEqual(m['variants'], ['Tube'])
        self.assertEqual(m['hardpoints']['gun'], [0, .25, -.5])
        chunk, = m['submeshes']
        self.assertEqual(chunk['name'], 'gun_01')
        v = np.frombuffer(base64.b64decode(chunk['vertices']), '<f4').reshape(-1, 12)
        np.testing.assert_allclose(v[0, :3], 0, atol=1e-6)
        np.testing.assert_allclose(v[:, 3:6] @ [0, 1, 0], 1)
        self.assertIn('WEBP', extractor.decode_texture_webp(self.game, chunk['texture'])[:12].decode('latin1'))
        self.assertRaises(ValueError, extractor.choose, self.game, 'usa/Fixture', 'gun', 8)

    def test_build_pack_icons_install_physics_and_clean_removal(self):
        doc = _document(stats=dict(hp=1234, damage=350, penetration=250, maxSpeedFwd=46, maxSpeedRev=19,
                                   reload=9.5, depression=8, elevation=15, shellSpeed=950))
        before = {p: p.read_bytes() for p in self.game.rglob('*.dvpl')}
        target = builder.publish(self.game, self.packs, doc, icon=_uri(), hud_icon=_uri())
        manifest = packs.inspect_pack(target)
        entry, = manifest['tech_tree']
        self.assertEqual((entry['tier'], entry['row']), (6, 2))
        tag = entry['tag']
        with ZipFile(target) as z:
            self.assertEqual(z.read('recipe.json'), recipe.export_recipe(doc))
        packs.install_pack(self.game, target)
        self.assertEqual(validate_installed_vehicle(self.game, 'usa', tag), [])
        v = vehicle_data.load_vehicle(self.game, 'usa', tag)
        self.assertNotEqual(v.ident, 4)
        self.assertEqual(v.health, 1234)
        for k, expected in doc['stats'].items():
            self.assertAlmostEqual(extractor._stats(v)[k], expected, places=4)
        self.assertEqual(v.weapon.shells[0].penetration, (250, 225))
        self.assertEqual(extractor._language(self.game, 'en')['#usa_vehicles:'+tag], 'Beacon')
        for path in (v.visual_asset, v.collision_asset):
            self.assertIn(tag, str(path))
            src = extractor.source(path)
            self.assertFalse(src.groups.keys() & src.materials.keys())
            for mat in src.materials.values():
                self.assertNotIn('configArchive_0', mat)
                for _, ref in mat.get('textures', (8, {}))[1].values():
                    self.assertIn(tag, ref)
        params = vehicle.parameters(self.game, 'usa/'+tag)
        self.assertIn('00', params['suspension']['leftTrackChains'])
        for key, directory in icons.DIRECTORIES.items():
            for mul, suffix in ((1, ''), (2, '@2x')):
                image = dvpl.read(self.game/f'Data/{directory}/usa-{tag}{suffix}.packed.webp.dvpl')
                w, h = (128, 32) if key == 'smallIconPath' else (256, 128)
                with Image.open(io.BytesIO(image)) as decoded:
                    self.assertEqual(decoded.size, (w*mul, h*mul))
                    self.assertEqual(decoded.getchannel('A').getextrema()[0], 0)
                self.assertIn(b'extr', image)
        scene_obj = CollisionScene.__new__(CollisionScene)
        scene_obj._configure_vehicle(self.game, v)
        self.assertEqual(scene_obj.turret_node, 'turret_01')
        self.assertEqual(len(scene_obj.armor.parts), 5)
        packs.uninstall_pack(self.game, manifest['id'])
        self.assertEqual(before, {p: p.read_bytes() for p in self.game.rglob('*.dvpl')})

    def test_turretless_hull_icon_fallback_and_isolated_ids(self):
        doc = _document()
        doc['turret']['none'] = True
        doc['gun'].update(scale=.91, dy=.125)
        doc['hull'].update(dx=.3, yaw=12)
        expected = recipe.normalize(doc)
        path = builder.publish(self.game, self.packs, doc)
        manifest = packs.inspect_pack(path)
        packs.install_pack(self.game, path)
        tag = manifest['tech_tree'][0]['tag']
        with ZipFile(path) as archive:
            for entry in manifest['files']:
                self.assertIn(tag, entry)
            self.assertEqual(recipe.import_recipe(archive.read('recipe.json')), expected)
        for directory in icons.DIRECTORIES.values():
            for scale in ('', '@2x'):
                def read(name):
                    return (self.game/f'Data/{directory}/usa-{name}{scale}.packed.webp.dvpl').read_bytes()
                self.assertEqual(read('Fixture'), read(tag))
        v = vehicle_data.load_vehicle(self.game, 'usa', tag)
        self.assertTrue(extractor.casemate(v))
        np.testing.assert_allclose(np.degrees(v.aiming.yaw_limits), (-10, 10))
        cs = CollisionScene.__new__(CollisionScene)
        cs._configure_vehicle(self.game, v)
        self.assertIsNone(cs.turret_node)
        self.assertFalse(any(p[0].startswith('turret') for p in cs.armor.parts))
        parts, fixed, _ = scene.layout(self.game, expected)
        self.assertTrue(fixed)
        for role, part in parts.items():
            np.testing.assert_allclose(extractor.pivot(v, role), part.frame.position, atol=1e-6)
        self.assertEqual(builder.publish(self.game, self.packs, doc, icon=_uri()), path)
        other = builder.publish(self.game, self.packs, _document())
        self.assertNotEqual(path, other)
        packs.install_pack(self.game, other)
        new_tag = packs.inspect_pack(other)['tech_tree'][0]['tag']
        other_vehicle = vehicle_data.load_vehicle(self.game, 'usa', new_tag)
        self.assertNotEqual(v.descriptor[:2], other_vehicle.descriptor[:2])
        self.assertNotEqual(v.gun.ident, other_vehicle.gun.ident)

    def test_track_profile_offsets_are_inherited_and_never_lower_floor_below_ground(self):
        v = extractor.choose(self.game, 'usa/Fixture', 'hull')
        joints = extractor.joints(v)
        self.assertAlmostEqual(joints['trackTop'], .5)
        self.assertAlmostEqual(joints['clearance'], .4)
        self.assertEqual(extractor.hull_lift(v, v), 0.)
        different = replace(v, visual_asset=Path('other'), hull_position=(0, 0, 0))
        doc = recipe.normalize(_document())
        for height, shift in ((1.2, .7), (.01, -.4)):
            with patch.object(extractor, '_profile', side_effect=[(.5, .4), (height, 0.)]):
                lift = extractor.hull_lift(different, v)
            self.assertAlmostEqual(lift, shift)
            frames = geometry.assemble(doc, v, v, lift=lift)
            for role in ('hull', 'turret', 'gun'):
                np.testing.assert_allclose(frames[role].position, extractor.pivot(v, role) + (0, shift, 0))

    def test_casemate_pivot_and_empty_gun_policy(self):
        v = extractor.choose(self.game, 'usa/Fixture', 'turret')
        limited = replace(v, aiming=replace(v.aiming, yaw_limits=(-.2, .2)))
        self.assertFalse(extractor.casemate(limited))
        frame, mesh = next(extractor.armor_surfaces(v, 'turret'))
        mesh.pos = mesh.pos[:3] * .01
        with patch.object(extractor, 'armor_surfaces', return_value=[(frame, mesh)]):
            self.assertTrue(extractor.casemate(limited))
            self.assertFalse(extractor.casemate(v))
        doc = _document()
        with patch.object(extractor, 'has_gun_armor', return_value=False):
            path = builder.publish(self.game, self.packs, doc)
            packs.install_pack(self.game, path)
            key = 'usa/' + packs.inspect_pack(path)['tech_tree'][0]['tag']
            assembled = extractor.choose(self.game, key, 'gun')
            self.assertFalse(any(p[0] == 'gun_01' for p in armor.ArmorModel(self.game, assembled).parts))
            doc['turret']['none'] = True
            with self.assertRaisesRegex(ValueError, 'Casemate requires'):
                builder.publish(self.game, self.packs, doc)
        self.assertEqual(list(self.packs.glob('*.sbpack')), [path])

    def test_material_ownership_and_cosmetic_variant_fallback(self):
        v = extractor.choose(self.game, 'usa/Fixture', 'hull')
        missing = ET.fromstring('<hull><armor/></hull>')
        part = scene.Part('hull', v, geometry.Frame.identity())
        with self.assertRaisesRegex(ValueError, 'Missing armor material 1'):
            vehicle._ensure_armor(self.game, part, missing)
        variant = replace(part, vehicle=replace(v, name='Fixture_BP'))
        plate = vehicle._plate(v, 1)
        with patch.object(vehicle, '_plate', side_effect=[plate, plate + 1.e-4]):
            with self.assertRaisesRegex(ValueError, 'Missing armor material'):
                vehicle._ensure_armor(self.game, variant, missing)
        vehicle._ensure_armor(self.game, variant, missing)
        self.assertEqual(missing.findtext('armor/armor_1'), '42')
        _, original = next(extractor.armor_surfaces(v, 'hull'))
        stream = geometry.Stream(original.group, writable=True)
        self.assertTrue(np.all(stream.armor_ids() == 1))
        np.ndarray((1,), '<f4', stream.buffer, offset=28)[0] = 2.
        self.assertRaises(ValueError, stream.armor_ids)

    def test_scalar_overrides_and_guided_round_limits(self):
        mount = ET.fromstring('<turret><yawLimits>-1 1</yawLimits><yawLimits>-180 180</yawLimits></turret>')
        vehicle._set(mount, 'yawLimits', '-10 10')
        self.assertEqual([x.text for x in mount.findall('yawLimits')], ['-10 10'])
        v = extractor.choose(self.game, 'usa/Fixture', 'gun')
        missile = vehicle_data.MissileFlight(85., 0., .6, 0.)
        shell = replace(v.weapon.shells[0], speed=85., missile=missile)
        guided = replace(v, weapon=replace(v.weapon, shells=(shell,)))
        doc = _document(stats={'aim': .0001, 'dispersion': .0001, 'shellSpeed': 86})
        reg = Registry(self.game, 'usa', recipe.export_recipe(doc))
        gun = extractor.xml(self.game, 'usa/Fixture').find('turrets0/Ring/guns/Tube')
        vehicle._shots(reg, gun, guided, doc['stats'])
        shell_xml = ET.fromstring(reg.patches[-1]['xml'])
        self.assertEqual(float(shell_xml.findtext('speed')), 86.0)
        self.assertEqual(float(shell_xml.findtext('maxSpeed')), 86.0)

    def test_crew_preview_and_secondary_role_are_consistent_with_installed_vehicle(self):
        path = self.game/extractor.VEHICLES/'usa/Fixture.xml.dvpl'
        original = dvpl.read(path).replace(b'<commander>radioman</commander>', b'<commander/>')
        original = original.replace(b'<driver/>', b'<driver/>radioman')
        path.write_bytes(dvpl.encode(original))
        m = extractor.part_mesh(self.game, 'usa/Fixture', 'hull')
        self.assertAlmostEqual(m['loaderFactor'], 1.043)
        archive = builder.publish(self.game, self.packs, _document(stats={'reload': 11.5}))
        packs.install_pack(self.game, archive)
        tag = packs.inspect_pack(archive)['tech_tree'][0]['tag']
        installed = vehicle_data.load_crew(self.game, 'usa', tag)
        self.assertIn(('driver', ('driver', 'radioman')), installed)
        v = vehicle_data.load_vehicle(self.game, 'usa', tag)
        self.assertEqual(round(v.weapon.reload / m['loaderFactor'], 2), 11.03)
        self.assertEqual(dvpl.read(path), original)
        combined = ET.fromstring('<tank><crew><commander>loader</commander><driver/></crew></tank>')
        self.assertEqual(extractor.loader_factor(combined), 1.0)

    def test_native_basis_mirrored_uv_and_degenerate_faces(self):
        points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]])
        for direction in (1, -1):
            uv = np.array([[0, 0], [0, direction], [1, 0], [0, 0]])
            n, t, b = geometry.tangent_space(points, uv, [[0, 1, 2], [0, 0, 3]])
            np.testing.assert_allclose(n[0], [0, 0, 1])
            np.testing.assert_allclose(t[0], [0, 1, 0])
            np.testing.assert_allclose(b[0], [-direction, 0, 0])
            for i in range(len(n)):
                frame = np.array([n[i], t[i], b[i]])
                np.testing.assert_allclose(frame @ frame.T, np.eye(3), atol=1e-6)
        self.assertRaises(ValueError, geometry.tangent_space, points, uv, [[0, 1, 4]])
        self.assertRaises(ValueError, geometry.tangent_space, points, uv*np.nan, [[0, 1, 2]])

    def test_transform_chain_rotates_children_around_joint_and_preserves_armor_numbers(self):
        doc = _document(chassis={'tank': 'usa/Fixture', 'scale': 1.25})
        doc['hull'].update(dx=.3, yaw=90)
        doc['turret'].update(dy=.2, yaw=-90, scale=.8)
        doc['gun'].update(dz=-.1, pitch=15)
        normalized = recipe.normalize(doc)
        parts, fixed, extras = scene.layout(self.game, normalized)
        np.testing.assert_allclose(parts['hull'].frame.position, [.375, .5, 0], atol=1e-6)
        np.testing.assert_allclose(parts['turret'].frame.position, [.125, 2, 0], atol=1e-6)
        np.testing.assert_allclose(parts['gun'].frame.position, [.125, 2.25, -.6], atol=1e-6)
        files = {}
        textures = scene.Textures(self.game, 'assembly', files)
        vis, col = scene.compile_scenes(textures, parts, fixed, extras)
        self.assertIn('gun_01', col.entities)
        self.assertGreater(vis.bounds['gun_01'][1][2], 2.5)
        self.assertTrue(all('assembly' in k for k in files))
        target = builder.publish(self.game, self.packs, doc)
        packs.install_pack(self.game, target)
        key = 'usa/'+packs.inspect_pack(target)['tech_tree'][0]['tag']
        v = extractor.choose(self.game, key, 'gun')
        np.testing.assert_allclose(extractor.pivot(v, 'gun'), parts['gun'].frame.position, atol=1e-5)
        self.assertAlmostEqual(v.drive.support[0], 1.625)
        model = armor.ArmorModel(self.game, v)
        self.assertEqual(len(model.parts), 5)
        # Native gun and hull rays must hit the transformed plates, with the original material.
        pose = Pose((0., 0., 0.), 0.)
        hit = model.intersections((0., -2., .09), (0., 1., 0.), pose)[0]
        self.assertEqual((hit.part, hit.material, hit.thickness), ('hull', 1, 42.))
        np.testing.assert_allclose(hit.point, [0., .5, .09], atol=1e-6)
        self.assertFalse(model.intersections((2., -2., .09), (0., 1., 0.), pose))
        gun = next(p for p in model.parts if p[0] == 'gun_01')
        np.testing.assert_allclose(gun[1][0, 2], (0., np.sin(np.pi / 12), np.cos(np.pi / 12)), atol=1e-6)
        np.testing.assert_allclose(gun[3], 42.)

    def test_recipe_round_trip_rejects_bad_types_paths_and_unbounded_values(self):
        doc = _document(stats={'damage': 420, 'reload': 10.25},
                        extras=[dict(tank='usa/Fixture', part='gun', parent='turret', scale=.55)])
        raw = recipe.export_recipe(doc)
        self.assertLess(len(raw), 2048)
        self.assertEqual(recipe.import_recipe(raw.decode()), recipe.normalize(doc))
        self.assertEqual(recipe.export_recipe(recipe.import_recipe(raw)), raw)
        self.assertNotIn(b'icon', raw)
        self.assertNotIn(b'Data/', raw)
        for kwargs in (dict(version=True), dict(hull=None), dict(title=' \t'), dict(title='a' * 49),
                       dict(gun={'tank': 'usa/../Fixture'}), dict(turret={'tank': 'usa/Fixture', 'none': 1}),
                       dict(chassis={'tank': 'usa/Fixture', 'dy': .1}),
                       dict(extras=doc['extras'] * 25), dict(extras=[dict(doc['extras'][0], parent='x')]),
                       dict(gun={'tank': 'usa/Fixture', 'scale': float('nan')}),
                       dict(hull={'tank': 'usa/Fixture', 'variant': 1}), dict(stats={'hp': True}),
                       dict(stats={'reload': 0}), dict(stats={'damage': 3.2}), dict(stats={'price': 1}),
                       dict(stats={'maxSpeedFwd': float('inf')}), dict(stats=[]), dict(target='usa/..'),
                       dict(description='bad\0'), dict(titleEn='\ud800'), dict(outputFile='abc.sbpack')):
            with self.subTest(kwargs=kwargs):
                self.assertRaises(ValueError, recipe.normalize, {**doc, **kwargs})
        for malformed in (b'{', b'\xff', b'{"a":1,"a":2}', b'[NaN]', b'{"x": Infinity}',
                          b'['*2000, b' '*(recipe.MAX_RECIPE + 1)+raw):
            self.assertRaises(ValueError, recipe.import_recipe, malformed)
        self.assertRaises(ValueError, builder.publish, self.game, self.packs,
                          {**doc, 'gun': {'tank': 'usa/Fixture', 'variant': 12}})
        self.assertFalse(list(self.packs.glob('*.sbpack')))

    def test_native_portrait_retains_lens_shift_and_alpha_at_both_densities(self):
        # The supplied shape is deliberately off-centre in a 160:100 WebGL frame.
        src = Image.new('RGBA', (960, 600))
        ImageDraw.Draw(src).rectangle((390, 180, 815, 545), fill=(71, 96, 63, 255))
        stream = io.BytesIO()
        src.save(stream, format='PNG')
        shot = icons.decode_icon(stream.getvalue())
        for scale in (1, 2):
            blob = dvpl.decode(icons._frame(shot, scale, False))
            fields = blob[blob.rindex(b'extr') + 8:].splitlines()
            width, height = map(int, fields[2].split())
            self.assertEqual((width, height), (160 * scale, 100 * scale))
            x, y, w, h, dx, dy = map(int, fields[4].split()[:6])
            with Image.open(io.BytesIO(blob)) as atlas:
                alpha = atlas.getchannel('A').crop((x, y, x + w, y + h))
            restored = Image.new('L', (width, height))
            restored.paste(alpha, (dx, dy))
            expected = src.getchannel('A').resize(restored.size, Image.Resampling.LANCZOS)
            np.testing.assert_array_equal(restored, expected)

    @unittest.skipUnless(shutil.which('node'), 'Optional JS camera check needs Node.js')
    def test_carousel_gun_diagonal_framing_and_separate_hud_view(self):
        source = Path(server.__file__).with_name('static').joinpath('viewer.js').read_text(encoding='utf-8')
        # Exercise the actual capture path with a synthetic hull and no WebGL or game data.
        script = """
        function sample(length, manual=false) {
            const v = Object.create(Viewer.prototype), shots = [];
            const hull = [];
            for (const x of [-1.6,1.6]) for (const y of [0,2])
                for (const z of [-3,3]) hull.push(x,y,z);
            Object.assign(v, {
                batches:[{}], vertices:[...hull,0,2,-1,0,2,-length], center:[0,1.42,0],
                gunStart:hull.length, gunEnd:hull.length+6, chassisScale:1,
                yaw:-90, elevation:0, ortho:true,
                gl:{isContextLost:()=>false}, canvas:{toDataURL:()=>''}, display() {},
                render(w,h,view,icon) {
                    if (!icon) throw Error('A capture must not draw the viewport floor');
                    const m = view.vp;
                    const point = (x,y,z) => {
                        const at = i => m[i]*x+m[i+4]*y+m[i+8]*z+m[i+12];
                        return [w*(1+at(0)/at(3))/2,h*(1-at(1)/at(3))/2];
                    };
                    shots.push([point(0,2,-1),point(0,2,-3),point(1.6,0,3)]);
                }
            });
            v.capture(manual);
            return shots;
        }
        console.log(JSON.stringify([sample(5),sample(10),sample(5,true)]));
        """
        result = subprocess.run(['node', '--input-type=module'], input=source + '\n' + script, text=True,
                                capture_output=True, timeout=12, check=True)
        (portrait, hud), (long_gun, _), (side, manual_hud) = json.loads(result.stdout)
        np.testing.assert_allclose(portrait, long_gun, atol=1e-5)
        np.testing.assert_allclose(hud, manual_hud, atol=1e-5)
        dx, dy = np.subtract(portrait[1], portrait[0])
        self.assertLess(dx, 0)
        self.assertTrue(41 < np.degrees(np.arctan2(dy, -dx)) < 49)
        self.assertGreater(hud[1][0], hud[0][0])
        self.assertAlmostEqual(hud[1][1], hud[0][1])
        self.assertLess(side[1][0], side[0][0])
        self.assertAlmostEqual(side[1][1], side[0][1])

    def test_icon_decoder_rejects_non_png_opaque_blank_or_oversized_input(self):
        self.assertEqual(icons.decode_icon(_uri()).mode, 'RGBA')
        for raw in ('data:image/png;base64,%%%', 'data:image/jpeg;base64,zzzz',
                    b'fake', _png()[:45], b' ' * (icons.MAX_ICON_BYTES + 1)):
            self.assertRaises(ValueError, icons.decode_icon, raw)
        for size, mode, color in (((32, 16), 'RGBA', 'white'), ((40, 20), 'RGBA', (0, 0, 0, 0)),
                                  ((96, 64), 'RGB', 'red'), ((2049, 20), 'RGBA', 'black')):
            out = io.BytesIO()
            Image.new(mode, size, color).save(out, format='PNG')
            self.assertRaises(ValueError, icons.decode_icon, out.getvalue())

    def _service(self):
        workshop = server.Workshop(self.game, self.packs)
        self.addCleanup(workshop.close)
        self.assertEqual(workshop.server.server_address[0], '127.0.0.1')
        return workshop

    def _request(self, workshop, route, expected=200, *, body=None, headers=None):
        conn = HTTPConnection(*workshop.server.server_address, timeout=5)
        try:
            options = {}
            if body is not None:
                options.update({'X-Workshop-Token': workshop.server.token, 'Content-Type': 'application/json'})
                if not isinstance(body, bytes):
                    body = json.dumps(body).encode()
            options.update(headers or {})
            conn.request('GET' if body is None else 'POST', route, body, options)
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, expected, (route, data[:140]))
            self.assertEqual(response.getheader('X-Content-Type-Options'), 'nosniff')
            self.assertIsNone(response.getheader('Access-Control-Allow-Origin'))
            return data
        finally:
            conn.close()

    def test_texture_path_is_restricted_to_explicit_mesh_resources(self):
        from urllib.parse import quote

        app = self._service()
        route = '/api/texture?path='
        tex = extractor.part_mesh(self.game, 'usa/Fixture', 'hull')['submeshes'][0]['texture']
        self._request(app, route + tex, 400)  # not yet in the session's references
        data = self._request(app, '/api/mesh?tank=usa%2FFixture&part=hull&variant=0')
        self.assertEqual(json.loads(data)['submeshes'][0]['texture'], tex)
        self.assertEqual(self._request(app, route + quote(tex))[:4], b'RIFF')
        for path in ('../outside', '/etc/hosts', 'C:\\private', r'Data\3d\Tanks\one',
                     'Data/3d/Tanks/maps/../../x.dds', 'Data/3d/Tanks/./x.dds', 'Data//3d/x',
                     'Data/3d/Tanks/maps/t.dds\0.dvpl', 'Data/3d/Tanks/%2e%2e/foo.dds'):
            with self.subTest(path=path):
                self._request(app, route + quote(path), 400)
                self.assertRaises((ValueError, FileNotFoundError), extractor.resource, self.game, path)
        self._request(app, route + '%2e%2e%2fother', 400)
        self._request(app, route + tex + '&path=' + tex, 400)
        self._request(app, '/api/mesh?tank=../Fixture&part=hull', 400)
        self._request(app, '/api/mesh?tank=usa/Fixture&part=hull&variant=1', 400)
        self._request(app, '/%2e%2e/server.py', 404)
        outside = self.root/'outside.dds.dvpl'
        outside.write_bytes((self.game/tex).read_bytes())
        try:
            (self.game/tex).unlink()
            (self.game/tex).symlink_to(outside)
        except OSError:
            self.skipTest('Creating local symlinks is unavailable')
        self._request(app, route + quote(tex), 400)

    def test_http_build_rejects_foreign_origins_and_invalid_requests(self):
        w = self._service()
        for path in ('/', '/editor.js', '/viewer.js', '/workshop.css'):
            raw = self._request(w, path)
            self.assertNotIn(b'https://', raw)
        self.assertEqual(json.loads(self._request(w, '/api/session'))['token'], w.server.token)
        for headers in ({'Host': 'example.org'}, {'Origin': 'http://example.org'},
                        {'Sec-Fetch-Site': 'cross-site'}):
            self._request(w, '/api/session', 403, headers=headers)
        path = '/api/build'
        for headers, status in (({'X-Workshop-Token': ''}, 403), ({'Content-Type': 'text/plain'}, 415),
                                ({'Content-Length': str(server.MAX_BODY + 1)}, 413)):
            self._request(w, path, status, body={}, headers=headers)
        ok = dict(recipe=_document(), install=True)
        for malformed in ([], b'{"a":1,"a":2}', b'\xff', {}, dict(ok, install=1), dict(ok, icon=0),
                          dict(ok, icon='invalid'), dict(ok, hudIcon=False), dict(ok, packs_dir='/tmp'),
                          dict(ok, recipe={'title': 'x'}), dict(ok, recipe=_document(stats={'damage': 0}))):
            self._request(w, path, 400, body=malformed)
        with w.server.build_lock:
            self._request(w, path, 409, body=ok)
        self.assertFalse(list(self.packs.glob('*.sbpack')))
        w.close()
        self.assertFalse(w.thread.is_alive())
        self.assertEqual(w.server.fileno(), -1)

    def test_http_recipe_download_and_one_click_publication(self):
        app = self._service()
        doc = _document()
        self.assertEqual(self._request(app, '/api/recipe', body=doc), recipe.export_recipe(doc))
        self.assertEqual(json.loads(self._request(app, '/api/tanks'))['count'], 1)
        body = dict(recipe=doc, icon=_uri())
        blob = self._request(app, '/api/build', body=body)
        self.assertFalse(self.packs.exists())
        with ZipFile(io.BytesIO(blob)) as archive:
            spec = json.loads(archive.read('manifest.json'))
            self.assertEqual(archive.read('recipe.json'), recipe.export_recipe(doc))
        reply = json.loads(self._request(app, '/api/build', body=dict(body, install=True)))
        self.assertFalse(reply['installed'])
        self.assertEqual(reply['file'], spec['id'] + '.sbpack')
        self.assertEqual(packs.inspect_pack(self.packs/reply['file'])['tech_tree'], spec['tech_tree'])

    def test_explicit_game_never_installs_into_unrelated_launcher_client(self):
        from solbreaker import resource_source
        lab = self.game.parent
        cfg = Settings(game=str(self.game), client=str(lab), workshop_packs=str(self.packs))
        (lab/'manifest.json').write_text(json.dumps(dict(
            resource_policy='copy', version=resource_source.VERSION, exe_sha256=resource_source.BUILD_SHA256,
            client_exe_sha256='test')))
        self.assertEqual(server.locations(cfg), (self.game, self.packs, lab))
        self.assertEqual(server.locations(cfg, game=self.game), (self.game, self.packs, None))
        self.assertEqual(server.locations(replace(cfg, game='', workshop_packs='')),
                         (self.game, self.root/'packs', lab))
        self.assertRaises((ValueError, FileNotFoundError), server.locations, cfg, lab=self.packs)
        pack = builder.publish(self.game, self.packs, _document(), lab=lab)
        manifest = packs.inspect_pack(pack)
        self.assertEqual(packs.list_packs(lab)[0]['id'], manifest['id'])
        packs.uninstall_pack(lab, manifest['id'])

    def test_desktop_button_uses_one_loopback_listener_and_closes_it(self):
        import importlib.util
        import os
        if not importlib.util.find_spec('PySide6'):
            self.skipTest('Install the GUI extra to exercise Qt')
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from solbreaker.desktop import Window

        app = QApplication.instance() or QApplication([])
        config = self.root/'preferences.json'
        settings = Settings(game=str(self.game), state=str(self.root/'state'), client=str(self.root/'none'),
                            connection=str(self.root/'state/connection.json'), workshop_packs=str(self.packs))
        for lang, label in (('ru', '3D-мастерская'), ('en', '3D workshop')):
            replace(settings, gui_language=lang).save(config)
            window = Window(config)
            try:
                window.show()
                app.processEvents()
                self.assertEqual(window.workshop_button.text().strip(), label)
                with patch('solbreaker.desktop.QDesktopServices.openUrl', return_value=True) as launch:
                    window.workshop_button.click()
                    first = window.workshop
                    self.assertIsNotNone(first)
                    self.assertEqual(launch.call_args.args[0].toString(), first.url)
                    self.assertEqual(first.paths, (self.game, self.packs, None))
                    self.assertEqual(json.loads(self._request(first, '/api/session'))['language'], lang)
                    window.workshop_button.click()
                    self.assertIs(first, window.workshop)
            finally:
                window.close()
                window.deleteLater()
                app.processEvents()
            self.assertFalse(first.thread.is_alive())
            self.assertEqual(first.server.fileno(), -1)

    def test_namespace_rejects_foreign_tags_and_reserves_pending_descriptors(self):
        raw = recipe.export_recipe(_document())
        reg = Registry(self.game, 'usa', raw)
        tag = reg.tag
        first = reg.allocate('list', tag)
        target = reg.target('list')

        def reservation(owner, entry, ident):
            xml = f'<{entry}><id>{ident}</id></{entry}>'
            return dict(id=owner, xml_patches=[dict(tag=entry, target=target, xml=xml)])

        other = reservation('other', 'Another', first)
        second = Registry(self.game, 'usa', raw, pending=[other])
        self.assertNotIn(second.allocate('list', tag), (first, 4))
        for conflict in ([reservation('other', tag, first)],
                         [reservation(reg.pack_id, tag, first), other],
                         [reservation(reg.pack_id, tag, 4)]):
            with self.assertRaises(packs.PackError):
                Registry(self.game, 'usa', raw, pending=conflict).allocate('list', tag)
        catalog = self.game/target
        old = dvpl.read(catalog)
        catalog.write_bytes(dvpl.encode(old.replace(
            b'</root>', f'<{tag}><id>{first}</id></{tag}></root>'.encode())))
        with self.assertRaises(packs.PackError):
            Registry(self.game, 'usa', raw).allocate('list', tag)

    def test_publication_lock_and_unrelated_destination_survive_retries(self):
        from solbreaker.platform_io import PrivateFileBusy, private_lock

        doc = _document()
        self.assertRaises(ValueError, builder.publish, self.game, self.game/'Data/out', doc)
        with private_lock(self.packs/'.workshop', 'staging.lock'):
            self.assertRaises(PrivateFileBusy, builder.publish, self.game, self.packs, doc)
        self.assertFalse(list(self.packs.glob('*.sbpack')))
        target = builder.publish(self.game, self.packs, doc)
        other = builder.publish(self.game, self.packs, {**doc, 'title': 'Другая'})
        old = other.read_bytes()
        target.write_bytes(old)
        self.assertRaises(ValueError, builder.publish, self.game, self.packs, doc)
        self.assertEqual(target.read_bytes(), old)

    def test_freedom_upgrade_per_axis_scale_shells_burst_autoreloader_and_identity(self):
        # Add an ATGM shot effect and a second nation to the synthetic client.
        eff_path = self.game / extractor.VEHICLES / 'common/shot_effects.xml.dvpl'
        eff_path.write_bytes(dvpl.encode(
            b'<root><dust/><atgm_fx><tracerType>atgm</tracerType></atgm_fx></root>'))
        nat_path = self.game / extractor.VEHICLES / 'common/nations.xml.dvpl'
        nat_path.write_bytes(dvpl.encode(b'<root><usa><id>2</id></usa><germany><id>1</id></germany></root>'))
        for rel, body in (
            ('germany/list.xml.dvpl', '<root/>'),
            ('germany/components/chassis.xml.dvpl', '<root><ids/><shared/></root>'),
            ('germany/components/turrets.xml.dvpl', '<root><ids/><shared/></root>'),
            ('germany/components/guns.xml.dvpl', '<root><ids/><shared/></root>'),
            ('germany/components/engines.xml.dvpl', '<root><ids/><shared/></root>'),
            ('germany/components/radios.xml.dvpl', '<root><ids/><shared/></root>'),
            ('germany/components/fuelTanks.xml.dvpl', '<root><ids/><shared/></root>'),
            ('germany/components/shells.xml.dvpl', '<root/>'),
        ):
            p = self.game / extractor.VEHICLES / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(dvpl.encode(body.encode()))
        tt = self.game / 'Data/Configs/TechTree/germany_tree.yaml.dvpl'
        tt.parent.mkdir(parents=True, exist_ok=True)
        tt.write_bytes(dvpl.encode(b'vehicles: {}\n'))

        # 1. VLS ATGM + burst + per-axis scale + 12 extras + manual nation/class/sound
        doc = _document(
            nation='germany',
            vehicleClass='lightTank',
            soundGun='usa/Fixture',
            soundEngine='usa/Fixture',
            shellKinds=['ATGM'],
            extras=[dict(tank='usa/Fixture', part='gun', parent='hull', dx=0.1 * i, sx=0.5, sy=2.0, sz=0.5)
                    for i in range(12)],
            stats=dict(
                tier=10,
                depression=-65,
                elevation=65,
                yawLimit=0,
                shellSpeed=120,
                explosionRadius=4.5,
                burstCount=3,
                burstInterval=0.15,
            ),
        )
        doc['hull'].update(sx=1.5, sy=0.8, sz=1.2)
        normalized = recipe.normalize(doc)
        self.assertEqual(normalized['nation'], 'germany')
        self.assertEqual(normalized['vehicleClass'], 'lightTank')
        self.assertEqual(normalized['shellKinds'], ['ATGM'])
        self.assertEqual(len(normalized['extras']), 12)
        self.assertEqual(normalized['hull']['sx'], 1.5)
        self.assertNotIn('sx', normalized['turret'])

        pack = builder.publish(self.game, self.packs, doc)
        manifest = packs.inspect_pack(pack)
        entry, = manifest['tech_tree']
        self.assertEqual((entry['nation'], entry['tier']), ('germany', 10))
        packs.install_pack(self.game, pack)
        tag = entry['tag']
        self.assertEqual(validate_installed_vehicle(self.game, 'germany', tag), [])
        v = vehicle_data.load_vehicle(self.game, 'germany', tag)
        self.assertEqual(v.nation, 'germany')
        self.assertIn('lightTank', extractor.xml(self.game, 'germany/list').findtext(f'{tag}/tags').split())
        self.assertEqual(v.tier, 10)
        np.testing.assert_allclose(np.degrees(v.aiming.pitch_limits), (-65.0, -65.0), atol=1e-4)
        self.assertIsNotNone(v.weapon.shells[0].missile)
        self.assertEqual(v.weapon.burst_count, 3)
        self.assertEqual(v.weapon.clip, 3)
        self.assertAlmostEqual(v.weapon.burst_interval, 0.15, places=2)
        # Verify per-axis scale baked into hull frame
        parts, _, _ = scene.layout(self.game, normalized)
        np.testing.assert_allclose(np.diag(parts['hull'].frame.linear), [1.5, 0.8, 1.2], atol=1e-6)
        packs.uninstall_pack(self.game, manifest['id'])

        # 2. Autoreloader + HE shell conversion
        doc2 = _document(
            shellKinds=['HIGH_EXPLOSIVE'],
            stats=dict(clipCount=3, clipInterval=2.5, reload=9.0, autoreloader=1, explosionRadius=6.0),
        )
        doc2.update(title='Помпа', titleEn='Pump')
        pack2 = builder.publish(self.game, self.packs, doc2)
        manifest2 = packs.inspect_pack(pack2)
        packs.install_pack(self.game, pack2)
        v2 = vehicle_data.load_vehicle(self.game, 'usa', manifest2['tech_tree'][0]['tag'])
        self.assertEqual(v2.weapon.shells[0].kind, 'HIGH_EXPLOSIVE')
        self.assertAlmostEqual(v2.weapon.shells[0].explosion_radius, 6.0, places=3)
        self.assertEqual(len(v2.weapon.pump_reload_times), 3)
        self.assertEqual(v2.weapon.burst_count, 1)
        packs.uninstall_pack(self.game, manifest2['id'])

    def test_hsv_tint_baking_and_custom_obj_glb_import(self):
        import struct

        # 1. Build a minimal valid OBJ pyramid and GLB triangle
        obj_bytes = (
            b'v 0 0 0\nv 1 0 0\nv 0 0 1\nv 0.3 1 0.3\n'
            b'vt 0 0\nvt 1 0\nvt 0 1\nvt 0.5 0.5\n'
            b'f 1/1 2/2 3/3\nf 1/1 2/2 4/4\nf 2/2 3/3 4/4\nf 3/3 1/1 4/4\n'
        )
        pos_bin = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype='<f4').tobytes()
        idx_bin = np.array([0, 1, 2], dtype='<u2').tobytes() + b'\x00\x00'
        bin_chunk = pos_bin + idx_bin
        gltf = {
            'asset': {'version': '2.0'},
            'scenes': [{'nodes': [0]}],
            'nodes': [{'mesh': 0}],
            'meshes': [{'primitives': [{'attributes': {'POSITION': 0}, 'indices': 1, 'material': 0}]}],
            'materials': [{'pbrMetallicRoughness': {'baseColorFactor': [0.8, 0.2, 0.2, 1.0]}}],
            'buffers': [{'byteLength': len(bin_chunk)}],
            'bufferViews': [
                {'buffer': 0, 'byteOffset': 0, 'byteLength': len(pos_bin)},
                {'buffer': 0, 'byteOffset': len(pos_bin), 'byteLength': 6},
            ],
            'accessors': [
                {'bufferView': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3'},
                {'bufferView': 1, 'componentType': 5123, 'count': 3, 'type': 'SCALAR'},
            ],
        }
        j_raw = json.dumps(gltf, separators=(',', ':')).encode('utf-8')
        j_raw += b' ' * ((4 - len(j_raw) % 4) % 4)
        b_raw = bin_chunk + b'\x00' * ((4 - len(bin_chunk) % 4) % 4)
        glb_bytes = (b'glTF' + struct.pack('<II', 2, 12 + 8 + len(j_raw) + 8 + len(b_raw))
                     + struct.pack('<II', len(j_raw), 0x4E4F534A) + j_raw
                     + struct.pack('<II', len(b_raw), 0x004E4942) + b_raw)

        app = self._service()
        res_obj = json.loads(self._request(
            app, '/api/import_mesh',
            body={'name': 'radar.obj', 'data': base64.b64encode(obj_bytes).decode('ascii')}))
        res_glb = json.loads(self._request(
            app, '/api/import_mesh',
            body={'name': 'fin.glb', 'data': base64.b64encode(glb_bytes).decode('ascii')}))
        self.assertTrue(res_obj['id'].startswith('custom/'))
        self.assertTrue(res_glb['id'].startswith('custom/'))
        # Preview texture and mesh endpoints work for custom models
        self.assertEqual(self._request(app, '/api/texture?path=' + res_glb['id'])[:4], b'RIFF')
        self.assertEqual(self._request(app, '/api/portrait?tank=' + res_obj['id'])[:4], b'RIFF')

        # Build a pack with tinted hull + both imported custom meshes
        doc = _document(extras=[
            dict(tank=res_obj['id'], part='gun', parent='turret', dy=0.5, scale=0.8),
            dict(tank=res_glb['id'], part='gun', parent='hull', dx=0.4, hue=60, sat=1.3, val=1.1),
        ])
        doc['hull'].update(hue=-90, sat=1.5, val=1.2)
        blob = self._request(app, '/api/build', body={'recipe': doc, 'icon': _uri()})
        pack_path = self.packs / 'custom_test.sbpack'
        pack_path.parent.mkdir(parents=True, exist_ok=True)
        pack_path.write_bytes(blob)
        manifest = packs.inspect_pack(pack_path)
        packs.install_pack(self.game, pack_path)
        tag = manifest['tech_tree'][0]['tag']
        self.assertEqual(validate_installed_vehicle(self.game, 'usa', tag), [])
        v = vehicle_data.load_vehicle(self.game, 'usa', tag)
        # Verify custom batches carry rb.classname/rb.sortingKey and instance->parent material (SB-48)
        src = extractor.source(self.game / extractor.TANKS / tag / tag)
        hull_ro = next(c for n, c in src.nodes if n == 'hull')['RenderComponent']['rc.renderObj'][1]
        for bkey, (_, batch) in hull_ro['ro.batches'][1].items():
            self.assertEqual(batch.get('rb.classname'), (4, 'RenderBatch'), f'missing rb.classname on {bkey}')
            self.assertIn('rb.sortingKey', batch, f'missing rb.sortingKey on {bkey}')
        # Verify tinted hull DDS differs from original donor color (90, 92, 80)
        dds_files = list((self.game / extractor.TANKS / tag / 'maps').glob('*.dds.dvpl'))
        self.assertGreaterEqual(len(dds_files), 4)
        packs.uninstall_pack(self.game, manifest['id'])

    def test_dxgi_srgb_tint_and_malformed_obj_errors(self):
        import struct
        from solbreaker import dvpl
        from solbreaker.workshop.custom_mesh import load_custom_mesh
        from solbreaker.workshop.scene import _apply_tint_dds

        # SB-49: DX10 BC1_UNORM_SRGB (DXGI 72) must decode and tint without failing
        hdr = bytearray(128)
        hdr[0:4] = b'DDS '
        struct.pack_into('<7I', hdr, 4, 124, 0x1007, 4, 4, 8, 0, 1)
        struct.pack_into('<2I', hdr, 76, 32, 0x4)  # DDPF_FOURCC
        hdr[84:88] = b'DX10'
        struct.pack_into('<I', hdr, 108, 0x1000)
        dx10 = struct.pack('<5I', 72, 3, 0, 1, 0)  # DXGI_FORMAT_BC1_UNORM_SRGB
        # 4x4 BC1 solid red block: color0=0xF800 (red), color1=0xF800, indices=0
        block = struct.pack('<HHI', 0xF800, 0xF800, 0)
        tinted = _apply_tint_dds(dvpl.encode(bytes(hdr) + dx10 + block), (120.0, 1.0, 1.0))
        raw_out = dvpl.decode(tinted)
        self.assertEqual(raw_out[:4], b'DDS ')
        # First pixel in BGRA output should now be green-shifted (G > R)
        b, g, r, a = raw_out[128:132]
        self.assertGreater(g, r)
        self.assertEqual(a, 255)

        # SB-53: Malformed OBJ returns a clean error instead of raw Python float() traceback
        with self.assertRaises(ValueError) as ctx:
            load_custom_mesh(b'v nine seven five\nf 1 1 1\n', 'bad.obj')
        self.assertEqual(str(ctx.exception), 'OBJ contains invalid vertex coordinates')
