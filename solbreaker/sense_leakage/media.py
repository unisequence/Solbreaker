"""Arena-owned effects. Clients render the server's timeline in native DAVA and Wwise."""
from dataclasses import dataclass, replace
from enum import IntEnum
import math
import struct

from .. import mad_games
from ..mercury import variable8
from ..sandbox import token

MAX_MS = 600_000
MAX_CUES = 128
MAX_SOURCES = 128
MAX_SOUNDS_PER_CUE = 8


class Mount(IntEnum):
    WORLD = 0
    HULL = 1
    TURRET = 2
    MUZZLE = 3
    ITEM = 4


def _scalar(value, lo, hi):
    return type(value) in (float, int) and math.isfinite(value) and lo <= value <= hi


def _vector(value, lo, hi):
    return type(value) is tuple and len(value) == 3 and all(_scalar(x, lo, hi) for x in value)


def _uint(value, lo, hi):
    return type(value) is int and lo <= value <= hi


@dataclass(frozen=True)
class Keyframe:
    at_ms: int = 0
    position: tuple = (0., 0., 0.)
    rotation: tuple = (0., 0., 0.)  # radians, BigWorld axes
    scale: tuple = (1., 1., 1.)
    opacity: float = 1.

    def __post_init__(self):
        if not (_uint(self.at_ms, 0, MAX_MS)
                and _vector(self.position, -10_000, 10_000)
                and _vector(self.rotation, -100, 100)
                and _vector(self.scale, .01, 100)
                and _scalar(self.opacity, 0, 1)):
            raise ValueError('Invalid Sense visual keyframe')

    def pack(self):
        return struct.pack('<I10f', self.at_ms, *self.position, *self.rotation, *self.scale, self.opacity)


@dataclass(frozen=True)
class Visual:
    model: int
    frames: tuple[Keyframe, ...] = (Keyframe(),)
    mount: Mount = Mount.WORLD

    def __post_init__(self):
        if not (_uint(self.model, 1, 65535) and isinstance(self.mount, Mount)
                and type(self.frames) is tuple and 1 <= len(self.frames) <= 4
                and all(isinstance(frame, Keyframe) for frame in self.frames)
                and self.frames[0].at_ms == 0
                and all(a.at_ms < b.at_ms for a, b in zip(self.frames, self.frames[1:]))):
            raise ValueError('Invalid Sense visual timeline')


@dataclass(frozen=True)
class Sound:
    bank: int
    event: int
    at_ms: int = 0
    lifetime_ms: int = 0  # 0 uses cue end, or an explicit clip duration for a one-shot
    mount: Mount = Mount.WORLD
    position: tuple = (0., 0., 0.)
    gain: float = 1.
    pitch: float = 0.  # cents
    music: bool = False
    spatial: bool = True
    loop: bool = False
    clip_duration_ms: int = 0  # unpitched loop period, for restoring late-join phase
    owner_only: bool = False
    exclude_owner: bool = False

    def __post_init__(self):
        if not (_uint(self.bank, 1, 0xffffffff) and _uint(self.event, 1, 0xffffffff)
                and _uint(self.at_ms, 0, MAX_MS) and _uint(self.lifetime_ms, 0, MAX_MS)
                and _uint(self.clip_duration_ms, 0, MAX_MS)
                and isinstance(self.mount, Mount) and _vector(self.position, -10_000, 10_000)
                and _scalar(self.gain, 0, 4) and _scalar(self.pitch, -2400, 2400)
                and all(type(flag) is bool for flag in (self.music, self.spatial, self.loop,
                                                        self.owner_only, self.exclude_owner))):
            raise ValueError('Invalid Sense audio marker')


@dataclass
class _Cue:
    ident: int
    owner: int
    generation: int
    started: float
    duration_ms: int
    visual: Visual | None
    sounds: tuple[tuple[int, Sound], ...]
    item: bool
    next_sound: int = 0


