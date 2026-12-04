"""Generate and install original media banks for the pinned Wwise client."""
from dataclasses import dataclass
import math
from pathlib import Path
import stat
import struct
import subprocess
import tempfile

from ..connection import atomic_write, ensure_lab
from ..platform_io import private_lock


DIRECTORY = "SolbreakerSenseAudio"
BANK_VERSION = 135
PROJECT_ID = 7600
SFX_LANGUAGE = 393239870
MASTER_BUS = 3803692087
RATE = 48000
MAX_SECONDS = 600
MAX_BANK_SIZE = 32 * 1024 * 1024
PCM_CODEC = 0x00010001
VORBIS_CODEC = 0x00040001

DEMO_BANK = 0x53424B01
DEMO_CHIME = 0x53424501
DEMO_LOOP = 0x53424502
DEMO_CHIME_FLAT = 0x53424503
GAIN_RTPC = 0x53425201
PITCH_RTPC = 0x53425202


@dataclass(frozen=True)
class AudioClip:
    event: int
    wem: bytes
    loop: bool = False
    spatial: bool = True


@dataclass(frozen=True)
class AudioBank:
    id: int
    data: bytes
    media: tuple[tuple[int, bytes], ...]
    events: tuple[int, ...]


def wwise_id(name: str) -> int:
    """Return Wwise's case-insensitive short ID for an ASCII object name."""
    value = 2166136261
    for byte in name.lower().encode("ascii"):
        value = ((value * 16777619) ^ byte) & 0xFFFFFFFF
    return value


def _chunk(tag, payload, *, align=False):
    pad = b"\0" if align and len(payload) % 2 else b""
    return struct.pack("<4sI", tag, len(payload)) + payload + pad


def _chunks(data, *, align=False):
    offset = 0
    while offset < len(data):
        if len(data) - offset < 8:
            raise ValueError("Truncated chunk header")
        tag, size = struct.unpack_from("<4sI", data, offset)
        end = offset + 8 + size
        if end > len(data):
            raise ValueError("Truncated chunk payload")
        yield tag, data[offset + 8 : end]
        offset = end + (size % 2 if align else 0)
    if offset != len(data):
        raise ValueError("Missing chunk alignment padding")


def pcm_wem(pcm: bytes, *, channels: int = 1) -> bytes:
    """Wrap interleaved little-endian 48 kHz signed 16-bit PCM as Wwise media."""
    if channels not in (1, 2):
        raise ValueError("Expected mono or stereo PCM")
    block_size = channels * 2
    if not pcm or len(pcm) % block_size or len(pcm) > _pcm_limit(channels):
        raise ValueError("PCM must have complete frames and fit in one Wwise bank")
    mask = 4 if channels == 1 else 3
    channel_config = channels | (1 << 8) | (mask << 12)
    header = struct.pack("<HHIIHHHHI", 0xFFFE, channels, RATE, RATE * block_size,
                         block_size, 16, 6, 0, channel_config)
    content = b"WAVE" + _chunk(b"fmt ", header) + _chunk(b"data", pcm)
    return _chunk(b"RIFF", content)


def _wem_info(wem):
    if (len(wem) < 12 or wem[:4] != b"RIFF" or wem[8:12] != b"WAVE"
            or struct.unpack_from("<I", wem, 4)[0] != len(wem) - 8):
        raise ValueError("Expected RIFF/WAVE Wwise media")
    parts = dict(_chunks(wem[12:], align=True))
    fmt, pcm = parts.get(b"fmt ", b""), parts.get(b"data", b"")
    if len(fmt) < 16:
        raise ValueError("Missing WEM format")
    codec, channels, rate, byte_rate, block_size, bits = struct.unpack_from("<HHIIHH", fmt)
    if codec == 0xFFFF:
        # Wwise Vorbis stores the decoded length after its channel configuration.
        if len(fmt) != 0x42 or not 1 <= channels <= 2 or not 8000 <= rate <= 192000 or not pcm:
            raise ValueError("Expected complete mono/stereo Wwise Vorbis WEM")
        samples, = struct.unpack_from("<I", fmt, 0x18)
        if not 0 < samples <= MAX_SECONDS * rate:
            raise ValueError(f"Vorbis clip must be at most {MAX_SECONDS} seconds")
        return VORBIS_CODEC, samples / rate
    if (codec not in (1, 0xFFFE) or channels not in (1, 2) or rate != RATE or bits != 16
            or block_size != 2 * channels or byte_rate != rate * block_size
            or not pcm or len(pcm) % block_size or len(pcm) > _pcm_limit(channels)):
        raise ValueError("Expected 48 kHz signed 16-bit PCM WEM that fits in one bank")
    return PCM_CODEC, len(pcm) / byte_rate


def wem_duration(wem: bytes) -> float:
    """Validate a compatible Wwise WEM and return its duration in seconds."""
    return _wem_info(wem)[1]


def _pcm_limit(channels):
    block_size = channels * 2
    available_frames = (MAX_BANK_SIZE - 52) // block_size
    return min(MAX_SECONDS * RATE, available_frames) * block_size


