"""Publish a hangar in a prepared client without writing through any game links."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import uuid

from . import client_branding, hangars
from .client_lock import client_configuration_access
from .client_ui import local_directory
from .connection import atomic_write, ensure_lab
from .platform_io import directory_identity, read_regular_file
from .platform_runtime import require_executable_idle


_TREES = {'scene': '3d/Maps/hangar_main_2022', 'presets': '3d/Configs/Presets/hangar_main_2022'}
_STOCK = 'private/hangar-stock'
_CHANGE = 'private/hangar-change'


def _locations(lab, manifest):
    data = lab/'client/Data'
    game = Path(manifest.get('source_game', manifest['game'])).resolve()
    for relative in _TREES.values():
        parent = data
        for part in Path(relative).parts:
            parent /= part
            if parent.is_symlink() and parent.resolve(strict=True) != game/parent.relative_to(lab/'client'):
                raise ValueError(f'Unexpected hangar link: {parent}')
            local_directory(parent, game)
            directory_identity(parent)
    return data


def _restore(lab, change, row):
    """Reverse a partially completed pair of directory swaps, last move first."""
    outgoing = lab/_STOCK if row['save'] else change/'old'
    incoming = lab/_STOCK if row['reset'] else change/'new'
    if row['save'] and not os.path.lexists(outgoing):
        return
    directory_identity(outgoing)
    directory_identity(incoming)
    for name, relative in _TREES.items():
        dest = lab/'client/Data'/relative
        directory_identity(dest.parent)
        old, new = outgoing/name, incoming/name
        if not os.path.lexists(old):
            continue
        directory_identity(old)
        if os.path.lexists(dest):
            directory_identity(dest)
            if os.path.lexists(new):
                raise ValueError('Ambiguous hangar recovery')
            dest.rename(new)
        old.rename(dest)
    if row['save']:
        outgoing.rmdir()


def recover(lab, manifest):
    """Under the client lock, the manifest's generation is the commit point."""
    change = lab/_CHANGE
    if not os.path.lexists(change):
        return
    directory_identity(change)
    row = json.loads(read_regular_file(change/'change.json', 4096))
    if (not isinstance(row, dict) or type(row.get('save')) is not bool
            or type(row.get('reset')) is not bool or row['save'] and row['reset']
            or not isinstance(row.get('generation'), str)):
        raise ValueError('Invalid hangar recovery record')
    if row['generation'] != manifest.get('hangar_generation'):
        _restore(lab, change, row)
    elif row['reset'] and os.path.lexists(lab/_STOCK):
        (lab/_STOCK).rmdir()
    with tempfile.TemporaryDirectory(dir=lab/'private', prefix='.hangar-') as tmp:
        change.rename(Path(tmp)/'done')


def _publish(lab, manifest, key, build):
    data = _locations(lab, manifest)
    stock = lab/_STOCK
    save = manifest.get('hangar', 'default') == 'default'
    reset = key == 'default'
    if save and os.path.lexists(stock):
        raise ValueError('A saved default hangar already exists')
    if not save:
        directory_identity(stock)
        for name in _TREES:
            directory_identity(stock/name)
    row = dict(generation=uuid.uuid4().hex, save=save, reset=reset)
    change = lab/_CHANGE
    with tempfile.TemporaryDirectory(dir=lab/'private', prefix='.hangar-') as tmp:
        stage = Path(tmp)/'stage'
        stage.mkdir()
        (stage/'old').mkdir()
        if not reset:
            for name in _TREES:
                (stage/'new'/name).mkdir(parents=True)
            build(data, stage/'new')
        atomic_write(stage/'change.json', json.dumps(row).encode())
        stage.rename(change)
    outgoing = stock if save else change/'old'
    incoming = stock if reset else change/'new'
    try:
        if save:
            stock.mkdir(mode=0o700)
        for name, relative in _TREES.items():
            dest = data/relative
            dest.rename(outgoing/name)
            (incoming/name).rename(dest)
        overrides = dict(manifest.get('ui_overrides', {}))
        for relative in client_branding.SCENES:
            if reset:
                overrides[relative] = hashlib.sha256((data/relative).read_bytes()).hexdigest()
            else:
                overrides.pop(relative, None)
        updated = dict(manifest, hangar=key, hangar_generation=row['generation'], ui_overrides=overrides)
        atomic_write(lab/'manifest.json', (json.dumps(updated, indent=2)+'\n').encode())
    except BaseException:
        # A termination signal can arrive just after the atomic replace.
        recover(*ensure_lab(lab))
        raise
    recover(lab, updated)


def status(lab):
    from . import hangar_depot
    lab, manifest = ensure_lab(lab)
    history = {key: dict(manifest=row['manifest'], bytes=sum(size for _, size, _ in row['files']),
                         downloaded=hangar_depot.cached(lab, key))
               for key, row in hangar_depot.inventory().items()}
    return dict(hangar=manifest.get('hangar', 'default'), builtins=list(hangars.BUILTINS), history=history)


def apply(lab, key, *, source=None):
    if (source is not None) != (key == 'custom') or key not in (*hangars.BUILTINS, *hangars.HISTORY, 'custom'):
        raise ValueError('Select a known hangar or supply a custom folder or .sbpack')
    lab, _ = ensure_lab(lab)
    with client_configuration_access(lab):
        lab, manifest = ensure_lab(lab)
        require_executable_idle(lab/'client/wotblitz.exe')
        recover(lab, manifest)
        changed = key != manifest.get('hangar', 'default') or key == 'custom'
        if changed:
            _publish(lab, manifest, key, lambda data, dest: hangars.build(lab, key, source, data, dest))
        return dict(hangar=key, changed=changed)


def reapply(previous, manifest, incoming):
    """A replacement has its own freshly branded default and never needs the network."""
    key = manifest.get('hangar', 'default')
    if key == 'default':
        return
    if key in hangars.BUILTINS:
        apply(incoming, key)
        return
    if key != 'custom' and key not in hangars.HISTORY:
        raise ValueError('Unknown saved hangar')

    def copy_overlay(data, dest):
        for name, relative in _TREES.items():
            root = previous/'client/Data'/relative
            directory_identity(root)
            hangars.copy_private(root, dest/name)

    _publish(*ensure_lab(incoming), key, copy_overlay)
