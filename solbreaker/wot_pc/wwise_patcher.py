"""Wwise SoundBank (.bnk) BKHD v135 patcher and WoT PC audioww extractor.

Allows cloning existing native Blitz Wwise events (preserving all RTPC speed/RPM/load
curves, 3D attenuation, and bus routing) under new event names (e.g.
``tanks/pc/treads/wheeled`` -> ``tanks_pc_treads_wheeled``) and substituting embedded
``.wem`` media extracted from WoT PC ``audioww-part*.pkg`` archives.
"""
from __future__ import annotations

import hashlib
import struct
import zipfile
from pathlib import Path


def fnv1_32(name: str) -> int:
    """Wwise 32-bit FNV-1 hash (lowercase ASCII, '/' normalized to '_')."""
    h = 2166136261
    for b in name.replace('/', '_').lower().encode('ascii'):
        h = ((h * 16777619) ^ b) & 0xffffffff
    return h


def parse_bnk_chunks(raw: bytes) -> list[tuple[bytes, bytes]]:
    chunks: list[tuple[bytes, bytes]] = []
    pos = 0
    while pos + 8 <= len(raw):
        tag = raw[pos:pos + 4]
        sz = struct.unpack_from('<I', raw, pos + 4)[0]
        chunks.append((tag, raw[pos + 8:pos + 8 + sz]))
        pos += 8 + sz
    return chunks


def build_bnk_chunks(chunks: list[tuple[bytes, bytes]]) -> bytes:
    out = bytearray()
    for tag, body in chunks:
        out += tag + struct.pack('<I', len(body)) + body
    return bytes(out)


def _parse_didx(didx_bytes: bytes) -> list[tuple[int, int, int]]:
    return [
        struct.unpack_from('<III', didx_bytes, i)
        for i in range(0, len(didx_bytes), 12)
    ]


def _parse_hirc(hirc_bytes: bytes) -> list[tuple[int, int, bytes]]:
    """Return list of (obj_type, obj_id, body_after_id)."""
    cnt = struct.unpack_from('<I', hirc_bytes, 0)[0]
    p = 4
    objs: list[tuple[int, int, bytes]] = []
    for _ in range(cnt):
        otype = hirc_bytes[p]
        osz = struct.unpack_from('<I', hirc_bytes, p + 1)[0]
        oid = struct.unpack_from('<I', hirc_bytes, p + 5)[0]
        body = hirc_bytes[p + 9:p + 5 + osz]
        objs.append((otype, oid, body))
        p += 5 + osz
    return objs


def _build_hirc(objs: list[tuple[int, int, bytes]]) -> bytes:
    out = bytearray(struct.pack('<I', len(objs)))
    for otype, oid, body in objs:
        out.append(otype)
        out += struct.pack('<II', 4 + len(body), oid)
        out += body
    return bytes(out)


def _collect_reachable_hirc(
    objs_by_id: dict[int, tuple[int, bytes]],
    root_event_id: int,
) -> list[int]:
    """Collect Event -> Actions -> Containers -> Sounds reachable from root_event_id."""
    if root_event_id not in objs_by_id:
        raise KeyError(f'Donor event {root_event_id:#x} not found in HIRC')
    otype, body = objs_by_id[root_event_id]
    if otype != 4:
        raise ValueError(f'Object {root_event_id:#x} is type {otype}, expected Event (4)')

    order: list[int] = [root_event_id]
    visited: set[int] = {root_event_id}

    acnt = body[0]
    action_ids = list(struct.unpack_from(f'<{acnt}I', body, 1))
    stack: list[int] = []
    for aid in action_ids:
        if aid in objs_by_id and aid not in visited:
            visited.add(aid)
            order.append(aid)
            _, abody = objs_by_id[aid]
            if len(abody) >= 6:
                _, target_id = struct.unpack_from('<HI', abody, 0)
                if target_id in objs_by_id and target_id not in visited:
                    stack.append(target_id)

    while stack:
        cur = stack.pop()
        if cur in visited or cur not in objs_by_id:
            continue
        visited.add(cur)
        order.append(cur)
        ct, cb = objs_by_id[cur]
        if ct == 2:
            continue  # Leaf Sound object
        # Scan for child container/sound object IDs referenced inside this container
        for off in range(len(cb) - 3):
            cand = struct.unpack_from('<I', cb, off)[0]
            if cand in objs_by_id and cand not in visited and objs_by_id[cand][0] in (2, 5, 6, 9, 10, 11):
                stack.append(cand)

    return order


def _remap_ids_in_bytes(data: bytes, id_map: dict[int, int]) -> bytes:
    """Replace every 4-byte LE occurrence of any key in id_map with its mapped value."""
    buf = bytearray(data)
    i = 0
    end = len(buf) - 3
    while i < end:
        val = struct.unpack_from('<I', buf, i)[0]
        mapped = id_map.get(val)
        if mapped is not None:
            struct.pack_into('<I', buf, i, mapped)
            i += 4
        else:
            i += 1
    return bytes(buf)


def _allocate_event_ids(objs_by_id, subgraph, new_event_name):
    new_event_id = fnv1_32(new_event_name)
    used_ids = {*objs_by_id, new_event_id}
    id_map = {subgraph[0]: new_event_id}
    for idx, old_id in enumerate(subgraph[1:], start=1):
        cand = fnv1_32(f'{new_event_name}_clone_{idx}_{old_id:08x}')
        while cand in used_ids or cand == 0:
            cand = (cand + 1) & 0xffffffff
        id_map[old_id] = cand
        used_ids.add(cand)
    return id_map


