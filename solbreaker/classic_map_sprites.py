"""Repack local 7.8 WebP atlases for the 11.22 battle HUD and map picker."""
import io
import struct

from . import classic_maps, dvpl


PICKER = 'Gfx/UI/MapsListDialog/back_maps'
FIRST_FRAME = classic_maps.FIRST_FRAME


def _frame(data, lines):
    frame = ('\n'.join(lines) + '\n').encode('ascii')
    chunk = b'extr' + struct.pack('<I', len(frame)) + frame + bytes(len(frame) % 2)
    return data[:4] + struct.pack('<I', len(data)-8+len(chunk)) + data[8:] + chunk


def _webp(image):
    buf = io.BytesIO()
    image.save(buf, 'WEBP', quality=97, method=5)
    return buf.getvalue()


def packed_sprite(files, name):
    """Preserve old loading art and particle crops. Scale the HUD coordinate space."""
    from PIL import Image

    lines = dvpl.decode(files[name]).decode('ascii').splitlines()
    if (len(lines) != 5 or lines[0] != '1' or lines[3] != '1'
            or lines[1] not in ('BackgroundLoading0.tex', 'texture0.tex')):
        raise ValueError(f'Unsupported 7.8 sprite: {name}')
    atlas = name.rsplit('/', 1)[0] + '/' + lines[1][:-4] + '.dx11.webp.dvpl'
    data = dvpl.decode(files[atlas])
    if (data[:4] != b'RIFF' or data[8:12] != b'WEBP'
            or struct.unpack_from('<I', data, 4)[0] != len(data)-8):
        raise ValueError(f'Invalid 7.8 atlas: {atlas}')
    lines[1] = ''
    high = name.startswith('Data/Gfx2/')
    if '/BattleScreenHUD/minimap/' in name:
        scale = 2 if high else 1
        size, side = 256*scale, 252*scale
        old = 163*scale
        if lines[2] != f'{old} {old}':
            raise ValueError('Unexpected 7.8 minimap frame')
        with Image.open(io.BytesIO(data)) as original:
            tile = original.crop((0, 0, old, old)).convert('RGBA')
        texture = Image.new('RGBA', (size, size))
        texture.paste(tile.resize((side, side), Image.Resampling.LANCZOS))
        data = _webp(texture)
        lines[2] = f'{side} {side}'
        lines[4] = f'0 0 {side} {side} 0 0 0 frame0'
    return classic_maps.sprite_path(name), dvpl.encode(_frame(data, lines))


def _preview(content, key):
    from PIL import Image, ImageEnhance

    # Go below the dark team panel to show buildings instead of empty sky.
    top = {'asia': 535, 'ordeal': 605, 'lake': 482}[key]
    with Image.open(io.BytesIO(dvpl.decode(content))) as image:
        strip = image.crop((12, top, 1012, top + 160)).convert('RGB')
    return ImageEnhance.Brightness(ImageEnhance.Contrast(strip).enhance(1.35)).enhance(1.55)


def picker(data, files, *, installed=None):
    """Keep the original frame numbers. Extend the SD sheet and add an HD page."""
    from PIL import Image

    standard = PICKER + '.packed.webp.dvpl'
    hd = PICKER + '@2x.txt.dvpl'
    raw = dvpl.read(data/standard)
    index = raw.rfind(b'extr')
    if index < 12:
        raise ValueError('Expected the 11.22 map picker')
    size = struct.unpack_from('<I', raw, index+4)[0]
    sd_lines = raw[index+8:index+8+size].decode('ascii').splitlines()
    hd_lines = dvpl.read(data/hd).decode('ascii').splitlines()
    count = str(FIRST_FRAME + len(classic_maps.MAPS))
    # A standalone Windows copy may no longer have its original depot.
    if (hd_lines[:1] == ['3'] and hd_lines[3:4] == ['back_maps@2x2.packed.webp']
            and hd_lines[5:6] == [count] and sd_lines[3:4] == [count]):
        sd_lines = [*sd_lines[:3], str(FIRST_FRAME), *sd_lines[4:4+FIRST_FRAME]]
        hd_lines = ['2', *hd_lines[1:3], hd_lines[4], str(FIRST_FRAME), *hd_lines[6:6+FIRST_FRAME]]
    if (sd_lines[:4] != ['1', '', '500 80', str(FIRST_FRAME)] or hd_lines[:5] != [
            '2', 'back_maps@2x0.packed.webp', 'back_maps@2x1.packed.webp', '1000 160', str(FIRST_FRAME)]
            or len(sd_lines) != 4 + FIRST_FRAME or len(hd_lines) != 5 + FIRST_FRAME):
        raise ValueError('Unexpected stock map picker layout')
    with Image.open(io.BytesIO(raw)) as image:
        sd = image.convert('RGBA')
    high = Image.new('RGBA', (1024, 512))
    sd_lines[3] = hd_lines[4] = count
    hd_lines[0] = '3'
    hd_lines.insert(3, 'back_maps@2x2.packed.webp')
    for i, key in enumerate(classic_maps.MAPS):
        x, y = 502*i, 162*i
        path = f'Gfx/UI/BattleLoadingScreen/{key}/BackgroundLoading'
        content = files.get(f'Data/{path}0.dx11.webp.dvpl')
        if content is None and installed is not None:
            current = installed/(path + '.packed.webp.dvpl')
            if current.is_file():
                content = current.read_bytes()
        if content is not None:
            frame = _preview(content, key)
            sd.paste(frame.resize((500, 80), Image.Resampling.LANCZOS), (x, 738))
            high.paste(frame, (0, y))
        sd_lines.append(f'{x} 738 500 80 0 0 0 frame{FIRST_FRAME+i}')
        hd_lines.append(f'0 {y} 1000 160 0 0 2 frame{FIRST_FRAME+i}')
    return {standard: dvpl.encode(_frame(_webp(sd), sd_lines)),
            PICKER + '@2x2.packed.webp.dvpl': dvpl.encode(_webp(high)),
            hd: dvpl.encode(('\n'.join(hd_lines) + '\n').encode('ascii'))}
