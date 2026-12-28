"""Prepare an independent client from the owner's pinned game and public profile."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil

from .connection import REGIONS, atomic_write, connect_client
from .managed_depot import MARKER, is_managed_source
from .resource_copy import activate_no_replace, copy_resource_tree, resource_tree_facts
from .resource_source import CLIENT_DEPOT_REQUIRED, inspect_game, lacks_client_resources
from .setup_progress import report, report_copy, report_link
from .staging import temporary_build


def proton_script(proton):
    """Launch the lab executable in its own Proton prefix without Steam's app bootstrap."""
    # Proton 'run' goes through steam.exe. It can replace STEAM_COMPAT_DATA_PATH
    # with Steam's compatdata/444200 even when the initial WINEPREFIX is private.
    # getcompatpath performs Proton's prefix setup, which runinprefix skips.
    return """#!/usr/bin/env bash
set -euo pipefail
cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")"
proton=""" + shlex.quote(str(proton)) + """
unset SteamAppId SteamGameId SteamOverlayGameId STEAM_COMPAT_APP_ID WINEPREFIX
unset STEAM_COMPAT_MEDIA_PATH STEAM_COMPAT_SHADER_PATH STEAM_COMPAT_INSTALL_PATH
export STEAM_COMPAT_DATA_PATH="$PWD/runtime/proton"
export STEAM_COMPAT_CLIENT_INSTALL_PATH="$PWD/runtime/steam"
for path in runtime runtime/proton runtime/proton/pfx runtime/steam; do
    if [[ -L "$path" ]]; then
        echo "Expected a private lab directory: $path" >&2
        exit 1
    fi
done
mkdir -p "$STEAM_COMPAT_DATA_PATH" "$STEAM_COMPAT_CLIENT_INSTALL_PATH"
export PROTON_USE_XALIA=0 DISABLE_VK_LAYER_VALVE_steam_fossilize_1=1
export WINEDLLOVERRIDES="d3d11=n,b;dxgi=n,b;steamclient,steamclient64,lsteamclient,lsteamclient64=${WINEDLLOVERRIDES:+;$WINEDLLOVERRIDES}"
cd client
"$proton" getcompatpath "$PWD" >/dev/null
exec "$proton" runinprefix "$PWD/wotblitz.exe" "$@"
"""


def upgrade_proton_script(script, proton):
    """Migrate only Solbreaker's stock Linux wrapper. Preserve custom launchers."""
    if not proton or not script.is_file() or script.is_symlink():
        return
    lines = script.read_bytes().splitlines()
    if len(lines) != 10 or not lines[4].startswith(b'export STEAM_COMPAT_CLIENT_INSTALL_PATH='):
        return
    if lines[:4] != [b'#!/usr/bin/env bash', b'set -euo pipefail',
                     b'cd -- "$(dirname -- "${BASH_SOURCE[0]}")"',
                     b'export STEAM_COMPAT_DATA_PATH="$PWD/runtime/proton"']:
        return
    if lines[5:-1] != [b'export SteamAppId=444200 SteamGameId=444200',
                       b'export WINEDLLOVERRIDES="d3d11=n,b${WINEDLLOVERRIDES:+;$WINEDLLOVERRIDES}"',
                       b'mkdir -p "$STEAM_COMPAT_DATA_PATH"', b'cd client']:
        return
    launch = f'exec {shlex.quote(str(proton))} run "$PWD/wotblitz.exe"'.encode()
    if lines[-1] not in (launch, launch + b' "$@"'):
        return
    atomic_write(script, proton_script(proton).encode())
    script.chmod(0o755)


