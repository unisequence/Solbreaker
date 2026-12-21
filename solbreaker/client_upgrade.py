"""Transactional 11.21 -> 11.22 migration of a launcher's own client and server."""
from contextlib import ExitStack, suppress
import gzip
import json
import os
from pathlib import Path
import shutil
import stat

from . import managed_depot, packs, steam_depot
from .build_info import BUILD_SHA256, VERSION
from .client_lock import client_configuration_access
from .connection import (atomic_write, ensure_lab, profile_from_installation,
                         read_connection_profile)
from .platform_io import directory_identity, read_regular_file
from .platform_runtime import require_executable_idle
from .resource_copy import activate_no_replace, sha256
from .storage import account_access

# Deliberately exclude documents, the Proton prefix, account DB, keys, local
# settings, launch scripts and original mod archives from the swap.
_DESTINATIONS = (
    'client', 'regions.yaml', 'private/packs/backups', 'private/packs/installed.json',
    'private/proving-ground.json', 'private/sense-lobby.json',
    'private/solbreaker_football.json', 'private/overrides-11.21', 'private/hangar-stock', 'manifest.json',
)
_SERVER_FILES = ('manifest.json', 'connection.json')
_WORK = 'upgrade-11.22'


def _write(path, document):
    atomic_write(path, (json.dumps(document, indent=2)+'\n').encode())


def _document(path):
    data = json.loads(read_regular_file(path, 4 << 20))
    if not isinstance(data, dict):
        raise ValueError(f'Некорректный файл установки: {path.name}')
    return data


def _archives(lab):
    root = lab/'private/packs'
    if not os.path.lexists(root):
        return []
    directory_identity(root)
    if not os.path.lexists(root/'installed.json'):
        return []
    entries = packs.list_packs(lab)
    archives = []
    for record in entries:
        pack_id = record['id']
        if not packs._PACK_ID_RE.fullmatch(pack_id):
            raise ValueError('Некорректный идентификатор мода.')
        directory_identity(root/'archives')
        archive = root/'archives'/f'{pack_id}.sbpack'
        if (not stat.S_ISREG(archive.lstat().st_mode) or archive.resolve() != archive
                or sha256(archive) != record['sha256']
                or packs.inspect_pack(archive)['id'] != pack_id):
            raise ValueError(f'Не удалось проверить архив мода {pack_id}.')
        archives.append((archive, record))
    return archives


def _restore_imports(lab, incoming):
    """Reuse independently generated models, rebuilding only their catalog entries."""
    from .wot_pc.required import branches, _missing_vehicles
    from .wot_pc.pipeline import register_vehicle_and_modules
    from .wot_pc.branches.czech_lt import SQUALL

    registered = []
    for branch, (specs, _) in branches().items():
        if branch == 'czech-lt':
            # This premium is optional and is absent from the required roster.
            specs = {**specs, SQUALL.tag: SQUALL}
        missing = _missing_vehicles(lab/'client/Data', list(specs.values()))
        for tag, spec in specs.items():
            if tag in missing:
                continue
            tracked = branch not in ('ebr', 'uk-wheeled')
            options = {}
            if tracked:
                options = dict(gun_price_mult=16000, engine_price_mult=14000, pitch_str='-15 5',
                               gun_fx='wpn_shot_large' if spec.vehicle_class == 'heavyTank' else 'wpn_shot_main')
            register_vehicle_and_modules(incoming/'client', None, spec,
                                         has_stock_turret_gun=False, **options)
            registered.append(spec)
    if _missing_vehicles(incoming/'client/Data', registered):
        raise ValueError('Не удалось перенести импортированную технику WoT PC.')
    return len(registered)


