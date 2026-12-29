"""Small cacheable PNG backdrops for the local market, including headless servers.

The client layers installed Quick Start sprites and local RGBA renders over these backgrounds.
Pillow validates pack artwork and decodes WebP. Built-in artwork can be served without it.
"""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import struct
import zlib

import numpy as np

from .platform_io import read_regular_file


def _png(pixels):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))

    height, width, channels = pixels.shape
    header = struct.pack('>IIBBBBB', width, height, 8, 6 if channels == 4 else 2, 0, 0, 0)
    # A zero filter byte precedes each scan line.
    rows = np.zeros((height, 1 + width * channels), dtype=np.uint8)
    rows[:, 1:] = pixels.reshape(height, -1)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
            + chunk(b'IDAT', zlib.compress(rows.tobytes(), 2)) + chunk(b'IEND', b''))


def _icon(section):
    y, x = np.mgrid[-96:96, -96:96].astype(np.float32) / 96
    if section == 1001:
        # Quick start: twin forward chevrons.
        tip = .7 - .83*abs(y)
        ink = (abs(y) < .7) & (((x < tip) & (x > tip-.33))
                               | ((x < tip-.58) & (x > tip-.91)))
    elif section == 1003:
        # Premium Account: 5-point star.
        r = np.hypot(x, y)
        a = np.arctan2(y, x) + np.pi / 2
        sector = ((a % (2 * np.pi / 5)) - np.pi / 5)
        edge = .78 * np.cos(np.pi / 5) / np.maximum(.15, np.cos(sector) * 1.95 - .95)
        ink = r < np.minimum(.78, edge)
    else:
        # Isometric crate
        u = np.abs(x)
        ink = (((abs(u - .73) < .07) & (abs(y) < .46))
               | ((abs(abs(y) + u*.55 - .84) < .08) & (u < .78))
               | ((abs(y + u*.55) < .08) & (u < .78))
               | ((u < .07) & (y >= 0) & (y < .85))
               | ((abs(y - x*.55 + .42) < .065) & (x < .4) & (x > -.4)))
    pixels = np.full((96, 96, 4), 255, dtype=np.uint8)
    pixels[:, :, 3] = ink.reshape(96, 2, 96, 2).mean(axis=(1, 3)) * 255
    return _png(pixels)


@lru_cache(maxsize=6)
def charm_icon(ident):
    """Local enamel tokens for the persistent charm counters."""
    colors = {6614: (22, 185, 143), 6615: (160, 82, 244), 8516: (50, 105, 235),
              10300: (18, 168, 210), 2364: (227, 58, 48), 6643: (75, 59, 39)}
    y, x = np.mgrid[-192:192, -192:192].astype(np.float32) / 192
    r = np.hypot(x, y)
    angle = np.arctan2(x, -y)
    edge = r * np.cos((angle + np.pi/12) % (np.pi/6) - np.pi/12)
    face = np.asarray(colors[ident]) * (1.35 - .7*r - .55*y)[..., None]
    sheen = .81 + .31*np.cos(2*angle + 1.1) + .17*np.sin(6*angle) - .16*y
    metal = np.array([255, 202, 105]) * sheen[..., None]
    rim = (edge > .76) | (abs(edge-.68) < .02)
    pixels = np.where(rim[..., None], metal, face)
    pixels[(edge > .72) & (edge < .76)] *= .26
    pixels[np.abs(edge - .855) < .014] += (36, 48, 65)
    if ident in (6614, 6615):
        stems = (-.135, .135) if ident == 6614 else (-.26, 0, .26)
        emblem = ((abs(y) < .34) & np.logical_or.reduce([abs(x-c) < .072 for c in stems]))
        emblem |= (abs(abs(y) - .33) < .055) & (abs(x) < stems[-1] + .105)
    else:
        points = 6 if ident == 8516 else 5 if ident == 10300 else 4
        theta = abs((angle + np.pi/points) % (2*np.pi/points) - np.pi/points)
        emblem = r * (np.cos(theta) + 2.5*np.sin(theta)) < .61
    pixels[np.roll(emblem, 11, axis=0)] *= .3
    pixels[emblem] = (metal * 1.32 + (40, 45, 70))[emblem]
    rgba = np.dstack((pixels.clip(0, 255), 255*(edge < .88)))
    return _png(rgba.reshape(192, 2, 192, 2, 4).mean(axis=(1, 3)).astype(np.uint8))


