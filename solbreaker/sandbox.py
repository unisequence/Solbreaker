"""Battle-scoped sandbox controls and damped flight targets (protocol v2).

Wire format v2 (client -> server, 38 bytes on Avatar base method 31):
    bytes  0..8 : PREFIX = b'TFS-SBX2\\0' (9 bytes; rejects v1 TFS-LAB-S)
    bytes  9..36: INPUT = struct.Struct('<IIBBHIfff') (28 bytes)
                  (token: u32, sequence: u32, op: u8, reserved: u8=0,
                   held: u16, arg: u32, x: f32, y: f32, z: f32)
    byte  37    : 0x01 sentinel

Held state (`held: u16`) and discrete one-shot commands (`op: u8`) occupy
disjoint fields, so command opcodes can never collide with held-state bits or
with each other (e.g. OP_ITEM_TRIGGER vs OP_TARGET_AI).
"""
from dataclasses import dataclass
import math
import struct

from . import big_boss, mad_games
from .autocannon import Barrel
from .battle_settings_wire import DIFFICULTY_KEYS
from .mercury import variable8
from .sense_leakage.abilities import ACTIVE_COUNT, PASSIVE_COUNT
from .training_config import PROVING_GROUND_KEY

PREFIX = b'TFS-SBX2\0'
INPUT = struct.Struct('<IIBBHIfff')  # token, sequence, op, reserved, held, arg, x, y, z

# Continuous held-state bitmask (`held: u16`).
BOOST = 1 << 0
FLIGHT = 1 << 1
ASCEND = 1 << 2
DESCEND = 1 << 3
MISSILE_VIEW = 1 << 4
FAST_RELOAD = 1 << 5
GOD_MODE = 1 << 6
SALVO_HOLD = 1 << 7
FLARE_HOLD = 1 << 8
ENGINE_TOGGLE = 1 << 9
RUDDER_LEFT = 1 << 10
RUDDER_RIGHT = 1 << 11
AIRBRAKE = 1 << 12
FREE_LOOK = 1 << 13
FIRE_HELD = 1 << 14
PILOT_MASK = (ASCEND | DESCEND | FLARE_HOLD | ENGINE_TOGGLE | RUDDER_LEFT
              | RUDDER_RIGHT | AIRBRAKE | FREE_LOOK | FIRE_HELD)
DOUBLE_BARREL_TAGS = frozenset(('R170_IS_2_II', 'R171_IS_3_II', 'R169_ST_II'))
HELD_MASK = BOOST | FLIGHT | MISSILE_VIEW | FAST_RELOAD | GOD_MODE | SALVO_HOLD | PILOT_MASK

# Discrete one-shot command opcodes (`op: u8`).
(
    OP_STATE,
    OP_SPAWN_TARGET,
    OP_GRAVITY_JUMP,
    OP_TELEPORT,
    OP_NEXT_TARGET,
    OP_TOGGLE_TARGET_FIRE,
    OP_CLEAR_TARGETS,
    OP_RESTORE_HP,
    OP_BOSS_PICK_ROLE,
    OP_BOSS_RESPAWN,
    OP_CHANGE_TANK,
    OP_TIME_STOP,
    OP_REMOVE_TARGET,
    OP_PICK_TARGET,
    OP_USE_ABILITY,
    OP_ITEM_TRIGGER,
    OP_TARGET_AI,
    OP_TOGGLE_MAP_BORDER,
    OP_TANK_STATS,
    OP_PRACTICE_MENU,
    OP_AUTOCANNON,
) = range(21)
OP_ALL = tuple(range(21))

ABILITY_SLOT_MASK = 3
ABILITY_CAMERA_FLAG = 4
_ABILITY_OCT_MASK = 0x3fff
(STAT_BOOST, STAT_RELOAD, STAT_AIM, STAT_ACCURACY, STAT_TURRET, STAT_HULL, STAT_DAMAGE, STAT_HEALTH,
 STAT_BRAKE, STAT_REVERSE, STAT_GRIP) = range(11)
TANK_STAT_NAMES = ('Boost', 'Reload', 'Aim', 'Accuracy', 'Turret', 'Hull', 'Damage', 'Health',
                   'Brake', 'Reverse', 'Grip')
MENU_SPAWN, MENU_HEAL, MENU_DESTROY, MENU_REMOVE, MENU_CLEAR, MENU_RETURN_FIRE = range(6)
MENU_MISS, MENU_HEALED, MENU_DESTROYED, MENU_REMOVED, MENU_FULL_HEALTH, MENU_BLOCKED, MENU_REPAIRED = range(7)
QUICK_OPEN, QUICK_SPAWN, QUICK_HEAL, QUICK_REMOVE, QUICK_RETURN_FIRE = range(6, 11)
BRANCH_SHOT_BASE = 1 << 30
# These are client entity IDs, in a separate namespace from arena-body IDs.
PRACTICE_ENTITY_BASE = 1 << 29
PRACTICE_TANKS = (
    ('china', 'Ch01_Type59', 'Type 59'),
    ('ussr', 'KV1', 'KV-1'),
    ('germany', 'PzIV', 'Pz. IV'),
)
FAST_RELOAD_SECONDS = .5

