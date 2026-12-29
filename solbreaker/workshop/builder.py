"""Compile a recipe into one additive, shared Solbreaker mod for the local client."""
from __future__ import annotations

from contextlib import nullcontext
from itertools import chain
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .. import dvpl, packs
from ..client_lock import client_configuration_access
from ..platform_io import private_lock
from ..resource_source import is_prepared_copy, is_prepared_linked_client
from . import extractor, icons, scene, vehicle
from .custom_mesh import is_custom
from .recipe import PARTS, export_recipe, normalize, parse_json
from .registry import Registry, archives


def validate_donors(game, recipe, custom_meshes=None):
    allowed = {entry['id'] for entry in extractor.list_tanks(game)}
    for part in [*(recipe[k] for k in PARTS), *recipe['extras']]:
        if is_custom(part['tank']):
            if custom_meshes is not None and part['tank'] not in custom_meshes:
                raise ValueError('Custom model is not loaded in this session')
            continue
        if part['tank'] not in allowed:
            raise ValueError(f'Unsupported donor {part["tank"]}')
    for skey in ('soundGun', 'soundEngine'):
        if recipe.get(skey) and recipe[skey] not in allowed:
            raise ValueError(f'Unsupported sound donor {recipe[skey]}')


def compile_pack(directory, game_dir, recipe, *, icon=None, hud_icon=None, pending=(), installed=None,
                 custom_meshes=None):
    """Compile in a private directory. Only the original installer's patch operations modify catalogs."""
    recipe = normalize(recipe)
    raw = export_recipe(recipe)
    if hud_icon is not None and icon is None:
        raise ValueError('Missing main icon')
    main = icons.decode_icon(icon) if icon is not None else None
    small = icons.decode_icon(hud_icon) if hud_icon is not None else None
    game = extractor.game_root(game_dir)
    validate_donors(game, recipe, custom_meshes=custom_meshes)
    parts, fixed, attachments = scene.layout(game, recipe, custom_meshes=custom_meshes)
    hull = parts['hull'].vehicle
    target_nation = recipe.get('nation') or hull.nation
    registry = Registry(game, target_nation, raw, pending=pending, installed=installed)
    tag = registry.tag
    stem = f'{target_nation}-{tag}'
    files = {}
    textures = scene.Textures(game, tag, files)
    visual, collision = scene.compile_scenes(textures, parts, fixed, attachments)
    for base, model in ((f'{tag}/{tag}', visual), (f'CollisionMeshes/{stem}', collision)):
        for ext, chunk in zip(('sc2', 'scg'), model.encode()):
            files[f'{extractor.TANKS}/{base}.{ext}.dvpl'] = dvpl.encode(chunk)
    xml, strings = vehicle.compile_xml(registry, parts, fixed, recipe)
    params, donor_paths = vehicle.compile_parameters(
        textures, parts, fixed, visual, collision,
        nation=target_nation, sound_engine=recipe.get('soundEngine'))
    files[f'{registry.root}/{tag}.xml.dvpl'] = xml
    files[f'{extractor.TANKS}/Parameters/{target_nation}/{tag}.yaml.dvpl'] = params
    files.update(icons.icon_files(game, donor_paths, stem, main, small))
    if any(tag not in path for path in files):
        raise ValueError('Asset outside vehicle namespace')
    path = Path(directory) / (registry.pack_id + '.sbpack')
    packs.build_pack(path, pack_id=registry.pack_id, name=recipe['title'], scope='shared',
                     description=recipe['description'] or recipe['titleEn'],
                     compatibility={'blitz': '11.22'}, files=files, strings=strings,
                     xml_patches=registry.patches,
                     tech_tree=[registry.tree_cell(int(recipe['stats'].get('tier', hull.tier)))],
                     extra_entries={'recipe.json': raw})
    return path


def build_sbpack(game_dir, recipe, *, icon=None, hud_icon=None, packs_dir=None, pending=(), installed=None,
                 custom_meshes=None):
    """Download only. Reading the output folder reserves IDs without writing anything there."""
    with TemporaryDirectory(prefix='solbreaker-workshop-') as tmp:
        path = compile_pack(tmp, game_dir, recipe, icon=icon, hud_icon=hud_icon,
                            pending=chain(archives(packs_dir), pending), installed=installed,
                            custom_meshes=custom_meshes)
        return path.name, path.read_bytes()


def prepared_lab(path):
    if path is None:
        return None
    lab = Path(path).expanduser().resolve(strict=True)
    data = parse_json((lab / 'manifest.json').read_bytes())
    if (not isinstance(data, dict) or not (is_prepared_copy(data) or is_prepared_linked_client(data))
            or not (lab / 'client/Data').is_dir() or (lab / 'client').is_symlink()):
        raise ValueError('Expected a prepared Solbreaker lab')
    return lab


def publish(game_dir, packs_dir, recipe, *, icon=None, hud_icon=None, lab=None, pending=(),
            custom_meshes=None):
    """Atomically publish a finished archive. A launcher may also install into its prepared copy."""
    lab = prepared_lab(lab)
    directory = Path(packs_dir).expanduser().resolve()
    game_dir = extractor.game_root(game_dir)
    protected = [game_dir / 'Data']
    if lab:
        protected.extend((lab / 'client' / 'Data', lab / 'private'))
    if any(directory.is_relative_to(path.resolve()) for path in protected):
        raise ValueError('Choose a packs folder outside Data and the private installer registry')
    # Serialize writers across launcher and CLI processes, including ID selection. Acquire the
    # lab lock before reading its catalogs. Download-only requests never take an installer lock.
    with (private_lock(directory / '.workshop', 'staging.lock'),
          client_configuration_access(lab) if lab else nullcontext(),
          TemporaryDirectory(dir=directory, prefix='.workshop-') as tmp):
        path = compile_pack(tmp, game_dir, recipe, icon=icon, hud_icon=hud_icon,
                            pending=chain(archives(directory), pending),
                            installed=lab / 'client' if lab else None,
                            custom_meshes=custom_meshes)
        target = directory / path.name
        manifest = packs.inspect_pack(path)
        if target.is_symlink() or (target.exists() and packs.inspect_pack(target)['id'] != manifest['id']):
            raise ValueError('Destination occupied by an unrelated file')
        if target.exists():
            with ZipFile(target) as old:
                if ('recipe.json' not in old.namelist() or old.getinfo('recipe.json').file_size > 65536
                        or old.read('recipe.json') != export_recipe(recipe)):
                    raise ValueError('Destination recipe differs')
        if lab is not None:
            packs.install_pack(lab, path)
        os.replace(path, target)
        return target
