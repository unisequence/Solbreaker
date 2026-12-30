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

from contextlib import contextmanager
from hashlib import file_digest, sha256
import os
import shutil
from tempfile import TemporaryDirectory
import json
from pathlib import Path, PurePosixPath
import re
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from .archives import checked_zip, portable_name

from . import __version__ as SOLBREAKER_VERSION, dvpl
from .build_info import BUILD_ID as BLITZ_BUILD_ID
from .connection import atomic_write

PACK_SCHEMA = 2
SUPPORTED_PACK_SCHEMAS = (1, 2)
STATE_SCHEMA = 1
PACK_SCOPES = ('client', 'shared')
_PACK_ID_RE = re.compile(r'^[a-z0-9][a-z0-9._-]{0,63}$')
_BANK_NAME_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_VERSION_RE = re.compile(
    r'^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-.]?(a|alpha|b|beta|rc)[-.]?(\d+))?\s*$',
    re.IGNORECASE,
)
_SPEC_CLAUSE_RE = re.compile(r'^\s*(>=|<=|!=|==|~=|>=|>|<)?\s*(.+?)\s*$')
_BLITZ_SPEC_RE = re.compile(r'^\d+(?:\.\d+)*(?:_[0-9A-Za-z-]+)?$')
_PRE_RANK = {'a': 0, 'alpha': 0, 'b': 1, 'beta': 1, 'rc': 2}
MAX_ARCHIVE = 1 << 30
MAX_UNPACKED = 2 << 30
MAX_MEMBER = 256 << 20
MAX_MANIFEST = 4 << 20
MAX_ENTRIES = 32768


class PackError(ValueError):
    """Raised when a .sbpack archive is invalid or cannot be applied."""


def _valid_pack_id(value):
    return (isinstance(value, str) and _PACK_ID_RE.fullmatch(value)
            and portable_name(value + '.sbpack'))


def _parse_version(raw: str) -> tuple[int, int, int, int, int]:
    """Parse a Solbreaker version like '0.8.0a3', '0.8.0-alpha.3', or '0.7.2'."""
    if not isinstance(raw, str):
        raise PackError(f'Invalid version string: {raw!r}')
    m = _VERSION_RE.fullmatch(raw)
    if not m:
        raise PackError(f'Invalid version string: {raw!r}')
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    patch = int(m.group(3) or 0)
    pre_tag = m.group(4)
    if pre_tag is None:
        return (major, minor, patch, 3, 0)
    return (major, minor, patch, _PRE_RANK[pre_tag.lower()], int(m.group(5)))


def _parse_version_spec(spec: str) -> list[tuple[str, tuple[int, int, int, int, int], str]]:
    if not isinstance(spec, str) or not spec.strip():
        raise PackError(f'Invalid version specifier: {spec!r}')
    clauses: list[tuple[str, tuple[int, int, int, int, int], str]] = []
    for part in spec.split(','):
        part = part.strip()
        if not part:
            raise PackError(f'Invalid version specifier: {spec!r}')
        m = _SPEC_CLAUSE_RE.fullmatch(part)
        if not m:
            raise PackError(f'Invalid version specifier clause: {part!r}')
        op = m.group(1) or '=='
        ver_str = m.group(2)
        clauses.append((op, _parse_version(ver_str), ver_str))
    return clauses


def _matches_version_spec(version_str: str, spec: str) -> bool:
    cur = _parse_version(version_str)
    for op, target, raw_ver in _parse_version_spec(spec):
        if op == '==':
            if cur != target:
                return False
        elif op == '!=':
            if cur == target:
                return False
        elif op == '>=':
            if cur < target:
                return False
        elif op == '<=':
            if cur > target:
                return False
        elif op == '>':
            if cur <= target:
                return False
        elif op == '<':
            bound = (target[0], target[1], target[2], 0, 0) if target[3] == 3 else target
            if cur >= bound:
                return False
        elif op == '~=':
            if cur < target:
                return False
            # ~=0.8.0 -> <0.9.0; ~=0.8 -> <1.0.0
            dot_count = raw_ver.strip().lstrip('vV').split('-')[0].count('.')
            if dot_count >= 2:
                upper = (target[0], target[1] + 1, 0, 0, 0)
            else:
                upper = (target[0] + 1, 0, 0, 0, 0)
            if cur >= upper:
                return False
        else:
            raise PackError(f'Unsupported version operator: {op!r}')
    return True


