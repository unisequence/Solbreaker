"""BigWorld PackedSection XML, BinSection primitives, and PackagePool reader."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
import struct
import xml.etree.ElementTree as ET
import zipfile

import numpy as np


PACKED_XML_MAGIC = 0x62A14E45
BIN_SECTION_MAGIC = 0x42A14E65


def _decode_packed_value(kind: int, raw: bytes) -> str:
    if kind == 1:  # string
        return raw.decode('utf-8', 'replace')
    if kind == 2:  # int
        if not raw:
            return '0'
        return str(int.from_bytes(raw, 'little', signed=True))
    if kind == 3:  # float / float vector / matrix
        count = len(raw) // 4
        if count == 0:
            return ''
        vals = struct.unpack(f'<{count}f', raw[:count * 4])
        if count == 12:  # 4x3 matrix -> 4 rows of 3
            return ' '.join(f'{v:.6g}' for v in vals)
        return ' '.join(f'{v:.6g}' for v in vals)
    if kind == 4:  # bool
        return 'true' if (raw and raw[0] != 0) else 'false'
    if kind == 5:  # base64 / blob
        return base64.b64encode(raw).decode('ascii')
    return ''


def parse_packed_xml(data: bytes, root_name: str = 'root') -> ET.Element:
    """Parse a BigWorld PackedSection (0x62a14e45) or plain UTF-8 XML."""
    if len(data) < 5 or struct.unpack_from('<I', data, 0)[0] != PACKED_XML_MAGIC:
        return ET.fromstring(data)

    # Read null-terminated string dictionary starting at offset 5
    pos = 5
    names: list[str] = []
    while pos < len(data):
        if data[pos] == 0:
            pos += 1
            break
        end = data.index(0, pos)
        names.append(data[pos:end].decode('utf-8', 'replace'))
        pos = end + 1

    def read_element(offset: int, tag: str) -> tuple[ET.Element, int]:
        elem = ET.Element(tag)
        num_children = struct.unpack_from('<H', data, offset)[0]
        offset += 2
        self_desc = struct.unpack_from('<I', data, offset)[0]
        offset += 4
        self_end = self_desc & 0x0FFFFFFF
        self_type = self_desc >> 28

        children_meta: list[tuple[str, int, int]] = []
        for _ in range(num_children):
            name_idx = struct.unpack_from('<H', data, offset)[0]
            val_desc = struct.unpack_from('<I', data, offset + 2)[0]
            offset += 6
            children_meta.append((names[name_idx], val_desc & 0x0FFFFFFF, val_desc >> 28))

        data_start = offset
        prev_end = self_end
        if self_type != 0 and self_end > 0:
            elem.text = _decode_packed_value(self_type, data[data_start : data_start + self_end])

        for child_name, child_end, child_type in children_meta:
            chunk = data[data_start + prev_end : data_start + child_end]
            if child_type == 0:
                child_elem, _ = read_element(data_start + prev_end, child_name)
                elem.append(child_elem)
            else:
                child_elem = ET.SubElement(elem, child_name)
                child_elem.text = _decode_packed_value(child_type, chunk)
            prev_end = child_end

        return elem, data_start + prev_end

    root, _ = read_element(pos, root_name)
    return root


def parse_bin_sections(data: bytes) -> dict[str, bytes]:
    """Return {section_name: payload_bytes} from a BigWorld BinSection."""
    if len(data) < 8 or struct.unpack_from('<I', data, 0)[0] != BIN_SECTION_MAGIC:
        raise ValueError('Not a BigWorld BinSection (.primitives_processed)')
    idx_len = struct.unpack_from('<I', data, len(data) - 4)[0]
    pos = len(data) - 4 - idx_len
    off = 4
    sections: dict[str, bytes] = {}
    while pos < len(data) - 4:
        sec_len = struct.unpack_from('<I', data, pos)[0]
        pos += 20  # length(4) + 16 reserved bytes
        name_len = struct.unpack_from('<I', data, pos)[0]
        pos += 4
        name = data[pos : pos + name_len].decode('ascii', 'replace')
        pos += (name_len + 3) & ~3
        sections[name] = data[off : off + sec_len]
        off += (sec_len + 3) & ~3
    return sections


@dataclass(frozen=True)
class PrimitiveMesh:
    positions: np.ndarray  # (N, 3) float32, BigWorld Y-up +Z-forward
    normals: np.ndarray    # (N, 3) float32
    uvs: np.ndarray        # (N, 2) float32
    indices: np.ndarray    # (M, 3) uint32
    groups: tuple[tuple[int, int, int, int], ...]  # (start_idx, num_prims, start_vert, num_verts)
    tangents: np.ndarray | None = None
    binormals: np.ndarray | None = None
    rigid_bones: np.ndarray | None = None  # -1 for vertices influenced by multiple bones


def _unpack_norm_10_10_10_2(packed: np.ndarray) -> np.ndarray:
    """Unpack BigWorld signed 10-10-10-2 packed normal vectors."""
    # BigWorld packs 3 signed 10-bit components in bits 0..9, 10..19, 20..29
    def sign10(v):
        v = v.astype(np.int32)
        return np.where(v >= 512, v - 1024, v).astype(np.float32) / 511.0

    nx = sign10(packed & 0x3FF)
    ny = sign10((packed >> 10) & 0x3FF)
    nz = sign10((packed >> 20) & 0x3FF)
    n = np.stack((nx, ny, nz), axis=-1)
    lens = np.linalg.norm(n, axis=-1, keepdims=True)
    return np.where(lens > 1e-6, n / np.maximum(lens, 1e-6), np.array([0., 1., 0.], dtype=np.float32))


def parse_primitive_pair(indices_bytes: bytes, vertices_bytes: bytes) -> PrimitiveMesh:
    """Decode one (indices, vertices) section pair from .primitives_processed."""
    idx_fmt = indices_bytes[:64].split(b'\x00', 1)[0].decode('ascii', 'replace')
    n_indices, n_groups = struct.unpack_from('<II', indices_bytes, 64)
    if idx_fmt == 'list32':
        idx_dtype = np.uint32
        idx_size = n_indices * 4
    else:
        idx_dtype = np.uint16
        idx_size = n_indices * 2
    idx_flat = np.frombuffer(indices_bytes, dtype=idx_dtype, count=n_indices, offset=72).astype(np.uint32)
    groups = []
    g_off = 72 + idx_size
    for _ in range(n_groups):
        if g_off + 16 <= len(indices_bytes):
            groups.append(struct.unpack_from('<4I', indices_bytes, g_off))
            g_off += 16

    vfmt = vertices_bytes[:64].split(b'\x00', 1)[0].decode('ascii', 'replace')
    if vfmt.startswith('BPVT'):
        # BPVT header: 64B outer fmt, 4B (0), 64B inner fmt, 4B count
        inner_fmt = vertices_bytes[68:132].split(b'\x00', 1)[0].decode('ascii', 'replace')
        vcount = struct.unpack_from('<I', vertices_bytes, 132)[0]
        v_off = 136
    else:
        inner_fmt = vfmt
        vcount = struct.unpack_from('<I', vertices_bytes, 64)[0]
        v_off = 68

    if vcount <= 0:
        raise ValueError(f'Empty vertex buffer ({vfmt!r} / {inner_fmt!r})')
    stride = (len(vertices_bytes) - v_off) // vcount
    raw = np.frombuffer(vertices_bytes, dtype=np.uint8, count=vcount * stride, offset=v_off).reshape(vcount, stride)

    # All WoT PC 1.0+ BigWorld tank BPVT formats start with:
    #   0..12:  float32[3] position
    #   12..16: uint8[4] packed normal (UNORM: byte / 127.5 - 1.0)
    #   16..24: float32[2] uv
    positions = np.ascontiguousarray(raw[:, 0:12]).view(np.float32).reshape(vcount, 3)
    normals = (raw[:, 12:15].astype(np.float32) / 127.5) - 1.0
    nlen = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.where(nlen > 1e-6, normals / np.maximum(nlen, 1e-6), np.array([0.0, 1.0, 0.0], dtype=np.float32))
    uvs = np.ascontiguousarray(raw[:, 16:24]).view(np.float32).reshape(vcount, 2)

    tangents = None
    binormals = None
    rigid_bones = None
    if inner_fmt == 'set3/xyznuviiiwwtbpc' and stride == 40:
        # This packed format stores the primary matrix-row index at byte 26
        # and its weight at byte 30. Each bone occupies three matrix rows.
        rigid_bones = np.where(raw[:, 30] == 255, raw[:, 26].astype(np.int16) // 3, -1)
    if stride >= 32 and 'tb' in inner_fmt:
        tangents = (raw[:, stride - 8:stride - 5].astype(np.float32) / 127.5) - 1.0
        tlen = np.linalg.norm(tangents, axis=1, keepdims=True)
        tangents = np.where(tlen > 1e-6, tangents / np.maximum(tlen, 1e-6), np.array([1.0, 0.0, 0.0], dtype=np.float32))
        binormals = (raw[:, stride - 4:stride - 1].astype(np.float32) / 127.5) - 1.0
        blen = np.linalg.norm(binormals, axis=1, keepdims=True)
        binormals = np.where(blen > 1e-6, binormals / np.maximum(blen, 1e-6), np.array([0.0, 0.0, 1.0], dtype=np.float32))

    return PrimitiveMesh(
        positions=positions,
        normals=normals,
        uvs=uvs,
        indices=idx_flat.reshape(-1, 3),
        groups=tuple(groups),
        tangents=tangents,
        binormals=binormals,
        rigid_bones=rigid_bones,
    )


def load_primitives_from_bytes(data: bytes) -> dict[str, PrimitiveMesh]:
    """Parse all (indices, vertices) pairs inside a .primitives_processed blob."""
    sections = parse_bin_sections(data)
    result: dict[str, PrimitiveMesh] = {}
    for name, payload in sections.items():
        if name == 'vertices' and 'indices' in sections:
            result['default'] = parse_primitive_pair(sections['indices'], payload)
        elif name.endswith('.vertices'):
            prefix = name[:-9]
            idx_name = prefix + '.indices'
            if idx_name in sections:
                result[prefix] = parse_primitive_pair(sections[idx_name], payload)
    return result


class PackagePool:
    """Read files seamlessly across WoT PC .pkg ZIP archives."""

    def __init__(self, packages_dir: Path):
        self.packages_dir = Path(packages_dir)
        self._zips: list[zipfile.ZipFile] = []
        self._index: dict[str, zipfile.ZipFile] = {}
        for pkg in sorted(self.packages_dir.glob('*.pkg')):
            zf = zipfile.ZipFile(pkg, 'r')
            self._zips.append(zf)
            for name in zf.namelist():
                self._index[name] = zf

    def read(self, path: str) -> bytes:
        zf = self._index.get(path)
        if zf is None:
            raise FileNotFoundError(f'Not found in packages: {path}')
        return zf.read(path)

    def exists(self, path: str) -> bool:
        return path in self._index

    def close(self):
        for zf in self._zips:
            zf.close()
        self._zips.clear()
        self._index.clear()


def _bw_to_dava_pos(pts: np.ndarray, offset_bw=(0.0, 0.0, 0.0), rot_y_180: bool = False) -> np.ndarray:
    """Convert BigWorld (X right, Y up, Z fwd) -> DAVA (X right, Y fwd, Z up)."""
    p = np.asarray(pts, dtype=np.float32).copy()
    if rot_y_180:
        p[:, 0] = -p[:, 0]
        p[:, 2] = -p[:, 2]
    p[:, 0] += float(offset_bw[0])
    p[:, 1] += float(offset_bw[1])
    p[:, 2] += float(offset_bw[2])
    return np.ascontiguousarray(p[:, (0, 2, 1)], dtype='<f4')


def _bw_to_dava_norm(norms: np.ndarray, rot_y_180: bool = False) -> np.ndarray:
    n = np.asarray(norms, dtype=np.float32).copy()
    if rot_y_180:
        n[:, 0] = -n[:, 0]
        n[:, 2] = -n[:, 2]
    return np.ascontiguousarray(n[:, (0, 2, 1)], dtype='<f4')


def extract_visual_hardpoints(
    pool: PackagePool,
    base_path: str,
    part_name: str = 'Hull',
    lods: tuple[str, ...] = ('lod0', 'lod1', 'lod2'),
) -> dict[str, tuple[float, float, float]]:
    """Extract HP_* node translations (BigWorld local x, y, z) from a part's .visual_processed."""
    result: dict[str, tuple[float, float, float]] = {}
    for lod in lods:
        key = f'{base_path}/normal/{lod}/{part_name}.visual_processed'
        raw = pool.read_optional(key) if hasattr(pool, 'read_optional') else None
        if raw is None:
            try:
                raw = pool.read(key)
            except (KeyError, FileNotFoundError):
                continue
        root = parse_packed_xml(raw)
        for nd in root.iter('node'):
            ident = (nd.findtext('identifier') or '').strip()
            if not ident.startswith('HP_'):
                continue
            tr = (nd.findtext('transform') or '').split()
            if len(tr) >= 12:
                result[ident] = (float(tr[9]), float(tr[10]), float(tr[11]))
        if result:
            break
    return result