def _adjust_container_bus_volume(body: bytes, delta_db: float) -> bytes:
    """Adjust AkPropID=6 (BusVolume dB) in a BKHD v135 container's NodeBaseParams."""
    if abs(delta_db) < 1e-6 or len(body) < 13:
        return body
    p = 0
    _ov_fx = body[p]
    p += 1
    n_fx = body[p]
    p += 1
    if n_fx > 0:
        p += 1 + n_fx * 7
    # bOverrideAttachmentParams(1) + OverrideBusId(4) + DirectParentID(4) + byBitVector(1)
    p += 10
    if p >= len(body):
        return body
    c_props = body[p]
    pids_off = p + 1
    vals_off = pids_off + c_props
    vals_end = vals_off + c_props * 4
    if vals_end > len(body):
        return body
    pids = list(body[pids_off:vals_off])
    vals = list(struct.unpack_from(f'<{c_props}f', body, vals_off))
    target_pid = 6  # BusVolume (dB) in BKHD v135
    if target_pid in pids:
        idx = pids.index(target_pid)
        vals[idx] += delta_db
    else:
        ins = 0
        while ins < len(pids) and pids[ins] < target_pid:
            ins += 1
        pids.insert(ins, target_pid)
        vals.insert(ins, delta_db)
    new_bundle = (
        bytes([len(pids)])
        + bytes(pids)
        + struct.pack(f'<{len(vals)}f', *vals)
    )
    return body[:p] + new_bundle + body[vals_end:]


def clone_event_with_wems(
    bank_bytes: bytes,
    donor_event_name: str,
    new_event_name: str,
    wem_samples: list[bytes],
    *,
    plugin_id: int | None = None,
    volume_db: float = 0.0,
) -> bytes:
    """Clone a donor Event subtree under new_event_name with embedded WEM samples.

    Idempotent: if new_event_name already exists in the bank's HIRC, returns bank_bytes
    unchanged.
    """
    if not wem_samples:
        raise ValueError('wem_samples must be non-empty')

    chunks = parse_bnk_chunks(bank_bytes)
    chunk_map = {tag: body for tag, body in chunks}
    if b'HIRC' not in chunk_map:
        raise ValueError('SoundBank missing HIRC chunk')

    hirc_objs = _parse_hirc(chunk_map[b'HIRC'])
    objs_by_id = {oid: (otype, body) for otype, oid, body in hirc_objs}

    new_event_id = fnv1_32(new_event_name)
    if new_event_id in objs_by_id:
        return bank_bytes

    donor_event_id = fnv1_32(donor_event_name)
    subgraph = _collect_reachable_hirc(objs_by_id, donor_event_id)

    id_map = _allocate_event_ids(objs_by_id, subgraph, new_event_name)

    # Prepare DIDX + DATA for embedded WEMs (deduplicated by content hash)
    didx_entries = _parse_didx(chunk_map.get(b'DIDX', b''))
    data_buf = bytearray(chunk_map.get(b'DATA', b''))
    used_media_ids = {fid for fid, _, _ in didx_entries}

    wem_media_ids: list[int] = []
    seen_wem_hash: dict[bytes, int] = {}
    for idx, wem in enumerate(wem_samples):
        digest = hashlib.sha1(wem).digest()
        if digest in seen_wem_hash:
            wem_media_ids.append(seen_wem_hash[digest])
            continue
        mid = fnv1_32(f'{new_event_name}_wem_{idx}')
        while mid in used_media_ids or mid == 0:
            mid = (mid + 1) & 0xffffffff
        used_media_ids.add(mid)
        # 16-byte align DATA offset
        pad = (-len(data_buf)) & 15
        if pad:
            data_buf += b'\x00' * pad
        off = len(data_buf)
        data_buf += wem
        didx_entries.append((mid, off, len(wem)))
        seen_wem_hash[digest] = mid
        wem_media_ids.append(mid)

    # Identify root target containers of the donor Event's Actions for optional volume_db adjustment
    root_target_ids: set[int] = set()
    if abs(volume_db) >= 1e-6:
        _, ev_body = objs_by_id[donor_event_id]
        acnt = ev_body[0]
        for aid in struct.unpack_from(f'<{acnt}I', ev_body, 1):
            if aid in objs_by_id and len(objs_by_id[aid][1]) >= 6:
                _, tid = struct.unpack_from('<HI', objs_by_id[aid][1], 0)
                if tid in objs_by_id and objs_by_id[tid][0] in (5, 6, 9):
                    root_target_ids.add(tid)

    # Build cloned HIRC objects in the EXACT topological order they appeared in the donor bank
    # (child Sounds before parent Containers before Actions before Event).
    orig_index = {oid: idx for idx, (_, oid, _) in enumerate(hirc_objs)}
    subgraph_ordered = sorted(subgraph, key=lambda oid: orig_index.get(oid, 0))
    sound_idx = 0
    cloned_objs: list[tuple[int, int, bytes]] = []
    for old_id in subgraph_ordered:
        otype, body = objs_by_id[old_id]
        new_id = id_map[old_id]
        new_body = bytearray(_remap_ids_in_bytes(body, id_map))
        if old_id in root_target_ids:
            new_body = bytearray(_adjust_container_bus_volume(bytes(new_body), volume_db))
        if otype == 2 and len(new_body) >= 13 and (struct.unpack_from('<I', new_body, 0)[0] & 0xFFFF) == 0x0001:
            # Sound (v135) with AkPluginTypeCodec (skip Silence/generator plugins 0x0002):
            # <I pluginId, B streamType, I sourceId, I inMemoryMediaSize
            wem_i = sound_idx % len(wem_samples)
            sound_idx += 1
            if plugin_id is not None:
                struct.pack_into('<I', new_body, 0, plugin_id)
            new_body[4] = 0  # Embedded in DIDX/DATA (no .pck lookup needed)
            struct.pack_into('<II', new_body, 5, wem_media_ids[wem_i], len(wem_samples[wem_i]))
        cloned_objs.append((otype, new_id, bytes(new_body)))

    new_hirc = _build_hirc(hirc_objs + cloned_objs)
    # Wwise binary-searches DIDX by media_id, so entries MUST stay sorted ascending.
    didx_entries.sort(key=lambda e: e[0])
    new_didx = b''.join(struct.pack('<III', fid, foff, fsz) for fid, foff, fsz in didx_entries)

    out_chunks: list[tuple[bytes, bytes]] = []
    has_didx = b'DIDX' in chunk_map
    has_data = b'DATA' in chunk_map
    for tag, body in chunks:
        if tag == b'BKHD':
            # Wwise requires DATA payload to begin on a 16-byte boundary relative to bank start.
            # Strip trailing zero padding above 20 bytes, then pad BKHD to align DATA after DIDX.
            bkhd_base = body[:20] if len(body) >= 20 else body
            bkhd_pad = (-(len(bkhd_base) + 24 + len(new_didx))) & 15
            out_chunks.append((b'BKHD', bkhd_base + b'\x00' * bkhd_pad))
        elif tag == b'DIDX':
            out_chunks.append((b'DIDX', new_didx))
        elif tag == b'DATA':
            out_chunks.append((b'DATA', bytes(data_buf)))
        elif tag == b'HIRC':
            if not has_didx:
                out_chunks.append((b'DIDX', new_didx))
            if not has_data:
                out_chunks.append((b'DATA', bytes(data_buf)))
            out_chunks.append((b'HIRC', new_hirc))
        else:
            out_chunks.append((tag, body))

    return build_bnk_chunks(out_chunks)