def _normalize_blitz_specs(raw: object) -> list[str]:
    if isinstance(raw, str):
        items = [raw.strip()]
    elif isinstance(raw, list) and raw and all(isinstance(item, str) for item in raw):
        items = [item.strip() for item in raw]
    else:
        raise PackError(f'compatibility.blitz must be a string or non-empty list of strings: {raw!r}')
    for item in items:
        if not _BLITZ_SPEC_RE.fullmatch(item):
            raise PackError(f'Invalid Blitz version specifier: {item!r}')
    return items


def _matches_blitz_build(build_id: str, specs: list[str]) -> bool:
    cur = build_id.strip()
    for spec in specs:
        if cur == spec or cur.startswith(spec + '.') or cur.startswith(spec + '_'):
            return True
    return False


def check_pack_compatibility(
    manifest: dict,
    *,
    solbreaker_version: str | None = None,
    blitz_build: str | None = None,
) -> str | None:
    """Return a human-readable incompatibility reason, or None if compatible."""
    compat = manifest.get('compatibility')
    if not compat:
        return None
    pack_id = manifest.get('id', '?')
    if 'solbreaker' in compat:
        cur_sb = SOLBREAKER_VERSION if solbreaker_version is None else solbreaker_version
        spec = compat['solbreaker']
        if not _matches_version_spec(cur_sb, spec):
            return f"Pack '{pack_id}' requires Solbreaker {spec} (installed: {cur_sb})"
    if 'blitz' in compat:
        cur_blitz = BLITZ_BUILD_ID if blitz_build is None else blitz_build
        specs = _normalize_blitz_specs(compat['blitz'])
        if not _matches_blitz_build(cur_blitz, specs):
            wanted = ' / '.join(specs)
            return f"Pack '{pack_id}' requires Blitz {wanted} (installed: {cur_blitz})"
    return None


def ensure_pack_compatible(
    manifest: dict,
    *,
    solbreaker_version: str | None = None,
    blitz_build: str | None = None,
) -> None:
    reason = check_pack_compatibility(
        manifest,
        solbreaker_version=solbreaker_version,
        blitz_build=blitz_build,
    )
    if reason:
        raise PackError(reason)


def _plain(path):
    """Private pack data must never be reached via a link or junction."""
    if path.resolve() != path or (os.path.lexists(path)
                                    and getattr(path.lstat(), 'st_file_attributes', 0) & 0x400):
        raise PackError(f'Linked pack storage is not allowed: {path}')
    return path


def _resolve_paths(lab_or_client: Path) -> tuple[Path, Path]:
    """Return (client_dir, packs_root) from either a lab root or client dir."""
    root = Path(lab_or_client).expanduser().absolute()
    if (root / 'client' / 'Data').is_dir():
        client = root/'client'
    elif (root / 'Data').is_dir():
        client = root
    else:
        raise PackError(f'Not a prepared Solbreaker client or lab directory: {root}')
    _plain(client/'Data')
    packs = _plain(client.parent/'private/packs')
    for name in ('archives', 'installed.json', 'backups'):
        _plain(packs/name)
    return client, packs


def _safe_archive_path(raw: str) -> str:
    if not portable_name(raw) or raw.casefold() == 'manifest.json':
        raise PackError(f'Unsafe archive path: {raw!r}')
    return raw


def _safe_rel_path(raw: str) -> str:
    _safe_archive_path(raw)
    p = PurePosixPath(raw)
    if p.parts[0] != 'Data' or len(p.parts) < 2:
        raise PackError(f'Pack paths must stay under Data/: {raw!r}')
    return raw


def _checked_target(client_dir, rel):
    """Allow only the launcher's exact read-only mappings into a linked game."""
    path = client_dir/_safe_rel_path(rel)
    if path.resolve() != path:
        from .platform_io import read_regular_file
        try:
            manifest = json.loads(read_regular_file(client_dir.parent/'manifest.json', 4 << 20))
            game = Path(manifest['game']).resolve(strict=True)
            if (manifest.get('resource_policy') != 'links'
                    or Path(manifest['client']) != client_dir
                    or path.resolve() != game/rel):
                raise ValueError
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise PackError(f'Unexpected resource link: {rel}') from error
    return path


