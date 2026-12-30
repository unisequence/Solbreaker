"""Apply the native client's automatic-login flag and preserve saved tokens."""
import json
import os
from pathlib import Path
import struct

from .connection import atomic_write
from .dava_scene import Archive
from .platform_io import open_private_file

_VAULT_NAME = 'solbreaker-saved-login.json'


def _encode_string(value):
    raw = value.encode('utf-8')
    return b'\x04' + struct.pack('<I', len(raw)) + raw


def _parse_archive_entries(raw):
    reader = Archive(raw)
    if reader.take(4) != b'KA\x01\x00':
        raise ValueError('Unsupported saved-login archive format')
    count = reader.number('I')
    if count > len(raw):
        raise ValueError('Invalid saved-login archive count')
    entries = []
    seen = set()
    for _ in range(count):
        start = reader.pos
        key = reader.value(reader.number('B'), 1)
        if not isinstance(key, str) or key in seen:
            raise ValueError('Invalid saved-login archive key')
        seen.add(key)
        kind = reader.number('B')
        val_pos = reader.pos
        value = reader.value(kind, 1)
        entries.append((key, kind, value, start, val_pos, reader.pos))
    if reader.pos != len(raw):
        raise ValueError('Trailing saved-login archive data')
    return entries


def _patch_archive(raw, updates):
    entries = _parse_archive_entries(raw)
    by_key = {key: (kind, value) for key, kind, value, *_ in entries}
    out = bytearray(b'KA\x01\x00' + struct.pack('<I', 0))
    written = set()
    new_count = 0
    for key, kind, value, start, val_pos, end in entries:
        if key not in updates:
            out += raw[start:end]
            new_count += 1
            continue
        target = updates[key]
        written.add(key)
        if target is None:
            continue
        if isinstance(target, bool):
            if kind != 1 or value not in (0, 1):
                raise ValueError('Invalid automatic-login value')
            out += raw[start:val_pos] + bytes([target])
        elif isinstance(target, str):
            out += _encode_string(key) + _encode_string(target)
        else:
            raise ValueError(f'Unsupported archive value for {key}')
        new_count += 1
    for key, target in updates.items():
        if key in written or target is None:
            continue
        if isinstance(target, bool):
            out += _encode_string(key) + b'\x01' + bytes([target])
        elif isinstance(target, str):
            out += _encode_string(key) + _encode_string(target)
        else:
            raise ValueError(f'Unsupported archive value for {key}')
        new_count += 1
    struct.pack_into('<I', out, 4, new_count)
    return bytes(out)


def automatic_login_archive(raw, enabled):
    if type(enabled) is not bool:
        raise ValueError('Automatic login must be a boolean')
    return _patch_archive(raw, {'UseAutoLogin': enabled})


def _load_vault(documents):
    path = Path(documents) / _VAULT_NAME
    if not path.is_file():
        return {'last_server': None, 'servers': {}}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'last_server': None, 'servers': {}}
    if not isinstance(data, dict) or not isinstance(data.get('servers'), dict):
        return {'last_server': None, 'servers': {}}
    return {
        'last_server': data.get('last_server') if isinstance(data.get('last_server'), str) else None,
        'servers': dict(data['servers']),
    }


def _save_vault(documents, vault):
    path = Path(documents) / _VAULT_NAME
    atomic_write(path, json.dumps(vault, ensure_ascii=False, indent=2).encode('utf-8'))


def _read_device_archives(documents):
    cache = Path(documents) / 'DAVAProject/cache'
    files = []
    for name in ('device_data.dat', 'device_data.dat.bk'):
        path = cache / name
        if not path.exists():
            continue
        descriptor = open_private_file(cache, name)
        with os.fdopen(descriptor, 'rb') as stream:
            if os.fstat(stream.fileno()).st_size > 4 << 20:
                raise ValueError('Saved-login archive is too large')
            raw = stream.read()
        files.append((path, raw))
    return files


