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
CATALOG = Path(__file__).with_name('assets')/'build-11.22.0.1379_7407169-files.json.gz'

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
    """Build DepotDownloader args to fetch only stock 11.22 wotblitz.exe (~74 MB) via QR."""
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
    """Download only stock 11.22 wotblitz.exe (~74 MB) via DepotDownloader QR and verify SHA-256."""
    from . import client_patch

    lab = Path(lab)
    target = lab / 'client' / 'wotblitz.exe'
    exe_tool = downloader or bundled_downloader() or shutil.which('DepotDownloader') or shutil.which('depotdownloader')
    if not exe_tool:
        raise ValueError(
            'DepotDownloader не найден. Установи его или пересоздай клиент полностью из депо 11.22.'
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
                'Скачанный wotblitz.exe не совпал с эталонным SHA-256 сборки 11.22. '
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


def qr_depot_command(downloader, target_dir: Path, *, filelist_path: Path | None = None,
                     manifest=STEAM_MANIFEST) -> list[str]:
    """Build DepotDownloader args to download a pinned manifest via terminal QR."""
    cmd = [
        str(downloader),
        '-app', str(STEAM_APP),
        '-depot', str(STEAM_DEPOT),
        '-manifest', str(manifest),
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
    """Download pinned 11.22 depot files via DepotDownloader -qr (optionally server-only -filelist)."""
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


# Only names and digests of files that disappeared or moved are needed from
# the old catalog. The current catalog remains the sole authority on 11.22.
PREVIOUS_MANIFEST = 7369903689024228557
PREVIOUS_SHA256 = '5030ee4b9f6ec7db1c06efa2b92f9dd7243574be5d8d9578c118119318bc9608'
PREVIOUS_VERSION = '11.21.0.1235_7376187 release/11.21.0 WOTB_Win7'
UPGRADE_INDEX = CATALOG.with_name('upgrade-11.21-to-11.22.json')


def delta_command(downloader, target, filelist):
    """DepotDownloader verifies existing chunks, including a seed without metadata."""
    return [*qr_depot_command(downloader, target, filelist_path=filelist),
            '-validate', '-loginid', str(os.getpid())]


def _regular_tree(root, *, directories=None, check_special=None):
    """Inventory real files only. In particular, never share a Steam symlink."""
    result = {}
    pending = [root]
    while pending:
        for path in pending.pop().iterdir():
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                if check_special:
                    check_special(path)
                continue
            if stat.S_ISDIR(info.st_mode):
                if ((check_special or path.name != '.DepotDownloader')
                        and (directories is None or path.relative_to(root).as_posix() in directories)):
                    pending.append(path)
            elif stat.S_ISREG(info.st_mode):
                result[path.relative_to(root).as_posix()] = info.st_size
            elif check_special:
                check_special(path)
    return result


def _seed_delta(folder, sources, files, upgrade, *, progress, cancelled):
    """Keep hard links outside the downloader's writable tree, even on failure."""
    from .resource_copy import sha256

    built, writable = folder/'resources', folder/'download'
    built.mkdir()
    writable.mkdir()
    reuse = upgrade['reuse']
    # A user-selected game can contain unrelated folders. Scan only paths
    # necessary for a verified current file or a known rename.
    directories = set()
    for name in {name for name, _, _ in files} | set(reuse.values()):
        parent = name.rpartition('/')[0]
        while parent and parent not in directories:
            directories.add(parent)
            parent = parent.rpartition('/')[0]
    inputs = [(root, shared, _regular_tree(root, directories=directories)) for root, shared in sources]
    missing = []
    reused = changed_bytes = reused_bytes = 0
    for index, (name, size, digest) in enumerate(files):
        if cancelled():
            raise InterruptedError('Обновление остановлено.')
        if index % 128 == 0:
            progress('Сверяем файлы 11.21 и 11.22…', index, len(files))
        # Prefer an exact match, including renamed files, over a local overlay.
        candidates = [name]
        if name in reuse:
            candidates.append(reuse[name])
        matched = False
        seed = None
        for relative in candidates:
            for root, shared, inventory in inputs:
                actual = inventory.get(relative)
                if actual is None:
                    continue
                path = root/relative
                if relative == name and actual and actual <= max(size * 2, 1 << 20):
                    seed = path
                if actual != size or sha256(path) != digest:
                    continue
                dest = built/name
                dest.parent.mkdir(parents=True, exist_ok=True)
                if shared:
                    try:
                        os.link(path, dest, follow_symlinks=False)
                    except OSError:
                        shutil.copyfile(path, dest)
                else:
                    shutil.copyfile(path, dest)
                reused += 1
                reused_bytes += size
                matched = True
                break
            if matched:
                break
        if not matched:
            missing.append(name)
            changed_bytes += size
            if seed is not None:
                # Validation can resize or overwrite this file. It must not be a
                # hard link to either the old installation or the user's Steam.
                (writable/name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(seed, writable/name)
                # With no .DepotDownloader metadata validation compares at
                # the new offsets. Five map chunks moved in this release.
                for old_name, start, offset, length in upgrade['relocated'].get(name, ()):
                    if old_name != name or offset + length > size:
                        raise ValueError('Некорректная таблица переноса блоков.')
                    with seed.open('rb') as previous:
                        previous.seek(start)
                        block = previous.read(length)
                    if len(block) == length:
                        with (writable/name).open('r+b') as output:
                            output.seek(offset)
                            output.write(block)
    if not reused:
        raise ValueError('Не найдены пригодные файлы 11.21. Используй обычную установку.')
    return missing, dict(reused=reused, reused_bytes=reused_bytes,
                         requested=len(missing), requested_bytes=changed_bytes)


def build_delta(folder, sources, fetch, *, progress, cancelled):
    """Build and verify a stock tree from read-only sources plus a private delta.

    Each source is (root, may_hardlink). Only managed local files may be
    shared. fetch gets an isolated working directory and an exact file list.
    """
    from .platform_io import directory_identity
    from .resource_copy import activate_no_replace

    files = json.loads(gzip.decompress(CATALOG.read_bytes()))
    upgrade = json.loads(UPGRADE_INDEX.read_text(encoding='utf-8'))
    missing, stats = _seed_delta(folder, sources, files, upgrade,
                                 progress=progress, cancelled=cancelled)
    built, writable = folder/'resources', folder/'download'
    if missing:
        filelist = folder/'delta.txt'
        filelist.write_text('\n'.join(missing)+'\n', encoding='utf-8')
        identity = directory_identity(writable)
        if cancelled():
            raise InterruptedError('Обновление остановлено.')
        fetch(writable, filelist)
        if not identity or directory_identity(writable) != identity:
            raise ValueError('Папка загрузки была заменена.')
        # Reject redirected output before opening anything returned by the tool.
        resource_tree_facts(writable)
        if set(_regular_tree(writable)) != set(missing):
            raise ValueError('Загруженные файлы не совпадают со списком обновления.')
        for name in missing:
            if cancelled():
                raise InterruptedError('Обновление остановлено.')
            if (writable/name).stat().st_nlink != 1:
                raise ValueError('Файл загрузки является общей ссылкой.')
            (built/name).parent.mkdir(parents=True, exist_ok=True)
            activate_no_replace(writable/name, built/name)
    last = -1

    def report(done, total):
        nonlocal last
        value = done * 1000 // max(1, total)
        if value != last:
            progress('Проверяем целостность сборки 11.22…', done, total)
            last = value

    facts = verify_depot(built, progress=report, cancelled=cancelled, catalog=CATALOG)
    return dict(facts, **stats)


def local_delta(game, target, filelist, *, progress, cancelled):
    """Copy verified local files, leaving the old chunk seeds for any missing ones."""
    from .resource_copy import sha256

    source = Path(inspect_game(game)['game'])
    names = filelist.read_text(encoding='utf-8').splitlines()
    catalog = {name: (size, digest) for name, size, digest in json.loads(gzip.decompress(CATALOG.read_bytes()))}
    missing = []
    for index, name in enumerate(names):
        if cancelled():
            raise InterruptedError('Обновление остановлено.')
        size, digest = catalog[name]
        incoming = source/name
        if (not incoming.is_file() or incoming.resolve() != incoming
                or incoming.stat().st_size != size or sha256(incoming) != digest):
            missing.append(name)
        else:
            (target/name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(incoming, target/name)
        if index % 20 == 0:
            progress('Копируем изменения из локальной сборки…', index, len(names))
    return missing
