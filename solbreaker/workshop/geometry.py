"""Coordinate frames and vertex streams shared by the preview and SC2 compiler."""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct

import numpy as np

from .. import dava_scene, dvpl
from ..dava_proving_scene import _TypedReader

# Column vectors. DAVA (right, forward, up), GL (right, up, back), XML (right, up, forward).
GL = np.array(((1., 0., 0.), (0., 0., 1.), (0., -1., 0.)))
BW = np.diag((1., 1., -1.))
ZERO = np.zeros(3)


def rotation(yaw=0., pitch=0., roll=0.):
    """Match YXZ intrinsic rotation in the Y-up editor."""
    y, p, r = map(math.radians, (yaw, pitch, roll))
    cy, sy, cp, sp, cr, sr = math.cos(y), math.sin(y), math.cos(p), math.sin(p), math.cos(r), math.sin(r)
    return (np.array(((cy, 0, sy), (0, 1, 0), (-sy, 0, cy))) @
            np.array(((1, 0, 0), (0, cp, -sp), (0, sp, cp))) @
            np.array(((cr, -sr, 0), (sr, cr, 0), (0, 0, 1))))


@dataclass(frozen=True)
class Frame:
    linear: np.ndarray
    position: np.ndarray

    @classmethod
    def identity(cls):
        return cls(np.eye(3), np.zeros(3))

    @classmethod
    def node(cls, transform):
        rot = dava_scene.rotation(transform.get('tc.worldRotation', (0., 0., 0., 1.)))
        return cls(rot * transform.get('tc.worldScale', (1., 1., 1.)),
                   np.asarray(transform.get('tc.worldTranslation', ZERO)))

    def apply(self, points):
        return np.asarray(points) @ self.linear.T + self.position

    def child(self, spec, anchor=ZERO):
        rot = rotation(spec['yaw'], spec['pitch'], spec['roll'])
        offset = np.array([spec[k] for k in ('dx', 'dy', 'dz')])
        s = spec['scale']
        sx = spec.get('sx', 1.0) * s
        sy = spec.get('sy', 1.0) * s
        sz = spec.get('sz', 1.0) * s
        return Frame(self.linear @ rot @ np.diag((sx, sy, sz)), self.apply(anchor + offset))

    def dava(self, node, pivot, *, collision=False):
        """Baked render vertices are assembled, collision vertices remain joint-local."""
        linear = GL.T @ self.linear @ GL
        position = linear @ node.position
        if not collision:
            position += GL.T @ (self.position - self.linear @ pivot)
        return Frame(linear @ node.linear, position)


def assemble(recipe, hull, turret, *, lift=0.):
    """Build pivot frames in GL space. Both donor definitions use tank-root turret coordinates."""
    ch = Frame.identity().child(recipe['chassis'])
    # Rebase from the hull donor's native joint. Some 11.22 meshes include ground
    # clearance in their vertices while others put it entirely in hullPosition.
    h = ch.child(recipe['hull'], BW @ hull.hull_position + (0., lift, 0.))
    t = h.child(recipe['turret'], BW @ (np.array(hull.aiming.turret_position) - hull.hull_position))
    g = t.child(recipe['gun'], BW @ turret.aiming.gun_position)
    return dict(chassis=ch, hull=h, turret=t, gun=g)


def _unit(values, fallback):
    lengths = np.linalg.norm(values, axis=-1, keepdims=True)
    unit = values / np.maximum(lengths, 1.e-14)
    return np.where(lengths > 1.e-14, unit, fallback)


def tangent_space(positions, uv, faces, normals=None):
    """Build a DAVA frame, preserving split normals and handedness at mirrored UV seams.

    Derivatives are accumulated by corner angle. Zero-area triangles, singular UVs and
    unreferenced vertices never inject NaNs. DAVA's binormal points along decreasing V.
    """
    pos = np.asarray(positions, dtype=np.float64)
    tex = np.asarray(uv, dtype=np.float64)
    idx = np.asarray(faces, dtype=np.intp).reshape(-1, 3)
    if (pos.ndim != 2 or pos.shape[1] != 3 or not len(pos) or tex.shape != (len(pos), 2)
            or not np.isfinite(pos).all() or not np.isfinite(tex).all()
            or np.any(idx < 0) or np.any(idx >= len(pos))):
        raise ValueError('Invalid tangent space input')
    a, b, c = pos[idx].transpose(1, 0, 2)
    ta, tb, tc = tex[idx].transpose(1, 0, 2)
    ab, ac, u, v = b - a, c - a, tb - ta, tc - ta
    cross = np.cross(ab, ac)
    area = np.linalg.norm(cross, axis=1)
    det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    good = (np.abs(det) > 1.e-14) & (area > 1.e-14)
    sign = np.where(good, np.sign(det), 0.)[:, None]
    tu = _unit((ab * v[:, 1:] - ac * u[:, 1:]) * sign, 0.)
    tv = _unit((ab * v[:, :1] - ac * u[:, :1]) * sign, 0.)
    ns, ts, bs = (np.zeros_like(pos) for _ in range(3))
    for ids, x, y in ((idx[:, 0], ab, ac), (idx[:, 1], -ab, c - b), (idx[:, 2], -ac, b - c)):
        angle = np.arctan2(area, (x * y).sum(axis=1))[:, None]
        np.add.at(ns, ids, cross)
        np.add.at(ts, ids, tu * angle)
        np.add.at(bs, ids, tv * angle)
    n = _unit(ns, (0., 0., 1.))
    if normals is not None:
        source = np.asarray(normals, dtype=float)
        if source.shape != pos.shape or not np.isfinite(source).all():
            raise ValueError('Invalid mesh normals')
        n = _unit(source, n)
    axis = np.eye(3)[np.argmin(np.abs(n), axis=1)]
    fallback = _unit(np.cross(axis, n), (1., 0., 0.))
    t = _unit(ts - n * (ts * n).sum(axis=1, keepdims=True), fallback)
    b = np.cross(n, t)
    b *= np.where((b * bs).sum(axis=1, keepdims=True) < 0., -1., 1.)
    return n, t, b


