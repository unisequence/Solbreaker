"""Install the optional Blitz 7.8 maps into a private 11.22 client only."""
import hashlib
import json
import logging
from pathlib import Path

import yaml

from . import classic_maps as classic, classic_map_sprites as art, dava_classic_scene, dvpl
from .client_lock import client_configuration_access
from .client_ui import _StringsLoader, local_directory
from .connection import atomic_write, ensure_lab
from .platform_runtime import require_executable_idle


REVISION = 3


def _resources(files, data):
    template = dava_classic_scene.lighting_template(data)
    for name, content in files.items():
        if name.startswith('Data/3d/'):
            if name.endswith('.sc2.dvpl'):
                lighting = template if name.startswith('Data/3d/Maps/') else None
                content = dava_classic_scene.convert(content, lighting)
            yield name.removeprefix('Data/'), content
        elif name.endswith('.txt.dvpl'):
            destination, content = art.packed_sprite(files, name)
            yield destination.removeprefix('Data/'), content


def _catalog(raw, legacy, keys):
    document = yaml.safe_load(dvpl.decode(raw))
    maps = document['maps']
    for key in keys:
        row = legacy[key]
        if not classic.matches(row, key):
            raise ValueError(f'Unexpected Blitz 7.8 map metadata for {key}')
        if ((key in maps and not classic.matches(maps[key], key))
                or any(name != key and isinstance(other, dict) and other.get('id') == row['id']
                       for name, other in maps.items())):
            raise ValueError(f'Classic map name or ID is already in use: {key}')
        # The 11.22 client receives level eligibility in MapsConfig.
        maps[key] = dict(row, avaliableInTrainingRoom=True, spriteFrame=classic.frame_index(key))
        maps[key].pop('levels', None)
    return dvpl.encode(yaml.safe_dump(document, sort_keys=False, allow_unicode=True).encode())


def _labels(files, locale, keys):
    table = yaml.load(dvpl.decode(files[f'Data/Strings/{locale}.yaml.dvpl']), Loader=_StringsLoader)
    labels = {}
    for key in keys:
        _, stem = classic.MAPS[key]
        name = f'#maps:{key}:{stem}/{stem}.sc2'
        labels[name] = 'Испытание' if (key, locale) == ('ordeal', 'ru') else table[name]
    return labels


def _client_patches(data, files, keys):
    legacy = yaml.safe_load(dvpl.decode(files['Data/maps.yaml.dvpl']))['maps']
    catalog = _catalog((data/'maps.yaml.dvpl').read_bytes(), legacy, keys)
    labels = {locale: _labels(files, locale, keys) for locale in ('en', 'ru')}
    dumper = getattr(yaml, 'CSafeDumper', yaml.SafeDumper)
    for path in sorted((data/'Strings').glob('*.yaml.dvpl')):
        locale = path.name.removesuffix('.yaml.dvpl')
        table = yaml.load(dvpl.read(path), Loader=_StringsLoader)
        if locale in labels:
            table.update(labels[locale])
        else:
            # 11.22 still has translated Ordeal and Mirage names. Only fill
            # missing labels in other languages, principally Lost Temple.
            missing = {k: v for k, v in labels['en'].items() if not table.get(k)}
            if not missing:
                continue
            table.update(missing)
        yield f'Strings/{path.name}', dvpl.encode(yaml.dump(
            table, Dumper=dumper, sort_keys=False, allow_unicode=True, width=1 << 30).encode())
    sound = data/'sounds.yaml.dvpl'
    if sound.is_file():
        document = yaml.safe_load(dvpl.read(sound))
        for section in ('ambient', 'music_play'):
            entries = document[section]
            for key in keys:
                donor = {'asia': 'grossberg', 'ordeal': 'rudniki', 'lake': 'desert_train'}[key]
                if key not in entries and donor in entries:
                    entries[key] = entries[donor]
        yield sound.name, dvpl.encode(yaml.safe_dump(document, sort_keys=False, allow_unicode=True).encode())
    # Add picker entries only after the scene, HUD and localized labels exist.
    yield 'maps.yaml.dvpl', catalog


def _write(data, source, relative, content):
    parent = data
    for part in Path(relative).parts[:-1]:
        parent /= part
        if not parent.exists() and not parent.is_symlink():
            parent.mkdir()
        local_directory(parent, source)
        if parent.resolve(strict=True) != parent:
            raise ValueError(f'Classic maps require private client directories: {relative}')
    target = data/relative
    if not target.is_symlink() and target.is_file() and target.read_bytes() == content:
        return False
    atomic_write(target, content, replace_symlink=True)
    return True


def _read_depot(root, stock, keys, *, optional=False):
    """Treat each map as a unit. A cancelled download can leave partial files."""
    files, missing, accepted = {}, [], []
    for key in (None, *keys):
        group, substitutions = {}, []
        try:
            for name, item in classic.inventory().items():
                if item.key != key:
                    continue
                if item.fallback and not (root/name).exists() and not (root/name).is_symlink():
                    # Only absent shared textures can use a stock 11.22 donor.
                    group[name] = (stock/item.fallback).read_bytes()
                    if name.endswith('/bld_as_01_asiahouse.dx11.dds.dvpl'):
                        group[name] = dava_classic_scene.temple_tiles(group[name])
                    else:
                        dvpl.decode(group[name])
                    substitutions.append(name)
                else:
                    group[name] = item.read(root, name)
        except (OSError, ValueError) as error:
            if key is None or not optional:
                raise
            logging.getLogger(__name__).warning('Skipping classic map %s: %s', key, error)
            continue
        files.update(group)
        missing.extend(substitutions)
        if key is not None:
            accepted.append(key)
    return files, missing, accepted


