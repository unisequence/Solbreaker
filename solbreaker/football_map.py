"""Build a large War Thunder-inspired industrial Tank Football arena with curved half-pipe ramps and 2K textures.

Run python -m solbreaker.football_map <lab-root>
Coordinates below are DAVA X,Z,height (field along Z from -148 to +148, X from -92 to +92).
"""
import base64
from functools import lru_cache
import gzip
import io
import json
import math
from pathlib import Path
import struct
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import proving_ground_map as maps
from .lobbymap import BUNDLE as PLAZA
from .sense_leakage.attachment_assets import install_models
from .sense_leakage.vfx_assets import Mesh, build_model

KEY = 'solbreaker_football'
MAP_ID = 110
DESCRIPTOR = 'private/solbreaker_football.json'
BALL_MODEL = 62050
GOAL_VFX_MODEL = 62051
HIT_VFX_MODEL = 62052

# Large War Thunder-scale arena (184 m x 296 m) with curved concrete quarter-pipe ramps.
FIELD_HALF_X = 92.0
FIELD_HALF_Z = 148.0
CORNER_CUT = 24.0
RAMP_RADIUS = 6.5
GOAL_HALF_W = 20.0
GOAL_HEIGHT = 13.5
GOAL_DEPTH = 14.0
WALL_HEIGHT = 15.0
BALL_RADIUS = 4.2

# Well-spaced formation spawns for up to 7v7 across the 296 m pitch (Team 1 defends -Z, Team 2 defends +Z).
SPAWNS = (
    ((0., -52.), (-24., -74.), (24., -74.), (0., -106.), (-44., -94.), (44., -94.), (0., -32.)),
    ((0., 52.), (24., 74.), (-24., 74.), (0., 106.), (44., 94.), (-44., 94.), (0., 32.)),
)

# Crisp industrial daylight atmosphere: warm directional sun + clear horizon sky
# with fog pushed well beyond the 296 m pitch so both goals and trusses read cleanly.
STADIUM_ATMOSPHERE = {
    'fog_start': 340.0,
    'fog_end': 1050.0,
    'fog_limit': 0.36,
    'fog_color': (0.62, 0.67, 0.72, 1.0),
    'fog_sky': (0.56, 0.64, 0.72, 1.0),
    'fog_sun': (0.82, 0.78, 0.70, 1.0),
    'light_color': (1.00, 0.96, 0.88, 1.0),
    'ambient_color': (0.46, 0.50, 0.56, 1.0),
    'drop_sky': False,
}

EXTERIOR_HEIGHT = 29.0
NET_HEIGHT = 60.0

# Native Rudniki scenery stands on raised terraces beyond the stadium bowl
# so the open-arch roof frames real industrial towers, power poles, trees, and aircraft.
STADIUM_PROPS = (
    # Industrial watchtowers & mine towers peeking above the concrete galleries
    ('bld_rd_watch_tower.sc2', -128.0, -110.0, False, EXTERIOR_HEIGHT),
    ('bld_rd_watch_tower.sc2', 128.0, 110.0, False, EXTERIOR_HEIGHT),
    ('bld_rd_watch_tower.sc2', -128.0, 110.0, False, EXTERIOR_HEIGHT),
    ('bld_rd_watch_tower.sc2', 128.0, -110.0, False, EXTERIOR_HEIGHT),
    ('bld_rd_mine_tower.sc2', -144.0, 0.0, False, EXTERIOR_HEIGHT),
    ('bld_rd_mine_tower.sc2', 144.0, 0.0, False, EXTERIOR_HEIGHT),
    ('bld_rd_mine_shaft.sc2', -64.0, -196.0, False, EXTERIOR_HEIGHT),
    ('bld_rd_mine_shaft.sc2', 64.0, 196.0, False, EXTERIOR_HEIGHT),
    # Power poles flanking the outer stadium ring
    ('env_13_electropole.sc2', -126.0, -56.0, False, EXTERIOR_HEIGHT),
    ('env_13_electropole.sc2', -126.0, 56.0, False, EXTERIOR_HEIGHT),
    ('env_13_electropole.sc2', 126.0, -56.0, False, EXTERIOR_HEIGHT),
    ('env_13_electropole.sc2', 126.0, 56.0, False, EXTERIOR_HEIGHT),
    ('env_13_electropole.sc2', -44.0, -188.0, False, EXTERIOR_HEIGHT),
    ('env_13_electropole.sc2', 44.0, -188.0, False, EXTERIOR_HEIGHT),
    ('env_13_electropole.sc2', -44.0, 188.0, False, EXTERIOR_HEIGHT),
    ('env_13_electropole.sc2', 44.0, 188.0, False, EXTERIOR_HEIGHT),
    # Outer tree line visible through the roof arches & behind the corner towers
    ('tree_04.sc2', -138.0, -162.0, False, EXTERIOR_HEIGHT),
    ('tree_k1.sc2', -146.0, -82.0, False, EXTERIOR_HEIGHT),
    ('tree_k2.sc2', -142.0, 82.0, False, EXTERIOR_HEIGHT),
    ('tree_04.sc2', -138.0, 162.0, False, EXTERIOR_HEIGHT),
    ('tree_k1.sc2', 138.0, -162.0, False, EXTERIOR_HEIGHT),
    ('tree_k2.sc2', 146.0, -82.0, False, EXTERIOR_HEIGHT),
    ('tree_04.sc2', 142.0, 82.0, False, EXTERIOR_HEIGHT),
    ('tree_k1.sc2', 138.0, 162.0, False, EXTERIOR_HEIGHT),
    ('tree_k2.sc2', -92.0, -198.0, False, EXTERIOR_HEIGHT),
    ('tree_04.sc2', 92.0, -198.0, False, EXTERIOR_HEIGHT),
    ('tree_k1.sc2', -92.0, 198.0, False, EXTERIOR_HEIGHT),
    ('tree_k2.sc2', 92.0, 198.0, False, EXTERIOR_HEIGHT),
    # Distant high-altitude aircraft crossing the open stadium sky
    ('env_rd_plane_03.sc2', -110.0, 120.0, False, 35.0),
    ('env_rd_plane_03_1.sc2', 135.0, -140.0, False, 48.0),
)

ARENA = maps.AuthoredMap(
    KEY, MAP_ID, DESCRIPTOR, SPAWNS, public=True,
    bounds=(-190, -190, 190, 190),
    landscape_bbox=(-256, -256, 0, 256, 256, 100),
    texture_prefix=KEY, compact=True,
)


def _encode_pvr(im: Image.Image) -> bytes:
    """Encode a square RGBA Pillow image as uncompressed RGBA8888 PVRv3 with mipmaps."""
    im = im.convert('RGBA')
    size = im.width
    if im.height != size or (size & (size - 1)) != 0:
        raise ValueError(f'PVR texture must be square power-of-two, got {im.size}')
    header = struct.pack('<4sI8s9I', b'PVR\x03', 0, b'rgba\x08\x08\x08\x08', 0, 0,
                         size, size, 1, 1, 1, size.bit_length(), 0)
    levels = []
    while True:
        levels.append(im.tobytes())
        if size == 1:
            return header + b''.join(levels)
        size //= 2
        im = im.resize((size, size), Image.Resampling.BOX)


def _smooth_noise(h: int, w: int, grid: int, rng: np.random.Generator) -> np.ndarray:
    """Generate smooth bicubic-interpolated 2D noise in [-1, 1] without any blocky artifacts."""
    raw = rng.uniform(0.0, 255.0, (grid, grid)).astype(np.uint8)
    im = Image.fromarray(raw, mode='L').resize((w, h), Image.Resampling.BICUBIC)
    return (np.asarray(im, dtype=np.float32) / 127.5) - 1.0