# Server -> client capability & notice bits carried in TFS1SBOX advertisements.
SANDBOX_KEYS = 0x0f
PLACE_TARGET_KEY = 0x08
GRAVITY_KEY = 0x10
FAST_RELOAD_KEY = 0x20
TELEPORT_KEY = 0x80
PRACTICE_KEYS = 0x200
SMOOTH_GROUND_MARKER = 0x1000
CAP_QUICK_TARGETS = 0x2000
RESTORE_HP_KEY = 0x4000
GOD_MODE_KEY = 0x10000
TIME_STOP_KEY = 1 << 17
REMOVE_TARGET_KEY = 1 << 18
PICK_TARGET_KEY = 1 << 19
CAP_TARGET_AI = 1 << 22
CAP_TOGGLE_MAP_BORDER = 1 << 25
CAP_TANK_STATS = 1 << 29
CAP_PRACTICE_MENU = 1 << 30

# Separate NOTICE_* namespace for one-shot server -> client feedback flags.
NOTICE_TARGET_PLACED = 0x40
NOTICE_TELEPORTED = 0x100
NOTICE_PRACTICE = 0x400
NOTICE_HP_RESTORED = 0x8000
NOTICE_TARGET_SELECTED = 1 << 20
NOTICE_TARGET_UNAVAILABLE = 1 << 21
NOTICE_TARGET_AI_CHANGED = 1 << 23
NOTICE_TARGET_AI_MISSING = 1 << 24
NOTICE_MAP_BORDER_OPEN = 1 << 26
NOTICE_MAP_BORDER_CLOSED = 1 << 27
NOTICE_MAP_BORDER_OUTSIDE = 1 << 28
NOTICE_PRACTICE_FEEDBACK = 1 << 31

# Aliases for existing callers referencing server notice constants.
TARGET_PLACED = NOTICE_TARGET_PLACED
TELEPORTED = NOTICE_TELEPORTED
PRACTICE_NOTICE = NOTICE_PRACTICE
HP_RESTORED = NOTICE_HP_RESTORED
TARGET_SELECTED = NOTICE_TARGET_SELECTED
TARGET_UNAVAILABLE = NOTICE_TARGET_UNAVAILABLE
TARGET_AI_CHANGED = NOTICE_TARGET_AI_CHANGED
TARGET_AI_MISSING = NOTICE_TARGET_AI_MISSING
MAP_BORDER_OPEN = NOTICE_MAP_BORDER_OPEN
MAP_BORDER_CLOSED = NOTICE_MAP_BORDER_CLOSED
MAP_BORDER_OUTSIDE = NOTICE_MAP_BORDER_OUTSIDE
PRACTICE_FEEDBACK = NOTICE_PRACTICE_FEEDBACK

AI_LEVELS = (None, *DIFFICULTY_KEYS)
AI_APPLY_ALL = 4
# Keep the original eight SBX2 selections. Value 4 already means "off, all".
AI_SELECTIONS = (tuple((everyone, level) for everyone in (False, True) for level in AI_LEVELS[:AI_APPLY_ALL])
                 + tuple((everyone, level) for level in AI_LEVELS[AI_APPLY_ALL:] for everyone in (False, True)))
TARGET_FIRE_OFF, TARGET_FIRE_ON, TARGETS_CLEARED, TARGET_SLOTS_FULL = range(4, 8)
INPUT_LEASE = .85
BOOST_POWER = 2.4
BOOST_SPEED = 1.75


def boost_factor(vehicle, maximum):
    strength = getattr(vehicle, 'sandbox_boost_strength', None)
    if strength is None:
        return maximum if getattr(vehicle, 'sandbox_boost', False) else 1.
    return 1. + (maximum - 1.) * strength / 100. if strength else 1.


def stat_percent(vehicle, stat):
    stats = getattr(vehicle, 'sandbox_stats', None)
    return stats.get(stat, 0) if stats else 0


def stat_bonus(vehicle, stat, maximum=2.):
    stats = getattr(vehicle, 'sandbox_stats', None)
    if not stats:
        return 1.
    percent = stats.get(stat, 0)
    return 1. + (maximum - 1.) * percent / 100. if percent else 1.


def brake_assist(percent, speed, forward, target, acceleration, slope, dt):
    if not percent or speed*forward > 0. or (forward and not speed):
        return target, acceleration, False
    # Stop before applying reverse power. At maximum the longitudinal
    # contact cancels the whole tick's motion, including downhill gravity.
    stop_acceleration = abs(speed + slope*dt)/dt
    assist = min(1., percent/100.)
    acceleration += max(0., stop_acceleration-acceleration)*assist
    return 0., acceleration, percent == 100


