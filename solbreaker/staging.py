"""Reclaim interrupted copies without confusing them with live installations."""
from contextlib import contextmanager, suppress
import gzip
import json
import os
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory
import time

from .platform_io import directory_identity, private_lock, read_regular_file

_PREFIX = {'installation': '.solbreaker-client-', 'resources': '.depot-', 'update': '.sb-update-',
           'delta': '.delta-'}
_MARKER = 'solbreaker-stage.json'
_LOCK = 'staging.lock'


class ProcessDirectory(TemporaryDirectory):
    """A child process can briefly hold its working directory after exit on Windows."""

    def cleanup(self):
        for delay in (.02, .04, .08, .16):
            try:
                return super().cleanup()
            except PermissionError as exc:
                if getattr(exc, 'winerror', None) != 32:  # ERROR_SHARING_VIOLATION
                    raise
                time.sleep(delay)
        super().cleanup()


def only_files(root, names):
    """Reject links, mounted subtrees, special files and unexpected content."""
    device = root.stat().st_dev
    pending = [root]
    while pending:
        for path in pending.pop().iterdir():
            info = path.lstat()
            if info.st_dev != device or getattr(info, 'st_file_attributes', 0) & 0x400:
                return False
            if stat.S_ISDIR(info.st_mode):
                if path.is_mount():
                    return False
                pending.append(path)
            elif not stat.S_ISREG(info.st_mode) or path.relative_to(root).as_posix() not in names:
                return False
    return True


def _expected_files(stage, kind):
    if kind == 'update':
        from .updates import CHECKSUMS, manifest
        allowed = {'download.zip', 'apply.py'}
        if (stage/'payload').exists():
            directory_identity(stage/'payload')
            files = manifest(read_regular_file(stage/'payload'/CHECKSUMS, 4 << 20).decode())
            allowed.update('payload/'+name for name in (*files, CHECKSUMS))
        return allowed
    from .steam_depot import CATALOG
    if kind == 'delta':
        from .build_info import STEAM_DEPOT, STEAM_MANIFEST
        from .managed_depot import MARKER
        files = json.loads(gzip.decompress(CATALOG.read_bytes()))
        metadata = 'download/.DepotDownloader'
        manifest = f'{metadata}/{STEAM_DEPOT}_{STEAM_MANIFEST}.manifest'
        # DepotDownloader also stores a companion checksum and may leave
        # partial files under staging. Limit these to actual depot names.
        allowed = {f'{base}/{name}' for base in ('resources', 'download', metadata+'/staging')
                   for name, _, _ in files}
        allowed.update(('delta.txt', 'resources/'+MARKER, metadata+'/depot.config',
                        manifest, manifest+'.sha'))
        return allowed
    prefix = 'client/' if kind == 'installation' else ''
    return {prefix+name for name, _, _ in json.loads(gzip.decompress(CATALOG.read_bytes()))}


def _receipt(folder, destination, kind):
    identity = directory_identity(folder)
    if not identity:
        raise ValueError('Staging directory cannot be identified')
    return {'directory': identity, 'destination': str(destination), 'kind': kind}


def _discard(folder, destination, kind):
    expected = _receipt(folder, destination, kind)
    if json.loads(read_regular_file(folder/_MARKER, 4096)) != expected:
        return
    # An active writer holds this lock from before marking the folder until
    # after activation. A crash releases the OS lock but leaves the receipt.
    with private_lock(folder, _LOCK):
        if (_receipt(folder, destination, kind) != expected
                or json.loads(read_regular_file(folder/_MARKER, 4096)) != expected):
            return
        stage = folder/kind
        if os.path.lexists(stage):
            identity = directory_identity(stage)
            if not identity or not only_files(stage, _expected_files(stage, kind)):
                return
            if directory_identity(stage) != identity:
                return
            shutil.rmtree(stage)
        (folder/_MARKER).unlink()
    (folder/_LOCK).unlink()
    folder.rmdir()


@contextmanager
def temporary_build(destination, kind):
    """Build in a private child. Only that child can become the destination."""
    destination = Path(destination).absolute()
    prefix = _PREFIX[kind]
    with suppress(OSError, ValueError):
        for old in destination.parent.glob(prefix+'????????'):
            with suppress(OSError, ValueError):
                _discard(old, destination, kind)
    with ProcessDirectory(prefix=prefix, dir=destination.parent) as tmp:
        folder = Path(tmp)
        try:
            receipt = _receipt(folder, destination, kind)
        except (OSError, ValueError):
            # Keep ordinary temporary-directory semantics on filesystems
            # where ownership cannot be established for crash recovery.
            yield folder/kind
            return
        with private_lock(folder, _LOCK):
            (folder/_MARKER).write_text(json.dumps(receipt), encoding='utf-8')
            try:
                yield folder/kind
            finally:
                (folder/_MARKER).unlink(missing_ok=True)