def parse_akpk_sounds(pck_bytes: bytes) -> dict[int, tuple[int, int]]:
    """Parse Wwise AKPK (.pck) sound LUT: return {media_id: (offset, size)}."""
    if pck_bytes[:4] != b'AKPK':
        raise ValueError('Not an AKPK package')
    hdr_sz, ver, lang_sz, bnk_sz, snd_sz = struct.unpack_from('<IIIII', pck_bytes, 4)
    snd_off = 4 + 4 + 4 + 16 + lang_sz + bnk_sz  # 28 + lang_sz + bnk_sz
    # Header is: magic(4), hdr_sz(4), ver(4), lang_sz(4), bnk_sz(4), snd_sz(4), ext_sz(4) = 28 bytes
    cnt = struct.unpack_from('<I', pck_bytes, snd_off)[0]
    lut: dict[int, tuple[int, int]] = {}
    p = snd_off + 4
    for _ in range(cnt):
        fid, mult, fsz, off_blocks, lang_id = struct.unpack_from('<IIIII', pck_bytes, p)
        lut[fid] = (off_blocks * mult, fsz)
        p += 20
    return lut


def extract_wot_pc_event_wems(
    pkg_paths: list[Path],
    event_name: str,
    *,
    bank_hint: str | None = None,
) -> list[tuple[int, bytes]]:
    """Locate event_name in WoT PC audioww-part*.pkg and extract its full .wem samples."""
    target_eid = fnv1_32(event_name)
    zips = [zipfile.ZipFile(p, 'r') for p in pkg_paths if p.exists()]
    try:
        # Step 1: find the .bnk containing target_eid
        found_bnk: bytes | None = None
        for zf in zips:
            for name in zf.namelist():
                if not name.endswith('.bnk'):
                    continue
                if bank_hint and bank_hint.lower() not in name.lower():
                    continue
                raw = zf.read(name)
                chunks = dict(parse_bnk_chunks(raw))
                if b'HIRC' not in chunks:
                    continue
                objs = _parse_hirc(chunks[b'HIRC'])
                if any(otype == 4 and oid == target_eid for otype, oid, _ in objs):
                    found_bnk = raw
                    break
            if found_bnk is not None:
                break

        if found_bnk is None:
            return []

        chunks = dict(parse_bnk_chunks(found_bnk))
        didx = {fid: (foff, fsz) for fid, foff, fsz in _parse_didx(chunks.get(b'DIDX', b''))}
        data_chunk = chunks.get(b'DATA', b'')
        objs_by_id = {oid: (otype, body) for otype, oid, body in _parse_hirc(chunks[b'HIRC'])}
        subgraph = _collect_reachable_hirc(objs_by_id, target_eid)

        # Collect unique source media IDs from reachable Sound objects
        media_ids: list[int] = []
        seen: set[int] = set()
        for oid in subgraph:
            otype, body = objs_by_id[oid]
            if otype == 2 and len(body) >= 13:
                _, _stype, src_id, _msz = struct.unpack_from('<IBII', body, 0)
                if src_id and src_id not in seen:
                    seen.add(src_id)
                    media_ids.append(src_id)

        # Step 2: resolve full WEM bytes from .pck files (preferring full streamed over prefetch DIDX)
        needed = set(media_ids)
        resolved: dict[int, bytes] = {}
        for zf in zips:
            for name in zf.namelist():
                if not name.endswith('.pck'):
                    continue
                if not needed:
                    break
                pck_raw = zf.read(name)
                try:
                    lut = parse_akpk_sounds(pck_raw)
                except Exception:
                    continue
                hits = needed & lut.keys()
                for mid in hits:
                    off, sz = lut[mid]
                    resolved[mid] = pck_raw[off:off + sz]
                needed -= hits

        # Fallback to embedded DIDX/DATA if not in .pck
        for mid in list(needed):
            if mid in didx:
                off, sz = didx[mid]
                resolved[mid] = data_chunk[off:off + sz]

        return [(mid, resolved[mid]) for mid in media_ids if mid in resolved]
    finally:
        for zf in zips:
            zf.close()


