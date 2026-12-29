"""Custom bot lineups and sandbox vehicle presets."""
from dataclasses import dataclass
import struct

from .vehicle_data import MAX_VEHICLE_TIER
from .sandbox import TANK_STAT_NAMES
from .roster import LARGE_TEAM_SIZE

MARKER = '/custom1/'
ROOM_MARKER = '[lineup '
ROOM_HEADER = struct.Struct('<B14I')
CLASSES = ('heavyTank', 'mediumTank', 'AT-SPG', 'lightTank')
EMPTY = 0xffffffff
AUTOMATIC = 0
PRESET_COUNT = 4
SLOT_COUNT = 13
STAT_COUNT = len(TANK_STAT_NAMES)
PRESET = struct.Struct(f'<{STAT_COUNT}B?')
HEADER = struct.Struct(f'<BB{SLOT_COUNT}I')
EXTRA_PER_TEAM = LARGE_TEAM_SIZE - 7
EXTRA = struct.Struct(f'<{2 * EXTRA_PER_TEAM}I')
PROFILE_SIZE = HEADER.size + PRESET.size * PRESET_COUNT


def _team_slots(slots, extra, team, allies):
    start, end = (0, allies) if team == 1 else (allies, len(slots))
    offset = (team - 1) * EXTRA_PER_TEAM
    return slots[start:end] + extra[offset:offset + EXTRA_PER_TEAM]


@dataclass(frozen=True)
class Preset:
    values: tuple[int, ...] = (0,) * STAT_COUNT
    bots: bool = False


@dataclass(frozen=True)
class BattleSetup:
    custom: bool = False
    active: int = 0
    slots: tuple[int, ...] = (AUTOMATIC,) * SLOT_COUNT
    presets: tuple[Preset, ...] = (Preset(),) * PRESET_COUNT
    extra: tuple[int, ...] = (AUTOMATIC,) * (2 * EXTRA_PER_TEAM)

    @property
    def preset(self):
        return self.presets[self.active-1] if self.active else Preset()

    def encode(self, *, extended=False):
        legacy = (HEADER.pack(self.custom, self.active, *self.slots)
                  + b''.join(PRESET.pack(*row.values, row.bots) for row in self.presets))
        return legacy + EXTRA.pack(*self.extra) if extended or any(self.extra) else legacy

    def team_slots(self, team):
        return _team_slots(self.slots, self.extra, team, 6)

    @classmethod
    def decode(cls, payload):
        if len(payload) not in (PROFILE_SIZE, PROFILE_SIZE + EXTRA.size):
            raise ValueError('Invalid custom battle settings size')
        custom, active, *slots = HEADER.unpack_from(payload)
        if custom > 1 or active > PRESET_COUNT:
            raise ValueError('Invalid custom battle settings')
        validate_slots(slots)
        presets = []
        for offset in range(HEADER.size, PROFILE_SIZE, PRESET.size):
            *values, bots = PRESET.unpack_from(payload, offset)
            if any(value > 100 for value in values) or payload[offset+STAT_COUNT] > 1:
                raise ValueError('Invalid tank preset')
            presets.append(Preset(tuple(values), bots))
        extra = EXTRA.unpack_from(payload, PROFILE_SIZE) if len(payload) > PROFILE_SIZE else cls().extra
        validate_slots(extra)
        return cls(bool(custom), active, tuple(slots), tuple(presets), extra)


@dataclass(frozen=True)
class RoomLineup:
    custom: bool = False
    slots: tuple[int, ...] = (EMPTY,) * 14
    extra: tuple[int, ...] = (EMPTY,) * (2 * EXTRA_PER_TEAM)

    def tag(self):
        payload = ROOM_HEADER.pack(self.custom, *self.slots)
        if any(slot != EMPTY for slot in self.extra):
            payload += EXTRA.pack(*self.extra)
        return ROOM_MARKER + payload.hex() + '] '

    def team_slots(self, team, available, *, fixed=False):
        slots = _team_slots(self.slots, self.extra, team, 7)
        available = max(available, 0)
        if fixed:
            return tuple(AUTOMATIC if slot == EMPTY else slot for slot in slots[:available])
        return tuple(slot for slot in slots[:7] if slot != EMPTY)[:available]


def validate_slots(slots):
    for slot in slots:
        if slot in (EMPTY, AUTOMATIC) or slot & 15 == 1:
            continue
        tier, kind = random_filter(slot)
        if slot & 0xfffff00f != 2 or tier > MAX_VEHICLE_TIER or kind > len(CLASSES):
            raise ValueError('Invalid random tank filter')


def split_room_lineup(description):
    if not description.startswith(ROOM_MARKER):
        return description, None
    encoded, end, notes = description[len(ROOM_MARKER):].partition(']')
    if not end or len(encoded) not in (2 * ROOM_HEADER.size, 2 * (ROOM_HEADER.size + EXTRA.size)):
        raise ValueError('Invalid room lineup size')
    payload = bytes.fromhex(encoded)
    if len(payload) not in (ROOM_HEADER.size, ROOM_HEADER.size + EXTRA.size):
        raise ValueError('Invalid room lineup encoding')
    custom, *slots = ROOM_HEADER.unpack_from(payload)
    if custom > 1:
        raise ValueError('Invalid room lineup mode')
    validate_slots(slots)
    extra = EXTRA.unpack_from(payload, ROOM_HEADER.size) if len(payload) > ROOM_HEADER.size else RoomLineup().extra
    validate_slots(extra)
    return notes.removeprefix(' '), RoomLineup(bool(custom), tuple(slots), extra)


def random_filter(slot):
    return (slot >> 4) & 15, (slot >> 8) & 15


def split_description(description):
    text, found, encoded = description.partition(MARKER)
    if not found:
        return description, None
    return text, BattleSetup.decode(bytes.fromhex(encoded))