def _materialize_parents(client_dir: Path, rel: str) -> Path:
    """Break any symlinked parent directory inside client_dir so writes stay local."""
    _checked_target(client_dir, rel)
    cur = client_dir
    for part in PurePosixPath(rel).parts[:-1]:
        cur = cur / part
        if os.path.lexists(cur) and getattr(cur.lstat(), 'st_file_attributes', 0) & 0x400:
            raise PackError(f'Unexpected reparse point: {rel}')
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
    if manifest.get('schema') not in SUPPORTED_PACK_SCHEMAS:
        raise PackError(f'Unsupported pack schema: {manifest.get("schema")!r}')
    pack_id = manifest.get('id')
    if not _valid_pack_id(pack_id):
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
    for field in ('xml_patches', 'tech_tree', 'wwise_patches'):
        if field in manifest and not isinstance(manifest[field], list):
            raise PackError(f'Expected an array for {field}')
    for patch in manifest.get('xml_patches', ()):
        if not isinstance(patch, dict):
            raise PackError('xml_patches entries must be objects')
        _safe_rel_path(patch.get('target', ''))
        if patch.get('op', 'upsert_child') != 'upsert_child':
            raise PackError(f'Unsupported xml_patch op: {patch.get("op")!r}')
        if (not isinstance(patch.get('tag'), str) or not isinstance(patch.get('xml'), str)
                or not isinstance(patch.get('parent', '.'), str)):
            raise PackError('xml_patch requires string "tag" and "xml"')
    for entry in manifest.get('tech_tree', ()):
        if not isinstance(entry, dict):
            raise PackError('tech_tree entries must be objects')
        for key in ('nation', 'tag'):
            if not isinstance(entry.get(key), str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', entry[key]):
                raise PackError(f'tech_tree entry missing {key!r}')
        for key in ('tier', 'row'):
            if not isinstance(entry.get(key), int):
                raise PackError(f'tech_tree entry missing integer {key!r}')
    strings = manifest.get('strings', {})
    if not isinstance(strings, dict):
        raise PackError('Pack manifest "strings" must be an object')
    for rel, mapping in strings.items():
        _safe_rel_path(rel)
        if not isinstance(mapping, dict) or not all(isinstance(v, str) for v in mapping.values()):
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
    if 'compatibility' in manifest:
        compat = manifest['compatibility']
        if not isinstance(compat, dict):
            raise PackError('Pack manifest "compatibility" must be an object')
        if 'solbreaker' in compat:
            _parse_version_spec(compat['solbreaker'])
        if 'blitz' in compat:
            _normalize_blitz_specs(compat['blitz'])
    return manifest


@contextmanager
def _archive(path):
    try:
        if not 0 < path.stat().st_size <= MAX_ARCHIVE:
            raise PackError('Invalid pack archive size')
        with checked_zip(path, max_total=MAX_UNPACKED, max_file=MAX_MEMBER,
                         max_entries=MAX_ENTRIES) as (zf, _):
            for entry in zf.infolist():
                if entry.filename != 'manifest.json':
                    _safe_archive_path(entry.filename)
            if 'manifest.json' not in zf.namelist() or zf.getinfo('manifest.json').file_size > MAX_MANIFEST:
                raise PackError('Missing or oversized pack manifest')
            yield zf
    except PackError:
        raise
    except (OSError, ValueError, BadZipFile, NotImplementedError, RecursionError) as exc:
        raise PackError(f'Invalid pack archive: {exc}') from exc


def inspect_pack(pack_path: Path) -> dict:
    """Check all archive paths and bounds before reading the manifest."""
    with _archive(Path(pack_path)) as zf:
        return _validate_manifest(json.loads(zf.read('manifest.json').decode('utf-8')))


def _load_state(packs_root: Path) -> dict:
    from .platform_io import read_regular_file
    state_path = _plain(packs_root/'installed.json')
    if not state_path.is_file():
        return {'schema': STATE_SCHEMA, 'packs': []}
    try:
        state = json.loads(read_regular_file(state_path, 16 << 20))
    except (OSError, ValueError, RecursionError) as exc:
        raise PackError('Invalid pack registry') from exc
    if (not isinstance(state, dict) or state.get('schema') != STATE_SCHEMA
            or not isinstance(state.get('packs'), list)):
        raise PackError('Invalid pack registry')
    ids = set()
    for rec in state['packs']:
        if (not isinstance(rec, dict) or not _valid_pack_id(rec.get('id')) or rec['id'] in ids
                or not isinstance(rec.get('sha256'), str)
                or not re.fullmatch(r'[0-9a-f]{64}', rec['sha256'])):
            raise PackError('Invalid installed pack identifier')
        ids.add(rec['id'])
        for key in ('created_files', 'modified_files'):
            if not isinstance(rec.get(key), list):
                raise PackError('Invalid installed pack file list')
            for rel in rec[key]:
                _safe_rel_path(rel)
                _plain(packs_root/'backups'/rel)
    return state


def _save_state(packs_root: Path, state: dict) -> None:
    packs_root.mkdir(parents=True, exist_ok=True)
    atomic_write(
        packs_root / 'installed.json',
        json.dumps(state, indent=2, ensure_ascii=False).encode('utf-8') + b'\n',
    )


def _check_xml_id_collision(rel: str, parent: ET.Element, tag: str, node: ET.Element) -> None:
    """Reject XML patches whose numeric <id> or <ids> value collides with another tag."""
    id_child = node.find('id')
    if id_child is not None:
        new_id = (id_child.text or '').strip()
        if new_id.isdecimal():
            for child in parent:
                if child.tag == tag:
                    continue
                if (child.findtext('id') or '').strip() == new_id:
                    raise PackError(
                        f"XML ID collision in {rel}: '{tag}' uses id={new_id}, "
                        f"which is already used by '{child.tag}'"
                    )
    elif parent.tag == 'ids':
        new_id = (node.text or '').strip()
        if new_id.isdecimal():
            for child in parent:
                if child.tag == tag:
                    continue
                if (child.text or '').strip() == new_id:
                    raise PackError(
                        f"XML ID collision in {rel} (<ids>): '{tag}' uses id={new_id}, "
                        f"which is already used by '{child.tag}'"
                    )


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
    node = ET.fromstring(patch['xml'])
    _check_xml_id_collision(rel, parent, tag, node)
    for old in list(parent.findall(tag)):
        parent.remove(old)
    parent.append(node)
    ET.indent(root, space='  ')
    out_bytes = ET.tostring(root, encoding='utf-8')
    atomic_write(
        path,
        dvpl.encode(out_bytes) if path.suffix == '.dvpl' else out_bytes,
        replace_symlink=True,
    )
    if rel == 'Data/XML/item_defs/vehicles/common/gun_effects.xml.dvpl':
        _mirror_gun_effects_yaml(client_dir, tag, node)


def _mirror_gun_effects_yaml(client_dir: Path, tag: str, node: ET.Element) -> None:
    """Keep Data/XML/gun_effects.yaml.dvpl in sync with gun_effects.xml.dvpl."""
    yaml_rel = 'Data/XML/gun_effects.yaml.dvpl'
    yaml_path = client_dir / yaml_rel
    if not yaml_path.exists() and not yaml_path.is_symlink():
        return
    blitz = node.find('blitz')
    if blitz is None:
        return
    entries = [(child.tag, (child.text or '').strip()) for child in blitz if (child.text or '').strip()]
    if not entries:
        return
    target = _materialize_parents(client_dir, yaml_rel)
    text = dvpl.read(target).decode('utf-8')
    newline = '\r\n' if '\r\n' in text else '\n'
    lines = text.splitlines()
    # Remove any existing block for `    <tag>:`
    prefix = f'    {tag}:'
    out: list[str] = []
    skipping = False
    for line in lines:
        if line.rstrip() == prefix:
            skipping = True
            continue
        if skipping:
            if line.startswith('    ') and not line.startswith('     '):
                skipping = False
            else:
                continue
        out.append(line)
    out.append(prefix)
    out.append('        keyedArchive:')
    for key, value in entries:
        out.append(f'            {key}:')
        out.append(f'                string: {json.dumps(value, ensure_ascii=False)}')
    atomic_write(target, dvpl.encode((newline.join(out) + newline).encode('utf-8')), replace_symlink=True)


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
                out_lines.append(json.dumps(key, ensure_ascii=False) + ': ' +
                                 json.dumps(remaining.pop(key), ensure_ascii=False))
                continue
        out_lines.append(line)
    for key, val in remaining.items():
        out_lines.append(json.dumps(key, ensure_ascii=False) + ': ' + json.dumps(val, ensure_ascii=False))
    out_bytes = ('\n'.join(out_lines) + '\n').encode('utf-8')
    atomic_write(
        path,
        dvpl.encode(out_bytes) if path.suffix == '.dvpl' else out_bytes,
        replace_symlink=True,
    )


def _validate_archive_files(pack_path: Path, manifest: dict) -> None:
    """Read and verify all declared files from the archive before mutating the client."""
    with _archive(pack_path) as zf:
        wem_total = sum(zf.getinfo(name).file_size for item in manifest.get('wwise_patches', ())
                        for name in item['wems'] if name in zf.NameToInfo)
        if wem_total > MAX_MEMBER:
            raise PackError('Wwise media references exceed pack size limit')
        for rel, expected_sha in manifest.get('files', {}).items():
            try:
                with zf.open(rel) as stream:
                    actual_sha = file_digest(stream, 'sha256').hexdigest()
            except KeyError as exc:
                raise PackError(f'Archive missing declared file: {rel}') from exc
            if actual_sha != expected_sha:
                raise PackError(f'Checksum mismatch for {rel}: expected {expected_sha[:12]}, got {actual_sha[:12]}')
        names = set(zf.namelist())
        for entry in manifest.get('wwise_patches', ()):
            for wem_path in entry['wems']:
                if wem_path not in names:
                    raise PackError(f'Archive missing declared Wwise media: {wem_path}')


def _apply_wwise_patches(
    client_dir: Path,
    pack_path: Path,
    wwise_patches: list[dict],
) -> None:
    from .wot_pc.wwise_patcher import (
        A10_PLAYER_ENGINE, A10_PLAYER_GUN, KA50_PLAYER_ENGINE, _register_events_in_soundbanks_info,
        a10_engine_bank, a10_weapon_bank, clone_event_with_wems, ka50_engine_bank,
    )

    by_bank: dict[str, list[dict]] = {}
    for entry in wwise_patches:
        by_bank.setdefault(entry['bank'], []).append(entry)

    info_additions: list[tuple[str, str, str]] = []
    with _archive(pack_path) as zf:
        for bank_name, entries in by_bank.items():
            rel = f'Data/WwiseSound/{bank_name}.bnk.dvpl'
            bank_path = client_dir / rel
            if not bank_path.exists() and not bank_path.is_symlink():
                raise PackError(f'Wwise soundbank not found in client: {rel}')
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
            if bank_name == 'engine' and any(e['event'] == A10_PLAYER_ENGINE for e in entries):
                bank_bytes = a10_engine_bank(bank_bytes)
            if bank_name == 'weapon' and any(e['event'] == A10_PLAYER_GUN for e in entries):
                bank_bytes = a10_weapon_bank(bank_bytes)
            atomic_write(target, dvpl.encode(bank_bytes), replace_symlink=True)

    info_rel = 'Data/WwiseSound/SoundbanksInfo.json.dvpl'
    info_path = client_dir / info_rel
    if info_additions and (info_path.exists() or info_path.is_symlink()):
        info_target = _materialize_parents(client_dir, info_rel)
        if info_target.is_symlink():
            atomic_write(info_target, info_target.resolve().read_bytes(), replace_symlink=True)
        _register_events_in_soundbanks_info(info_target, info_additions)


def _targets(manifest):
    names = set(manifest.get('files', ())) | set(manifest.get('strings', ()))
    for entry in manifest.get('xml_patches', ()):
        names.add(entry['target'])
        if entry['target'] == 'Data/XML/item_defs/vehicles/common/gun_effects.xml.dvpl':
            names.add('Data/XML/gun_effects.yaml.dvpl')
    for entry in manifest.get('tech_tree', ()):
        names.add(f'Data/Configs/TechTree/{entry["nation"]}_tree.yaml.dvpl')
    for entry in manifest.get('wwise_patches', ()):
        names.add(f'Data/WwiseSound/{entry["bank"]}.bnk.dvpl')
        names.add('Data/WwiseSound/SoundbanksInfo.json.dvpl')
    return names


def _apply_pack_archive(client_dir, pack_path, manifest):
    """Apply validated files and patches to a disposable view of the affected files."""
    with _archive(pack_path) as bundle:
        for rel in manifest.get('files', {}):
            target = _materialize_parents(client_dir, rel)
            with bundle.open(rel) as source, target.open('wb') as output:
                shutil.copyfileobj(source, output, length=1 << 20)
    try:
        for patch in manifest.get('xml_patches', ()):
            _apply_xml_patch(client_dir, patch)
        if manifest.get('tech_tree'):
            from .wot_pc.blitz_xml import register_tech_tree_entries
            by_nation = {}
            for entry in manifest['tech_tree']:
                by_nation.setdefault(entry['nation'], {})[entry['tag']] = (entry['tier'], entry['row'])
            for nation, positions in by_nation.items():
                register_tech_tree_entries(client_dir, nation, positions, shift_if_occupied=False)
        for rel, mapping in manifest.get('strings', {}).items():
            _apply_strings_patch(client_dir, rel, mapping)
        if manifest.get('wwise_patches'):
            _apply_wwise_patches(client_dir, pack_path, manifest['wwise_patches'])
    except PackError:
        raise
    except (ET.ParseError, SyntaxError, RecursionError, OverflowError, ValueError, KeyError) as exc:
        raise PackError('Invalid declarative patch') from exc


def _first_use(records):
    """Only the first writer can tell whether a resource existed before any mods."""
    existing = {}
    for record in records:
        for key, value in (('created_files', False), ('modified_files', True)):
            for name in record[key]:
                existing.setdefault(name, value)
    return existing


def _publish_changes(root, replacements, state):
    """Keep rollback copies on the same volume until the registry is saved."""
    from tempfile import mkdtemp
    previous = Path(mkdtemp(dir=root, prefix='.pack-previous-'))
    moved = []
    try:
        for target, new in replacements:
            original = None
            if os.path.lexists(target):
                if not target.is_file() and not target.is_symlink():
                    raise PackError(f'Invalid pack destination: {target}')
                original = previous/str(len(moved))
                os.replace(target, original)
            moved.append((target, original))
            if new is not None:
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(new, target)
        _save_state(root, state)
    except BaseException:
        # Keep previous/ if the OS itself prevents a rollback.
        for target, original in reversed(moved):
            if original is None:
                target.unlink(missing_ok=True)
            else:
                os.replace(original, target)
        previous.rmdir()
        raise
    shutil.rmtree(previous)


def _refresh_solbreaker_strings(target: Path, rel: str) -> None:
    """Keep Solbreaker UI strings current even when replaying an older backup."""
    if rel not in ('Data/Strings/en.yaml.dvpl', 'Data/Strings/ru.yaml.dvpl') or not target.is_file():
        return
    import yaml
    from . import client_battle_settings
    from .client_ui import STRINGS_RU, _StringsLoader, _local_labels

    relative = rel.removeprefix('Data/')
    document = yaml.load(dvpl.read(target), Loader=_StringsLoader)
    if not isinstance(document, dict) or not any(
            isinstance(key, str) and key.startswith('Local/BattleSettings/') for key in document):
        return
    labels = _local_labels(relative)
    locale = 'ru' if relative == STRINGS_RU else 'en'
    labels['#training_rooms:CreationScreen/Header'] = client_battle_settings.STRINGS[locale]['Settings']
    if any(document.get(key) != value for key, value in labels.items()):
        document.update(labels)
        target.write_bytes(dvpl.encode(yaml.safe_dump(
            document, sort_keys=False, allow_unicode=True, width=1 << 30).encode()))


def _shop_image_targets(old, incoming, plan):
    """Return the independent shop overlays, or None for a full replay."""
    edited = set(_first_use([old])) if old else set()
    if incoming:
        edited.update(_targets(incoming[1]))
    if not edited or not all(re.fullmatch(r'Data/SolbreakerShop/[0-9]+[.](png|webp)', rel) for rel in edited):
        return None
    # Keep the normal path for a manifest with a declarative patch on one
    # of these targets. Only plain files can be replayed independently.
    if any(edited & _targets(dict(manifest, files={})) for _, manifest, _ in plan):
        return None
    return edited


def _edit_packs(client, root, scratch, pack_id, incoming=None):
    """Replace in place in the load order, or remove, without disabling a working pack first."""
    state = _load_state(root)
    records = state['packs']
    old = next((p for p in records if p['id'] == pack_id), None)
    if not old and not incoming:
        raise PackError(f'Pack is not installed: {pack_id!r}')
    stored = _plain(root/'archives'/f'{pack_id}.sbpack')
    if not old and os.path.lexists(stored):
        raise PackError(f'Unregistered archive already exists: {pack_id}')
    # A new overlay only needs its own targets. For replacement or removal,
    # rebuild from originals in the original order, including shared XML.
    originals = _first_use(records)
    plan, names = [], set(originals) if old else set()
    if old:
        for record in records:
            if record is old:
                if incoming:
                    plan.append(incoming)
                continue
            archive = _plain(root/'archives'/f'{record["id"]}.sbpack')
            if not archive.is_file() or archive.stat().st_size > MAX_ARCHIVE:
                raise PackError(f'Missing or oversized stored archive: {record["id"]}')
            with archive.open('rb') as stream:
                if file_digest(stream, 'sha256').hexdigest() != record['sha256']:
                    raise PackError(f'Stored archive checksum mismatch: {record["id"]}')
            manifest = inspect_pack(archive)
            if manifest['id'] != record['id']:
                raise PackError('Stored archive identifier mismatch')
            _validate_archive_files(archive, manifest)
            plan.append((archive, manifest, record))
    else:
        plan.append(incoming)
    for _, manifest, _ in plan:
        names.update(_targets(manifest))
    if len({n.casefold() for n in names}) != len(names):
        raise PackError('Conflicting pack targets')

    # Replaying a vehicle mod from its old backups for an image edit would
    # roll back newer translations and camouflages. Keep validation above.
    shop_images = _shop_image_targets(old, incoming, plan)
    if shop_images:
        names = shop_images

    view = scratch/'client'
    (view/'Data').mkdir(parents=True)
    is_lab = client.name == 'client' and (client.parent/'manifest.json').is_file()
    total = 0
    changes = []
    for rel in sorted(names):
        source = _checked_target(client, rel)
        backup = _plain(root/'backups'/rel)
        if old and rel in originals:
            if not originals[rel]:
                continue
            if not backup.is_file():
                raise PackError(f'Missing original resource: {rel}')
            source = backup
        if not source.exists():
            continue
        size = source.stat().st_size
        total += size
        if not source.is_file() or size > MAX_MEMBER or total > MAX_UNPACKED * max(1, len(plan)):
            raise PackError(f'Invalid resource type or size: {rel}')
        target = view/rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if is_lab:
            _refresh_solbreaker_strings(target, rel)
        if rel not in originals:
            if os.path.lexists(backup):
                raise PackError(f'Unexpected existing backup: {rel}')
            saved = scratch/'original'/rel
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(target, saved)
            changes.append((backup, saved))

    next_records = [] if old else list(records)
    for archive, manifest, record in plan:
        if shop_images:
            files = {path: digest for path, digest in manifest.get('files', {}).items() if path in names}
            if not files and 'created_files' in record:
                next_records.append(record)
                continue
            manifest = {'files': files}
        targets = _targets(manifest)
        existed = {name for name in targets if (view/name).is_file()}
        _apply_pack_archive(view, archive, manifest)
        applied = {name for name in targets if (view/name).is_file()}
        # A mixed pack can own other resources outside a partial replay.
        created = set(record.get('created_files', ())) - names
        modified = set(record.get('modified_files', ())) - names
        record.update(created_files=sorted(created | (applied - existed)),
                      modified_files=sorted(modified | (applied & existed)))
        next_records.append(record)
    used = _first_use(next_records)
    for rel in sorted(names):
        target = _materialize_parents(client, rel)
        changes.append((target, view/rel if (view/rel).is_file() else None))
        if rel in originals and not used.get(rel):
            backup = _plain(root/'backups'/rel)
            if backup.exists():
                changes.append((backup, None))
    changes.append((stored, incoming[0] if incoming else None))
    state['packs'] = next_records
    _publish_changes(root, changes, state)
    if not shop_images and client.name == 'client' and (client.parent/'documents').is_dir():
        from . import client_practice_picker
        try:
            client_practice_picker.install(client.parent, force=True)
        except (OSError, ValueError):
            pass
    return incoming[2] if incoming else old


def list_packs(lab_or_client: Path) -> list[dict]:
    """Return installed pack records for a prepared lab or client directory."""
    _, packs_root = _resolve_paths(lab_or_client)
    return list(_load_state(packs_root).get('packs', []))


def reapply_pack_xml_patches(lab_or_client: Path, targets) -> list[str]:
    """Re-apply installed packs' xml_patches for the given Data/ targets.

    Used after UI/catalog overlay refreshes (such as ``install_sandbox_bindings``)
    so pack-registered XML entries (e.g. Voidbreaker's 0x207 camouflage 5207 in
    ``camouflages.xml.dvpl``) are preserved and self-healed if previously overwritten.
    """
    wanted = {t if t.startswith('Data/') else f'Data/{t}' for t in targets}
    if not wanted:
        return []
    client_dir, packs_root = _resolve_paths(lab_or_client)
    if not (packs_root / 'installed.json').is_file():
        return []
    state = _load_state(packs_root)
    applied: list[str] = []
    for record in state.get('packs', ()):
        archive = _plain(packs_root / 'archives' / f'{record["id"]}.sbpack')
        if not archive.is_file() or archive.stat().st_size > MAX_ARCHIVE:
            continue
        with archive.open('rb') as stream:
            if file_digest(stream, 'sha256').hexdigest() != record['sha256']:
                continue
        manifest = inspect_pack(archive)
        if manifest['id'] != record['id']:
            continue
        for patch in manifest.get('xml_patches', ()):
            if patch['target'] in wanted:
                _apply_xml_patch(client_dir, patch)
                if patch['target'] not in applied:
                    applied.append(patch['target'])
    return applied


def install_pack(lab_or_client: Path, pack_path: Path) -> dict:
    """Validate and install a ``.sbpack`` archive into a prepared lab/client."""
    client_dir, packs_root = _resolve_paths(lab_or_client)
    pack_path = Path(pack_path).expanduser().resolve()
    if not pack_path.is_file() or not 0 < pack_path.stat().st_size <= MAX_ARCHIVE:
        raise PackError('Invalid pack archive size or type')
    packs_root.mkdir(parents=True, exist_ok=True)
    # Validate and apply the same private snapshot, even if the user replaces
    # a file in Downloads. Never hold the expanded archive in memory.
    with TemporaryDirectory(dir=packs_root, prefix='.pack-') as scratch:
        archive = Path(scratch)/'incoming.sbpack'
        with pack_path.open('rb') as src, archive.open('xb') as dst:
            digest = sha256()
            while chunk := src.read(1 << 20):
                if dst.tell() + len(chunk) > MAX_ARCHIVE:
                    raise PackError('Archive grew beyond the supported size')
                digest.update(chunk)
                dst.write(chunk)
        archive_sha = digest.hexdigest()
        manifest = inspect_pack(archive)
        ensure_pack_compatible(manifest)
        _validate_archive_files(archive, manifest)
        record = {key: manifest[key] for key in ('id', 'name', 'version')}
        record.update(scope=manifest.get('scope', 'client'), description=manifest.get('description', ''),
                      sha256=archive_sha)
        if 'compatibility' in manifest:
            record['compatibility'] = manifest['compatibility']
        return _edit_packs(client_dir, packs_root, Path(scratch), record['id'], (archive, manifest, record))


def uninstall_pack(lab_or_client: Path, pack_id: str) -> dict:
    """Remove an installed pack, restoring backups and replaying remaining packs."""
    client_dir, packs_root = _resolve_paths(lab_or_client)
    if not _valid_pack_id(pack_id) or not packs_root.is_dir():
        raise PackError(f'Pack is not installed: {pack_id!r}')
    with TemporaryDirectory(dir=packs_root, prefix='.pack-') as scratch:
        return _edit_packs(client_dir, packs_root, Path(scratch), pack_id)


def build_pack(
    output_path: Path,
    *,
    pack_id: str,
    name: str,
    version: str = '1.0.0',
    scope: str = 'client',
    description: str = '',
    compatibility: dict | None = None,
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
        'schema': PACK_SCHEMA if compatibility else 1,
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
    if compatibility:
        manifest['compatibility'] = compatibility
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