def reload_limit(vehicle):
    if not vehicle.sandbox_fast_reload:
        return None
    return getattr(vehicle, 'sandbox_reload_override', None) or FAST_RELOAD_SECONDS


def token(arena):
    return arena.unique_id & 0xffffffff or 1


def vehicle_wire_id(arena, entity):
    ids = getattr(arena, 'practice_client_ids', None)
    return ids.get(entity, entity) if ids else entity


def vehicle_arena_id(arena, entity):
    ids = getattr(arena, 'practice_client_ids', None)
    if not ids:
        return entity
    for slot, client in ids.items():
        if client == entity:
            return slot
    if entity in ids or entity >= PRACTICE_ENTITY_BASE:
        return -1  # The old model no longer refers to a target.
    return entity


def _salvo_vehicle(arena, account_id):
    player = getattr(arena, 'players', {}).get(account_id)
    if player is None:
        return False
    vehicle = arena.vehicles.get(player.vehicle_id)
    return getattr(getattr(vehicle, 'definition', None), 'name', None) in DOUBLE_BARREL_TAGS


def salvo_report(arena, account_id, control):
    """Allow only the double-barrel held bit (or its release) in regular battles."""
    return (control.op == OP_STATE and control.held in (0, SALVO_HOLD)
            and not (control.arg or control.x or control.y or control.z)
            and _salvo_vehicle(arena, account_id))


def _jet_pilot(arena, account_id):
    player = getattr(arena, 'players', {}).get(account_id)
    vehicle = arena.vehicles.get(player.vehicle_id) if player is not None else None
    return getattr(getattr(vehicle, 'definition', None), 'flight_kind', None) == 'jet'


def pilot_report(arena, account_id, control):
    """Regular battles can accept the jet's camera and pilot keys only."""
    return (control.op == OP_STATE and not control.arg and not control.held & ~PILOT_MASK
            and _jet_pilot(arena, account_id))


def _autocannon_barrel(arena, account_id):
    player = getattr(arena, 'players', {}).get(account_id)
    vehicle = arena.vehicles.get(player.vehicle_id) if player is not None else None
    barrel = getattr(vehicle, 'autocannon', None)
    return barrel if isinstance(barrel, Barrel) else None


def autocannon_report(arena, account_id, control):
    return (control.op == OP_AUTOCANNON and not control.held and control.arg in (0, 1)
            and not (control.x or control.y or control.z)
            and _autocannon_barrel(arena, account_id) is not None)


def _autocannon_advertisement(arena, account_id):
    barrel = _autocannon_barrel(arena, account_id)
    out = b''
    if barrel is not None:
        from .battle import autocannon_hud_message
        out += autocannon_hud_message(barrel.indicator)
    players = getattr(arena, 'players', None)
    if account_id is not None and isinstance(players, dict) and account_id in players:
        vehicles = getattr(arena, 'vehicles', None)
        vehicle = vehicles.get(players[account_id].vehicle_id) if isinstance(vehicles, dict) else None
        limits = getattr(getattr(vehicle, 'definition', None), 'hydropneumatic_pitch', (0.0, 0.0))
        if vehicle is not None and limits and (limits[0] != 0.0 or limits[1] != 0.0):
            import math
            from .battle import hydro_hud_message
            pitch_deg = int(round(-math.degrees(getattr(vehicle, 'hydro_pitch', 0.0))))
            max_deg = int(round(math.degrees(max(abs(limits[0]), abs(limits[1])))))
            active = getattr(vehicle, 'hydro_active', True)
            code = 1 | (2 if active else 0) | ((pitch_deg & 0xFF) << 8) | ((max_deg & 0xFF) << 16)
            out += hydro_hud_message(code)
    return out


def _thruster_mode(arena):
    # Gravitizing shares the flight physics, but its only binding is the native role.
    return getattr(arena, 'gravity_mode', False) is True and getattr(arena, 'battle_mode', None) != 'gravitizing'


