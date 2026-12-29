"""Assemble original per-batch DAVA materials, LODs, live tracks and local armor."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import re
import struct
import zlib

import numpy as np

from ..dava_proving_scene import _Table, _archive1, _entity, _i, _q, _u, polygon_stream_id
from ..vehicle_data import VehicleDefinition
from ..wot_pc.sc2_patcher import _identity_transform
from . import extractor as ex
from .geometry import Frame, Stream, assemble, number
from .recipe import PARTS


@dataclass(frozen=True)
class Part:
    role: str
    vehicle: VehicleDefinition
    frame: Frame
    parent: str = ''

    @property
    def key(self):
        return f'{self.vehicle.nation}/{self.vehicle.name}'

    @property
    def mount(self):
        return ex.pivot(self.vehicle, self.role)


def layout(game, recipe):
    vehicles = {role: ex.choose(game, recipe[role]['tank'], role, recipe[role]['variant'])
                for role in PARTS}
    fixed = recipe['turret']['none'] or ex.casemate(vehicles['turret'])
    if fixed:
        vehicles['turret'] = vehicles['hull']
        if not ex.has_gun_armor(vehicles['gun']):
            raise ValueError('Casemate requires a gun with collision armor. Choose another gun or variant.')
    lift = ex.hull_lift(vehicles['chassis'], vehicles['hull'])
    frames = assemble(recipe, vehicles['hull'], vehicles['turret'], lift=lift)
    parts = {r: Part(r, v, frames[r]) for r, v in vehicles.items()}
    attachments = []
    for spec in recipe['extras']:
        v = ex.choose(game, spec['tank'], spec['part'], spec['variant'])
        if spec['part'] == 'turret' and ex.casemate(v):
            raise ValueError('This attachment has no turret')
        parent = spec['parent']
        if fixed and parent == 'turret':
            raise ValueError('Attach casemate details to the hull or gun')
        attachments.append(Part(spec['part'], v, frames[parent].child(spec), parent))
    return parts, fixed, attachments


class Textures:
    """One local copy per texture stem. Paths are scoped to this assembly, even on fallback quality."""

    def __init__(self, game, tag, files):
        self.game = game
        self.tag = tag
        self.files = files
        self.copies = {}

    def copy(self, directory, ref, *, absolute=False):
        stem = ex.texture_stem(self.game, directory, ref)
        if stem not in self.copies:
            paths = ex.texture_files(self.game, stem)
            if not paths:
                raise ValueError(f'Texture unavailable in this client: {ref}')
            suffix = re.search(r'_(BC|RM|NM|CM|MASK|MISC)$', stem, re.I)
            new = f'maps/{self.tag}_{len(self.copies):03}' + (suffix[0] if suffix else '')
            for name in paths:
                target = f'{ex.TANKS}/{self.tag}/{new}{name[len(stem):]}'
                self.files[target] = ex.resource(self.game, name).read_bytes()
            self.copies[stem] = new + '.tex'
        prefix = f'~res:/3d/Tanks/{self.tag}/' if absolute else ''
        return prefix + self.copies[stem]


def _blob_id(ident):
    return 6, struct.pack('<Q', ident)


def _entity_node(name, ident, components):
    node = _entity(name, ident, [*components, ('TransformComponent', _identity_transform())])
    node[1].update(flags=_u(2), visibility=_q(0))
    return node


class Scene:
    def __init__(self, textures, *, collision=False):
        self.textures = textures
        self.collision = collision
        self.entities = {}
        self.materials = {}
        self.geometry = []
        self.bounds = {}
        self.signature = 0

    def _material(self, base, mid, ancestors=()):
        key = base, mid
        if key in self.materials:
            return self.materials[key][0]
        if mid in ancestors or len(ancestors) > 10:
            raise ValueError('Circular tank material')
        node = deepcopy(ex.source(base).materials[mid])
        if 'parentMaterialKey' in node:
            parent = self._material(base, number(node['parentMaterialKey']), (*ancestors, mid))
            node['parentMaterialKey'] = _q(parent)
        # Discard skin switches. Preserve both the classic albedo and all PBR maps,
        # shader flags, sampler states, quality group and instance inheritance.
        if 'configArchive_0' in node:
            # 11.22 uses a flat shader for a single config. An archive with count=1
            # loads as an untextured mesh and loses UVs required by track bending.
            config = node['configArchive_0'][1]
            node = {k: v for k, v in node.items() if not k.startswith('configArchive_') and k != 'configCount'}
            node.update({k: v for k, v in config.items() if k != 'configName'})
        maps = node.get('textures', (8, {}))[1]
        for k, (kind, path) in list(maps.items()):
            maps[k] = kind, self.textures.copy(base.parent, path)
        ident = len(self.materials) + 1
        node['#id'] = _blob_id(ident)
        suffix = '_track_mtr' if 'track' in node.get('materialName', (4, ''))[1].lower() else ''
        node['materialName'] = (4, f'{self.textures.tag}_{ident}{suffix}')
        self.materials[key] = ident, (8, node)
        return ident

    def _mesh(self, base, batch, frame):
        group = ex.source(base).groups[number(batch['rb.datasource'])].copy()
        stream = Stream(group, writable=True)
        if self.collision and stream.format != 0x207:
            raise ValueError('Missing armor material indices')
        batch['rb.aabbox'] = stream.bake(frame)
        ident = 100000 + len(self.geometry)
        group['#id'] = _blob_id(ident)
        batch['rb.datasource'] = _q(ident)
        batch['rb.nmatname'] = _q(self._material(base, number(batch['rb.nmatname'])))
        self.signature = polygon_stream_id(self.signature, ident)
        self.geometry.append(_archive1(group))
        return stream.pos.min(axis=0), stream.pos.max(axis=0)

    def _append(self, target, render):
        """Add detail geometry to the actual moving owner, matching its LOD schedule."""
        owner = self.entities[target][1]
        components = owner['components'][1]
        rc = next(v for k, v in components.values() if k == 8 and v['comp.typename'][1] == 'RenderComponent')
        ro = rc['rc.renderObj'][1]
        batches = ro['ro.batches'][1]
        def lods(obj):
            return {key: number(obj[f'rb{int(key)}.lodIndex']) for key in obj['ro.batches'][1]}
        levels = lods(render)
        for lod in sorted(set(lods(ro).values())):
            best = min(levels.values(), key=lambda l: abs(lod - l))
            for key, level in levels.items():
                if level == best:
                    i = len(batches)
                    batches[f'{i:04}'] = render['ro.batches'][1][key]
                    ro[f'rb{i}.lodIndex'] = _i(lod)
                    ro[f'rb{i}.switchIndex'] = _i(-1)
        ro['ro.batchCount'] = _u(len(batches))

    def insert(self, part):
        v = part.vehicle
        base = v.collision_asset if self.collision else v.visual_asset
        details = []
        objects = ex.render_objects(v, part.role, collision=self.collision)
        if self.collision and part.role == 'gun' and not ex.has_gun_armor(v):
            # A mesh carrying only ignored (-1) faces is an empty gun owner.
            objects = ()
        for name, transform, comps in objects:
            if part.parent and (name.startswith('HP_') or '_crash' in name):
                continue
            render = deepcopy(comps['RenderComponent']['rc.renderObj'][1])
            batches = render.get('ro.batches', (8, {}))[1]
            if not batches:
                continue
            frame = part.frame.dava(transform, part.mount, collision=self.collision)
            for _, batch in batches.values():
                low, high = self._mesh(base, batch, frame)
                if not name.startswith('HP_') and '_crash' not in name:
                    key = 'chassis' if name.startswith('chassis_track_') else name
                    a, b = self.bounds.get(key, (low, high))
                    self.bounds[key] = np.minimum(a, low), np.maximum(b, high)
            if part.parent or '_hide_elements' in name:
                target = {'gun': 'gun_01', 'turret': 'turret_01', 'chassis': 'hull'}.get(part.parent, 'hull')
                details.append((target if part.parent else name.split('_hide_elements')[0], render))
                continue
            if name in self.entities:
                raise ValueError(f'Duplicate mesh owner {name}')
            pieces = []
            if 'LodComponent' in comps:
                pieces.append(('LodComponent', comps['LodComponent']))
            pieces.append(('RenderComponent', {'rc.renderObj': (8, render)}))
            self.entities[name] = _entity_node(name, len(self.entities) + 2, pieces)
        for target, render in details:
            if target not in self.entities and target.endswith('_nc'):
                target = target[:-3]
            self._append(target, render)
        # Several stock guns have a deliberately empty native collision entity.
        if self.collision and part.role == 'gun' and 'gun_01' not in self.entities:
            if not any(n == v.gun.geometry for n, _ in ex.source(base).nodes):
                raise ValueError('Gun collision entity missing')
            self.entities['gun_01'] = _entity_node('gun_01', len(self.entities) + 2, [])

    def encode(self):
        nodes = list(self.entities.values())
        if not self.collision:
            root = _entity_node(self.textures.tag, 1, [])
            root[1]['#hierarchy'] = (27, nodes)
            nodes = [root]
        top = {'#dataNodes': (27, [node for _, node in self.materials.values()]),
               '#hierarchy': (27, nodes), '#sceneComponentSets': (8, {'Default': (27, [])}),
               '#sceneComponents': (8, {'count': _u(0)})}
        n = len(self.geometry)
        scg = b'SCPG' + struct.pack('<3I', 1, n, n) + b''.join(self.geometry)
        descriptor = struct.pack('<IQQ', 1, self.signature, zlib.crc32(scg))
        header = b'SFV2' + struct.pack('<II', 48, len(nodes)) + b'KA\x01\0\0\0\0\0'
        sc2 = header + struct.pack('<I', len(descriptor)) + descriptor + _Table().encode(top)
        return sc2, scg


def compile_scenes(textures, parts, fixed, attachments):
    visual, armor = Scene(textures), Scene(textures, collision=True)
    for role, part in parts.items():
        if role == 'turret' and fixed:
            continue
        visual.insert(part)
        if role != 'chassis':
            armor.insert(part)
    for part in attachments:
        visual.insert(part)
    required = {'hull', 'gun_01'} if fixed else {'hull', 'gun_01', 'turret_01'}
    if not required.issubset(visual.entities) or not required.issubset(armor.entities):
        raise ValueError('Missing visual or armor component')
    for side in ('L', 'R'):
        if not any(n.startswith('chassis_track_' + side) for n in visual.entities):
            raise ValueError('Chassis missing support track')
    return visual, armor