def prepare(game, destination, profile, *, windows=False, proton=None, steam=None):
    report('Проверяем версию и файлы игры…')
    facts = inspect_game(game)
    game = Path(facts['game'])
    if lacks_client_resources(game):
        raise ValueError(CLIENT_DEPOT_REQUIRED)
    destination = Path(destination).expanduser().absolute()
    profile = Path(profile).resolve(strict=True)
    if destination.exists() or destination.is_symlink():
        raise ValueError('Choose an absent client directory')
    if windows and len(str(destination/'client'/'wotblitz.exe')) >= 260:
        raise ValueError('Choose a shorter client path. The pinned game supports paths shorter than 260 characters')
    if destination == game or game in destination.parents or destination in game.parents:
        raise ValueError('Client directory must be separate from game resources')
    if not windows:
        # Older launchers still pass --steam. No Steam installation or app prefix is needed.
        if proton is None:
            raise ValueError('Linux client preparation requires --proton')
        proton = Path(proton).expanduser().resolve(strict=True)
        if not proton.is_file():
            raise ValueError('Provide an installed Proton executable')
    destination.parent.mkdir(parents=True, exist_ok=True)
    shared = (windows and is_managed_source(game) and
              game.stat().st_dev == destination.parent.stat().st_dev)
    inventory_options = dict(include_change_time=not shared)
    source_facts = resource_tree_facts(game, **inventory_options) if windows else None
    required = (1 << 30) + (source_facts['allocated_bytes'] if windows and not shared else 0)
    from . import client_dll, client_tls, client_ui, replay_ui, scene_quality
    from .client_registration import install as install_registration
    with temporary_build(destination, 'installation') as stage:
        if windows and shutil.disk_usage(destination.parent).free < required:
            raise ValueError('Client copy requires the full game size plus 1 GiB of free space')
        stage.mkdir(mode=0o700)
        client = stage/'client'
        management = (*REGIONS, 'server_config_urls.yaml.dvpl', 'loginapp_wot.pubkey.dvpl')
        if windows:
            private = {'wotblitz.exe', *(f'Data/{name}' for name in management)}
            report('Подключаем общие ресурсы игры…' if shared else
                   'Копируем ресурсы игры. Это может занять несколько минут…')
            copy_resource_tree(game, client, progress=report_link if shared else report_copy,
                               share=(lambda name: name not in private) if shared else None,
                               ignore=(MARKER,))
        else:
            report('Подключаем ресурсы отдельного клиента…')
            client.mkdir()
            for item in game.iterdir():
                if item.name not in ('Data', 'wotblitz.exe', MARKER):
                    (client/item.name).symlink_to(item, target_is_directory=item.is_dir())
            (client/'Data').mkdir()
            for item in (game/'Data').iterdir():
                if item.name not in management:
                    (client/'Data'/item.name).symlink_to(item, target_is_directory=item.is_dir())
        # Management resources are independent files for both resource policies.
        for name in management:
            shutil.copyfile(game/'Data'/name, client/'Data'/name)
        (stage/'private').mkdir(mode=0o700)
        (stage/'documents').mkdir()
        report('Настраиваем клиент, интерфейс и подключение…')
        if not (client/'wotblitz.exe').is_file():
            shutil.copyfile(game/'wotblitz.exe', client/'wotblitz.exe')
        client_dll.install(stage)
        import yaml
        from .bootstrap import initial_regions
        regions = initial_regions(game, 'http://127.0.0.1:18080')
        (stage/'regions.yaml').write_text(yaml.safe_dump(regions, sort_keys=False, allow_unicode=True), encoding='utf-8')
        manifest = dict(facts, client=str(client), documents=str(stage/'documents'), hangar='default',
                        client_exe_sha256=facts['exe_sha256'], client_only=True,
                        resource_policy='copy' if windows else 'links',
                        runtime='windows-native' if windows else 'linux-proton', http_port=18080, login_port=20016)
        manifest_path = stage/'manifest.json'
        atomic_write(manifest_path, (json.dumps(manifest, indent=2)+'\n').encode())
        connect_client(stage, profile)
        client_ui.install_ui_guards(stage)
        client_ui.install_chat_filter(stage, json.loads(manifest_path.read_text(encoding='utf-8')))
        from .client_practice_picker import install as install_target_picker
        install_target_picker(stage)
        from .client_reticle import install as install_reticle
        manifest = install_reticle(stage, json.loads(manifest_path.read_text(encoding='utf-8')))
        from .client_time_stop import install as install_time_stop
        install_time_stop(stage)
        client_ui.install_training_maps(stage, manifest)
        replay_ui.install(stage)
        scene_quality.install(stage)
        install_registration(stage)
        from .client_classic_maps import install_available
        install_available(stage, manifest, destination=destination)
        if windows:
            from .management_tasks import refresh_client_resources
            refresh_client_resources(stage, json.loads(manifest_path.read_text(encoding='utf-8')), 'original')
        client_tls.configure_environment({}, stage, json.loads(manifest_path.read_text(encoding='utf-8')))
        if windows and resource_tree_facts(game, **inventory_options) != source_facts:
            raise ValueError('Game resources changed during client preparation')
        atomic_write(client/'steam_appid.txt', b'444200\n')
        if windows:
            (stage/'start-client.cmd').write_bytes(
                b'@echo off\r\nset SteamAppId=444200\r\nset SteamGameId=444200\r\ncd /d "%~dp0client"\r\nstart "" "wotblitz.exe"\r\n')
        else:
            script = proton_script(proton)
            (stage/'start-client.sh').write_text(script, encoding='utf-8')
            (stage/'start-client.sh').chmod(0o755)
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest.update(client=str(destination/'client'), documents=str(destination/'documents'))
        if proton is not None:
            manifest['proton'] = str(proton)
        atomic_write(manifest_path, (json.dumps(manifest, indent=2)+'\n').encode())
        report('Сохраняем подготовленный клиент…')
        activate_no_replace(stage, destination)
    return dict(client=str(destination), runtime=manifest['runtime'],
                executable_sha256=manifest['client_exe_sha256'])


def prepare_replacement(lab, manifest, game, folder, settings):
    """Use the ordinary installer, without generating a new account or Proton prefix."""
    from .build_info import BUILD_SHA256, VERSION
    from .connection import ensure_lab, profile_from_installation
    from .management_tasks import refresh_client_resources

    profile = profile_from_installation(lab, manifest)
    if profile['server_id'] != manifest.get('server_id'):
        raise ValueError('Профиль клиента не соответствует сохранённому подключению.')
    profile.update(game_version=VERSION, exe_sha256=BUILD_SHA256)
    connection = folder/'profile.json'
    atomic_write(connection, json.dumps(profile).encode())
    windows = manifest['resource_policy'] == 'copy'
    incoming = folder/'incoming'
    options = {} if windows else dict(proton=manifest.get('proton') or settings.proton)
    prepare(game, incoming, connection, windows=windows, **options)
    if not windows or settings.map_lighting != 'original':
        refresh_client_resources(incoming, ensure_lab(incoming)[1], settings.map_lighting)
    from .client_hangar import reapply
    reapply(lab, manifest, incoming)
    return incoming
