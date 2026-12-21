"""Translate the owner's hangar data to private 11.22 map-relative resources."""
import posixpath
import re
import struct

from . import dava_classic_scene as classic, dvpl
from .dava_proving_scene import _Table, _components, _i, _u, _u32, polygon_stream_id
from .dava_scene import Archive

TARGET = '~res:/3d/Maps/hangar_main_2022/'


def _relocate(field, paths):
    kind, value = field
    if kind == 8 and 'size' in value and value['size'] == _u(len(value)-1):
        keys = [f'{i:04}' for i in range(len(value)-1)]
        if all(key in value for key in keys):
            return 27, [_relocate(value[key], paths) for key in keys]
    if kind == 8:
        return kind, {k: _relocate(v, paths) for k, v in value.items()}
    if kind == 27:
        return kind, [_relocate(v, paths) for v in value]
    if kind in (4, 5, 18, 20):
        if value.endswith('.yaml') and '/Particles/' in value:
            value = paths.get('~res:/'+_particle_path(value), value)
        else:
            value = paths.get(value, value)
    return kind, value


def _particle_path(value):
    if 'Data/' in value or value.startswith('~res:/'):
        return value.split('Data/')[-1].removeprefix('~res:/')
    return ('3d/' if value.startswith('../../Configs/') else '') + value.lstrip('./')


def _adapt_components(top):
    # 11.22 requires a Wwise record per sound. Old FMOD-only archives crash
    # its loader and the event banks from later celebrations are no longer installed.
    # Keep unrelated actions, including looping particle and skeleton animation.
    def visit(row):
        keep = []
        components = _components(row)
        obj = components.get('RenderComponent', {}).get('rc.renderObj', (8, {}))[1]
        if obj.get('##name') == (4, 'VegetationRenderObject') and 'QualitySettingsComponent' not in components:
            keep.append((8, {'comp.typename': (4, 'QualitySettingsComponent'), 'filterByType': (1, b'\0'),
                             'requiredGroup': (4, 'VegetationCount'), 'requiredQuality': (4, 'regular')}))
        for kind, part in row['components'][1].values():
            if kind != 8:
                continue
            name = part['comp.typename'][1]
            if name in ('SoundComponent', 'IBLComponent', 'DirectionalShadowComponent'):
                continue
            if name == 'LightComponent' and not any(part['lc.light'][1]['type'][1]):
                continue
            if name == 'SlotComponent':
                if 'sc.attachmentTransform' in part:
                    transform = {'tc.localMatrix': part['sc.attachmentTransform']}
                    _transform(transform)
                    pose = b''.join(transform['tc.local'+s][1] for s in ('Translation', 'Scale', 'Rotation'))
                else:
                    pose = b''.join(part['sc.attachment'+s][1] for s in ('Translation', 'Scale', 'Rotation'))
                slot = {'name': part['sc.slotName'], 'transform': (29, pose),
                        'configFilePath': (4, 'items_hangar_main_2022.yaml')}
                part = {'comp.typename': (4, 'NewSlotComponent'), 'slotItemsCount': _u(1),
                        'slots': (8, {'0000': (8, slot)})}
            if name == 'ActionComponent':
                actions = [item for item in part.values() if item[0] == 8
                           and int.from_bytes(item[1]['act.type'][1], 'little') != 2]
                if not actions:
                    continue
                part = {'comp.typename': part['comp.typename'], 'ac.actionCount': _u(len(actions)),
                        **{f'{i:04}': a for i, a in enumerate(actions)}}
            keep.append((8, part))
        row['components'] = 8, {'count': _u(len(keep)), **{f'{i:04}': c for i, c in enumerate(keep)}}
        for _, child in row.get('#hierarchy', (27, []))[1]:
            visit(child)
    for _, row in top['#hierarchy'][1]:
        visit(row)


