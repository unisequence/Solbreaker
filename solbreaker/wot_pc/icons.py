"""3D software rasterizer for Blitz BigTankIcons and SmallTankIcons WebP icons."""
from __future__ import annotations

from pathlib import Path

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
    from PIL import Image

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

    all_cam = [project(p[0]) for p in parts if len(p[0])]
    stacked = np.concatenate(all_cam, axis=0)
    if silhouette:
        xmin, ymin = float(stacked[:, 0].min()), float(stacked[:, 1].min())
        xmax, ymax = float(stacked[:, 0].max()), float(stacked[:, 1].max())
        pad = pad_override if pad_override is not None else 0.64
    elif pad_override is not None:
        xmin, ymin = float(stacked[:, 0].min()), float(stacked[:, 1].min())
        xmax, ymax = float(stacked[:, 0].max()), float(stacked[:, 1].max())
        pad = pad_override
    else:
        # Use 1.5..98.5 percentiles so long gun barrels (705A) don't shrink the hull
        # relative to native Blitz BigTankIcons, while keeping the barrel inside the 256x256 frame.
        xmin = float(np.percentile(stacked[:, 0], 1.5))
        xmax = float(np.percentile(stacked[:, 0], 98.5))
        ymin = float(np.percentile(stacked[:, 1], 1.5))
        ymax = float(np.percentile(stacked[:, 1], 98.5))
        pad = 0.92
    span_x = max(xmax - xmin, 1e-3)
    span_y = max(ymax - ymin, 1e-3)
    scale = min((width * pad) / span_x, (height * pad) / span_y)
    cx0 = 0.5 * (xmin + xmax)
    cy0 = 0.5 * (ymin + ymax)

    # Supersample 2x for crisp anti-aliased edges
    sw, sh = width * 2, height * 2
    s_scale = scale * 2.0
    color_buf = np.zeros((sh, sw, 4), dtype=np.uint8)
    z_buf = np.full((sh, sw), -1e9, dtype=np.float32)

    light = np.array([0.35, 0.78, 0.52], dtype=np.float32)
    light /= np.linalg.norm(light)

    for (pos, nrm, uvs, tris, tex), cam in zip(parts, all_cam):
        if not len(tris):
            continue
        sx = (cam[:, 0] - cx0) * s_scale + sw * 0.5
        sy_arr = sh * 0.5 - (cam[:, 1] - cy0) * s_scale
        sz = cam[:, 2]

        t = tris.astype(np.int32)
        x0, x1, x2 = sx[t[:, 0]], sx[t[:, 1]], sx[t[:, 2]]
        y0, y1, y2 = sy_arr[t[:, 0]], sy_arr[t[:, 1]], sy_arr[t[:, 2]]
        z0, z1, z2 = sz[t[:, 0]], sz[t[:, 1]], sz[t[:, 2]]

        # Backface/degenerate cull in screen space
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        valid = np.abs(area) > 0.25
        idxs = np.nonzero(valid)[0]
        if not len(idxs):
            continue

        th, tw = tex.shape[:2]
        cnrm = project(nrm)
        tri_lit = np.clip(0.45 + 0.65 * np.abs(np.sum(cnrm[t[:, 0]] * light, axis=1)), 0.35, 1.15)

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
                rgb = tex[ty, tx, :3].astype(np.float32) * (1.52 * tri_lit[ti])
                rgba_out = np.empty((len(tx), 4), dtype=np.uint8)
                rgba_out[:, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
                rgba_out[:, 3] = 255
                sub_c[hit] = rgba_out

    img = Image.fromarray(color_buf, 'RGBA').resize((width, height), Image.LANCZOS)
    if silhouette:
        # Native Blitz SmallTankIcons: dark body with crisp 1px light-gray rim
        from PIL import ImageFilter
        alpha = img.getchannel('A')
        dilated = alpha.filter(ImageFilter.MaxFilter(3))
        rim = Image.new('RGBA', (width, height), (168, 168, 168, 0))
        rim.putalpha(dilated)
        rim.alpha_composite(img)
        return rim
    return img


def render_tank_icons(
    client_dir: Path,
    icon_stem: str,
    parts: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
    *,
    pad_big: float | None = None,
    pad_small: float | None = None,
) -> dict[str, Path]:
    """Render and install Blitz BigTankIcons (128/256) and SmallTankIcons (64x32 / 128x64) WebP DVPLs."""
    import io
    from PIL import Image
    from .. import dvpl

    big_dir = _materialize_dir(Path(client_dir) / 'Data/Gfx/UI/BigTankIcons')
    small_dir = _materialize_dir(Path(client_dir) / 'Data/Gfx/UI/BattleScreenHUD/SmallTankIcons')

    # Carousel icon: steep top-down front-left 3/4 view matching native Blitz BigTankIcons
    big2x = _rasterize_tank_view(parts, 256, 256, yaw_deg=42.0, pitch_deg=44.0, silhouette=False, pad_override=pad_big)
    big1x = big2x.resize((128, 128), Image.LANCZOS)

    # Battle HUD icon: right-facing dark side silhouette with light rim matching native Blitz
    small2x = _rasterize_tank_view(parts, 128, 64, yaw_deg=-90.0, pitch_deg=2.0, silhouette=True, pad_override=pad_small)
    small1x = small2x.resize((64, 32), Image.LANCZOS)

    written: dict[str, Path] = {}
    for key, path, img in (
        ('big_2x', big_dir / f'{icon_stem}@2x.packed.webp.dvpl', big2x),
        ('big_1x', big_dir / f'{icon_stem}.packed.webp.dvpl', big1x),
        ('small_2x', small_dir / f'{icon_stem}@2x.packed.webp.dvpl', small2x),
        ('small_1x', small_dir / f'{icon_stem}.packed.webp.dvpl', small1x),
    ):
        buf = io.BytesIO()
        img.save(buf, format='WEBP', lossless=True)
        atomic_write(path, dvpl.encode(buf.getvalue()), replace_symlink=True)
        written[key] = path
    return written

