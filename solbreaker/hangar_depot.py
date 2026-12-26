"""Optional, manifest-pinned hangar downloads. The installer never calls this module."""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from . import steam_depot
from .archives import portable_name
from .client_lock import client_configuration_access
from .connection import ensure_lab
from .hangars import HISTORY
from .platform_io import directory_identity, read_regular_file
from .staging import ProcessDirectory


CATALOG = Path(__file__).with_name('assets')/'hangars.json'


@lru_cache(maxsize=1)
def inventory():
    rows = json.loads(CATALOG.read_text(encoding='utf-8'))
    if rows.keys() != HISTORY.keys():
        raise ValueError('Hangar index does not match the catalog')
    for key, row in rows.items():
        seen = set()
        folder = HISTORY[key]
        prefixes = (f'Data/3d/Maps/{folder}/', 'Data/Gfx/Particles/',
                    'Data/3d/Configs/Particles/', 'Data/Configs/Particles/')
        configs = {f'Data/3d/Configs/Presets/{folder}/presets.yaml.dvpl',
                   'Data/3d/items.yaml.dvpl', 'Data/3d/Customization.yaml.dvpl'}
        if not re.fullmatch('[0-9]{17,20}', row['manifest']) or not row['files']:
            raise ValueError(f'Invalid Steam manifest for {key}')
        for name, size, digest in row['files']:
            if (not portable_name(name) or (not name.startswith(prefixes) and name not in configs)
                    or name.casefold() in seen or not 0 < size <= 64 << 20
                    or not re.fullmatch('[0-9a-f]{40}', digest)):
                raise ValueError(f'Invalid hangar entry: {name}')
            seen.add(name.casefold())
    return rows


def _cache(lab, key):
    if key not in HISTORY:
        raise ValueError('Expected a historical hangar')
    return lab/'private/hangars'/key


def cached(lab, key):
    """Cheap launcher status. Always rehash all bytes before applying."""
    root = _cache(lab, key)
    try:
        directory_identity(root)
        return all((root/name).stat().st_size == size for name, size, _ in inventory()[key]['files'])
    except (OSError, ValueError):
        return False


def _verified(root, key):
    directory_identity(root)
    for name, size, digest in inventory()[key]['files']:
        content = read_regular_file(root/name, size)
        if len(content) != size or hashlib.sha1(content, usedforsecurity=False).hexdigest() != digest:
            raise ValueError(f'Steam file checksum mismatch: {name}')
        yield name, content


def resources(lab, key):
    if not cached(lab, key):
        raise ValueError('Download the selected hangar first')
    return dict(_verified(_cache(lab, key), key))


def _terminal(args, cwd, env):
    if subprocess.run(args, cwd=cwd, env=env).returncode:
        raise ValueError('Steam download failed')


def _fetch(root, row, run):
    exe = steam_depot.bundled_downloader() or shutil.which('DepotDownloader') or shutil.which('depotdownloader')
    if not exe:
        raise ValueError('DepotDownloader not found')
    filelist = root/'files.txt'
    filelist.write_text(''.join(f'{name}\n' for name, _, _ in row['files']), encoding='utf-8')
    args = steam_depot.qr_depot_command(exe, root/'files', manifest=row['manifest'], filelist_path=filelist)
    # Give DepotDownloader its own settings on POSIX, without redirecting
    # Windows profile/AppData paths (which breaks .NET/Steam on Windows).
    env = os.environ.copy()
    if os.name != 'nt':
        for name in ('HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'DOTNET_CLI_HOME'):
            env[name] = str(root)
    run([*args, '-loginid', str(os.getpid())], root, env)
    return root/'files'


def download(lab, key, *, source=None, run=_terminal):
    """Copy only verified inventory entries. Cache publication never selects a hangar."""
    lab, _ = ensure_lab(lab)
    dest = _cache(lab, key)
    row = inventory()[key]
    with client_configuration_access(lab):
        directory_identity(lab/'private')
        if os.path.lexists(dest.parent):
            directory_identity(dest.parent)
    with ProcessDirectory(prefix='.download-', dir=lab/'private') as temp:
        temp = Path(temp)
        root = Path(source).expanduser().absolute() if source is not None else _fetch(temp, row, run)
        ready = temp/'ready'
        for name, content in _verified(root, key):
            path = ready/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        with client_configuration_access(lab):
            ensure_lab(lab)
            dest.parent.mkdir(mode=0o700, exist_ok=True)
            directory_identity(dest.parent)
            old = temp/'previous'
            if os.path.lexists(dest):
                directory_identity(dest)
                dest.rename(old)
            try:
                ready.rename(dest)
            except OSError:
                if old.exists():
                    old.rename(dest)
                raise
    return dict(hangar=key, manifest=row['manifest'], files=len(row['files']),
                bytes=sum(size for _, size, _ in row['files']))
