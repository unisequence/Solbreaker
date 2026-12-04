import struct
from types import SimpleNamespace
import unittest

from solbreaker.sense_leakage import media

BANK, EVENT = 1001, 2002


def wire(payload):
    by_tag = []
    while payload:
        size = payload[2]
        prefix, tag, token, unused, count = struct.unpack_from('<5s4sIIB', payload, 3)
        assert prefix == b'\x04TFS1' and token == 23 and unused == 0
        by_tag.append((tag, struct.unpack_from(f'<{count}I', payload, 21)))
        payload = payload[3 + size:]
    return by_tag


class Arena:
    def __init__(self):
        self.simulation_time = 100.
        self.unique_id = 23
        self.finished_at = 0.
        self.time_stop = None
        self.vehicle = SimpleNamespace(entity_id=9, generation=2, alive=True, team=1, mad_cloaked=False,
                                       sense_spotted_by=None, mad_unspotted=False)
        self.vehicles = {9: self.vehicle}
        self.sense_equipment = SimpleNamespace(equipped=lambda vehicle: self.equipped)
        self.equipped = True
        self.player = SimpleNamespace(vehicle_id=9, team=1)
        self.events = []
        self.media = media.Media()

    def emit(self, kind, actor=0, **data):
        self.events.append(SimpleNamespace(kind=kind, actor=actor, data=data))

    def advance(self, ms):
        self.simulation_time = 100. + ms / 1000
        self.media.tick(self, self.simulation_time)

    def messages(self):
        parts = [media.event_message(self, self.player, event, event.actor) for event in self.events]
        self.events.clear()
        return wire(b''.join(parts))

    def snapshot(self):
        return wire(b''.join(self.media.snapshot(self, self.player, lambda arena, owner: owner + 700)))


