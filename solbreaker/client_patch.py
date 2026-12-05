"""Pinned stock executable identity and atomic lab file helpers.

All runtime client hooks live in solbreaker/native/client_dll (d3d11.dll).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

from .build_info import BUILD_SHA256


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_client(target: Path, data: bytes) -> None:
    target = Path(target)
    if target.is_symlink():
        raise ValueError("Refusing to write through a symlinked client executable")
    fd, tmp = tempfile.mkstemp(prefix=".wotblitz-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_manifest(path: Path, manifest: dict) -> None:
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=".manifest-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(manifest, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
