import shutil
import struct
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from solbreaker.sense_leakage import custom_audio as media


class CustomAudioTest(unittest.TestCase):
    def test_demo_bank_indexes_media_and_events(self):
        bank = media.demo_bank()
        self.assertEqual(media.read_bank(bank.data), bank)
        self.assertEqual(bank.events, (media.DEMO_CHIME, media.DEMO_LOOP, media.DEMO_CHIME_FLAT))
        self.assertEqual(bank.data[:4], b"BKHD")
        self.assertEqual(struct.unpack_from("<I", bank.data, 8)[0], 135)
        self.assertEqual([media.wem_duration(wem) for _, wem in bank.media], [.28, .4, .28])
        chunks = dict(media._chunks(bank.data))
        for _, offset, _ in struct.iter_unpack("<III", chunks[b"DIDX"]):
            self.assertEqual(offset % 16, 0)
        self.assertEqual(bank.data.index(chunks[b"DATA"]) % 16, 0)
        self.assertEqual(media.demo_bank().data, bank.data)

    def test_names_and_reject_bad_media_and_bank_objects(self):
        self.assertEqual(media.wwise_id("SFX"), media.SFX_LANGUAGE)
        good = media.AudioClip(123, media.pcm_wem(b"\0\0" * 24))
        self.assertEqual(media.read_bank(media.build_bank(777, [good]).data).events, (123,))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            media.build_bank(777, [good, good])
        with self.assertRaisesRegex(ValueError, "PCM"):
            media.pcm_wem(b"\0")
        with self.assertRaisesRegex(ValueError, "Wwise media"):
            media.wem_duration(good.wem[:-1])
        bank = bytearray(media.demo_bank().data)
        bank[8] = 132
        with self.assertRaisesRegex(ValueError, "135"):
            media.read_bank(bytes(bank))
        bank[8] = 135
        with self.assertRaisesRegex(ValueError, "Truncated"):
            media.read_bank(bytes(bank[:-1]))

    def test_install_writes_only_private_destination(self):
        with tempfile.TemporaryDirectory() as temporary:
            lab = Path(temporary)
            (lab / "client" / "Data").mkdir(parents=True)
            bank = media.demo_bank()
            with patch.object(media, "ensure_lab", return_value=(lab, {})):
                path, = media.install_banks(lab, [bank])
                self.assertEqual(path.parent.name, media.DIRECTORY)
                self.assertEqual(path.read_bytes(), bank.data)
                self.assertEqual(media.install_banks(lab, [bank]), (path,))
                outside = lab / "other.bnk"
                outside.write_bytes(b"untouched")
                path.unlink()
                path.hardlink_to(outside)
                with self.assertRaisesRegex(ValueError, "aliased"):
                    media.install_banks(lab, [bank])
                self.assertEqual(outside.read_bytes(), b"untouched")

    def test_existing_vorbis_wem_uses_vorbis_source_type(self):
        # Structural fixture for a v135 WEM header. Decoding the packets belongs
        # to Wwise, so no codec payload or base-game sample is needed here.
        fmt = bytearray(0x42)
        struct.pack_into("<HHI", fmt, 0, 0xFFFF, 1, 48000)
        struct.pack_into("<I", fmt, 0x18, 24000)
        wav = b"WAVE" + media._chunk(b"fmt ", fmt) + media._chunk(b"data", b"xx")
        clip = media.AudioClip(500, media._chunk(b"RIFF", wav))
        bank = media.build_bank(777, [clip])
        self.assertEqual(media.wem_duration(clip.wem), .5)
        hirc = dict(media._chunks(bank.data))[b"HIRC"]
        first_size, = struct.unpack_from("<I", hirc, 5)
        sound_offset = 4 + 5 + first_size
        self.assertEqual(hirc[sound_offset], 2)
        self.assertEqual(struct.unpack_from("<I", hirc, sound_offset + 9)[0], media.VORBIS_CODEC)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg unavailable")
    def test_import_of_original_wav_mp3_and_ogg(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            wav = directory / "sound.wav"
            with wave.open(str(wav), "wb") as stream:
                stream.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
                stream.writeframes(bytes(48000 * 2 // 5))
            for extension in ("wav", "mp3", "ogg"):
                with self.subTest(extension=extension):
                    path = directory / f"sound.{extension}"
                    if path != wav:
                        subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), str(path)], check=True)
                    duration = media.wem_duration(media.import_audio(path))
                    self.assertAlmostEqual(duration, .2, delta=.01)