def capture_saved_login(documents, server_id=None):
    """Snapshot the native client's WGNtoken2 after exit so crashes cannot lose it."""
    if not server_id or not documents:
        return False
    try:
        files = _read_device_archives(documents)
    except (OSError, ValueError):
        return False
    if not files:
        return False
    try:
        entries = {k: v for k, _, v, *_ in _parse_archive_entries(files[0][1])}
    except ValueError:
        return False
    vault = _load_vault(documents)
    token = entries.get('WGNtoken2')
    login = entries.get('WGNlogin')
    auto = entries.get('UseAutoLogin')
    changed = False
    if isinstance(token, str) and token:
        record = {'token': token}
        if isinstance(login, str) and login:
            record['login'] = login
        if vault['servers'].get(server_id) != record or vault['last_server'] != server_id:
            vault['servers'][server_id] = record
            vault['last_server'] = server_id
            changed = True
    elif auto == 0 and vault['last_server'] == server_id and server_id in vault['servers']:
        # Explicit in-game logout clears WGNtoken2 and sets UseAutoLogin=0.
        del vault['servers'][server_id]
        changed = True
    if changed:
        _save_vault(documents, vault)
    return changed


def configure_automatic_login(documents, enabled, *, server_id=None):
    """Called only while the owning client's configuration lock is held and it is idle."""
    if type(enabled) is not bool:
        raise ValueError('Automatic login must be a boolean')
    files = _read_device_archives(documents)
    updates = {'UseAutoLogin': enabled}
    if server_id:
        vault = _load_vault(documents)
        if not enabled:
            if server_id in vault['servers']:
                del vault['servers'][server_id]
                _save_vault(documents, vault)
        elif files:
            primary_entries = {k: v for k, _, v, *_ in _parse_archive_entries(files[0][1])}
            live_token = primary_entries.get('WGNtoken2')
            live_login = primary_entries.get('WGNlogin')
            live_auto = primary_entries.get('UseAutoLogin')
            switched = vault['last_server'] is not None and vault['last_server'] != server_id
            saved = vault['servers'].get(server_id)
            if switched:
                # Preserve previous server's token before swapping.
                if isinstance(live_token, str) and live_token:
                    prev = {'token': live_token}
                    if isinstance(live_login, str) and live_login:
                        prev['login'] = live_login
                    vault['servers'][vault['last_server']] = prev
                if isinstance(saved, dict) and isinstance(saved.get('token'), str) and saved['token']:
                    updates['WGNtoken2'] = saved['token']
                    if isinstance(saved.get('login'), str) and saved['login']:
                        updates['WGNlogin'] = saved['login']
                vault['last_server'] = server_id
                _save_vault(documents, vault)
            elif isinstance(live_token, str) and live_token:
                record = {'token': live_token}
                if isinstance(live_login, str) and live_login:
                    record['login'] = live_login
                if vault['servers'].get(server_id) != record or vault['last_server'] != server_id:
                    vault['servers'][server_id] = record
                    vault['last_server'] = server_id
                    _save_vault(documents, vault)
            elif live_auto == 0:
                # User explicitly logged out in-game; do not force the old account back.
                if server_id in vault['servers'] or vault['last_server'] != server_id:
                    vault['servers'].pop(server_id, None)
                    vault['last_server'] = server_id
                    _save_vault(documents, vault)
            elif isinstance(saved, dict) and isinstance(saved.get('token'), str) and saved['token']:
                # Token disappeared (crash / transient error) while UseAutoLogin remained enabled: restore it.
                updates['WGNtoken2'] = saved['token']
                if isinstance(saved.get('login'), str) and saved['login']:
                    updates['WGNlogin'] = saved['login']
                if vault['last_server'] != server_id:
                    vault['last_server'] = server_id
                    _save_vault(documents, vault)
            elif len(files) > 1:
                # Fresh profile crashed before vault capture: recover token from device_data.dat.bk if intact.
                bk_entries = {k: v for k, _, v, *_ in _parse_archive_entries(files[1][1])}
                bk_token = bk_entries.get('WGNtoken2')
                bk_login = bk_entries.get('WGNlogin')
                if isinstance(bk_token, str) and bk_token:
                    updates['WGNtoken2'] = bk_token
                    record = {'token': bk_token}
                    if isinstance(bk_login, str) and bk_login:
                        updates['WGNlogin'] = bk_login
                        record['login'] = bk_login
                    vault['servers'][server_id] = record
                    vault['last_server'] = server_id
                    _save_vault(documents, vault)
    changed = 0
    pending = []
    for path, raw in files:
        updated = _patch_archive(raw, updates)
        if updated != raw:
            pending.append((path, updated))
    for path, updated in pending:
        atomic_write(path, updated)
        changed += 1
    return changed
