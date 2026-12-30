"""Zero-dependency .glb (glTF 2.0) and .obj 3D mesh importer for the Workshop."""
from __future__ import annotations

import base64
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import io
import json
import math
from pathlib import Path
import re
import struct
import threading

import numpy as np
from PIL import Image

from .. import dvpl
from ..wot_pc.textures import _make_bgra_dds
from .geometry import tangent_space

MAX_IMPORT_BYTES = 16 << 20
MAX_VERTICES = 65535
MAX_TRIANGLES = 60000
CUSTOM_PREFIX = 'custom/'
CUSTOM_ID = re.compile(r'custom/[0-9a-f]{12,32}')

_GLTF_COMP = {
    5120: ('<i1', 1), 5121: ('<u1', 1),
    5122: ('<i2', 2), 5123: ('<u2', 2),
    5125: ('<u4', 4), 5126: ('<f4', 4),
}
_GLTF_COUNT = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


@dataclass(frozen=True)
class CustomMesh:
    mesh_id: str
    name: str
    positions: np.ndarray  # (N, 3) float32, GL space (Y up, nose -Z)
    normals: np.ndarray    # (N, 3) float32
    uvs: np.ndarray        # (N, 2) float32
    indices: np.ndarray    # (M, 3) uint32
    albedo: np.ndarray     # (H, W, 4) uint8 RGBA

    @property
    def key(self) -> str:
        return CUSTOM_PREFIX + self.mesh_id


def is_custom(tank_id: str) -> bool:
    return isinstance(tank_id, str) and tank_id.startswith(CUSTOM_PREFIX)


def _compute_normals(pos: np.ndarray, tris: np.ndarray) -> np.ndarray:
    v0 = pos[tris[:, 0]]
    v1 = pos[tris[:, 1]]
    v2 = pos[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    acc = np.zeros_like(pos, dtype=np.float64)
    np.add.at(acc, tris[:, 0], fn)
    np.add.at(acc, tris[:, 1], fn)
    np.add.at(acc, tris[:, 2], fn)
    lens = np.linalg.norm(acc, axis=1, keepdims=True)
    good = lens[:, 0] > 1e-8
    out = np.zeros_like(pos, dtype=np.float32)
    out[good] = (acc[good] / lens[good]).astype(np.float32)
    out[~good] = (0.0, 1.0, 0.0)
    return out


def _solid_rgba(r: int, g: int, b: int, a: int = 255, size: int = 16) -> np.ndarray:
    arr = np.empty((size, size, 4), dtype=np.uint8)
    arr[:, :] = (r, g, b, a)
    return arr


def _decode_image_rgba(data: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(data)) as img:
        im = img.convert('RGBA')
        if max(im.size) > 1024:
            im.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        # Ensure power-of-two friendly dimensions for DAVA mip chains if needed, keep <= 1024
        return np.asarray(im, dtype=np.uint8)


def _parse_obj(raw: bytes) -> tuple[np.ndarray, np.ndarray | None, np.ndarray, np.ndarray, np.ndarray]:
    text = raw.decode('utf-8', errors='replace')
    vs, vts, vns = [], [], []
    vert_map: dict[tuple[int, int, int], int] = {}
    out_p, out_t, out_n = [], [], []
    tris = []
    has_vn = False
    for line in text.splitlines():
        s = line.strip()
        if not s or s[0] == '#':
            continue
        parts = s.split()
        tag = parts[0]
        if tag == 'v' and len(parts) >= 4:
            try:
                vs.append((float(parts[1]), float(parts[2]), float(parts[3])))
            except ValueError as err:
                raise ValueError('OBJ contains invalid vertex coordinates') from err
        elif tag == 'vt' and len(parts) >= 3:
            try:
                vts.append((float(parts[1]), 1.0 - float(parts[2])))
            except ValueError as err:
                raise ValueError('OBJ contains invalid texture coordinates') from err
        elif tag == 'vn' and len(parts) >= 4:
            try:
                vns.append((float(parts[1]), float(parts[2]), float(parts[3])))
            except ValueError as err:
                raise ValueError('OBJ contains invalid normal coordinates') from err
        elif tag == 'f' and len(parts) >= 4:
            face = []
            for tok in parts[1:]:
                bits = tok.split('/')
                try:
                    vi = int(bits[0])
                except ValueError as err:
                    raise ValueError('OBJ contains invalid face indices') from err
                vi = vi - 1 if vi > 0 else len(vs) + vi
                ti = -1
                if len(bits) > 1 and bits[1]:
                    try:
                        ti = int(bits[1])
                    except ValueError as err:
                        raise ValueError('OBJ contains invalid face indices') from err
                    ti = ti - 1 if ti > 0 else len(vts) + ti
                ni = -1
                if len(bits) > 2 and bits[2]:
                    try:
                        ni = int(bits[2])
                    except ValueError as err:
                        raise ValueError('OBJ contains invalid face indices') from err
                    ni = ni - 1 if ni > 0 else len(vns) + ni
                if not (0 <= vi < len(vs)):
                    raise ValueError('OBJ face vertex index out of range')
                key = (vi, ti, ni)
                idx = vert_map.get(key)
                if idx is None:
                    idx = len(out_p)
                    if idx >= MAX_VERTICES:
                        raise ValueError(f'Model exceeds {MAX_VERTICES} vertices limit')
                    vert_map[key] = idx
                    out_p.append(vs[vi])
                    out_t.append(vts[ti] if 0 <= ti < len(vts) else (0.0, 0.0))
                    if 0 <= ni < len(vns):
                        out_n.append(vns[ni])
                        has_vn = True
                    else:
                        out_n.append((0.0, 1.0, 0.0))
                face.append(idx)
            for i in range(1, len(face) - 1):
                tris.append((face[0], face[i], face[i + 1]))
                if len(tris) > MAX_TRIANGLES:
                    raise ValueError(f'Model exceeds {MAX_TRIANGLES} triangles limit')
    if not tris:
        raise ValueError('OBJ contains no triangles')
    pos = np.asarray(out_p, dtype=np.float32)
    uvs = np.asarray(out_t, dtype=np.float32)
    nrm = np.asarray(out_n, dtype=np.float32) if has_vn else None
    idx = np.asarray(tris, dtype=np.uint32)
    return pos, nrm, uvs, idx, _solid_rgba(156, 160, 152)


def _quat_to_mat(q) -> np.ndarray:
    x, y, z, w = q
    return np.array([
        [1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w), 0.0],
        [2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w), 0.0],
        [2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y), 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ], dtype=np.float64)