def import_audio(path, *, channels=1, ffmpeg="ffmpeg") -> bytes:
    """Decode a WAV, MP3 or OGG and return a WEM, using ffmpeg for resampling."""
    path = Path(path).resolve(strict=True)
    if path.suffix.lower() not in (".wav", ".mp3", ".ogg") or not path.is_file():
        raise ValueError("Expected a WAV, MP3 or OGG file")
    if channels not in (1, 2):
        raise ValueError("Expected mono or stereo PCM")
    # Cap decoder output at the first sample beyond the limit. Reject oversize
    # clips explicitly instead of silently turning them into shorter loops.
    limit = _pcm_limit(channels)
    length = f"{(limit // (channels * 2) + 1) / RATE:.9f}"
    with tempfile.TemporaryFile() as output:
        try:
            subprocess.run(
                [ffmpeg, "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0",
                 "-ac", str(channels), "-ar", str(RATE), "-t", length,
                 "-f", "s16le", "-"], stdout=output, stderr=subprocess.PIPE,
                timeout=60, check=True,
            )
        except subprocess.CalledProcessError as error:
            reason = error.stderr.decode(errors="replace").strip()
            raise ValueError(f"Unable to decode audio: {reason}") from error
        output.seek(0)
        return pcm_wem(output.read(limit + channels * 2), channels=channels)


def _hirc(kind, object_id, payload):
    return struct.pack("<BII", kind, len(payload) + 4, object_id) + payload


def _curve(points):
    return b"".join(struct.pack("<ffI", x, y, 4) for x, y in points)


def _rtpc(rtpc, parameter, curve_id, bounds):
    return struct.pack("<IBBBIBH", rtpc, 0, 2, parameter, curve_id, 0, 2) + _curve(
        tuple((point, point) for point in bounds)
    )


def _attenuation(ident):
    # Dry, game sends, and user sends share one volume curve. Format 135 uses
    # scaling mode 2 with signed linear offsets: -1 is silence and 0 is unity.
    points = ((0, 0), (12, 10 ** (-3 / 20) - 1), (85, -1))
    return _hirc(14, ident, b"\0\0\0\0" + b"\xff" * 4 + b"\x01"
                 + struct.pack("<BH", 2, len(points)) + _curve(points)
                 + b"\0\0")


def _sound(sound, media, codec, size, attenuation, clip):
    source = struct.pack("<IBIIB", codec, 0, media, size, 0)
    # Override bus, direct parent (0), no effects or MIDI overrides.
    routing = struct.pack("<BBBIIB", 0, 0, 0, MASTER_BUS, 0, 0)
    props = {}
    if clip.loop:
        props[0x3A] = 0
    if clip.spatial:
        props[0x46] = attenuation
    properties = bytes((len(props), *props)) + b"".join(
        struct.pack("<I", value) for value in props.values()
    )
    positioning = b"\x03\x09" if clip.spatial else b"\x01"
    # No randomized props, sends, limiting, or state group overrides.
    defaults = b"\0" * (5 + 6 + 2)
    rtpc = b"\x02\0" + _rtpc(GAIN_RTPC, 0, 1, (-96., 12.)) + _rtpc(
        PITCH_RTPC, 2, 2, (-2400., 2400.)
    )
    return _hirc(2, sound, source + routing + properties + b"\0"
                 + positioning + defaults + rtpc)


def build_bank(bank_id: int, clips) -> AudioBank:
    """Build a Windows Wwise BKHD 135 bank and accompanying original WEMs."""
    clips = tuple(clips)
    if type(bank_id) is not int or not 0 < bank_id <= 0xFFFFFFFF or not 1 <= len(clips) <= 1024:
        raise ValueError("Expected a nonzero bank ID and 1–1024 events")
    if sum(len(clip.wem) for clip in clips) > MAX_BANK_SIZE:
        raise ValueError("Bank media exceeds the configured size limit")
    attenuation = wwise_id(f"solbreaker_{bank_id}_attenuation")
    if not attenuation or attenuation == bank_id:
        raise ValueError("Bank ID conflicts with derived attenuation ID")
    ids = {bank_id, attenuation}
    objects = [_attenuation(attenuation)]
    didx = bytearray()
    data = bytearray()
    media_files = []
    for clip in clips:
        codec, _ = _wem_info(clip.wem)
        event = clip.event
        media, sound, action = (
            wwise_id(f"solbreaker_{bank_id}_{event}_{kind}")
            for kind in ("media", "sound", "action")
        )
        for ident in (event, media, sound, action):
            if type(ident) is not int or not 0 < ident <= 0xFFFFFFFF or ident in ids:
                raise ValueError(f"Duplicate or invalid Wwise object ID: {ident}")
            ids.add(ident)
        data.extend(b"\0" * (-len(data) % 16))
        didx.extend(struct.pack("<III", media, len(data), len(clip.wem)))
        data.extend(clip.wem)
        media_files.append((media, clip.wem))
        objects.extend((
            _sound(sound, media, codec, len(clip.wem), attenuation, clip),
            _hirc(3, action, struct.pack("<HIBBBBI", 0x0403, sound, 0, 0, 0, 4, bank_id)),
            _hirc(4, event, struct.pack("<BI", 1, action)),
        ))
    header = struct.pack("<6I", BANK_VERSION, bank_id, SFX_LANGUAGE, 16, PROJECT_ID, 0)
    # DATA payload and each WEM begin on a 16-byte boundary relative to the bank.
    header += b"\0" * (-(len(header) + 24 + len(didx)) % 16)
    bank = (
        _chunk(b"BKHD", header) + _chunk(b"DIDX", didx) + _chunk(b"DATA", data)
        + _chunk(b"HIRC", struct.pack("<I", len(objects)) + b"".join(objects))
    )
    if len(bank) > MAX_BANK_SIZE:
        raise ValueError("Bank exceeds the configured size limit")
    return AudioBank(bank_id, bank, tuple(media_files), tuple(clip.event for clip in clips))