def _scene(content, data, paths, *, main):
    raw = dvpl.decode(content)
    if len(raw) < 36 or raw[:4] != b'SFV2':
        raise ValueError('Invalid hangar scene')
    version = struct.unpack_from('<I', raw, 4)[0]
    geometry = None
    if version >= 30:
        prefix, top = classic.read_scene(raw, (30, 32, 35, 41, 43, 47, 48, 49))
        prefix = prefix[:4] + _u32(max(version, 41)) + prefix[8:]
    else:
        top, prefix, geometry = _legacy(raw, version)
    if main and '#sceneComponentSets' not in top:
        donor = data/'3d/Maps/hangar/hv1.sc2.dvpl'
        template = classic._scene(dvpl.read(donor), (48, 49))['#sceneComponentSets']
        classic._lighting(top, template, ibl_prefix='../hangar/')
        for _, row in top['#hierarchy'][1]:
            old = _components(row).get('IBLComponent')
            if old:
                for _, part in top['#sceneComponentSets'][1]['Default'][1]:
                    if part['comp.typename'][1] == 'IBLComponent':
                        part.update(old)
    if version <= 41:
        _adapt_components(top)
        quality = {'SphericalLit': 'Spherical Harmonics', 'SpeedTree.SphericalLit': 'Spherical Harmonics',
                   'BlinnPhongAllQualities': 'Tank', 'TileMaskAllQualities': 'Landscape'}
        for _, material in top['#dataNodes'][1]:
            shader = material.get('fxName', (4, ''))[1].removeprefix('~res:/Materials/').removesuffix('.material')
            if shader in quality:
                material.setdefault('qualityGroup', (4, quality[shader]))
    body = _Table().encode(_relocate((8, top), paths)[1])
    return dvpl.encode(prefix + body), geometry


def check_geometry(scene, geometry):
    """A missing or mismatched polygon stream can terminate the release client."""
    header = Archive(scene)
    if header.take(4) != b'SFV2':
        raise ValueError('Invalid SFV2 scene')
    header.take(8)
    header.load()
    descriptor = header.take(header.number('I'))
    if len(descriptor) not in (12, 20):
        raise ValueError('Unsupported hangar geometry descriptor')
    reader = Archive(geometry)
    if reader.take(8) != b'SCPG'+_u32(1):
        raise ValueError('Invalid hangar geometry')
    count = reader.number('I')
    if count != reader.number('I') or count > 100000:
        raise ValueError('Invalid hangar polygon count')
    stream_id = 0
    for _ in range(count):
        group = reader.load()
        ident = group.get('#id')
        if group.get('##name') != 'PolygonGroup' or not isinstance(ident, bytes) or len(ident) != 8:
            raise ValueError('Invalid hangar polygon group')
        stream_id = polygon_stream_id(stream_id, int.from_bytes(ident, 'little'))
    if reader.pos != len(geometry) or descriptor[4:12] != stream_id.to_bytes(8, 'little'):
        raise ValueError('Hangar scene and geometry do not match')