@lru_cache(maxsize=5)
def reward_icon(ident):
    """Locally drawn badges for offline labs without a cosmetic pack."""
    color = {2111: (24, 166, 197), 2110: (147, 63, 209), 6617: (226, 130, 23),
             6616: (83, 68, 173), 8517: (35, 91, 87),
             6661: (56, 49, 39), 6662: (141, 96, 42)}[ident]
    y, x = np.mgrid[-192:192, -192:192].astype(np.float32) / 192
    if ident in (8517, 6616, 6661):
        edge = np.maximum(abs(x), abs(y) * 1.4) + .08 * (abs(x) + abs(y))
        if ident == 8517:
            emblem = np.cos(13*x + 7*y + 2*np.sin(18*y)) > .2
        else:
            emblem = (y > .79*abs(x+.16) - .36) | (y > abs(x-.45) - .15)
    else:
        edge = np.maximum(abs(x), .9*abs(y) + .49*abs(x))
        emblem = ((x*x + (y+.2)**2 < .056) | ((x*x + (y-.52)**2 < .20) & (y < .39)))
    face = np.asarray(color) * (1.15 - .46*y - .24*x)[..., None]
    face[emblem] += (109, 110, 97)
    rim = (edge > .69) & (edge < .8)
    face[rim] = (251, 204, 119)
    rgba = np.dstack((face.clip(0, 255), 255*(edge < .84)))
    return _png(rgba.reshape(192, 2, 192, 2, 4).mean(axis=(1, 3)).astype(np.uint8))


# A complete offline shop currently has 42 image IDs. Keep a full pass
# resident so refreshing the catalog does not re-encode every WebP.
@lru_cache(maxsize=64)
def _override_png(data, image_format, *, poster=False):
    """Keep 11.22's URL loader on PNG even for lossless or lossy WebP packs."""
    try:
        from PIL import Image
    except ImportError:
        # Older installations may still have the GUI-only dependency layout.
        return None
    try:
        with Image.open(BytesIO(data), formats=[image_format]) as image:
            if max(image.size) > 2048 or (getattr(image, 'is_animated', False) and not poster):
                return None
            if image_format == 'PNG':
                # verify() checks the PNG chunks, load() checks the pixel stream.
                # A partially written pack must not hide a valid WebP or stock art.
                image.verify()
                with Image.open(BytesIO(data), formats=['PNG']) as png:
                    png.load()
                return data
            output = BytesIO()
            image.convert('RGBA').save(output, format='PNG')
            return output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def _local_cache_icon(game, item_id):
    """Optional, local-only mapping. No cache scanning, network or prefix lookup.

    A private lab manifest pins individual files by digest. A missing or
    recycled entry must never silently change the reward it represents.
    """
    try:
        index = json.loads(read_regular_file(Path(game).parent / 'private' / 'market-art.json', 32768))
        entry = index['icons'][str(item_id)]
        folder = Path(index['directory'])
        name = entry['file']
        if (not folder.is_absolute() or folder.name != 'image_cache' or '..' in folder.parts
                or not re.fullmatch(r'[0-9]{1,10}\.(?:webp|png)', name)):
            return None
        data = read_regular_file(folder / name, 4 << 20)
        if sha256(data).hexdigest() != entry['sha256']:
            return None
        return _override_png(data, name.rsplit('.', 1)[1].upper(), poster=item_id in (6617, 6662))
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return None