def _node_matrix(node: dict) -> np.ndarray:
    if 'matrix' in node:
        return np.asarray(node['matrix'], dtype=np.float64).reshape(4, 4).T
    m = np.eye(4, dtype=np.float64)
    if 'scale' in node:
        s = node['scale']
        m = np.diag([s[0], s[1], s[2], 1.0])
    if 'rotation' in node:
        m = _quat_to_mat(node['rotation']) @ m
    if 'translation' in node:
        t = np.eye(4, dtype=np.float64)
        t[:3, 3] = node['translation']
        m = t @ m
    return m


def _read_accessor(gltf: dict, bin_blob: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf['accessors'][acc_idx]
    bv = gltf['bufferViews'][acc['bufferView']]
    dtype_str, comp_size = _GLTF_COMP[acc['componentType']]
    n_comp = _GLTF_COUNT[acc['type']]
    count = int(acc['count'])
    offset = int(bv.get('byteOffset', 0)) + int(acc.get('byteOffset', 0))
    stride = int(bv.get('byteStride', comp_size * n_comp))
    dt = np.dtype(dtype_str)
    if stride == comp_size * n_comp:
        arr = np.frombuffer(bin_blob, dtype=dt, count=count * n_comp, offset=offset)
        return arr.reshape((count, n_comp) if n_comp > 1 else (count,)).copy()
    out = np.empty((count, n_comp) if n_comp > 1 else (count,), dtype=dt)
    for i in range(count):
        item = np.frombuffer(bin_blob, dtype=dt, count=n_comp, offset=offset + i * stride)
        out[i] = item if n_comp > 1 else item[0]
    return out


def _parse_glb(raw: bytes) -> tuple[np.ndarray, np.ndarray | None, np.ndarray, np.ndarray, np.ndarray]:
    if len(raw) < 20 or raw[:4] != b'glTF':
        raise ValueError('Invalid GLB header')
    version, total_len = struct.unpack_from('<II', raw, 4)
    if version != 2 or total_len > len(raw):
        raise ValueError('Unsupported glTF version or truncated GLB')
    pos_cursor = 12
    gltf = None
    bin_blob = b''
    while pos_cursor + 8 <= total_len:
        chunk_len, chunk_type = struct.unpack_from('<II', raw, pos_cursor)
        pos_cursor += 8
        chunk = raw[pos_cursor:pos_cursor + chunk_len]
        pos_cursor += chunk_len
        if chunk_type == 0x4E4F534A:  # JSON
            try:
                gltf = json.loads(chunk.decode('utf-8'))
            except (UnicodeDecodeError, json.JSONDecodeError) as err:
                raise ValueError('Invalid GLB JSON chunk') from err
        elif chunk_type == 0x004E4942:  # BIN
            bin_blob = chunk
    if not gltf or not gltf.get('meshes'):
        raise ValueError('GLB contains no meshes')

    # Collect world matrices for all mesh-bearing nodes
    nodes = gltf.get('nodes', [])
    scenes = gltf.get('scenes', [])
    roots = scenes[gltf.get('scene', 0)].get('nodes', []) if scenes else list(range(len(nodes)))
    instances = []

    def walk(ni: int, parent_m: np.ndarray, depth: int = 0):
        if depth > 64 or not (0 <= ni < len(nodes)):
            return
        node = nodes[ni]
        world = parent_m @ _node_matrix(node)
        if 'mesh' in node:
            instances.append((node['mesh'], world))
        for ch in node.get('children', ()):
            walk(ch, world, depth + 1)

    if roots:
        for r in roots:
            walk(r, np.eye(4, dtype=np.float64))
    else:
        for mi in range(len(gltf['meshes'])):
            instances.append((mi, np.eye(4, dtype=np.float64)))

    all_p, all_n, all_u, all_i = [], [], [], []
    vert_total = 0
    tri_total = 0
    has_normals = True
    albedo = None

    for mi, world in instances:
        mesh = gltf['meshes'][mi]
        rot_scale = world[:3, :3]
        try:
            nrm_mat = np.linalg.inv(rot_scale).T
        except np.linalg.LinAlgError:
            nrm_mat = np.eye(3, dtype=np.float64)
        for prim in mesh.get('primitives', ()):
            if prim.get('mode', 4) != 4:
                continue
            attrs = prim.get('attributes', {})
            if 'POSITION' not in attrs:
                continue
            p = _read_accessor(gltf, bin_blob, attrs['POSITION']).astype(np.float64)
            p_world = (p @ rot_scale.T) + world[:3, 3]
            if 'NORMAL' in attrs:
                n = _read_accessor(gltf, bin_blob, attrs['NORMAL']).astype(np.float64)
                n_world = n @ nrm_mat.T
                nl = np.linalg.norm(n_world, axis=1, keepdims=True)
                n_world = np.where(nl > 1e-8, n_world / np.maximum(nl, 1e-8), (0.0, 1.0, 0.0))
            else:
                has_normals = False
                n_world = np.tile(np.array([0.0, 1.0, 0.0], dtype=np.float64), (len(p), 1))
            if 'TEXCOORD_0' in attrs:
                u = _read_accessor(gltf, bin_blob, attrs['TEXCOORD_0']).astype(np.float32)
            else:
                u = np.zeros((len(p), 2), dtype=np.float32)
            if 'indices' in prim:
                ind = _read_accessor(gltf, bin_blob, prim['indices']).astype(np.uint32).reshape(-1)
            else:
                ind = np.arange(len(p), dtype=np.uint32)
            if len(ind) < 3:
                continue
            ind = ind[:(len(ind) // 3) * 3].reshape(-1, 3)
            if vert_total + len(p) > MAX_VERTICES:
                raise ValueError(f'Model exceeds {MAX_VERTICES} vertices limit')
            if tri_total + len(ind) > MAX_TRIANGLES:
                raise ValueError(f'Model exceeds {MAX_TRIANGLES} triangles limit')
            all_p.append(p_world.astype(np.float32))
            all_n.append(n_world.astype(np.float32))
            all_u.append(u)
            all_i.append(ind + vert_total)
            vert_total += len(p)
            tri_total += len(ind)

            if albedo is None and 'material' in prim:
                mat = gltf.get('materials', [])[prim['material']]
                pbr = mat.get('pbrMetallicRoughness', {})
                bct = pbr.get('baseColorTexture')
                if bct is not None:
                    tex = gltf.get('textures', [])[bct['index']]
                    img = gltf.get('images', [])[tex['source']]
                    if 'bufferView' in img:
                        bv = gltf['bufferViews'][img['bufferView']]
                        off = int(bv.get('byteOffset', 0))
                        albedo = _decode_image_rgba(bin_blob[off:off + int(bv['byteLength'])])
                if albedo is None and 'baseColorFactor' in pbr:
                    cf = pbr['baseColorFactor']
                    albedo = _solid_rgba(*(int(max(0, min(255, round(c * 255)))) for c in cf[:4]))

    if not all_i:
        raise ValueError('GLB contains no triangle primitives')
    pos = np.concatenate(all_p, axis=0)
    nrm = np.concatenate(all_n, axis=0) if has_normals else None
    uvs = np.concatenate(all_u, axis=0)
    idx = np.concatenate(all_i, axis=0)
    return pos, nrm, uvs, idx, albedo if albedo is not None else _solid_rgba(156, 160, 152)


def load_custom_mesh(raw: bytes, filename: str = 'model.glb') -> CustomMesh:
    if not isinstance(raw, (bytes, bytearray)) or not raw or len(raw) > MAX_IMPORT_BYTES:
        raise ValueError(f'Model file must be 1 byte … {MAX_IMPORT_BYTES >> 20} MB')
    raw_bytes = bytes(raw)
    ext = Path(filename).suffix.lower()
    if raw_bytes[:4] == b'glTF' or ext == '.glb':
        pos, nrm, uvs, idx, albedo = _parse_glb(raw_bytes)
    elif ext == '.obj':
        pos, nrm, uvs, idx, albedo = _parse_obj(raw_bytes)
    else:
        raise ValueError('Only .glb (glTF 2.0) and .obj files are supported')
    if not np.isfinite(pos).all() or not np.isfinite(uvs).all():
        raise ValueError('Model contains NaN or Inf coordinates')
    # Center on X/Z, sit bottom on Y=0, auto-fit extreme sizes to ~1.6 m.
    lo, hi = pos.min(axis=0), pos.max(axis=0)
    center = np.array([(lo[0] + hi[0]) * 0.5, lo[1], (lo[2] + hi[2]) * 0.5], dtype=np.float32)
    pos = pos - center
    span = float(np.max(hi - lo))
    if span > 1e-6 and (span > 4.0 or span < 0.1):
        pos = pos * (1.6 / span)
    if nrm is None or not np.isfinite(nrm).all():
        nrm = _compute_normals(pos, idx)
    clean_name = re.sub(r'[^\w .\-]+', '', Path(filename).stem).strip()[:32] or 'Custom'
    mesh_id = hashlib.sha256(raw_bytes).hexdigest()[:16]
    return CustomMesh(mesh_id=mesh_id, name=clean_name, positions=pos.astype(np.float32),
                      normals=nrm.astype(np.float32), uvs=uvs.astype(np.float32),
                      indices=idx.astype(np.uint32), albedo=albedo)


def preview_payload(mesh: CustomMesh) -> dict:
    """Return the exact /api/mesh JSON contract so viewer.js renders custom meshes natively."""
    n, t, b = tangent_space(mesh.positions, mesh.uvs, mesh.indices)
    packed = np.empty((len(mesh.positions), 12), dtype='<f4')
    packed[:, 0:3] = mesh.positions
    packed[:, 3:6] = n
    packed[:, 6:9] = t
    packed[:, 9:10] = np.sign(np.sum(np.cross(n, t) * b, axis=1, keepdims=True))
    packed[:, 10:12] = mesh.uvs
    return {
        'variants': [mesh.name],
        'hasTurret': False,
        'gunArmor': False,
        'hardpoints': {'hull': [0, 0, 0], 'turret': [0, 0, 0], 'gun': [0, 0, 0], 'trackTop': 0, 'clearance': 0},
        'stats': {},
        'submeshes': [{
            'name': mesh.name,
            'vertices': base64.b64encode(packed.tobytes()).decode('ascii'),
            'indices': base64.b64encode(mesh.indices.astype('<u4').tobytes()).decode('ascii'),
            'texture': mesh.key,
        }],
    }


def encode_webp(mesh: CustomMesh) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(mesh.albedo, 'RGBA').save(buf, format='WEBP', quality=88)
    return buf.getvalue()


def encode_dds_dvpl(mesh: CustomMesh, tint=None) -> bytes:
    raw = dvpl.encode(_make_bgra_dds(mesh.albedo))
    if tint is not None and (abs(tint[0]) > 1e-3 or abs(tint[1] - 1.0) > 1e-3 or abs(tint[2] - 1.0) > 1e-3):
        from .scene import _apply_tint_dds
        raw = _apply_tint_dds(raw, tint)
    return raw


class CustomStore:
    """Thread-safe in-memory store for user-imported .glb/.obj models in a workshop session."""

    def __init__(self, limit: int = 32):
        self._limit = limit
        self._items: OrderedDict[str, CustomMesh] = OrderedDict()
        self._lock = threading.Lock()

    def put(self, raw: bytes, filename: str) -> CustomMesh:
        mesh = load_custom_mesh(raw, filename)
        with self._lock:
            self._items[mesh.key] = mesh
            self._items.move_to_end(mesh.key)
            while len(self._items) > self._limit:
                self._items.popitem(last=False)
        return mesh

    def get(self, key: str) -> CustomMesh | None:
        with self._lock:
            return self._items.get(key)

    def snapshot(self) -> dict[str, CustomMesh]:
        with self._lock:
            return dict(self._items)
