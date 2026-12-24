"""Native Blitz 11.21 SC2 v47 / SCG in-place patcher and CollisionMeshes builder."""
from __future__ import annotations

from pathlib import Path
import struct

import numpy as np

from .bigworld import _orient_tris


def _identity_transform():
    return {
        f'tc.{space}{field}': (kind, struct.pack(f'<{len(value)}f', *value))
        for space in ('local', 'world')
        for field, kind, value in (
            ('Translation', 12, (0., 0., 0.)),
            ('Scale', 12, (1., 1., 1.)),
            ('Rotation', 13, (0., 0., 0., 1.)),
        )
    }


def _clip_track_face(face, plane):
    """Keep the nonnegative half of a polygon and interpolate its vertex attributes."""
    clipped = []
    distances = face[:, :3] @ plane[:3] + plane[3]
    for i, current in enumerate(face):
        previous_distance, current_distance = distances[i-1], distances[i]
        if (previous_distance < 0.) != (current_distance < 0.):
            previous = face[i-1]
            fraction = previous_distance / (previous_distance - current_distance)
            clipped.append(previous + fraction * (current - previous))
        if current_distance >= 0.:
            clipped.append(current)
    return np.asarray(clipped, dtype=face.dtype).reshape(-1, face.shape[1])


def _break_track_belt(vertices, triangles):
    """Unwrap the belt from the rear wheel and droop the two loose ends."""
    xyz = vertices[:, :3]
    lower, upper = xyz.min(axis=0), xyz.max(axis=0)
    width, length, height = upper - lower
    cutoff = lower[1] + .19 * length
    distance = xyz[:, 1] - cutoff
    sides = distance[triangles]
    keep = sides.min(axis=1) >= 0.
    crosses = (sides.min(axis=1) < 0.) & (sides.max(axis=1) > 0.)
    fragments = []
    for tri in triangles[crosses]:
        polygon = _clip_track_face(vertices[tri], np.array([0., 1., 0., -cutoff]))
        fragments.extend(polygon[[0, i, i+1]] for i in range(1, len(polygon)-1))
    added = np.asarray(fragments, dtype=vertices.dtype).reshape(-1, vertices.shape[1])
    indices = len(vertices) + np.arange(len(added)).reshape(-1, 3)
    loose = np.vstack((vertices, added))
    reach = np.clip(1. - (loose[:, 1] - cutoff) / (.21 * length), 0., 1.)
    bend = reach**2 * (3. - 2. * reach)
    top = np.clip((loose[:, 2] - lower[2]) / height, 0., 1.)
    outside = np.sign(lower[0] + upper[0])
    loose[:, 0] += outside * width * bend * (.27 + .65 * top)
    loose[:, 1] -= width * bend * (.18 + .70 * top)
    loose[:, 2] -= .68 * height * bend * top
    return loose, np.vstack((triangles[keep], indices))


def break_track_visuals(sc2: bytes, scg: bytes) -> tuple[bytes, bytes]:
    """Update damaged-track PolygonGroups in a prepared native model."""
    import zlib
    from ..dava_proving_scene import _Table, _TypedReader

    if sc2[:8] not in (b'SFV2\x29\0\0\0', b'SFV2\x2f\0\0\0', b'SFV2\x30\0\0\0') or scg[:8] != b'SCPG\x01\0\0\0':
        return sc2, scg
    if struct.unpack_from('<I', sc2, 20)[0] != 20:
        return sc2, scg
    top = _TypedReader(sc2[44:]).load()
    root = top['#hierarchy'][1][0][1]
    targets = {}
    sources = {}
    other_ids = set()
    for _, node in root['#hierarchy'][1]:
        name = node['name'][1]
        for key, component in node.get('components', (8, {}))[1].items():
            if key == 'count' or component[1]['comp.typename'][1] != 'RenderComponent':
                continue
            batches = component[1]['rc.renderObj'][1]['ro.batches'][1]
            for _, batch in batches.values():
                ident = struct.unpack('<Q', batch['rb.datasource'][1])[0]
                if name in ('chassis_track_crash_L', 'chassis_track_crash_R'):
                    targets[ident] = (name[-1], batch)
                elif name in ('chassis_track_L', 'chassis_track_R'):
                    sources[ident] = name[-1]
                else:
                    other_ids.add(ident)
    if not targets or not sources or targets.keys() & (sources.keys() | other_ids):
        return sc2, scg

    reader = _TypedReader(scg[16:])
    chunks = {}
    groups = {}
    for _ in range(struct.unpack_from('<I', scg, 8)[0]):
        start = reader.pos
        loaded = reader.load()
        group = {(key[1] if isinstance(key, tuple) else key): value for key, value in loaded.items()}
        ident = struct.unpack('<Q', group['#id'][1])[0]
        chunks[ident] = reader.data[start:reader.pos]
        if ident in targets or ident in sources:
            groups[ident] = group
    if reader.pos != len(reader.data):
        raise ValueError('Trailing tank geometry data')
    # The intact belt is the source even on clients that already received an
    # older damage model. Repeating the upgrade produces the same mesh.
    donor = {}
    for ident, side in sources.items():
        group = groups[ident]
        donor.setdefault((side, group['vertexFormat']), group)
    for ident, (side, batch) in targets.items():
        group = groups[ident]
        chunks[ident], bounds = _break_track_group(group, donor[side, group['vertexFormat']])
        batch['rb.aabbox'] = (19, bounds)
    updated = scg[:16] + b''.join(chunks.values())
    # Keep the original identifier signature. The descriptor also holds the
    # geometry CRC, which is checked by the client when it pairs SC2 and SCG.
    descriptor = struct.pack('<Q', zlib.crc32(updated))
    return sc2[:36] + descriptor + _Table().encode(top), updated


