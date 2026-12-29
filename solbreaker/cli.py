"""Prepare, configure and run the Solbreaker server."""
import argparse
import asyncio
import json
import logging
from pathlib import Path

from . import __version__
from .resource_source import VehicleCatalogError
from .setup_progress import report_catalog_error


def main(argv=None):
    parser = argparse.ArgumentParser(prog='solbreaker', description='Solbreaker tank server')
    parser.add_argument('--version', action='version', version=f'Solbreaker {__version__}')
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init', help='Prepare fresh server state from owned game resources')
    init.add_argument('--game', type=Path, required=True)
    init.add_argument('--state', type=Path, default=Path('data'))
    init.add_argument('--http-port', type=int, default=18080)
    init.add_argument('--login-port', type=int, default=20016)
    init.add_argument('--vehicle', default='usa/M2_lt')
    init.add_argument('--username', default='admin@solbreaker.local')
    serve = commands.add_parser('serve', help='Run the headless game server')
    serve.add_argument('--version', action='version', version=f'Solbreaker {__version__}')
    serve.add_argument('--stop-on-stdin', action='store_true', help=argparse.SUPPRESS)
    serve.add_argument('--sandbox', action='store_true', help='Allow sandbox controls in every battle')
    serve.add_argument('--state', type=Path, default=Path('data'))
    serve.add_argument('--resource-client', type=Path, help='prepared client to use for server resources')
    serve.add_argument('--log-file', type=Path)
    serve.add_argument('--diagnostic-log', nargs='?', const='auto', type=Path)
    benchmark = commands.add_parser('benchmark', help='Measure local server stability under scripted load')
    benchmark_source = benchmark.add_mutually_exclusive_group(required=True)
    benchmark_source.add_argument('--game', type=Path, help='path to the compatible Blitz files')
    benchmark_source.add_argument('--resource-client', type=Path, help='prepared full client to use for resources')
    benchmark.add_argument('--engine', choices=('owner', 'in-process'), default='owner', help='arena runtime (default: launcher owner profile)')
    benchmark.add_argument('--cold', action='store_true', help='start arenas while launcher map metadata is still warming')
    benchmark.add_argument('--diagnostic-dir', type=Path, help='record production timing traces to a new directory')
    benchmark.add_argument('--maps', default='rudniki', help='comma-separated map keys')
    benchmark.add_argument('--scenarios', default='solo,bots', help='comma-separated solo,bots,players')
    benchmark.add_argument('--arenas', default='1', help='comma-separated concurrent arena counts (1..16)')
    benchmark.add_argument('--input-pattern', choices=('burst', 'spread'), default='burst',
                           help='send controls together or evenly phase them across each 30 Hz interval')
    benchmark.add_argument('--tanks', default='auto', help='comma-separated tank counts per arena (even 2..14 or 30 for 15v15), or auto')
    benchmark.add_argument('--seconds', type=int, default=30, help='seconds per measured run (5..3600)')
    benchmark.add_argument('--warmup', type=int, default=8, help='seconds per warmup (0..120)')
    benchmark.add_argument('--repeat', type=int, default=1, help='repetitions per case (1..10)')
    benchmark.add_argument('--seed', type=int, default=42)
    benchmark.add_argument('--vehicle', default='usa/A116_XM551')
    benchmark.add_argument('--output', type=Path, required=True, help='new JSON report file; HTML is written next to it')
    benchmark.add_argument('--stop-on-stdin', action='store_true', help=argparse.SUPPRESS)
    benchmark.add_argument('--work-dir', type=Path, help='existing folder for disposable state and caches')
    report = commands.add_parser('benchmark-report', help='Render an existing benchmark JSON report as offline HTML')
    report.add_argument('input', type=Path)
    report.add_argument('--output', type=Path, help='new HTML file (default: next to the JSON)')
    configure = commands.add_parser('configure-network', help='Apply a network TOML to idle state')
    configure.add_argument('--state', type=Path, default=Path('data'))
    configure.add_argument('--config', type=Path, required=True)
    lan = commands.add_parser('configure-lan', help='Share an idle server through a selected IPv4 network')
    lan.add_argument('--state', type=Path, default=Path('data'))
    lan.add_argument('--address', required=True)
    lan.add_argument('--subnet', required=True)
    identity = commands.add_parser('configure-server', help='Set the display name of an idle server')
    identity.add_argument('--state', type=Path, default=Path('data'))
    identity.add_argument('--name', required=True)
    export = commands.add_parser('export-connection', help='Export the public client connection profile')
    export.add_argument('--state', type=Path, default=Path('data'))
    export.add_argument('--output', type=Path, required=True)
    client = commands.add_parser('prepare-client-registration', help='Prepare native email, nickname and password registration')
    client.add_argument('--lab', type=Path, required=True)
    prepare_client = commands.add_parser('prepare-client', help='Prepare a separate client from owned game resources')
    prepare_client.add_argument('--game', type=Path, required=True)
    prepare_client.add_argument('--output', type=Path, required=True)
    preparation_profile = prepare_client.add_mutually_exclusive_group(required=True)
    preparation_profile.add_argument('--connection', type=Path)
    preparation_profile.add_argument('--url')
    prepare_client.add_argument('--windows', action='store_true')
    prepare_client.add_argument('--proton', type=Path)
    prepare_client.add_argument('--steam', type=Path)
    depot = commands.add_parser('manage-depot', help=argparse.SUPPRESS)
    depot.add_argument('phase', choices=('verify', 'stage', 'cleanup'))
    depot.add_argument('--receipt', type=Path, required=True)
    depot.add_argument('--source', type=Path)
    depot.add_argument('--resources', type=Path)
    depot.add_argument('--client', type=Path)
    depot.add_argument('--state', type=Path)
    connect = commands.add_parser('connect-client', help='Import a public server profile into an idle prepared client')
    connect.add_argument('--lab', type=Path, required=True)
    connect.add_argument('--connection', type=Path, required=True)
    t49 = commands.add_parser('restore-t49-textures', help='Restore T49 P textures from an owned Steam depot')
    t49.add_argument('--lab', type=Path, required=True)
    t49.add_argument('--source', type=Path, required=True)
    classic = commands.add_parser('install-classic-maps', help='Import the three classic maps from an owned Blitz 7.8 depot')
    classic.add_argument('--lab', type=Path, required=True)
    classic.add_argument('--source', type=Path, required=True)
    hangar = commands.add_parser('hangar', help='Choose a private hangar in an idle prepared client')
    actions = hangar.add_subparsers(dest='hangar_action', required=True)
    show = actions.add_parser('list', help='Show current selection and download sizes')
    select = actions.add_parser('apply', help='Select a built-in, cached or custom hangar')
    select.add_argument('key', help='Hangar ID from list or custom')
    select.add_argument('--source', type=Path, help='Local folder or .sbpack for custom')
    download = actions.add_parser('download', help='Cache only the chosen historical hangar')
    download.add_argument('key')
    download.add_argument('--source', type=Path, help='Import from an owned depot instead of Steam QR')
    reset = actions.add_parser('reset', help='Restore the branded default')
    for action in (show, select, download, reset):
        action.add_argument('--lab', type=Path, required=True)
    stock_exe = commands.add_parser(
        'restore-stock-exe',
        help='Download only stock 11.22 wotblitz.exe (~74 MB) via DepotDownloader QR',
    )
    stock_exe.add_argument('--lab', type=Path, required=True)
    for mode in ('gui', 'tui'):
        interface = commands.add_parser(mode, help='Open the Solbreaker management interface')
        interface.add_argument('--config', type=Path, default=Path('runtime/manager.json'))
    launch = commands.add_parser('launch-client', help='Launch an idle prepared client with its private profile')
    launch.add_argument('--lab', type=Path, required=True)
    launch_origin = launch.add_mutually_exclusive_group()
    launch_origin.add_argument('--connection', type=Path)
    launch_origin.add_argument('--url')
    launch.add_argument('--refresh-lan', action='store_true', help=argparse.SUPPRESS)
    launch.add_argument('--auto-login', action=argparse.BooleanOptionalAction, default=None)
    launch.add_argument('--replay', type=Path, help='Open a .wotbreplay file')
    from .client_atmosphere import PRESETS
    launch.add_argument('--lighting', choices=PRESETS, help='Local lighting on supported maps')
    launch.add_argument('--key-preset', choices=('numpad', 'laptop'), default='numpad',
                        help='Default sandbox keybinding preset')
    launch.add_argument('--dx11-shaders', action='store_true', help='Enable opt-in DX11 post-processing shader pack')
    backup = commands.add_parser('backup-state', help='Back up offline accounts, progress and server keys')
    backup.add_argument('--state', type=Path, default=Path('data'))
    backup.add_argument('--output', type=Path, required=True)
    camouflage = commands.add_parser('camouflage', help='List or change paint with the server stopped')
    camouflage.add_argument('--state', type=Path, default=Path('data'))
    camouflage.add_argument('--account-id', type=int)
    target = camouflage.add_mutually_exclusive_group()
    target.add_argument('--vehicle', type=int, help='Garage inventory ID (defaults to selected tank)')
    target.add_argument('--vehicles', action='store_true', help='List garage inventory IDs')
    paint = camouflage.add_mutually_exclusive_group()
    paint.add_argument('--set', metavar='PAINT')
    paint.add_argument('--clear', action='store_true')
    importing = commands.add_parser('import-connection', help='Import a server connection file or fetch it by URL')
    importing.add_argument('--lab', type=Path, required=True)
    origin = importing.add_mutually_exclusive_group(required=True)
    origin.add_argument('--connection', type=Path)
    origin.add_argument('--url')
    downloading = commands.add_parser(
        'download-depot',
        help='Download pinned 11.22 Steam depot via DepotDownloader QR (server-only -filelist by default)',
    )
    downloading.add_argument('--dir', type=Path, default=None, help='Target directory for downloaded depot files')
    downloading.add_argument('--full', action='store_true', help='Download the full ~20.8 GB depot instead of server-only ~1 GB')
    workshop = commands.add_parser('workshop', help='Open the local 3D tank workshop')
    workshop.add_argument('--config', type=Path, default=Path('runtime/manager.json'))
    workshop.add_argument('--game', type=Path, help='Blitz client directory for donor assets')
    workshop.add_argument('--packs', type=Path, help='Output directory for .sbpack archives')
    workshop.add_argument('--lab', type=Path, help='Also install packs into this prepared Solbreaker client')
    workshop.add_argument('--port', type=int, default=18190, help='Loopback HTTP port (0 selects a free port)')
    workshop.add_argument('--no-browser', action='store_true', help='Print the local URL only')
    pack_cmd = commands.add_parser('pack', help='Manage .sbpack content/mod packs on a prepared client or lab')
    pack_sub = pack_cmd.add_subparsers(dest='pack_action', required=True)
    pack_list = pack_sub.add_parser('list', help='List installed packs')
    pack_list.add_argument('--lab', type=Path, required=True)
    pack_inst = pack_sub.add_parser('install', help='Install a .sbpack archive')
    pack_inst.add_argument('--lab', type=Path, required=True)
    pack_inst.add_argument('archive', type=Path)
    pack_rm = pack_sub.add_parser('remove', help='Uninstall a pack by id and restore backups')
    pack_rm.add_argument('--lab', type=Path, required=True)
    pack_rm.add_argument('pack_id')
    args = parser.parse_args(argv)
    if args.command == 'camouflage' and args.vehicles and (args.set is not None or args.clear):
        camouflage.error('--vehicles cannot be combined with --set or --clear')
    try:
        if args.command in ('gui', 'tui'):
            try:
                if args.command == 'gui':
                    from .desktop import run
                else:
                    from .terminal import run
            except ImportError as error:
                parser.exit(1, f'Install interface dependencies with python tools/install_dependencies.py --profile {args.command}. {error}\n')
            return run(args.config)
        elif args.command == 'benchmark':
            from .server_benchmark import run
            return run(args)
        elif args.command == 'benchmark-report':
            from .benchmark_report import convert
            print(f'Benchmark HTML: {convert(args.input, args.output)}')
            return
        elif args.command == 'launch-client':
            from .management_tasks import launch_client
            result = launch_client(args.lab, auto_login=args.auto_login,
                                   profile=args.connection, url=args.url, lighting=args.lighting,
                                   replay=args.replay, refresh_lan=args.refresh_lan,
                                   dx11_shaders=args.dx11_shaders, key_preset=args.key_preset)
            if result not in (0, 1):
                parser.exit(1, f'Client exited with code {result}\n')
            return
        elif args.command == 'backup-state':
            from .management_tasks import backup_state
            result = backup_state(args.state, args.output)
        elif args.command == 'camouflage':
            from .camouflage import configure
            result = configure(args.state, args.account_id, args.vehicle,
                               paint=args.set, clear=args.clear, vehicles=args.vehicles)
        elif args.command == 'import-connection':
            from .management_tasks import import_connection
            result = import_connection(args.lab, profile=args.connection, url=args.url)
        elif args.command == 'init':
            from .bootstrap import prepare
            result = prepare(args.game, args.state, http_port=args.http_port, login_port=args.login_port,
                             vehicle=args.vehicle, username=args.username)
        elif args.command == 'configure-lan':
            from .connection import configure_lan
            result = configure_lan(args.state, args.address, args.subnet)
        elif args.command == 'configure-server':
            from .server_identity import configure_name
            result = configure_name(args.state, args.name)
        elif args.command == 'configure-network':
            from .storage import account_access
            from .connection import configure_file
            with account_access(args.state/'private'):
                result = configure_file(args.state, args.config)
        elif args.command == 'export-connection':
            from .connection import export_connection
            result = export_connection(args.state, args.output)
        elif args.command == 'connect-client':
            from .client_lock import client_configuration_access
            from .platform_runtime import require_executable_idle
            from .connection import connect_client
            from .client_tls import configure_environment
            with client_configuration_access(args.lab):
                require_executable_idle(args.lab.resolve()/'client/wotblitz.exe')
                result = connect_client(args.lab, args.connection)
                manifest = json.loads((args.lab/'manifest.json').read_text(encoding='utf-8'))
                configure_environment({}, args.lab, manifest)
        elif args.command == 'restore-t49-textures':
            from .client_t49_textures import restore
            result = restore(args.lab, args.source)
        elif args.command == 'install-classic-maps':
            from .client_classic_maps import restore
            result = restore(args.lab, args.source)
        elif args.command == 'hangar':
            from . import client_hangar, hangar_depot
            if args.hangar_action == 'list':
                result = client_hangar.status(args.lab)
            elif args.hangar_action == 'download':
                result = hangar_depot.download(args.lab, args.key, source=args.source)
            elif args.hangar_action == 'reset':
                result = client_hangar.apply(args.lab, 'default')
            else:
                result = client_hangar.apply(args.lab, args.key, source=args.source)
        elif args.command == 'restore-stock-exe':
            from .connection import ensure_lab
            from .steam_depot import restore_stock_exe_from_depot
            lab_path, manifest = ensure_lab(args.lab)
            result = restore_stock_exe_from_depot(lab_path, manifest)
        elif args.command == 'manage-depot':
            from . import managed_depot
            if args.phase == 'verify':
                from .setup_progress import report
                from .steam_depot import verify_depot

                if args.source is None or not managed_depot.is_download(args.source):
                    raise ValueError('Укажи папку временной загрузки Steam.')
                last_percent = -1

                def progress(completed, total):
                    nonlocal last_percent
                    percent = 100*completed//total
                    if percent > last_percent:
                        last_percent = percent
                        report('Проверяем версию и комплектность файлов…', completed=completed, total=total)

                if not managed_depot.record_download(verify_depot(args.source, progress=progress), args.receipt):
                    raise ValueError('Результат проверки скачанного депота не найден.')
                return
            if args.resources is None or args.client is None:
                depot.error('--resources and --client are required for stage and cleanup')
            record = managed_depot.read_record(args.receipt)
            if record is None:
                raise ValueError('Результат проверки скачанного депота не найден.')
            if args.phase == 'stage':
                from .setup_progress import report_stage
                managed_depot.stage(record, args.resources, progress=report_stage)
            else:
                managed_depot.cleanup(record, args.resources, args.client.expanduser().resolve(), args.state)
                args.receipt.unlink(missing_ok=True)
            return
        elif args.command == 'prepare-client':
            from .client_setup import prepare
            import tempfile
            from .management_tasks import fetch_profile
            with tempfile.TemporaryDirectory(prefix='solbreaker-connection-') as temporary:
                profile = args.connection
                if args.url:
                    profile = Path(temporary)/'connection.json'
                    profile.write_bytes(fetch_profile(args.url))
                result = prepare(args.game, args.output, profile, windows=args.windows,
                                 proton=args.proton, steam=args.steam)
        elif args.command == 'prepare-client-registration':
            from .client_registration import install
            result = install(args.lab)
        elif args.command == 'download-depot':
            from .steam_depot import download_depot_qr
            result = download_depot_qr(args.dir, server_only=not args.full)
        elif args.command == 'workshop':
            try:
                from .workshop.server import run
            except ImportError as error:
                parser.exit(1, f'Install workshop dependencies with python tools/install_dependencies.py --profile gui. {error}\n')
            return run(args)
        elif args.command == 'pack':
            from .packs import install_pack, list_packs, uninstall_pack
            if args.pack_action == 'list':
                result = list_packs(args.lab)
            elif args.pack_action == 'install':
                result = install_pack(args.lab, args.archive)
            else:
                result = uninstall_pack(args.lab, args.pack_id)
        else:
            handlers = [logging.StreamHandler()]
            if args.log_file:
                args.log_file.parent.mkdir(parents=True, exist_ok=True)
                if args.log_file.absolute() == (args.state/'server.log').absolute():
                    from logging.handlers import RotatingFileHandler
                    handlers.append(RotatingFileHandler(args.log_file, maxBytes=16 << 20,
                                                        backupCount=3, encoding='utf-8'))
                else:
                    handlers.append(logging.FileHandler(args.log_file, encoding='utf-8'))
            logging.basicConfig(level=logging.INFO, format='%(message)s', handlers=handlers, force=True)
            from . import diagnostics
            from .server import serve_cli
            try:
                path = diagnostics.directory(args.state.resolve(), args.diagnostic_log)
                if path is not None:
                    diagnostics.install(path)
                asyncio.run(serve_cli(args.state.resolve(), stop_on_stdin=args.stop_on_stdin,
                                      sandbox=args.sandbox, resource_client=args.resource_client))
            finally:
                diagnostics.close()
            return
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except VehicleCatalogError as error:
        report_catalog_error(error)
        parser.exit(1, f'Error: {error}\n')
    except (OSError, ValueError) as error:
        parser.exit(1, f'Error: {error}\n')
    except KeyboardInterrupt:
        return