def _carry_over(lab, incoming, manifest, archives, cancelled):
    """Keep local additions. Never let a modified stock file replace a new patch."""
    index = json.loads(steam_depot.UPGRADE_INDEX.read_text(encoding='utf-8'))
    stock = {p: d for p, _, d in json.loads(gzip.decompress(steam_depot.CATALOG.read_bytes()))}
    original = {**stock, **index['changed'], **index['removed']}
    root, target = lab/'client', incoming/'client'
    pack_files = {p for _, rec in archives for k in ('created_files', 'modified_files') for p in rec[k]}
    generated = {'d3d11.dll', 'steam_appid.txt', 'Data/tfs-ca.pem'}
    from .connection import REGIONS
    generated.update('Data/'+name for name in (*REGIONS, 'server_config_urls.yaml.dvpl',
                                                'loginapp_wot.pubkey.dvpl'))
    # Avoid archiving old generated scenes as user overrides. Use their
    # content receipts, never a filename or directory wildcard on its own.
    patched = dict(index.get('generated', {}))
    for filename in ('proving-ground.json', 'solbreaker_football.json', 'sense-lobby.json'):
        if (lab/'private'/filename).is_file():
            receipt = _document(lab/'private'/filename)
            if receipt.get('format') == 'solbreaker-dev-map/v1' and isinstance(receipt.get('files'), dict):
                patched.update((p, digest) for p, digest in receipt['files'].items()
                               if p.startswith('Data/3d/Maps/') and Path(p).name.startswith('solbreaker_'))
    def check_special(path):
        # The Linux installer will recreate these exact mappings. Do not lose
        # custom links, junctions or special files when swapping the tree.
        relative = path.relative_to(root)
        if (manifest['resource_policy'] == 'links' and path.is_symlink()
                and path.readlink() == Path(manifest['game'])/relative):
            return
        raise ValueError(f'В клиенте есть нестандартная ссылка или файл: {relative.as_posix()}')

    preserved = 0
    for name in steam_depot._regular_tree(root, check_special=check_special):
        if cancelled():
            raise InterruptedError('Обновление остановлено.')
        if name in pack_files or name in generated:
            continue
        path = root/name
        dest = target/name
        if name in original or os.path.lexists(dest):
            if dest.is_file() and os.path.samefile(path, dest):
                continue
            digest = sha256(path)
            if (digest in (original.get(name), stock.get(name), patched.get(name))
                    or digest == manifest.get('ui_overrides', {}).get(name.removeprefix('Data/'))
                    or (dest.is_file() and sha256(dest) == digest)):
                continue
            # A user edited a stock file or their file collides with new
            # content. Preserve it separately, without applying it to 11.22.
            if not name.startswith('shaders/'):
                saved = incoming/'private/overrides-11.21'/name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, saved)
                preserved += 1
                continue
        if name.startswith('Data/'):
            dest = packs._materialize_parents(target, name)
        else:
            # Retain ordinary client-local files (logs, shader overrides,
            # notes), without following a resource directory back to Steam.
            if dest.parent.resolve() != dest.parent:
                saved = incoming/'private/overrides-11.21'/name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, saved)
                preserved += 1
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() or dest.is_symlink():
            if not name.startswith('shaders/'):
                raise ValueError(f'Конфликт файлов при обновлении: {name}')
            dest.unlink()
        shutil.copyfile(path, dest)
    return preserved


def _server_update(state, lab, source, settings, manifest):
    if not state or not (state/'manifest.json').exists():
        return {}
    server = _document(state/'manifest.json')
    if server.get('client_only') or server.get('version') != steam_depot.PREVIOUS_VERSION:
        return {}
    if server.get('resource_client') and Path(server['resource_client']).resolve() != lab:
        if settings.local_connection:
            raise ValueError('Локальный сервер привязан к другой установке.')
        return {}
    allowed = {source.resolve()}
    if lab:
        allowed.update((lab/'client', Path(manifest['game']).resolve()))
    if (not server.get('resource_client') and not any(
            Path(server[key]).resolve() in allowed for key in ('source_game', 'game') if server.get(key))):
        if settings.local_connection:
            raise ValueError('Локальный сервер привязан к другой установке.')
        return {}
    if (server.get('exe_sha256') != steam_depot.PREVIOUS_SHA256
            or Path(server['client']) != state/'client'):
        raise ValueError('Неверная сборка локального сервера.')
    directory_identity(state/'client/Data')
    profile = profile_from_installation(state, server)
    connection = state/'connection.json'
    if connection.exists() and read_connection_profile(connection).get('server_id') != profile['server_id']:
        raise ValueError('Профиль локального сервера принадлежит другому серверу.')
    profile.update(game_version=VERSION, exe_sha256=BUILD_SHA256)
    if lab:
        server.update(game=str(lab/'client'), resource_client=str(lab))
    server.update(version=VERSION, exe_sha256=BUILD_SHA256)
    for key in ('source_game', 'snapshot', 'snapshot_sha256', 'source_snapshot', 'source_snapshot_sha256'):
        server.pop(key, None)
    return {'manifest.json': server, 'connection.json': profile}