def _select_vorbis66_wems(wems: list[tuple[int, bytes]]) -> list[bytes]:
    """Filter for Wwise Vorbis fmt_sz=66 (0xFFFF) compatible with Blitz BKHD v135.

    Prefers seamless looping samples (RIFF 'smpl' chunk present) when available.
    """
    vorbis = [
        w for _, w in wems
        if len(w) >= 86
        and w[:4] == b'RIFF'
        and struct.unpack_from('<I', w, 16)[0] == 66
        and struct.unpack_from('<H', w, 20)[0] == 0xffff
    ]
    loops = [w for w in vorbis if b'smpl' in w[:256]]
    return loops if loops else vorbis


def bank_has_event(bnk_path: Path, event_name: str) -> bool:
    """Check whether a .bnk.dvpl SoundBank contains the given Wwise event."""
    if not bnk_path.exists():
        return False
    from .. import dvpl
    raw = dvpl.read(bnk_path)
    chunks = dict(parse_bnk_chunks(raw))
    if b'HIRC' not in chunks:
        return False
    eid = fnv1_32(event_name)
    return any(otype == 4 and oid == eid for otype, oid, _ in _parse_hirc(chunks[b'HIRC']))


def _register_events_in_soundbanks_info(
    info_path: Path,
    additions: list[tuple[str, str, str]],
) -> None:
    """Add cloned events to SoundbanksInfo.json.dvpl so DAVA resolves their event IDs.

    additions: list of (bank_short_name, donor_event_name, new_event_name).
    """
    import json
    from .. import dvpl

    if not info_path.exists():
        return
    doc = json.loads(dvpl.read(info_path).decode('utf-8'))
    banks = doc.get('SoundBanksInfo', {}).get('SoundBanks', [])
    by_name = {b.get('ShortName'): b for b in banks}
    changed = False
    for bank_name, donor_name, new_name in additions:
        bank = by_name.get(bank_name)
        if not bank:
            continue
        events = bank.setdefault('IncludedEvents', [])
        new_ww = new_name.replace('/', '_')
        donor_ww = donor_name.replace('/', '_')
        if any(e.get('Name') == new_ww for e in events):
            continue
        donor_ev = next((e for e in events if e.get('Name') == donor_ww), None)
        entry = {
            'Id': str(fnv1_32(new_ww)),
            'Name': new_ww,
            'ObjectPath': (donor_ev['ObjectPath'].replace(donor_ww, new_ww)
                           if donor_ev and 'ObjectPath' in donor_ev else f'\\Events\\{new_ww}'),
            'DurationType': (donor_ev.get('DurationType', 'Infinite') if donor_ev else 'Infinite'),
        }
        if donor_ev and 'MaxAttenuation' in donor_ev:
            entry['MaxAttenuation'] = donor_ev['MaxAttenuation']
        events.append(entry)
        changed = True
    if changed:
        from ..connection import atomic_write
        atomic_write(info_path, dvpl.encode(json.dumps(doc, separators=(',', ':')).encode('utf-8')),
                     replace_symlink=True)


_LIGHT_TRACK_EVENT = 'tanks/pc/treads/lt'
_CZECH_TRACK_EVENT = 'tanks/pc/treads/sol_czech_lt'
_LIGHT_TRACK_ROUGHNESS_MEDIA = {61091693, 574814248}


KA50_PLAYER_ENGINE = 'tanks/pc/engine/ussr_ka50'
A10_PLAYER_ENGINE = 'tanks/pc/engine/usa_a10'
A10_PLAYER_GUN = 'play_wpn_a10_1p'


def ka50_engine_bank(raw: bytes) -> bytes:
    """Bind the player rotor loop to the DLL's per-object spool-down control."""
    return _aircraft_engine_bank(raw, KA50_PLAYER_ENGINE, 'sol_ka50')


def a10_engine_bank(raw: bytes) -> bytes:
    """Bind the TF34 loop to the player jet's throttle and shutdown curve."""
    return _aircraft_engine_bank(raw, A10_PLAYER_ENGINE, 'sol_a10')


def a10_weapon_bank(raw: bytes) -> bytes:
    """Attenuate only the pilot's predicted gun effect during rocket launches."""
    # Default 0 keeps the stock gun audible. The 620 ms release in the DLL
    # covers the 420 ms WEM plus prediction delay, even at a lower pitch.
    curve = _aircraft_curve('sol_a10_launch', 'sol_a10_gun_fade', 0,
                            [(0., 0.), (.1, -96.), (1., -96.)])
    return _aircraft_sound_curves(raw, A10_PLAYER_GUN, [curve])


