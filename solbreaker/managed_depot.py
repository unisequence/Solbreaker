"""Adopt a verified launcher download and retire its temporary directory."""
from contextlib import nullcontext
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile

from .build_info import STEAM_APP, STEAM_DEPOT, STEAM_MANIFEST
from .client_lock import client_configuration_access
from .connection import atomic_write, ensure_lab
from .platform_io import directory_identity
from .resource_copy import activate_no_replace, resource_tree_facts, copy_resource_tree
from .resource_source import (
    inspect_game, is_prepared_copy, is_prepared_linked_client, prepared_server_resources,
)
from .storage import account_access
from .steam_depot import CATALOG, DEPOT_FOLDER

METADATA = '.DepotDownloader'
RECEIPT = 'verified-depot.json'
RESUME = 'depot-download.json'
MARKER = '.solbreaker-managed-depot.json'


def _steam_console_path(path):
    parts = ('steamapps', 'content', f'app_{STEAM_APP}', f'depot_{STEAM_DEPOT}')
    return tuple(part.casefold() for part in path.parts[-4:]) == parts


def is_download(path):
    return (_steam_console_path(path)
            or (path.name == DEPOT_FOLDER and (path/METADATA/'depot.config').is_file()))


def _read_metadata(path):
    try:
        info = path.lstat()
        if (stat.S_ISREG(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 0x400
                and info.st_nlink == 1 and info.st_size <= 16384):
            entry = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(entry, dict):
                return entry
    except (OSError, ValueError):
        pass
    return {}


def _valid_identity(identity):
    return (isinstance(identity, list) and len(identity) == 2
            and all(type(value) is int and value >= 0 for value in identity) and identity[1] > 0)


def download_directory(parent, resume_file):
    """Reserve a new download or reopen one recorded by this launcher."""
    directory_identity(parent)
    target = parent/DEPOT_FOLDER
    previous = _read_metadata(resume_file) if resume_file else {}
    try:
        target.mkdir(mode=0o700)
    except FileExistsError:
        identity = directory_identity(target)
        if previous.get('folder') != str(parent) or ('directory' in previous
                                                       and previous['directory'] != identity):
            raise ValueError('Папка загрузки уже существует. Выбери другое место или укажи скачанную сборку.')
        return True
    if resume_file is not None:
        identity = directory_identity(target)
        record = {'folder': str(parent)}
        if identity:
            record['directory'] = identity
        resume_file.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(resume_file, (json.dumps(record)+'\n').encode())
    return False


def record_download(result, receipt):
    source = Path(result['game'])
    if not is_download(source) or not result.get('tree_fingerprint'):
        return False
    receipt.parent.mkdir(parents=True, exist_ok=True)
    record = {'source': result['game'], 'fingerprint': result['tree_fingerprint']}
    previous = _read_metadata(receipt.with_name(RESUME))
    owner = previous.get('directory')
    if (source.name == DEPOT_FOLDER and previous.get('folder') == str(source.parent)
            and _valid_identity(owner) and directory_identity(source) == owner):
        record['directory'] = owner
    atomic_write(receipt, (json.dumps(record)+'\n').encode())
    return True


def read_record(receipt):
    try:
        record = _read_metadata(receipt)
        source = Path(record['source'])
        fingerprint = record['fingerprint']
        if (source.is_absolute() and '..' not in source.parts
                and (source.name == DEPOT_FOLDER or _steam_console_path(source))
                and re.fullmatch(r'[a-f0-9]{64}', fingerprint)
                and ('directory' not in record
                     or (source.name == DEPOT_FOLDER and _valid_identity(record['directory'])))):
            return record
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def location(record, client):
    source = Path(record['source'])
    relative = Path('.solbreaker-resources')/f'{STEAM_MANIFEST}-{record["fingerprint"][:16]}'
    resources = client.expanduser().resolve().parent/relative
    old_location = source.parent/relative
    if not resources.exists() and _marker(old_location) == record:
        return old_location
    return resources


def _marker(path):
    return _read_metadata(path/MARKER)


def is_managed_source(path):
    marker = _marker(path)
    return (path.parent.name == '.solbreaker-resources' and isinstance(marker, dict)
            and re.fullmatch(r'[a-f0-9]{64}', str(marker.get('fingerprint', ''))) is not None
            and path.name == f'{STEAM_MANIFEST}-{marker["fingerprint"][:16]}')


def original_download(path):
    """Locate optional depots left alongside a launcher-managed download."""
    if is_managed_source(path):
        source = (_marker(path) or {}).get('source')
        if isinstance(source, str):
            candidate = Path(source)
            if candidate.is_absolute() and candidate.name == DEPOT_FOLDER and '..' not in candidate.parts:
                return candidate
    return None


def _tree(path):
    return resource_tree_facts(path, include_change_time=False)['fingerprint']


def _only_depot_files(path, *, complete):
    names = {name for name, _, _ in json.loads(gzip.decompress(CATALOG.read_bytes()))}
    actual = {file.relative_to(path).as_posix() for file in path.rglob('*')
              if file.is_file() and file.relative_to(path).parts[0] != METADATA}
    if actual-names or (complete and actual != names):
        raise ValueError('В папке депота есть лишние или отсутствуют игровые файлы.')


def _separate(source, *paths):
    if any(path.is_relative_to(source) or source.is_relative_to(path) for path in paths):
        raise ValueError('Папка загрузки должна быть отдельно от клиента, сервера и хранилища.')


def stage(record, destination, *, progress=None):
    source = Path(record['source'])
    _separate(source, destination)
    if destination.resolve() != destination:
        raise ValueError('Хранилище ресурсов должно находиться на диске без ссылок.')
    if destination.exists():
        if _marker(destination) != record:
            raise ValueError('Папка ресурсов уже занята.')
        inspect_game(destination)
        return
    if (source.resolve(strict=True) != source or not is_download(source)
            or _tree(source) != record['fingerprint']):
        raise ValueError('Депот изменился. Проверь скачанные файлы ещё раз.')
    _only_depot_files(source, complete=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    from .staging import temporary_build
    with temporary_build(destination, 'resources') as built:
        copy_resource_tree(source, built, progress=progress, share=lambda _: True, ignore=(METADATA,))
        if _tree(source) != record['fingerprint']:
            raise ValueError('Депот изменился во время подготовки ресурсов.')
        inspect_game(built)
        atomic_write(built/MARKER, (json.dumps(record)+'\n').encode())
        activate_no_replace(built, destination)


def _bind_local_server(state, client, client_manifest, game, source, destination):
    state, server = ensure_lab(state)
    if not any(Path(server.get(key, server['game'])).resolve() in (source, destination, game)
               for key in ('game', 'source_game')):
        return
    if server.get('client_only') or (server['version'], server['exe_sha256']) != (
            client_manifest['version'], client_manifest['exe_sha256']):
        raise ValueError('Сборка подготовленного клиента не соответствует локальному серверу.')
    if state.is_relative_to(client) or client.is_relative_to(state):
        raise ValueError('Папки клиента и сервера должны быть отдельными.')
    if server.get('resource_client') and Path(server['resource_client']).resolve() != client:
        raise ValueError('Локальный сервер использует другой подготовленный клиент.')
    current = dict(server, game=str(destination), resource_client=str(client))
    current.pop('source_game', None)
    if current != server:
        atomic_write(state/'manifest.json', (json.dumps(current, indent=2)+'\n').encode())


def _move_client_source(client, manifest, source, destination):
    if is_prepared_linked_client(manifest):
        from .platform_runtime import require_executable_idle

        require_executable_idle(client/'client/wotblitz.exe')

        def scan_failed(error):
            raise error

        # A relink interrupted midway still works while both trees exist.
        redirects = []
        for base, directories, files in os.walk(client/'client', followlinks=False, onerror=scan_failed):
            for name in directories + files:
                path = Path(base)/name
                if not path.is_symlink():
                    continue
                target = path.resolve(strict=False)
                if target.is_relative_to(source):
                    replacement = destination/target.relative_to(source)
                    if not replacement.exists():
                        raise ValueError(f'В хранилище не найден ресурс клиента: {replacement}')
                    redirects.append((path, replacement))
        for path, replacement in redirects:
            with tempfile.TemporaryDirectory(prefix='.depot-link-', dir=path.parent) as scratch:
                link = Path(scratch)/'resource'
                link.symlink_to(replacement, target_is_directory=replacement.is_dir())
                os.replace(link, path)
    updated = dict(manifest)
    for key in ('game', 'source_game'):
        if updated.get(key) and Path(updated[key]).resolve() == source:
            updated[key] = str(destination)
    atomic_write(client/'manifest.json', (json.dumps(updated, indent=2)+'\n').encode())
    return updated


def _check_download(record, source):
    if (source.resolve(strict=True) != source or not is_download(source)
            or _tree(source) != record['fingerprint']):
        raise ValueError('Депот изменился после установки. Папка оставлена на месте.')


def _require_owner(record, path):
    if directory_identity(path) != record['directory']:
        raise ValueError('Папка загрузки была заменена и оставлена на месте.')


def _retired_path(record, source):
    return source.with_name(f'.solbreaker-delete-{record["fingerprint"][:16]}')


def pending_retirement(receipt, client, manifest):
    """Find a failed cleanup only after the client switched to owned resources.

    The normal cleanup job rechecks the client, the server, the download
    identity and its contents while holding their respective locks.
    """
    record = read_record(receipt)
    if not record or 'directory' not in record:
        return None
    try:
        source = Path(record['source'])
        destination = location(record, client)
        game = manifest.get('source_game') or manifest.get('game')
        if (not game or Path(game).resolve() != destination or not directory_identity(destination)
                or _marker(destination) != record):
            return None
        retired = _retired_path(record, source)
        if os.path.lexists(source) and os.path.lexists(retired):
            return None
        _require_owner(record, source if os.path.lexists(source) else retired)
        return source, destination
    except (OSError, ValueError, TypeError):
        return None


def _retire_download(record, source):
    if source.name != DEPOT_FOLDER or not _valid_identity(record.get('directory')):
        return
    retired = _retired_path(record, source)
    if sys.platform == 'win32':
        from .platform_io import windows_directory_guard, windows_directory_renamer

        with windows_directory_guard(source.parent):
            if os.path.lexists(source):
                _validate_download_for_retirement(record, source)
                with windows_directory_renamer(source) as rename:
                    _require_owner(record, source)
                    if os.path.lexists(retired):
                        raise FileExistsError(f'Cleanup folder already exists: {retired}')
                    rename(retired)
            if os.path.lexists(retired):
                # Keep the root and its parent chain in place during traversal.
                with windows_directory_guard(retired):
                    _validate_retired(record, retired)
                    for child in retired.iterdir():
                        if child.is_dir():
                            shutil.rmtree(child)
                        else:
                            child.unlink()
                _require_owner(record, retired)
                retired.rmdir()
    else:
        if os.path.lexists(source):
            _validate_download_for_retirement(record, source)
            activate_no_replace(source, retired)
        if os.path.lexists(retired):
            _validate_retired(record, retired)
            shutil.rmtree(retired)


def _validate_download_for_retirement(record, source):
    _require_owner(record, source)
    _check_download(record, source)
    _only_depot_files(source, complete=True)
    _require_owner(record, source)


def _validate_retired(record, retired):
    _require_owner(record, retired)
    _tree(retired)
    _only_depot_files(retired, complete=False)


def cleanup(record, destination, client, state=None):
    source = Path(record['source'])
    client = Path(client).expanduser().resolve(strict=True)
    state = Path(state).expanduser().resolve(strict=True) if state is not None else None
    _separate(source, destination, client)
    if state is not None:
        _separate(source, state)
    if destination.resolve(strict=True) != destination or _marker(destination) != record:
        raise ValueError('Хранилище ресурсов не найдено.')
    inspect_game(destination)
    with account_access(state/'private') if state is not None else nullcontext():
        with client_configuration_access(client):
            client, manifest = ensure_lab(client)
            original = Path(manifest.get('source_game') or manifest['game']).resolve()
            if original == source and (is_prepared_copy(manifest) or is_prepared_linked_client(manifest)):
                _check_download(record, source)
                manifest = _move_client_source(client, manifest, source, destination)
            elif original != destination:
                raise ValueError('Клиент ещё использует исходную папку депота.')
            game, _ = prepared_server_resources(client, manifest)
            if state is not None:
                _bind_local_server(state, client, manifest, game, source, destination)
            _retire_download(record, source)


def previous_installation(client, game='', receipt=None):
    """Locate a prepared 11.21 lab or a download we own, never adopt Steam."""
    from .steam_depot import PREVIOUS_MANIFEST, PREVIOUS_SHA256, PREVIOUS_VERSION
    from .platform_io import read_regular_file

    client = Path(client).expanduser().absolute()
    if os.path.lexists(client/'manifest.json'):
        try:
            manifest = json.loads(read_regular_file(client/'manifest.json', 4 << 20))
            if (isinstance(manifest, dict) and manifest.get('client_only') is True
                    and manifest.get('resource_policy') in ('links', 'copy')
                    and manifest.get('version') == PREVIOUS_VERSION
                    and manifest.get('exe_sha256') == PREVIOUS_SHA256
                    and Path(manifest['client']) == client/'client'
                    and Path(manifest['game']).is_absolute()):
                return client, Path(manifest.get('source_game') or manifest['game'])
        except (ValueError, KeyError, TypeError, OSError):
            pass
        return None

    record = _read_metadata(receipt) if receipt else {}
    candidates = [Path(game).expanduser()] if game else []
    if candidates and is_managed_source(candidates[0]):
        # A previous download receipt may still point at an older installation.
        return None
    if isinstance(record.get('source'), str):
        candidates.append(Path(record['source']))
    for path in candidates:
        try:
            if not path.is_absolute() or not directory_identity(path):
                continue
            marker = _marker(path)
            managed = (path.parent.name == '.solbreaker-resources'
                       and re.fullmatch(r'[a-f0-9]{64}', str(marker.get('fingerprint', '')))
                       and path.name == f'{PREVIOUS_MANIFEST}-{marker["fingerprint"][:16]}')
            owned = (path.name == f'Solbreaker-depot-{PREVIOUS_MANIFEST}'
                     and record.get('source') == str(path)
                     and directory_identity(path) == record.get('directory'))
            if (managed or owned) and (path/'wotblitz.exe').is_file():
                return None, path
        except (OSError, ValueError):
            continue
    return None


def delta_sources(client, source, receipt=None):
    """Find usable old files even when a standalone copy lost its original depot."""
    from .steam_depot import PREVIOUS_MANIFEST
    sources = []
    if client:
        root = client/'client'
        directory_identity(root/'Data')
        _separate(client, source.resolve())
        sources.append((root, True))
    if (source/'Data').is_dir() and (source/'wotblitz.exe').is_file():
        source = source.resolve(strict=True)
        marker = _marker(source)
        shared = (source.parent.name == '.solbreaker-resources'
                  and bool(re.fullmatch(r'[a-f0-9]{64}', str(marker.get('fingerprint', ''))))
                  and source.name == f'{PREVIOUS_MANIFEST}-{marker["fingerprint"][:16]}')
        record = _read_metadata(receipt) if receipt else {}
        owned = (source.name == f'Solbreaker-depot-{PREVIOUS_MANIFEST}'
                 and record.get('source') == str(source) and _valid_identity(record.get('directory'))
                 and directory_identity(source) == record['directory'])
        sources.append((source, shared or owned))
    if not sources:
        raise ValueError('Не найдены пригодные файлы 11.21. Используй обычную установку.')
    return sources


def delta_resources(client, sources, fetch, *, progress, cancelled, before_publish):
    """Journal the new tree before its atomic activation, never modify the seed."""
    from .steam_depot import build_delta
    from .staging import temporary_build

    parent = client.parent/'.solbreaker-resources'
    parent.mkdir(exist_ok=True, parents=True)
    directory_identity(parent)
    with temporary_build(parent/str(STEAM_MANIFEST), 'delta') as folder:
        folder.mkdir(mode=0o700)
        facts = build_delta(folder, sources, fetch, progress=progress, cancelled=cancelled)
        fingerprint = facts['tree_fingerprint']
        destination = parent/f'{STEAM_MANIFEST}-{fingerprint[:16]}'
        record = dict(source=str(sources[0][0]), fingerprint=fingerprint,
                      manifest=STEAM_MANIFEST, upgrade=True)
        built = folder/'resources'
        atomic_write(built/MARKER, (json.dumps(record)+'\n').encode())
        identity = directory_identity(built)
        before_publish(dict(identity=identity, record=record))
        activate_no_replace(built, destination)
        return dict(facts, game=str(destination))


def discard_delta(client, resource):
    """Remove only this transaction's new tree, after all live paths rolled back."""
    from .staging import only_files

    record = resource['record']
    if (record.get('manifest') != STEAM_MANIFEST or record.get('upgrade') is not True
            or not re.fullmatch(r'[a-f0-9]{64}', record['fingerprint'])):
        raise ValueError('Некорректная запись обновления ресурсов.')
    parent = client.parent/'.solbreaker-resources'
    destination = parent/f'{STEAM_MANIFEST}-{record["fingerprint"][:16]}'
    identity = resource['identity']
    if (not _valid_identity(identity) or not os.path.lexists(destination)
            or directory_identity(destination) != identity or _marker(destination) != record):
        return
    names = {name for name, _, _ in json.loads(gzip.decompress(CATALOG.read_bytes()))}
    if only_files(destination, names | {MARKER}) and directory_identity(destination) == identity:
        shutil.rmtree(destination)