def _rollback(lab, state, folder, receipt):
    for name in reversed(_SERVER_FILES):
        if name not in receipt['server']:
            continue
        if receipt['server'][name]:
            atomic_write(state/name, read_regular_file(folder/'server'/name, 4 << 20))
        else:
            (state/name).unlink(missing_ok=True)
    for name in reversed(_DESTINATIONS):
        if name not in receipt['client']:
            continue
        previous = folder/'previous'/name
        new = folder/'incoming'/name
        if os.path.lexists(previous) or not receipt['client'][name]:
            if not os.path.lexists(new) and os.path.lexists(lab/name):
                activate_no_replace(lab/name, new)
            if os.path.lexists(previous):
                activate_no_replace(previous, lab/name)


def _recover(client, state, folder):
    identity = directory_identity(folder)
    receipt = _document(folder/'transaction.json')
    if (not identity or receipt.get('identity') != identity or receipt.get('lab') != str(client)
            or receipt.get('state') != str(state) or receipt.get('phase') not in ('preparing', 'swap', 'done')):
        raise ValueError('Обнаружена неизвестная папка обновления. Файлы сохранены.')
    if receipt['phase'] == 'swap':
        if folder.parent.parent != client and receipt['client']:
            raise ValueError('Запись обновления относится к другому клиенту.')
        _rollback(client, state, folder, receipt)
    complete = receipt['phase'] == 'done'
    if not complete and receipt.get('resource'):
        managed_depot.discard_delta(client, receipt['resource'])
    shutil.rmtree(folder)
    if complete:
        upgraded = bool(receipt['client'])
        manifest = _document((client if upgraded else state)/'manifest.json')
        return dict(game=manifest['game'], upgraded=upgraded)


def _publish(lab, state, folder, server, receipt):
    incoming = folder/'incoming'
    targets = {}
    if lab:
        manifest = _document(incoming/'manifest.json')
        manifest.update(client=str(lab/'client'), documents=str(lab/'documents'))
        _write(incoming/'manifest.json', manifest)
        targets = {n: os.path.lexists(lab/n) for n in _DESTINATIONS if (incoming/n).exists()}
    for name, exists in targets.items():
        directory_identity((lab/name).parent)
        if exists and (name == 'private/overrides-11.21' or (lab/name).resolve() != lab/name):
            raise ValueError(f'Путь занят при обновлении: {name}')
    if server:
        (folder/'server').mkdir()
    for name in server:
        if os.path.lexists(state/name):
            atomic_write(folder/'server'/name, read_regular_file(state/name, 4 << 20))
    receipt.update(phase='swap', client=targets,
                   server={name: (folder/'server'/name).is_file() for name in server})
    _write(folder/'transaction.json', receipt)
    for name, exists in targets.items():
        if exists:
            backup = folder/'previous'/name
            backup.parent.mkdir(parents=True, exist_ok=True)
            activate_no_replace(lab/name, backup)
        activate_no_replace(incoming/name, lab/name)
    for name, data in server.items():
        _write(state/name, data)
    if lab:
        ensure_lab(lab)
    if server:
        ensure_lab(state)
    _write(folder/'transaction.json', dict(receipt, phase='done'))