def advertisement(arena, *, account_id=None, notice=0, ability=False, resume_aim=False):
    # Avatar method 37 carries two vectors. The patched client consumes this
    # sentinel before the native method sees it.
    mode = getattr(arena, 'battle_mode', None)
    smooth = (SMOOTH_GROUND_MARKER if getattr(getattr(arena, 'map_spec', None), 'key', None)
              == PROVING_GROUND_KEY else 0)
    heat = _autocannon_advertisement(arena, account_id) if not notice and mode != 'sense_lobby' else b''
    if mode == 'sense_lobby' or (mode == 'sense_leakage' and not getattr(arena, 'sense_sandbox', False)):
        # An empty second vector would enable legacy sandbox controls.
        flags = 0x800 if resume_aim and mode == 'sense_leakage' else smooth
        return b'\x13' + variable8(96, b'\x03TFS1SBOX' + struct.pack('<IBI', token(arena), 1, flags)) + heat
    if mode == 'sense_leakage' and resume_aim:
        return b'\x13' + variable8(96, b'\x03TFS1SBOX' + struct.pack('<IBI', token(arena), 1, 0x800)) + heat
    capabilities = (SANDBOX_KEYS | FAST_RELOAD_KEY if arena.sandbox_enabled else 0) | (
        GRAVITY_KEY if _thruster_mode(arena) or ability
        or getattr(arena, 'football_mode', False) is True else 0)
    if arena.sandbox_enabled:
        capabilities |= TELEPORT_KEY | RESTORE_HP_KEY | GOD_MODE_KEY | CAP_TOGGLE_MAP_BORDER | CAP_TANK_STATS
    editor = (arena.scenario_editor_allowed(account_id)
              if hasattr(arena, 'scenario_editor_allowed') else getattr(arena, 'practice', False))
    if editor:
        capabilities |= PLACE_TARGET_KEY | PRACTICE_KEYS | REMOVE_TARGET_KEY
        if arena.sandbox_enabled:
            capabilities |= CAP_PRACTICE_MENU
            if not notice:
                # Feedback uses bits 11–13 to carry the notice number.
                capabilities |= CAP_QUICK_TARGETS
        if getattr(arena, 'practice_game', None) is not None:
            capabilities |= PICK_TARGET_KEY
    else:
        capabilities &= ~PLACE_TARGET_KEY
    if getattr(arena, 'time_stop_enabled', False):
        capabilities |= TIME_STOP_KEY
    if target_ai_available(arena, account_id):
        capabilities |= CAP_TARGET_AI
    capabilities |= notice or smooth
    # A missing capability word enables legacy sandbox keys on the client.
    explicit_flags = (capabilities or heat or mode == 'gravitizing'
                      or _salvo_vehicle(arena, account_id) or _jet_pilot(arena, account_id))
    second = b'\1' + struct.pack('<I', capabilities) if explicit_flags else b'\0'
    return b'\x13' + variable8(96, b'\x03TFS1SBOX' + struct.pack('<I', token(arena)) + second) + heat


def preset_advertisement(arena, account_id):
    if not arena.sandbox_enabled:
        return b''
    vehicle = arena.vehicle_for(account_id)
    values = getattr(vehicle, 'sandbox_preset', ())
    if not isinstance(values, tuple) or len(values) != len(TANK_STAT_NAMES):
        return b''
    # The current preset is captured at battle creation. Subsequent live
    # slider edits use their ordinary incremental updates.
    data = bytes(values).ljust(12, b'\0')
    return b'\x13' + variable8(96, b'\x06TFS1STAT' + struct.pack('<I', token(arena)) + data + b'\0')


def ability_specs(arena, vehicle):
    loadouts = getattr(arena, 'sense_abilities', None)
    if getattr(arena, 'battle_mode', None) == 'sense_leakage' and loadouts is not None:
        return loadouts.specs(vehicle)
    return getattr(arena, 'range_abilities', ())


def ability_slot_message(arena, slot, state, remaining, ident=None):
    assignment = b'\0' if ident is None else struct.pack('<BI', 1, ident)
    return b'\x13' + variable8(96, b'\x04TFS1ABIL' + struct.pack(
        '<IBBH', token(arena), slot, state, remaining) + assignment)


def _sense_slot(slot):
    # Bit 6 makes active and passive slots independent. Bit 7 selects the passive row.
    return slot | 0x40 if slot < ACTIVE_COUNT else (slot - ACTIVE_COUNT) | 0xc0


def assigned_ability_message(arena, slot, state, remaining, spec):
    if getattr(arena, 'sense_abilities', None) is None:
        return ability_slot_message(arena, slot, state, remaining)
    return ability_slot_message(arena, _sense_slot(slot), state, remaining, spec.ident)


def clear_ability_slots(arena):
    slots = (map(_sense_slot, range(ACTIVE_COUNT + PASSIVE_COUNT))
             if getattr(arena, 'sense_abilities', None) is not None else range(3))
    return b''.join(ability_slot_message(arena, slot, 0, 0) for slot in slots)


def ability_slot_snapshot(arena, vehicle):
    specs = ability_specs(arena, vehicle)
    boss = getattr(arena, 'big_boss', None)
    if not specs and boss is None:
        return b''
    installed = {state.spec: state for state in vehicle.consumables if state}
    result = bytearray()
    for slot, spec in enumerate(specs):
        state = installed.get(spec)
        view = state.state_at(arena.simulation_time) if state else None
        result += assigned_ability_message(arena, slot, view.state if view else 0,
                                          view.remaining if view else 0, spec)
    if boss is not None:
        level = boss.levels[vehicle.entity_id] + 1 if boss.roles.get(vehicle.entity_id) == big_boss.SUPPLIER else 0
        result += ability_slot_message(arena, 4, level, 0)
        result += supply_bonus_message(arena, boss.supply_bonuses.get(vehicle.entity_id))
    return bytes(result)


