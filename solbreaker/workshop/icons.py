"""Convert transparent WebGL shots into the logical frames used by Blitz's icon atlases."""
from __future__ import annotations

import base64
import binascii
import io
import struct

from PIL import Image, ImageFilter

from .. import dvpl
from .extractor import icon_resource

MAX_ICON_BYTES = 2 << 20
DIRECTORIES = {'bigIconPath': 'Gfx/UI/BigTankIcons',
               'smallIconPath': 'Gfx/UI/BattleScreenHUD/SmallTankIcons'}


def decode_icon(value):
    prefix = 'data:image/png;base64,'
    if isinstance(value, str) and value.startswith(prefix) and len(value) < 3 << 20:
        try:
            value = base64.b64decode(value[len(prefix):], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError('Invalid icon base64') from exc
    if not isinstance(value, bytes) or len(value) > MAX_ICON_BYTES:
        raise ValueError('Expected a transparent PNG under 2 MiB')
    try:
        with Image.open(io.BytesIO(value), formats=('PNG',)) as image:
            if (not 32 <= image.width <= 2048 or not 16 <= image.height <= 1536
                    or image.mode != 'RGBA' or image.is_animated):
                raise ValueError('Expected a single RGBA PNG of at most 2048 × 1536')
            image.load()
            alpha = image.getchannel('A')
            if alpha.getextrema()[0] or alpha.getextrema()[1] < 128:
                raise ValueError('Icon must have both transparent and opaque pixels')
            return image.copy()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('Damaged PNG icon') from exc


def _frame(img, scale, hud):
    w, h = ((76, 24) if hud else (160, 100))
    w, h = w * scale, h * scale
    margin = scale if hud else 0
    if not hud and img.width * h == img.height * w:
        # A WebGL portrait is already composed in the native 160:100 frame. Trim only
        # after scaling and retain the original offsets in DAVA's frame metadata.
        scaled = img.resize((w, h), Image.Resampling.LANCZOS)
        bounds = scaled.getchannel('A').getbbox()
        if not bounds:
            raise ValueError('Empty icon at native resolution')
        body = scaled.crop(bounds)
        dx, dy = bounds[:2]
    else:
        img = img.crop(img.getchannel('A').getbbox())
        factor = min((w - 4 * scale) / img.width, (h - 2 * margin) / img.height)
        size = tuple(max(1, round(d * factor)) for d in img.size)
        body = img.resize(size, Image.Resampling.LANCZOS)
        dx, dy = (w - body.width) // 2, (h - body.height) // 2
    if hud:
        alpha = Image.new('L', (body.width + 2 * margin, body.height + 2 * margin))
        alpha.paste(body.getchannel('A'), (margin, margin))
        rim = Image.new('RGBA', alpha.size, (255, 255, 255, 0))
        rim.putalpha(alpha.filter(ImageFilter.MaxFilter(2 * margin + 1)).point(lambda a: a * .30))
        body = Image.new('RGBA', alpha.size, (21, 21, 21, 0))
        body.putalpha(alpha.point(lambda a: a * .8))
        rim.alpha_composite(body)
        body = rim
        dx, dy = 0, h - body.height
    sheet = (128, 32) if hud else (256, 128)
    atlas = Image.new('RGBA', (sheet[0] * scale, sheet[1] * scale))
    atlas.paste(body, (0, 0))
    buf = io.BytesIO()
    atlas.save(buf, format='WEBP', quality=97, method=5)
    raw = buf.getvalue()
    frame = f'1\n\n{w} {h}\n1\n0 0 {body.width} {body.height} {dx} {dy} 0 frame0\n'.encode('ascii')
    chunk = b'extr' + struct.pack('<I', len(frame)) + frame + bytes(len(frame) % 2)
    return dvpl.encode(raw[:4] + struct.pack('<I', len(raw) + len(chunk) - 8) + raw[8:] + chunk)


def icon_files(game, paths, name, icon=None, hud_icon=None):
    if hud_icon is not None and icon is None:
        raise ValueError('Missing main icon')
    files = {}
    for key, directory in DIRECTORIES.items():
        hud = key == 'smallIconPath'
        for scale, suffix in ((1, ''), (2, '@2x')):
            end = suffix + '.packed.webp.dvpl'
            target = f'Data/{directory}/{name}{end}'
            if icon is None:
                ref = paths[key]
                if not ref.startswith(f'~res:/{directory}/'):
                    raise ValueError('Invalid donor icon path')
                files[target] = icon_resource(game, ref, end).read_bytes()
            else:
                files[target] = _frame(hud_icon if hud and hud_icon is not None else icon, scale, hud)
    return files