class SenseMedia(unittest.TestCase):
    def setUp(self):
        self.arena = Arena()

    def test_asset_vectors_and_timed_audio(self):
        a = self.arena
        frames = tuple(media.Keyframe(i * 500, opacity=i / 4) for i in range(4))
        a.media.cue(a, owner=a.vehicle, visual=media.Visual(2, frames, media.Mount.TURRET),
                    sounds=(media.Sound(BANK, EVENT, at_ms=500, mount=media.Mount.MUZZLE,
                                        gain=.5, pitch=-1200),), duration_ms=2000)
        [(tag, visual)] = a.messages()
        self.assertEqual((tag, len(visual)), (b'VFXS', 51))
        self.assertEqual(visual[:7], (1, 2, 9, 2, 2000, 0, 4))
        self.assertEqual(visual[-11], 1500)
        a.advance(499)
        self.assertEqual(a.messages(), [])
        a.advance(507)
        [(tag, audio)] = a.messages()
        self.assertEqual((tag, audio[:4], audio[-4:-1]), (b'AUDS', (2, EVENT, 9, 3), (7, BANK, 1500)))
        self.assertEqual(struct.unpack('<ff', struct.pack('<II', *audio[8:10])), (.5, -1200))
        a.advance(1999)
        self.assertEqual(a.messages(), [])
        a.advance(2000)
        self.assertEqual(a.messages(), [(b'VFXS', (1,)), (b'AUDS', (2,))])

    def test_late_join_reconstructs_loops_and_visual_elapsed_time(self):
        a = self.arena
        a.media.cue(a, owner=a.vehicle, visual=media.Visual(4, mount=media.Mount.ITEM), duration_ms=5000,
                    sounds=(media.Sound(BANK, EVENT), media.Sound(BANK, EVENT + 1, at_ms=100,
                            mount=media.Mount.HULL, loop=True, spatial=False, music=True)))
        a.advance(850)
        [(tag, visual), (tag2, sound)] = a.snapshot()
        self.assertEqual((tag, visual[2:6]), (b'VFXS', (709, 4, 5000, 850)))
        self.assertEqual((tag2, sound[:4], sound[7], sound[-4:-1]),
                         (b'AUDS', (3, EVENT + 1, 709, 1), 7, (750, BANK, 4900)))
        a.equipped = False
        a.messages()
        a.advance(851)
        self.assertEqual(a.messages(), [(b'VFXS', (1,)), (b'AUDS', (2,)), (b'AUDS', (3,))])
        self.assertFalse(a.snapshot())

    def test_death_generation_replacement_timestop_and_arena_end(self):
        a = self.arena
        for detach in (lambda: setattr(a.vehicle, 'alive', False),
                       lambda: setattr(a.vehicle, 'generation', 3),
                       lambda: setattr(a, 'time_stop', SimpleNamespace(entity=9))):
            a.media.cue(a, owner=a.vehicle, visual=media.Visual(2))
            self.assertEqual(len(a.messages()), 1)
            detach()
            a.advance(50)
            self.assertEqual(len(a.messages()), 1)
            self.assertFalse(a.snapshot())
            a.vehicle.alive = True
            a.time_stop = None
        a.media.cue(a, visual=media.Visual(2))
        a.messages()
        a.media.clear(a)
        self.assertEqual(a.messages(), [(b'VFXS', (0,)), (b'AUDS', (0,))])
        self.assertFalse(a.snapshot())

    def test_live_gain_pitch_and_position_reuse_the_source(self):
        a = self.arena
        handle = a.media.cue(a, duration_ms=2000, sounds=(
            media.Sound(BANK, EVENT + 1, at_ms=1000),
            media.Sound(BANK, EVENT, loop=True)))
        [(_, before)] = a.messages()
        a.advance(300)
        self.assertTrue(a.media.set_sound(a, handle, 1, gain=.25, pitch=200, position=(2., 4., 8.)))
        [(_, after)] = a.messages()
        self.assertEqual(before[:4], after[:4])
        self.assertEqual(after[10], 300)
        self.assertEqual(struct.unpack('<3f', struct.pack('<3I', *after[4:7])), (2., 4., 8.))
        self.assertTrue(a.media.set_sound(a, handle, 0, gain=.4))
        self.assertFalse(a.messages())
        a.advance(1000)
        [(_, later)] = a.messages()
        self.assertEqual(later[0], handle + 1)
        self.assertAlmostEqual(struct.unpack('<f', struct.pack('<I', later[8]))[0], .4)

    def test_shared_encoding_keeps_each_viewers_cloak_boundary(self):
        a = self.arena
        a.vehicle.mad_cloaked = True
        a.media.cue(a, owner=a.vehicle, visual=media.Visual(2, mount=media.Mount.HULL))
        event, = a.events
        enemy = SimpleNamespace(vehicle_id=10, team=2)
        publication = {}
        self.assertEqual(media.event_message(
            a, enemy, event, event.actor, public_parts=publication), b'')
        expected = media.event_message(a, a.player, event, event.actor)
        self.assertTrue(expected)
        self.assertEqual(media.event_message(
            a, a.player, event, event.actor, public_parts=publication), expected)
        self.assertEqual(media.event_message(
            a, enemy, event, event.actor, public_parts=publication), b'')
        self.assertEqual(publication, {id(event): expected})

    def test_validation(self):
        a = self.arena
        with self.assertRaises(ValueError):
            media.Keyframe(opacity=float('nan'))
        with self.assertRaises(ValueError):
            media.Sound(BANK, EVENT, pitch=2401)
        with self.assertRaises(ValueError):
            media.Visual(1, (media.Keyframe(100),))
        with self.assertRaises(ValueError):
            a.media.cue(a, visual=media.Visual(1, mount=media.Mount.HULL))
        with self.assertRaises(ValueError):
            a.media.cue(a, sounds=(media.Sound(BANK, EVENT, at_ms=100),), duration_ms=100)
        self.assertFalse(a.events)
