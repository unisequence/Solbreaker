"""Author collision-free DAVA prefabs and local translucent materials for Sense."""
from dataclasses import dataclass
from math import cos, isfinite, pi, sin
from pathlib import Path
import struct
import zlib

from .. import dvpl
from ..connection import atomic_write, ensure_lab
from ..dava_proving_scene import _Table, _components, _merge_batch, _mesh
from ..platform_io import private_lock
from .attachment_assets import DIRECTORY, _identity, install_models


DEMO_RING = 2
DEMO_BEACON = 3
MAX_MATERIALS = 16
_MATERIAL_FILE = 'Tint.material'
_MATERIAL_PATH = f'~res:/{DIRECTORY}/{_MATERIAL_FILE}'
_MATERIAL = b'''Material:
    Layers: [ TransclucentRenderLayer ]
    Shader: ~res:/Materials/Shaders/Default/simple-color
    UniqueDefines: [ ALPHABLEND, FLATCOLOR ]
    RenderState:
        blend: true
        depthTest: true
        depthWrite: false
        depthFunc: CMP_LEQUAL
        cullMode: NONE
    Passes:
        Forward:
        DepthOnly:
            enabled: false
        ShadowMap:
            enabled: false
        GBuffer:
            enabled: false
'''


@dataclass(frozen=True, slots=True)
class Mesh:
    name: str
    vertices: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]
    color: tuple[float, float, float, float]
    corner_normals: tuple[tuple[float, float, float], ...] = ()


def build_model(name, meshes, *, opaque=False):
    """Return an SC2/SCG pair from DAVA Z-up triangle meshes and RGBA colors."""
    meshes = tuple(meshes)
    if not isinstance(name, str) or not name or not 1 <= len(meshes) <= MAX_MATERIALS:
        raise ValueError(f'Sense VFX need one to {MAX_MATERIALS} mesh materials')
    if len({part.name for part in meshes}) != len(meshes):
        raise ValueError('Sense VFX mesh names must be distinct')
    mesh = render = None
    materials, groups = [], []
    signature = 0
    for index, part in enumerate(meshes):
        if len(part.color) != 4 or any(not isfinite(c) or not 0 <= c <= 1 for c in part.color):
            raise ValueError('Sense VFX colors must contain four RGBA components between 0 and 1')
        if (not isinstance(part.name, str) or not part.name or not part.vertices
                or any(len(vertex) != 3 for vertex in part.vertices)
                or any(len(face) != 3 or any(type(corner) is not int for corner in face)
                       for face in part.triangles)):
            raise ValueError('Sense VFX geometry requires named triangle meshes with XYZ vertices')
        geometry = {'name': part.name, 'color': part.color, 'solid': False,
                    'triangles': part.triangles, 'vertices': part.vertices}
        if part.corner_normals:
            geometry['corner_normals'] = part.corner_normals
        node, material, ident, group = _mesh(geometry, index, _identity())
        if not opaque:
            material[1].update({
                'fxName': (4, _MATERIAL_PATH),
                # Native property storage starts with type=float4 and array size=1.
                'properties': (8, {'flatColor': (6, struct.pack('<BI4f', 3, 1, *part.color))}),
            })
        render_part = _components(node[1])['RenderComponent']['rc.renderObj'][1]
        if mesh is None:
            mesh, render = node, render_part
        else:
            _merge_batch(render, render_part)
        materials.append(material)
        groups.append(group)
        signature ^= (((((ident << 26) + signature) << 6) + (signature >> 2)
                       + 0x9e3779b99e3779b9) ^ ident) & 0xffffffffffffffff
    mesh[1]['name'] = (4, name)
    geometry = b'SCPG' + struct.pack('<3I', 1, len(groups), len(groups)) + b''.join(groups)
    archive = {'#dataNodes': (27, materials), '#hierarchy': (27, [mesh]),
               '#sceneComponentSets': (8, {'Default': (27, [])}),
               '#sceneComponents': (8, {'count': (7, struct.pack('<I', 0))})}
    descriptor = struct.pack('<IQQ', 1, signature, zlib.crc32(geometry))
    header = b'SFV2' + struct.pack('<II', 48, 1) + b'KA\x01\0\0\0\0\0'
    return header + struct.pack('<I', len(descriptor)) + descriptor + _Table().encode(archive), geometry


def _ring(name, inner, outer, height, rgba, *, start=0., span=2*pi, steps=24):
    vertices = []
    for i in range(steps+1):
        angle = start + i/steps*span
        vertices.extend((radius*cos(angle), radius*sin(angle), height) for radius in (inner, outer))
    triangles = tuple(face for i in range(0, 2*steps, 2)
                      for face in ((i, i+1, i+3), (i, i+3, i+2)))
    return Mesh(name, tuple(vertices), triangles, rgba)


def demo_models():
    """Build two original cyan/orange registration fixtures."""
    world_ring = build_model('SenseWorldPulse', (
        _ring('PulseCore', .83, 1., 0., (.08, .95, .96, .88)),
        _ring('PulseHalo', 1.15, 1.21, .01, (.02, .38, 1., .48)),
    ))
    beacon_vertices = ((0., 0., .45), (0., 0., -.45), (-.32, 0., 0.),
                       (0., -.22, 0.), (.32, 0., 0.), (0., .22, 0.))
    edges = ((2, 3), (3, 4), (4, 5), (5, 2))
    beacon = build_model('SenseAttachedBeacon', (
        Mesh('BeaconTop', beacon_vertices, tuple((0, a, b) for a, b in edges), (1., .48, .07, .91)),
        Mesh('BeaconBottom', beacon_vertices, tuple((1, b, a) for a, b in edges), (1., .17, .03, .74)),
        _ring('BeaconHalo', .40, .49, 0., (1., .74, .16, .86), start=.1, span=pi*1.72, steps=13),
    ))
    return {DEMO_RING: world_ring, DEMO_BEACON: beacon}


def install(lab: Path, models=None):
    """Install the generated material and the supplied model pairs in a private lab."""
    lab, _ = ensure_lab(lab)
    install_models(lab, demo_models() if models is None else models)
    directory = lab / 'client' / 'Data' / DIRECTORY
    with private_lock(lab / 'private', 'proving-ground.lock'):
        if directory.resolve(strict=True) != directory:
            raise ValueError('Sense VFX require a private resource directory')
        path = directory / f'{_MATERIAL_FILE}.dvpl'
        encoded = dvpl.encode(_MATERIAL)
        if path.is_symlink() or not path.is_file() or path.read_bytes() != encoded:
            atomic_write(path, encoded)
