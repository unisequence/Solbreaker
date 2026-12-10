import struct
import unittest

from solbreaker.wot_pc.wwise_patcher import (
    build_bnk_chunks,
    clone_event_with_wems,
    fnv1_32,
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


if __name__ == '__main__':
    unittest.main()
