"""Locate Steam's pinned download and verify owned resources without modifying them."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

from .build_info import BUILD_SHA256, STEAM_APP, STEAM_DEPOT, STEAM_MANIFEST
from .resource_copy import resource_tree_facts
from .resource_source import inspect_game

DOWNLOAD_COMMAND = f'download_depot {STEAM_APP} {STEAM_DEPOT} {STEAM_MANIFEST}'
DEPOT_FOLDER = f'Solbreaker-depot-{STEAM_MANIFEST}'
SERVER_DEPOT_FOLDER = f'Solbreaker-server-depot-{STEAM_MANIFEST}'
CATALOG = Path(__file__).with_name('assets')/'build-11.21.0.1235_7376187-files.json.gz'

_SERVER_EXCLUDED_PREFIXES = (
    'Data/WwiseSound/',
    'Data/Gfx/',
    'Data/replays/',
    'Data/Fonts/',
    'Data/UI/',
    'Data/Shaders/',
    'Data/Materials/',
    'Data/Video/',
)
_SERVER_EXCLUDED_EXTENSIONS = (
    '.dds', '.pvr', '.png', '.webp', '.jpg', '.tga', '.tex', '.anim',
)


def bundled_downloader(root=Path(__file__).resolve().parents[1]):
    if sys.platform not in ('linux', 'win32'):
        return None
    name = 'DepotDownloader.exe' if sys.platform == 'win32' else 'DepotDownloader'
    path = root/'tools/depotdownloader'/name
    if path.is_symlink() or not path.is_file():
        return None
    if sys.platform == 'linux' and not os.access(path, os.X_OK):
        # The alpha.15 updater only restores executable bits on shell scripts.
        try:
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
        except OSError:
            return None
        if not os.access(path, os.X_OK):
            return None
    return str(path)


def steam_roots(hint=''):
    roots = [Path(hint).expanduser()] if hint else []
    if sys.platform == 'win32':
        import winreg
        for hive, key, value in ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
                                 (winreg.HKEY_LOCAL_MACHINE, r'Software\WOW6432Node\Valve\Steam', 'InstallPath')):
            try:
                with winreg.OpenKey(hive, key) as handle:
                    roots.append(Path(winreg.QueryValueEx(handle, value)[0]))
            except OSError:
                pass
        if os.environ.get('PROGRAMFILES(X86)'):
            roots.append(Path(os.environ['PROGRAMFILES(X86)'])/'Steam')
    else:
        roots += [Path.home()/'.steam/root', Path.home()/'.local/share/Steam',
                  Path.home()/'.var/app/com.valvesoftware.Steam/.local/share/Steam']
    return list(dict.fromkeys(path.resolve() for path in roots if path.is_dir()))


def find_depots(hint=''):
    return [path for root in steam_roots(hint)
            if (path := root/'steamapps/content'/f'app_{STEAM_APP}'/f'depot_{STEAM_DEPOT}').is_dir()]


def verify_depot(game, *, progress=None, cancelled=lambda: False, catalog=CATALOG):
    game = Path(game).resolve(strict=True)
    facts = inspect_game(game)
    before = resource_tree_facts(game, include_change_time=False)
    files = json.loads(gzip.decompress(Path(catalog).read_bytes()))
    for name, size, checksum in files:
        if cancelled():
            raise InterruptedError('Проверка остановлена')
        path = game/name
        if not path.is_file() or path.stat().st_size != size:
            raise ValueError('Загрузка ещё не завершена или файл повреждён. Дождись «Depot download complete» в Steam. Файл '+name)
    total = sum(size for _, size, _ in files)
    completed = 0
    for name, size, checksum in files:
        digest = hashlib.sha256()
        with (game/name).open('rb') as stream:
            while chunk := stream.read(1 << 20):
                if cancelled():
                    raise InterruptedError('Проверка остановлена')
                digest.update(chunk)
                completed += len(chunk)
                if progress:
                    progress(completed, total)
        if digest.hexdigest() != checksum:
            raise ValueError('Хеш файла отличается от эталонной сборки. Дождись завершения загрузки или повтори её в Steam. Файл '+name)
    if resource_tree_facts(game, include_change_time=False) != before:
        raise ValueError('Файлы изменились во время проверки. Дождись окончания загрузки и повтори проверку')
    return dict(facts, files=len(files), bytes=total, tree_fingerprint=before['fingerprint'])


def single_exe_command(downloader, target_dir: Path, filelist_path: Path) -> list[str]:
    """Build DepotDownloader args to fetch only stock 11.21 wotblitz.exe (~74 MB) via QR."""
    return [
        str(downloader),
        '-app', str(STEAM_APP),
        '-depot', str(STEAM_DEPOT),
        '-manifest', str(STEAM_MANIFEST),
        '-filelist', str(filelist_path),
        '-qr',
        '-dir', str(target_dir),
    ]


def restore_stock_exe_from_depot(lab: Path, manifest: dict, *, downloader=None, run_command=None) -> dict:
    """Download only stock 11.21 wotblitz.exe (~74 MB) via DepotDownloader QR and verify SHA-256."""
    from . import client_patch

    lab = Path(lab)
    target = lab / 'client' / 'wotblitz.exe'
    exe_tool = downloader or bundled_downloader() or shutil.which('DepotDownloader') or shutil.which('depotdownloader')
    if not exe_tool:
        raise ValueError(
            'DepotDownloader не найден. Установи его или пересоздай клиент полностью из депо 11.21.'
        )
    runner = run_command or (lambda cmd: subprocess.run(cmd, check=False).returncode)
    with tempfile.TemporaryDirectory(prefix='solbreaker-stock-exe-', dir=lab) as tmp:
        tmp_dir = Path(tmp)
        filelist = tmp_dir / 'filelist.txt'
        filelist.write_text('wotblitz.exe\n', encoding='utf-8')
        out_dir = tmp_dir / 'depot'
        out_dir.mkdir()
        cmd = single_exe_command(exe_tool, out_dir, filelist)
        code = runner(cmd)
        if code != 0:
            raise ValueError(
                f'DepotDownloader завершился с ошибкой ({code}). '
                'Повтори вход по QR в приложении Steam или пересоздай клиент полностью.'
            )
        downloaded = out_dir / 'wotblitz.exe'
        if not downloaded.is_file():
            raise ValueError('DepotDownloader не скачал wotblitz.exe. Пересоздай клиент полностью.')
        raw = downloaded.read_bytes()
        if hashlib.sha256(raw).hexdigest() != client_patch.BUILD_SHA256:
            raise ValueError(
                'Скачанный wotblitz.exe не совпал с эталонным SHA-256 сборки 11.21. '
                'Пересоздай клиент полностью.'
            )
        client_patch._write_client(target, raw)
    updated = dict(manifest, client_exe_sha256=client_patch.BUILD_SHA256)
    client_patch._write_manifest(lab / 'manifest.json', updated)
    return updated


def server_depot_files(catalog=CATALOG):
    """Return catalog entries needed by the headless server (~1 GB instead of ~20.8 GB)."""
    entries = json.loads(gzip.decompress(Path(catalog).read_bytes()))
    selected = []
    for name, size, checksum in entries:
        if name == 'wotblitz.exe':
            selected.append((name, size, checksum))
            continue
        if not name.startswith('Data/') or name.startswith(_SERVER_EXCLUDED_PREFIXES):
            continue
        base = name[:-5] if name.endswith('.dvpl') else name
        if base.endswith(_SERVER_EXCLUDED_EXTENSIONS):
            continue
        selected.append((name, size, checksum))
    return selected


def qr_depot_command(downloader, target_dir: Path, *, filelist_path: Path | None = None) -> list[str]:
    """Build DepotDownloader args to download the pinned 11.21 depot via terminal QR."""
    cmd = [
        str(downloader),
        '-app', str(STEAM_APP),
        '-depot', str(STEAM_DEPOT),
        '-manifest', str(STEAM_MANIFEST),
        '-qr',
        '-dir', str(target_dir),
    ]
    if filelist_path is not None:
        cmd.extend(['-filelist', str(filelist_path)])
    return cmd


def download_depot_qr(
    target_dir: Path | None = None,
    *,
    server_only: bool = True,
    downloader=None,
    run_command=None,
    catalog=CATALOG,
) -> dict:
    """Download pinned 11.21 depot files via DepotDownloader -qr (optionally server-only -filelist)."""
    exe_tool = downloader or bundled_downloader() or shutil.which('DepotDownloader') or shutil.which('depotdownloader')
    if not exe_tool:
        raise ValueError(
            'DepotDownloader не найден. Положи бинарник в tools/depotdownloader/ или установи его в PATH.'
        )
    if target_dir is None:
        folder = SERVER_DEPOT_FOLDER if server_only else DEPOT_FOLDER
        target_dir = Path.home() / folder
    target_dir = Path(target_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    runner = run_command or (lambda cmd: subprocess.run(cmd, check=False).returncode)

    if server_only:
        selected = server_depot_files(catalog=catalog)
        with tempfile.TemporaryDirectory(prefix='solbreaker-filelist-') as tmp:
            filelist = Path(tmp) / 'server-filelist.txt'
            filelist.write_text(''.join(f'{name}\n' for name, _, _ in selected), encoding='utf-8')
            cmd = qr_depot_command(exe_tool, target_dir, filelist_path=filelist)
            code = runner(cmd)
    else:
        selected = json.loads(gzip.decompress(Path(catalog).read_bytes()))
        cmd = qr_depot_command(exe_tool, target_dir)
        code = runner(cmd)

    if code != 0:
        raise ValueError(
            f'DepotDownloader завершился с ошибкой ({code}). '
            'Проверь вход по QR в приложении Steam и попробуй ещё раз.'
        )
    facts = inspect_game(target_dir)
    return dict(
        facts,
        server_only=server_only,
        files=len(selected),
        bytes=sum(size for _, size, _ in selected),
    )
