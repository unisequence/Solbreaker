import struct
import unittest

from solbreaker.wot_pc.wwise_patcher import (
    A10_PLAYER_ENGINE,
    A10_PLAYER_GUN,
    KA50_PLAYER_ENGINE,
    _CZECH_TRACK_EVENT,
    _LIGHT_TRACK_EVENT,
    _build_hirc,
    _czech_track_bank,
    _parse_hirc,
    a10_engine_bank,
    a10_weapon_bank,
    build_bnk_chunks,
    clone_event_with_wems,
    fnv1_32,
    ka50_engine_bank,
    parse_bnk_chunks,
)


def _make_minimal_bank(event_name: str, sound_id: int = 1001, action_id: int = 2001, cntr_id: int = 3001) -> bytes:
    event_id = fnv1_32(event_name)
    # Sound (type 2): pluginId(4) + streamType(1) + sourceId(4) + mediaSize(4) + tail(8)
    sound_body = struct.pack('<IBIIII', 0x00040001, 1, 9999, 16, cntr_id, 0)
    # BlendContainer (type 9): references sound_id
    cntr_body = struct.pack('<II', 1, sound_id)
    # Action (type 3): actionType(2) + targetId(4) + pad(2)
    action_body = struct.pack('<HIH', 0x0403, cntr_id, 0)
    # Event (type 4): actionCount(1) + actionId(4)
    event_body = struct.pack('<BI', 1, action_id)

    hirc = bytearray(struct.pack('<I', 4))
    for otype, oid, body in [
        (2, sound_id, sound_body),
        (9, cntr_id, cntr_body),
        (3, action_id, action_body),
        (4, event_id, event_body),
    ]:
        hirc.append(otype)
        hirc += struct.pack('<II', 4 + len(body), oid)
        hirc += body

    bkhd = struct.pack('<IIIII', 135, 12345, 0, 0, 0)
    didx = struct.pack('<III', 9999, 0, 16)
    data = b'\xaa' * 16
    return build_bnk_chunks([
        (b'BKHD', bkhd),
        (b'DIDX', didx),
        (b'DATA', data),
        (b'HIRC', bytes(hirc)),
    ])