def convert(data, folder, resources):
    """Keep spritemaps, item scenes and presets local to this one overlay."""
    prefix = f'Data/3d/Maps/{folder}/'
    files, paths = {}, {}
    configs = {}
    for name, content in resources.items():
        if not name.endswith('.dvpl'):
            content = dvpl.encode(content)
        name = name.removesuffix('.dvpl')
        if name.startswith(prefix):
            rel = name.removeprefix(prefix)
            files[rel+'.dvpl'] = content
            paths['~res:/'+name[5:]] = TARGET + rel
        elif '/Configs/Particles/' in name and name.endswith('.yaml'):
            configs[name[5:]] = dvpl.decode(content).decode('utf-8-sig')
            paths['~res:/'+name[5:]] = TARGET + '_fx/' + name[5:]
        elif name.startswith('Data/Gfx/Particles/'):
            sprite = name.removeprefix('Data/Gfx/Particles/')
            if sprite.endswith('.txt'):
                text = dvpl.decode(content).replace(b'texture0.tex', b'texture0.packed.webp')
                content = dvpl.encode(text)
            if sprite.endswith(('.txt', '.packed.webp')):
                key = sprite.removesuffix('.txt').removesuffix('.packed.webp')
                paths['~res:/Gfx/Particles/'+key] = TARGET + '_particles/' + key
            files['_particles/'+sprite.replace('.dx11.webp', '.packed.webp')+'.dvpl'] = content
    if folder == 'hangar_helloween2022':
        # The shipped scene still refers to four editor paths under test/.
        for suffix in ('Line_mask/Gradient_X_01', 'Noise3/Noise_4', 'Noise_lava/Explosion_02', 'Noise1/noise3'):
            local = suffix.replace('Noise1/', 'WPO_Noise/')
            paths['~res:/Gfx/Particles/test/'+suffix] = TARGET + '_particles/hangar_halloween_2022/' + local
    for name, text in configs.items():
        def link(match):
            original = match[1]
            key = '~res:/'+_particle_path(original)
            target = paths.get(key, key)
            if not original.startswith('~res:/'):
                target = posixpath.relpath(target, posixpath.dirname(TARGET + '_fx/' + name))
            return '"' + target + '"'
        text = re.sub(r'"([^"]*/Particles/[^"]+)"', link, text)
        if folder == 'hangar_forest_hell' and '~res:/~res:' in text:
            # The 2019 depot left editor placeholders in the smoke and light layers.
            sprite = ('SmokeMain/SmokeMain' if 'smoke' in name.lower()
                      else 'Rays_v2' if 'light_rays/' in name else 'glow_low2')
            text = text.replace('~res:/~res:', TARGET + '_particles/hangar_forest_hell/' + sprite)
        files['_fx/'+name+'.dvpl'] = dvpl.encode(text.encode())
    for name in list(files):
        if name.endswith('.sc2.dvpl'):
            scene, geometry = _scene(files[name], data, paths, main='/' not in name)
            files[name] = scene
            if geometry is not None:
                files[name.removesuffix('.sc2.dvpl')+'.scg.dvpl'] = geometry
    for shared in ('Data/3d/items.yaml.dvpl', 'Data/3d/Customization.yaml.dvpl'):
        if shared in resources:
            import yaml
            items = [item for item in yaml.safe_load(dvpl.decode(resources[shared]))
                     if item['Path'].startswith('~res:/'+prefix[5:])]
            files['items_hangar_main_2022.yaml.dvpl'] = dvpl.encode(yaml.safe_dump(items).encode())
    for name in list(files):
        if name.endswith('.yaml.dvpl'):
            files[name] = dvpl.encode(dvpl.decode(files[name]).replace(
                ('~res:/'+prefix[5:]).encode(), TARGET.encode()))
    name = f'Data/3d/Configs/Presets/{folder}/presets.yaml'
    preset = dvpl.encode(resources[name]) if name in resources else resources.get(name+'.dvpl')
    return files, preset


def _transform(component):
    """Decompose a DAVA row-vector affine matrix into the newer TRS fields."""
    import numpy as np
    for prefix in ('tc.local', 'tc.world'):
        if prefix+'Matrix' not in component:
            continue
        matrix = component.pop(prefix+'Matrix')[1]
        m = np.frombuffer(matrix, dtype='<f4').reshape(4, 4)
        if not np.isfinite(m).all():
            raise ValueError('Non-finite DAVA transform')
        scale = np.linalg.norm(m[:3, :3], axis=1)
        if np.linalg.det(m[:3, :3]) < 0:
            scale[0] *= -1
        a, b, c = m[:3, :3] / np.where(scale == 0., 1., scale)[:, None]
        # The dominant eigenvector gives a unit quaternion even at a half turn.
        q = np.linalg.eigh([
            [a[0]-b[1]-c[2], 0, 0, 0],
            [a[1]+b[0], b[1]-a[0]-c[2], 0, 0],
            [a[2]+c[0], b[2]+c[1], c[2]-a[0]-b[1], 0],
            [b[2]-c[1], c[0]-a[2], a[1]-b[0], a[0]+b[1]+c[2]],
        ])[1][:, -1]
        component[prefix+'Translation'] = 12, matrix[48:60]
        component[prefix+'Scale'] = 12, scale.astype('<f4').tobytes()
        component[prefix+'Rotation'] = 13, q.astype('<f4').tobytes()