def supplier_team_markers(arena, entities):
    payload = b'\x04TFS1SRID' + struct.pack('<II', token(arena), 0)
    ids = struct.pack(f'<{len(entities)}I', *entities)
    return b'\x13' + variable8(96, payload + bytes([len(entities)]) + ids)


def sense_draw_message(arena, generation=None, abilities=(), seconds=0., *, intro=False):
    """Owner-only preview. Raw catalog IDs remain distinct from UI slot state."""
    if generation is None:
        key, words = 0, (0,) * 6
    else:
        if not (0 <= generation < 0x7fffffff and len(abilities) == 5
                and all(type(ident) is int and 0 < ident <= 255 for ident in abilities)
                and 0. < seconds <= 5.):
            raise ValueError('Invalid Sense ability draw')
        key = generation + 1 | (0x80000000 if intro else 0)
        words = (math.ceil(seconds * 1000), *abilities)
    payload = b'\x04TFS1DRAW' + struct.pack('<IIB6I', token(arena), key, 6, *words)
    return b'\x13' + variable8(96, payload)


def sense_item_message(arena, entity, state, *, own=False):
    """Replicate the server's attachment descriptor and elapsed animation."""
    tag = b'ITOW' if own else b'ITEM'
    header = b'\x04TFS1' + tag + struct.pack('<II', token(arena), entity)
    if state is None:
        payload = header + b'\0'
    else:
        payload = header + b'\x11' + struct.pack(
            '<4I9f4I', state['generation'], state['item'], state['model'], state['mount'],
            *state['position'], *state['rotation'], *state['scale'], state['animation'],
            state['animation_ms'], state['elapsed_ms'], state['reload_ms'])
    return b'\x13' + variable8(96, payload)


def sense_item_notice_message(arena, reason):
    payload = b'\x04TFS1ITNT' + struct.pack('<IIB', token(arena), reason, 0)
    return b'\x13' + variable8(96, payload)


def lobby_vote_message(arena, maps, counts, seconds, *, winner=None):
    """Three native voting boards. Empty vectors dismiss the current ballot."""
    if bool(maps) != bool(counts) or (maps and (len(maps) != 3 or len(counts) != 3)):
        raise ValueError('A lobby ballot needs exactly three maps and vote counts')
    if maps and (len(set(maps)) != 3 or not all(type(m) is int and 0 < m < 256 for m in maps)
                 or not all(type(c) is int and 0 <= c <= 18 for c in counts)):
        raise ValueError('Invalid lobby ballot')
    seconds = math.ceil(seconds)
    if not 0 <= seconds <= 3599:
        raise ValueError('Invalid lobby countdown')
    if winner is not None and (winner not in maps or seconds):
        raise ValueError('The winning map must belong to a completed ballot')
    selected = 0 if winner is None else maps.index(winner) + 1
    # Older Proving Ground HUDs consume ABIL but ignore a three-word second
    # vector. The native stock avatar therefore never treats these as entities.
    choices = tuple(m | count << 16 for m, count in zip(maps, counts)) or (0, 0, 0)
    state = 0x564f0000 | selected << 12 | seconds
    payload = b'\x04TFS1ABIL' + struct.pack('<IIB3I', token(arena), state, 3, *choices)
    return advertisement(arena) + b'\x13' + variable8(96, payload)


def supply_pulse_message(arena, entity, position):
    return b'\x13' + variable8(96, b'\x04TFS1SUPP' + struct.pack(
        '<II', token(arena), entity) + b'\x03' + struct.pack('<3f', *position))


def supply_bonus_message(arena, level):
    return ability_slot_message(arena, 3, int(level is not None), 0)


def cutscene_message(arena, kind, duration_ms, attacker_pos, target_pos, *, launch_yaw=0.):
    yaw_byte = int(round((launch_yaw % math.tau) / math.tau * 256.)) & 0xff
    packed_meta = (int(kind) & 0xff) | (max(0, min(0xffff, int(duration_ms))) << 8) | (yaw_byte << 24)
    header = struct.pack('<II', token(arena), packed_meta)
    body = struct.pack('<6f', *attacker_pos, *target_pos)
    return b'\x13' + variable8(96, b'\x04TFS1CUTC' + header + b'\x06' + body)


def target_ai_available(arena, account_id=None):
    if hasattr(arena, 'scenario_editor_allowed'):
        return arena.sandbox_enabled and arena.scenario_editor_allowed(account_id)
    return arena.sandbox_enabled and (
        getattr(arena, 'practice', False) or bool(getattr(arena, 'training_bots', ())))