def _break_track_group(group, source):
    from ..dava_proving_scene import _archive1, _i

    vf = struct.unpack('<i', group['vertexFormat'][1])[0]
    if vf not in (0x3, 0x18b, 0x18f, 0x19b, 0x19f, 0x1fb, 0x1ff):
        raise ValueError('Unsupported damaged track vertex format')
    count = struct.unpack('<i', source['vertexCount'][1])[0]
    vertices = np.frombuffer(source['vertices'][1], dtype='<f4').reshape(count, -1)
    triangles = np.frombuffer(source['indices'][1], dtype='<u2').reshape(-1, 3)
    if vf & 4:
        if not np.all(vertices.view('<u4')[:, 6] == 0xffffffff):
            raise ValueError('Unexpected vertex colors in imported track')
        vertices = vertices.copy()
        vertices[:, 6] = 0.
    clipped, indices = _break_track_belt(vertices, triangles)
    if not len(indices) or len(clipped) > 65535:
        raise ValueError('Invalid damaged track index buffer after clipping')
    if vf & 4:
        clipped.view('<u4')[:, 6] = 0xffffffff
    group['vertices'] = (6, clipped.tobytes())
    group['indices'] = (6, indices.astype('<u2').tobytes())
    group['vertexCount'] = _i(len(clipped))
    group['indexCount'] = _i(indices.size)
    group['primitiveCount'] = _i(len(indices))
    submitted = clipped[indices, :3]
    bounds = struct.pack('<6f', *submitted.min(axis=(0, 1)), *submitted.max(axis=(0, 1)))
    return _archive1(group), bounds