class WwisePatcherTest(unittest.TestCase):
    def test_fnv1_normalizes_slashes(self):
        self.assertEqual(fnv1_32('tanks/pc/engine/de/lt'), fnv1_32('tanks_pc_engine_de_lt'))
        self.assertEqual(fnv1_32('tanks/pc/engine/de/lt'), 0x83b3782c)

    def test_clone_event_with_wems_embeds_and_is_idempotent(self):
        bank = _make_minimal_bank('tanks/pc/treads/lt')
        fake_wem = b'RIFF' + struct.pack('<I', 80) + b'WAVEfmt ' + struct.pack('<IHHI', 66, 0xffff, 1, 44100) + b'\x00' * 60
        patched = clone_event_with_wems(bank, 'tanks/pc/treads/lt', 'tanks/pc/treads/wheeled', [fake_wem])

        chunks = dict(parse_bnk_chunks(patched))
        self.assertEqual(struct.unpack_from('<I', chunks[b'BKHD'], 0)[0], 135)
        # Original DIDX entry + 1 new embedded WEM
        self.assertEqual(len(chunks[b'DIDX']), 24)
        mid, moff, msz = struct.unpack_from('<III', chunks[b'DIDX'], 12)
        self.assertEqual(msz, len(fake_wem))
        self.assertEqual(chunks[b'DATA'][moff:moff + msz], fake_wem)
        # HIRC count doubled (4 original + 4 cloned)
        self.assertEqual(struct.unpack_from('<I', chunks[b'HIRC'], 0)[0], 8)
        # Idempotent on second call
        self.assertEqual(
            clone_event_with_wems(patched, 'tanks/pc/treads/lt', 'tanks/pc/treads/wheeled', [fake_wem]),
            patched,
        )

    def test_ka50_spool_only_modulates_player_media_and_is_idempotent(self):
        self._check_spool('ussr', KA50_PLAYER_ENGINE, 'sol_ka50', ka50_engine_bank, -1500.)

    def test_a10_spool_only_modulates_tf34_and_is_idempotent(self):
        self._check_spool('usa', A10_PLAYER_ENGINE, 'sol_a10', a10_engine_bank, -1300.)

    def test_a10_launch_gate_preserves_gun_media_and_all_other_events(self):
        donor = 'play_wpn_auto_1p'
        raw = _make_minimal_bank(donor)
        for event in ('play_wpn_a10_3p', 'guns/tow/a10_pc', 'guns/tow/a10_npc', A10_PLAYER_GUN):
            raw = clone_event_with_wems(raw, donor, event, [event.encode('ascii')])
        gated = a10_weapon_bank(raw)
        self.assertEqual(a10_weapon_bank(gated), gated)
        before, after = (dict(parse_bnk_chunks(b)) for b in (raw, gated))
        old, new = (_parse_hirc(chunks.pop(b'HIRC')) for chunks in (before, after))
        self.assertEqual(before, after)
        changed = [(a, b) for a, b in zip(old, new, strict=True) if a != b]
        self.assertEqual(len(changed), 1)
        (kind, ident, src), (new_kind, new_ident, dst) = changed[0]
        self.assertEqual((kind, ident), (new_kind, new_ident))
        self.assertEqual((kind, struct.unpack_from('<I', src, 5)[0]),
                         (2, fnv1_32('play_wpn_a10_1p_wem_0')))
        curve = struct.pack('<HIBBBIBH', 1, fnv1_32('sol_a10_launch'), 0, 2, 0,
                            fnv1_32('sol_a10_gun_fade'), 0, 3)
        # Default is full volume. The slowest measured 420 ms cannon tail
        # plus its delayed start fits the muted part of the linear release.
        curve += b''.join(struct.pack('<ffI', x, y, 4)
                          for x, y in ((0., 0.), (.1, -96.), (1., -96.)))
        self.assertEqual(dst, src[:-2] + curve)

    def _check_spool(self, nation, player, prefix, patch_engine, end_pitch):
        donor = 'tanks/pc/engine/' + nation + '_lt'
        source = _make_minimal_bank(donor)
        self.assertEqual(patch_engine(source), source)
        with_npc = clone_event_with_wems(source, donor, player.replace('/pc/', '/npc/'), [b'npc'])
        bank = clone_event_with_wems(with_npc, donor, player, [b'rotor'])
        patched = patch_engine(bank)
        self.assertEqual(patch_engine(patched), patched)
        before, after = (dict(parse_bnk_chunks(raw)) for raw in (bank, patched))
        old = _parse_hirc(before.pop(b'HIRC'))
        new = _parse_hirc(after.pop(b'HIRC'))
        self.assertEqual(before, after)
        changed = [(a, b) for a, b in zip(old, new, strict=True) if a != b]
        self.assertEqual(len(changed), 1)
        (_, _, body), (kind, _, output) = changed[0]
        self.assertEqual(kind, 2)
        self.assertEqual(struct.unpack_from('<I', body, 5)[0], fnv1_32(player + '_wem_0'))
        self.assertEqual(output[:len(body)-2], body[:-2])
        self.assertEqual(struct.unpack_from('<H', output, len(body)-2), (2,))
        offset = len(body)
        for prop, end in ((0, -96.), (2, end_pitch)):
            control, typ, mode, parameter, _, _, count = struct.unpack_from('<IBBBIBH', output, offset)
            self.assertEqual((control, typ, mode, parameter), (fnv1_32(prefix + '_spool_down'), 0, 2, prop))
            offset += struct.calcsize('<IBBBIBH')
            points = [struct.unpack_from('<ffI', output, offset + i*12) for i in range(count)]
            self.assertEqual(points[0], (0., 0., 4))
            self.assertEqual(points[-1], (1., end, 4))
            self.assertTrue(all(a[0] < b[0] and a[1] > b[1] for a, b in zip(points, points[1:])))
            offset += count * 12
        self.assertEqual(offset, len(output))

    def test_czech_track_event_only_gates_the_two_roughness_loops(self):
        source = dict(parse_bnk_chunks(_make_minimal_bank(_LIGHT_TRACK_EVENT)))
        objects = _parse_hirc(source[b'HIRC'])
        _, _, original_sound = objects[0]
        objects[1] = (9, 3001, struct.pack('<4I', 3, 1001, 1002, 1003))
        for sound_id, media in ((1002, 61091693), (1003, 574814248)):
            body = original_sound[:5] + struct.pack('<I', media) + original_sound[9:]
            objects.append((2, sound_id, body))
        source[b'HIRC'] = _build_hirc(objects)
        bank = build_bnk_chunks(list(source.items()))
        patched = _czech_track_bank(bank)
        output = dict(parse_bnk_chunks(patched))
        new_objects = _parse_hirc(output.pop(b'HIRC'))
        del source[b'HIRC']
        self.assertEqual(source, output)
        self.assertEqual(new_objects[:len(objects)], objects)
        clones = new_objects[len(objects):]
        self.assertIn(fnv1_32(_CZECH_TRACK_EVENT), [ident for kind, ident, _ in clones if kind == 4])
        sounds = {struct.unpack_from('<I', body, 5)[0]: body for kind, _, body in clones if kind == 2}
        self.assertEqual(len(sounds[9999]), len(original_sound))
        for media in (61091693, 574814248):
            curve = sounds[media][len(original_sound)-2:]
            self.assertEqual(struct.unpack_from('<HI', curve), (1, fnv1_32('RTPC_ext_tracks_speed_lt')))
            second_point = struct.calcsize('<HIBBBIBHffI')
            speed, volume, interpolation = struct.unpack_from('<ffI', curve, second_point)
            self.assertAlmostEqual(speed, -.12)
            self.assertEqual((volume, interpolation), (-80., 4))
        self.assertEqual(_czech_track_bank(patched), patched)


if __name__ == '__main__':
    unittest.main()
