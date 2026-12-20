"""Retention for Solbreaker's own logs. Call under the corresponding lab lock."""
from contextlib import suppress
import os
import re
import stat

from .platform_io import directory_identity

_DIAGNOSTIC = re.compile(r'process-[0-9]+-[a-f0-9]{8}(?:\.peaks)?\.jsonl(?:\.[1-3])?')
_CLIENT_LOG = re.compile(r'blitz-logs_[0-9]{14}\.txt')


def start_log_session(stream):
    """Keep recent launcher output, resetting oversized logs between runs."""
    stream.seek(0, os.SEEK_END)
    if stream.tell() >= 8 << 20:
        info = os.fstat(stream.fileno())
        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            stream.seek(0)
            stream.truncate()
    return stream.tell()


def single_file(path):
    """Return metadata only for a regular file with no other links."""
    info = path.lstat()
    if (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not getattr(info, 'st_file_attributes', 0) & 0x400):
        return info
    raise ValueError(f'Linked or non-regular file: {path}')


def _file_identity(info):
    # Windows 3.12 may report creation time in one API and change time in
    # the other. Compare ctime only between two lstat calls on the path.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _prune(folder, pattern, limit, budget, *, active=(), signature=None):
    # Never follow a redirected logs directory or rotate a live recorder.
    with suppress(OSError, ValueError):
        identity = directory_identity(folder)
        if not identity:
            return
        files = []
        for path in folder.iterdir():
            if pattern.fullmatch(path.name) and path not in active:
                with suppress(OSError, ValueError):
                    info = single_file(path)
                    if signature is not None:
                        with path.open('rb') as stream:
                            if (_file_identity(os.fstat(stream.fileno())) != _file_identity(info)
                                    or not signature.match(stream.read(64))):
                                continue
                    files.append((info.st_mtime_ns, path, info))
        for index, (_, path, info) in enumerate(sorted(files, reverse=True)):
            budget -= info.st_size
            if index >= limit or budget < 0:
                with suppress(OSError, ValueError):
                    current = single_file(path)
                    if (directory_identity(folder) == identity and current.st_ctime_ns == info.st_ctime_ns
                            and _file_identity(current) == _file_identity(info)):
                        path.unlink()


def prune_diagnostics(lab):
    from .diagnostics import get_recorder
    recorder = get_recorder()
    active = (recorder.file, recorder.peak_file) if recorder else ()
    _prune(lab/'private/diagnostics', _DIAGNOSTIC, 64, 256 << 20, active=active)


def prune_client_logs(lab):
    _prune(lab/'documents/DAVAProject', _CLIENT_LOG, 10, 128 << 20,
           signature=re.compile(rb'\d\d:\d\d:\d\d \[[a-z]+\] ', re.I))