def _orient_tris(pos: np.ndarray, nrm: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Make triangle winding agree with vertex normals.

    BigWorld skinned primitives (chassis, gun) are stored with the opposite winding to static ones,
    so a blanket flip turns them inside out. Decide per mesh from the normals instead.
    """
    t = tris.astype(np.int64)
    fn = np.cross(pos[t[:, 1]] - pos[t[:, 0]], pos[t[:, 2]] - pos[t[:, 0]])
    agree = np.mean(np.sum(fn * nrm[t].sum(axis=1), axis=1) > 0)
    if agree < 0.5:
        tris = tris[:, (0, 2, 1)]
    return np.ascontiguousarray(tris, dtype='<u2')


def _connected_triangles(pos: np.ndarray, tris: np.ndarray, precision: float = 1000.) -> list[list[int]]:
    """Find connected mesh components across UV and normal seams."""
    if not len(tris):
        return []
    _, vertices = np.unique(np.round(pos * precision).astype(np.int64), axis=0, return_inverse=True)
    parents = list(range(int(vertices.max()) + 1))

    def root(vertex):
        while parents[vertex] != vertex:
            parents[vertex] = parents[parents[vertex]]
            vertex = parents[vertex]
        return vertex

    welded = vertices[tris]
    for a, b, c in welded:
        first = root(a)
        parents[root(b)] = first
        parents[root(c)] = first

    components: dict[int, list[int]] = {}
    for index, first in enumerate(welded[:, 0]):
        components.setdefault(root(first), []).append(index)
    return list(components.values())


def _extract_submesh(mesh: PrimitiveMesh, tri_mask: np.ndarray) -> PrimitiveMesh:
    """Extract a compacted submesh containing only triangles where tri_mask is True."""
    sub_tris = mesh.indices[tri_mask]
    uniq, inv = np.unique(sub_tris, return_inverse=True)
    return PrimitiveMesh(
        positions=mesh.positions[uniq],
        normals=mesh.normals[uniq],
        uvs=mesh.uvs[uniq],
        indices=inv.reshape(-1, 3).astype(np.uint32),
        groups=((0, len(sub_tris), 0, len(uniq)),),
        tangents=mesh.tangents[uniq] if mesh.tangents is not None else None,
        binormals=mesh.binormals[uniq] if mesh.binormals is not None else None,
    )


def _parse_vec3(text: str | None, default=(0.0, 0.0, 0.0)) -> tuple[float, float, float]:
    if not text:
        return default
    parts = [float(x) for x in text.strip().split()]
    return (parts[0], parts[1], parts[2]) if len(parts) >= 3 else default


def extract_pc_pitch_limits(pc_gun_el: ET.Element | None, default: tuple[float, float] = (-15.0, 7.0)) -> str:
    """Convert WoT PC piecewise <pitchLimits><minPitch>/<maxPitch> into Blitz flat 'elev depr'."""
    if pc_gun_el is None:
        return f'{default[0]:g} {default[1]:g}'
    pl = pc_gun_el.find('pitchLimits')
    if pl is None:
        return f'{default[0]:g} {default[1]:g}'
    min_txt = (pl.findtext('minPitch') or '').split()
    max_txt = (pl.findtext('maxPitch') or '').split()
    try:
        # WoT PC pairs: angle_frac deg angle_frac deg ...
        min_degs = [float(min_txt[i]) for i in range(1, len(min_txt), 2)]
        max_degs = [float(max_txt[i]) for i in range(1, len(max_txt), 2)]
        elev = min(min_degs) if min_degs else default[0]
        depr = max(max_degs) if max_degs else default[1]
        return f'{elev:g} {depr:g}'
    except (ValueError, IndexError):
        return f'{default[0]:g} {default[1]:g}'