def _save(lab, manifest, installed, overrides):
    updated = dict(manifest, ui_overrides=overrides, classic_maps=installed)
    if updated != manifest:
        atomic_write(lab/'manifest.json', (json.dumps(updated, indent=2)+'\n').encode())
    return updated


def _picker_ready(data):
    return all(classic.archive_present(data/(art.PICKER + suffix)) for suffix in (
        '.packed.webp.dvpl', '@2x.txt.dvpl', '@2x2.packed.webp.dvpl'))


def _ready_maps(data, rows, installed):
    if not installed or not _picker_ready(data):
        return set()
    return {k for k in classic.MAPS if k in installed
            and classic.matches(rows.get(k), k) and rows[k].get('spriteFrame') == classic.frame_index(k)
            and classic.present(data.parent, k, converted=True)}


def install(lab, manifest, source, keys=None, *, optional=False):
    """Validate all inputs and build the entire overlay before publishing it."""
    source = Path(source).expanduser().resolve(strict=True)
    data = lab/'client/Data'
    game = Path(manifest.get('source_game', manifest['game'])).resolve()
    if not (game/'Data/maps.yaml.dvpl').is_file():
        game = lab/'client'
    if source.is_relative_to(lab/'client'):
        raise ValueError('Choose a separate 7.8 depot source')
    if keys is None:
        keys = [key for key, (_, stem) in classic.MAPS.items() if (source/'Data/3d/Maps'/stem).is_dir()]
        if not keys:
            raise ValueError('No classic map folders in the selected Blitz 7.8 depot')
    files, missing, keys = _read_depot(source, game, keys, optional=optional)
    if not keys:
        return None
    patches = dict(_client_patches(data, files, keys))
    resources = dict(_resources(files, game/'Data'))
    previous = manifest.get('classic_maps', {})
    existing = set(previous.get('maps', ()))
    if (game != lab/'client' or not set(keys) <= existing or not _picker_ready(data)
            or previous.get('revision') != REVISION):
        resources.update(art.picker(game/'Data', files, installed=data))
    local_directory(data, game)
    changed = False
    for name, content in resources.items():
        changed |= _write(data, game, name, content)
    overrides = dict(manifest.get('ui_overrides', {}))
    for relative, content in patches.items():
        changed |= _write(data, game, relative, content)
        if relative.startswith('Strings/'):
            overrides[relative] = hashlib.sha256(content).hexdigest()
    missing.extend(name for name in previous.get('substitutions', ())
                   if name in classic.inventory() and classic.inventory()[name].key not in keys)
    installed = dict(revision=REVISION, depot_manifest=classic.DEPOT_MANIFEST,
                     maps=[k for k in classic.MAPS if k in existing or k in keys],
                     substitutions=sorted(missing))
    _save(lab, manifest, installed, overrides)
    return dict(changed=changed, **installed)


def install_available(lab, manifest, *, destination=None):
    """Refresh optional depots under the preparation/launch lock, never online."""
    # The temporary installation directory is one level below the final lab.
    roots = list(classic.depot_roots(destination or lab, manifest))
    if not roots and not manifest.get('classic_maps'):
        return
    # Other installers may have added UI overrides since the caller read this.
    lab, manifest = ensure_lab(lab)
    data = lab/'client/Data'
    previous = manifest.get('classic_maps', {})
    installed = set(previous.get('maps', ()))
    catalog = data/'maps.yaml.dvpl'
    document = yaml.safe_load(dvpl.read(catalog))
    rows = document['maps']
    ready = _ready_maps(data, rows, installed)
    current = previous.get('revision') == REVISION
    for root in roots:
        upgrade = {classic.inventory()[name].key for name in previous.get('substitutions', ())
                   if name in classic.inventory() and (root/name).is_file()}
        keys = [k for k in classic.MAPS if (not current or k not in ready or k in upgrade)
                and classic.present(root, k)]
        if not keys:
            continue
        try:
            result = install(lab, manifest, root, keys, optional=True)
        except (OSError, ValueError, ImportError) as error:
            logging.getLogger(__name__).warning('Skipping optional Blitz 7.8 maps: %s', error)
            continue
        if result:
            lab, manifest = ensure_lab(lab)
            previous = manifest['classic_maps']
            installed = set(previous['maps'])
            document = yaml.safe_load(dvpl.read(catalog))
            rows = document['maps']
            ready = _ready_maps(data, rows, installed)
            current = True
    # Only withdraw our own rows. Leave the user's other overrides intact.
    if installed - ready:
        for key in installed - ready:
            if key in classic.MAPS and classic.matches(rows.get(key), key):
                del rows[key]
        atomic_write(catalog, dvpl.encode(yaml.safe_dump(
            document, sort_keys=False, allow_unicode=True).encode()), replace_symlink=True)
        kept = [name for name in previous.get('substitutions', ())
                if name in classic.inventory() and classic.inventory()[name].key in ready]
        _save(lab, manifest, dict(previous, maps=sorted(ready), substitutions=kept),
              manifest.get('ui_overrides', {}))


def restore(lab, source):
    with client_configuration_access(lab):
        lab, manifest = ensure_lab(lab)
        require_executable_idle(lab/'client/wotblitz.exe')
        return install(lab, manifest, source)