def _packet(arena, tag, body):
    return b'\x13' + variable8(96, b'\x04TFS1' + tag
                              + struct.pack('<IIB', token(arena), 0, len(body) // 4) + body)


def clear_messages(arena):
    """Client-side resynchronization without changing the authoritative arena."""
    clear = struct.pack('<I', 0)
    return _packet(arena, b'VFXS', clear) + _packet(arena, b'AUDS', clear)


def _elapsed(cue, now):
    return max(0, round((now - cue.started) * 1000))


def _visual(arena, cue, now, entity):
    visual = cue.visual
    elapsed = _elapsed(cue, now)
    if cue.duration_ms and elapsed >= cue.duration_ms:
        return b''
    return _packet(arena, b'VFXS', struct.pack('<7I', cue.ident, visual.model,
        entity if visual.mount is not Mount.WORLD else 0, visual.mount, cue.duration_ms,
        min(MAX_MS, elapsed), len(visual.frames)) + b''.join(frame.pack() for frame in visual.frames))


def _lifetime(cue, sound):
    lifetime = sound.lifetime_ms
    if not sound.loop and sound.clip_duration_ms:
        # A lower pitch lengthens one-shot playback. Leave a frame of tail room.
        clip_lifetime = min(MAX_MS, math.ceil(sound.clip_duration_ms * 2 ** (-sound.pitch / 1200)) + 50)
        lifetime = min(lifetime, clip_lifetime) if lifetime else clip_lifetime
    if cue.duration_ms:
        until_end = cue.duration_ms - sound.at_ms
        lifetime = min(lifetime, until_end) if lifetime else until_end
    return lifetime


def _audio(arena, cue, ident, sound, now, entity):
    elapsed = max(0, _elapsed(cue, now) - sound.at_ms)
    lifetime = _lifetime(cue, sound)
    if lifetime and elapsed >= lifetime:
        return b''
    flags = int(sound.music) | (not sound.spatial) << 1 | sound.loop << 2
    return _packet(arena, b'AUDS', struct.pack('<4I3fI2f4I', ident, sound.event,
        entity if sound.mount is not Mount.WORLD else 0, sound.mount, *sound.position,
        flags, sound.gain, sound.pitch, min(MAX_MS, elapsed), sound.bank, lifetime, sound.clip_duration_ms))


class Media:
    """One instance per arena. Cues are evaluated on the canonical simulation clock."""

    def __init__(self):
        self._serial = 0
        self._cues = {}

    def _allocate(self):
        self._serial += 1
        if self._serial > 0xffffffff:
            raise OverflowError('Sense media IDs exhausted')
        return self._serial

    def cue(self, arena, *, owner=None, visual=None, sounds=(), duration_ms=0, item=False, now=None):
        """Start a cue and return its handle. Owned cues end with the owner's current life."""
        if not (_uint(duration_ms, 0, MAX_MS) and type(item) is bool
                and (visual is None or isinstance(visual, Visual))
                and type(sounds) is tuple and len(sounds) <= MAX_SOUNDS_PER_CUE
                and all(isinstance(sound, Sound) for sound in sounds) and (visual or sounds)):
            raise ValueError('Invalid Sense media cue')
        mounts = tuple(sound.mount for sound in sounds) + ((visual.mount,) if visual else ())
        if owner is None and (item or any(mount is not Mount.WORLD for mount in mounts)):
            raise ValueError('Tank-mounted media requires an owner')
        if visual and duration_ms and visual.frames[-1].at_ms > duration_ms:
            raise ValueError('Sense visual keyframe exceeds duration')
        if not duration_ms and any(not sound.lifetime_ms and (sound.loop or not sound.clip_duration_ms)
                                   for sound in sounds):
            raise ValueError('Unbounded Sense audio needs an explicit lifetime')
        if duration_ms and any(sound.at_ms >= duration_ms for sound in sounds):
            raise ValueError('Sense audio marker exceeds duration')
        if (arena.finished_at or len(self._cues) >= MAX_CUES
                or sounds and sum(len(row.sounds) for row in self._cues.values()) + len(sounds) > MAX_SOURCES
                or owner is not None and (not owner.alive
                or arena.vehicles.get(owner.entity_id) is not owner
                or owner.entity_id == getattr(getattr(arena, 'time_stop', None), 'entity', None))):
            return None
        item = item or Mount.ITEM in mounts
        if item and not (arena.sense_equipment and arena.sense_equipment.equipped(owner)):
            return None
        cue = _Cue(self._allocate(), owner.entity_id if owner else 0, owner.generation if owner else 0,
                   arena.simulation_time if now is None else now, duration_ms, visual,
                   tuple(sorted(((self._allocate(), sound) for sound in sounds),
                                key=lambda row: row[1].at_ms)), item)
        self._cues[cue.ident] = cue
        if visual:
            arena.emit('sense_media_start', cue.owner, cue=cue, at=cue.started)
        self._advance(arena, cue, cue.started)
        return cue.ident

    def update_visual(self, arena, handle, visual, *, now=None):
        """Replace a live visual cue's keyframes in place without reallocating its ID."""
        cue = self._cues.get(handle)
        if cue is None or not isinstance(visual, Visual):
            return False
        cue.visual = visual
        cue.started = arena.simulation_time if now is None else now
        arena.emit('sense_media_start', cue.owner, cue=cue, at=cue.started)
        return True

    def _advance(self, arena, cue, now):
        elapsed = _elapsed(cue, now)
        while cue.next_sound < len(cue.sounds):
            ident, sound = cue.sounds[cue.next_sound]
            if sound.at_ms > elapsed:
                break
            cue.next_sound += 1
            if not sound.lifetime_ms or elapsed - sound.at_ms < sound.lifetime_ms:
                arena.emit('sense_media_start', cue.owner, cue=cue, sound=(ident, sound), at=now)

    def set_sound(self, arena, handle, index=0, *, gain=None, pitch=None, position=None):
        """Update a source in place. Index is its order in the original sounds tuple."""
        cue = self._cues.get(handle)
        if cue is None or not _uint(index, 0, len(cue.sounds) - 1):
            return False
        ident = cue.ident + 1 + index
        at = next(i for i, marker in enumerate(cue.sounds) if marker[0] == ident)
        _, sound = cue.sounds[at]
        now = arena.simulation_time
        elapsed = _elapsed(cue, now)
        if at < cue.next_sound and elapsed - sound.at_ms >= _lifetime(cue, sound):
            return False
        sound = replace(sound, gain=sound.gain if gain is None else gain,
                        pitch=sound.pitch if pitch is None else pitch,
                        position=sound.position if position is None else position)
        cue.sounds = cue.sounds[:at] + ((ident, sound),) + cue.sounds[at + 1:]
        if at < cue.next_sound:
            if elapsed - sound.at_ms >= _lifetime(cue, sound):
                arena.emit('sense_media_sound_stop', sound_id=ident)
            else:
                arena.emit('sense_media_start', cue.owner, cue=cue, sound=(ident, sound), at=now)
        return True

    def stop(self, arena, handle):
        cue = self._cues.pop(handle, None)
        if cue is not None:
            arena.emit('sense_media_stop', cue=cue)

    def stop_owner(self, arena, entity, *, item_only=False):
        for cue in tuple(self._cues.values()):
            if cue.owner == entity and (not item_only or cue.item):
                self.stop(arena, cue.ident)

    def clear(self, arena):
        if self._serial:
            self._cues.clear()
            arena.emit('sense_media_clear')

    def tick(self, arena, now):
        phased = getattr(getattr(arena, 'time_stop', None), 'entity', None)
        for cue in tuple(self._cues.values()):
            owner = arena.vehicles.get(cue.owner)
            vanished = cue.owner and (owner is None or not owner.alive or owner.generation != cue.generation
                                       or cue.owner == phased
                                       or cue.item and not arena.sense_equipment.equipped(owner))
            elapsed = _elapsed(cue, now)
            audio_finished = not cue.visual and all(elapsed >= sound.at_ms + _lifetime(cue, sound)
                                                    for _, sound in cue.sounds)
            if vanished or audio_finished or cue.duration_ms and elapsed >= cue.duration_ms:
                self.stop(arena, cue.ident)
            else:
                self._advance(arena, cue, now)

    def snapshot(self, arena, player, entity_wire, *, actor=None, hide=False):
        """Restore visual timelines and ongoing loops. Historical one-shots are not replayed."""
        for cue in self._cues.values():
            if actor is not None and cue.owner != actor:
                continue
            if hide:
                yield remove_messages(arena, cue)
            elif _visible(arena, player, cue):
                entity = entity_wire(arena, cue.owner) if cue.owner else 0
                now = arena.simulation_time
                if cue.visual:
                    yield _visual(arena, cue, now, entity)
                for ident, sound in cue.sounds[:cue.next_sound]:
                    if sound.loop and _sound_audible(player, cue, sound):
                        yield _audio(arena, cue, ident, sound, now, entity)


def _sound_audible(player, cue, sound):
    if sound.owner_only and player.vehicle_id != cue.owner:
        return False
    if sound.exclude_owner and player.vehicle_id == cue.owner:
        return False
    return True


def _visible(arena, player, cue):
    if not cue.owner:
        return True
    owner = arena.vehicles.get(cue.owner)
    return bool(owner and owner.alive and owner.generation == cue.generation
                and (owner.entity_id == player.vehicle_id or not mad_games.concealed(owner, player.team)))


def remove_messages(arena, cue):
    visual = _packet(arena, b'VFXS', struct.pack('<I', cue.ident)) if cue.visual else b''
    return visual + b''.join(_packet(arena, b'AUDS', struct.pack('<I', ident)) for ident, _ in cue.sounds)


def event_message(arena, player, event, entity, *, public_parts=None):
    if event.kind not in ('sense_media_clear', 'sense_media_sound_stop', 'sense_media_stop'):
        cue = event.data['cue']
        if not _visible(arena, player, cue):
            return b''
        if (sound_row := event.data.get('sound')) is not None and not _sound_audible(player, cue, sound_row[1]):
            return b''
    if public_parts is None:
        return _encode_event(arena, event, entity)
    key = id(event)
    if (body := public_parts.get(key)) is None:
        body = public_parts[key] = _encode_event(arena, event, entity)
    return body


def _encode_event(arena, event, entity):
    if event.kind == 'sense_media_clear':
        return clear_messages(arena)
    if event.kind == 'sense_media_sound_stop':
        return _packet(arena, b'AUDS', struct.pack('<I', event.data['sound_id']))
    cue = event.data['cue']
    if event.kind == 'sense_media_stop':
        return remove_messages(arena, cue)
    if sound := event.data.get('sound'):
        return _audio(arena, cue, *sound, event.data['at'], entity)
    return _visual(arena, cue, event.data['at'], entity)