def number(field):
    return int.from_bytes(field[1], 'little', signed=field[0] in (2, 9))


class Stream:
    """Views into an original vertex buffer, including secondary UVs and armor indices."""

    def __init__(self, group, *, writable=False):
        self.group = group
        n = number(group['vertexCount'])
        self.format = vf = number(group['vertexFormat'])
        buf = group['vertices'][1]
        if n <= 0 or len(buf) % n or not (vf & 1):
            raise ValueError('Invalid DAVA vertex stream')
        stride = len(buf) // n
        self.buffer = bytearray(buf) if writable else buf

        def view(offset, count):
            if offset + 4 * count > stride:
                raise ValueError('Truncated DAVA vertex')
            return np.ndarray((n, count), dtype='<f4', buffer=self.buffer, offset=offset, strides=(stride, 4))
        self.pos = view(0, 3)
        self.normal = view(12, 3) if vf & 2 else None
        offset = 12 + (12 if vf & 2 else 0) + (4 if vf & 4 else 0)
        self.uv = view(offset, 2) if vf & 8 else None
        offset += 8 * (vf & 0x78).bit_count()
        self.tangent = view(offset, 3) if vf & 128 else None
        self.binormal = view(offset + (12 if vf & 128 else 0), 3) if vf & 256 else None
        fmt = number(group['indexFormat'])
        if fmt not in (0, 1):
            raise ValueError('Invalid index format')
        raw = np.frombuffer(group['indices'][1], dtype=('<u2', '<u4')[fmt])
        if len(raw) != number(group['indexCount']) or np.any(raw >= n):
            raise ValueError('Invalid DAVA indices')
        primitive = number(group['rhi_primitiveType'])
        if primitive == 1:
            self.faces = raw.reshape(-1, 3)
        elif primitive == 2:
            self.faces = np.lib.stride_tricks.sliding_window_view(raw, 3).copy()
            self.faces[1::2] = self.faces[1::2, (0, 2, 1)]
        else:
            raise ValueError('Unsupported DAVA primitive')

    def armor_ids(self):
        if self.format != 0x207 or self.pos.strides[0] != 32:
            raise ValueError('Missing armor material indices')
        raw = np.ndarray((len(self.pos),), dtype='<f4', buffer=self.buffer, offset=28, strides=(32,))
        ids = raw[self.faces]
        if not np.isfinite(ids).all() or np.any(ids != np.floor(ids)) or np.any(ids != ids[:, :1]):
            raise ValueError('Invalid armor triangle material')
        return ids[:, 0].astype(np.int32)

    def transformed(self, frame, *, preview=False):
        pos = frame.apply(self.pos)
        normal = None
        if self.normal is not None:
            # Several stock LODs have NaN padding normals. Fill only those corners from faces.
            valid = np.isfinite(self.normal).all(axis=1, keepdims=True)
            normal = np.where(valid, self.normal, 0.) @ np.linalg.inv(frame.linear)
        uv = self.uv if self.uv is not None else np.zeros((len(pos), 2))
        if self.tangent is not None or preview or normal is None or not valid.all():
            n, t, b = tangent_space(pos, uv, self.faces, normal)
        else:
            n, t, b = _unit(normal, (0., 0., 1.)), None, None
        return pos, n, t, b

    def bake(self, frame):
        pos, normal, tangent, binormal = self.transformed(frame)
        self.pos[:] = pos
        if self.normal is not None:
            self.normal[:] = normal
        if self.tangent is not None:
            self.tangent[:] = tangent
        if self.binormal is not None and binormal is not None:
            self.binormal[:] = binormal
        self.group['vertices'] = (6, bytes(self.buffer))
        return 19, struct.pack('<6f', *pos.min(axis=0), *pos.max(axis=0))


def read_groups(base):
    reader = _TypedReader(dvpl.read(base.parent / (base.name + '.scg.dvpl')))
    if reader.take(8) != b'SCPG\x01\0\0\0':
        raise ValueError('Unsupported geometry archive')
    count = reader.number('I')
    if count != reader.number('I') or not 1 <= count <= 100000:
        raise ValueError('Invalid geometry count')
    result = {}
    for _ in range(count):
        group = reader.load()
        ident = number(group['#id'])
        if ident in result:
            raise ValueError('Duplicate polygon group')
        result[ident] = group
    if reader.pos != len(reader.data):
        raise ValueError('Trailing geometry data')
    return result