def _build_sc2_scg(
    root_name: str,
    nodes_spec: list[dict],
    *,
    flat_root: bool = False,
    collision_mode: bool = False,
) -> tuple[bytes, bytes]:
    """Build a v48 DAVA SC2 + SCPG SCG pair from textured/collision mesh specs.

    Each item in ``nodes_spec`` has:
      - ``name``: DAVA entity name (e.g. 'hull', 'turret_01', 'gun_01', 'chassis_chassis_L')
      - ``positions``: (N, 3) float32 in DAVA Z-up space
      - ``normals``: (N, 3) float32 in DAVA Z-up space
      - ``uvs``: (N, 2) float32
      - ``indices``: (M, 3) uint16/uint32 (already wound for DAVA)
      - ``mat_name``: material name (e.g. 'armor_1' for collision, or 'ebr_hull_mat')
      - ``albedo_tex``: optional relative .tex path (e.g. 'images/F108_Panhard_EBR_105_hull.tex')
    """
    import zlib
    from ..dava_proving_scene import _Table, _archive1, _entity, _i, _q, _u

    materials = []
    groups = []
    children = []
    signature = 0

    for idx, spec in enumerate(nodes_spec):
        pos = np.asarray(spec['positions'], dtype='<f4')
        nrm = np.asarray(spec['normals'], dtype='<f4')
        uvs = np.asarray(spec['uvs'], dtype='<f4')
        tris = _orient_tris(pos, nrm, np.asarray(spec['indices'], dtype='<u2'))

        if collision_mode:
            tri_ids = spec.get('tri_armor_ids')
            if tri_ids is not None:
                # Deduplicate vertices per (position, normal, armor_id) so interior vertices
                # are shared while zone boundaries stay crisp in Blitz sniper armor highlight.
                t_flat = tris.reshape(-1)
                pos_u = pos[t_flat]
                nrm_u = nrm[t_flat]
                mat_u = np.repeat(np.asarray(tri_ids, dtype='<f4'), 3)
                key_arr = np.column_stack([
                    np.round(pos_u * 1000.0).astype(np.int32),
                    np.round(nrm_u * 100.0).astype(np.int32),
                    mat_u.astype(np.int32),
                ])
                _, uniq_idx, inv = np.unique(key_arr, axis=0, return_index=True, return_inverse=True)
                pos = pos_u[uniq_idx]
                nrm = nrm_u[uniq_idx]
                mat_ids = mat_u[uniq_idx]
                tris = inv.astype('<u2').reshape(-1, 3)
            else:
                mat_ids = np.full(len(pos), float(spec.get('armor_id', 1)), dtype='<f4')
            if len(pos) > 65535:
                raise ValueError(f"Node {spec['name']} exceeds u16 vertex limit ({len(pos)})")
            vstream = np.empty(
                len(pos),
                dtype=[('position', '<3f'), ('normal', '<3f'), ('aux', '<f4'), ('mat_id', '<f4')],
            )
            vstream['position'] = pos
            vstream['normal'] = nrm
            vstream['aux'] = 0.0
            vstream['mat_id'] = mat_ids
            vformat = 0x207
            tex_coord_count = 0
        else:
            if len(pos) > 65535:
                raise ValueError(f"Node {spec['name']} exceeds u16 vertex limit ({len(pos)})")
            # Match native Blitz tank vertex format 0x18b (56-byte stride):
            # position(12) + normal(12) + uv0(8) + tangent(12) + binormal(12).
            vstream = np.empty(
                len(pos),
                dtype=[
                    ('position', '<3f'),
                    ('normal', '<3f'),
                    ('uv', '<2f'),
                    ('tangent', '<3f'),
                    ('binormal', '<3f'),
                ],
            )
            vstream['position'] = pos
            vstream['normal'] = nrm
            vstream['uv'] = uvs
            vstream['tangent'] = (1.0, 0.0, 0.0)
            vstream['binormal'] = (0.0, 1.0, 0.0)
            vformat = 0x18b
            tex_coord_count = 1

        parent_mat_id = 2000000 + idx * 2
        mat_id = 1000000 + idx * 2
        pg_id = 1000001 + idx * 2
        pg = _archive1({
            '##name': (4, 'PolygonGroup'),
            '#id': (6, struct.pack('<Q', pg_id)),
            'cubeTextureCoordCount': _i(0),
            'indexCount': _i(tris.size),
            'indexFormat': _i(0),
            'indices': (6, tris.tobytes()),
            'packing': _i(0),
            'primitiveCount': _i(len(tris)),
            'rhi_primitiveType': _i(1),
            'textureCoordCount': _i(tex_coord_count),
            'vertexCount': _i(len(vstream)),
            'vertexFormat': _i(vformat),
            'vertices': (6, vstream.tobytes()),
        })
        groups.append(pg)
        signature ^= (((((pg_id << 26) + signature) << 6) + (signature >> 2)
                       + 0x9e3779b99e3779b9) ^ pg_id) & 0xffffffffffffffff

        albedo_tex = spec.get('albedo_tex')
        if not collision_mode:
            tex = albedo_tex or 'images/F108_Panhard_EBR_105_hull.tex'
            cfg0 = {
                'configName': (4, 'Default'),
                'fxName': (4, '~res:/Materials/StandardAllQualities.material'),
                'properties': (8, {
                    'alphatestThreshold': (6, b'\x00\x01\x00\x00\x00\x9a\x99\x99>'),
                    'baseColorFactor': (6, b'\x03\x01\x00\x00\x00\x00\x00\x80?\x00\x00\x80?\x00\x00\x80?\x00\x00\x80?'),
                    'decalTileCoordScale': (6, b'\x01\x01\x00\x00\x00\x00\x00\xa0@\x00\x00\xa0@'),
                    'inGlossiness': (6, b'\x00\x01\x00\x00\x00\x00\x00\x00?'),
                    'inSpecularity': (6, b'\x00\x01\x00\x00\x00\x00\x00\x00?'),
                    'metalFresnelReflectance': (6, b'\x02\x01\x00\x00\x00q=\n?\x00\x00\x00?\x00\x00\x00?'),
                    'metallicRoughnessFactor': (6, b'\x01\x01\x00\x00\x00\x00\x00\x80?\x00\x00\x80?'),
                    'normalScale': (6, b'\x00\x01\x00\x00\x00\x00\x00\x80?'),
                }),
                'textures': (8, {
                    'albedo': (4, tex),
                    'baseColorMap': (4, tex),
                    'baseNormalMap': (4, 'images_pbr/Bat_Chatillon25t_NM.tex'),
                    'baseRMMap': (4, 'images_pbr/Bat_Chatillon25t_RM.tex'),
                    'decalmask': (4, 'CamouflageMasks/Bat_Chatillon25t_CM.tex'),
                    'maskMap': (4, 'images_pbr/Bat_Chatillon25t_MASK.tex'),
                    'miscMap': (4, 'images_pbr/Bat_Chatillon25t_MISC.tex'),
                    'normalmap': (4, 'images/Bat_Chatillon25t_NM.tex'),
                }),
                'textureSampleStates': (8, {
                    'albedo': _u(2103616),
                    'baseColorMap': _u(2103616),
                    'baseNormalMap': _u(2103616),
                    'baseRMMap': _u(2103616),
                    'decalmask': _u(2103616),
                    'maskMap': _u(2103616),
                    'miscMap': _u(2103616),
                    'normalmap': _u(2103616),
                }),
            }
            parent_fields = {
                '##name': (4, 'NMaterial'),
                '#id': (6, struct.pack('<Q', parent_mat_id)),
                'materialName': (4, spec['mat_name']),
                'qualityGroup': (4, 'Tank'),
                'configCount': _u(1),
                'configArchive_0': (8, cfg0),
            }
            inst_fields = {
                '##name': (4, 'NMaterial'),
                '#id': (6, struct.pack('<Q', mat_id)),
                'materialName': (4, f'Instance-{idx}'),
                'parentMaterialKey': _q(parent_mat_id),
                'qualityGroup': (4, 'Tank'),
            }
            materials.append((8, parent_fields))
            materials.append((8, inst_fields))
        else:
            mat_fields = {
                '##name': (4, 'NMaterial'),
                '#id': (6, struct.pack('<Q', mat_id)),
                'fxName': (4, '~res:/Materials/VertexColor.material'),
                'materialName': (4, spec['mat_name']),
                'flags': (8, {}),
                'properties': (8, {}),
                'textures': (8, {}),
            }
            materials.append((8, mat_fields))

        bmin = pos.min(axis=0)
        bmax = pos.max(axis=0)
        batch = (8, {
            '##name': (4, 'RenderBatch'),
            'rb.classname': (4, 'RenderBatch'),
            'rb.sortingKey': _u(248),
            'rb.datasource': _q(pg_id),
            'rb.nmatname': _q(mat_id),
            'rb.aabbox': (19, struct.pack('<6f', *bmin, *bmax)),
        })
        is_hp = spec['name'].startswith('HP_')
        use_lod = (not collision_mode) and (not is_hp)
        ro = {
            '##name': (4, 'Mesh'),
            'rb0.lodIndex': _i(0 if use_lod else -1),
            'rb0.switchIndex': _i(-1),
            'ro.batchCount': _u(1),
            'ro.batches': (8, {'0000': batch}),
            'ro.debugflags': _u(0),
            'ro.flags': _u(1),
            'ro.notShadowOnly': (1, b'\x01'),
            'ro.sOclCull': (1, b'\x01' if use_lod else b'\x00'),
            'ro.sOclIndex': _u(65535),
        }
        ent_comps = [
            ('TransformComponent', _identity_transform()),
            ('RenderComponent', {'rc.renderObj': (8, ro)}),
        ]
        if use_lod:
            ent_comps.insert(0, (
                'LodComponent',
                {
                    'lc.loddist': (8, {
                        'distance0': (3, struct.pack('<f', 24.0)),
                        'distance1': (3, struct.pack('<f', 42.0)),
                        'distance2': (3, struct.pack('<f', 900.0)),
                        'distance3': (3, struct.pack('<f', 1000.0)),
                    }),
                },
            ))
        ent = _entity(spec['name'], idx + 2, ent_comps)
        ent[1]['flags'] = _u(2)
        ent[1]['visibility'] = _q(0)
        children.append(ent)

    if flat_root:
        hierarchy = children
    else:
        root_ent = _entity(root_name, 1, [('TransformComponent', _identity_transform())])
        root_ent[1]['flags'] = _u(2)
        root_ent[1]['visibility'] = _q(0)
        root_ent[1]['#hierarchy'] = (27, children)
        hierarchy = [root_ent]

    geometry = b'SCPG' + struct.pack('<3I', 1, len(groups), len(groups)) + b''.join(groups)
    top = {
        '#dataNodes': (27, materials),
        '#hierarchy': (27, hierarchy),
        '#sceneComponentSets': (8, {'Default': (27, [])}),
        '#sceneComponents': (8, {'count': _u(0)}),
    }
    descriptor = struct.pack('<IQQ', 1, signature, zlib.crc32(geometry))
    header = b'SFV2' + struct.pack('<II', 48, 1) + b'KA\x01\0\0\0\0\0'
    sc2 = header + struct.pack('<I', len(descriptor)) + descriptor + _Table().encode(top)
    return sc2, geometry