def override_icon(game, item_id):
    # Market product IDs and vehicle certificate stuff IDs share the same
    # optional .sbpack directory: Data/SolbreakerShop/<id>.png or
    # Data/SolbreakerShop/<id>.webp. PNG takes precedence. Re-read the
    # installed files on every lookup, caching decodes only by content.
    if game is None or type(item_id) is not int:
        return None
    directory = Path(game) / 'Data' / 'SolbreakerShop'
    for suffix in ('png', 'webp'):
        try:
            data = read_regular_file(directory / f'{item_id}.{suffix}', 4 << 20)
        except (OSError, ValueError):
            continue
        if data and (png := _override_png(data, suffix.upper())):
            return png
    if item_id == 3006:
        # A standalone set of all ten Black Boxes uses storage IDs. The
        # shop pack can still override the first box by its original SKU.
        if first := override_icon(game, 10292):
            return first
    if item_id == 10342:
        # Keep older Mystery Certificate packs usable after the switch to V5.
        if legacy := override_icon(game, 6613):
            return legacy
    return _local_cache_icon(game, item_id)


@lru_cache(maxsize=24)
def container_icon(item_id):
    """Serve the same transparent illustration on the card and in the detail view."""
    # The Grand Mystery Box reuses the built-in tier III render on a gold
    # backdrop. A pack still overrides 3009 independently of 3002.
    if item_id == 3009:
        item_id = 3002
    return (Path(__file__).with_name('assets') / f'market-{item_id}.png').read_bytes()


@lru_cache(maxsize=3)
def daily_card(ident, color):
    # The daily slots load a single 5:7 image, unlike the regular GGM grid.
    icon = container_icon(ident)
    try:
        from PIL import Image
    except ImportError:
        return icon
    with Image.open(BytesIO(market_art(ident, color))) as card, Image.open(BytesIO(icon)) as obj:
        obj.thumbnail((275, 275), Image.Resampling.LANCZOS)
        card.paste(obj, ((card.width-obj.width)//2, (card.height-obj.height)//2), obj)
        stream = BytesIO()
        card.save(stream, format='PNG')
        return stream.getvalue()


@lru_cache(maxsize=32)
def market_art(item_id, color, detail=False):
    if item_id in (1001, 1002, 1003):
        return _icon(item_id)

    # Align the vignette with the left panel of the 1200x662 detail overlay
    # or the middle of a 240x336 card, keeping the native text area dark.
    width, height = (600, 331) if detail else (300, 420)
    x = (np.arange(width, dtype=np.float32) - width * (.239 if detail else .5)) / height
    y = (np.arange(height, dtype=np.float32)[:, None] / height) - (.50 if detail else .445)
    r = np.hypot(x, y)
    diagonal = x + .56*y
    glow = .20 + .98*np.exp(-7*r*r)
    glow += .06*((diagonal % .205) < .055) + .05*((diagonal % .027) < .002)
    glow += .15*(abs(r-.310) < .002) + .10*(abs(r-.333) < .0018)
    glow += .28*((abs(r-.321) < .011) & (np.cos(80*np.arctan2(y, x)) > .94))
    glow += .14*((r > .23) & (np.abs(y+.06) < .0015))
    glow += .36*np.exp(-700*(y-.173)**2 - 24*x*x)
    glow -= .42*np.exp(-280*(y-.18)**2 - 47*x*x)
    if detail:
        glow *= np.clip(1.05 - x*1.7, .07, 1)
    tint = np.array(list(bytes.fromhex(color.lstrip('#'))), dtype=np.float32)
    rgb = np.array([10, 17, 26], np.float32) + glow[..., None]*tint
    rgb += (np.exp(-22*r*r) + .28*np.exp(-1000*(y-.17)**2 - 10*x*x))[..., None]*82
    if item_id >= 3000:
        # Transparent props are centered in the native foreground control.
        # Let taller models cast a slightly lower, narrower shadow.
        base = .205 if item_id in (3003, 3005, 3006) else .237
        if detail:
            base -= .026
        if item_id == 3007:
            base = .307 if detail else .286
        ground = np.exp(-490*(y-base)**2 - 22*x*x)
        contact = np.exp(-1220*(y-base)**2 - 47*x*x)
        rgb *= (1 - .39*ground - .35*contact)[..., None]
    return _png(np.clip(rgb, 0, 255).astype(np.uint8))