_SHADERS = {
    'NormalizedBlinnPhongPerPixel': 'BlinnPhongAllQualities',
    'NormalizedBlinnPhongAllQualities': 'BlinnPhongAllQualities',
    'SphericalLitAllQualities.Textured': 'SphericalLit',
    'SphericalLitAllQualities.SpeedTreeLeaf': 'SpeedTree.SphericalLit',
    'SpeedTreeLeaf': 'SpeedTree',
}
_PRESETS = {'Alphablend': 'AlphaBlend', 'Alphatest': 'AlphaTest', 'Alphamask': 'AlphaMask',
            'Lightmap': 'LightMap', 'Flowmap': 'FlowMap', 'Additive': 'Additive'}


def _shader(node):
    if 'fxName' not in node:
        return
    name = node['fxName'][1].removeprefix('~res:/Materials/').removesuffix('.material')
    presets = {}
    while '.' in name and name.rsplit('.', 1)[1] in (*_PRESETS, 'Opaque'):
        name, suffix = name.rsplit('.', 1)
        if suffix in _PRESETS:
            presets[_PRESETS[suffix]] = 1, b'\x01'
    name = _SHADERS.get(name, name)
    node['fxName'] = 4, f'~res:/Materials/{name}.material'
    if presets:
        node['enabledPresets'] = 8, presets


def _legacy(raw, version):
    """Read KA1 depth-first entities and move inline polygon streams to SCPG v1."""
    from .dava_proving_scene import _TypedReader, _archive1
    if version not in range(20, 29):
        raise ValueError(f'Unsupported historical scene version {version}')
    reader = _TypedReader(raw)
    reader.take(8)
    count = reader.number('I')
    reader.load()
    reader.take(reader.number('I'))
    nodes, polygons = [], []
    stream_id = 0
    for _ in range(reader.number('I')):
        node = reader.load()
        if node['##name'][1] == 'PolygonGroup':
            if 'primitiveCount' not in node:
                node['primitiveCount'] = _i(int.from_bytes(node['indexCount'][1], 'little') // 3)
            polygons.append(_archive1(node))
            stream_id = polygon_stream_id(stream_id, int.from_bytes(node['#id'][1], 'little'))
        else:
            nodes.append((8, node))
    geom_id = reader.take(8) if version >= 26 else bytes(8)
    start = reader.pos
    marker = reader.load()
    if marker.get('##name') == (4, 'GlobalMaterial'):
        count -= 1
        ident = marker['globalMaterialId'][1]
        for _, node in nodes:
            if node['#id'][1] == ident:
                node['##name'] = 4, 'SceneRenderConfig'
                for key in ('materialName', 'textures', 'tools_info'):
                    node.pop(key, None)
            if node.get('parentMaterialKey', (None, None))[1] == ident:
                del node['parentMaterialKey']
    else:
        reader.pos = start
    for _, node in nodes:
        if version <= 25 and node['##name'][1] == 'NMaterial':
            _shader(node)
    components = reader.load() if version >= 28 else {'count': _u(0)}

    def entity(depth=0):
        if depth > 128:
            raise ValueError('Excessive hangar scene nesting')
        row = reader.load()
        children = int.from_bytes(row.pop('#childrenCount')[1], 'little')
        row.pop('localTransform', None)
        if children:
            row['#hierarchy'] = 27, [entity(depth+1) for _ in range(children)]
        for kind, part in row['components'][1].values():
            if kind == 8:
                part.pop('comp.type', None)
                if part['comp.typename'][1] == 'TransformComponent':
                    _transform(part)
        return 8, row

    top = {'#dataNodes': (27, nodes), '#sceneComponents': (8, components),
           '#hierarchy': (27, [entity() for _ in range(count)])}
    if reader.pos != len(raw):
        raise ValueError('Trailing legacy scene data')
    geometry = None
    if polygons:
        geometry = dvpl.encode(b'SCPG' + _u32(1) + _u32(len(polygons))*2 + b''.join(polygons))
        geom_id = stream_id.to_bytes(8, 'little')
    prefix = b'SFV2' + _u32(41) + _u32(count) + _archive1({}) + _u32(12) + _u32(1) + geom_id
    return top, prefix, geometry
