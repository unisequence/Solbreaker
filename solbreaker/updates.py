"""Stage a GitHub release and replace its managed files after the launcher exits."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import ssl
import stat
import subprocess
import sys
import time
import tomllib
from urllib.error import URLError
from urllib.request import Request, urlopen

REPOSITORY = 'unisequence/Solbreaker'
STAGING = '.solbreaker-update'
RESTART = 42
CHECKSUMS = 'SHA256SUMS'
CHANNELS = ('stable', 'preview')
PORTABLE = 'runtime/python'
CHECKOUT_RELEASE = 'runtime/release'
MAX_DOWNLOAD = 512 << 20
MAX_UNPACKED = 2 << 30
MAX_ENTRIES = 65536
RELEASE_DIRS = {'.github', 'docs', 'examples', 'licenses', 'requirements',
                'solbreaker', 'tests', 'tools', 'wheels'}
RELEASE_FILES = {'.gitignore', 'CHANGELOG.md', 'CONTRIBUTING.md', 'LICENSE',
                 'README.md', 'README.ru.md', 'SECURITY.md', 'THIRD_PARTY_NOTICES.md',
                 'pyproject.toml', 'release-files.txt', 'setup.ps1', 'setup.sh',
                 'start-server.ps1', 'start-server.sh', 'Solbreaker.exe',
                 'launch-gui.cmd', 'launch-gui.ps1',
                 'launch-gui.sh', 'launch-gui.vbs', 'launch-tui.cmd', 'launch-tui.sh'}


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    size: int
    digest: str


def package_kind(root):
    from .runtime_config import RuntimeConfig
    if (not RuntimeConfig.from_env().release_launcher
            or platform.machine().lower() not in ('amd64', 'x86_64')):
        return None
    checkout = (root/'.git').exists()
    packaged = (root/CHECKSUMS).is_file()
    if sys.platform == 'linux' and (checkout or packaged):
        return 'source'
    if (sys.platform == 'win32' and packaged and not checkout
            and Path(sys.executable).resolve().parent == (root/PORTABLE).resolve()):
        return 'windows-x64'
    return None


def request(url):
    req = Request(url, headers={'User-Agent': 'Solbreaker-Updater'})
    try:
        return urlopen(req, timeout=20)
    except URLError as exc:
        if not isinstance(getattr(exc, 'reason', None), ssl.SSLError):
            raise
        try:
            import certifi
        except ImportError:
            raise exc from None
        ctx = ssl.create_default_context(cafile=certifi.where())
        return urlopen(req, timeout=20, context=ctx)


def default_channel(current):
    from packaging.version import Version
    return 'preview' if Version(current).is_prerelease else 'stable'


def channel_path(config):
    path = Path(config)
    return path.with_name(path.name + '.update-channel')


def load_channel(config, current):
    try:
        with channel_path(config).open() as stream:
            channel = stream.read(32).strip()
    except (OSError, UnicodeError):
        channel = None
    return channel if channel in CHANNELS else default_channel(current)


def save_channel(config, channel):
    from .connection import atomic_write
    if channel not in CHANNELS:
        raise ValueError('Unknown update channel')
    path = channel_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, (channel + '\n').encode())


def check_release(current, kind, *, channel=None):
    from packaging.version import Version

    installed = Version(current)
    channel = default_channel(current) if channel is None else channel
    if channel not in CHANNELS:
        raise ValueError('Unknown update channel')
    with request(f'https://api.github.com/repos/{REPOSITORY}/releases?per_page=100') as response:
        data = response.read((8 << 20) + 1)
    if len(data) > 8 << 20:
        raise ValueError('GitHub release list exceeds the size limit')
    releases = json.loads(data)
    if not isinstance(releases, list):
        raise ValueError('Invalid GitHub release list')
    candidates = []
    for release in releases:
        tag = release['tag_name']
        if release['draft'] or not re.fullmatch(r'v\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?', tag):
            continue
        version = Version(tag)
        if version <= installed or (channel == 'stable' and
                                    (version.is_prerelease or release['prerelease'])):
            continue
        candidates.append((version, tag, release['assets']))
    for version, tag, assets in sorted(candidates, key=lambda candidate: candidate[0], reverse=True):
        suffixes = ('linux-x86_64', 'source') if kind == 'source' else (kind,)
        for suffix in suffixes:
            filename = f'Solbreaker-{tag[1:]}-{suffix}.zip'
            for asset in assets:
                if asset['name'] != filename or asset['state'] != 'uploaded':
                    continue
                digest = asset.get('digest') or ''
                size = asset['size']
                url = f'https://github.com/{REPOSITORY}/releases/download/{tag}/{filename}'
                if (asset['browser_download_url'] != url or not 0 < size <= MAX_DOWNLOAD
                        or not re.fullmatch(r'sha256:[a-f0-9]{64}', digest)):
                    raise ValueError(f'Invalid GitHub asset metadata for {filename}')
                return Release(str(version), url, size, digest.removeprefix('sha256:'))
    return None


def managed_path(name):
    path = PurePosixPath(name)
    if (not path.parts or path.as_posix() != name or path.is_absolute()
            or len(path.parts) > 64 or len(name) > 1024
            or any(part == '..' or len(part) > 255 or part[-1] in '. ' or
                   re.search(r'[\\:\x00-\x1f<>"|?*]', part) or
                   re.fullmatch(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])',
                                part.split('.')[0].rstrip(' '), re.IGNORECASE) for part in path.parts)):
        raise ValueError(f'Invalid update path: {name!r}')
    if (name in RELEASE_FILES or name in (CHECKSUMS, 'runtime/manager.json')
            or (len(path.parts) > 1 and path.parts[0] in RELEASE_DIRS)
            or (len(path.parts) > 2 and path.parts[:2] == ('runtime', 'python'))):
        return path
    raise ValueError(f'Unexpected update path: {name!r}')


def manifest(text):
    files = {}
    folded = set()
    for line in text.splitlines():
        digest, separator, name = line.partition('  ')
        managed_path(name)
        if not separator or not re.fullmatch(r'[a-f0-9]{64}', digest) or name.casefold() in folded:
            raise ValueError('Invalid release checksum manifest')
        folded.add(name.casefold())
        files[name] = digest
    if not {'pyproject.toml', 'solbreaker/__init__.py'}.issubset(files) or CHECKSUMS in files:
        raise ValueError('Incomplete release checksum manifest')
    return files


def download(release, destination, *, progress=None):
    digest = hashlib.sha256()
    size = 0
    started = last = time.monotonic()
    if progress:
        progress('Скачиваем обновление…', 0, release.size)
    with request(release.url) as response, destination.open('xb') as stream:
        while chunk := response.read(1 << 20):
            size += len(chunk)
            if size > release.size:
                raise ValueError('Update download exceeds the published size')
            digest.update(chunk)
            stream.write(chunk)
            if progress and ((now := time.monotonic()) - last >= .2 or size == release.size):
                progress('Скачиваем обновление…', size, release.size, size/max(now-started, .01))
                last = now
    if size != release.size or digest.hexdigest() != release.digest:
        raise ValueError('Update download failed SHA-256 verification')


def unpack(archive, payload, kind, *, progress=None):
    from .archives import checked_zip
    from .platform_io import directory_identity

    payload = payload.absolute()
    directory_identity(payload.parent)
    if not 0 < archive.stat().st_size <= MAX_DOWNLOAD:
        raise ValueError('Invalid update archive size')
    with checked_zip(archive, max_total=MAX_UNPACKED, max_file=MAX_DOWNLOAD,
                     max_entries=MAX_ENTRIES, strict_types=True) as (bundle, total):
        members = {}
        for member in bundle.infolist():
            name = member.filename.removeprefix('Solbreaker/')
            if name == member.filename or not stat.S_ISREG(member.external_attr >> 16):
                raise ValueError('Unexpected ZIP entry in the Solbreaker package')
            managed_path(name)
            members[name] = member
        checksums = members.get(CHECKSUMS)
        if checksums is None or checksums.file_size > 4 << 20:
            raise ValueError('Missing or oversized release checksum manifest')
        raw = bundle.read(checksums)
        files = manifest(raw.decode('utf-8'))
        if set(members) != set(files) | {CHECKSUMS}:
            raise ValueError('ZIP files differ from the release checksum manifest')
        if kind in ('windows-x64', 'server-windows-x64'):
            required = {f'{PORTABLE}/python.exe', f'{PORTABLE}/solbreaker-bundle.json'}
            if kind == 'server-windows-x64':
                required.update({'setup.ps1', 'start-server.ps1', 'tools/start-server.cmd',
                                 'launch-tui.cmd', 'tools/server_depot.py'})
            else:
                required.update({'launch-gui.ps1', 'launch-gui.vbs', f'{PORTABLE}/pythonw.exe'})
        else:
            if kind == 'server-linux-x86_64':
                required = {'setup.sh', 'start-server.sh', 'launch-tui.sh', 'tools/server_depot.py',
                            'solbreaker/native/sim_core/tfs_sim_core.so',
                            'solbreaker/native/impact_core/tfs_impact_core.so',
                            'solbreaker/native/armor_query/tfs_armor_query.so',
                            'solbreaker/native/physics_core/libsolbreaker_physics_core.so'}
            else:
                required = {'launch-gui.sh'}
            if any(name.startswith((PORTABLE+'/', 'wheels/')) for name in files):
                raise ValueError('Unexpected Windows runtime in the source package')
        if not required.issubset(files):
            raise ValueError('Incomplete update package')

        payload.mkdir()
        (payload/CHECKSUMS).write_bytes(raw)
        completed = len(raw)
        last = time.monotonic()
        if progress:
            progress('Распаковываем и проверяем файлы…', completed, total)
        for name, expected in files.items():
            target = safe_destination(payload, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(members[name]) as source, target.open('xb') as stream:
                digest = hashlib.sha256()
                while chunk := source.read(1 << 20):
                    if completed + len(chunk) > total:
                        raise ValueError('Update extraction exceeds declared size')
                    digest.update(chunk)
                    stream.write(chunk)
                    completed += len(chunk)
                    if progress and (now := time.monotonic()) - last >= .2:
                        progress('Распаковываем и проверяем файлы…', completed, total)
                        last = now
            if digest.hexdigest() != expected:
                raise ValueError(f'Invalid SHA-256 for {name}')
            if name.endswith('.sh') or name == 'tools/depotdownloader/DepotDownloader':
                target.chmod(0o755)
        if progress:
            progress('Распаковываем и проверяем файлы…', total, total)
        return files


def retire_applied_update(root):
    """Recognize the consumed Windows stage left by older native launchers.

    The updater itself runs from payload/runtime/python and cannot remove
    the interpreter until it exits. Never consume a staged update, a rollback
    in progress, an edited backup or an unexpected file.
    """
    from .platform_io import directory_identity, read_regular_file
    from .resource_copy import sha256
    from .staging import only_files

    stage = root/STAGING
    previous = stage/'previous'
    payload = stage/'payload'
    interpreter = PORTABLE+'/python.exe'
    try:
        identity = directory_identity(stage)
        if (not identity or os.path.lexists(stage/'transaction')
                or os.path.lexists(payload/CHECKSUMS)):
            return False
        before = manifest(read_regular_file(previous/CHECKSUMS, 4 << 20).decode())
        after = manifest(read_regular_file(root/CHECKSUMS, 4 << 20).decode())
        if interpreter not in before or interpreter not in after:
            return False
        # Only the bundled runtime and the packaged default settings are
        # copied or skipped by replace_release. Everything else was moved.
        backups = {f'previous/{name}': digest for name, digest in before.items()
                   if name != 'runtime/manager.json'}
        leftovers = {f'payload/{name}': digest for name, digest in after.items()
                     if name.startswith(PORTABLE+'/') or name == 'runtime/manager.json'}
        expected = {**backups, **leftovers}
        allowed = {*expected, 'apply.py', 'previous/'+CHECKSUMS}
        # The old bundled CPython can have generated bytecode alongside
        # modules listed in the previous release.
        for name in backups:
            if name.startswith('previous/'+PORTABLE+'/') and name.endswith('.py'):
                path = PurePosixPath(name)
                allowed.add((path.parent/'__pycache__'/f'{path.stem}.{sys.implementation.cache_tag}.pyc').as_posix())
        if not only_files(stage, allowed):
            return False
        if (not (payload/interpreter).is_file() or not (previous/interpreter).is_file()
                or before.get('solbreaker/updates.py') != sha256(stage/'apply.py')):
            return False
        # A working interpreter alone does not establish that the new
        # release is intact. Preserve the backup if a managed file is lost.
        for name, digest in after.items():
            if name != 'runtime/manager.json':
                installed = safe_destination(root, name)
                if not installed.is_file() or sha256(installed) != digest:
                    return False
        for name, digest in expected.items():
            if (stage/name).exists() and sha256(stage/name) != digest:
                return False
        if directory_identity(stage) != identity or os.path.lexists(stage/'transaction'):
            return False
        shutil.rmtree(stage)
        return True
    except (OSError, ValueError):
        return False


def prepare(root, current, kind, *, channel=None, progress=None):
    release = check_release(current, kind, channel=channel)
    if release is None:
        return None
    stage = root/STAGING
    if os.path.lexists(stage):
        raise FileExistsError(f'Update already staged: {stage}')
    from .resource_copy import activate_no_replace
    from .staging import temporary_build
    with temporary_build(stage, 'update') as incoming:
        incoming.mkdir()
        archive = incoming/'download.zip'
        payload = incoming/'payload'
        download(release, archive, progress=progress)
        files = unpack(archive, payload, kind, progress=progress)
        archive.unlink()
        with (payload/'pyproject.toml').open('rb') as stream:
            version = tomllib.load(stream)['project']['version']
        from packaging.version import Version
        if Version(version) != Version(release.version):
            raise ValueError('Package version differs from the GitHub release tag')
        if kind == 'source':
            build_native(root, payload, files, progress=progress)
        shutil.copyfile(__file__, incoming/'apply.py')
        # A forced exit during download or extraction must leave the fixed
        # launcher staging path free for the next attempt.
        activate_no_replace(incoming, stage)
    return release


def prepare_from_archive(root, current, kind, archive_path, *, progress=None):
    """Stage a locally downloaded Solbreaker release archive without network access."""
    archive = Path(archive_path).expanduser()
    if not archive.is_file():
        raise FileNotFoundError(f'Archive not found: {archive}')
    size = archive.stat().st_size
    if not 0 < size <= MAX_DOWNLOAD:
        raise ValueError('Archive size is outside the supported release range')
    stage = root/STAGING
    if os.path.lexists(stage):
        raise FileExistsError(f'Update already staged: {stage}')
    from .resource_copy import activate_no_replace
    from .staging import temporary_build
    with temporary_build(stage, 'update') as incoming:
        incoming.mkdir()
        payload = incoming/'payload'
        files = unpack(archive, payload, kind, progress=progress)
        with (payload/'pyproject.toml').open('rb') as stream:
            version = tomllib.load(stream)['project']['version']
        if kind == 'source':
            build_native(root, payload, files, progress=progress)
        shutil.copyfile(__file__, incoming/'apply.py')
        activate_no_replace(incoming, stage)
    return Release(str(version), str(archive), size, '')


def linux_artifacts(root):
    paths = {path for path in root.glob('solbreaker/native/*/*.so')
             if path.name in {f'tfs_{path.parent.name}.so', f'libtfs_{path.parent.name}.so',
                              'libsolbreaker_physics_core.so'}}
    paths.update(root.glob('solbreaker/_contact_queries*.so'))
    return {path.relative_to(root).as_posix() for path in paths}


def build_native(root, payload, after, *, progress=None):
    # Prebuilt Linux bundles ship verified .so files in SHA256SUMS; rebuilding
    # over them in-place would invalidate _verified_payload() on apply.
    if linux_artifacts(payload).intersection(after):
        return
    artifacts = linux_artifacts(root)
    if not artifacts:
        return

    def build_input(name):
        return (name.startswith(('solbreaker/native/sim_core/', 'solbreaker/native/impact_core/',
                                 'solbreaker/native/armor_query/',
                                 'solbreaker/native/physics_core/')) or name in (
                    'solbreaker/native/contact_queries.c', 'tools/build_native.py', 'tools/build_contact_queries.py'))

    inputs = {name: digest for name, digest in after.items() if build_input(name)}
    if (root/'.git').exists():
        # An initial installation can reuse already built libraries when the
        # checkout and the release have the same native sources.
        before = {name: hashlib.sha256((root/name).read_bytes()).hexdigest()
                  for name in inputs if (root/name).is_file()}
        if before == inputs:
            for name in artifacts:
                target = payload/name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root/name, target)
            return
    else:
        before = manifest((root/CHECKSUMS).read_text(encoding='utf-8'))
        if {name: digest for name, digest in before.items() if build_input(name)} == inputs:
            return
    environment = dict(os.environ, CARGO_TARGET_DIR=str(payload.parent/'cargo'))
    if progress:
        progress('Собираем серверные библиотеки…')
    log = safe_destination(root, 'runtime/launcher-update.log')
    log.parent.mkdir(exist_ok=True)
    from .connection import atomic_write
    atomic_write(log, b'')
    with log.open('ab') as output:
        try:
            subprocess.run([sys.executable, str(payload/'tools/build_native.py')], cwd=payload,
                           env=environment, stdout=output, stderr=subprocess.STDOUT, check=True)
        except subprocess.CalledProcessError as error:
            raise ValueError(f'Native build failed. See {log}') from error


def safe_destination(root, name):
    path = root/name
    if path.resolve() != path:
        raise ValueError(f'Update destination uses a symbolic link or junction: {path}')
    return path


def _verified_payload(root, stage):
    """Recheck the staged tree after the launcher exits, before moving files.

    This code also runs as a standalone apply.py, without package imports.
    """
    payload = stage/'payload'
    if (stage != root/STAGING or payload.resolve(strict=True) != payload
            or os.path.lexists(stage/'previous') or os.path.lexists(stage/'python')):
        raise ValueError('Unsafe or already applied update stage')
    pending, actual = [payload], set()
    while pending:
        for path in pending.pop().iterdir():
            info = path.lstat()
            if getattr(info, 'st_file_attributes', 0) & 0x400 or stat.S_ISLNK(info.st_mode):
                raise ValueError('Unexpected link in the update stage')
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
            elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('Unexpected shared or special update file')
            else:
                actual.add(path.relative_to(payload).as_posix())
    if CHECKSUMS not in actual or (payload/CHECKSUMS).stat().st_size > 4 << 20:
        raise ValueError('Missing or oversized release checksum manifest')
    files = manifest((payload/CHECKSUMS).read_text(encoding='utf-8'))
    if actual != set(files) | {CHECKSUMS} | linux_artifacts(payload):
        raise ValueError('Unexpected files in the staged release')
    for name, digest in files.items():
        with (payload/name).open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError(f'Update file changed after extraction: {name}')
    return files


def replace_release(root, stage, *, portable):
    payload = stage/'payload'
    before = manifest((root/CHECKSUMS).read_text(encoding='utf-8'))
    after = _verified_payload(root, stage)
    names = sorted(set(before) | set(after) | {CHECKSUMS})
    names = [name for name in names if name != 'runtime/manager.json' and not name.startswith(PORTABLE+'/')]
    incoming = {name: payload/name for name in names if name in after or name == CHECKSUMS}

    artifacts = linux_artifacts(payload) if not portable else set()
    if artifacts:
        old_artifacts = linux_artifacts(root)
        before.update(dict.fromkeys(old_artifacts))
        names.extend(sorted(artifacts | old_artifacts))
        incoming.update({name: payload/name for name in artifacts})

    if portable:
        # The helper runs from the staged interpreter. Copy that directory to a
        # separate path so its loaded DLLs are never moved or overwritten.
        shutil.copytree(payload/PORTABLE, stage/'python')
        names.insert(0, PORTABLE)
        incoming[PORTABLE] = stage/'python'

    destinations = {name: safe_destination(root, name) for name in names}
    for name, path in destinations.items():
        if not path.exists():
            continue
        if path.is_dir() != (name == PORTABLE):
            raise ValueError(f'Update conflicts with a local file: {path}')
        if name in before or name in (CHECKSUMS, PORTABLE):
            continue
        # An unmanaged file can become part of the release if it is already identical.
        if name in after and path.is_file() and path.stat().st_size == incoming[name].stat().st_size:
            with path.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() == after[name]:
                    continue
        raise ValueError(f'Update conflicts with a local file: {path}')

    transaction = stage/'transaction'
    transaction.touch(exist_ok=False)
    changes = []
    try:
        for name, target in destinations.items():
            backup = stage/'previous'/name
            if target.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                target.replace(backup)
            changes.append((target, backup))
            if name in incoming:
                target.parent.mkdir(parents=True, exist_ok=True)
                incoming[name].replace(target)
        if not portable:
            installer = [sys.executable, str(root/'tools/install_dependencies.py'), '--profile', 'gui']
            if subprocess.run(installer + ['--check'], cwd=root).returncode:
                subprocess.run(installer, cwd=root, check=True)
    except BaseException:
        for target, backup in reversed(changes):
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink(missing_ok=True)
            if backup.exists():
                backup.replace(target)
        transaction.unlink()
        raise
    transaction.unlink()
    if portable:
        _reset_windows_acls(root, incoming)


def _reset_windows_acls(root, names):
    """Restore inherited NTFS ACLs after moving staged files on the same volume."""
    if sys.platform != 'win32':
        return
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    top_dirs = set()
    root_files = []
    for name in names:
        parts = PurePosixPath(name).parts
        if len(parts) > 1:
            top_dirs.add(root/parts[0])
        elif parts:
            root_files.append(root/parts[0])
    for folder in sorted(top_dirs):
        if folder.is_dir():
            subprocess.run(
                ['icacls', str(folder), '/reset', '/T', '/C', '/Q'],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=flags, check=False,
            )
    for path in sorted(root_files):
        if path.is_file():
            subprocess.run(
                ['icacls', str(path), '/reset', '/C', '/Q'],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=flags, check=False,
            )


def install_from_checkout(root, stage):
    _verified_payload(root, stage)
    destination = safe_destination(root, CHECKOUT_RELEASE)
    if destination.exists():
        raise FileExistsError(f'Release installation already exists: {destination}')
    transaction = stage/'transaction'
    transaction.touch(exist_ok=False)
    try:
        (stage/'payload').rename(destination)
    except BaseException:
        transaction.unlink()
        raise
    try:
        subprocess.run([sys.executable, '-m', 'venv', str(destination/'.venv')], check=True)
        subprocess.run([str(destination/'.venv/bin/python'),
                        str(destination/'tools/install_dependencies.py'), '--profile', 'gui'],
                       cwd=destination, check=True)
    except BaseException:
        shutil.rmtree(destination)
        transaction.unlink()
        raise
    transaction.unlink()


def apply():
    stage = Path(__file__).resolve().parent
    root = stage.parent
    if stage.name != STAGING:
        raise ValueError('Updater must run from the staged release')
    portable = sys.platform == 'win32'
    if portable:
        payload = stage/'payload'
        _verified_payload(root, stage)
        subprocess.run([sys.executable, '-B', str(payload/'tools/install_dependencies.py'),
                        '--profile', 'gui', '--check'], cwd=payload, check=True)
    if not portable and (root/'.git').exists():
        install_from_checkout(root, stage)
    else:
        replace_release(root, stage, portable=portable)


if __name__ == '__main__':
    apply()