def _aircraft_curve(control, name, prop, points):
    # Wwise v135, GameParameter, additive Volume (dB) or Pitch (cents).
    header = struct.pack('<IBBBIBH', fnv1_32(control), 0, 2, prop, fnv1_32(name), 0, len(points))
    return header + b''.join(struct.pack('<ffI', x, y, 4) for x, y in points)


def _aircraft_engine_bank(raw: bytes, event: str, prefix: str) -> bytes:
    def curve(prop, points):
        return _aircraft_curve(prefix + '_spool_down', f'{prefix}_fade_{prop}', prop, points)

    if event == A10_PLAYER_ENGINE:
        curves = [curve(0, [(0., 0.), (.68, -4.), (.9, -18.), (1., -96.)]),
                  curve(2, [(0., 0.), (.68, -320.), (1., -1300.)])]
    else:
        curves = [curve(0, [(0., 0.), (.5, -7.), (.85, -18.), (1., -96.)]),
                  curve(2, [(0., 0.), (.5, -450.), (1., -1500.)])]
    return _aircraft_sound_curves(raw, event, curves)


def _aircraft_sound_curves(raw: bytes, event: str, entries: list[bytes]) -> bytes:
    chunks = parse_bnk_chunks(raw)
    bank = dict(chunks)
    if bank.get(b'BKHD', b'')[:4] != struct.pack('<I', 135) or b'HIRC' not in bank:
        return raw
    objects = _parse_hirc(bank[b'HIRC'])
    by_id = {ident: (kind, body) for kind, ident, body in objects}
    player = fnv1_32(event)
    if by_id.get(player, (None,))[0] != 4:
        return raw

    curves = struct.pack('<H', len(entries)) + b''.join(entries)
    # Only the cloned embedded WEM belongs to us. Leave the donor, NPC
    # event, silence generators and any unrelated, shared nodes alone.
    media = fnv1_32(event + '_wem_0')
    reachable = set(_collect_reachable_hirc(by_id, player))
    changed = False
    for index, (kind, ident, body) in enumerate(objects):
        if (kind != 2 or ident not in reachable or len(body) < 15 or body[4] != 0
                or struct.unpack_from('<I', body, 5)[0] != media):
            continue
        if body.endswith(curves):
            continue
        # The pinned donor has no per-sound RTPCs. Never replace a live list.
        if body[-2:] != b'\0\0':
            return raw
        objects[index] = (kind, ident, body[:-2] + curves)
        changed = True
    if not changed:
        return raw
    hirc = _build_hirc(objects)
    return build_bnk_chunks([(tag, hirc if tag == b'HIRC' else body) for tag, body in chunks])


def _czech_track_bank(raw: bytes) -> bytes:
    """Clone the light track event and fade its roughness loops at a standstill."""
    chunks = parse_bnk_chunks(raw)
    chunk_map = dict(chunks)
    if b'HIRC' not in chunk_map or chunk_map.get(b'BKHD', b'')[:4] != struct.pack('<I', 135):
        return raw
    objects = _parse_hirc(chunk_map[b'HIRC'])
    by_id = {ident: (kind, body) for kind, ident, body in objects}
    donor = fnv1_32(_LIGHT_TRACK_EVENT)
    if by_id.get(donor, (None,))[0] != 4 or fnv1_32(_CZECH_TRACK_EVENT) in by_id:
        return raw

    subgraph = _collect_reachable_hirc(by_id, donor)
    ids = _allocate_event_ids(by_id, subgraph, _CZECH_TRACK_EVENT)
    # v135 GameParameter, Additive Volume, linear interpolation, values in dB.
    # The pinned client reports residual track speed under 0.04 when stationary.
    points = [(-2., 0.), (-.12, -80.), (.12, -80.), (2., 0.)]
    curve = struct.pack('<IBBBIBH', fnv1_32('RTPC_ext_tracks_speed_lt'), 0, 2, 0,
                        fnv1_32('sol_czech_track_roughness_volume'), 0, len(points))
    curve += b''.join(struct.pack('<ffI', speed, db, 4) for speed, db in points)
    patched_media = set()
    clones = []
    for ident in subgraph:
        kind, body = by_id[ident]
        media = struct.unpack_from('<I', body, 5)[0] if kind == 2 and len(body) >= 13 else None
        body = _remap_ids_in_bytes(body, ids)
        if media in _LIGHT_TRACK_ROUGHNESS_MEDIA:
            if body[-2:] != b'\0\0':
                return raw
            body = body[:-2] + b'\x01\x00' + curve
            patched_media.add(media)
        clones.append((kind, ids[ident], body))
    if patched_media != _LIGHT_TRACK_ROUGHNESS_MEDIA:
        return raw
    hirc = _build_hirc(objects + clones)
    return build_bnk_chunks([(tag, hirc if tag == b'HIRC' else body) for tag, body in chunks])


