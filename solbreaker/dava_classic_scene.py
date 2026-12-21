"""Transcode the user's SFV2 v30 maps to the v41 envelope understood by Blitz 11.22."""
import struct

from . import dvpl
from .dava_proving_scene import _Table, _TypedReader, _components, _u32


def read_scene(raw, versions):
    """Keep the original metadata and variable-length descriptor with the tree."""
    reader = _TypedReader(raw)
    if reader.take(4) != b'SFV2' or reader.number('I') not in versions:
        raise ValueError('Unexpected classic map scene version')
    reader.number('I')
    reader.load()
    reader.take(reader.number('I'))
    prefix = raw[:reader.pos]
    top = reader.load()
    if reader.pos != len(raw):
        raise ValueError('Unexpected trailing scene data')
    return prefix, top


def _scene(raw, versions):
    return read_scene(raw, versions)[1]


def lighting_template(data):
    """Use a stock 11.22 map for environment lighting absent from v30."""
    root = data/'3d/Maps/06_rudniki_rd'
    for name in ('diffuse', 'specular'):
        if not (root/'IBL'/f'{name}.dx11.dds.dvpl').is_file():
            raise ValueError('Missing 11.22 environment lighting')
    native = _scene(dvpl.read(root/'06_rudniki_rd.sc2.dvpl'), (48, 49))
    return native['#sceneComponentSets']


def _lighting(top, template, *, ibl_prefix='../06_rudniki_rd/'):
    from copy import deepcopy
    top['#sceneComponentSets'] = deepcopy(template)
    render = next(node for _, node in top['#dataNodes'][1] if node['##name'][1] == 'SceneRenderConfig')
    properties, flags = render['properties'][1], render['flags'][1]
    for _, component in top['#sceneComponentSets'][1]['Default'][1]:
        name = component['comp.typename'][1]
        if name == 'IBLComponent':
            for field in ('ibl.diffuse', 'ibl.specular', 'ibl.source', 'ibl.output'):
                component[field] = 4, ibl_prefix + component[field][1]
        elif name == 'SceneRenderConfigComponent':
            # v30 shader properties have a one-byte type and four-byte count.
            for field, (kind, _) in component.items():
                if field in flags and kind == 1:
                    component[field] = 1, flags[field][1][:1]
                if field in properties:
                    prop = properties[field][1]
                    if kind == 17 and prop[0] == 2:
                        component[field] = 17, prop[5:] + struct.pack('<f', 1.)
                    elif kind == 3 and prop[0] == 0:
                        component[field] = 3, prop[5:]
        elif name == 'DirectionalLightComponent':
            for _, node in top['#hierarchy'][1]:
                comps = _components(node)
                if 'LightComponent' not in comps:
                    continue
                light = comps['LightComponent']['lc.light'][1]
                if not int.from_bytes(light['flags'][1], 'little') & 1:
                    continue
                transform = comps['TransformComponent']
                component['transformNode'][1]['transform'] = 29, b''.join(
                    transform['tc.world' + part][1] for part in ('Translation', 'Scale', 'Rotation'))
                for channel in ('color.r', 'color.g', 'color.b'):
                    component['light'][1][channel] = light[channel]
                # The v30 dynamic light used unit intensity and baked ambient.
                component['light'][1]['intensity'] = 3, struct.pack('<f', 4.)
                break
    render['flags'] = 8, {}
    render['properties'] = 8, {name: properties[name] for name in ('shadowColor', 'waterColor')
                               if name in properties}
    render['shadowMapsAvailable'] = 1, b'\x01'
    top.setdefault('#sceneComponents', (8, {'count': (7, _u32(0))}))


def convert(content, template=None):
    """The DX11 FX archives only require the shared 12-byte descriptor envelope."""
    raw = dvpl.decode(content)
    if (raw[:8] != b'SFV2' + _u32(30) or raw[12:24] != b'KA\x01\x00' + _u32(0) + _u32(12)
            or raw[36:40] != b'KA\x02\x00'):
        raise ValueError('Unsupported Blitz 7.8 scene envelope')
    body = raw[36:]
    if template is not None:
        top = _scene(raw, (30,))
        _lighting(top, template)
        body = _Table().encode(top)
    return dvpl.encode(raw[:4] + _u32(41) + raw[8:36] + body)


def temple_tiles(content):
    """Fit the stock 11.22 Asian house atlas to the older roof and wall UVs."""
    import numpy as np

    raw = dvpl.decode(content)
    if (raw[:4] != b'DDS ' or raw[84:88] != b'DXT1'
            or struct.unpack_from('<II', raw, 12) != (1024, 1024)):
        raise ValueError('Unexpected Asian house donor texture')
    # Copy BC1 blocks directly at each mip level. The donor's lower left
    # quadrant is plaster, but most v30 roof slopes sample that quadrant.
    output = bytearray(raw)
    offset = 128
    for level in range(6):
        size = 256 >> level
        blocks = np.frombuffer(output, dtype='V8', count=size*size, offset=offset).reshape(size, size)
        stock = blocks.copy()
        half = size // 2
        left, top, bottom = round(size*.42), round(size*.40), round(size*.69)
        blocks[half:, :half] = stock[half:, half:]
        blocks[top:bottom, :left] = stock[top+size//4:bottom+size//4, half:half+left]
        # The lower facade uses the red lattice from the upper left.
        end = 3*size//4
        blocks[top:end, left:] = stock[:end-top, :size-left]
        offset += size*size*8
    return dvpl.encode(bytes(output))
