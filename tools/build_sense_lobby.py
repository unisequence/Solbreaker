"""Bake the original Sense Leakage lobby art and primitive layout."""
import argparse
import base64
import gzip
import json
import math
from pathlib import Path
import struct
import sys

from PIL import Image, ImageColor, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from solbreaker import lobbymap as lobby
from solbreaker.proving_ground_map import PARENT
from tools.build_proving_ground import battle_loading_sprite, sprite, texture


def _mesh(name, vertices, triangles, color, solid):
    return dict(name=f'sb_lobby_{name}', vertices=vertices, triangles=triangles,
                color=[*(value / 255. for value in ImageColor.getrgb(color)), 1.],
                solid=solid)


def _cuboid(name, x, z, height, width, length, color, *, base=0., solid=True, rise=0.):
    left, right = x - width / 2, x + width / 2
    front, back = z - length / 2, z + length / 2
    vertices = [(left, front, base), (right, front, base), (right, back, base), (left, back, base),
                (left, front, base+height), (right, front, base+height),
                (right, back, base+height+rise), (left, back, base+height+rise)]
    faces = [(0,2,1), (0,3,2), (0,1,5), (0,5,4), (1,2,6), (1,6,5), (2,3,7),
             (2,7,6), (3,0,4), (3,4,7), (4,5,6), (4,6,7)]
    return _mesh(name, vertices, faces, color, solid)


def _ring(name, x, z, outer, inner, color):
    angles = [i * math.tau / 32 for i in range(32)]
    vertices = [(x + radius * math.cos(angle), z + radius * math.sin(angle), .035)
                for radius in (outer, inner) for angle in angles]
    faces = []
    for i in range(32):
        j = (i + 1) % 32
        faces.extend(((i, j, j+32), (i, j+32, i+32)))
    return _mesh(name, vertices, faces, color, False)


def objects():
    # Solid outer blocks and a clear main plaza. Offset the voting arches
    # behind each zone so a direct approach lands within the entire pad.
    for name, x, z, width, length in (
        ('edge_left', -55., 4.5, 2., 105.), ('edge_right', 55., 4.5, 2., 105.),
        ('edge_front', 0., -47., 108., 2.), ('edge_back', 0., 56., 108., 2.),
    ):
        yield _cuboid(name, x, z, 2.1, width, length, '#66709a')
        yield _cuboid(name+'_cap', x, z, .24, width, length, '#aab4da', base=2.1)
    for i, ((x, z), color) in enumerate(zip(lobby.VOTE_CENTERS, lobby.PALETTE), 1):
        prefix = f'vote_{i}'
        yield _ring(prefix+'_border', x, z, lobby.VOTE_RADIUS, lobby.VOTE_RADIUS-.38, color)
        yield _ring(prefix+'_inner', x, z, lobby.VOTE_RADIUS-1.0, lobby.VOTE_RADIUS-1.15, color)
        for side in (-1, 1):
            pillar_x = x + 7.2 * side
            yield _cuboid(f'{prefix}_{side}_pedestal', pillar_x, z+9., 1.1, 3.2, 3.2, '#4e597f')
            yield _cuboid(f'{prefix}_{side}_beam', pillar_x, z+9., 6.7, 1.55, 1.8, color, base=1.1)
            yield _cuboid(f'{prefix}_{side}_link', pillar_x, z+9., .45, 2.2, 2.2, '#edf8ff', base=6.9)
        yield _cuboid(prefix+'_crossbar', x, z+9., 1.2, 16., 1.8, color, base=7.65)
    for side, color in zip((-1, 1), ('#ffbe75', '#7796ff')):
        x = side * 45.
        yield _cuboid(f'stunt_{side}_ramp_up', x, -7., .025, 9., 13., color, rise=2.4)
        yield _cuboid(f'stunt_{side}_deck', x, 4., 2.425, 9., 9., color)
        yield _cuboid(f'stunt_{side}_ramp_down', x, 15., 2.425, 9., 13., color, rise=-2.4)
        for z, height in ((30., 2.8), (36., 4.2), (44., 5.3)):
            yield _cuboid(f'stunt_{side}_{int(z)}', x, z+2., height, 7.5, 5., color)