def install_czech_track_audio(client_dir: Path, tags) -> bool:
    """Refresh existing imported tanks without reading the WoT depot."""
    from .. import dvpl
    from ..connection import atomic_write
    from .blitz_xml import _materialize_dir

    data = client_dir/'Data'
    params = data/'3d/Tanks/Parameters/european'
    if not params.resolve().is_relative_to(client_dir.resolve()):
        return False
    original_field = f'    chassisSoundPC: "{_LIGHT_TRACK_EVENT}"'.encode()
    updated_field = f'    chassisSoundPC: "{_CZECH_TRACK_EVENT}"'.encode()
    updates = {}
    for tag in tags:
        path = params/f'{tag}.yaml.dvpl'
        if path.is_file() and not path.is_symlink():
            contents = dvpl.read(path)
            if original_field in contents:
                updates[path] = contents.replace(original_field, updated_field)
    if not updates:
        return False

    bank = data/'WwiseSound/tracks.bnk.dvpl'
    info = bank.with_name('SoundbanksInfo.json.dvpl')
    if not bank.is_file() or not info.is_file():
        return False
    if not bank_has_event(bank, _CZECH_TRACK_EVENT):
        raw = dvpl.read(bank)
        patched = _czech_track_bank(raw)
        if patched == raw:
            return False
        _materialize_dir(bank.parent)
        atomic_write(bank, dvpl.encode(patched), replace_symlink=True)
    _materialize_dir(bank.parent)
    _register_events_in_soundbanks_info(info, [('tracks', _LIGHT_TRACK_EVENT, _CZECH_TRACK_EVENT)])
    for path, contents in updates.items():
        atomic_write(path, dvpl.encode(contents))
    return True


def install_wheeled_wwise_audio(client_dir: Path, packages_dir: Path, *, force: bool = False) -> bool:
    """Patch Blitz tracks.bnk.dvpl, engine.bnk.dvpl, and SoundbanksInfo.json.dvpl.

    Returns True if wheeled Wwise events are available in the client (either newly
    installed or already present), False if audioww-part*.pkg are absent.
    """
    from .. import dvpl
    from .pipeline import _materialize_dir

    ww_dir = client_dir / 'Data/WwiseSound'
    tracks_bnk = ww_dir / 'tracks.bnk.dvpl'
    engine_bnk = ww_dir / 'engine.bnk.dvpl'
    info_json = ww_dir / 'SoundbanksInfo.json.dvpl'
    if not tracks_bnk.exists() or not engine_bnk.exists():
        return False

    additions = [
        ('tracks', 'tanks/pc/treads/lt', 'tanks/pc/treads/wheeled'),
        ('tracks', 'tanks/npc/treads/lt', 'tanks/npc/treads/wheeled'),
        ('engine', 'tanks/pc/engine/de/lt', 'tanks/pc/engine/fr/wheeled'),
        ('engine', 'tanks/npc/engine/de/lt', 'tanks/npc/engine/fr/wheeled'),
    ]

    already = (
        not force
        and bank_has_event(tracks_bnk, 'tanks/pc/treads/wheeled')
        and bank_has_event(tracks_bnk, 'tanks/npc/treads/wheeled')
        and bank_has_event(engine_bnk, 'tanks/pc/engine/fr/wheeled')
        and bank_has_event(engine_bnk, 'tanks/npc/engine/fr/wheeled')
    )
    if already:
        _materialize_dir(ww_dir)
        _register_events_in_soundbanks_info(info_json, additions)
        return True

    pkgs = sorted(packages_dir.glob('audioww-part*.pkg'))
    if not pkgs:
        return False

    treads_pc = _select_vorbis66_wems(extract_wot_pc_event_wems(pkgs, 'wheels_suspension_pc', bank_hint='treads_pc'))
    treads_npc = _select_vorbis66_wems(extract_wot_pc_event_wems(pkgs, 'wheels_suspension_npc', bank_hint='treads_npc'))
    eng_pc = _select_vorbis66_wems(extract_wot_pc_event_wems(pkgs, 'eng_patria_pc', bank_hint='engines'))
    eng_npc = _select_vorbis66_wems(extract_wot_pc_event_wems(pkgs, 'eng_patria_npc', bank_hint='engines'))

    if not (treads_pc and treads_npc and eng_pc and eng_npc):
        return False

    _materialize_dir(ww_dir)

    def _atomic_write(path: Path, data: bytes) -> None:
        tmp = path.with_suffix(path.suffix + '.tmp')
        tmp.write_bytes(data)
        tmp.replace(path)

    tb = dvpl.read(tracks_bnk)
    tb = clone_event_with_wems(tb, 'tanks/pc/treads/lt', 'tanks/pc/treads/wheeled', treads_pc, volume_db=-7.0)
    tb = clone_event_with_wems(tb, 'tanks/npc/treads/lt', 'tanks/npc/treads/wheeled', treads_npc, volume_db=-7.0)
    _atomic_write(tracks_bnk, dvpl.encode(tb))

    eb = dvpl.read(engine_bnk)
    eb = clone_event_with_wems(eb, 'tanks/pc/engine/de/lt', 'tanks/pc/engine/fr/wheeled', eng_pc, volume_db=-7.0)
    eb = clone_event_with_wems(eb, 'tanks/npc/engine/de/lt', 'tanks/npc/engine/fr/wheeled', eng_npc, volume_db=-7.0)
    _atomic_write(engine_bnk, dvpl.encode(eb))
    _register_events_in_soundbanks_info(info_json, additions)
    return True