def decode_boss_pick(number):
    """The first block is the legacy role-only request; later blocks specify the level."""
    if big_boss.SUPPLIER_PICK <= number <= big_boss.SUPPLIER_PICK + big_boss.ROLE_LEVEL_COUNT:
        level = number - big_boss.SUPPLIER_PICK
        return big_boss.SUPPLIER, level - 1 if level else None
    if number < 1:
        raise ValueError('Invalid Big Boss role')
    block, index = divmod(number - 1, len(big_boss.PICKABLE_ROLES))
    role = big_boss.PICKABLE_ROLES[index]
    if block > big_boss.ROLE_LEVEL_COUNT or (role == big_boss.BOSS and block):
        raise ValueError('Invalid Big Boss role level')
    return role, block - 1 if block else None


def boss_picker_message(arena, state):
    return b'\x13' + variable8(96, b'\x04TFS1ROLE' + struct.pack('<II', token(arena), state) + b'\0')


def change_tank_message(arena):
    return b'\x13' + variable8(96, b'\x03TFS1SWAP' + struct.pack('<I', token(arena)) + b'\0')


def training_roster_refresh(arena, entity):
    return b'\x13' + variable8(96, b'\x04TFS1TANK' + struct.pack('<II', token(arena), entity) + b'\0')


def training_reentry_enabled(arena):
    if getattr(arena, 'battle_mode', None) in ('sense_leakage', 'sense_lobby'):
        return False
    if ((getattr(arena, 'room_settings', None) is None and not getattr(arena, 'proving_ground', None))
            or not arena.started or arena.finished_at or arena.closed or arena.retiring):
        return False
    if getattr(arena, 'owner_backed', False):
        return getattr(arena, 'owner_training_reentry', False)
    return arena.world is not None


def receive(endpoint, addr, client, arena, body, now):
    """Consume sandbox reports on the authenticated current battle session."""
    if not body.startswith(PREFIX):
        return False
    boss = arena.big_boss if getattr(arena, 'big_boss_mode', False) is True else None
    mad = getattr(arena, 'mad_games_mode', False) is True
    player = arena.players.get(client.account_id) if boss is not None or mad else None
    ability = player is not None and (boss is not None
        or mad_games.irradiator_state(arena.vehicles[player.vehicle_id]) is not None)
    if (arena is None or client.reconnect_replay
            or not client.battle_spawned or body[-1:] != b'\x01'):
        return True
    raw = body[len(PREFIX):-1]
    try:
        control = Control.decode(raw)
    except ValueError:
        return True
    sense = getattr(arena, 'battle_mode', None) == 'sense_leakage'
    if (sense and not getattr(arena, 'sense_sandbox', False)
            and control.op not in (OP_STATE, OP_USE_ABILITY, OP_ITEM_TRIGGER, OP_AUTOCANNON)):
        return True
    if sense and not getattr(arena, 'sense_sandbox', False) and control.op == OP_STATE and control.held:
        return True
    if control.op == OP_CHANGE_TANK:
        if control.token == token(arena):
            endpoint.training_hangar(addr, client, arena)
        return True
    if control.op == OP_TIME_STOP and not getattr(arena, 'time_stop_enabled', False):
        return True
    automatic = autocannon_report(arena, client.account_id, control)
    if control.op == OP_AUTOCANNON and not automatic:
        return True
    football_jump = getattr(arena, 'football_mode', False) is True and (
        control.op == OP_GRAVITY_JUMP or (not control.token and control.op == OP_STATE))
    if not (football_jump or sense or arena.sandbox_enabled or _thruster_mode(arena) or ability
            or automatic or salvo_report(arena, client.account_id, control)
            or pilot_report(arena, client.account_id, control)
            or (not control.token and _autocannon_barrel(arena, client.account_id) is not None)):
        return True
    previous = client.sandbox_input
    current = token(arena)
    if (previous is not None and previous[0] == current and now-previous[2] < .025
            and control.op != OP_TIME_STOP and not (automatic and not control.arg)):
        return True
    if control.token == 0:
        if control.op == OP_STATE and not control.held and not control.arg and client.reliable_window_used < 200:
            client.sandbox_input = (current, None, now, 0)
            endpoint.send(addr, client, advertisement(arena, account_id=client.account_id, ability=ability)
                          + preset_advertisement(arena, client.account_id))
        return True
    if control.token != current:
        return True
    if previous is None or previous[0] != current:
        if control.op not in (OP_BOSS_PICK_ROLE, OP_BOSS_RESPAWN) and not (sense and control.op in (OP_USE_ABILITY, OP_ITEM_TRIGGER)):
            return True
        previous = (current, None, 0, 0)
    if previous[1] is not None:
        distance = (control.sequence-previous[1]) & 0xffffffff
        if not 0 < distance < (1 << 31):
            return True
    _STATELESS_OPS = (OP_PICK_TARGET, OP_TARGET_AI, OP_TOGGLE_MAP_BORDER, OP_AUTOCANNON,
                      OP_TANK_STATS, OP_PRACTICE_MENU, OP_USE_ABILITY, OP_ITEM_TRIGGER)
    held = previous[3] if control.op in _STATELESS_OPS else control.held
    client.sandbox_input = (current, control.sequence, now, held)
    if (held ^ previous[3]) & (BOOST | FLIGHT | MISSILE_VIEW | FAST_RELOAD | GOD_MODE | SALVO_HOLD):
        endpoint.server.event('sandbox_controls', account_id=client.account_id,
                              arena_id=arena.result_id, flags=held)
    if getattr(arena, 'owner_backed', False):
        endpoint.owner_service.sandbox(addr, client, raw)
    else:
        from .arena_commands import ArenaCommand
        endpoint.queue_arena_input(addr, client, arena,
                                   ArenaCommand(client.account_id, 'sandbox', (control,)))
    return True


