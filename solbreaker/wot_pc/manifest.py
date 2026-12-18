"""Transactional install manifest with symlink-aware backup and rollback.

Records every file created or overwritten in a Blitz 11.21 lab client so an
imported vehicle or branch can be rolled back cleanly without leaving stale
XML, TechTree, SC2, or texture files behind.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil


MANIFEST_ROOT = '.solbreaker-manifests'


class InstallManifest:
    """Tracks created and modified files under client_dir with full rollback support."""

    def __init__(self, client_dir: Path, name: str) -> None:
        self.client_dir = Path(client_dir)
        self.name = name
        self.manifest_dir = self.client_dir / MANIFEST_ROOT
        self.backup_dir = self.manifest_dir / f'{name}.backup'
        self.manifest_path = self.manifest_dir / f'{name}.json'
        self.created: list[str] = []
        self.modified: dict[str, dict] = {}
        self._recorded: set[str] = set()

    def record_before_write(self, path: Path) -> None:
        """Snapshot the pre-write state of a target path (file, symlink, or absent)."""
        rel = Path(path).resolve().relative_to(self.client_dir.resolve()).as_posix() if not Path(path).is_symlink() else os.path.relpath(path, self.client_dir).replace('\\', '/')
        if rel in self._recorded:
            return
        self._recorded.add(rel)
        target = self.client_dir / rel
        if target.is_symlink():
            self.modified[rel] = {'kind': 'symlink', 'target': os.readlink(target)}
        elif target.exists():
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            bname = hashlib.sha256(rel.encode('utf-8')).hexdigest() + '.bak'
            bpath = self.backup_dir / bname
            shutil.copy2(target, bpath)
            self.modified[rel] = {'kind': 'file', 'backup': bname}
        else:
            self.created.append(rel)

    def write_bytes(self, path: Path, data: bytes) -> None:
        """Record pre-write state, break symlink if needed, and write bytes."""
        target = Path(path)
        self.record_before_write(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            target.unlink()
        target.write_bytes(data)

    def save(self) -> Path:
        self.manifest_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            'name': self.name,
            'created': sorted(set(self.created)),
            'modified': self.modified,
        }
        self.manifest_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding='utf-8')
        return self.manifest_path

    @classmethod
    def rollback(cls, client_dir: Path, name: str) -> dict[str, int]:
        """Remove created files and restore modified files/symlinks for a saved manifest."""
        client_dir = Path(client_dir)
        mdir = client_dir / MANIFEST_ROOT
        mpath = mdir / f'{name}.json'
        bdir = mdir / f'{name}.backup'
        if not mpath.exists():
            raise FileNotFoundError(f'Manifest not found: {mpath}')
        data = json.loads(mpath.read_text(encoding='utf-8'))
        removed = 0
        restored = 0
        for rel in data.get('created', []):
            p = client_dir / rel
            if p.is_symlink() or p.exists():
                p.unlink()
                removed += 1
        for rel, info in data.get('modified', {}).items():
            p = client_dir / rel
            if p.is_symlink() or p.exists():
                p.unlink()
            if info['kind'] == 'symlink':
                p.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(info['target'], p)
                restored += 1
            elif info['kind'] == 'file':
                src = bdir / info['backup']
                if src.exists():
                    p.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, p)
                    restored += 1
        mpath.unlink(missing_ok=True)
        if bdir.exists():
            shutil.rmtree(bdir)
        return {'removed': removed, 'restored': restored}