def read_bank(data: bytes) -> AudioBank:
    """Validate the envelope of an authored v135 bank and enumerate its events/media."""
    if not data.startswith(b"BKHD") or len(data) > MAX_BANK_SIZE:
        raise ValueError("Expected a Wwise BKHD bank of at most 32 MiB")
    parts = {}
    for tag, payload in _chunks(data):
        if tag in parts:
            raise ValueError(f"Duplicate Wwise bank chunk: {tag!r}")
        parts[tag] = payload
    header = parts[b"BKHD"]
    if len(header) < 20:
        raise ValueError("Truncated Wwise bank header")
    version, bank = struct.unpack_from("<II", header)
    if version != BANK_VERSION or not bank:
        raise ValueError(f"Expected Windows Wwise bank format {BANK_VERSION}")
    index, content = parts.get(b"DIDX", b""), parts.get(b"DATA", b"")
    if len(index) % 12:
        raise ValueError("Invalid Wwise media index")
    media = []
    seen = set()
    for ident, offset, size in struct.iter_unpack("<III", index):
        if not ident or ident in seen or not size or offset + size > len(content):
            raise ValueError("Invalid Wwise media entry")
        seen.add(ident)
        media.append((ident, content[offset : offset + size]))
    hierarchy = parts.get(b"HIRC", b"")
    if len(hierarchy) < 4:
        raise ValueError("Wwise bank contains no object hierarchy")
    count, = struct.unpack_from("<I", hierarchy)
    events = []
    offset = 4
    for _ in range(count):
        if len(hierarchy) - offset < 9:
            raise ValueError("Truncated Wwise object header")
        kind, size, ident = struct.unpack_from("<BII", hierarchy, offset)
        offset += 5 + size
        if size < 4 or offset > len(hierarchy):
            raise ValueError("Invalid Wwise object size")
        if kind == 4 and ident:
            events.append(ident)
    if offset != len(hierarchy) or len(events) != len(set(events)) or not events:
        raise ValueError("Missing or invalid Wwise events")
    return AudioBank(bank, data, tuple(media), tuple(events))


def install_banks(lab, banks) -> tuple[Path, ...]:
    """Stage generated or authored self-contained banks in a prepared private client."""
    validated = tuple(read_bank(bank.data if isinstance(bank, AudioBank) else bank)
                      for bank in banks)
    if len({bank.id for bank in validated}) != len(validated):
        raise ValueError("Duplicate bank ID")
    lab, _ = ensure_lab(lab)
    directory = lab / "client" / "Data" / DIRECTORY
    with private_lock(lab / "private", "proving-ground.lock"):
        directory.mkdir(exist_ok=True)
        if directory.resolve(strict=True) != directory:
            raise ValueError("Custom sound banks require a private directory")
        paths = tuple(directory / f"{bank.id}.bnk" for bank in validated)
        for path in paths:
            if path.exists() or path.is_symlink():
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError(f"Refusing to overwrite an aliased sound bank: {path}")
        for path, bank in zip(paths, validated):
            if not path.is_file() or path.read_bytes() != bank.data:
                atomic_write(path, bank.data)
    return paths


def _tone(frequency, duration, *, fade, end_frequency=None):
    frames = round(RATE * duration)
    signal = bytearray(frames * 2)
    slope = (end_frequency - frequency) / duration if end_frequency is not None else 0
    for index in range(frames):
        t = index / RATE
        amplitude = min(1., t / .01, (duration - t) / .04) if fade else 1.
        phase = math.tau * (frequency + .5 * slope * t) * t
        sample = round(4900 * amplitude * math.sin(phase))
        struct.pack_into("<h", signal, index * 2, sample)
    return bytes(signal)


def demo_bank() -> AudioBank:
    """Deterministic spatial and 2D signals for the opt-in lab demo."""
    chirp = pcm_wem(_tone(1171, .28, fade=True, end_frequency=2189))
    return build_bank(DEMO_BANK, (
        AudioClip(DEMO_CHIME, chirp),
        AudioClip(DEMO_LOOP, pcm_wem(_tone(330, .4, fade=False)), loop=True),
        AudioClip(DEMO_CHIME_FLAT, chirp, spatial=False),
    ))