_ZERO_ARG_OPS = frozenset((
    OP_CHANGE_TANK, OP_TIME_STOP, OP_TOGGLE_MAP_BORDER, OP_ITEM_TRIGGER,
    OP_BOSS_RESPAWN,
))
_FRAME_OPS = frozenset((
    OP_STATE, OP_SPAWN_TARGET, OP_GRAVITY_JUMP, OP_TELEPORT,
    OP_NEXT_TARGET, OP_TOGGLE_TARGET_FIRE, OP_CLEAR_TARGETS,
    OP_RESTORE_HP, OP_REMOVE_TARGET,
))


@dataclass(frozen=True)
class Control:
    token: int
    sequence: int
    op: int
    held: int
    arg: int
    x: float
    y: float
    z: float

    @property
    def shot(self):
        return self.arg

    def encode(self):
        return INPUT.pack(self.token, self.sequence, self.op, 0, self.held, self.arg, self.x, self.y, self.z)

    @classmethod
    def decode(cls, data):
        if len(data) != INPUT.size:
            raise ValueError('Invalid sandbox control size')
        tok, seq, op, reserved, held, arg, x, y, z = INPUT.unpack(data)
        if reserved != 0 or op not in OP_ALL or held & ~HELD_MASK:
            raise ValueError('Invalid sandbox control header')
        control = cls(tok, seq, op, held, arg, x, y, z)
        length = math.hypot(x, y, z)
        if op == OP_AUTOCANNON:
            if held or arg not in (0, 1) or length:
                raise ValueError('Invalid automatic gun trigger')
            return control
        if op in _ZERO_ARG_OPS:
            if held or arg or length:
                raise ValueError('Invalid sandbox command payload')
            return control
        if op == OP_BOSS_PICK_ROLE:
            if held or length:
                raise ValueError('Invalid Big Boss request')
            decode_boss_pick(arg)
            return control
        if op == OP_PICK_TARGET:
            if held or length or not (arg & 0xffff):
                raise ValueError('Invalid target selection')
            return control
        if op == OP_TANK_STATS:
            if held or length or (arg >> 8) >= len(TANK_STAT_NAMES) or (arg & 255) > 100:
                raise ValueError('Invalid tank stat request')
            return control
        if op == OP_USE_ABILITY:
            if held:
                raise ValueError('Invalid ability request')
            slot = arg & ABILITY_SLOT_MASK
            if slot < 3:
                if not length and arg == slot:
                    return control
                if (arg & ABILITY_CAMERA_FLAG and not (arg >> 31)
                        and math.isfinite(length) and length <= 10000.):
                    return control
            raise ValueError('Invalid ability request')
        if op == OP_PRACTICE_MENU:
            action = arg & 255
            valid = (QUICK_OPEN <= action <= QUICK_RETURN_FIRE if arg >> 8
                     else action <= MENU_RETURN_FIRE)
            if held or length or not valid:
                raise ValueError('Invalid practice menu request')
            return control
        if op == OP_TARGET_AI:
            if held or length or arg >= len(AI_SELECTIONS):
                raise ValueError('Invalid target AI request')
            return control
        # Frame ops (OP_STATE + one-shot frame triggers may accompany held state).
        if (not math.isfinite(length) or length > 10000.
                or held & MISSILE_VIEW and (not arg or length < .01)):
            raise ValueError('Invalid sandbox control')
        return control

    def direction(self):
        length = math.hypot(self.x, self.y, self.z)
        return self.x/length, self.y/length, self.z/length

    def ability_slot(self):
        return self.arg & ABILITY_SLOT_MASK

    def ability_camera_ray(self):
        if not (self.op == OP_USE_ABILITY and self.arg & ABILITY_CAMERA_FLAG):
            return None
        u = (self.arg >> 3) & _ABILITY_OCT_MASK
        v = (self.arg >> 17) & _ABILITY_OCT_MASK
        ox = (u / _ABILITY_OCT_MASK) * 2. - 1.
        oz = (v / _ABILITY_OCT_MASK) * 2. - 1.
        dy = 1. - abs(ox) - abs(oz)
        if dy < 0.:
            ox, oz = ((1. - abs(oz)) * (1. if ox >= 0. else -1.),
                      (1. - abs(ox)) * (1. if oz >= 0. else -1.))
        norm = math.hypot(ox, dy, oz)
        if norm <= 1e-9:
            return None
        return (self.x, self.y, self.z), (ox / norm, dy / norm, oz / norm)