def _append_pitch_rtpc_to_sounds(bnk_bytes: bytes, event_name: str, rtpc_blob: bytes) -> bytes:
    """Attach a Wwise v135 RTPC entry to every Sound (type 2) reachable from event_name."""
    chunks = parse_bnk_chunks(bnk_bytes)
    hirc_raw = next((d for t, d in chunks if t == b'HIRC'), None)
    if hirc_raw is None:
        return bnk_bytes
    objs = _parse_hirc(hirc_raw)
    by_id = {oid: (ot, body) for ot, oid, body in objs}
    ev_id = fnv1_32(event_name)
    if ev_id not in by_id:
        return bnk_bytes
    reach = set(_collect_reachable_hirc(by_id, ev_id))
    new_objs: list[tuple[int, int, bytes]] = []
    for ot, oid, body in objs:
        if ot == 2 and oid in reach and len(body) >= 2 and body[-2:] == b'\x00\x00':
            body = body[:-2] + struct.pack('<H', 1) + rtpc_blob
        new_objs.append((ot, oid, body))
    new_hirc = _build_hirc(new_objs)
    return build_bnk_chunks([(t, new_hirc if t == b'HIRC' else d) for t, d in chunks])


# Exact WoT PC v135 Pitch RTPC curve from gun_reload.bnk RanSeqCntr 279970496:
# RTPC ID 0xde884346 (ext_gun_rld_dual_charge_progress), param_id=0x02 (Pitch),
# 6 points: (0, -300c) -> (20.1, -200c) -> (40, 0c) -> (60.1, +200c) -> (80, +300c) -> (100, +500c).
_WOT_PC_SALVO_PITCH_RTPC = bytes.fromhex(
    '464388de000201bd560a02000600'
    '00000000000096c304000000'
    '6cc3a041000048c304000000'
    '000020420000000004000000'
    'a03a70420000484304000000'
    '75ec9f420000964304000000'
    '0000c8420000fa4304000000'
)


def install_double_barrel_wwise_audio(client_dir: Path, packages_dir: Path, *, force: bool = False) -> bool:
    """Install WoT PC twin-barrel salvo charge sounds (gun_rld_dual_charge_start) into Blitz reload.bnk.

    Clones ``GUI_notifications_FX_gun_reloaded`` in ``Data/WwiseSound/reload.bnk.dvpl`` as:
      - ``salvo_charge_start`` (FNV1-32 ``0x2b189320``): 2.539s charge hum with authentic WoT PC
        Pitch RTPC ``0xde884346`` (-300c -> +500c as progress goes 0 -> 100%).
      - ``salvo_charge_click`` (FNV1-32 ``0x3e4c7356``): 0.821s mechanical breech lock click.
    """
    from .. import dvpl
    from .blitz_xml import _materialize_dir

    client_dir, packages_dir = Path(client_dir), Path(packages_dir)
    ww_dir = client_dir / 'Data/WwiseSound'
    reload_bnk = ww_dir / 'reload.bnk.dvpl'
    info_json = ww_dir / 'SoundbanksInfo.json.dvpl'
    if not reload_bnk.exists():
        return False

    additions = [
        ('reload', 'GUI_notifications_FX_gun_reloaded', 'salvo_charge_start'),
        ('reload', 'GUI_notifications_FX_gun_reloaded', 'salvo_charge_click'),
        ('reload', 'GUI_notifications_FX_gun_reloaded', 'salvo_charge_fx'),
        ('reload', 'GUI_notifications_FX_gun_reloaded', 'salvo_charge_cancel'),
    ]
    if not force and all(bank_has_event(reload_bnk, nm) for _, _, nm in additions):
        _materialize_dir(ww_dir)
        _register_events_in_soundbanks_info(info_json, additions)
        return True

    pkgs = sorted(packages_dir.glob('audioww-part*.pkg'))
    if not pkgs:
        return False

    charge_wems = _select_vorbis66_wems(extract_wot_pc_event_wems(pkgs, 'gun_rld_dual_charge_start'))
    fx_wems = _select_vorbis66_wems(extract_wot_pc_event_wems(pkgs, 'gun_rld_dual_charge_FX'))
    cancel_wems = _select_vorbis66_wems(extract_wot_pc_event_wems(pkgs, 'gun_rld_dual_charge_cancel'))
    if not (charge_wems and fx_wems and cancel_wems):
        return False
    charge_wems.sort(key=len)
    click_wem = charge_wems[0]   # 22 KB, 0.82s mechanical start click (02)
    hum_wem = charge_wems[-1]    # 80 KB, 2.54s rising charge hum (01)
    fx_only = [w for w in fx_wems if w != hum_wem and w != click_wem]
    fx_wem = max(fx_only or fx_wems, key=len)  # 25 KB, 1.00s pre-shot surge (05)
    # Exclude hum/fx WEMs pulled in via cancel's Stop actions to get the real 1.51s cancel WEM (07).
    used = {hum_wem, click_wem, *fx_wems}
    cancel_only = [w for w in cancel_wems if w not in used]
    cancel_wem = max(cancel_only or cancel_wems, key=len)

    _materialize_dir(ww_dir)
    rb = dvpl.read(reload_bnk)
    rb = clone_event_with_wems(
        rb, 'GUI_notifications_FX_gun_reloaded', 'salvo_charge_start', [hum_wem], volume_db=-2.0,
    )
    rb = _append_pitch_rtpc_to_sounds(rb, 'salvo_charge_start', _WOT_PC_SALVO_PITCH_RTPC)
    rb = clone_event_with_wems(
        rb, 'GUI_notifications_FX_gun_reloaded', 'salvo_charge_click', [click_wem], volume_db=-3.0,
    )
    rb = clone_event_with_wems(
        rb, 'GUI_notifications_FX_gun_reloaded', 'salvo_charge_fx', [fx_wem], volume_db=1.0,
    )
    rb = clone_event_with_wems(
        rb, 'GUI_notifications_FX_gun_reloaded', 'salvo_charge_cancel', [cancel_wem], volume_db=-3.0,
    )
    tmp = reload_bnk.with_suffix(reload_bnk.suffix + '.tmp')
    tmp.write_bytes(dvpl.encode(rb))
    tmp.replace(reload_bnk)
    _register_events_in_soundbanks_info(info_json, additions)
    return True


