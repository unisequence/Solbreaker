"""3D software rasterizer for Blitz BigTankIcons and SmallTankIcons WebP icons."""
from __future__ import annotations

import io
from pathlib import Path
import struct

import numpy as np

from ..connection import atomic_write
from .blitz_xml import _materialize_dir


def _rasterize_tank_view(
    parts: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
    width: int,
    height: int,
    yaw_deg: float,
    pitch_deg: float,
    *,
    silhouette: bool = False,
    pad_override: float | None = None,
) -> 'Image.Image':
    """Software Z-buffered orthographic renderer for Blitz carousel and HUD icons.

    Each part is (pos_dava, nrm_dava, uvs, tris, albedo_rgba_uint8).
    """
    from PIL import Image, ImageFilter

    yaw = np.radians(yaw_deg)
    pitch = np.radians(pitch_deg)
    cy, sy = np.cos(yaw), np.sin(yaw)
    cp, sp = np.cos(pitch), np.sin(pitch)

    # Rotate DAVA (X right, Y fwd, Z up) into camera space (cx right, cy up, cz depth)
    def project(pts: np.ndarray) -> np.ndarray:
        x = pts[:, 0] * cy - pts[:, 1] * sy
        y_tmp = pts[:, 0] * sy + pts[:, 1] * cy
        z = pts[:, 2]
        cy_cam = z * cp - y_tmp * sp
        cz_cam = z * sp + y_tmp * cp
        return np.stack((x, cy_cam, cz_cam), axis=1)

    # Fit only vertices referenced by visible faces. Ka-50 rotor meshes also
    # contain zero-area triangles to centre the in-game wheel pivots.
    meshes = []
    bounds = []
    for pos, nrm, uvs, tris, tex in parts:
        if not len(tris):
            continue
        cam = project(pos)
        a, b, c = cam[tris].transpose(1, 0, 2)
        area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
        faces = tris[np.abs(area) > 1e-10]
        if len(faces):
            bounds.append(cam[faces.ravel(), :2])
            meshes.append((cam, nrm, uvs, faces, tex))
    if not meshes:
        raise ValueError('No visible triangles for tank icon')
    stacked = np.concatenate(bounds)
    xmin, ymin = stacked.min(axis=0)
    xmax, ymax = stacked.max(axis=0)
    span_x = max(xmax - xmin, 1e-3)
    span_y = max(ymax - ymin, 1e-3)
    # Custom padding can narrow the frame, never enlarge it past the safe area.
    width_limit = 0.65 if silhouette else 0.94
    if pad_override is not None:
        if not np.isfinite(pad_override) or pad_override <= 0.:
            raise ValueError('Icon padding must be positive and finite')
        width_limit = min(width_limit, pad_override)
    max_w = int(width * width_limit)
    if silhouette:
        # Stock team icons are cropped sprites in a power-of-two texture.
        # Leave room for the tier marker in the 152 px logical team slot.
        max_w = min(max_w, round(width * 136 / 256))
        max_h = int(height * 0.60)
        scale = min(max_w / span_x, max_h / span_y)
    else:
        # 40 px/m at 2x prevents very small vehicles filling a heavy tank slot.
        scale = min(max_w / span_x, height * 0.92 / span_y, height * 0.20)
    cx0 = 0.5 * (xmin + xmax)
    cy0 = 0.5 * (ymin + ymax)

    # Supersample 2x for crisp anti-aliased edges
    sw, sh = width * 2, height * 2
    s_scale = scale * 2.0
    color_buf = np.zeros((sh, sw, 4), dtype=np.uint8)
    z_buf = np.full((sh, sw), -1e9, dtype=np.float32)

    light = np.array([-0.38, 0.74, 0.56], dtype=np.float32)
    light /= np.linalg.norm(light)

    for cam, nrm, uvs, tris, tex in meshes:
        sx = (cam[:, 0] - cx0) * s_scale + sw * 0.5
        sy_arr = sh * 0.5 - (cam[:, 1] - cy0) * s_scale
        sz = cam[:, 2]

        t = tris.astype(np.int32)
        x0, x1, x2 = sx[t[:, 0]], sx[t[:, 1]], sx[t[:, 2]]
        y0, y1, y2 = sy_arr[t[:, 0]], sy_arr[t[:, 1]], sy_arr[t[:, 2]]
        z0, z1, z2 = sz[t[:, 0]], sz[t[:, 1]], sz[t[:, 2]]

        # Keep both windings (two-sided antennae and rotor blades).
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        valid = np.abs(area) > 0.25
        idxs = np.nonzero(valid)[0]
        if not len(idxs):
            continue

        th, tw = tex.shape[:2]
        if not silhouette:
            diffuse = np.clip(project(nrm) @ light, 0., 1.)
            tri_lit = 0.52 + 0.90 * diffuse[t].mean(axis=1)

        for ti in idxs:
            ax, bx, cx_ = x0[ti], x1[ti], x2[ti]
            ay, by, cy_ = y0[ti], y1[ti], y2[ti]
            minx = max(0, int(np.floor(min(ax, bx, cx_))))
            maxx = min(sw - 1, int(np.ceil(max(ax, bx, cx_))))
            miny = max(0, int(np.floor(min(ay, by, cy_))))
            maxy = min(sh - 1, int(np.ceil(max(ay, by, cy_))))
            if minx > maxx or miny > maxy:
                continue
            xs = np.arange(minx, maxx + 1, dtype=np.float32)[None, :] + 0.5
            ys = np.arange(miny, maxy + 1, dtype=np.float32)[:, None] + 0.5
            inv_a = 1.0 / area[ti]
            w0 = ((bx - xs) * (cy_ - ys) - (cx_ - xs) * (by - ys)) * inv_a
            w1 = ((cx_ - xs) * (ay - ys) - (ax - xs) * (cy_ - ys)) * inv_a
            w2 = 1.0 - w0 - w1
            inside = (w0 >= 0.0) & (w1 >= 0.0) & (w2 >= 0.0)
            if not inside.any():
                continue
            zz = w0 * z0[ti] + w1 * z1[ti] + w2 * z2[ti]
            sub_z = z_buf[miny:maxy + 1, minx:maxx + 1]
            hit = inside & (zz > sub_z)
            if not hit.any():
                continue
            sub_z[hit] = zz[hit]
            sub_c = color_buf[miny:maxy + 1, minx:maxx + 1]
            if silhouette:
                sub_c[hit] = (14, 14, 14, 255)
            else:
                v0, v1, v2 = t[ti]
                uu = w0[hit] * uvs[v0, 0] + w1[hit] * uvs[v1, 0] + w2[hit] * uvs[v2, 0]
                vv = w0[hit] * uvs[v0, 1] + w1[hit] * uvs[v1, 1] + w2[hit] * uvs[v2, 1]
                tx = np.clip((uu % 1.0) * (tw - 1), 0, tw - 1).astype(np.int32)
                ty = np.clip((vv % 1.0) * (th - 1), 0, th - 1).astype(np.int32)
                rgb = tex[ty, tx, :3].astype(np.float32) * tri_lit[ti]
                rgba_out = np.empty((len(tx), 4), dtype=np.uint8)
                rgba_out[:, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
                rgba_out[:, 3] = 255
                sub_c[hit] = rgba_out

    if not color_buf[:, :, 3].any():
        raise ValueError('No rasterized pixels for tank icon')
    if silhouette:
        # Suppress isolated subpixel antennae before fitting. A horizontal
        # opening preserves long, thin gun barrels and the rotor blades.
        pixels = color_buf[:, :, 3]
        runs = np.minimum(pixels[:, :-2], np.minimum(pixels[:, 1:-1], pixels[:, 2:]))
        solid = np.zeros_like(pixels)
        for offset in range(3):
            np.maximum(solid[:, offset:offset + runs.shape[1]], runs,
                       out=solid[:, offset:offset + runs.shape[1]])
        alpha = Image.fromarray(solid if solid.any() else pixels)
        return _hud_icon(alpha, (width, height), max_w, max_h)

    # Match the midtones of the stock carousel while retaining detail in
    # bright metal and painted markings. Measure the visible surface only.
    visible = color_buf[:, :, 3] != 0
    rgb = color_buf[visible, :3].astype(np.float32)
    exposure = np.clip(83.0 / max(1., np.median(rgb.mean(axis=1))), 0.75, 1.65)
    rgb *= exposure
    rgb = np.minimum(rgb, 175.) + 65. * (1. - np.exp(-np.maximum(rgb - 175., 0.) / 65.))
    color_buf[visible, :3] = rgb.astype(np.uint8)
    img = Image.fromarray(color_buf).resize((width, height), Image.Resampling.LANCZOS)
    shadow = Image.new('RGBA', img.size)
    mask = img.getchannel('A').filter(ImageFilter.GaussianBlur(width / 42))
    # Fade the soft shadow before the frame edge, including the 1x filter footprint.
    y, x = np.indices((height, width))
    inset = np.minimum(np.minimum(x, width - x - 1), np.minimum(y, height - y - 1))
    fade = np.clip((inset - 5) / 10., 0., 1.)
    shadow.putalpha(Image.fromarray((np.asarray(mask) * 0.55 * fade).astype(np.uint8)))
    shadow.alpha_composite(img)
    return shadow


def _hud_icon(alpha, size, max_w, max_h):
    """Fit the antialiased silhouette *including* its rim to the bottom baseline."""
    from PIL import Image, ImageFilter

    width, height = size
    radius = max(1, round(height / 32))
    body = alpha.crop(alpha.getbbox())
    scale = min((max_w - 2 * radius) / body.width, (max_h - 2 * radius) / body.height)
    w, h = max(1, round(body.width * scale)), max(1, round(body.height * scale))
    # Compact, tall scouts lose their hull beside ordinary light tanks. Allow
    # limited horizontal compensation, leaving long barrels and rotors alone.
    w = max(w, min(round(w * 1.15), round(width * 88 / 256), max_w - 2 * radius))
    body = body.resize((w, h), Image.Resampling.LANCZOS)
    mask = Image.new('L', size)
    mask.paste(body, ((width - body.width) // 2, height - radius - body.height))
    rim = Image.new('RGBA', size, (154, 158, 162, 0))
    rim.putalpha(mask.filter(ImageFilter.MaxFilter(2 * radius + 1)).point(lambda a: a * 0.72))
    fill = Image.new('RGBA', size, (14, 14, 14, 0))
    fill.putalpha(mask)
    rim.alpha_composite(fill)
    return rim


def _packed_webp(img, *, hud: bool) -> bytes:
    """Blitz reads the logical sprite frame from the WebP RIFF 'extr' chunk."""
    from PIL import Image

    buf = io.BytesIO()
    if hud:
        # 11.21 displays bare VP8L as a whole bitmap in the team list, ignoring
        # the packed offset. Match its VP8X + ALPH + VP8 sprites. The crop starts
        # at (0, 0) in the atlas, and dy anchors the rim to the logical baseline.
        glyph = img.crop(img.getchannel('A').getbbox())
        img = Image.new('RGBA', img.size)
        img.paste(glyph, (0, 0))
        img.save(buf, format='WEBP', quality=97, method=5)
    else:
        img.save(buf, format='WEBP', lossless=True)
    data = buf.getvalue()
    x, y, right, bottom = img.getchannel('A').getbbox()
    # Team rows anchor at the vehicle class marker and mirror on the other side.
    logical_w, logical_h = (img.width * 76 // 128, img.height * 24 // 32) if hud else img.size
    dx, dy = (0, logical_h - (bottom - y)) if hud else (x, y)
    frame = (f'1\n\n{logical_w} {logical_h}\n1\n'
             f'{x} {y} {right - x} {bottom - y} {dx} {dy} 0 frame0\n').encode('ascii')
    chunk = b'extr' + struct.pack('<I', len(frame)) + frame + bytes(len(frame) % 2)
    return data[:4] + struct.pack('<I', len(data) - 8 + len(chunk)) + data[8:] + chunk


def render_tank_icons(
    client_dir: Path,
    icon_stem: str,
    parts: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
    *,
    pad_big: float | None = None,
    pad_small: float | None = None,
) -> dict[str, Path]:
    """Install both native 11.21 sprite sizes, including the packed frame metadata."""
    from PIL import Image
    from .. import dvpl

    big_dir = _materialize_dir(Path(client_dir) / 'Data/Gfx/UI/BigTankIcons')
    small_dir = _materialize_dir(Path(client_dir) / 'Data/Gfx/UI/BattleScreenHUD/SmallTankIcons')

    big2x = _rasterize_tank_view(parts, 320, 200, yaw_deg=34., pitch_deg=41., pad_override=pad_big)
    big1x = big2x.resize((160, 100), Image.Resampling.LANCZOS)
    small2x = _rasterize_tank_view(parts, 256, 64, yaw_deg=-90., pitch_deg=0.,
                                   silhouette=True, pad_override=pad_small)
    # Downsample the bounded region separately: filtering the full canvas
    # would grow the 1x alpha bbox beyond the HUD limits.
    glyph = small2x.crop(small2x.getchannel('A').getbbox())
    glyph = glyph.resize(((glyph.width + 1) // 2, (glyph.height + 1) // 2), Image.Resampling.LANCZOS)
    small1x = Image.new('RGBA', (128, 32))
    small1x.paste(glyph, ((128 - glyph.width) // 2, 32 - glyph.height))

    written: dict[str, Path] = {}
    for key, path, img in (
        ('big_2x', big_dir / f'{icon_stem}@2x.packed.webp.dvpl', big2x),
        ('big_1x', big_dir / f'{icon_stem}.packed.webp.dvpl', big1x),
        ('small_2x', small_dir / f'{icon_stem}@2x.packed.webp.dvpl', small2x),
        ('small_1x', small_dir / f'{icon_stem}.packed.webp.dvpl', small1x),
    ):
        atomic_write(path, dvpl.encode(_packed_webp(img, hud=path.parent == small_dir)), replace_symlink=True)
        written[key] = path
    return written