def pack_ability_camera(slot, origin, direction):
    """Pack a USE_ABILITY slot and unit camera direction into (shot, origin)."""
    if type(slot) is not int or not 0 <= slot < 3:
        raise ValueError('Invalid ability slot')
    ox_pos, oy_pos, oz_pos = origin
    if not all(math.isfinite(v) for v in (ox_pos, oy_pos, oz_pos)) or math.hypot(ox_pos, oy_pos, oz_pos) > 10000.:
        raise ValueError('Invalid camera origin')
    dx, dy, dz = direction
    norm = math.hypot(dx, dy, dz)
    if not (math.isfinite(norm) and norm > 1e-6):
        raise ValueError('Invalid camera direction')
    dx, dy, dz = dx / norm, dy / norm, dz / norm
    l1 = abs(dx) + abs(dy) + abs(dz)
    ox, oz = dx / l1, dz / l1
    if dy < 0.:
        ox, oz = ((1. - abs(oz)) * (1. if ox >= 0. else -1.),
                  (1. - abs(ox)) * (1. if oz >= 0. else -1.))
    u = max(0, min(_ABILITY_OCT_MASK, int((ox * .5 + .5) * _ABILITY_OCT_MASK + .5)))
    v = max(0, min(_ABILITY_OCT_MASK, int((oz * .5 + .5) * _ABILITY_OCT_MASK + .5)))
    return slot | ABILITY_CAMERA_FLAG | (u << 3) | (v << 17), (float(ox_pos), float(oy_pos), float(oz_pos))


@dataclass
class Flight:
    height: float


def _approach(value, target, rate, dt):
    return value + max(-rate*dt, min(rate*dt, target-value))


def _flight_speed(target, position, lower, upper):
    # Begin braking within the distance needed to stop at 10 m/s².
    forward = math.sqrt(20.*max(0., upper-position-7.))
    reverse = math.sqrt(20.*max(0., position-lower-7.))
    return max(-reverse, min(forward, target))


def flight_velocity(flight, pose, velocity, spin, ground, drive, flags, gravity, dt, *, bounds):
    """Acceleration limits, hover/landing and a spring-damped hull attitude."""
    airborne = bool(flags & FLIGHT)
    thrust = int(bool(drive & 1))-int(bool(drive & 2)) if airborne else 0
    turn = int(bool(drive & 8))-int(bool(drive & 4)) if airborne else 0
    climb = int(bool(flags & ASCEND))-int(bool(flags & DESCEND))
    if airborne:
        flight.height = max(ground+1., min(ground+95., flight.height+climb*9.*dt))
        vertical = max(-8., min(9., 1.4*(flight.height-pose.position[1])))
    else:
        vertical = -3.
    fx, fz = math.sin(pose.yaw), math.cos(pose.yaw)
    speed = thrust*(25. if thrust > 0 else 12.) * (1.25 if flags & BOOST else 1.)
    vx, vy, vz = velocity
    x, _, z = pose.position
    min_x, min_z, max_x, max_z = bounds
    target_x = _flight_speed(fx*speed, x, min_x, max_x)
    target_z = _flight_speed(fz*speed, z, min_z, max_z)
    desired = (_approach(vx, target_x, 10., dt),
               _approach(vy, vertical, 13., dt)+gravity*dt,
               _approach(vz, target_z, 10., dt))
    return desired, flight_attitude(pose, velocity, spin, thrust, turn, dt)


def flight_attitude(pose, velocity, spin, thrust, turn, dt, *, angular_acceleration=5., landing=None):
    """Steer and level the hull with angular velocity only."""
    fx, fz = math.sin(pose.yaw), math.cos(pose.yaw)
    vx, _, vz = velocity
    ax, ay, az = spin
    pitch = math.remainder(pose.pitch, math.tau)
    roll = math.remainder(pose.roll, math.tau)
    forward_speed = vx*fx+vz*fz
    desired_pitch = .19*thrust if abs(forward_speed) < 8. else .14*thrust
    desired_roll = -.27*turn
    if landing is not None:
        pitch_on_ground, roll_on_ground, blend = landing
        desired_pitch += (pitch_on_ground - desired_pitch) * blend
        desired_roll += (roll_on_ground - desired_roll) * blend
    pitch_rate = 3.5*(desired_pitch-pitch) - .25*(ax*fz-az*fx)
    roll_rate = 3.5*(desired_roll-roll) - .25*(ax*fx+az*fz)
    angular = (pitch_rate*fz+roll_rate*fx, .87*turn, -pitch_rate*fx+roll_rate*fz)
    return tuple(_approach(rate, max(-1.5, min(1.5, goal)), angular_acceleration, dt)
                 for rate, goal in zip(spin, angular))
