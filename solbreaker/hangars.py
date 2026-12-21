"""Read-only donors and the resource layout of a private hangar overlay."""
from pathlib import Path
import struct

import lz4.block
import yaml

from . import dvpl
from .archives import portable_name

BUILTINS = {
    'default': 'hangar_main_2022',
    'classic': 'hangar',
    'dune_2026': 'hangar_collab_2026',
    'halloween_2026': 'hangar_halloween_2026',
}
HISTORY = {
    'premium_2018': 'hangar_prem_2018',
    'new_year_2021': 'hangar_ny_2021',
    'may_2020': 'hangar_forest_sum_2020',
    'may_2017': 'hangar_9m',
    'halloween_2016': 'Hangar_hell2016',
    'halloween_2017': 'hangar_40k',
    'halloween_2018': 'hangar_madgames',
    'halloween_2019': 'hangar_forest_hell',
    'halloween_2020': 'hangar_hell_2020',
    'halloween_2021': 'hangar_halloween_2021_military_cave',
    'halloween_2022': 'hangar_helloween2022',
}
ITEMS = 'items_hangar_main_2022.yaml.dvpl'
PRESETS = 'presets.yaml.dvpl'


def _write(root, name, content):
    if not portable_name(name):
        raise ValueError(f'Unsafe hangar path: {name}')
    path = root/name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as f:
        f.write(content)


def _publish(files, presets, dest):
    from .dava_hangar import check_geometry
    scenes = [name for name in files if '/' not in name and name.endswith('.sc2.dvpl')]
    if len(scenes) != 1:
        raise ValueError('Expected one main .sc2 scene in a hangar')
    base = scenes[0].removesuffix('.sc2.dvpl')
    scene = files.pop(base+'.sc2.dvpl')
    geometry = files.pop(base+'.scg.dvpl', None)
    if geometry is None:
        raise ValueError(f'Missing hangar geometry: {base}.scg')
    check_geometry(dvpl.decode(scene), dvpl.decode(geometry))
    _write(dest/'scene', 'hv_main.sc2.dvpl', scene)
    _write(dest/'scene', 'hv_main.scg.dvpl', geometry)
    items = next((name for name in files if '/' not in name and name.startswith('items_')
                  and name.endswith('.yaml.dvpl')), 'Customization.yaml.dvpl')
    # Native slot components also look up the original donor filename.
    _write(dest/'scene', ITEMS, files.get(items, dvpl.encode(b'[]\n')))
    files.pop(ITEMS, None)
    _write(dest/'presets', PRESETS, presets or dvpl.encode(b'{}\n'))
    for name, raw in files.items():
        _write(dest/'scene', name, raw)


def _builtin(data, key):
    folder = BUILTINS[key]
    root = data/'3d/Maps'/folder
    files = {f.relative_to(root).as_posix(): f.read_bytes()
             for f in root.rglob('*') if f.is_file()}
    if key == 'halloween_2026' and 'sound_events.yaml.dvpl' in files:
        # The main scene expects a table, while the event scene ships an alias.
        name = 'sound_events.yaml.dvpl'
        sound = yaml.safe_load(dvpl.decode(files[name]))
        alias = sound.get('backgroundMusic')
        if isinstance(alias, str) and (data/'sounds.yaml.dvpl').is_file():
            events = yaml.safe_load(dvpl.read(data/'sounds.yaml.dvpl'))['music_play']
            if alias in events:
                sound['backgroundMusic'] = {alias: events[alias]}
                files[name] = dvpl.encode(yaml.safe_dump(sound).encode())
    preset = data/'3d/Configs/Presets'/folder/PRESETS
    return files, preset.read_bytes() if preset.is_file() else None


def build(lab, key, source, data, dest):
    try:
        if key in BUILTINS:
            files, presets = _builtin(data, key)
        else:
            from . import dava_hangar, hangar_depot
            if key == 'custom':
                folder, resources = _custom(source)
            else:
                folder, resources = HISTORY[key], hangar_depot.resources(lab, key)
            files, presets = dava_hangar.convert(data, folder, resources)
        _publish(files, presets, dest)
    except (AttributeError, IndexError, KeyError, TypeError, RecursionError, StopIteration,
            lz4.block.LZ4BlockError, struct.error, yaml.YAMLError) as error:
        raise ValueError('Invalid or unsupported hangar scene') from error


def _tree(root):
    from .platform_io import directory_identity, read_regular_file
    directory_identity(root)
    pending = [root]
    while pending:
        parent = pending.pop()
        directory_identity(parent)
        for path in parent.iterdir():
            if path.is_dir():
                pending.append(path)
            else:
                yield path.relative_to(root).as_posix(), read_regular_file(path, 64 << 20)


def _pack(source):
    import hashlib
    import json
    from . import packs
    with packs._archive(source) as bundle:
        doc = packs._validate_manifest(json.loads(bundle.read('manifest.json')))
        if any(doc.get(field) for field in ('xml_patches', 'tech_tree', 'strings', 'wwise_patches')):
            raise ValueError('Hangars only accept resource files')
        entries = doc.get('files', {})
        if set(bundle.namelist()) != {'manifest.json', *entries}:
            raise ValueError('Unexpected files in hangar archive')
        for name, digest in entries.items():
            if bundle.getinfo(name).file_size > 64 << 20:
                raise ValueError('Oversized hangar resource')
            content = bundle.read(name)
            if hashlib.sha256(content).hexdigest() != digest:
                raise ValueError(f'Hangar pack checksum mismatch: {name}')
            yield name, content


def _checked(entries):
    seen = set()
    total = 0
    for name, content in entries:
        base = name.removesuffix('.dvpl').casefold()
        if (not portable_name(name) or base in seen or not base.endswith((
                '.sc2', '.scg', '.anim', '.dds', '.pvr', '.tex', '.heightmap', '.yaml',
                '.webp', '.png', '.txt', '.tga', '.jpg'))):
            raise ValueError(f'Unexpected hangar resource: {name}')
        seen.add(base)
        total += len(content)
        if len(seen) > 4096 or total > 512 << 20:
            raise ValueError('Oversized hangar')
        yield name, content


def copy_private(root, target):
    for name, content in _checked(_tree(root)):
        _write(target, name, content)


def _custom(source):
    source = Path(source).expanduser().absolute()
    if source.is_dir():
        direct = not (source/'Data').is_dir()
        entries = _tree(source)
    elif source.suffix.lower() == '.sbpack' and source.is_file() and not source.is_symlink():
        direct = False
        entries = _pack(source)
    else:
        raise ValueError('Choose a local hangar folder or a .sbpack file')
    files = dict(_checked(entries))
    if direct:
        folder = source.name
        files = {(f'Data/3d/Configs/Presets/{folder}/{name}' if name.removesuffix('.dvpl') == 'presets.yaml'
                  else f'Data/3d/Maps/{folder}/{name}'): data for name, data in files.items()}
    roots = {n.split('/')[3] for n in files if n.startswith('Data/3d/Maps/') and n.count('/') >= 4}
    if len(roots) != 1:
        raise ValueError('Expected a single hangar under Data/3d/Maps')
    folder = roots.pop()
    preset = f'Data/3d/Configs/Presets/{folder}/presets.yaml'
    allowed = (f'Data/3d/Maps/{folder}/', 'Data/Gfx/Particles/',
               'Data/3d/Configs/Particles/', 'Data/Configs/Particles/')
    for name in files:
        if not portable_name(name) or (not name.startswith(allowed) and name.removesuffix('.dvpl') != preset):
            raise ValueError(f'File outside the selected hangar: {name}')
    return folder, files
