"""Mod/content pack (.sbpack) installer, uninstaller and builder for Solbreaker.

A ``.sbpack`` is a standard ZIP archive containing ``manifest.json`` and
payload files under ``Data/...``. Two scopes are supported:

- ``client``: client-only overlays (skins, remodels, audio, UI, hangars).
- ``shared``: vehicles/maps that also declare XML/TechTree/Strings patches
  and must be installed on both client and server in multiplayer.

Every modified pre-existing file is backed up once under
``<lab>/private/packs/backups/`` before modification, and installed archives
are retained under ``<lab>/private/packs/archives/`` so removing any pack
cleanly restores originals and replays remaining packs in order.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from . import dvpl
from .connection import atomic_write

PACK_SCHEMA = 1
PACK_SCOPES = ('client', 'shared')
_PACK_ID_RE = re.compile(r'^[a-z0-9][a-z0-9._-]{0,63}$')
_BANK_NAME_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_UNSAFE_CHARS_RE = re.compile(r'[\\:\x00-\x1f<>"|?*]')


class PackError(ValueError):
    """Raised when a .sbpack archive is invalid or cannot be applied."""


def _resolve_paths(lab_or_client: Path) -> tuple[Path, Path]:
    """Return ``(client_dir, packs_root)`` from either a lab root or client dir."""
    root = Path(lab_or_client).expanduser().resolve()
    if (root / 'client' / 'Data').is_dir():
        return root / 'client', root / 'private' / 'packs'
    if (root / 'Data').is_dir():
        return root, root.parent / 'private' / 'packs'
    raise PackError(f'Not a prepared Solbreaker client or lab directory: {root}')


def _safe_archive_path(raw: str) -> str:
    if not isinstance(raw, str) or not raw:
        raise PackError(f'Invalid archive path: {raw!r}')
    if raw.startswith('/') or '\\' in raw or _UNSAFE_CHARS_RE.search(raw):
        raise PackError(f'Unsafe archive path: {raw!r}')
    p = PurePosixPath(raw)
    if p.as_posix() != raw or any(part in ('', '.', '..') for part in p.parts):
        raise PackError(f'Unsafe archive path: {raw!r}')
    if raw == 'manifest.json':
        raise PackError('Archive path cannot overwrite manifest.json')
    return raw


def _safe_rel_path(raw: str) -> str:
    _safe_archive_path(raw)
    p = PurePosixPath(raw)
    if p.parts[0] != 'Data' or len(p.parts) < 2:
        raise PackError(f'Pack paths must stay under Data/: {raw!r}')
    return raw


def _materialize_parents(client_dir: Path, rel: str) -> Path:
    """Break any symlinked parent directory inside client_dir so writes stay local."""
    cur = client_dir
    for part in PurePosixPath(rel).parts[:-1]:
        cur = cur / part
        if cur.is_symlink():
            target = cur.resolve()
            cur.unlink()
            cur.mkdir(parents=True, exist_ok=True)
            if target.is_dir():
                for child in target.iterdir():
                    (cur / child.name).symlink_to(child)
        elif not cur.exists():
            cur.mkdir(parents=True, exist_ok=True)
    return cur / PurePosixPath(rel).name


def _validate_manifest(manifest: object) -> dict:
    if not isinstance(manifest, dict):
        raise PackError('manifest.json must be a JSON object')
    if manifest.get('schema') != PACK_SCHEMA:
        raise PackError(f'Unsupported pack schema: {manifest.get("schema")!r}')
    pack_id = manifest.get('id')
    if not isinstance(pack_id, str) or not _PACK_ID_RE.fullmatch(pack_id):
        raise PackError(f'Invalid pack id: {pack_id!r}')
    name = manifest.get('name')
    if not isinstance(name, str) or not name.strip():
        raise PackError('Pack manifest requires a non-empty name')
    version = manifest.get('version')
    if not isinstance(version, str) or not version.strip():
        raise PackError('Pack manifest requires a non-empty version')
    scope = manifest.get('scope', 'client')
    if scope not in PACK_SCOPES:
        raise PackError(f'Invalid pack scope: {scope!r}')
    files = manifest.get('files', {})
    if not isinstance(files, dict):
        raise PackError('Pack manifest "files" must be an object')
    for rel, digest in files.items():
        _safe_rel_path(rel)
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise PackError(f'Invalid sha256 digest for {rel!r}')
    for patch in manifest.get('xml_patches', ()):
        if not isinstance(patch, dict):
            raise PackError('xml_patches entries must be objects')
        _safe_rel_path(patch.get('target', ''))
        if patch.get('op', 'upsert_child') != 'upsert_child':
            raise PackError(f'Unsupported xml_patch op: {patch.get("op")!r}')
        if not isinstance(patch.get('tag'), str) or not isinstance(patch.get('xml'), str):
            raise PackError('xml_patch requires string "tag" and "xml"')
    for entry in manifest.get('tech_tree', ()):
        if not isinstance(entry, dict):
            raise PackError('tech_tree entries must be objects')
        for key in ('nation', 'tag'):
            if not isinstance(entry.get(key), str) or not entry[key]:
                raise PackError(f'tech_tree entry missing {key!r}')
        for key in ('tier', 'row'):
            if not isinstance(entry.get(key), int):
                raise PackError(f'tech_tree entry missing integer {key!r}')
    strings = manifest.get('strings', {})
    if not isinstance(strings, dict):
        raise PackError('Pack manifest "strings" must be an object')
    for rel, mapping in strings.items():
        _safe_rel_path(rel)
        if not isinstance(mapping, dict):
            raise PackError(f'strings[{rel!r}] must be an object')
    for entry in manifest.get('wwise_patches', ()):
        if not isinstance(entry, dict):
            raise PackError('wwise_patches entries must be objects')
        bank = entry.get('bank')
        if not isinstance(bank, str) or not _BANK_NAME_RE.fullmatch(bank):
            raise PackError(f'Invalid wwise_patches bank name: {bank!r}')
        for key in ('donor', 'event'):
            if not isinstance(entry.get(key), str) or not entry[key].strip():
                raise PackError(f'wwise_patches entry missing {key!r}')
        wems = entry.get('wems')
        if not isinstance(wems, list) or not wems:
            raise PackError('wwise_patches entry requires a non-empty "wems" list')
        for wem_path in wems:
            _safe_archive_path(wem_path)
        vol = entry.get('volume_db', 0.0)
        if isinstance(vol, bool) or not isinstance(vol, (int, float)):
            raise PackError(f'Invalid wwise_patches volume_db: {vol!r}')
        pid = entry.get('plugin_id')
        if pid is not None and (isinstance(pid, bool) or not isinstance(pid, int)):
            raise PackError(f'Invalid wwise_patches plugin_id: {pid!r}')
    return manifest


def inspect_pack(pack_path: Path) -> dict:
    """Read and validate ``manifest.json`` from a ``.sbpack`` archive."""
    pack_path = Path(pack_path)
    if not pack_path.is_file():
        raise PackError(f'Pack archive not found: {pack_path}')
    with ZipFile(pack_path, 'r') as zf:
        if 'manifest.json' not in zf.namelist():
            raise PackError('Pack archive is missing manifest.json')
        manifest = json.loads(zf.read('manifest.json').decode('utf-8'))
    return _validate_manifest(manifest)


def _load_state(packs_root: Path) -> dict:
    state_path = packs_root / 'installed.json'
    if not state_path.is_file():
        return {'schema': PACK_SCHEMA, 'packs': []}
    return json.loads(state_path.read_text(encoding='utf-8'))


def _save_state(packs_root: Path, state: dict) -> None:
    packs_root.mkdir(parents=True, exist_ok=True)
    atomic_write(
        packs_root / 'installed.json',
        json.dumps(state, indent=2, ensure_ascii=False).encode('utf-8') + b'\n',
    )


def _backup_if_needed(client_dir: Path, backups_dir: Path, rel: str) -> bool:
    """Back up an existing pre-pack file once. Returns True if file existed."""
    dst = client_dir / rel
    if not dst.exists() and not dst.is_symlink():
        return False
    bkp = backups_dir / rel
    if not bkp.exists():
        bkp.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(dst.resolve() if dst.is_symlink() else dst, bkp)
    return True


def _apply_xml_patch(client_dir: Path, patch: dict) -> None:
    rel = patch['target']
    path = _materialize_parents(client_dir, rel)
    raw = dvpl.read(path)
    root = ET.fromstring(raw)
    parent_path = patch.get('parent', '.')
    parent = root if parent_path in ('', '.') else root.find(parent_path)
    if parent is None:
        raise PackError(f'XML parent {parent_path!r} not found in {rel}')
    tag = patch['tag']
    for old in list(parent.findall(tag)):
        parent.remove(old)
    node = ET.fromstring(patch['xml'])
    parent.append(node)
    ET.indent(root, space='  ')
    out_bytes = ET.tostring(root, encoding='utf-8')
    atomic_write(
        path,
        dvpl.encode(out_bytes) if path.suffix == '.dvpl' else out_bytes,
        replace_symlink=True,
    )


def _apply_strings_patch(client_dir: Path, rel: str, mapping: dict[str, str]) -> None:
    path = _materialize_parents(client_dir, rel)
    text = dvpl.read(path).decode('utf-8')
    lines = text.splitlines()
    # Keys in Blitz Strings/*.yaml often contain ':' inside quotes (e.g. "#usa_vehicles:A_T58": "T58").
    key_re = re.compile(r'^(?:"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\'|([^\s:]+))\s*:\s*')
    remaining = dict(mapping)
    out_lines: list[str] = []
    for line in lines:
        m = key_re.match(line)
        if m and not line[0].isspace():
            key = m.group(1) if m.group(1) is not None else (m.group(2) if m.group(2) is not None else m.group(3))
            if key in remaining:
                val = str(remaining.pop(key)).replace('\\', '\\\\').replace('"', '\\"')
                out_lines.append(f'"{key}": "{val}"')
                continue
        out_lines.append(line)
    for key, val in remaining.items():
        esc = str(val).replace('\\', '\\\\').replace('"', '\\"')
        out_lines.append(f'"{key}": "{esc}"')
    out_bytes = ('\n'.join(out_lines) + '\n').encode('utf-8')
    atomic_write(
        path,
        dvpl.encode(out_bytes) if path.suffix == '.dvpl' else out_bytes,
        replace_symlink=True,
    )


def _validate_archive_files(pack_path: Path, manifest: dict) -> list[tuple[str, bytes]]:
    """Read and verify all declared files from the archive before mutating the client."""
    validated_files: list[tuple[str, bytes]] = []
    with ZipFile(pack_path, 'r') as zf:
        for rel, expected_sha in manifest.get('files', {}).items():
            try:
                data = zf.read(rel)
            except KeyError as exc:
                raise PackError(f'Archive missing declared file: {rel}') from exc
            actual_sha = sha256(data).hexdigest()
            if actual_sha != expected_sha:
                raise PackError(f'Checksum mismatch for {rel}: expected {expected_sha[:12]}, got {actual_sha[:12]}')
            validated_files.append((rel, data))
        names = set(zf.namelist())
        for entry in manifest.get('wwise_patches', ()):
            for wem_path in entry['wems']:
                if wem_path not in names:
                    raise PackError(f'Archive missing declared Wwise media: {wem_path}')
    return validated_files


def _apply_wwise_patches(
    client_dir: Path,
    backups_dir: Path,
    snapshots: dict[str, bytes | None],
    modified: list[str],
    pack_path: Path,
    wwise_patches: list[dict],
) -> None:
    from .wot_pc.wwise_patcher import (
        KA50_PLAYER_ENGINE, _register_events_in_soundbanks_info, clone_event_with_wems, ka50_engine_bank,
    )

    by_bank: dict[str, list[dict]] = {}
    for entry in wwise_patches:
        by_bank.setdefault(entry['bank'], []).append(entry)

    info_additions: list[tuple[str, str, str]] = []
    with ZipFile(pack_path, 'r') as zf:
        for bank_name, entries in by_bank.items():
            rel = f'Data/WwiseSound/{bank_name}.bnk.dvpl'
            bank_path = client_dir / rel
            if not bank_path.exists() and not bank_path.is_symlink():
                raise PackError(f'Wwise soundbank not found in client: {rel}')
            _snapshot_if_needed(client_dir, snapshots, rel)
            if _backup_if_needed(client_dir, backups_dir, rel) and rel not in modified:
                modified.append(rel)
            target = _materialize_parents(client_dir, rel)
            bank_bytes = dvpl.read(target)
            for entry in entries:
                wems = [zf.read(wem_path) for wem_path in entry['wems']]
                bank_bytes = clone_event_with_wems(
                    bank_bytes,
                    entry['donor'],
                    entry['event'],
                    wems,
                    plugin_id=entry.get('plugin_id'),
                    volume_db=float(entry.get('volume_db', 0.0)),
                )
                info_additions.append((bank_name, entry['donor'], entry['event']))
            if bank_name == 'engine' and any(e['event'] == KA50_PLAYER_ENGINE for e in entries):
                bank_bytes = ka50_engine_bank(bank_bytes)
            atomic_write(target, dvpl.encode(bank_bytes), replace_symlink=True)

    info_rel = 'Data/WwiseSound/SoundbanksInfo.json.dvpl'
    info_path = client_dir / info_rel
    if info_additions and (info_path.exists() or info_path.is_symlink()):
        _snapshot_if_needed(client_dir, snapshots, info_rel)
        if _backup_if_needed(client_dir, backups_dir, info_rel) and info_rel not in modified:
            modified.append(info_rel)
        info_target = _materialize_parents(client_dir, info_rel)
        if info_target.is_symlink():
            atomic_write(info_target, info_target.resolve().read_bytes(), replace_symlink=True)
        _register_events_in_soundbanks_info(info_target, info_additions)


def _rollback_snapshots(client_dir: Path, snapshots: dict[str, bytes | None]) -> None:
    """Restore exact pre-install file contents if installing a pack fails partway through."""
    for rel, original_bytes in reversed(list(snapshots.items())):
        target = client_dir / rel
        try:
            if original_bytes is None:
                if target.exists() or target.is_symlink():
                    target.unlink()
            else:
                target = _materialize_parents(client_dir, rel)
                atomic_write(target, original_bytes, replace_symlink=True)
        except OSError:
            pass


def _snapshot_if_needed(client_dir: Path, snapshots: dict[str, bytes | None], rel: str) -> None:
    if rel in snapshots:
        return
    dst = client_dir / rel
    if dst.exists() or dst.is_symlink():
        snapshots[rel] = (dst.resolve() if dst.is_symlink() else dst).read_bytes()
    else:
        snapshots[rel] = None


def _apply_pack_archive(
    client_dir: Path,
    backups_dir: Path,
    pack_path: Path,
    manifest: dict,
    *,
    validated_files: list[tuple[str, bytes]] | None = None,
) -> tuple[list[str], list[str]]:
    """Apply files and declarative patches, returning ``(created, modified)``."""
    created: list[str] = []
    modified: list[str] = []
    snapshots: dict[str, bytes | None] = {}

    if validated_files is None:
        validated_files = _validate_archive_files(pack_path, manifest)

    try:
        for rel, data in validated_files:
            _snapshot_if_needed(client_dir, snapshots, rel)
            existed = _backup_if_needed(client_dir, backups_dir, rel)
            target = _materialize_parents(client_dir, rel)
            atomic_write(target, data, replace_symlink=True)
            (modified if existed else created).append(rel)

        for patch in manifest.get('xml_patches', ()):
            rel = patch['target']
            _snapshot_if_needed(client_dir, snapshots, rel)
            if _backup_if_needed(client_dir, backups_dir, rel) and rel not in modified:
                modified.append(rel)
            _apply_xml_patch(client_dir, patch)

        tech_tree_entries = manifest.get('tech_tree', ())
        if tech_tree_entries:
            from .wot_pc.blitz_xml import register_tech_tree_entries
            by_nation: dict[str, dict[str, tuple[int, int]]] = {}
            for entry in tech_tree_entries:
                nation = entry['nation']
                rel = f'Data/Configs/TechTree/{nation}_tree.yaml.dvpl'
                _snapshot_if_needed(client_dir, snapshots, rel)
                if _backup_if_needed(client_dir, backups_dir, rel) and rel not in modified:
                    modified.append(rel)
                by_nation.setdefault(nation, {})[entry['tag']] = (int(entry['tier']), int(entry['row']))
            for nation, positions in by_nation.items():
                register_tech_tree_entries(client_dir, nation, positions, shift_if_occupied=False)

        for rel, mapping in manifest.get('strings', {}).items():
            _snapshot_if_needed(client_dir, snapshots, rel)
            if _backup_if_needed(client_dir, backups_dir, rel) and rel not in modified:
                modified.append(rel)
            _apply_strings_patch(client_dir, rel, mapping)

        wwise_patches = manifest.get('wwise_patches', ())
        if wwise_patches:
            _apply_wwise_patches(client_dir, backups_dir, snapshots, modified, pack_path, list(wwise_patches))
    except Exception:
        _rollback_snapshots(client_dir, snapshots)
        raise

    return sorted(set(created)), sorted(set(modified))


def list_packs(lab_or_client: Path) -> list[dict]:
    """Return installed pack records for a prepared lab or client directory."""
    _, packs_root = _resolve_paths(lab_or_client)
    return list(_load_state(packs_root).get('packs', []))


def install_pack(lab_or_client: Path, pack_path: Path) -> dict:
    """Validate and install a ``.sbpack`` archive into a prepared lab/client."""
    client_dir, packs_root = _resolve_paths(lab_or_client)
    pack_path = Path(pack_path).expanduser().resolve()
    manifest = inspect_pack(pack_path)
    validated_files = _validate_archive_files(pack_path, manifest)
    pack_id = manifest['id']

    state = _load_state(packs_root)
    if any(p['id'] == pack_id for p in state['packs']):
        uninstall_pack(lab_or_client, pack_id)
        state = _load_state(packs_root)

    backups_dir = packs_root / 'backups'
    archives_dir = packs_root / 'archives'
    archives_dir.mkdir(parents=True, exist_ok=True)
    archive_bytes = pack_path.read_bytes()
    archive_sha = sha256(archive_bytes).hexdigest()

    created, modified = _apply_pack_archive(
        client_dir, backups_dir, pack_path, manifest, validated_files=validated_files
    )

    stored_archive = archives_dir / f'{pack_id}.sbpack'
    atomic_write(stored_archive, archive_bytes)
    record = {
        'id': pack_id,
        'name': manifest['name'],
        'version': manifest['version'],
        'scope': manifest.get('scope', 'client'),
        'description': manifest.get('description', ''),
        'sha256': archive_sha,
        'created_files': created,
        'modified_files': modified,
    }
    state['packs'].append(record)
    _save_state(packs_root, state)
    return record


def uninstall_pack(lab_or_client: Path, pack_id: str) -> dict:
    """Remove an installed pack, restoring backups and replaying remaining packs."""
    client_dir, packs_root = _resolve_paths(lab_or_client)
    state = _load_state(packs_root)
    removed = next((p for p in state['packs'] if p['id'] == pack_id), None)
    if removed is None:
        raise PackError(f'Pack is not installed: {pack_id!r}')

    remaining = [p for p in state['packs'] if p['id'] != pack_id]
    backups_dir = packs_root / 'backups'
    archives_dir = packs_root / 'archives'

    # Collect every file touched by any installed pack so we can restore cleanly
    all_created = set(removed.get('created_files', ()))
    all_modified = set(removed.get('modified_files', ()))
    for other in remaining:
        all_created.update(other.get('created_files', ()))
        all_modified.update(other.get('modified_files', ()))

    # 1. Remove created files that have no backup
    for rel in all_created:
        if rel in all_modified:
            continue
        p = client_dir / rel
        if p.exists() or p.is_symlink():
            p.unlink()

    # 2. Restore original backups for all modified files
    for rel in all_modified:
        bkp = backups_dir / rel
        if bkp.is_file():
            target = _materialize_parents(client_dir, rel)
            atomic_write(target, bkp.read_bytes(), replace_symlink=True)

    # 3. Remove deleted pack's stored archive
    stored = archives_dir / f'{pack_id}.sbpack'
    if stored.exists():
        stored.unlink()

    # 4. Replay remaining packs in order so shared files (list.xml, TechTree, etc.) stay consistent
    replayed_records: list[dict] = []
    for other in remaining:
        other_archive = archives_dir / f'{other["id"]}.sbpack'
        if not other_archive.is_file():
            raise PackError(f'Missing stored archive for remaining pack: {other["id"]}')
        other_manifest = inspect_pack(other_archive)
        created, modified = _apply_pack_archive(client_dir, backups_dir, other_archive, other_manifest)
        updated = dict(other)
        updated['created_files'] = created
        updated['modified_files'] = modified
        replayed_records.append(updated)

    # 5. Clean up obsolete backups if no remaining pack touches them
    still_modified = {rel for rec in replayed_records for rel in rec.get('modified_files', ())}
    for rel in all_modified - still_modified:
        bkp = backups_dir / rel
        if bkp.exists():
            bkp.unlink()

    state['packs'] = replayed_records
    _save_state(packs_root, state)
    return removed


def build_pack(
    output_path: Path,
    *,
    pack_id: str,
    name: str,
    version: str = '1.0.0',
    scope: str = 'client',
    description: str = '',
    files: dict[str, bytes] | None = None,
    xml_patches: list[dict] | None = None,
    tech_tree: list[dict] | None = None,
    strings: dict[str, dict[str, str]] | None = None,
    wwise_patches: list[dict] | None = None,
    extra_entries: dict[str, bytes] | None = None,
) -> Path:
    """Build a validated ``.sbpack`` ZIP archive on disk."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    file_entries = files or {}
    extras = extra_entries or {}
    manifest = {
        'schema': PACK_SCHEMA,
        'id': pack_id,
        'name': name,
        'version': version,
        'scope': scope,
        'description': description,
        'files': {
            _safe_rel_path(rel): sha256(data).hexdigest()
            for rel, data in sorted(file_entries.items())
        },
    }
    if xml_patches:
        manifest['xml_patches'] = xml_patches
    if tech_tree:
        manifest['tech_tree'] = tech_tree
    if strings:
        manifest['strings'] = strings
    if wwise_patches:
        manifest['wwise_patches'] = wwise_patches
    _validate_manifest(manifest)

    with ZipFile(output_path, 'w', compression=ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr('manifest.json', json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
        for rel, data in sorted(file_entries.items()):
            zf.writestr(rel, data)
        for rel, data in sorted(extras.items()):
            zf.writestr(_safe_archive_path(rel), data)
    return output_path