# The 72 ms mono transients from the 20–49 mm and 50–75 mm firing
# graphs in fast_guns. Avoid transplanting PC loops, actions and buses.
_FAST_GUN_MEDIA = {
    'light': (1059454417, 393845278, 382474643),
    'medium': (220526827, 837726150, 619937357),
}


def _fast_gun_wems(packages_dir):
    wanted = {media for group in _FAST_GUN_MEDIA.values() for media in group}
    media = {}
    for package in sorted(Path(packages_dir).glob('audioww*.pkg')):
        with zipfile.ZipFile(package) as archive:
            for name in ('audioww/fast_guns.pck', 'audioww/fast_guns.bnk'):
                if name not in archive.namelist():
                    continue
                raw = archive.read(name)
                if name.endswith('.pck'):
                    lookup = parse_akpk_sounds(raw)
                else:
                    chunks = dict(parse_bnk_chunks(raw))
                    lookup = {id_: (offset, size) for id_, offset, size in _parse_didx(chunks[b'DIDX'])}
                    raw = chunks[b'DATA']
                for id_ in (wanted - media.keys()) & lookup.keys():
                    offset, size = lookup[id_]
                    sample = raw[offset:offset + size]
                    if (len(sample) == size and size >= 36 and sample[:4] == b'RIFF'
                            and sample[8:16] == b'WAVEfmt '
                            and struct.unpack_from('<HHI', sample, 20) == (0x8311, 1, 48000)):
                        media[id_] = sample
    return {group: [media[id_] for id_ in ids if id_ in media]
            for group, ids in _FAST_GUN_MEDIA.items()}


def install_autocannon_wwise_audio(client_dir: Path, packages_dir: Path) -> bool:
    """Use local fast_guns media with Blitz weapon events and spatial routing."""
    from copy import deepcopy
    from xml.etree import ElementTree as ET
    from .. import dvpl
    from ..autocannon import HEAT_PER_ROUND, ROUND_INTERVAL
    from ..connection import atomic_write
    from .blitz_xml import _materialize_dir

    data = Path(client_dir)/'Data'
    base = data/'XML/item_defs/vehicles'
    guns_path = base/'european/components/guns.xml.dvpl'
    effects_path = base/'common/gun_effects.xml.dvpl'
    bank = data/'WwiseSound/weapon.bnk.dvpl'
    info_path = bank.with_name('SoundbanksInfo.json.dvpl')
    if not all(path.is_file() for path in (guns_path, effects_path, bank, info_path)):
        return False
    additions = [
        ('weapon', f'play_wpn_auto_{view}', f'play_sol_auto_{group}_{view}')
        for group in _FAST_GUN_MEDIA for view in ('1p', '3p')
    ]
    if not all(bank_has_event(bank, event) for _, _, event in additions):
        samples = _fast_gun_wems(packages_dir)
        if not all(samples.values()):
            return False
        raw = dvpl.read(bank)
        for group in _FAST_GUN_MEDIA:
            for view in ('1p', '3p'):
                raw = clone_event_with_wems(raw, f'play_wpn_auto_{view}', f'play_sol_auto_{group}_{view}',
                                            samples[group], plugin_id=0x20001, volume_db=-4.)
        _materialize_dir(bank.parent)
        atomic_write(bank, dvpl.encode(raw), replace_symlink=True)
    _materialize_dir(info_path.parent)
    _register_events_in_soundbanks_info(info_path, additions)

    effects = ET.fromstring(dvpl.read(effects_path))
    stock = effects.find('wpn_shot_auto')
    if stock is None:
        return False
    effects_changed = False
    for group in _FAST_GUN_MEDIA:
        name = f'wpn_shot_sol_auto_{group}'
        if effects.find(name) is not None:
            continue
        effect = deepcopy(stock)
        effect.tag = name
        effect.find('blitz/soundPC').text = f'play_sol_auto_{group}_1p'
        effect.find('blitz/soundNPC').text = f'play_sol_auto_{group}_3p'
        effects.append(effect)
        effects_changed = True
    if effects_changed:
        _materialize_dir(effects_path.parent)
        atomic_write(effects_path, dvpl.encode(ET.tostring(effects)), replace_symlink=True)

    guns = ET.fromstring(dvpl.read(guns_path))
    changed = False
    for tag in HEAT_PER_ROUND:
        gun = guns.find(f'shared/{tag}')
        if gun is None:
            continue
        group = 'light' if tag.startswith(('_30_mm', '_37_mm')) else 'medium'
        effect = gun.find('effects')
        target = f'wpn_shot_sol_auto_{group}'
        rate = gun.find('clip/rate')
        rounds_per_minute = str(round(60 / ROUND_INTERVAL))
        burst = gun.find('burst')
        if effect.text != target or rate.text != rounds_per_minute or burst is not None:
            effect.text = target
            rate.text = rounds_per_minute
            if burst is not None:
                gun.remove(burst)
            changed = True
    if changed:
        _materialize_dir(guns_path.parent)
        atomic_write(guns_path, dvpl.encode(ET.tostring(guns)), replace_symlink=True)
    return True
