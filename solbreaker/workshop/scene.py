"""Assemble original per-batch DAVA materials, LODs, live tracks and local armor."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import io
import re
import struct
import zlib

import numpy as np

from ..dava_proving_scene import _Table, _archive1, _entity, _i, _q, _u, polygon_stream_id
from ..vehicle_data import VehicleDefinition
from ..wot_pc.sc2_patcher import _identity_transform
from . import extractor as ex
from .custom_mesh import CustomMesh, encode_dds_dvpl, is_custom
from .geometry import GL, Frame, Stream, assemble, number, tangent_space
from .recipe import PARTS


@dataclass(frozen=True)
class Part:
    role: str
    vehicle: VehicleDefinition | None
    frame: Frame
    parent: str = ''
    tint: tuple[float, float, float] = (0.0, 1.0, 1.0)
    custom: CustomMesh | None = None

    @property
    def key(self):
        if self.custom is not None:
            return self.custom.key
        return f'{self.vehicle.nation}/{self.vehicle.name}'

    @property
    def mount(self):
        return ex.pivot(self.vehicle, self.role)


def layout(game, recipe, custom_meshes=None):
    vehicles = {role: ex.choose(game, recipe[role]['tank'], role, recipe[role]['variant'])
                for role in PARTS}
    fixed = recipe['turret']['none'] or ex.casemate(vehicles['turret'])
    if fixed:
        vehicles['turret'] = vehicles['hull']
        if not ex.has_gun_armor(vehicles['gun']):
            raise ValueError('Casemate requires a gun with collision armor. Choose another gun or variant.')
    lift = ex.hull_lift(vehicles['chassis'], vehicles['hull'])
    frames = assemble(recipe, vehicles['hull'], vehicles['turret'], lift=lift)
    def _tint(spec):
        return (float(spec.get('hue', 0.0)), float(spec.get('sat', 1.0)), float(spec.get('val', 1.0)))
    parts = {r: Part(r, v, frames[r], tint=_tint(recipe[r])) for r, v in vehicles.items()}
    attachments = []
    for spec in recipe['extras']:
        parent = spec['parent']
        if fixed and parent == 'turret':
            raise ValueError('Attach casemate details to the hull or gun')
        if is_custom(spec['tank']):
            mesh = (custom_meshes or {}).get(spec['tank'])
            if mesh is None:
                raise ValueError('Custom model is not loaded in this session. Re-import the .glb/.obj file.')
            attachments.append(Part(spec['part'], None, frames[parent].child(spec), parent,
                                    tint=_tint(spec), custom=mesh))
            continue
        v = ex.choose(game, spec['tank'], spec['part'], spec['variant'])
        if spec['part'] == 'turret' and ex.casemate(v):
            raise ValueError('This attachment has no turret')
        attachments.append(Part(spec['part'], v, frames[parent].child(spec), parent, tint=_tint(spec)))
    return parts, fixed, attachments


def _is_tinted(tint):
    return (tint is not None
            and (abs(tint[0]) > 1e-3 or abs(tint[1] - 1.0) > 1e-3 or abs(tint[2] - 1.0) > 1e-3))


def _apply_tint_dds(raw_dvpl: bytes, tint: tuple[float, float, float]) -> bytes:
    """Decode a .dds.dvpl albedo texture, apply HSV tint matching viewer.js, re-encode BGRA DDS + DVPL."""
    from PIL import Image
    from .. import dvpl
    from ..wot_pc.textures import _make_bgra_dds

    h_deg, sat_mul, val_mul = tint
    raw = bytearray(dvpl.decode(raw_dvpl))
    if len(raw) >= 132 and raw[84:88] == b'DX10':
        fmt = struct.unpack_from('<I', raw, 128)[0]
        struct.pack_into('<I', raw, 128, ex._DXGI_SRGB_TO_UNORM.get(fmt, fmt))
    with Image.open(io.BytesIO(raw)) as img:
        arr = np.asarray(img.convert('RGBA'), dtype=np.float32)
    rgb = arr[:, :, :3] / 255.0
    cmax = rgb.max(axis=2)
    cmin = rgb.min(axis=2)
    delta = cmax - cmin
    eps = 1e-10
    h = np.zeros_like(cmax)
    mask_r = (delta > eps) & (cmax == rgb[:, :, 0])
    mask_g = (delta > eps) & (cmax == rgb[:, :, 1]) & ~mask_r
    mask_b = (delta > eps) & ~mask_r & ~mask_g
    h[mask_r] = ((rgb[mask_r, 1] - rgb[mask_r, 2]) / delta[mask_r]) % 6.0
    h[mask_g] = ((rgb[mask_g, 2] - rgb[mask_g, 0]) / delta[mask_g]) + 2.0
    h[mask_b] = ((rgb[mask_b, 0] - rgb[mask_b, 1]) / delta[mask_b]) + 4.0
    h = ((h / 6.0) + (h_deg / 360.0)) % 1.0
    s = np.clip(np.where(cmax > eps, delta / (cmax + eps), 0.0) * sat_mul, 0.0, 1.0)
    v = np.clip(cmax * val_mul, 0.0, 1.0)
    c = v * s
    x = c * (1.0 - np.abs((h * 6.0) % 2.0 - 1.0))
    m = v - c
    sector = (h * 6.0).astype(np.int32) % 6
    out = np.zeros_like(rgb)
    for sec, (r_c, g_c, b_c) in enumerate(((c, x, 0), (x, c, 0), (0, c, x), (0, x, c), (x, 0, c), (c, 0, x))):
        sel = sector == sec
        if not np.any(sel):
            continue
        out[sel, 0] = (r_c[sel] if isinstance(r_c, np.ndarray) else 0.0) + m[sel]
        out[sel, 1] = (g_c[sel] if isinstance(g_c, np.ndarray) else 0.0) + m[sel]
        out[sel, 2] = (b_c[sel] if isinstance(b_c, np.ndarray) else 0.0) + m[sel]
    rgba = np.empty_like(arr, dtype=np.uint8)
    rgba[:, :, :3] = np.clip(np.round(out * 255.0), 0, 255).astype(np.uint8)
    rgba[:, :, 3] = arr[:, :, 3].astype(np.uint8)
    return dvpl.encode(_make_bgra_dds(rgba))


class Textures:
    """One local copy per texture stem. Paths are scoped to this assembly, even on fallback quality."""

    def __init__(self, game, tag, files):
        self.game = game
        self.tag = tag
        self.files = files
        self.copies = {}

    def copy(self, directory, ref, *, absolute=False, tint=None):
        stem = ex.texture_stem(self.game, directory, ref)
        suffix = re.search(r'_(BC|RM|NM|CM|MASK|MISC)$', stem, re.I)
        is_color = not suffix or suffix[1].upper() == 'BC'
        tint_key = tuple(round(v, 3) for v in tint) if (_is_tinted(tint) and is_color) else None
        cache_key = (stem, tint_key)
        if cache_key not in self.copies:
            paths = ex.texture_files(self.game, stem)
            if not paths:
                raise ValueError(f'Texture unavailable in this client: {ref}')
            new = f'maps/{self.tag}_{len(self.copies):03}' + (suffix[0] if suffix else '')
            for name in paths:
                target = f'{ex.TANKS}/{self.tag}/{new}{name[len(stem):]}'
                raw = ex.resource(self.game, name).read_bytes()
                if tint_key is not None and name.lower().endswith('.dds.dvpl'):
                    try:
                        raw = _apply_tint_dds(raw, tint_key)
                    except Exception:
                        pass
                self.files[target] = raw
            self.copies[cache_key] = new + '.tex'
        prefix = f'~res:/3d/Tanks/{self.tag}/' if absolute else ''
        return prefix + self.copies[cache_key]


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

    def _material(self, base, mid, ancestors=(), tint=None):
        tint_key = tuple(round(v, 3) for v in tint) if _is_tinted(tint) else None
        key = base, mid, tint_key
        if key in self.materials:
            return self.materials[key][0]
        if mid in ancestors or len(ancestors) > 10:
            raise ValueError('Circular tank material')
        node = deepcopy(ex.source(base).materials[mid])
        if 'parentMaterialKey' in node:
            parent = self._material(base, number(node['parentMaterialKey']), (*ancestors, mid), tint=tint)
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
        non_color = {'normalmap', 'roughnessmetallicmap', 'detailmap', 'maskmap', 'camouflagemap', 'metallicroughnessmap'}
        for k, (kind, path) in list(maps.items()):
            use_tint = tint_key if k.lower() not in non_color else None
            maps[k] = kind, self.textures.copy(base.parent, path, tint=use_tint)
        ident = len(self.materials) + 1
        node['#id'] = _blob_id(ident)
        suffix = '_track_mtr' if 'track' in node.get('materialName', (4, ''))[1].lower() else ''
        node['materialName'] = (4, f'{self.textures.tag}_{ident}{suffix}')
        self.materials[key] = ident, (8, node)
        return ident

    def _mesh(self, base, batch, frame, tint=None):
        group = ex.source(base).groups[number(batch['rb.datasource'])].copy()
        stream = Stream(group, writable=True)
        if self.collision and stream.format != 0x207:
            raise ValueError('Missing armor material indices')
        batch['rb.aabbox'] = stream.bake(frame)
        ident = 100000 + len(self.geometry)
        group['#id'] = _blob_id(ident)
        batch['rb.datasource'] = _q(ident)
        batch['rb.nmatname'] = _q(self._material(base, number(batch['rb.nmatname']), tint=None if self.collision else tint))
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

    def insert_custom(self, part):
        """Bake an imported .glb/.obj attachment into native DAVA SC2/SCG + DDS using hull's material template."""
        if self.collision or part.custom is None:
            return
        from .. import dvpl
        from ..wot_pc.textures import _make_solid_dds

        mesh = part.custom
        # Transform from GL local space -> GL vehicle space -> DAVA space (GL.T)
        pos_gl = mesh.positions.astype(np.float64) @ part.frame.linear.T + part.frame.position
        pos_dava = (pos_gl @ GL).astype(np.float32)
        tris = mesh.indices.astype('<u2')
        nrm, tan, binrm = tangent_space(pos_dava, mesh.uvs, tris)
        vstream = np.empty(len(pos_dava), dtype=[
            ('position', '<3f'), ('normal', '<3f'), ('uv', '<2f'), ('tangent', '<3f'), ('binormal', '<3f'),
        ])
        vstream['position'] = pos_dava
        vstream['normal'] = nrm
        vstream['uv'] = mesh.uvs
        vstream['tangent'] = tan
        vstream['binormal'] = binrm
        pg_id = 100000 + len(self.geometry)
        group = {
            '##name': (4, 'PolygonGroup'),
            '#id': _blob_id(pg_id),
            'cubeTextureCoordCount': _i(0),
            'indexCount': _i(tris.size),
            'indexFormat': _i(0),
            'indices': (6, tris.tobytes()),
            'packing': _i(0),
            'primitiveCount': _i(len(tris)),
            'rhi_primitiveType': _i(1),
            'textureCoordCount': _i(1),
            'vertexCount': _i(len(vstream)),
            'vertexFormat': _i(0x18b),
            'vertices': (6, vstream.tobytes()),
        }
        self.signature = polygon_stream_id(self.signature, pg_id)
        self.geometry.append(_archive1(group))

        # Write custom DDS + flat PBR companion textures
        tex_idx = len(self.textures.copies)
        base_stem = f'maps/{self.textures.tag}_c{tex_idx:03}'
        self.textures.copies[('custom', mesh.mesh_id, part.tint, tex_idx)] = base_stem + '.tex'
        self.textures.files[f'{ex.TANKS}/{self.textures.tag}/{base_stem}.dx11.dds.dvpl'] = encode_dds_dvpl(mesh, part.tint)
        nm_stem = f'maps/{self.textures.tag}_c{tex_idx:03}_NM'
        rm_stem = f'maps/{self.textures.tag}_c{tex_idx:03}_RM'
        self.textures.files[f'{ex.TANKS}/{self.textures.tag}/{nm_stem}.dx11.dds.dvpl'] = dvpl.encode(_make_solid_dds(128, 128, 255))
        self.textures.files[f'{ex.TANKS}/{self.textures.tag}/{rm_stem}.dx11.dds.dvpl'] = dvpl.encode(_make_solid_dds(180, 40, 255))

        # Clone an existing visual material from the assembled hull so shader/flags match 11.22,
        # and wrap it in a Tank instance material matching native DAVA 11.22 RenderBatch conventions.
        template = next((node for _, (_, node) in self.materials.values()
                         if 'textures' in node and 'track' not in node.get('materialName', (4, ''))[1].lower()), None)
        if template is None:
            template = next(node for _, (_, node) in self.materials.values())
        parent_mat = deepcopy(template)
        parent_id = len(self.materials) + 1
        parent_mat['#id'] = _blob_id(parent_id)
        parent_mat['materialName'] = (4, f'{self.textures.tag}_c{parent_id}_parent')
        maps = parent_mat.setdefault('textures', (8, {}))[1]
        if not maps:
            maps['albedo'] = (4, base_stem + '.tex')
        else:
            for k, (kind, _) in list(maps.items()):
                kl = k.lower()
                if 'normal' in kl:
                    maps[k] = (kind, nm_stem + '.tex')
                elif 'rough' in kl or 'metal' in kl or kl.endswith('rmmap'):
                    maps[k] = (kind, rm_stem + '.tex')
                elif 'mask' in kl or 'camo' in kl or 'detail' in kl or 'misc' in kl:
                    continue
                else:
                    maps[k] = (kind, base_stem + '.tex')
        self.materials[('custom_parent', parent_id)] = parent_id, (8, parent_mat)

        inst_id = len(self.materials) + 1
        inst_mat = {
            '##name': (4, 'NMaterial'),
            '#id': _blob_id(inst_id),
            'materialName': (4, f'{self.textures.tag}_c{inst_id}'),
            'parentMaterialKey': _q(parent_id),
            'qualityGroup': parent_mat.get('qualityGroup', (4, 'Tank')),
        }
        self.materials[('custom', inst_id)] = inst_id, (8, inst_mat)

        low, high = pos_dava.min(axis=0), pos_dava.max(axis=0)
        batch = {
            '##name': (4, 'RenderBatch'),
            'rb.classname': (4, 'RenderBatch'),
            'rb.sortingKey': _u(248),
            'rb.aabbox': (19, struct.pack('<6f', *low.tolist(), *high.tolist())),
            'rb.datasource': _q(pg_id),
            'rb.nmatname': _q(inst_id),
        }
        render = {
            'ro.batches': (8, {'0000': (8, batch)}),
            'rb0.lodIndex': _i(0),
            'rb0.switchIndex': _i(-1),
            'ro.batchCount': _u(1),
        }
        target = {'gun': 'gun_01', 'turret': 'turret_01', 'chassis': 'hull'}.get(part.parent, 'hull')
        a, b = self.bounds.get(target, (low, high))
        self.bounds[target] = np.minimum(a, low), np.maximum(b, high)
        self._append(target, render)

    def insert(self, part):
        if part.custom is not None:
            return self.insert_custom(part)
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
                low, high = self._mesh(base, batch, frame, tint=part.tint)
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