def _load_font(size: int):
    for path in (
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
        '/usr/share/fonts/TTF/DejaVuSans-Bold.ttf',
        '/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf',
    ):
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _pitch_pvr() -> bytes:
    """Sharp 2048x2048 weathered olive-khaki turf with crisp chalk lines and baked roof truss shadows."""
    W, H = 2048, 2048
    rng = np.random.default_rng(2018)

    # Four smooth multi-octave grass/soil scales + crisp full-res blade micro-grain
    n_broad = _smooth_noise(H, W, 20, rng)
    n_med = _smooth_noise(H, W, 96, rng)
    n_fine = _smooth_noise(H, W, 512, rng)
    n_grain = rng.normal(0.0, 0.030, (H, W)).astype(np.float32)

    y_idx = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    x_idx = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]

    # 22 mowed grass stripes along the 296 m pitch — richer sunlit turf contrast
    stripe = (np.floor(y_idx * 22.0).astype(int) % 2)[..., None]
    light_grass = np.array([0.40, 0.50, 0.22], dtype=np.float32)
    dark_grass = np.array([0.31, 0.41, 0.17], dtype=np.float32)
    dry_soil = np.array([0.46, 0.41, 0.25], dtype=np.float32)
    mud_col = np.array([0.27, 0.23, 0.16], dtype=np.float32)

    rgb = np.where(stripe == 0, light_grass, dark_grass)
    dry_mask = np.clip((n_broad * 0.55 + n_med * 0.45) * 0.45 + 0.16, 0.0, 0.55)[..., None]
    rgb = rgb * (1.0 - dry_mask * 0.55) + dry_soil * (dry_mask * 0.55)
    rgb += (n_fine * 0.042 + n_grain)[..., None]

    # Worn mud/dirt patches in both goalmouths, penalty boxes and center kickoff zone
    for gx, gy, sx, sy, strength in (
        (0.50, 0.045, 0.14, 0.045, 0.50),
        (0.50, 0.955, 0.14, 0.045, 0.50),
        (0.50, 0.500, 0.068, 0.040, 0.26),
        (0.32, 0.340, 0.08, 0.08, 0.16),
        (0.68, 0.660, 0.08, 0.08, 0.16),
    ):
        patch = np.exp(-((x_idx - gx) / sx) ** 2 - ((y_idx - gy) / sy) ** 2)
        patch = np.clip(patch * (0.75 + 0.45 * n_med), 0.0, 1.0)[..., None]
        rgb = rgb * (1.0 - strength * patch) + mud_col * (strength * patch)

    # Subtle tank-track dirt lines along the midfield approaches
    for tx in (0.485, 0.515):
        rut = np.exp(-((x_idx - tx) / 0.006) ** 2) * np.exp(-((y_idx - 0.5) / 0.24) ** 2)
        rut = np.clip(rut * (0.6 + 0.5 * n_fine), 0.0, 1.0)[..., None]
        rgb = rgb * (1.0 - 0.24 * rut) + mud_col * (0.24 * rut)

    # Crisp weathered chalk pitch lines (drawn inside the inner toe of the curved concrete ramps)
    chalk_im = Image.new('L', (W, H), 0)
    draw = ImageDraw.Draw(chalk_im)
    lw = 12
    mx = int(round((RAMP_RADIUS + 2.5) / (2 * FIELD_HALF_X) * W))
    my = int(round((RAMP_RADIUS + 2.5) / (2 * FIELD_HALF_Z) * H))
    draw.rectangle((mx, my, W - mx, H - my), outline=255, width=lw)
    draw.line((mx, H // 2, W - mx, H // 2), fill=255, width=lw)
    rx = int(round(22.0 / (2 * FIELD_HALF_X) * W))
    ry = int(round(22.0 / (2 * FIELD_HALF_Z) * H))
    draw.ellipse((W // 2 - rx, H // 2 - ry, W // 2 + rx, H // 2 + ry), outline=255, width=lw)
    draw.ellipse((W // 2 - 18, H // 2 - 14, W // 2 + 18, H // 2 + 14), fill=255)

    pen_w = int(round(86.0 / (2 * FIELD_HALF_X) * W))
    pen_d = int(round(40.0 / (2 * FIELD_HALF_Z) * H))
    box_w = int(round(44.0 / (2 * FIELD_HALF_X) * W))
    box_d = int(round(16.0 / (2 * FIELD_HALF_Z) * H))
    spot_d = int(round(28.0 / (2 * FIELD_HALF_Z) * H))
    arc_rx = int(round(16.0 / (2 * FIELD_HALF_X) * W))
    arc_ry = int(round(16.0 / (2 * FIELD_HALF_Z) * H))

    draw.rectangle((W // 2 - pen_w // 2, my, W // 2 + pen_w // 2, my + pen_d), outline=255, width=lw)
    draw.rectangle((W // 2 - box_w // 2, my, W // 2 + box_w // 2, my + box_d), outline=255, width=lw)
    draw.ellipse((W // 2 - 12, my + spot_d - 10, W // 2 + 12, my + spot_d + 10), fill=255)
    draw.arc((W // 2 - arc_rx, my + spot_d - arc_ry, W // 2 + arc_rx, my + spot_d + arc_ry),
             start=38, end=142, fill=255, width=lw)

    draw.rectangle((W // 2 - pen_w // 2, H - my - pen_d, W // 2 + pen_w // 2, H - my), outline=255, width=lw)
    draw.rectangle((W // 2 - box_w // 2, H - my - box_d, W // 2 + box_w // 2, H - my), outline=255, width=lw)
    draw.ellipse((W // 2 - 12, H - my - spot_d - 10, W // 2 + 12, H - my - spot_d + 10), fill=255)
    draw.arc((W // 2 - arc_rx, H - my - spot_d - arc_ry, W // 2 + arc_rx, H - my - spot_d + arc_ry),
             start=218, end=322, fill=255, width=lw)

    chalk_im = chalk_im.filter(ImageFilter.GaussianBlur(radius=0.8))
    chalk = (np.asarray(chalk_im, dtype=np.float32) / 255.0) * np.clip(0.80 + 0.25 * n_fine, 0.42, 0.94)
    chalk_col = np.array([0.85, 0.84, 0.78], dtype=np.float32)
    rgb = rgb * (1.0 - chalk[..., None]) + chalk_col * chalk[..., None]

    # Baked stadium shadows: perimeter wall shadow + diagonal overhead steel truss shadows
    sh_im = Image.new('L', (W, H), 255)
    sh = ImageDraw.Draw(sh_im)
    sh.rectangle((0, 0, int(W * 0.13), H), fill=158)
    sh.rectangle((int(W * 0.92), 0, W, H), fill=195)
    sh.rectangle((0, 0, W, int(H * 0.06)), fill=175)
    sh.rectangle((0, int(H * 0.94), W, H), fill=175)
    for base_y in range(-320, H + 320, 280):
        sh.line((0, base_y, int(W * 0.54), base_y + 340), fill=160, width=18)
        sh.line((0, base_y + 44, int(W * 0.50), base_y + 384), fill=180, width=9)
        for k in range(0, 6):
            x0 = int(k * W * 0.085)
            y0 = base_y + int(k * 52)
            sh.line((x0, y0, x0 + 100, y0 + 68), fill=188, width=7)
    sh_im = sh_im.filter(ImageFilter.GaussianBlur(radius=14.0))
    shadow = (np.asarray(sh_im, dtype=np.float32) / 255.0)[..., None]
    lit_rgb = rgb * shadow + rgb * (1.0 - shadow) * np.array([0.36, 0.40, 0.48], dtype=np.float32)

    im = Image.fromarray(np.uint8(np.clip(lit_rgb * 255.0, 0, 255)), mode='RGB')
    return _encode_pvr(im)


def _concrete_pvr() -> bytes:
    """Crisp 1024x1024 weathered brutalist concrete with sharp formwork seams, grit and rain streaks."""
    W, H = 1024, 1024
    rng = np.random.default_rng(3344)
    n1 = _smooth_noise(H, W, 16, rng)
    n2 = _smooth_noise(H, W, 80, rng)
    n3 = _smooth_noise(H, W, 320, rng)
    grit = rng.normal(0.0, 0.024, (H, W)).astype(np.float32)

    streaks = _smooth_noise(H, W, 96, rng)
    streaks = Image.fromarray(np.uint8(np.clip((streaks + 1.0) * 127.5, 0, 255)), mode='L')
    streaks = streaks.resize((W, 32), Image.Resampling.BILINEAR).resize((W, H), Image.Resampling.BICUBIC)
    streak_arr = (np.asarray(streaks, dtype=np.float32) / 255.0) - 0.5

    y = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    base = 0.50 + 0.055 * n1 + 0.032 * n2 + 0.022 * n3 + grit - 0.085 * np.clip(streak_arr, 0.0, 1.0) * (1.0 - y * 0.55)
    base *= (0.76 + 0.24 * np.clip((1.0 - y) * 3.8, 0.0, 1.0))
    base *= (0.86 + 0.14 * np.clip(y * 8.0, 0.0, 1.0))

    rgb = np.stack((base * 0.99, base * 1.00, base * 0.96), axis=-1)
    im = Image.fromarray(np.uint8(np.clip(rgb * 255.0, 0, 255)), mode='RGB')
    draw = ImageDraw.Draw(im)

    # Sharp concrete formwork panel seams & tie-rod dimples (no blur!)
    for sx in (0, 256, 512, 768):
        draw.line((sx, 0, sx, H), fill=(70, 72, 69), width=3)
        draw.line((sx + 3, 0, sx + 3, H), fill=(150, 152, 146), width=2)
    for sy in (256, 512, 768):
        draw.line((0, sy, W, sy), fill=(74, 76, 73), width=3)
    for sy in (128, 384, 640, 896):
        for sx in range(64, W, 128):
            draw.ellipse((sx - 4, sy - 4, sx + 4, sy + 4), fill=(64, 66, 64))

    return _encode_pvr(im)


def _stands_pvr() -> bytes:
    """Crisp 1024x1024 industrial concrete stadium gallery with sharp recessed bays and buttresses."""
    W, H = 1024, 1024
    rng = np.random.default_rng(7711)
    n1 = _smooth_noise(H, W, 20, rng)
    n2 = _smooth_noise(H, W, 96, rng)
    grit = rng.normal(0.0, 0.018, (H, W)).astype(np.float32)
    y = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]

    val = 0.37 + 0.05 * n1 + 0.025 * n2 + grit
    val *= (0.76 + 0.24 * (1.0 - y * 0.5))
    rgb = np.stack((val * 0.98, val * 1.00, val * 0.97), axis=-1)
    im = Image.fromarray(np.uint8(np.clip(rgb * 255.0, 0, 255)), mode='RGB')
    draw = ImageDraw.Draw(im)

    for y0, y1, has_lit_slit in ((76, 252, True), (368, 572, True), (688, 876, False)):
        draw.rectangle((0, y0 - 26, W, y0), fill=(118, 120, 116))
        draw.line((0, y0 - 26, W, y0 - 26), fill=(144, 146, 140), width=3)
        draw.rectangle((0, y0, W, y1), fill=(30, 34, 38))
        for ry in range(y0 + 36, y1 - 16, 36):
            draw.line((0, ry, W, ry), fill=(48, 52, 57), width=6)
        if has_lit_slit:
            for wx in (88, 344, 600, 856):
                draw.rectangle((wx, y0 + 32, wx + 86, y0 + 72), fill=(182, 190, 196))
        draw.rectangle((0, y1, W, y1 + 24), fill=(106, 108, 104))

    for px in (0, 256, 512, 768):
        draw.rectangle((px, 0, px + 46, H), fill=(94, 97, 94))
        draw.line((px + 46, 0, px + 46, H), fill=(52, 54, 52), width=5)

    return _encode_pvr(im)


def _banner_pvr() -> bytes:
    """Crisp 1024x1024 weathered industrial canvas banner (drawn 2048x576 to match wide banner aspect)."""
    W, H = 2048, 576
    rng = np.random.default_rng(5511)
    n1 = _smooth_noise(H, W, 24, rng)
    n2 = _smooth_noise(H, W, 128, rng)

    x = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
    folds = 0.042 * np.sin(x * 2.0 * math.pi * 11.0) + 0.022 * np.sin(x * 2.0 * math.pi * 23.0)
    bg = np.zeros((H, W, 3), dtype=np.float32)
    bg[..., 0] = 0.16 + 0.04 * n1 + 0.02 * n2 + folds
    bg[..., 1] = 0.19 + 0.04 * n1 + 0.02 * n2 + folds
    bg[..., 2] = 0.23 + 0.04 * n1 + 0.02 * n2 + folds
    im = Image.fromarray(np.uint8(np.clip(bg * 255.0, 0, 255)), mode='RGB')
    draw = ImageDraw.Draw(im)

    draw.polygon([(40, H - 36), (220, H - 36), (330, 36), (150, 36)], fill=(178, 86, 36))
    draw.polygon([(W - 330, H - 36), (W - 150, H - 36), (W - 40, 36), (W - 220, 36)], fill=(54, 108, 152))
    draw.rectangle((20, 20, W - 20, H - 20), outline=(192, 182, 156), width=12)

    font_big = _load_font(208)
    font_sub = _load_font(84)
    draw.text((W // 2, 236), 'SOLBREAKER', fill=(230, 224, 208), font=font_big, anchor='mm')
    draw.text((W // 2, 436), 'TANK FOOTBALL ARENA', fill=(218, 152, 66), font=font_sub, anchor='mm')

    arr = np.asarray(im, dtype=np.float32) / 255.0
    arr *= np.clip(0.92 + 0.09 * n2[..., None] + folds[..., None], 0.74, 1.05)
    im = Image.fromarray(np.uint8(np.clip(arr * 255.0, 0, 255)), mode='RGB')
    im = im.resize((1024, 1024), Image.Resampling.LANCZOS)
    return _encode_pvr(im)


def _net_pvr() -> bytes:
    """256x256 alpha-tested industrial wire/rope goal net with clean wide mesh spacing."""
    W, H = 256, 256
    im = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    step = 42
    cord = (214, 216, 208, 255)
    for offset in range(-H, W + H, step):
        draw.line((offset, 0, offset + H, H), fill=cord, width=5)
        draw.line((offset, H, offset + H, 0), fill=cord, width=5)
    return _encode_pvr(im)


class StadiumScene:
    def __init__(self):
        self.objects = []
        self.groups = {}

    def quad(self, corners, *, kind='wall', solid=True, color=(1., 1., 1., 1.), uvs=None):
        group = self.groups.get((kind, solid))
        if group is None or len(group['vertices']) >= 40000:
            group = dict(
                name=f'fb_{kind}_{len(self.objects)}',
                vertices=[], triangles=[],
                color=(1, 1, 1, 1), vertex_colors=[], baked_light=True,
                solid=solid, uv=[], water=False,
            )
            tex_map = {
                'pitch': (f'landscape/{KEY}_pitch.tex', False, True),
                'wall': (f'landscape/{KEY}_concrete.tex', False, True),
                'ramp': (f'landscape/{KEY}_concrete.tex', False, True),
                'stands': (f'landscape/{KEY}_stands.tex', False, False),
                'banner': (f'landscape/{KEY}_banner.tex', False, False),
                'goal': (f'landscape/{KEY}_net.tex', True, False),
            }
            if kind == 'containment':
                group['collision_only'] = True
            if kind in tex_map:
                group['tile_texture'], alpha_test, shadow_recv = tex_map[kind]
                if alpha_test:
                    group['alpha_test'] = True
                if shadow_recv:
                    group['shadow_receiver'] = True
            self.groups[kind, solid] = group
            self.objects.append(group)
        start = len(group['vertices'])
        group['vertices'].extend(corners)
        group['triangles'].extend(((start, start + 1, start + 2), (start, start + 2, start + 3)))
        for _ in corners:
            group['vertex_colors'].append(color)
        if uvs is not None:
            group['uv'].extend(uvs)
        else:
            group['uv'].extend(((0., 0.), (1., 0.), (1., 1.), (0., 1.)))

    def plane(self, a, b, d, *, step=8.0, uv_scale=None, **options):
        u, v = math.dist(a, b), math.dist(a, d)
        if u < 1e-4 or v < 1e-4:
            return
        def steps(length):
            return [n * step / length for n in range(math.ceil(length / step - 1e-6))] + [1.]
        def point(s, t):
            return tuple(x + (y - x) * s + (z - x) * t for x, y, z in zip(a, b, d))
        us, vs = steps(u), steps(v)
        for i, j in zip(us, us[1:]):
            for k, l in zip(vs, vs[1:]):
                if uv_scale is not None:
                    su, sv = uv_scale
                    uvs = (
                        (i * u / su, 1.0 - k * v / sv),
                        (j * u / su, 1.0 - k * v / sv),
                        (j * u / su, 1.0 - l * v / sv),
                        (i * u / su, 1.0 - l * v / sv),
                    )
                else:
                    uvs = None
                self.quad((point(i, k), point(j, k), point(j, l), point(i, l)), uvs=uvs, **options)

    def wall(self, a, b, top, bottom=0., *, step=10.0, color=(1., 1., 1., 1.),
             kind='wall', solid=True, uv_scale=(14.0, 12.0)):
        self.plane((*a, bottom), (*b, bottom), (*a, top),
                   step=step, color=color, kind=kind, solid=solid, uv_scale=uv_scale)

    def perimeter_wall(self, a, b, bottom, color):
        self.wall(a, b, WALL_HEIGHT, bottom, color=color)
        # A jump on the lip of a bank can carry the hull over the stands.
        # Extend only the collision mesh, leaving the view through the trusses open.
        self.wall(a, b, NET_HEIGHT, WALL_HEIGHT, kind='containment', uv_scale=None)

    def curved_bank(self, a, b, *, radius=RAMP_RADIUS, segs=6, miter_a=True, miter_b=True,
                    color=(0.88, 0.89, 0.87, 1.0)):
        """Solid 6-segment curved quarter-pipe concrete ramp (tanks can drive up, launch & flip!)."""
        dx, dz = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dz)
        if length < 1e-4:
            return
        tx, tz = dx / length, dz / length
        # For CW perimeter order, right-hand normal (+tz, -tx) points strictly INWARD toward pitch center.
        nx, nz = tz, -tx
        tan225 = math.sqrt(2.0) - 1.0  # Exact miter pullback for 45-degree arena corners

        def strip_pts(theta):
            d = radius * (1.0 - math.sin(theta))
            h = 0.02 + radius * (1.0 - math.cos(theta))
            ma = (d * tan225) if miter_a else 0.0
            mb = (d * tan225) if miter_b else 0.0
            pa = (a[0] + nx * d + tx * ma, a[1] + nz * d + tz * ma, h)
            pb = (b[0] + nx * d - tx * mb, b[1] + nz * d - tz * mb, h)
            return pa, pb

        u_steps = max(1, math.ceil(length / 10.0))
        arc_len = (0.5 * math.pi * radius) / segs
        for s in range(segs):
            t0 = (s / segs) * (0.5 * math.pi)
            t1 = ((s + 1) / segs) * (0.5 * math.pi)
            a0, b0 = strip_pts(t0)
            a1, b1 = strip_pts(t1)
            # Subtle vertical shading along the curve (brighter on horizontal toe, darker near vertical lip)
            shade = 0.96 - 0.14 * (s / segs)
            col = (color[0] * shade, color[1] * shade, color[2] * shade, color[3])
            v0 = 1.0 - (s * arc_len) / 8.0
            v1 = 1.0 - ((s + 1) * arc_len) / 8.0
            for i in range(u_steps):
                u0, u1 = i / u_steps, (i + 1) / u_steps
                p00 = tuple(x + (y - x) * u0 for x, y in zip(a0, b0))
                p10 = tuple(x + (y - x) * u1 for x, y in zip(a0, b0))
                p11 = tuple(x + (y - x) * u1 for x, y in zip(a1, b1))
                p01 = tuple(x + (y - x) * u0 for x, y in zip(a1, b1))
                uvs = ((u0 * length / 12.0, v0), (u1 * length / 12.0, v0),
                       (u1 * length / 12.0, v1), (u0 * length / 12.0, v1))
                self.quad((p00, p10, p11, p01), kind='ramp', solid=True, color=col, uvs=uvs)

    def box(self, x, z, X, Z, h, bottom=0., *, color=(0.24, 0.26, 0.28, 1.0),
            kind='struct', solid=True, top_color=None, uv_scale=None):
        pts = [(x, z), (X, z), (X, Z), (x, Z), (x, z)]
        for a, b in zip(pts, pts[1:]):
            self.wall(a, b, h, bottom, step=16.0, color=color, kind=kind, solid=solid, uv_scale=uv_scale)
        tc = top_color if top_color is not None else color
        self.plane((x, z, h), (X, z, h), (x, Z, h), step=16.0, color=tc, kind=kind, solid=solid, uv_scale=uv_scale)

    def cylinder(self, p0, p1, radius, *, segs=8, color=(0.20, 0.22, 0.24, 1.0), kind='struct', solid=False):
        dx, dy, dz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        if length < 1e-4:
            return
        ax, ay, az = dx / length, dy / length, dz / length
        ref = (1.0, 0.0, 0.0) if abs(ax) < 0.8 else (0.0, 1.0, 0.0)
        ux = ay * ref[2] - az * ref[1]
        uy = az * ref[0] - ax * ref[2]
        uz = ax * ref[1] - ay * ref[0]
        ul = math.sqrt(ux * ux + uy * uy + uz * uz)
        ux, uy, uz = ux / ul, uy / ul, uz / ul
        vx = ay * uz - az * uy
        vy = az * ux - ax * uz
        vz = ax * uy - ay * ux

        ring0, ring1 = [], []
        for i in range(segs):
            ang = 2.0 * math.pi * i / segs
            ca, sa = math.cos(ang), math.sin(ang)
            rx = (ux * ca + vx * sa) * radius
            ry = (uy * ca + vy * sa) * radius
            rz = (uz * ca + vz * sa) * radius
            ring0.append((p0[0] + rx, p0[1] + ry, p0[2] + rz))
            ring1.append((p1[0] + rx, p1[1] + ry, p1[2] + rz))

        for i in range(segs):
            j = (i + 1) % segs
            a, b, c, d = ring0[i], ring0[j], ring1[j], ring1[i]
            mid_x = (a[0] + b[0]) * 0.5 - p0[0]
            mid_y = (a[1] + b[1]) * 0.5 - p0[1]
            mid_z = (a[2] + b[2]) * 0.5 - p0[2]
            e1 = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
            e2 = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
            nx = e1[1] * e2[2] - e1[2] * e2[1]
            ny = e1[2] * e2[0] - e1[0] * e2[2]
            nz = e1[0] * e2[1] - e1[1] * e2[0]
            shade = 0.76 + 0.24 * max(0.0, (mid_z / max(radius, 1e-4)) * 0.5 + 0.5)
            shaded = (color[0] * shade, color[1] * shade, color[2] * shade, color[3])
            if nx * mid_x + ny * mid_y + nz * mid_z >= 0.0:
                self.quad((a, b, c, d), kind=kind, solid=solid, color=shaded)
            else:
                self.quad((a, d, c, b), kind=kind, solid=solid, color=shaded)

    def arch_truss(self, p_start, p_end, base_h, rise, *, bays=10, chord_r=0.58, web_r=0.34,
                   color=(0.15, 0.17, 0.19, 1.0)):
        """3D open-steel parabolic arch lattice truss spanning the arena roof."""
        x0, z0 = p_start
        x1, z1 = p_end
        low, high = [], []
        for i in range(bays + 1):
            t = i / bays
            x = x0 + (x1 - x0) * t
            z = z0 + (z1 - z0) * t
            arch = 4.0 * t * (1.0 - t)
            low.append((x, z, base_h))
            high.append((x, z, base_h + 2.6 + rise * arch))
        for i in range(bays):
            self.cylinder(low[i], low[i + 1], chord_r, segs=6, color=color)
            self.cylinder(high[i], high[i + 1], chord_r, segs=6, color=color)
            self.cylinder(low[i], high[i], web_r, segs=6, color=color)
            if i % 2 == 0:
                self.cylinder(low[i], high[i + 1], web_r, segs=6, color=color)
            else:
                self.cylinder(high[i], low[i + 1], web_r, segs=6, color=color)
        self.cylinder(low[-1], high[-1], web_r, segs=6, color=color)
        return low, high

    def build(self):
        hx, hz, cut = FIELD_HALF_X, FIELD_HALF_Z, CORNER_CUT
        gw, gh, gd = GOAL_HALF_W, GOAL_HEIGHT, GOAL_DEPTH
        ramp_h = RAMP_RADIUS
        rail_h = ramp_h + 0.95
        top_h = WALL_HEIGHT

        # 0) Outer stadium ground skirt (muted concrete/earth apron outside the bowl)
        self.plane((-250., -250., -0.25), (250., -250., -0.25), (-250., 250., -0.25),
                   step=50.0, kind='wall', solid=False, color=(0.46, 0.48, 0.42, 1.0),
                   uv_scale=(24.0, 24.0))

        # Match the feet of the exterior models to the visible ground.
        for x, z, X, Z in ((-178., -180., -113., 180.), (113., -180., 178., 180.),
                           (-178., -235., 178., -180.), (-178., 180., 178., 235.)):
            self.box(x, z, X, Z, EXTERIOR_HEIGHT, color=(0.35, 0.35, 0.33, 1.0),
                     top_color=(0.35, 0.40, 0.26, 1.0), solid=False)
        self.plane((-hx, -hz, NET_HEIGHT), (-hx, hz, NET_HEIGHT), (hx, -hz, NET_HEIGHT),
                   step=20., kind='containment', solid=True)

        # 1) Crisp 2048x2048 olive-khaki turf with SHADOW_RECEIVER
        nx, nz = 14, 22
        for ix in range(nx):
            u0, u1 = ix / nx, (ix + 1) / nx
            x0, x1 = -hx + u0 * (2 * hx), -hx + u1 * (2 * hx)
            for iz in range(nz):
                v0, v1 = iz / nz, (iz + 1) / nz
                z0, z1 = -hz + v0 * (2 * hz), -hz + v1 * (2 * hz)
                self.quad(
                    ((x0, z0, 0.03), (x1, z0, 0.03), (x1, z1, 0.03), (x0, z1, 0.03)),
                    kind='pitch', solid=False, color=(1.0, 1.0, 1.0, 1.0),
                    uvs=((u0, v0), (u1, v0), (u1, v1), (u0, v1)),
                )
        for sign in (-1, 1):
            z0, z1 = sorted((sign * hz, sign * (hz + gd)))
            self.plane((-gw, z0, 0.03), (gw, z0, 0.03), (-gw, z1, 0.03),
                       step=5.0, kind='struct', solid=False, color=(0.28, 0.31, 0.20, 1.0))

        # 2) Solid curved quarter-pipe concrete perimeter bowl + yellow hazard rail + tall upper concrete walls
        conc_col = (0.92, 0.92, 0.90, 1.0)
        rail_col = (0.68, 0.56, 0.20, 1.0)
        steel_col = (0.17, 0.19, 0.21, 1.0)
        buttress_col = (0.38, 0.40, 0.39, 1.0)

        # East & West touchlines (CW order -> inward normals) with team-coded upper rails
        team1_col = (0.24, 0.50, 0.74, 1.0)
        team2_col = (0.78, 0.38, 0.16, 1.0)
        for side, z_start, z_end in ((1, hz - cut, -hz + cut), (-1, -hz + cut, hz - cut)):
            wx = side * hx
            self.curved_bank((wx, z_start), (wx, z_end), miter_a=True, miter_b=True)
            self.perimeter_wall((wx, z_start), (wx, z_end), ramp_h - 0.1, conc_col)
            rx = wx - side * 0.14
            # Split the bumper rail into Team 1 (-Z steel-blue), midfield yellow, Team 2 (+Z orange)
            for ra, rb, rcol in (
                (z_start, 24.0 if side > 0 else -24.0, team2_col if side > 0 else team1_col),
                (24.0 if side > 0 else -24.0, -24.0 if side > 0 else 24.0, rail_col),
                (-24.0 if side > 0 else 24.0, z_end, team1_col if side > 0 else team2_col),
            ):
                self.wall((rx, ra), (rx, rb), rail_h, ramp_h, color=rcol,
                          kind='struct', solid=False, uv_scale=None)
            for pz in range(-110, 111, 22):
                px0, px1 = (wx - 0.55, wx + 1.3) if side > 0 else (wx - 1.3, wx + 0.55)
                self.box(px0, pz - 1.1, px1, pz + 1.1, top_h + 0.5, rail_h,
                         color=buttress_col, kind='struct', solid=False)

        # Four 45-degree corner bevels with seamless mitered curved concrete ramps
        corners = (
            ((hx, -hz + cut), (hx - cut, -hz)),
            ((-hx + cut, -hz), (-hx, -hz + cut)),
            ((-hx, hz - cut), (-hx + cut, hz)),
            ((hx - cut, hz), (hx, hz - cut)),
        )
        for a, b in corners:
            self.curved_bank(a, b, miter_a=True, miter_b=True)
            self.perimeter_wall(a, b, ramp_h - 0.1, conc_col)
            dx, dz = b[0] - a[0], b[1] - a[1]
            l = math.hypot(dx, dz)
            nx_, nz_ = dz / l, -dx / l
            self.wall((a[0] + nx_ * 0.14, a[1] + nz_ * 0.14), (b[0] + nx_ * 0.14, b[1] + nz_ * 0.14),
                      rail_h, ramp_h, color=rail_col, kind='struct', solid=False, uv_scale=None)

        # South (-Z, Team 1 steel-blue) and North (+Z, Team 2 burnt-orange) end walls + curved banks + goals
        for sign, accent_col, net_tint in (
            (-1, (0.24, 0.46, 0.66, 1.0), (0.86, 0.90, 0.94, 1.0)),
            (1, (0.72, 0.36, 0.18, 1.0), (0.94, 0.88, 0.84, 1.0)),
        ):
            ez = sign * hz
            gz = sign * (hz + gd)
            if sign < 0:
                segs = (((hx - cut, ez), (gw, ez), True, False), ((-gw, ez), (-hx + cut, ez), False, True))
                over = ((gw, ez), (-gw, ez))
                goal_walls = (((gw, ez), (gw, gz)), ((gw, gz), (-gw, gz)), ((-gw, gz), (-gw, ez)))
            else:
                segs = (((-hx + cut, ez), (-gw, ez), True, False), ((gw, ez), (hx - cut, ez), False, True))
                over = ((-gw, ez), (gw, ez))
                goal_walls = (((-gw, ez), (-gw, gz)), ((-gw, gz), (gw, gz)), ((gw, gz), (gw, ez)))
            for a, b, ma, mb in segs:
                self.curved_bank(a, b, miter_a=ma, miter_b=mb)
                self.perimeter_wall(a, b, ramp_h - 0.1, conc_col)
                self.wall((a[0], a[1] - sign * 0.14), (b[0], b[1] - sign * 0.14),
                          rail_h + 0.25, ramp_h, color=accent_col, kind='struct', solid=False, uv_scale=None)
            self.perimeter_wall(*over, gh, conc_col)
            # Bold team-colored fascia beam right above the crossbar for instant long-range readability
            self.wall((over[0][0], over[0][1] - sign * 0.16), (over[1][0], over[1][1] - sign * 0.16),
                      gh + 1.35, gh + 0.15, color=accent_col, kind='struct', solid=False, uv_scale=None)

            # See-through wire/rope goal net
            for a, b in goal_walls:
                self.wall(a, b, gh, 0.0, step=5.0, color=net_tint, kind='goal', solid=True, uv_scale=(4.5, 4.5))
            z0, z1 = sorted((ez, gz))
            self.plane((-gw, z0, gh), (-gw, z1, gh), (gw, z0, gh),
                       step=5.0, color=net_tint, kind='goal', solid=True, uv_scale=(4.5, 4.5))

            # Cylindrical steel-white goalposts & crossbar + team base collars + rear steel stanchions
            post_col = (0.90, 0.90, 0.87, 1.0)
            post_r = 0.65
            self.cylinder((-gw, ez, 0.0), (-gw, ez, gh), post_r, segs=10, color=post_col, kind='struct', solid=True)
            self.cylinder((gw, ez, 0.0), (gw, ez, gh), post_r, segs=10, color=post_col, kind='struct', solid=True)
            self.cylinder((-gw, ez, 0.0), (-gw, ez, 2.4), post_r + 0.16, segs=10, color=accent_col, kind='struct', solid=False)
            self.cylinder((gw, ez, 0.0), (gw, ez, 2.4), post_r + 0.16, segs=10, color=accent_col, kind='struct', solid=False)
            self.cylinder((-gw - post_r * 0.7, ez, gh), (gw + post_r * 0.7, ez, gh),
                          post_r, segs=10, color=post_col, kind='struct', solid=True)
            for px in (-gw, gw):
                self.cylinder((px, ez, gh), (px, gz, gh * 0.88), 0.36, segs=6, color=steel_col)
                self.cylinder((px, gz, 0.0), (px, gz, gh * 0.88), 0.36, segs=6, color=steel_col)
                self.cylinder((px, ez, 0.2), (px, gz, gh * 0.88), 0.22, segs=6, color=steel_col)
            self.cylinder((-gw, gz, gh * 0.88), (gw, gz, gh * 0.88), 0.32, segs=6, color=steel_col)

            # Wide weathered hanging SOLBREAKER banner suspended above each goal
            bz = ez + sign * 2.5
            if sign > 0:
                self.quad(((-24.0, bz, 16.5), (24.0, bz, 16.5), (24.0, bz, 29.5), (-24.0, bz, 29.5)),
                          kind='banner', solid=False, color=(1.0, 1.0, 1.0, 1.0),
                          uvs=((0., 1.), (1., 1.), (1., 0.), (0., 0.)))
            else:
                self.quad(((24.0, bz, 16.5), (-24.0, bz, 16.5), (-24.0, bz, 29.5), (24.0, bz, 29.5)),
                          kind='banner', solid=False, color=(1.0, 1.0, 1.0, 1.0),
                          uvs=((0., 1.), (1., 1.), (1., 0.), (0., 0.)))
            for px in (-52.0, -34.0, 34.0, 52.0):
                if sign > 0:
                    self.quad(((px - 2.6, bz, 16.0), (px + 2.6, bz, 16.0),
                               (px + 2.6, bz, 31.0), (px - 2.6, bz, 31.0)),
                              kind='struct', solid=False, color=accent_col)
                else:
                    self.quad(((px + 2.6, bz, 16.0), (px - 2.6, bz, 16.0),
                               (px - 2.6, bz, 31.0), (px + 2.6, bz, 31.0)),
                              kind='struct', solid=False, color=accent_col)

        # Cap the open gap between the pitch walls and the recessed stands.
        # It is visible from above when jumping along a goal line.
        rim = ((hx, hz - cut), (hx - cut, hz), (-hx + cut, hz), (-hx, hz - cut),
               (-hx, -hz + cut), (-hx + cut, -hz), (hx - cut, -hz), (hx, -hz + cut))
        for a, b in zip(rim, rim[1:] + rim[:1]):
            outer_a, outer_b = ((x * 1.16, z * 1.14, top_h) for x, z in (a, b))
            self.quad(((*a, top_h), outer_a, outer_b, (*b, top_h)),
                      kind='struct', solid=False, color=buttress_col)

        # Close the sightline below the galleries, especially through the goal nets.
        for sign in (-1, 1):
            z = sign * (hz + gd + 2.5)
            self.wall((-sign * (hx + 14), z), (sign * (hx + 14), z),
                      top_h - 0.5, -0.5, color=conc_col, solid=False)
            x = sign * (hx + 3.0)
            self.wall((x, sign * (hz + 6)), (x, -sign * (hz + 6)),
                      top_h - 0.5, -0.5, color=conc_col, solid=False)

        # 3) Heavy brutalist concrete upper stadium galleries surrounding all 4 sides
        east_shade = (0.96, 0.96, 0.94, 1.0)
        west_shade = (0.78, 0.80, 0.84, 1.0)
        end_shade = (0.88, 0.89, 0.90, 1.0)

        self.box(hx + 3.0, -hz - 6, hx + 20.0, hz + 6, 33.5, top_h - 0.5,
                 color=east_shade, top_color=(0.30, 0.32, 0.31, 1.0),
                 kind='stands', solid=False, uv_scale=(28.0, 18.0))
        self.box(-hx - 20.0, -hz - 6, -hx - 3.0, hz + 6, 33.5, top_h - 0.5,
                 color=west_shade, top_color=(0.26, 0.28, 0.29, 1.0),
                 kind='stands', solid=False, uv_scale=(28.0, 18.0))
        self.box(-hx - 14, -hz - gd - 18.0, hx + 14, -hz - gd - 2.5, 30.5, top_h - 0.5,
                 color=end_shade, top_color=(0.28, 0.30, 0.30, 1.0),
                 kind='stands', solid=False, uv_scale=(28.0, 16.0))
        self.box(-hx - 14, hz + gd + 2.5, hx + 14, hz + gd + 18.0, 30.5, top_h - 0.5,
                 color=end_shade, top_color=(0.28, 0.30, 0.30, 1.0),
                 kind='stands', solid=False, uv_scale=(28.0, 16.0))

        # 4) Grand Open Steel Arch Lattice Roof Trusses + longitudinal purlins spanning the 184x296m arena
        for sign in (-1, 1):
            # Connect matching truss nodes. A fixed height leaves a floating
            # tie above the valley where the two arches meet at midfield.
            for x0, x1 in ((-hx - 5.0, 0.0), (0.0, hx + 5.0)):
                front, back = (self.arch_truss((x0, tz), (x1, tz), 30.5, 16.0, bays=8, color=steel_col)
                               for tz in (sign * (hz + 5.0), sign * (hz + 17.0)))
                for a, b in zip(front, back):
                    for node in ((4, 8) if x1 == 0.0 else (4,)):
                        self.cylinder(a[node], b[node], 0.38, segs=6, color=steel_col)

        lamp_strip_col = (0.96, 0.94, 0.84, 1.0)
        for sx in (-1, 1):
            tx = sx * (hx + 4.0)
            for z0, z1 in ((-144.0, -48.0), (-48.0, 48.0), (48.0, 144.0)):
                self.arch_truss((tx, z0), (tx, z1), 33.5, 15.0, bays=8, color=steel_col)
            self.cylinder((tx, -146.0, 33.5), (tx, 146.0, 33.5), 0.72, segs=6, color=steel_col)
            # Warm overhead stadium light banks mounted beneath the side truss chord
            for lz in (-104.0, -52.0, 0.0, 52.0, 104.0):
                self.box(tx - 1.2, lz - 5.0, tx + 1.2, lz + 5.0, 33.2, 31.8,
                         color=lamp_strip_col, kind='struct', solid=False)
            for bz in (-76.0, 0.0, 76.0):
                bx = sx * (hx + 2.2)
                if sx > 0:
                    self.quad(((bx, bz + 12.0, 17.5), (bx, bz - 12.0, 17.5),
                               (bx, bz - 12.0, 29.0), (bx, bz + 12.0, 29.0)),
                              kind='banner', solid=False, color=(0.95, 0.95, 0.95, 1.0),
                              uvs=((0., 1.), (1., 1.), (1., 0.), (0., 0.)))
                else:
                    self.quad(((bx, bz - 12.0, 17.5), (bx, bz + 12.0, 17.5),
                               (bx, bz + 12.0, 29.0), (bx, bz - 12.0, 29.0)),
                              kind='banner', solid=False, color=(0.95, 0.95, 0.95, 1.0),
                              uvs=((0., 1.), (1., 1.), (1., 0.), (0., 0.)))

        # 5) Four tall industrial lattice floodlight towers at the stadium corners
        lamp_col = (0.94, 0.95, 0.92, 1.0)
        for sx in (-1, 1):
            for sz in (-1, 1):
                tx, tz = sx * (hx + 14.0), sz * (hz + 14.0)
                for lx in (-2.0, 2.0):
                    for lz in (-2.0, 2.0):
                        self.cylinder((tx + lx, tz + lz, 24.0), (tx + lx * 0.65, tz + lz * 0.65, 62.0),
                                      0.35, segs=6, color=steel_col)
                for h_ring in (34.0, 44.0, 54.0, 62.0):
                    s = 2.0 - 0.70 * ((h_ring - 24.0) / 38.0)
                    pts = [(tx - s, tz - s, h_ring), (tx + s, tz - s, h_ring),
                           (tx + s, tz + s, h_ring), (tx - s, tz + s, h_ring)]
                    for i in range(4):
                        self.cylinder(pts[i], pts[(i + 1) % 4], 0.28, segs=6, color=steel_col)
                self.box(tx - 5.4, tz - 5.4, tx + 5.4, tz + 5.4, 68.0, 62.0,
                         color=steel_col, kind='struct', solid=False)
                self.quad(((tx - 5.4, tz - 5.4, 62.), (tx - 5.4, tz + 5.4, 62.),
                           (tx + 5.4, tz + 5.4, 62.), (tx + 5.4, tz - 5.4, 62.)),
                          kind='struct', solid=False, color=steel_col)
                fx = tx - sx * 5.6
                fz = tz - sz * 5.6
                if sx > 0:
                    self.quad(((fx, tz - 4.4, 62.8), (fx, tz + 4.4, 62.8),
                               (fx, tz + 4.4, 67.2), (fx, tz - 4.4, 67.2)),
                              kind='struct', solid=False, color=lamp_col)
                else:
                    self.quad(((fx, tz + 4.4, 62.8), (fx, tz - 4.4, 62.8),
                               (fx, tz - 4.4, 67.2), (fx, tz + 4.4, 67.2)),
                              kind='struct', solid=False, color=lamp_col)
                if sz > 0:
                    self.quad(((tx - 4.4, fz, 62.8), (tx + 4.4, fz, 62.8),
                               (tx + 4.4, fz, 67.2), (tx - 4.4, fz, 67.2)),
                              kind='struct', solid=False, color=lamp_col)
                else:
                    self.quad(((tx + 4.4, fz, 62.8), (tx - 4.4, fz, 62.8),
                               (tx - 4.4, fz, 67.2), (tx + 4.4, fz, 67.2)),
                              kind='struct', solid=False, color=lamp_col)

        return self.objects


def geometry():
    return StadiumScene().build()


def ball_model(radius=BALL_RADIUS):
    """Smooth weathered Truncated Icosahedron soccer ball (12 charcoal pentagons, 20 ivory hexagons, seams)."""
    phi = (1.0 + math.sqrt(5.0)) / 2.0
    raw_verts = [
        (-1, phi, 0), (1, phi, 0), (-1, -phi, 0), (1, -phi, 0),
        (0, -1, phi), (0, 1, phi), (0, -1, -phi), (0, 1, -phi),
        (phi, 0, -1), (phi, 0, 1), (-phi, 0, -1), (-phi, 0, 1),
    ]

    def norm(v):
        l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
        return (v[0] / l, v[1] / l, v[2] / l)

    def cross(a, b):
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

    def dot(a, b):
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

    def lerp_sphere(a, b, t):
        return norm((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t))

    V = [norm(v) for v in raw_verts]
    F = [
        (0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11),
        (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
        (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9),
        (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1),
    ]

    def trunc(u, v):
        return norm((2.0 * V[u][0] + V[v][0], 2.0 * V[u][1] + V[v][1], 2.0 * V[u][2] + V[v][2]))

    buckets = {'white': ([], [], []), 'black': ([], [], []), 'seam': ([], [], [])}

    def add_tri(bucket_name, a, b, c, center):
        e1 = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        e2 = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        if dot(cross(e1, e2), center) < 0.0:
            b, c = c, b
        pts, tris, norms = buckets[bucket_name]
        idx = len(pts)
        for v in (a, b, c):
            pts.append((v[0] * radius, v[1] * radius, v[2] * radius))
            norms.append(v)
        tris.append((idx, idx + 1, idx + 2))

    def emit_panel(corners, center, fill_bucket, seam_rim=False):
        n = len(corners)
        ring_outer = []
        for i in range(n):
            a, b = corners[i], corners[(i + 1) % n]
            ring_outer.append(a)
            ring_outer.append(lerp_sphere(a, b, 0.5))
        m = len(ring_outer)
        ring_mid = [lerp_sphere(center, p, 0.52) for p in ring_outer]
        ring_inner_seam = [lerp_sphere(center, p, 0.91) for p in ring_outer] if seam_rim else ring_outer

        for i in range(m):
            j = (i + 1) % m
            add_tri(fill_bucket, center, ring_mid[i], ring_mid[j], center)
            add_tri(fill_bucket, ring_mid[i], ring_inner_seam[i], ring_inner_seam[j], center)
            add_tri(fill_bucket, ring_mid[i], ring_inner_seam[j], ring_mid[j], center)
            if seam_rim:
                add_tri('seam', ring_inner_seam[i], ring_outer[i], ring_outer[j], center)
                add_tri('seam', ring_inner_seam[i], ring_outer[j], ring_inner_seam[j], center)

    neighbors = {i: set() for i in range(len(V))}
    for a, b, c in F:
        neighbors[a].update((b, c))
        neighbors[b].update((a, c))
        neighbors[c].update((a, b))
    for u in range(len(V)):
        c = V[u]
        nbs = list(neighbors[u])
        ref = (1.0, 0.0, 0.0) if abs(c[0]) < 0.8 else (0.0, 1.0, 0.0)
        ex = norm(cross(c, ref))
        ey = cross(c, ex)
        nbs.sort(key=lambda v: math.atan2(dot(V[v], ey), dot(V[v], ex)))
        pent = [trunc(u, v) for v in nbs]
        emit_panel(pent, c, 'black', seam_rim=False)

    for a, b, c in F:
        center = norm((V[a][0] + V[b][0] + V[c][0], V[a][1] + V[b][1] + V[c][1], V[a][2] + V[b][2] + V[c][2]))
        hexa = [trunc(a, b), trunc(b, a), trunc(b, c), trunc(c, b), trunc(c, a), trunc(a, c)]
        emit_panel(hexa, center, 'white', seam_rim=True)

    meshes = (
        Mesh('BallWhite', tuple(buckets['white'][0]), tuple(buckets['white'][1]),
             (0.88, 0.87, 0.82, 1.0), tuple(buckets['white'][2])),
        Mesh('BallBlack', tuple(buckets['black'][0]), tuple(buckets['black'][1]),
             (0.14, 0.15, 0.16, 1.0), tuple(buckets['black'][2])),
        Mesh('BallSeam', tuple(buckets['seam'][0]), tuple(buckets['seam'][1]),
             (0.32, 0.33, 0.34, 1.0), tuple(buckets['seam'][2])),
    )
    return build_model('SoccerBall', meshes, opaque=True)


def goal_vfx_model():
    """Translucent multi-ring golden shockwave + starburst spawned inside the goal on score."""
    def ring_mesh(name, r_in, r_out, z_h, rgba, segs=24):
        pts, tris = [], []
        for i in range(segs):
            a0 = i * 2.0 * math.pi / segs
            a1 = (i + 1) * 2.0 * math.pi / segs
            idx = len(pts)
            for r, a in ((r_in, a0), (r_out, a0), (r_out, a1), (r_in, a1)):
                pts.append((r * math.cos(a), r * math.sin(a), z_h))
            tris.extend(((idx, idx + 1, idx + 2), (idx, idx + 2, idx + 3)))
        return Mesh(name, tuple(pts), tuple(tris), rgba)

    # Vertical starburst rays rising out of the shockwave
    ray_pts, ray_tris = [], []
    for i in range(12):
        a = i * 2.0 * math.pi / 12
        ca, sa = math.cos(a), math.sin(a)
        px, py = -sa * 0.45, ca * 0.45
        idx = len(ray_pts)
        ray_pts.extend((
            (ca * 1.6 - px, sa * 1.6 - py, -1.5),
            (ca * 1.6 + px, sa * 1.6 + py, -1.5),
            (ca * 7.8 + px * 0.2, sa * 7.8 + py * 0.2, 5.5),
            (ca * 7.8 - px * 0.2, sa * 7.8 - py * 0.2, 5.5),
        ))
        ray_tris.extend(((idx, idx + 1, idx + 2), (idx, idx + 2, idx + 3)))

    meshes = (
        ring_mesh('GoalCore', 1.2, 4.4, 0.0, (1.0, 0.96, 0.72, 0.92)),
        ring_mesh('GoalOuter', 4.6, 7.6, 0.2, (1.0, 0.62, 0.14, 0.68)),
        Mesh('GoalRays', tuple(ray_pts), tuple(ray_tris), (1.0, 0.84, 0.28, 0.76)),
    )
    return build_model('GoalBurst', meshes, opaque=False)


def hit_vfx_model():
    """Crisp translucent cyan-white shock ring spawned when a shell or high-speed ram blasts the ball."""
    pts, tris = [], []
    segs = 20
    for i in range(segs):
        a0 = i * 2.0 * math.pi / segs
        a1 = (i + 1) * 2.0 * math.pi / segs
        idx = len(pts)
        for r, a in ((1.6, a0), (3.4, a0), (3.4, a1), (1.6, a1)):
            pts.append((r * math.cos(a), r * math.sin(a), 0.0))
        tris.extend(((idx, idx + 1, idx + 2), (idx, idx + 2, idx + 3)))
    mesh = Mesh('BallKickRing', tuple(pts), tuple(tris), (0.82, 0.94, 1.0, 0.84))
    return build_model('BallKickRing', (mesh,), opaque=False)


def _preview(size, loading):
    image = Image.new('RGB', size, '#232625')
    pen = ImageDraw.Draw(image)
    w, h = size
    if loading:
        for i in range(0, w, max(1, w // 14)):
            col = '#5a6b35' if (i // max(1, w // 14)) % 2 == 0 else '#4c5c2c'
            pen.rectangle((i, 0, i + w // 14, h), fill=col)
        r = min(w, h) // 4
        pen.line((w // 2, 0, w // 2, h), fill='#d6d4c6', width=4)
        pen.ellipse((w // 2 - r, h // 2 - r, w // 2 + r, h // 2 + r), outline='#d6d4c6', width=4)
    else:
        def to_px(x, z):
            return ((x + 190) * w / 380, (190 - z) * h / 380)
        x0, y0 = to_px(-FIELD_HALF_X, FIELD_HALF_Z)
        x1, y1 = to_px(FIELD_HALF_X, -FIELD_HALF_Z)
        pen.rectangle((x0, y0, x1, y1), fill='#4d5d2d', outline='#d6d4c6', width=2)
        pen.line((x0, (y0 + y1) / 2, x1, (y0 + y1) / 2), fill='#d6d4c6', width=2)
        gx0, gy0 = to_px(-GOAL_HALF_W, FIELD_HALF_Z + GOAL_DEPTH)
        gx1, gy1 = to_px(GOAL_HALF_W, FIELD_HALF_Z)
        pen.rectangle((gx0, gy0, gx1, gy1), fill='#b85c2e', outline='#d6d4c6')
        gx0, gy0 = to_px(-GOAL_HALF_W, -FIELD_HALF_Z)
        gx1, gy1 = to_px(GOAL_HALF_W, -FIELD_HALF_Z - GOAL_DEPTH)
        pen.rectangle((gx0, gy0, gx1, gy1), fill='#3c72a6', outline='#d6d4c6')
    buf = io.BytesIO()
    image.save(buf, format='WEBP', quality=90)
    return buf.getvalue()


@lru_cache(maxsize=1)
def bundle_bytes():
    resources = {}
    for path, data in json.loads(gzip.decompress(PLAZA.read_bytes()))['resources'].items():
        name = path.replace('solbreaker_sense_lobby', KEY)
        if name.endswith('.webp'):
            im = Image.open(io.BytesIO(base64.b64decode(data)))
            data = base64.b64encode(_preview(im.size, 'BackgroundLoading' in name)).decode()
        resources[name] = data
    base = f'{maps.PARENT.as_posix()}/landscape/{KEY}'
    for suffix, payload in (
        ('pitch', _pitch_pvr()),
        ('concrete', _concrete_pvr()),
        ('stands', _stands_pvr()),
        ('banner', _banner_pvr()),
        ('net', _net_pvr()),
    ):
        resources[f'{base}_{suffix}.dx11.pvr'] = base64.b64encode(payload).decode()
    layout = dict(
        format='solbreaker-proving-ground/v1',
        objects=geometry(),
        resources=resources,
        atmosphere=STADIUM_ATMOSPHERE,
        props=STADIUM_PROPS,
    )
    return gzip.compress(json.dumps(layout, separators=(',', ':')).encode(), compresslevel=2, mtime=0)


def install_labels(lab):
    from . import client_ui, dvpl
    from .connection import atomic_write
    key = f'#maps:{KEY}:06_rudniki_rd/{KEY}.sc2'
    labels = {
        client_ui.STRINGS_EN: "'Tank Football'",
        client_ui.STRINGS_RU: "'Танковый футбол'",
    }
    for relative, label in labels.items():
        path = lab / 'client/Data' / relative
        if path.is_file():
            data = dvpl.read(path)
            if key.encode() not in data:
                line = f"'{key}': {label}\n".encode()
                atomic_write(path, dvpl.encode(data.rstrip() + b'\n' + line), replace_symlink=True)


def install_jump_layout(lab):
    """Leave room above the quick-command wheel for the fourth slot at 720p."""
    import yaml
    from . import dvpl
    from .connection import atomic_write

    path = lab / 'client/Data/UI/Screens/Battle/ConsumablesPanel.yaml.dvpl'
    if not path.is_file():
        return
    document = yaml.safe_load(dvpl.read(path))
    panel, = (node for node in document['Prototypes'] if node['name'] == 'consumablesPanel')
    content, = (node for node in panel['children'] if node['name'] == 'scalableContent')
    anchor = content['components']['Anchor']
    if anchor.get('topAnchor', 0.) > -26.:
        anchor['topAnchor'] = -26.
        atomic_write(path, dvpl.encode(yaml.safe_dump(document, sort_keys=False).encode()), replace_symlink=True)


def install_lab(lab, manifest):
    """Install Tank Football stadium, ball/VFX models, and labels into one lab directory."""
    lab = Path(lab).resolve(strict=True)
    with tempfile.TemporaryDirectory() as work:
        bundle = Path(work) / f'{KEY}.json.gz'
        bundle.write_bytes(bundle_bytes())
        maps.install(lab, manifest, bundle=bundle, authored=ARENA)
    if (lab / 'client' / 'wotblitz.exe').is_file():
        install_models(lab, {
            BALL_MODEL: ball_model(),
            GOAL_VFX_MODEL: goal_vfx_model(),
            HIT_VFX_MODEL: hit_vfx_model(),
        })
        install_labels(lab)


def install(root):
    root = Path(root).resolve(strict=True)
    for name in ('install', 'server'):
        lab = root / name
        if not (lab / 'manifest.json').is_file():
            continue
        manifest = json.loads((lab / 'manifest.json').read_text(encoding='utf-8'))
        install_lab(lab, manifest)


if __name__ == '__main__':
    import sys
    install(sys.argv[1])
