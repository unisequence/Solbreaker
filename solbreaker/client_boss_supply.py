"""Install the Quartermaster HUD and separate world effect."""
import hashlib
from pathlib import Path
import struct

import yaml

from . import big_boss, dvpl
from .client_branding import replace_texture_names
from .connection import atomic_write

ATLAS = 'big-boss-supply.packed.webp'
HUD_ATLAS = 'big-boss-supplier-hud.packed.webp'
MARKER_SPRITE = 'big-boss-supplier-marker'
STOCK_AURA = Path('3d/FX/Boss_mode/MassHealAura.sc2.dvpl')
STOCK_AURA_SHA256 = 'f6abba286cac6a40837115108bbff7030f6e6bdaf128aa35aa1a1fc7dcc47006'
SUPPLY_EFFECT = {'tankPart': 'hull', 'tankBBPoint': 'center', 'path': '~res:/SolbreakerSupply/Aura.sc2'}
PARTICLES = Path('Gfx/Particles')
# Legacy emitters still point to removed test textures. The pinned install
# has a compatible flow map, tile pattern and noise map at these locations.
LEGACY_SPRITES = {
    'FM2/flowmap': 'PzVI_Ausf_FX_BP/flowmap_1.txt.dvpl',
    'test/HealTile/Healtile': 'halloween2019/TileSci-fi/TileSci-fi.packed.webp.dvpl',
    'test/Noise/Noise': 'tanks/tanks/D_Tank_Maus/Noise.txt.dvpl',
}
# Centerline of the transparent 256-pixel ring frame, measured from its center.
RING_TEXTURE_RADIUS = 124 / 256
FRAMES = {'ability': (0, 0, 128), 'ammo': (128, 0, 128),
          'particle': (0, 128, 128), 'role': (128, 128, 128), 'ring': (256, 0, 256)}


def _supply_scene(scene):
    if hashlib.sha256(scene).hexdigest() != STOCK_AURA_SHA256:
        raise ValueError('Unsupported Big Boss particle scene')
    scene = bytearray(scene)
    # The two CircleStatic layers are the quality variants in this SC2.
    # Hold the horizontal scale at 1 across each particle's life so that
    # the translucent border indicates the actual server radius.
    extent = big_boss.SUPPLY_RADIUS / RING_TEXTURE_RADIUS
    for variant in (0, 6373):
        struct.pack_into('<2f', scene, 6782 + variant, extent, extent)
        for axis in (0, 59):
            for offset, value in ((6823, 1.), (6828, 0.), (6860, 0.)):
                struct.pack_into('<f', scene, offset + variant + axis, value)
    scene = replace_texture_names(bytes(scene), {
        '~res:/Gfx/Particles/Boss_mode/MassHeal/HealCross': '~res:/SolbreakerSupply/particle',
        '~res:/Gfx/Particles/Boss_mode/MassHeal/Shockwave31_Short_01': '~res:/SolbreakerSupply/ring',
    }, version=41)
    # Edit the pinned emitter color ramps while preserving their alpha.
    for color in (0x06da0200, 0x0cae00ff, 0x1fd706ff):
        scene = scene.replace(struct.pack('<I', color), struct.pack('<I', 0xff751800 | (color & 0xff)))
    for before, after in ((.2895857095718384, 1.), (.6376287341117859, 1.),
                          (.0312504768371582, .20), (.054688334465026855, .13)):
        scene = scene.replace(struct.pack('<f', before), struct.pack('<f', after))
    return scene


def _install_effects(data, directory):
    settings = data/'battle_effects.yaml.dvpl'
    if not settings.is_file():
        return
    scene = data/STOCK_AURA
    geometry = scene.with_name('MassHealAura.scg.dvpl')
    _write_resource(directory/'Aura.sc2.dvpl', dvpl.encode(_supply_scene(dvpl.read(scene))))
    _write_resource(directory/'Aura.scg.dvpl', geometry.read_bytes())
    document = yaml.safe_load(dvpl.read(settings))
    effects = document['bossModeHealingAura']['effects']
    if not effects or effects[0].get('path') != '~res:/3d/FX/Boss_mode/MassHealAura.sc2':
        raise ValueError('Unsupported Big Boss healing resource')
    # The native client preloads this list in order and selects one entry per role.
    if len(effects) == 1:
        effects.append(SUPPLY_EFFECT)
    elif effects != [effects[0], SUPPLY_EFFECT]:
        raise ValueError('Unsupported Big Boss battle effect list')
    _write_resource(settings, dvpl.encode(yaml.safe_dump(document, sort_keys=False).encode()))


def _write_resource(target, encoded):
    if target.is_symlink() or not target.is_file() or target.read_bytes() != encoded:
        atomic_write(target, encoded, replace_symlink=True)


def _install_legacy_sprites(data, source):
    from .client_ui import local_directory

    for missing, replacement in LEGACY_SPRITES.items():
        relative = PARTICLES/missing
        substitute = source/'Data'/PARTICLES/replacement
        base = data/relative
        descriptor = base.with_suffix('.txt.dvpl')
        packed = base.with_suffix('.packed.webp.dvpl')
        if descriptor.is_file() or packed.is_file() or not substitute.is_file():
            continue
        directory = data
        for component in relative.parts[:-1]:
            directory /= component
            directory.mkdir(exist_ok=True)
            local_directory(directory, source)
        if substitute.name.endswith('.packed.webp.dvpl'):
            _write_resource(packed, substitute.read_bytes())
        else:
            lines = dvpl.read(substitute).splitlines(keepends=True)
            original_atlas = substitute.parent/(lines[1].strip().decode() + '.dvpl')
            atlas = base.with_name(base.name + '_atlas.packed.webp.dvpl')
            _write_resource(atlas, original_atlas.read_bytes())
            lines[1] = (atlas.name.removesuffix('.dvpl') + '\n').encode()
            _write_resource(descriptor, dvpl.encode(b''.join(lines)))


def install(data, source):
    directory = data/'SolbreakerSupply'
    directory.mkdir(exist_ok=True)
    if directory.resolve(strict=True) != directory:
        raise ValueError('Supply art requires a private resource directory')
    assets = Path(__file__).with_name('assets')
    files = {name: (assets/name).read_bytes() for name in (ATLAS, HUD_ATLAS)}
    files[f'{MARKER_SPRITE}.txt'] = f'1\n{HUD_ATLAS}\n24 22\n1\n0 0 24 22 0 0 0 frame0\n'.encode()
    files['role-caption.txt'] = f'1\n{HUD_ATLAS}\n144 26\n1\n32 0 144 26 0 0 0 frame0\n'.encode()
    for name, (x, y, size) in FRAMES.items():
        files[f'{name}.txt'] = (
            f'1\n{ATLAS}\n{size} {size}\n1\n{x} {y} {size} {size} 0 0 0 frame0\n'.encode()
        )
    for name, contents in files.items():
        target = directory/f'{name}.dvpl'
        _write_resource(target, dvpl.encode(contents))
    _install_effects(data, directory)
    _install_legacy_sprites(data, source)