def _prepare_client(lab, game, folder, settings, manifest, archives, progress, cancelled):
    from .client_setup import prepare_replacement
    from .resource_source import prepared_server_resources

    progress('Устанавливаем DLL, интерфейс и карты 11.22…', 0, 0)
    incoming = prepare_replacement(lab, manifest, game, folder, settings)
    progress('Восстанавливаем моды и пользовательские файлы…', 0, 0)
    preserved = _carry_over(lab, incoming, manifest, archives, cancelled)
    imports = _restore_imports(lab, incoming)
    for archive, record in archives:
        restored = packs.install_pack(incoming, archive)
        if restored['sha256'] != record['sha256']:
            raise ValueError('Архив мода изменился во время обновления.')
    prepared_server_resources(*ensure_lab(incoming))
    if cancelled():
        raise InterruptedError('Обновление остановлено.')
    require_executable_idle(lab/'client/wotblitz.exe')
    progress('Сохраняем обновлённый клиент…', 0, 0)
    return dict(packs=len(archives), imports=imports, preserved=preserved)


def _upgrade(client, state, lab, source, settings, receipt, fetch, progress, cancelled):
    manifest = None
    if lab:
        require_executable_idle(lab/'client/wotblitz.exe')
        manifest = _document(lab/'manifest.json')
        archives = _archives(lab)
    server = _server_update(state, lab, source, settings, manifest)
    sources = managed_depot.delta_sources(lab, source, receipt)
    owner = lab or (state if server else None)
    folder = owner/'private'/_WORK if owner else None
    journal = dict(phase='preparing', lab=str(client), state=str(state))

    def remember(resource):
        journal['resource'] = resource
        if folder:
            _write(folder/'transaction.json', journal)

    if folder:
        folder.mkdir(mode=0o700)
        try:
            journal['identity'] = directory_identity(folder)
            if not journal['identity']:
                raise ValueError('Не удалось определить папку обновления.')
            _write(folder/'transaction.json', journal)
        except BaseException:
            folder.rmdir()
            raise
    try:
        facts = managed_depot.delta_resources(client, sources, fetch, progress=progress,
                                               cancelled=cancelled, before_publish=remember)
        if lab:
            facts.update(_prepare_client(lab, Path(facts['game']), folder, settings, manifest,
                                         archives, progress, cancelled))
        elif server:
            server['manifest.json']['game'] = facts['game']
        if folder:
            _publish(lab, state, folder, server, journal)
    except BaseException:
        # Keep the new resources and transaction if rollback itself fails.
        # A retry recovers both under the same exclusive locks.
        if folder:
            _recover(client, state, folder)
        elif journal.get('resource'):
            managed_depot.discard_delta(client, journal['resource'])
        raise
    if folder:
        with suppress(OSError):
            shutil.rmtree(folder)
    return dict(facts, upgraded=bool(lab))


def upgrade(settings, receipt, fetch, *, progress, cancelled=lambda: False):
    """Upgrade without writing to Steam, live game files, account data or saved games."""
    client = Path(settings.client).expanduser().absolute()
    state = Path(settings.state).expanduser().absolute() if settings.state else None
    with ExitStack() as locks:
        if state and (state/'manifest.json').exists():
            managed_depot._separate(client, state)
            directory_identity(state)
            locks.enter_context(account_access(state/'private'))
        else:
            state = None
        if (client/'manifest.json').exists() or (client/'private'/_WORK).exists():
            directory_identity(client/'private')
            locks.enter_context(client_configuration_access(client))
        for owner in (client, state):
            if owner and os.path.lexists(owner/'private'/_WORK):
                completed = _recover(client, state, owner/'private'/_WORK)
                if completed:
                    return completed
        installation = managed_depot.previous_installation(client, settings.game, receipt)
        if not installation:
            raise ValueError('Подготовленный клиент или управляемое депо 11.21 не найдены.')
        return _upgrade(client, state, *installation, settings, receipt, fetch, progress, cancelled)
