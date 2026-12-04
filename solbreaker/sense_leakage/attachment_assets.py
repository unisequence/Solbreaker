"""Generate and install the original Sense item demo in a private Blitz lab."""
from pathlib import Path
import struct
import zlib

from .. import dvpl
from ..connection import atomic_write, ensure_lab
from ..dava_proving_scene import _Table, _components, _merge_batch, _mesh
from ..platform_io import private_lock


DIRECTORY = 'SolbreakerSenseItems'
DEMO_MODEL = 1
_BOX_FACES = (
    (0, 3, 2), (0, 2, 1), (4, 5, 6), (4, 6, 7),
    (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
    (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
)


def _box(name, lo, hi, color):
    x, y, z = lo
    X, Y, Z = hi
    return dict(name=name, color=color, solid=False, triangles=_BOX_FACES,
                vertices=((x,y,z), (X,y,z), (X,Y,z), (x,Y,z),
                          (x,y,Z), (X,y,Z), (X,Y,Z), (x,Y,Z)))


def _identity():
    return {
        f'tc.{space}{field}': (kind, struct.pack(f'<{len(value)}f', *value))
        for space in ('local', 'world')
        for field, kind, value in (('Translation', 12, (0., 0., 0.)),
                                   ('Scale', 12, (1., 1., 1.)),
                                   ('Rotation', 13, (0., 0., 0., 1.)))
    }


def demo_model():
    """Return one native v48 SC2 prefab and its SCG, with no external textures."""
    parts = (
        _box('RamHousing', (-.28, -.24, -.25), (.28, .52, .25), (.20, .25, .31, 1.)),
        _box('RamCollar', (-.46, .10, -.36), (.46, .37, .36), (.10, .12, .15, 1.)),
        _box('RamHead', (-.69, .37, -.44), (.69, .85, .44), (.90, .35, .08, 1.)),
        _box('RamFace', (-.53, .84, -.32), (.53, .99, .32), (.32, .36, .40, 1.)),
        _box('RamStripeL', (-.61, .47, .44), (-.34, .74, .46), (.99, .81, .30, 1.)),
        _box('RamStripeR', (.34, .47, .44), (.61, .74, .46), (.99, .81, .30, 1.)),
    )
    mesh = None
    materials, groups = [], []
    signature = 0
    for index, part in enumerate(parts):
        entity, material, ident, group = _mesh(part, index, _identity())
        node = _components(entity[1])['RenderComponent']['rc.renderObj'][1]
        if mesh is None:
            mesh, render = entity, node
        else:
            _merge_batch(render, node)
        materials.append(material)
        groups.append(group)
        signature ^= (((((ident << 26) + signature) << 6) + (signature >> 2)
                       + 0x9e3779b99e3779b9) ^ ident) & 0xffffffffffffffff
    mesh[1]['name'] = (4, 'SolSenseDemoRam')
    geometry = b'SCPG' + struct.pack('<3I', 1, len(groups), len(groups)) + b''.join(groups)
    top = {'#dataNodes': (27, materials), '#hierarchy': (27, [mesh]),
           '#sceneComponentSets': (8, {'Default': (27, [])}),
           '#sceneComponents': (8, {'count': (7, struct.pack('<I', 0))})}
    descriptor = struct.pack('<IQQ', 1, signature, zlib.crc32(geometry))
    header = b'SFV2' + struct.pack('<II', 48, 1) + b'KA\x01\0\0\0\0\0'
    return header + struct.pack('<I', len(descriptor)) + descriptor + _Table().encode(top), geometry


def install_models(lab, models):
    """Install module-supplied {model_id: (sc2, scg)} resource pairs."""
    for ident, (scene, geometry) in models.items():
        if (type(ident) is not int or not 1 <= ident <= 65535
                or not scene.startswith(b'SFV2') or not geometry.startswith(b'SCPG')):
            raise ValueError('Invalid native Sense item model')
    lab, _ = ensure_lab(lab)
    directory = lab / 'client' / 'Data' / DIRECTORY
    with private_lock(lab / 'private', 'proving-ground.lock'):
        directory.mkdir(exist_ok=True)
        if directory.resolve(strict=True) != directory:
            raise ValueError('Sense attachments require a private resource directory')
        for ident, (scene, geometry) in models.items():
            for suffix, data in (('scg', geometry), ('sc2', scene)):
                path = directory / f'{ident}.{suffix}.dvpl'
                encoded = dvpl.encode(data)
                if path.is_symlink() or not path.is_file() or path.read_bytes() != encoded:
                    atomic_write(path, encoded)


def install(lab):
    install_models(lab, {DEMO_MODEL: demo_model()})