def _ortho_tb(nrm: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute orthonormal tangent/binormal basis from vertex normals."""
    up = np.where(np.abs(nrm[:, 2:3]) < 0.9, np.array([[0.0, 0.0, 1.0]], dtype='<f4'), np.array([[1.0, 0.0, 0.0]], dtype='<f4'))
    t = np.cross(up, nrm)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-6)
    b = np.cross(nrm, t)
    return t.astype('<f4'), b.astype('<f4')


def _pack_dava_vertices(
    pos: np.ndarray,
    nrm: np.ndarray,
    uvs: np.ndarray,
    vformat: int,
    tan: np.ndarray | None = None,
    binorm: np.ndarray | None = None,
) -> tuple[bytes, int]:
    """Pack (pos, nrm, uvs) into the exact DAVA PolygonGroup vertexFormat requested."""
    n = len(pos)
    uv_flipped = np.empty_like(uvs)
    uv_flipped[:, 0] = uvs[:, 0]
    uv_flipped[:, 1] = uvs[:, 1]  # BigWorld and DAVA both use top-left (DirectX) UV origin
    if vformat == 0x3:
        v = np.empty(n, dtype=[('position', '<3f'), ('normal', '<3f')])
        v['position'], v['normal'] = pos, nrm
        return v.tobytes(), 0
    if tan is None or binorm is None:
        tan, binorm = _ortho_tb(nrm)
    else:
        tan = np.asarray(tan, dtype='<f4')
        binorm = np.asarray(binorm, dtype='<f4')
    if vformat == 0x18b:
        v = np.empty(n, dtype=[
            ('position', '<3f'), ('normal', '<3f'), ('uv', '<2f'),
            ('tangent', '<3f'), ('binormal', '<3f'),
        ])
        v['position'], v['normal'], v['uv'] = pos, nrm, uv_flipped
        v['tangent'], v['binormal'] = tan, binorm
        return v.tobytes(), 1
    if vformat == 0x18f:
        v = np.empty(n, dtype=[
            ('position', '<3f'), ('normal', '<3f'), ('color', '4u1'), ('uv', '<2f'),
            ('tangent', '<3f'), ('binormal', '<3f'),
        ])
        v['position'], v['normal'], v['uv'] = pos, nrm, uv_flipped
        v['color'] = (255, 255, 255, 255)
        v['tangent'], v['binormal'] = tan, binorm
        return v.tobytes(), 1
    if vformat == 0x19b:
        v = np.empty(n, dtype=[
            ('position', '<3f'), ('normal', '<3f'),
            ('uv0', '<2f'), ('uv1', '<2f'),
            ('tangent', '<3f'), ('binormal', '<3f'),
        ])
        v['position'], v['normal'] = pos, nrm
        v['uv0'] = v['uv1'] = uv_flipped
        v['tangent'], v['binormal'] = tan, binorm
        return v.tobytes(), 2
    if vformat == 0x19f:
        v = np.empty(n, dtype=[
            ('position', '<3f'), ('normal', '<3f'), ('color', '4u1'),
            ('uv0', '<2f'), ('uv1', '<2f'),
            ('tangent', '<3f'), ('binormal', '<3f'),
        ])
        v['position'], v['normal'] = pos, nrm
        v['color'] = (255, 255, 255, 255)
        v['uv0'] = v['uv1'] = uv_flipped
        v['tangent'], v['binormal'] = tan, binorm
        return v.tobytes(), 2
    if vformat == 0x1fb:
        v = np.empty(n, dtype=[
            ('position', '<3f'), ('normal', '<3f'),
            ('uv0', '<2f'), ('uv1', '<2f'), ('uv2', '<2f'), ('uv3', '<2f'),
            ('tangent', '<3f'), ('binormal', '<3f'),
        ])
        v['position'], v['normal'] = pos, nrm
        v['uv0'] = v['uv1'] = v['uv2'] = v['uv3'] = uv_flipped
        v['tangent'], v['binormal'] = tan, binorm
        return v.tobytes(), 4
    if vformat == 0x1ff:
        v = np.empty(n, dtype=[
            ('position', '<3f'), ('normal', '<3f'), ('color', '4u1'),
            ('uv0', '<2f'), ('uv1', '<2f'), ('uv2', '<2f'), ('uv3', '<2f'),
            ('tangent', '<3f'), ('binormal', '<3f'),
        ])
        v['position'], v['normal'] = pos, nrm
        v['color'] = (255, 255, 255, 255)
        v['uv0'] = v['uv1'] = v['uv2'] = v['uv3'] = uv_flipped
        v['tangent'], v['binormal'] = tan, binorm
        return v.tobytes(), 4
    raise ValueError(f'Unsupported native template vertexFormat: {hex(vformat)}')


def select_donor_sc2(
    client_dir: Path,
    nation_dir: str,
    *,
    turrets: tuple[str, ...] = ('turret_01',),
    guns: tuple[str, ...] = ('gun_05',),
    min_wheel_pairs: int = 4,
    prefer_names: tuple[str, ...] = ('Bat_Chatillon25t', 'AMX_M4_45', 'Centurion_Mk3', 'Centurion', 'Comet'),
    require_pbr: bool = True,
    require_gun_mask: bool = False,
) -> tuple[Path, Path]:
    """Automatically select a native Blitz PBR SC2 v47 donor template matching required nodes."""
    import re
    from .. import dvpl

    tanks_root = Path(client_dir) / 'Data/3d/Tanks'
    search_dirs: list[Path] = []
    primary = tanks_root / nation_dir
    if primary.is_dir():
        search_dirs.append(primary)
    for d in sorted(tanks_root.iterdir()):
        if d.is_dir() and d != primary and d.name not in ('CollisionMeshes', 'Parameters', 'Common'):
            search_dirs.append(d)

    req_tokens = [t.encode('ascii') for t in turrets] + [g.encode('ascii') for g in guns]
    if require_gun_mask:
        req_tokens += [f'{g}_mask'.encode('ascii') for g in guns]
    req_tokens += [f'HP_gunFire_{g.split("_")[-1]}'.encode('ascii') for g in guns]
    req_tokens += [b'hull', b'chassis_track_L', b'chassis_track_R', b'chassis_chassis_L', b'chassis_chassis_R']
    if require_pbr:
        req_tokens.append(b'baseColorMap')

    def _matches(sc2_path: Path) -> bool:
        scg_path = sc2_path.with_name(sc2_path.name.replace('.sc2.dvpl', '.scg.dvpl'))
        if not scg_path.exists():
            return False
        raw = dvpl.read(sc2_path)
        if b'ebr_mtr_' in raw or b'ebr_track_mtr_' in raw:
            return False
        if not all(tok in raw for tok in req_tokens):
            return False
        if min_wheel_pairs > 0:
            wl = len(set(re.findall(rb'chassis_wheel_L_\d+', raw)))
            wr = len(set(re.findall(rb'chassis_wheel_R_\d+', raw)))
            if min(wl, wr) < min_wheel_pairs:
                return False
        return True

    # Try preferred native templates in primary nation first (fast path)
    for name in prefer_names:
        cand = primary / f'{name}.sc2.dvpl'
        if cand.exists() and _matches(cand):
            return cand, cand.with_name(f'{name}.scg.dvpl')

    for sdir in search_dirs:
        for cand in sorted(sdir.glob('*.sc2.dvpl')):
            stem = cand.name[:-len('.sc2.dvpl')]
            if '_crash' in stem or stem.startswith(('F10', 'F11', 'AT_', 'Tortoise', 'Alecto', 'SU-', 'ISU-', 'Object_704', 'Object_268', 'AMX50_Foch', 'Foch')):
                continue
            if _matches(cand):
                return cand, cand.with_name(f'{stem}.scg.dvpl')

    raise FileNotFoundError(
        f'No native SC2 donor found for turrets={turrets}, guns={guns}, wheels>={min_wheel_pairs}'
    )


def _build_tank_sc2_from_template(
    template_sc2_path: Path,
    template_scg_path: Path,
    root_name: str,
    nodes_spec: list[dict],
    *,
    muzzle_dava: tuple[float, float, float] | None = None,
    muzzle_dava_map: dict[str, tuple[float, float, float]] | None = None,
) -> tuple[bytes, bytes]:
    """Surgically patch a native Blitz tank SC2/SCG in-place with custom meshes and textures.

    Preserves the exact native SC2 v47 header, #dataNodes, ShadowVolume batches,
    original PolygonGroup IDs, and original vertexFormats (0x3 / 0x18b / 0x1fb / 0x1ff).
    Optional node['lod_meshes'] maps LOD indices to geometry dictionaries.
    A missing visual level inherits the donor mesh's vertex format and material.
    """
    import copy
    import zlib
    from .. import dvpl
    from ..dava_proving_scene import _Table, _TypedReader, _archive1, _i, _q, _u
    from ..dava_scene import Archive

    sc_raw = dvpl.read(template_sc2_path)
    header = sc_raw[:20]
    desc_len = struct.unpack_from('<I', sc_raw, 20)[0]
    top = _TypedReader(sc_raw[24 + desc_len:]).load()

    # Read all native PolygonGroups in original order, recording (pg_id, vformat, raw_chunk)
    scg_raw = dvpl.read(template_scg_path)
    pg_count = struct.unpack_from('<I', scg_raw, 8)[0]
    reader = Archive(scg_raw[16:])
    pg_order: list[int] = []
    pg_chunks: dict[int, bytes] = {}
    pg_vformats: dict[int, int] = {}
    for _ in range(pg_count):
        start = reader.pos
        g = reader.load()
        end = reader.pos
        pg_id = struct.unpack('<Q', g['#id'])[0]
        pg_order.append(pg_id)
        pg_chunks[pg_id] = scg_raw[16 + start:16 + end]
        pg_vformats[pg_id] = int(g['vertexFormat'])

    by_name = {s['name']: s for s in nodes_spec if not s['name'].startswith('HP_')}
    root_ent = top['#hierarchy'][1][0][1]
    root_ent['name'] = (4, root_name)

    # Index native #dataNodes by uint64 #id
    data_nodes_by_id: dict[int, dict] = {}
    max_mat_id = 0
    for _, dn in top['#dataNodes'][1]:
        raw_id = dn.get('#id')
        if raw_id and raw_id[0] == 6 and len(raw_id[1]) == 8:
            mid = struct.unpack('<Q', raw_id[1])[0]
            data_nodes_by_id[mid] = dn
            max_mat_id = max(max_mat_id, mid)

    # Create one cloned parent NMaterial per unique albedo_tex (based on native tank/track parent).
    # NMaterial (#dataNodes) and PolygonGroup (.scg) share one SceneFileV2 uint64 ID namespace in DAVA;
    # colliding with a PolygonGroup ID makes Instance->parent resolve to a PolygonGroup* and crash
    # NMaterial::GetEffectiveFXName() on preview.
    next_mat_id = max(max_mat_id, max(pg_order, default=0)) + 10
    tex_to_parent: dict[tuple[int, str, str, bool], int] = {}
    extra_data_nodes = []
    # Several LODs may reference one material instance. Its parent changes
    # on the first write, so later batches need the original template ID.
    template_parents: dict[int, int] = {}

    def _get_parent_for_tex(orig_parent_id: int, tex: str, part_key: str, *, scroll_track: bool = True) -> int:
        nonlocal next_mat_id
        key = (orig_parent_id, tex, part_key, scroll_track)
        if key in tex_to_parent:
            return tex_to_parent[key]
        pid = next_mat_id
        next_mat_id += 1
        pm = copy.deepcopy(data_nodes_by_id[orig_parent_id])
        pm['#id'] = (6, struct.pack('<Q', pid))
        orig_mname = str(pm.get('materialName', (4, ''))[1])
        is_track_mat = ('track' in orig_mname.lower()) or part_key.endswith('_track')
        pm['materialName'] = (4, f'ebr_track_mtr_{pid}' if is_track_mat else f'ebr_mtr_{pid}')
        if is_track_mat and part_key != 'invisible':
            # Ensure track UV-scroll shader flag is present so Blitz animates treads on movement.
            targets = [pm] + [
                cv[1] for ck, cv in pm.items()
                if ck.startswith('configArchive_') and cv[0] == 8
            ]
            for tgt in targets:
                if 'flags' in tgt and tgt['flags'][0] == 8:
                    tgt['flags'][1]['TEXTURE0_SHIFT_ENABLED'] = _i(int(scroll_track))
                elif scroll_track and 'textures' in tgt:
                    tgt['flags'] = (8, {'TEXTURE0_SHIFT_ENABLED': (2, b'\x01\x00\x00\x00')})
        if part_key == 'invisible':
            albedo_val = 'images_pbr/F108_EBR_invisible.tex'
            bc_val = 'images_pbr/F108_EBR_invisible.tex'
            nm_tex = f'images_pbr/{root_name}_chassis_NM.tex'
            rm_tex = f'images_pbr/{root_name}_chassis_RM.tex'
            misc_tex = f'images_pbr/{root_name}_chassis_MISC.tex'
        else:
            pbr_stem = part_key if part_key.startswith(root_name + '_') else f'{root_name}_{part_key}'
            albedo_val = tex
            bc_val = f'images_pbr/{pbr_stem}_BC.tex'
            nm_tex = f'images_pbr/{pbr_stem}_NM.tex'
            rm_tex = f'images_pbr/{pbr_stem}_RM.tex'
            misc_tex = f'images_pbr/{pbr_stem}_MISC.tex'
        cm_tex = f'CamouflageMasks/{root_name}_CM.tex'
        tex_dicts = []
        if 'textures' in pm and pm['textures'][0] == 8:
            tex_dicts.append(pm['textures'][1])
        for ck, cv in pm.items():
            if ck.startswith('configArchive_') and cv[0] == 8:
                td = cv[1].get('textures')
                if td and td[0] == 8:
                    tex_dicts.append(td[1])
        for tex_dict in tex_dicts:
            if 'albedo' in tex_dict:
                tex_dict['albedo'] = (4, albedo_val)
            if 'baseColorMap' in tex_dict:
                tex_dict['baseColorMap'] = (4, bc_val)
            if 'baseNormalMap' in tex_dict:
                tex_dict['baseNormalMap'] = (4, nm_tex)
            if 'normalmap' in tex_dict:
                tex_dict['normalmap'] = (4, nm_tex)
            if 'baseRMMap' in tex_dict:
                tex_dict['baseRMMap'] = (4, rm_tex)
            if 'maskMap' in tex_dict:
                tex_dict['maskMap'] = (
                    4,
                    'images_pbr/F108_EBR_flat_MASK.tex'
                    if part_key == 'invisible'
                    else f'images_pbr/{pbr_stem}_MASK.tex',
                )
            if 'decalmask' in tex_dict:
                tex_dict['decalmask'] = (4, cm_tex)
            if 'miscMap' in tex_dict:
                tex_dict['miscMap'] = (4, misc_tex)
        extra_data_nodes.append((8, pm))
        tex_to_parent[key] = pid
        return pid

    muzzles = dict(muzzle_dava_map or {})
    if muzzle_dava is not None and 'HP_gunFire_05' not in muzzles:
        muzzles['HP_gunFire_05'] = muzzle_dava

    # Keep all HP_* nodes and our tank geometry nodes; drop BatChat wheels/masks/spare gun
    new_children = []
    for item in root_ent['#hierarchy'][1]:
        ch = item[1]
        cname = ch['name'][1]
        if cname.startswith('HP_'):
            if cname in muzzles:
                # Translate native BatChat HP_gunFire triangle to the imported gun's muzzle tip,
                # preserving its exact YZ-plane vertex layout and (1, 0, 0) normal basis so
                # muzzle flash FX fire straight along the barrel instead of sideways.
                comps = {v[1]['comp.typename'][1]: v[1] for k, v in ch['components'][1].items() if k != 'count'}
                ro = comps['RenderComponent']['rc.renderObj'][1]
                mx, my, mz = muzzles[cname]
                for bk, bv in ro['ro.batches'][1].items():
                    b = bv[1]
                    pg_id = struct.unpack('<Q', b['rb.datasource'][1])[0]
                    vf = pg_vformats[pg_id]
                    orig_pg = Archive(pg_chunks[pg_id]).load()
                    orig_vc = int(orig_pg['vertexCount'])
                    orig_raw = orig_pg['vertices']
                    orig_stride = len(orig_raw) // orig_vc
                    orig_arr = np.frombuffer(orig_raw, dtype=np.uint8).reshape(orig_vc, orig_stride)
                    orig_pos = orig_arr[:, :12].copy().view('<f4')
                    orig_nrm = orig_arr[:, 12:24].copy().view('<f4')
                    orig_uvs = orig_arr[:, 24:32].copy().view('<f4') if orig_stride >= 32 else np.array([[0.0, 0.0], [1.0, 0.0], [0.5, 1.0]], dtype='<f4')
                    orig_center = orig_pos.mean(axis=0)
                    delta = np.array([mx - orig_center[0], my - orig_center[1], mz - orig_center[2]], dtype='<f4')
                    mpos = (orig_pos + delta).astype('<f4')
                    mtris = np.frombuffer(orig_pg['indices'], dtype='<u2').reshape(-1, 3).copy()
                    mbbox = struct.pack('<6f', *mpos.min(axis=0), *mpos.max(axis=0))
                    vbytes, uv_cnt = _pack_dava_vertices(mpos, orig_nrm, orig_uvs, vf)
                    pg_chunks[pg_id] = _archive1({
                        '##name': (4, 'PolygonGroup'),
                        '#id': (6, struct.pack('<Q', pg_id)),
                        'cubeTextureCoordCount': _i(0),
                        'indexCount': _i(int(mtris.size)),
                        'indexFormat': _i(0),
                        'indices': (6, mtris.tobytes()),
                        'packing': _i(0),
                        'primitiveCount': _i(len(mtris)),
                        'rhi_primitiveType': _i(1),
                        'textureCoordCount': _i(uv_cnt),
                        'vertexCount': _i(len(mpos)),
                        'vertexFormat': _i(vf),
                        'vertices': (6, vbytes),
                    })
                    b['rb.aabbox'] = (19, mbbox)
            new_children.append(item)
            continue
        if cname not in by_name:
            continue
        spec = by_name[cname]
        tex = spec.get('albedo_tex') or 'images/F108_Panhard_EBR_105_hull.tex'
        part_key = spec.get('part_key') or 'hull'

        # Drop BatChat skin sub-hierarchy (hull_hide_elements_switch)
        ch.pop('#hierarchy', None)
        comps = {v[1]['comp.typename'][1]: v[1] for k, v in ch['components'][1].items() if k != 'count'}
        ro = comps['RenderComponent']['rc.renderObj'][1]
        if spec.get('hidden'):
            ro['ro.flags'] = _u(0)
        orig_batches = list(ro['ro.batches'][1].items())
        orig_parent_ids: dict[str, int] = {}
        lod_meshes = spec.get('lod_meshes', {})
        missing_lods = set(lod_meshes)
        prepared = {}
        for bk, bv in orig_batches:
            b = bv[1]
            level = struct.unpack('<i', ro.get(f'rb{int(bk)}.lodIndex', _i(-1))[1])[0] if lod_meshes else None
            mesh = lod_meshes.get(level, spec)
            key = level if level in lod_meshes else None
            if key not in prepared:
                pos = np.asarray(mesh['positions'], dtype='<f4')
                nrm = np.asarray(mesh['normals'], dtype='<f4')
                uvs = np.asarray(mesh['uvs'], dtype='<f4')
                if len(pos) > 65535:
                    raise ValueError(f"Node {cname} exceeds u16 vertex limit ({len(pos)})")
                tris = _orient_tris(pos, nrm, np.asarray(mesh['indices'], dtype='<u2'))
                bbox_bytes = struct.pack('<6f', *pos.min(axis=0), *pos.max(axis=0))
                prepared[key] = pos, nrm, uvs, tris, bbox_bytes
            pos, nrm, uvs, tris, bbox_bytes = prepared[key]
            pg_id = struct.unpack('<Q', b['rb.datasource'][1])[0]
            vf = pg_vformats[pg_id]
            vbytes, uv_cnt = _pack_dava_vertices(
                pos, nrm, uvs, vf, mesh.get('tangents'), mesh.get('binormals'),
            )
            pg_chunks[pg_id] = _archive1({
                '##name': (4, 'PolygonGroup'),
                '#id': (6, struct.pack('<Q', pg_id)),
                'cubeTextureCoordCount': _i(0),
                'indexCount': _i(tris.size),
                'indexFormat': _i(0),
                'indices': (6, tris.tobytes()),
                'packing': _i(0),
                'primitiveCount': _i(len(tris)),
                'rhi_primitiveType': _i(1),
                'textureCoordCount': _i(uv_cnt),
                'vertexCount': _i(len(pos)),
                'vertexFormat': _i(vf),
                'vertices': (6, vbytes),
            })
            b['rb.aabbox'] = (19, bbox_bytes)
            # Re-point non-shadow material instance to our EBR texture parent
            if vf != 0x3:
                missing_lods.discard(level)
                inst_id = struct.unpack('<Q', b['rb.nmatname'][1])[0]
                inst = data_nodes_by_id.get(inst_id)
                if inst and 'parentMaterialKey' in inst:
                    if inst_id not in template_parents:
                        template_parents[inst_id] = struct.unpack('<Q', inst['parentMaterialKey'][1])[0]
                    orig_pid = template_parents[inst_id]
                    orig_parent_ids[bk] = orig_pid
                    new_pid = _get_parent_for_tex(orig_pid, tex, part_key)
                    inst['parentMaterialKey'] = _q(new_pid)
        # Some donors (M103 rollers) supply only the closest render batch.
        # Append exactly one visible batch per absent level on this same node.
        extra_batches = list(spec.get('extra_batches', ()))
        for level in sorted(missing_lods):
            extra_batches.append(dict(lod_meshes[level], force_lod_index=level, reuse_material=True))
        for eb in extra_batches:
            eb_pos = np.asarray(eb['positions'], dtype='<f4')
            if len(eb_pos) > 65535:
                raise ValueError(f"Node {cname} exceeds u16 vertex limit ({len(eb_pos)})")
            eb_nrm = np.asarray(eb['normals'], dtype='<f4')
            eb_uvs = np.asarray(eb['uvs'], dtype='<f4')
            eb_tris = _orient_tris(eb_pos, eb_nrm, np.asarray(eb['indices'], dtype='<u2'))
            eb_bbox = struct.pack('<6f', *eb_pos.min(axis=0), *eb_pos.max(axis=0))
            eb_tex = eb.get('albedo_tex') or tex
            eb_part_key = eb.get('part_key') or part_key
            force_lod = eb.get('force_lod_index')
            for bk, bv in orig_batches:
                orig_idx = int(bk)
                if force_lod is None and 'lod_index' in eb and ro.get(f'rb{orig_idx}.lodIndex') != _i(eb['lod_index']):
                    continue
                b = bv[1]
                orig_pg_id = struct.unpack('<Q', b['rb.datasource'][1])[0]
                vf = pg_vformats[orig_pg_id]
                if vf == 0x3:
                    continue
                new_pg_id = next_mat_id
                next_mat_id += 1
                vbytes, uv_cnt = _pack_dava_vertices(
                    eb_pos, eb_nrm, eb_uvs, vf, eb.get('tangents'), eb.get('binormals'),
                )
                pg_order.append(new_pg_id)
                pg_vformats[new_pg_id] = vf
                pg_chunks[new_pg_id] = _archive1({
                    '##name': (4, 'PolygonGroup'),
                    '#id': (6, struct.pack('<Q', new_pg_id)),
                    'cubeTextureCoordCount': _i(0),
                    'indexCount': _i(eb_tris.size),
                    'indexFormat': _i(0),
                    'indices': (6, eb_tris.tobytes()),
                    'packing': _i(0),
                    'primitiveCount': _i(len(eb_tris)),
                    'rhi_primitiveType': _i(1),
                    'textureCoordCount': _i(uv_cnt),
                    'vertexCount': _i(len(eb_pos)),
                    'vertexFormat': _i(vf),
                    'vertices': (6, vbytes),
                })
                new_b = copy.deepcopy(b)
                new_b['rb.datasource'] = _q(new_pg_id)
                new_b['rb.aabbox'] = (19, eb_bbox)
                inst_id = struct.unpack('<Q', b['rb.nmatname'][1])[0]
                inst = data_nodes_by_id.get(inst_id)
                if inst and bk in orig_parent_ids and not eb.get('reuse_material'):
                    orig_pid = orig_parent_ids[bk]
                    new_inst_id = next_mat_id
                    next_mat_id += 1
                    new_inst = copy.deepcopy(inst)
                    new_inst['#id'] = (6, struct.pack('<Q', new_inst_id))
                    new_inst['materialName'] = (4, f'ebr_inst_{new_inst_id}')
                    new_inst['parentMaterialKey'] = _q(_get_parent_for_tex(
                        orig_pid, eb_tex, eb_part_key, scroll_track=eb.get('scroll_track', True),
                    ))
                    extra_data_nodes.append((8, new_inst))
                    data_nodes_by_id[new_inst_id] = new_inst
                    new_b['rb.nmatname'] = _q(new_inst_id)
                new_idx = len(ro['ro.batches'][1])
                ro['ro.batches'][1][f'{new_idx:04d}'] = (8, new_b)
                if force_lod is not None:
                    ro[f'rb{new_idx}.lodIndex'] = _i(force_lod)
                    ro[f'rb{new_idx}.switchIndex'] = _i(-1)
                    break
                if f'rb{orig_idx}.lodIndex' in ro:
                    ro[f'rb{new_idx}.lodIndex'] = ro[f'rb{orig_idx}.lodIndex']
                if f'rb{orig_idx}.switchIndex' in ro:
                    ro[f'rb{new_idx}.switchIndex'] = ro[f'rb{orig_idx}.switchIndex']
            if 'ro.batchCount' in ro:
                ro['ro.batchCount'] = (ro['ro.batchCount'][0], struct.pack('<I', len(ro['ro.batches'][1])))
        new_children.append(item)

    root_ent['#hierarchy'] = (27, new_children)
    top['#dataNodes'] = (27, list(top['#dataNodes'][1]) + extra_data_nodes)
    top['#sceneComponents'] = (8, {'count': _u(0)})

    # Rebuild SCPG preserving exact original PG order and signature
    signature = 0
    ordered_chunks = []
    for pg_id in pg_order:
        ordered_chunks.append(pg_chunks[pg_id])
        signature ^= (((((pg_id << 26) + signature) << 6) + (signature >> 2)
                       + 0x9e3779b99e3779b9) ^ pg_id) & 0xffffffffffffffff

    geometry = b'SCPG' + struct.pack('<3I', 1, len(ordered_chunks), len(ordered_chunks)) + b''.join(ordered_chunks)
    descriptor = struct.pack('<IQQ', 1, signature, zlib.crc32(geometry))
    sc2 = header + struct.pack('<I', len(descriptor)) + descriptor + _Table().encode(top)
    return sc2, geometry

