"""DDS and PVR PBR texture conversion helpers (WoT PC -> Blitz 11.21)."""
from __future__ import annotations

import struct

import numpy as np


def _make_bgra_dds(rgba: np.ndarray) -> bytes:
    """Encode an (H, W, 4) uint8 RGBA array as uncompressed 32-bit BGRA DDS with a full mip chain."""
    from PIL import Image

    h, w = rgba.shape[:2]
    levels = [np.ascontiguousarray(rgba, dtype=np.uint8)]
    while levels[-1].shape[0] > 1 or levels[-1].shape[1] > 1:
        ph, pw = levels[-1].shape[:2]
        nh, nw = max(1, ph // 2), max(1, pw // 2)
        levels.append(np.asarray(Image.fromarray(levels[-1], 'RGBA').resize((nw, nh), Image.BOX), dtype=np.uint8))
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x8 | 0x20000  # CAPS|HEIGHT|WIDTH|PIXELFORMAT|PITCH|MIPMAPCOUNT
    pf = struct.pack('<8I', 32, 0x41, 0, 32, 0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
    hdr = struct.pack('<7I', 124, flags, h, w, w * 4, 0, len(levels))
    hdr += b'\x00' * (11 * 4)
    hdr += pf
    hdr += struct.pack('<5I', 0x1000 | 0x8 | 0x400000, 0, 0, 0, 0)  # TEXTURE|COMPLEX|MIPMAP
    body = b''.join(np.ascontiguousarray(lv[:, :, (2, 1, 0, 3)]).tobytes() for lv in levels)
    return b'DDS ' + hdr + body


def _make_solid_dds(r: int, g: int, b: int, a: int = 255, size: int = 16) -> bytes:
    """Create a tiny valid uncompressed 32-bit BGRA DDS texture for flat PBR maps."""
    arr = np.empty((size, size, 4), dtype=np.uint8)
    arr[:, :] = (r, g, b, a)
    return _make_bgra_dds(arr)


def _make_pvr_l8(gray: np.ndarray) -> bytes:
    """Encode an (H, W) uint8 array as PVR v3 L8 with a full mip chain (Blitz CamouflageMasks format)."""
    from PIL import Image

    levels = [np.ascontiguousarray(gray, dtype=np.uint8)]
    while levels[-1].shape[0] > 1 or levels[-1].shape[1] > 1:
        ph, pw = levels[-1].shape
        levels.append(np.asarray(Image.fromarray(levels[-1], 'L').resize((max(1, pw // 2), max(1, ph // 2)), Image.BOX), dtype=np.uint8))
    h, w = gray.shape
    hdr = struct.pack('<3I', 0x03525650, 0, ord('l')) + struct.pack('<I', 8)
    hdr += struct.pack('<9I', 0, 0, h, w, 1, 1, 1, len(levels), 0)
    return hdr + b''.join(lv.tobytes() for lv in levels)


def _dxt1_to_bc1_srgb(dds: bytes) -> bytes:
    """Re-wrap a legacy DXT1/DXT3/DXT5 DDS as DX10 BC*_UNORM_SRGB (Blitz PBR baseColorMap is sRGB)."""
    if dds[:4] != b'DDS ':
        raise ValueError('Expected a DDS file')
    fourcc = dds[84:88]
    if fourcc == b'DX10':
        return dds
    dxgi_map = {b'DXT1': 72, b'DXT3': 75, b'DXT5': 78}  # BC1/BC2/BC3_UNORM_SRGB
    if fourcc not in dxgi_map:
        raise ValueError(f'Unsupported legacy DDS FourCC: {fourcc!r}')
    hdr = bytearray(dds[:128])
    hdr[84:88] = b'DX10'
    dx10 = struct.pack('<5I', dxgi_map[fourcc], 3, 0, 1, 0)
    return bytes(hdr) + dx10 + dds[128:]


def _dxt5nm_force_red(dds: bytes) -> bytes:
    """Blitz NM reads x = R*A (R is always 255); WoT ANM has R=0. Patch every BC3 colour endpoint to R=31."""
    if dds[:4] != b'DDS ' or dds[84:88] != b'DXT5':
        raise ValueError('Expected a legacy DXT5 DDS')
    body = np.frombuffer(dds, dtype=np.uint8, offset=128).copy()
    usable = len(body) - len(body) % 16
    blocks = body[:usable].view('<u2').reshape(-1, 8)
    for col in (4, 5):  # colour0 / colour1 RGB565 endpoints at byte offsets 8 and 10
        blocks[:, col] = (blocks[:, col] & 0x07E0) | 0xF800
    return dds[:128] + body.tobytes()