def _blueprint(size, bounds):
    min_x, min_z, max_x, max_z = bounds
    image = Image.new('RGBA', (size, size), '#a3b2db')
    draw = ImageDraw.Draw(image)
    def point(x, z):
        return (round((x-min_x)/(max_x-min_x) * size), round((max_z-z)/(max_z-min_z)*size))

    def rectangle(x0, z0, x1, z1, **kwargs):
        draw.rectangle((point(x0,z1),point(x1,z0)), **kwargs)

    x0,z0,x1,z1 = lobby.BOUNDS
    rectangle(x0,z0,x1,z1,fill='#607094')
    width = max(1, round(size / (max_x-min_x) * .10))
    for x in range(-48,49,6):
        draw.line((point(x,z0),point(x,z1)), fill='#6d7da0', width=width)
    for z in range(-42,55,6):
        draw.line((point(x0,z),point(x1,z)), fill='#6d7da0', width=width)
    for x,z,_ in lobby.SPAWNS:
        rectangle(x-2.65,z-3.4,x+2.65,z+3.4,fill='#435370',outline='#8098ad',width=width)
    for (x,z),color in zip(lobby.VOTE_CENTERS,lobby.PALETTE):
        square = (point(x-lobby.VOTE_RADIUS,z+lobby.VOTE_RADIUS),
                  point(x+lobby.VOTE_RADIUS,z-lobby.VOTE_RADIUS))
        draw.ellipse(square,fill='#32435d',outline=color,width=width)
        rectangle(x-.035,z-35.,x+.035,z-9.,fill=color)
    return image


def _loading_art(blueprint):
    image = Image.new('RGB', (1600, 1200), '#19253f')
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((380,206,1220,1046),radius=60,fill='#303e5f',outline='#50617c',width=4)
    icon = blueprint.resize((720,720),Image.Resampling.LANCZOS)
    image.paste(icon,(440,266))
    for i,color in enumerate(lobby.PALETTE):
        x = 732 + i*54
        draw.ellipse((x, 137, x+28, 165),fill=color)
    return image


def build():
    size = lobby.TERRAIN_SIZE
    half = size / 2
    blueprint = _blueprint(512,lobby.BOUNDS)
    mask = Image.new('RGBA',(16,16),(255,0,0,0))
    detail = Image.new('RGBA',(16,16),(184,184,184,184))
    color = _blueprint(1024,(-half,-half,half,half))
    color.putalpha(235)
    key = lobby.KEY
    surface_size = size * size // 4
    art = Path('Gfx/UI')
    resources = {
        PARENT/'landscape'/f'{key}.heightmap': struct.pack('<II',size,16) + bytes(size*size*2),
        PARENT/'landscape'/f'{key}_color.dx11.pvr': texture(color,full_color=True),
        PARENT/'landscape'/f'{key}_mask.dx11.pvr': texture(mask),
        PARENT/'landscape'/f'{key}_detail.dx11.pvr': texture(detail,full_color=True),
        PARENT/'blitz'/f'{key}.mkm': struct.pack('<4s5I',b'kkm\0',1,size,surface_size,0,0)
                                    + bytes(surface_size),
        PARENT/'blitz'/f'{key}.yaml': ('keyedArchive:\n'+''.join(
            f'    fx{i}:\n        string: "ground"\n' for i in range(4))).encode(),
        art/'BattleLoadingScreen'/key/'BackgroundLoading.packed.webp':
            battle_loading_sprite(_loading_art(blueprint)),
    }
    for suffix, scale in (('', 1), ('@2x', 2)):
        resources[art/'BattleScreenHUD/minimap'/key/f'MiniMapSmall{suffix}.packed.webp'] = sprite(
            blueprint,(252 * scale,)*2)
    doc = dict(format='solbreaker-proving-ground/v1', objects=list(objects()),
               resources={path.as_posix(): base64.b64encode(data).decode('ascii')
                          for path,data in resources.items()})
    return gzip.compress(json.dumps(doc,separators=(',',':'),allow_nan=False).encode(),mtime=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=lobby.BUNDLE)
    args = parser.parse_args()
    args.output.write_bytes(build())


if __name__ == '__main__':
    main()
