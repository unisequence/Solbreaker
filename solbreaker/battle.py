"""Pinned client battle wire adapter; simulation lives in arena.py."""
from dataclasses import replace
from functools import lru_cache
import random
import struct
import math

from .account import pickle_document, variable16
from .battle_events import event_messages
from . import airframe, big_boss, gravity, mad_games, uprising
from .sense_leakage import media as sense_media
from .mercury import packed_blob, variable8
from .motion import vehicle_snapshot
from .destructibles import DestructibleState
from .sense_leakage.match import INTRO_SECONDS
from .consumables import ACTIVE, READY, COOLDOWN, GRAVITY_JUMP_SPEC
from .sandbox import (reload_limit, ability_specs, ability_slot_snapshot, clear_ability_slots,
                      advertisement as sandbox_advertisement, boss_picker_message,
                      sense_draw_message, sense_item_message, vehicle_wire_id)


AVATAR_ID = 101
VEHICLE_ID = 200
TARGET_ID = 201
SPACE_ID = 1
FINISH_REASONS = {'capture': 2, 'timeout': 3, 'supremacy': 6, 'supremacy_timeout': 7,
                  'leave': 5, 'disconnect': 5, 'gravitizing_lives': 11}


def varint(value):
    if value < 0:
        value &= 0xFFFFFFFFFFFFFFFF
    result = bytearray()
    while value > 127:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return bytes(result)


def pb_int(field, value):
    return varint(field << 3) + varint(value)


def pb_blob(field, value):
    return varint((field << 3) | 2) + varint(len(value)) + value


def pb_double(field, value):
    return varint((field << 3) | 1) + struct.pack("<d", value)


def arena_update(opcode, message):
    # Avatar method 48: variable16, u8 operation and a packed protobuf.
    return b"\x13" + variable16(59 + 48, bytes([opcode]) + packed_blob(message))


def vehicle_info(entity_id, name, team, account_id, descriptor, *, alive=True, camouflage=0,
                 observer_mode=0, custom_set=0):
    return (pb_int(1, entity_id) + pb_blob(2, descriptor)
            + pb_blob(3, name.encode()) + pb_int(4, team)
            + pb_int(5, int(alive)) + pb_int(6, 1) + pb_int(7, account_id)
            + (pb_int(13, camouflage) if camouflage else b'')
            + (pb_int(14, observer_mode) if observer_mode else b'')
            + (pb_int(16, custom_set) if custom_set else b'')
            + varint((18 << 3) | 5) + struct.pack("<f", 1.0))


def participant_ids(identities):
    """Map vehicle/account pairs to distinct native participant keys.

    NPCs have no account, but native roster/results maps still need a unique
    nonzero key for each one. These IDs exist only in the battle wire format;
    they never become accounts or reward recipients. Sorting by entity keeps
    reconnects and saved reports stable regardless of row iteration order.
    """
    identities = tuple(identities)
    used = {account for _,account in identities if account}
    synthetic = 2**31-1
    result = {}
    for entity,account in sorted(identities):
        if account:
            result[entity] = account
        else:
            while synthetic in used:
                synthetic -= 1
            result[entity] = synthetic
            used.add(synthetic)
            synthetic -= 1
    return result


def device_vector(devices):
    """Vehicle vector<u8>: count u8 and raw XML module IDs (not a bit mask)."""
    devices = tuple(devices)
    if len(devices) > 255 or any(type(d) is not int or not 0 <= d <= 255 for d in devices):
        raise ValueError('Invalid vehicle device vector')
    return packed_blob(bytes(devices))


def hit_marks_vector(marks):
    """Vehicle property6 hitMarks: varlen count + 16-byte <QBIBBB entries.

    Decoded by VehicleGameLogic::set_hitMarks.
    Fields: (segment u64, shot_result u8, shell_cd u32, armor_mm u8, angle u8, mat_kind u8).
    """
    marks = tuple(marks)
    if len(marks) > 254:
        raise ValueError('Too many vehicle hit marks')
    body = bytearray([len(marks)])
    for segment, shot_result, shell_cd, armor_mm, angle, mat_kind in marks:
        body += struct.pack('<QBIBBB', segment, shot_result, shell_cd, armor_mm, angle, mat_kind)
    return bytes(body)


def hit_marks_message(entity_id, marks):
    """Full Vehicle hitMarks snapshot (property6, message ID 158+6=164)."""
    return b'\x12' + struct.pack('<I', entity_id) + variable8(164, hit_marks_vector(marks))


def create_vehicle(account, descriptor, position, health=280, entity_id=VEHICLE_ID, team=1,
                   alias=0, direction=(0.,0.,0.), max_health=None, optional_devices=(),
                   critical_devices=(), destroyed_devices=(), gun_angles=None, state_modifiers=(),
                   hit_marks=()):
    # Vehicle type 2, readCellProperties 0x16a3c80; publicInfo reader
    # 0x1672520 contains name, descriptor, team and prebattle ID.
    # VehicleGameLogic::MakeConfigFromVehicleCompactDescr reads +0x98.
    public_info = (packed_blob(account["nickname"].encode()) + packed_blob(descriptor)
                   + struct.pack("<BI", team, 0))
    # BWEntity::initOtherEntity reads a count and indexed
    # properties. readCellProperties is only used for the player entity.
    # Property4 is engineMode (2×u8), never a module critical mask.
    if gun_angles is None:
        gun_angles = struct.pack('<H',(512 << 6) | 46)
    if not isinstance(gun_angles,bytes) or len(gun_angles)!=2:
        raise ValueError('Invalid gun angle encoding')
    count = (6 + bool(optional_devices) + bool(critical_devices) + bool(destroyed_devices)
             + bool(state_modifiers) + bool(hit_marks))
    props = (bytes([count]) + b"\x01" + bytes([health>0]) + b"\x02" + gun_angles
             + b"\x03" + struct.pack("<h", health)
             + b"\x04\0\0" + b"\x05" + public_info
             + b"\x0d" + struct.pack("<h", health if max_health is None else max_health))
    if optional_devices:
        # Vehicle property11 -> +0x104, vector<uint8>.
        # These are raw XML device IDs, unlike full provision/consumable CDs.
        props += b'\x0b' + bytes([len(optional_devices)]) + bytes(optional_devices)
    # Property8 criticalDevices / property9 destroyedDevices, vector<uint8>.
    # Omitted when empty so a healthy spawn keeps the previous bytes.
    if critical_devices:
        props += b'\x08' + device_vector(critical_devices)
    if destroyed_devices:
        props += b'\x09' + device_vector(destroyed_devices)
    if state_modifiers:
        props += b'\x07' + device_vector(state_modifiers)
    if hit_marks:
        props += b'\x06' + hit_marks_vector(hit_marks)
    body = b"\0" + struct.pack("<IH6f", entity_id, 2, *position, *direction) + props
    return b"\x0a" + struct.pack("<IB", entity_id, alias) + variable16(9, body)


def create_avatar(account, avatar_id=AVATAR_ID, arena_id=1, map_id=6, *, game_mode=2, observer_mode=0):
    # Avatar::readBaseProperties, 0x16a3750. arenaTypeID combines the
    # map in its low word and gameplay in its high word.
    properties = (packed_blob(account["nickname"].encode())
                  + struct.pack("<QI", arena_id, map_id)
                  + packed_blob(pickle_document({"mouseEnabled": True}))
                  # Captured 11.22 Avatar base fields immediately before arenaExtraData.
                  + struct.pack("<BH", 0, 5 if game_mode == uprising.GRAVITIZING_CLIENT_MODE else 0)
                  + packed_blob(pickle_document({}))
                  # +0xd8 is observer mode, NOT arena bonus type. Nonzero
                  # makes AvatarGameLogic ignore ammo, reload and health RPCs.
                  # +0xd9 selects the native game mode and its battle effects.
                  + struct.pack("<BB", observer_mode, game_mode))
    return variable16(5, struct.pack("<IH", avatar_id, 1) + properties)


def boss_ability_cards(abilities):
    return bytes([len(abilities)]) + b''.join(struct.pack('<IB', ident, grade)
                                             for ident, grade in abilities)


def create_avatar_cell(space_id=SPACE_ID, team=1, respawns_left=0, abilities=(), *, enemy_reload=False):
    # Client ServerConnection::createCellPlayer uses the vanilla
    # header, unlike current desktop WoT: space, vehicle, position, scale, dir.
    header = struct.pack("<II7f", space_id, 0, 0, 0, 0, 0.0076444, 0, 0, 0)
    # Avatar::readCellProperties 0x16a39b0. Player vehicle remains unset
    # until the arena vehicle roster and Vehicle entity have been delivered.
    # First cell property is Avatar +0xda, the player's team. Native code
    # compares it with Vehicle.publicInfo.team at +0xb0.
    # Avatar +0xf0: array of (item compact descriptor, ability grade).
    # 11.22 Avatar::readCellProperties (0x16a39b0) inserts one u8 at +0xe8
    # between float +0xe4 and u16 +0xea.
    props = (struct.pack("<BIBBfBHB", team, 0, 0, 0, 0.0, 0, 0, respawns_left)
             + boss_ability_cards(abilities) + struct.pack("<fB", 0.0, enemy_reload)
             + b"\0\0" + struct.pack("<4I", 0, 0, 0, 0))
    return variable16(6, header + props)


def avatar_method(method, payload=b""):
    if method in (35, 36, 38, 45):
        from .mercury import variable8
        return b"\x13" + variable8(59+method,payload)
    return b"\x13" + bytes([59 + method]) + payload


def missile_message(shooter, shot, effect, position, velocity):
    # Avatar30 / 0x16a8735, moveATGM. TracerManager reads
    # the shooter, shot, first/third vectors and the effect. The other
    # fields are unused by the pinned client's tracer and player listeners.
    return avatar_method(30,struct.pack('<II10fBf',shooter,shot,
        *position,0.,0.,0.,*velocity,0.,effect,0.))


def uprising_inferno_effect_message(point):
    # Zero vehicle ID tells the native showSplash to use the world point.
    return avatar_method(52, struct.pack('<I3f', 0, *point))


def uprising_lightning_effect_message(entity, data, *, relative=True):
    start = data['start']
    end = data['end']
    if relative:
        # TracerManager uses the second vector as the Sense beam displacement.
        end = tuple(target - origin for origin, target in zip(start, end))
    return avatar_method(51, struct.pack('<II6f', entity, data['arc'], *start, *end))


def provision_effect_message(entity_id, compact_id, *, argument=0):
    """Avatar45: BW blob of ShortClientEffect{ExtrasEffect(entity, itemCD)}.

    Native 177a6c0 group18 returns -1 for45, as for36/38. Decoder177f57d
    reads a BW blob; protobuf21ae7f0/21ae3a0 uses nested field1, then entity
    varint64 field1, compactCD varint32 field2 and int32 argument field3.
    AntiHE handler1d4e1e0 reads the visual duration from the pinned item itself.
    """
    if (type(entity_id) is not int or not 0 < entity_id <= 0xffffffff
            or (compact_id not in (26109, big_boss.BLAST_WAVE.compact_id,
                                   GRAVITY_JUMP_SPEC.compact_id,
                                   mad_games.URANIUM_SHIELD.compact_id, mad_games.CHAMELEON.compact_id,
                                   mad_games.REFLECTOR.compact_id, mad_games.DISCHARGE.compact_id,
                                   mad_games.REGENERATOR_EFFECT, uprising.CURSE.compact_id,
                                   uprising.BERSERK.compact_id, uprising.TORNADO.compact_id,
                                   *(spec.compact_id for spec in mad_games.SENSE_BOOST_FX),
                                   uprising.PLAY_DEAD.compact_id,
                                   *(spec.compact_id for spec in uprising.CLOAKS))
                and compact_id not in big_boss.ROLE_EFFECTS
                and compact_id not in big_boss.HEAL_SHOT_EFFECTS)):
        raise ValueError('Unsupported short provision effect')
    max_argument = {mad_games.CHAMELEON.compact_id: 1, mad_games.REFLECTOR.compact_id: 1,
                    mad_games.REGENERATOR_EFFECT: 0x7fffffff, uprising.CURSE.compact_id: 1,
                    mad_games.DISCHARGE.compact_id: 2,
                    uprising.BERSERK.compact_id: 1,
                    **{spec.compact_id: 3 for spec in mad_games.SENSE_BOOST_FX},
                    uprising.PLAY_DEAD.compact_id: 3,
                    **{spec.compact_id: 1 for spec in uprising.CLOAKS}}.get(compact_id, 0)
    if type(argument) is not int or not 0 <= argument <= max_argument:
        raise ValueError('Unsupported short provision effect argument')
    child = pb_int(1, entity_id) + pb_int(2, compact_id)
    if argument:
        child += pb_int(3, argument)
    return avatar_method(45, packed_blob(pb_blob(1, child)))


def uprising_effect_message(state, entity_id, compact_id, argument):
    # 11.22 mode 42 uses the fixed-width Avatar18 equipment effect.
    # Avatar45 alone draws Dust Devil in the scene without notifying the
    # rotated player's HUD in Uprising.
    if state is not None and (state.gravitizing or compact_id == uprising.TORNADO.compact_id):
        return avatar_method(18, struct.pack('<III', entity_id, compact_id, argument))
    return provision_effect_message(entity_id, compact_id, argument=argument)


def sense_timed_ability_fx_message(entity_id, compact_id, active):
    # Stock short handlers use their own start/stop argument convention.
    # The local bridge reserves 2/3 for timed-only native extras.
    if compact_id == mad_games.CHAMELEON.compact_id:
        argument = int(active)
    else:
        stock = compact_id in (uprising.BERSERK.compact_id, mad_games.REFLECTOR.compact_id)
        argument = int(not active) + (0 if stock else 2)
    return provision_effect_message(entity_id, compact_id, argument=argument)


@lru_cache(maxsize=512)
def _gravity_trap_effect(trap):
    position = b''.join(bytes([(field << 3) | 5]) + struct.pack('<f', value)
                        for field, value in enumerate(trap.center, 1))
    gravity_shot = pb_blob(1, position) + pb_int(2, trap.owner)
    effect = pb_blob(1, pb_blob(1, gravity_shot))
    return packed_blob(pickle_document((trap.ident, effect)))


def gravity_traps_message(traps):
    # Avatar property 25 diffs effects by entry. Reuse each trap's wire
    # representation across both successive snapshots and recipients.
    return _avatar_effects_message(tuple(map(_gravity_trap_effect, traps)))


def _avatar_effects_message(entries):
    count = len(entries)
    size = bytes([count]) if count < 255 else b'\xff' + count.to_bytes(3, 'little')
    return b'\x13' + variable8(158 + 25, size + b''.join(entries))


@lru_cache(maxsize=512)
def _revenge_target_effect(entity_id, key=None):
    # ContinuousClientEffect.avatar -> AvatarClientEffect.revengeEffect.
    # Give each target its own ID so removing one mark leaves the others active.
    effect = pb_blob(1, pb_blob(2, pb_int(1, entity_id)))
    return packed_blob(pickle_document((entity_id if key is None else key, effect)))


def _revenge_targets(arena, owner):
    return sorted(entity for (entity, generation), until in owner.mad_revenge.items()
                     if (target := arena.vehicles.get(entity)) is not None
                     and target.alive and target.generation == generation
                     and arena.simulation_time < until and not mad_games.concealed(target, owner.team))

def revenge_targets_message(arena, owner):
    return _avatar_effects_message(tuple(map(_revenge_target_effect, _revenge_targets(arena, owner))))


def sense_avatar_effects_message(arena, owner, traps):
    # Both families replace the whole native Avatar.clientEffects collection.
    # Reserve one key per physical seat for its owner's marks, including when
    # a trap id happens to equal a marked tank's entity id.
    from .sense_leakage.match import CAPACITY
    entries = [_gravity_trap_effect(t._replace(ident=CAPACITY + t.ident)) for t in traps]
    entries.extend(_revenge_target_effect(entity, entity - arena.entity_base - 199)
                   for entity in _revenge_targets(arena, owner))
    return _avatar_effects_message(entries)


def public_gravity_traps(arena):
    timeline = getattr(arena, 'time_stop', None)
    visuals = getattr(timeline, 'merge_traps', ())
    boss = getattr(arena, 'boss_effects', None) or getattr(arena, 'big_boss', None)
    return (*boss.traps, *visuals) if boss is not None else ()


def _sense_effects(arena, entity):
    state = uprising.effects(arena)
    hell = state.vehicle_effects(entity) if state is not None else ()
    boss = getattr(arena, 'boss_effects', None)
    aura = boss.vehicle_effects(entity) if boss is not None else ()
    mad = mad_games.irradiation_effects(getattr(arena, 'mad_irradiated', {}).get(entity))
    return (*hell, *aura, *mad)


def vehicle_client_effects_message(arena, entity_id, effects):
    # Vehicle property 17 contains pickled continuous effects, just like
    # Avatar.clientEffects. Effect removal is driven by the authoritative
    # snapshot. The client extrapolates its clock during loading and can be
    # a few tick-sync wraps ahead, so leave room in its local expiry timer.
    entries = []
    # In mode 42 the HUD displays the real 10 s or 13.3 s target timer.
    margin = 0. if getattr(arena, 'battle_mode', None) == uprising.GRAVITIZING else 30.
    for key, kind, start, end in effects:
        times = b'\x0d' + struct.pack('<f', start-arena.epoch) + b'\x15' + struct.pack('<f', end-start+margin)
        entries.append(packed_blob(pickle_document((key, pb_blob(2, pb_blob(kind, times))))))
    return b'\x12' + struct.pack('<I', entity_id) + variable8(158+17, bytes([len(entries)])+b''.join(entries))


def vehicle_property(entity_id, number, payload):
    return b"\x12" + struct.pack("<I", entity_id) + bytes([158 + number]) + payload


def health_changed(entity_id, health, attacker=VEHICLE_ID, *, healing_marker=False, reason=0):
    # Vehicle method 1 / 0x16a929c: i16 new HP, u32 attacker, u8 reason.
    # Send after property3: set_health caches old HP for the UI damage delta.
    # The remote VehicleUIObject displays a positive delta only for reason 6 or 7.
    # Mode 42 uses reason 1 for Blood Trail, 7 for Rewind, 9 for respawn.
    if not reason and healing_marker:
        reason = 6
    return b'\x12'+struct.pack('<IBhIB',entity_id,60,health,attacker,reason)


def received_damage_message(entity_id, attacker, damage, *, outcome=None, blocked_damage=0,
                            hit_effect=None, reflector_hit=False):
    """Vehicle8: own incoming-hit feedback, including the native screen flash.

    Pinned decoder 0x16a93f9: u32, u32, packed u64[], u8, u16, u8.
    hit_effect is the immutable (shell effect index, packed local ray) captured
    at impact. A real segment also reaches the native first-person hit sounds.
    Without geometry, retain the typed zero-length screen-feedback fallback.
    The separate HP delta must be actual applied damage; a zero-damage result
    needs an explicit outcome and never changes health. The same u16 is the
    displayed armor-block amount for a ricochet/nonpenetration; its HP flag
    and segment kind must still describe a non-damaging hit.
    """
    if (type(entity_id) is not int or not 0 < entity_id <= 0xffffffff or
            type(attacker) is not int or not 0 < attacker <= 0xffffffff or
            type(damage) is not int or not 0 <= damage <= 0xffff or
            type(blocked_damage) is not int or not 0 <= blocked_damage <= 0xffff or
            blocked_damage and (damage or outcome not in ('ricochet','not_penetrated')) or
            outcome not in (None,'penetrated','splash','ricochet','not_penetrated','external') or
            damage == 0 and outcome is None):
        raise ValueError('Invalid received damage')
    effect_index, segment = (0, 0) if hit_effect is None else hit_effect
    if (type(effect_index) is not int or not 0 <= effect_index <= 255
            or type(segment) is not int or not 0 <= segment < 1 << 64 or segment & 255):
        raise ValueError('Invalid received hit effect')
    kind = 3 if damage else {'ricochet':0,'not_penetrated':1,'external':4,
                            'penetrated':2,'splash':2}[outcome]
    # The scene's HitExtraEffectEvent takes both these IDs from Vehicle8.
    # The pinned Reflector listener looks for modifier 174 on the second ID.
    body = struct.pack('<II', attacker, entity_id if reflector_hit else 0)
    body += b'\1' + struct.pack('<Q',segment | kind)
    body += struct.pack('<BHB', effect_index, damage or blocked_damage, int(damage > 0))
    return b'\x12' + struct.pack('<I', entity_id) + variable8(67, body)


def shooting_message(entity_id, shot_count=1, *, unpredicted=False):
    # Vehicle method 0, decoder 0x16a9301 -> showShooting: one u8.
    # Avatar29 creates the tracer; this separate RPC starts muzzle FX/audio.
    # The u8 is the whole muzzle/audio group size. Own-vehicle burst partners
    # cannot restart it after the native prediction flag has been consumed.
    # The Solbreaker client treats zero as a single unpredicted shot.
    if (type(entity_id) is not int or not 0 < entity_id <= 0xffffffff
            or type(shot_count) is not int or not 1 <= shot_count <= 255):
        raise ValueError('Invalid shooting effect')
    return b'\x12'+struct.pack('<IBB',entity_id,59,0 if unpredicted else shot_count)

def ammo_bay_explosion_message(entity_id, attacker):
    # Vehicle method2 sends two u32s to showAmmoBayExplosion. The pinned
    # visual handler uses the victim entity and leaves both arguments unused.
    return b'\x12' + struct.pack('<IBII', entity_id, 61, attacker, 0)

def detached_turret_message(turret, parent, at):
    position, yaw, pitch, roll = turret.pose_at(at)
    # DetachedTurret type8 has one initial public property, parent vehicle ID.
    body = b'\0' + struct.pack('<IH6fBBI', turret.entity, 8, *position, yaw, pitch, roll,
                               1, 0, parent)
    return b'\x0a' + struct.pack('<IB', turret.entity, 255) + variable16(9, body)

def restore_turret_message(entity):
    return b'\x13' + variable8(96, b'\x03TFS1TRRT' + struct.pack('<I', entity) + b'\0')


def shot_feedback(entity_id, outcome, *, damage=None, direct_he=False):
    # Avatar method 38: PrivateShotResult {entity, flags, u16[], u32[]}.
    # The native handler distinguishes hull damage, a direct HE hit,
    # and a penetration attempt that took no HP.
    if damage is None:
        damage = outcome in ('penetrated', 'splash')
    if damage:
        flags = 0x1000 if direct_he else 0x10
    else:
        flags = {'ricochet': 8, 'penetrated': 0x20, 'splash': 0x40}.get(outcome, 0)
    return avatar_method(38,struct.pack('<II',entity_id,flags)+b'\0\0')


def targeting_info(vehicle=None, yaw_rate=None, pitch_rate=None):
    """Avatar36. Native 0x1e31b20 refreshes an active rotator's rates only.

    yaw_rate/pitch_rate are the event's snapshots of GunAim.yaw_rate and
    GunAim.pitch_rate, the same effective rates (base times the timed
    traverse factor, yaw plus the sandbox stabilizer) the server slews with.
    """
    config = vehicle.definition.aiming if vehicle and vehicle.definition else None
    if yaw_rate is None:
        yaw_rate = vehicle.gun.yaw_rate if vehicle else math.radians(45)
    if pitch_rate is None:
        pitch_rate = vehicle.gun.pitch_rate if vehicle else math.radians(45)
    regular = pb_blob(1, pb_double(1, .1)) + pb_blob(2, pb_double(1, .1))
    factors = (pb_double(1, vehicle.effective_dispersion_factor if vehicle else 1.)
               + pb_double(2, .1) + pb_blob(3, pb_blob(1, regular)))
    aiming_time = config.aiming_time if config else 1.7
    if vehicle:
        aiming_time *= vehicle.effective_aiming_time_factor
    info = (pb_double(1, 0) + pb_double(2, 0) + pb_double(3, yaw_rate)
            + pb_double(4, pitch_rate)
            + pb_double(5, aiming_time) + pb_blob(6, factors))
    return avatar_method(36, packed_blob(info))


def period_message(period, seconds=600, winner=0, battle_seconds=600, *, finish_reason=None):
    value = (pb_int(1, period) + b"\x11" + struct.pack("<d", seconds)
             + pb_int(3, battle_seconds) + pb_int(5, winner))
    prefix = b""
    if period == 4:
        # Field4 makes the native PeriodInfo consume winner and finish reason.
        reason = FINISH_REASONS.get(finish_reason, 1)
        value += pb_int(4, 1) + pb_int(6, reason)
        # Avatar4 stores RoundFinishedInfo before Period4 starts the native
        # AfterRoundFinishManager. Without it the client immediately leaves.
        prefix = avatar_method(4, struct.pack("<bB", winner, reason))
    return prefix + arena_update(3, pb_blob(3, value))


def base_points_message(team, points, blocked=False, base_id=0):
    # Pinned UpdateArena.proto, BasePoints field8. owning_team is the
    # defending side: ClientArena maps its progress to the opposite attacker.
    row = (pb_int(1, 3 - team) + pb_int(2, base_id)
           + pb_int(3, points) + pb_int(4, int(blocked)))
    return arena_update(8, pb_blob(8, row))


def observed_status_message(entity_id, observed):
    # UpdateArena::OBSERVED_STATUS (16), protobuf field 15. The pinned
    # ClientArena maps encoded observation type 8 to internal type 1.
    row = pb_int(1, entity_id) + pb_int(2, int(observed)) + pb_int(3, 8)
    return arena_update(16, pb_blob(15, row))


def base_capture_messages(arena):
    capture = getattr(arena, 'base_capture', None)
    if capture is None:
        return ()
    points, blocked = capture.view()
    return tuple(base_points_message(team, points[team - 1], blocked, capture.point.base_id)
                 for team in (1, 2))


def supremacy_messages(arena, player, state=None, previous=None):
    supremacy = getattr(arena, 'supremacy', None)
    if supremacy is None:
        return ()
    scores, statuses = supremacy.state() if state is None else state
    messages = []
    old_statuses = {row[0]: row for row in previous[1]} if previous is not None else {}
    for ident, owner, invader, progress, blocked, members in statuses:
        old = old_statuses.get(ident)
        if (old is not None and old[:5] == (ident, owner, invader, progress, blocked)
                and (player.vehicle_id in old[5]) == (player.vehicle_id in members)):
            continue
        row = (pb_int(1, ident) + pb_int(2, owner) + pb_int(3, invader)
               + pb_int(4, progress) + pb_int(5, int(blocked))
               + pb_int(6, int(player.vehicle_id in members)))
        messages.append(arena_update(12, pb_blob(11, row)))
    messages.extend(team_points_message(team, scores[team-1])
                    for team in (1, 2)
                    if previous is None or previous[0][team-1] != scores[team-1])
    return tuple(messages)


def viewer_team(arena, player, team):
    """Translate a simulation faction to the two sides the Blitz UI accepts."""
    if team and getattr(arena, 'battle_mode', None) == 'sense_leakage':
        return 1 if team == player.team else 2
    return team


def tied_ffa_side(kills, scores):
    """Blitz winner side for a viewer when multiple players share first place."""
    return 2 if any(score > kills for score in scores) else 0


def viewer_winner(arena, player, winner):
    if winner == 0 and getattr(arena, 'battle_mode', None) == 'sense_leakage':
        return tied_ffa_side(arena.vehicles[player.vehicle_id].kills,
                             (vehicle.kills for vehicle in arena.vehicles.values()))
    return viewer_team(arena, player, winner)


def team_kill_score(arena, player):
    totals = [0, 0]
    if (football := getattr(arena, 'football_rules', None)) is not None:
        totals = [football.score[player.team], football.score[3 - player.team]]
    elif getattr(arena, 'battle_mode', None) == 'sense_leakage':
        totals = [arena.vehicles[player.vehicle_id].kills,
                  max((v.kills for v in arena.vehicles.values() if v.team != player.team), default=0)]
    elif getattr(arena, 'proving_ground', None):
        totals = [arena.proving_ground.score[player.team], arena.proving_ground.score[3 - player.team]]
    else:
        for vehicle in arena.vehicles.values():
            totals[vehicle.team != player.team] += vehicle.kills
    # Avatar37 vector sentinel for the Solbreaker HUD. Supremacy retains its
    # native capture points, which are independent of the kill totals.
    return b'\x13' + variable8(96, b'\x04TFS1FRAG' + struct.pack('<II', *totals) + b'\0')


def team_points_message(team, score):
    return arena_update(13, pb_blob(12, pb_int(1, team) + pb_int(2, score)))


SOUND_ENEMY_SIGHTED = 2
SOUND_PLAYER_SIGHTED = 3
VOICE_ENEMY_FIRE_STARTED = 0x21
VOICE_ENEMY_KILLED = 0x22
VOICE_TRACK_DESTROYED = 0x4f


def crew_voice_message(cue):
    # Avatar37 routes cues to the pinned client's existing battle sound queue.
    return b'\x13' + variable8(96, b'\x03TFS1VOIC' + struct.pack('<I', cue) + b'\0')


_SUPPRESSED_BATTLE_HINTS = (
    'armor_highlight_fast_hint',
    'armor_highlight_hint',
    'back_to_garage',
    'camera_hint',
    'exit_sniper_mode_hint',
    'movement_hint',
    'player_armor_hint',
    'player_spotted_hint',
    'repair_hint',
    'shell_select_hint',
    'shoot_hint',
    'sniper_mode_hint',
    'sniper_mode_hint_repeat',
    'stay_close_to_the_team_hint',
    'victory_hint',
)


def battle_hints_message():
    """Refresh the native battle HUD after its visibility bindings are ready.

    Avatar48 operation 23 selects UpdateArena.battle_hints_info (field 20).
    The pinned client's ClientArena listener recalculates visibility aspect 15
    from this update. Report a veteran roundNum and exhausted HintsDiary so
    newbie battle hints (shells, armor, repair, back-to-garage, etc.) stay off.
    """
    diary = b''.join(
        pb_blob(1, pb_blob(1, key.encode('ascii')) + pb_int(2, 999))
        for key in _SUPPRESSED_BATTLE_HINTS
    ) + pb_int(2, 1)
    return arena_update(23, pb_blob(20, pb_int(1, 1000) + pb_blob(2, diary)))


def battle_chat_config():
    """Enable team, arena, training, quick and postmortem chat."""
    return arena_update(25, pb_blob(22, b''.join(pb_int(field, 1) for field in (1, 3, 5, 6, 7))))


# Arena and results IDs, never hangar queues. In particular, queue 42
# routes to the stadium, while only Gravitizing sends 42 in CreateAvatar.
# Supremacy uses the map's gameplay flag.
BATTLE_CLIENT_MODES = {
    'encounter': 1, 'sense_leakage': 21, gravity.MODE: gravity.CLIENT_GAME_MODE,
    uprising.GRAVITIZING: uprising.GRAVITIZING_CLIENT_MODE,
    big_boss.MODE: big_boss.CLIENT_GAME_MODE,
    mad_games.MODE: mad_games.CLIENT_GAME_MODE,
    uprising.MODE: uprising.CLIENT_GAME_MODE,
}


def initial_messages(arena, player):
    boss = getattr(arena, 'big_boss', None)
    arcade = getattr(arena, 'mad_games_mode', False)
    resurrection = getattr(arena, 'uprising', None)
    game_mode = BATTLE_CLIENT_MODES.get(getattr(arena, 'battle_mode', None), 2)
    lives = 1
    if boss is not None:
        game_mode = big_boss.CLIENT_GAME_MODE
        lives = boss.lives.get(player.vehicle_id, 1)
    elif arcade:
        game_mode = mad_games.CLIENT_GAME_MODE
    elif resurrection is not None:
        game_mode = BATTLE_CLIENT_MODES[resurrection.mode]
        lives = resurrection.remaining(player.vehicle_id)
    result = create_avatar({'nickname':player.nickname},player.avatar_id,arena.unique_id,
                           getattr(arena,'client_map_id',getattr(arena,'map_id',6)),
                           game_mode=game_mode,
                           observer_mode=getattr(player, 'observer_mode', 0))
    abilities = ()
    if boss is not None:
        abilities = tuple((compact_id, 0) for compact_id in boss.abilities(player.vehicle_id))
    enemy_reload = (getattr(player, 'observer_mode', 0) == 2
                    or (resurrection is not None and resurrection.has(player.vehicle_id, uprising.ENEMY_RELOAD)))
    if getattr(arena, 'battle_mode', None) == 'sense_leakage':
        lives = 2  # The native spectator waits for another life after each kill.
    result += create_avatar_cell(arena.space_id, viewer_team(arena, player, player.team), future_respawns(lives), abilities,
                                 enemy_reload=enemy_reload)
    if getattr(arena, 'battle_mode', None) == 'sense_leakage':
        # The prepared client's virtual mode uses the stock combined effect
        # registry. The normal FFA battle and results UI keep game mode 21.
        result += arena_update(18, pb_blob(17, pb_blob(5, b'virtual') + pb_blob(8, b'arcade')))
    elif boss is not None:
        # The pinned client selects the BossMode HUD and effect handlers from
        # GameModeData.gameplayBehavior when constructing the battle UI.
        mode = pb_int(4, big_boss.LIVES) + pb_blob(5, b'bossmode') + pb_blob(7, b'bossmode')
        if boss.tickets:
            mode += pb_int(10, big_boss.TICKETS) + pb_int(11, big_boss.TICKETS)
        result += arena_update(18, pb_blob(17, mode))
    elif resurrection is not None:
        # Avatar48, op 18, GameModeData. Mode 42 selects Hellgames HUD
        # and respawns, with its own item catalog and map capability flags.
        name = b'gravitizing' if resurrection.gravitizing else uprising.CLIENT_GAMEPLAY
        mode = (pb_int(4, future_respawns(uprising.STARTING_LIVES)) + pb_blob(5, name)
                + pb_blob(7, uprising.CLIENT_GAMEPLAY) + pb_blob(8, name))
        if resurrection.gravitizing:
            mode += pb_int(9, 1) + pb_int(10, 300) + pb_int(11, 1000) + pb_int(12, 1)
        else:
            mode += pb_int(12, arena.base_capture is not None)
        result += arena_update(18, pb_blob(17, mode))
    elif getattr(arena, 'gravity_mode', False):
        mode = (pb_blob(5, b'Lunar') + pb_blob(7, b'lunar') + pb_blob(8, b'lunar')
                + pb_int(9, arena.supremacy is not None) + pb_int(12, arena.base_capture is not None))
        result += arena_update(18, pb_blob(17, mode))
    elif arcade:
        # Native mode table 0x7088a1 maps arcade to 8. GameModeData's
        # gameplayBehaviour and arcadeAbilities identify the effect rules.
        arcade_name = mad_games.CLIENT_GAMEPLAY
        mode = (pb_blob(5, arcade_name) + pb_blob(7, arcade_name) + pb_blob(8, arcade_name)
                + pb_int(9, arena.supremacy is not None) + pb_int(12, arena.base_capture is not None))
        result += arena_update(18, pb_blob(17, mode))
    return result


def destructible_state(arena):
    assets = arena.world.assets.destructibles
    state = DestructibleState((key for key in assets if key >= 0),entity_base=arena.entity_base+300,
                             alias_base=len(arena.vehicles))
    for key,(yaw,angle) in arena.destructions.items():
        state.destroy(assets[key],yaw,angle)
    return state


def module_snapshot(arena, vehicle):
    """(critical, destroyed) module IDs; arenas without module state are healthy."""
    state = getattr(arena,'module_state',None)
    return state(vehicle) if state else ((),())


def present_vehicles(arena, player=None, *, include_phased=False):
    slots = getattr(arena, 'practice_slots', ())
    timeline = getattr(arena, 'time_stop', None)
    hidden = timeline.entity if not include_phased and timeline is not None and (
        player is None or player.account_id != timeline.account) else None
    for alias, vehicle in enumerate(arena.vehicles.values()):
        if vehicle.entity_id != hidden and (
                vehicle.entity_id not in slots or vehicle.entity_id in arena.practice_spawned):
            yield alias, vehicle


def battle_nickname(arena, vehicle):
    boss = getattr(arena, 'big_boss', None)
    return '★ ' + vehicle.nickname if boss is not None and vehicle.entity_id in boss.bosses else vehicle.nickname


def boss_role_message(entity_id, role=None, level=0, progress=(0, 0)):
    # BossmodeData stores the role in the low nibble (1 = boss). Its high
    # nibble is the role level, unused for bosses.
    value = 1 if role is None else big_boss.ROLE_HUD[role] | ((level+1) << 4)
    current, required = progress
    info = pb_int(1, entity_id) + pb_int(2, value)
    if required:
        info += pb_int(3, current) + pb_int(4, required)
    return arena_update(24, pb_blob(21, info))


def future_respawns(lives):
    return max(0, lives - 1)


def boss_lives_message(lives):
    # Private Avatar property 20 (respawnsLeft). The native HUD shows one
    # heart for the current tank, with additional hearts for future spawns.
    return b'\x13\xb2' + bytes([future_respawns(lives)])


def gravitizing_team_lives(arena, team):
    # Avatar48 op 21 is the team's remaining lives, including vehicles
    # waiting for a respawn. The private heart counter is a separate field.
    lives = arena.uprising_team_lives(team)
    row = pb_int(1, team) + (pb_int(2, lives) if lives else b'')
    return arena_update(21, pb_blob(18, row))


def uprising_elixir_message(balance):
    # Private Avatar property 19 dispatches to the uint16 battlePoints slot
    # at Avatar+0xea (0x16aa310).
    return b'\x13\xb1' + struct.pack('<H', balance)


def uprising_respawn_time_message(seconds):
    # Private Avatar property 22, timeRespawnLeft (Avatar+0xfc).
    return b'\x13\xb4' + struct.pack('<f', seconds)


def enemy_reload_visibility_message(enabled):
    # Private Avatar property 23, canSeeEnemyReload (Avatar+0x100).
    return b'\x13\xb5' + bytes([enabled])


def uprising_offers_message(offers):
    # Private Avatar property 21, a vector of (compact item ID, status).
    return b'\x13' + variable8(158 + 21, boss_ability_cards(offers))


def uprising_wait_respawn_message(entity, killer):
    # ClientArena::OnVehicleWaitRespawn 0x161eec0 consumes VehicleKilled,
    # the same pair of vehicle IDs as the regular death update.
    return arena_update(19, pb_blob(6, pb_int(1, entity) + pb_int(2, killer)))


def boss_role_messages(arena):
    boss = arena.big_boss
    return tuple(boss_role_message(entity_id, boss.roles.get(entity_id), boss.levels.get(entity_id, 0),
                                   boss.role_progress(entity_id, arena.vehicles[entity_id].max_health))
                 for entity_id in sorted(arena.vehicles))


def _is_concealed(player, vehicle):
    if player is not None and getattr(player, 'observer_mode', 0) == 2:
        return False
    return mad_games.concealed(vehicle, player.team if player is not None else None)


def chameleon_pose(pose):
    # Keep the native entity and roster alias, but place the enemy copy
    # beyond the playable area until real poses are allowed again.
    return replace(pose, position=(-4096., 0., -4096.), yaw=0., pitch=0., roll=0.)


def vehicle_spawn_parts(arena, vehicle, alias, *, pose=None, health=None, viewer=None):
    pose = vehicle.pose if pose is None else pose
    critical, destroyed = module_snapshot(arena, vehicle)
    entity = vehicle_wire_id(arena, vehicle.entity_id)
    # Entity creation reads yaw/pitch/roll, detailed movement roll/pitch/yaw.
    yield create_vehicle({'nickname':battle_nickname(arena, vehicle)}, vehicle.descriptor, pose.position,
        vehicle.health if health is None else health, entity,
        viewer_team(arena, viewer, vehicle.team) if viewer is not None else vehicle.team, alias,
        (pose.yaw,pose.pitch,pose.roll),
        vehicle.max_health, vehicle.definition.optional_devices if vehicle.definition else (),
        critical, destroyed, gun_angles=vehicle.gun.packed(),
        # The client's particle tree is still being built for new entities.
        # Apply the boss aura at battle start or in the reconnect snapshot.
        state_modifiers=tuple(modifier for modifier in getattr(arena, 'state_modifiers', lambda _: ())(vehicle)
                              if modifier not in (big_boss.BOSS_AURA_MODIFIER, big_boss.SUPPLY_AURA_MODIFIER)),
        hit_marks=() if (viewer is not None and _is_concealed(viewer, vehicle))
        else tuple(getattr(vehicle, 'hit_marks', ())))
    armor_state = movable_armor_states_message(vehicle, entity_id=entity)
    if armor_state:
        # Dynamic property16 is applied only after the Vehicle exists.
        yield armor_state
    boss = getattr(arena, 'big_boss', None)
    resurrection = getattr(arena, 'uprising', None)
    if boss:
        effects = boss.vehicle_effects(vehicle.entity_id)
    elif resurrection is not None:
        effects = resurrection.vehicle_effects(vehicle.entity_id)
        if not resurrection.gravitizing and vehicle.entity_id in resurrection.curses and pose is vehicle.pose:
            yield uprising_effect_message(resurrection, vehicle.entity_id, resurrection.curse.compact_id, 0)
        if pose is vehicle.pose and vehicle.mad_cloaked:
            if cloak := uprising.active_cloak(vehicle, arena.simulation_time):
                yield uprising_effect_message(resurrection, entity, cloak.compact_id, 1)
    else:
        effects = mad_games.irradiation_effects(
            getattr(arena, 'mad_irradiated', {}).get(vehicle.entity_id))
    if getattr(arena, 'sense_abilities', None) is not None:
        effects = _sense_effects(arena, vehicle.entity_id)
        hell = uprising.effects(arena)
        if hell is not None and vehicle.entity_id in hell.curses and pose is vehicle.pose:
            yield provision_effect_message(entity, uprising.CURSE.compact_id)
    if effects:
        yield vehicle_client_effects_message(arena, entity, effects)


def spawn_message_parts(arena, player, *, include_owner_state=True):
    """Complete wire units; native Mercury cannot split an element header."""
    participants = participant_ids((v.entity_id,v.account_id) for v in arena.vehicles.values())
    observer_mode = getattr(player, 'observer_mode', 0)
    observer_entities = getattr(arena, 'observer_entities', ())
    present = tuple(present_vehicles(arena, player, include_phased=True))
    rows = b''.join(pb_blob(1,vehicle_info(vehicle_wire_id(arena, v.entity_id),battle_nickname(arena,v),viewer_team(arena, player, v.team),participants[v.entity_id],v.descriptor,
                                         alive=(v.entity_id not in observer_entities) and (
                                             v.alive or ((getattr(arena, 'unlimited_lives', False)
                                                          or getattr(arena, 'uprising', None) is not None)
                                                         and v.entity_id in arena.respawn_at)),
                                         camouflage=v.camouflage,
                                         custom_set=getattr(v, 'custom_set', 0),
                                         observer_mode=(arena.players[v.account_id].observer_mode
                                                        if v.account_id in arena.players else 0)))
                    for _,v in present)
    stats = b''.join(pb_blob(1,pb_int(1,vehicle_wire_id(arena, v.entity_id))+pb_int(2,v.kills)) for _,v in present)
    watch_vid = player.vehicle_id
    if observer_mode:
        candidates = [vehicle_wire_id(arena, v.entity_id) for _, v in present
                      if v.entity_id not in observer_entities and v.alive]
        if candidates:
            watch_vid = random.choice(candidates)
    parts = [arena_update(1,pb_blob(1,rows)),arena_update(4,pb_blob(4,stats)),
             b'\x13\xa7'+struct.pack('<I',player.vehicle_id)]
    boss = getattr(arena, 'big_boss', None)
    if boss is not None:
        parts.extend(team_points_message(team, score) for team, score in enumerate(boss.tickets, 1))
    elif getattr(arena, 'battle_mode', None) == uprising.GRAVITIZING:
        parts.extend(gravitizing_team_lives(arena, team) for team in (1, 2))
    elif getattr(arena, 'unlimited_lives', False) and arena.supremacy is None:
        parts.append(team_kill_score(arena, player))
    for alias,v in present:
        hidden = _is_concealed(player, v)
        health = 0 if v.entity_id in observer_entities else _observer_health(arena, player, v)
        pose = (chameleon_pose(v.pose)
                if (v.entity_id in observer_entities or hidden) else None)
        parts.extend(vehicle_spawn_parts(arena, v, alias, health=health, viewer=player, pose=pose))
    for parent, turret in getattr(arena, 'ram_turrets', {}).items():
        parts.append(detached_turret_message(turret, vehicle_wire_id(arena, parent), arena.simulation_time))
    if observer_mode == 2 and watch_vid != player.vehicle_id:
        # Avatar method 6 (decoder 0x16a847f) binds the observed VehicleInstance and
        # sets AvatarGameLogic+0x618. The target must already exist. Keep the
        # observer's own ID and entity for the separate world-ready gate.
        parts.append(avatar_method(6, struct.pack('<I', watch_vid)))
    parts.append(b'\x14'+struct.pack('<III6f',player.avatar_id,arena.space_id,watch_vid,0,0,0,0,0,0))
    if observer_mode == 1:
        parts.append(arena_update(6, pb_blob(6, pb_int(1, player.vehicle_id) + pb_int(2, 0))))
    if boss is not None:
        parts.extend(boss_role_messages(arena))
    own = arena.vehicles[player.vehicle_id]
    # Send after the vehicle/control binding. An earlier Avatar snapshot
    # can be lost when the client initializes the battle screen.
    if magazine := magazine_hud_message(own, own.clip):
        parts.append(magazine)
    if getattr(arena, 'battle_mode', None) == 'sense_leakage':
        parts.append(sandbox_advertisement(arena, account_id=player.account_id))
        parts.append(ability_slot_snapshot(arena, own) if own.alive else clear_ability_slots(arena))
        parts.extend(_sense_item_snapshot(arena, player, vehicle) for _, vehicle in present)
    if (media := getattr(arena, 'sense_media', None)) is not None:
        parts.extend(media.snapshot(arena, player, vehicle_wire_id))
    if own.mad_observation_warning:
        parts.append(observed_status_message(own.entity_id, True))
    # Creation/public vectors do not establish the owner's private crew
    # Health objects. Replay only that owner's wounds after control is set.
    for person in (getattr(arena, 'injured_crew', lambda vehicle: ())(own) if include_owner_state else ()):
        parts.append(module_damage_message(own.entity_id, 0, person.spec.extra_health_index))
    if arena.world:
        parts.extend(destructible_state(arena).spawn_parts())
    return tuple(parts)


def _sense_intro_draw(arena, player, actor):
    remaining = getattr(player, 'sense_intro_until', 0.) - arena.simulation_time
    if remaining <= 0. or not actor.alive:
        return b''
    ids = tuple(spec.ident for spec in ability_specs(arena, actor))
    return (sense_draw_message(arena, actor.generation, ids, min(remaining, INTRO_SECONDS), intro=True)
            if len(ids) == 5 else b'')


def _sense_item_snapshot(arena, player, vehicle):
    equipment = getattr(arena, 'sense_equipment', None)
    if equipment is None or mad_games.concealed(vehicle, player.team):
        return b''
    state = equipment.snapshot(vehicle, arena.simulation_time)
    if state is None:
        return b''
    return sense_item_message(arena, vehicle_wire_id(arena, vehicle.entity_id), state,
                              own=player.vehicle_id == vehicle.entity_id)


def _observer_health(arena, player, vehicle):
    effects = uprising.effects(arena)
    # Gravitizing uses native modifier 88, including during reconnect.
    if (effects is not None and not effects.gravitizing and vehicle.team != player.team
            and uprising.active(vehicle, uprising.PLAY_DEAD, arena.simulation_time)):
        return 0
    return vehicle.health


def spawn_batches(arena, player, limit=900, *, include_owner_state=True):
    """Coalesce whole units; an oversized payload keeps its own fragment group."""
    if type(limit) is not int or limit<=0:
        raise ValueError('Spawn batch limit must be a positive integer')
    batches = []
    pending = bytearray()
    for part in spawn_message_parts(arena,player,include_owner_state=include_owner_state):
        if pending and len(pending)+len(part)>limit:
            batches.append(bytes(pending))
            pending.clear()
        if len(part)>limit:
            batches.append(part)
        else:
            pending.extend(part)
    if pending:
        batches.append(bytes(pending))
    return tuple(batches)


def _ammo_rows(counts, selected, ammo, clip):
    return b''.join(avatar_method(17, struct.pack('<BIHBhh', 10, shell,
        ammo if shell == selected else count, clip if shell == selected else 0, 0, 0))
        for shell, count in counts)


def ammo_message(vehicle):
    counts = vehicle.ammo_by_shell or {vehicle.shell_id:vehicle.ammo}
    return (_ammo_rows(counts.items(), vehicle.shell_id, vehicle.ammo, vehicle.clip)
            + magazine_hud_message(vehicle, vehicle.clip))


def _can_view_reload(arena, player, vehicle):
    if (vehicle.entity_id in getattr(arena, 'practice_slots', ())
            and vehicle.entity_id not in arena.practice_spawned):
        return False
    if vehicle.entity_id == player.vehicle_id:
        return False
    if getattr(player, 'observer_mode', 0) == 2:
        return vehicle.alive
    if vehicle.team == player.team:
        return True
    state = uprising.effects(arena)
    return (state is not None and vehicle.alive and not _is_concealed(player, vehicle)
            and state.has(player.vehicle_id, uprising.ENEMY_RELOAD)
            and not uprising.active(vehicle, uprising.PLAY_DEAD, arena.simulation_time))


def allied_reload_message(arena, player, vehicle):
    """Public UpdateArena15 for a visible reload marker.

    Avatar12 updates the recipient's private gun regardless of its entity ID.
    UpdateArena opcodes 15=RELOAD_TIME, 14=PLAYER_NAME.
    The protobuf oneof field is14; ReloadTimeUpdate carries vehicle_id1, reload_state2,
    time_left3(float) and clip_size_left4 for team-panel/marker consumers.
    A pump with usable rounds is ready while its spare round is refilling.
    """
    if not _can_view_reload(arena, player, vehicle):
        return b''
    now = arena.simulation_time
    remaining = max(0., vehicle.reload_at-now) if vehicle.reload_at else 0.
    if remaining:
        state, value = 4, remaining
    elif vehicle.clip == 0 and vehicle.pump_times and vehicle.pump_at > now:
        state, value = 6, vehicle.pump_at-now
    else:
        state, value = 0, 0.
    entity = vehicle_wire_id(arena, vehicle.entity_id)
    row = (pb_int(1,entity) + pb_int(2,state)
           + varint((3 << 3) | 5) + struct.pack('<f',value) + pb_int(4,vehicle.clip))
    return arena_update(15,pb_blob(14,pb_blob(1,row)))


def _allied_reload_parts(arena, player):
    return tuple(allied_reload_message(arena,player,vehicle)
                 for _,vehicle in sorted(arena.vehicles.items())
                 if _can_view_reload(arena, player, vehicle))


def gun_reload_configuration(vehicle, *, full_reload_factor=None):
    """Avatar35 for pump guns only; b'' for ordinary guns.

    Decoder177de68: u32 (ignored by the own handler), floatA, floatB and a BW
    array<float> (u8 count below255). Handler18469e0 -> VehicleGun1bc0f10
    stores A at+50, B at+54 (primary nominal reload) and the vector at+58.
    A's meaning is unproved; the full reload is a provisional choice.
    """
    weapon = vehicle.definition.weapon if vehicle.definition else None
    times = getattr(weapon, 'pump_reload_times', ())
    if not times:
        return b''
    factor = vehicle.reload_speed_factor
    if full_reload_factor is None:
        # Preserve the original direct-call contract: before rack state exists,
        # full reload and pump work follow the vehicle's active boost rate.
        full_reload_factor = factor
    if (isinstance(full_reload_factor, bool) or not isinstance(full_reload_factor, (int, float))
            or not math.isfinite(full_reload_factor) or full_reload_factor <= 0):
        raise ValueError('Invalid full reload factor')
    # Rack damage changes full magazine/replenishment work only. The interval
    # stays on its existing boost/NewAutoloader timing path.
    values = (weapon.reload/full_reload_factor, weapon.interval/factor*vehicle.interval_factor,
              *(t/full_reload_factor for t in times))
    if vehicle.sandbox_fast_reload:
        values = (reload_limit(vehicle),) * len(values)
    return _gun_reload_config(vehicle.entity_id, values)


def _gun_reload_config(entity, values):
    count = len(values)-2
    if count > 254 or not all(math.isfinite(v) and v > 0 for v in values):
        raise ValueError('Invalid pump reload configuration')
    return avatar_method(35, struct.pack('<I2fB', entity, *values[:2], count)
                         + struct.pack(f'<{count}f', *values[2:]))


def consumable_message(compact_id, state, remaining=0, total=0):
    # Avatar17 / 0x16a759a -> updateVehicleAmmo. Kind11 is equipment;
    # slot state: 1 ready, 2 active, 3 cooldown. Durations are signed seconds.
    return avatar_method(17, struct.pack('<BIHBhh', 11, compact_id, 1 if compact_id else 0,
                                        state, remaining, total))


def provision_messages(vehicle):
    """Owner-only passive equipment slots for the native Tab HUD."""
    # Avatar17 kind13 dispatches to the provision panel. Full CDs use
    # common nation 15. CD0 advances the separate provision slot cursor
    # (0x173c58e), so keep gaps. Raw XML ID0 is a real provision.
    provisions = tuple(getattr(vehicle.definition, 'provisions', ()))
    messages = []
    for ident in provisions:
        installed = int(ident is not None)
        compact_id = (ident << 8) | 0xfd if installed else 0
        messages.append(avatar_method(17, struct.pack('<BIHBhh', 13, compact_id,
                                                      installed, installed, 0, 0)))
    return tuple(messages)


def mad_games_passive_message(vehicle):
    ident = mad_games.PASSIVE_PROVISIONS.get(getattr(vehicle, 'mad_passive', None))
    if ident is None:
        return b''
    # Ability provisions use the separate AbilitiesStatusPanel above the HP
    # bar. They share the native slot cursor with active abilities.
    compact_id = (ident << 8) | 0xfd
    return _passive_ability_message(compact_id)


def _passive_ability_message(compact_id):
    return avatar_method(17, struct.pack('<BIHBhh', 13, compact_id, 1, 1, 0, 0))


def uprising_passive_message(state, entity):
    passives = state.catalog if state.gravitizing else (uprising.ENEMY_RELOAD, uprising.DUPLET, uprising.GHOST)
    return b''.join(_passive_ability_message(upgrade.compact_id)
                    for upgrade in passives if not upgrade.cooldown and state.has(entity, upgrade))


def uprising_shot_upgrade_messages(state, entity, now):
    seconds = int if state.gravitizing else math.ceil
    return b''.join(consumable_message(compact_id, COOLDOWN if remaining else READY,
                                       seconds(remaining), seconds(total))
                    for compact_id, remaining, total in state.shot_upgrade_statuses(entity, now))


def active_equipment_message(arena, vehicle, equipment=None, *, entity_id=None):
    """Vehicle public property10: timed equipment indicators for every observer.

    The UI uses BW gameTime (0x16863e0 -> 0x2847760). In 11.22 the table at
    0x53d6d6..0x53d81d pairs a public indicator byte with its script ID.
    For example, NewAutoloader maps 29 to 63 (0x53d7b0), TungstenTip maps
    45 to 105 (0x53d7dc) and Respawn Moonwalk maps 40 to 94 (0x53d78f).
    The indicator consumer removes the previous value before checking for
    ACTIVE (2) at 0x1cb4f83..0x1cb4f8e, so COOLDOWN (3) stops it.
    """
    public_ids = {18: 9, 14: 10, 80: 189, 29: 63, 45: 105, 27: 61,
                  33: 66, 28: 62, 73: 169, 21: 49, 22: 53, 23: 54, 24: 55, 25: 57, 26: 58,
                  uprising.RESPAWN_CLOAK.ident: 94, 75: mad_games.REFLECTOR_MODIFIER}
    combined = getattr(arena, 'battle_mode', None) == uprising.GRAVITIZING
    if combined:
        public_ids.update(uprising.GRAVITIZING_INDICATORS)
    entries = []
    if equipment is None:
        equipment = tuple(row for row in arena.equipment_state(vehicle) if row[1] == ACTIVE)
    for ident,state,started,duration in equipment:
        # Custom active consumables without a dedicated public property-10
        # indicator in 11.22 (e.g. Tandem Salvo id=32) have an owner slot only.
        if ident not in public_ids:
            continue
        # Public effects stop on COOLDOWN, even when the owning slot can
        # already return to READY under the sandbox cooldown limit.
        state = ACTIVE if state == ACTIVE else COOLDOWN
        if state != ACTIVE and not (combined and ident in uprising.GRAVITIZING_INDICATORS):
            duration = 0.
        entries.append(struct.pack('<BBdf', public_ids[ident], state, started-arena.epoch, duration))
    payload = bytes([len(entries)]) + b''.join(entries)
    # Dynamic entity properties have a VARIABLE8 header outside createEntity.
    entity = vehicle_wire_id(arena, vehicle.entity_id) if entity_id is None else entity_id
    return b'\x12' + struct.pack('<I', entity) + variable8(168, payload)


def armor_states_message(entity_id, states):
    """Encode a complete Vehicle ``armorsStates`` property-16 snapshot.

    The pinned Vehicle reader consumes a BigWorld dynamic property with kind
    174 (property 16).  Its value is an array of ``<u16 state_id, u16
    enabled>`` records.  The array length uses the same compact count form as
    a packed blob: one byte below 255, otherwise ``0xff`` plus a little-endian
    24-bit count.  This is deliberately just a wire encoder: it does not
    select states, mutate a vehicle, or opt any vehicle into movable armor.
    """
    if type(entity_id) is not int or not 0 < entity_id <= 0xffffffff:
        raise ValueError('Invalid armor-state entity ID')
    try:
        rows = tuple(states)
    except TypeError as exc:
        raise ValueError('Armor states must be iterable') from exc
    count = len(rows)
    if count > 0xffffff:
        raise ValueError('Armor-state count exceeds 24-bit wire limit')
    payload = bytearray(bytes([count]) if count < 255
                        else b'\xff' + count.to_bytes(3, 'little'))
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) != 2:
            raise ValueError('Armor state must be an (ID, enabled) pair')
        state_id, enabled = row
        if (type(state_id) is not int or not 0 <= state_id <= 0xffff
                or type(enabled) is not int or enabled not in (0, 1)):
            raise ValueError('Invalid armor state')
        payload += struct.pack('<HH', state_id, enabled)
    return b'\x12' + struct.pack('<I', entity_id) + variable8(174, bytes(payload))


def movable_armor_states_message(vehicle, states=None, *, entity_id=None):
    """Return property16 only for a vehicle with an explicit armor snapshot.

    ``MovableArmorStateSnapshot`` keeps bool flags for collision validation,
    whereas the verified BigWorld value is a u16 flag.  Convert at this
    serialization boundary without relaxing ``armor_states_message``'s public
    wire validation.  ``states`` lets an immutable Arena event replay the
    observed transition instead of accidentally serializing later live state.
    """
    snapshot = getattr(vehicle, 'movable_armor_state', None) if states is None else states
    if snapshot is None:
        return b''
    rows = getattr(snapshot, 'states', snapshot)
    try:
        rows = tuple((ident, int(enabled)) for ident, enabled in rows)
    except (TypeError, ValueError) as exc:
        raise ValueError('Invalid movable armor state snapshot') from exc
    return armor_states_message(vehicle.entity_id if entity_id is None else entity_id, rows)


TRACK_DEVICES = (34, 35)  # left/right; RO mapping proves index == XML type
ENGINE_DEVICE = 31  # engineHealth
AMMO_RACK_DEVICE = 32  # ammoBayHealth
FUEL_TANK_DEVICE = 33  # fuelTankHealth: zero HP still uses the orange marker
GUN_DEVICE = 36  # gunHealth; native 0x83ff90/0x83ffd0/0x840220 branches are generic
# commander/driver/gunner1/2/loader1/2 Health. Native probes verified the damage
# info reason0 marker and reason19 healing for every listed extra. Geometry
# remains the separate authority for whether a person can be hit in simulation.
CREW_DEVICES = (39, 40, 41, 42, 43, 44)
MODULE_DEVICES = (ENGINE_DEVICE, AMMO_RACK_DEVICE, FUEL_TANK_DEVICE, *TRACK_DEVICES, GUN_DEVICE,
                  *CREW_DEVICES)
# 0/1: silent reconnect snapshots; 4/5: shot critical/destroyed;
# 6/7: fire critical/destroyed; 8/9: fire started; 12/13: ramming;
# 14/15: world collision; 18: autorepair to critical; 19: full repair;
# 28/29: fire extinguished/started banner; 32: fire stopped.
MODULE_REASONS = (0, 1, 4, 5, 6, 7, 8, 9, 12, 13, 14, 15, 18, 19, 28, 29, 32)


def _visible_modifiers(arena, player, vehicle, modifiers=None, *, hidden=None):
    if modifiers is None:
        modifiers = arena.state_modifiers(vehicle)
    if big_boss.SUPPLY_AURA_MODIFIER in modifiers:
        if hidden is None:
            hidden = _is_concealed(player, vehicle)
        if hidden:
            return tuple(modifier for modifier in modifiers if modifier != big_boss.SUPPLY_AURA_MODIFIER)
    return modifiers


def state_modifiers_message(entity_id, modifiers):
    """Full Vehicle publicStateModifiers snapshot (property7), not device HP.

    The Vehicle state modifiers setter starts/stops extras by set
    difference. Extra4 is Fire; TrackHealthEntityExtra34/35 uses the same
    start/stop path for its left/right 3D torn-track visual. The transport is
    a set though BigWorld encodes a vector<u8>, so redundant IDs are removed.
    This message supplies no ignition, damage, repair timer or consumable use.
    Callers must preserve every active modifier in the complete snapshot.
    """
    modifiers = tuple(dict.fromkeys(modifiers))
    return b'\x12' + struct.pack('<I', entity_id) + variable8(165, device_vector(modifiers))


def uprising_rewind_effect_message(entity_id, modifiers):
    # Native extra 87 plays the one-shot Time_RollBack scene (including
    # its Wwise event) when started and has no stop callback. Keep the
    # existing full property snapshot on both edges.
    return (state_modifiers_message(entity_id, (*modifiers, uprising.REWIND_FX_MODIFIER))
            + state_modifiers_message(entity_id, modifiers))


def module_state_messages(entity_id, critical, destroyed):
    """Vehicle public property8 criticalDevices and property9 destroyedDevices.

    Both are complete snapshots of vector<u8>, sent to every observer.
    """
    return b''.join(b'\x12' + struct.pack('<I', entity_id) + variable8(158 + number, device_vector(devices))
                    for number,devices in ((8, critical), (9, destroyed)))


def module_damage_message(entity_id, reason, extra):
    """Avatar client method 15 (decoder 0x16a7b2e -> showVehicleDamageInfo).

    vehicle u32, reason u8, extraIndex u8, unknown u32=0. Reason18 restores
    the motion visual but keeps the critical UI; reason19 removes DeviceHealth.
    """
    if type(reason) is not int or type(extra) is not int or reason not in MODULE_REASONS or extra not in MODULE_DEVICES:
        raise ValueError('Unsupported module damage info')
    return avatar_method(15, struct.pack('<IBBI', entity_id, reason, extra, 0))


def module_repair_message(entity_id, extra, progress, duration):
    """Avatar19 / MiscStatus7 natural TrackHealth repair tween.

    Decoder 0x16a7693 reads ``<u32,u8,u32,f32>``.  Code7 reaches
    DamagedModules::UpdateModuleRepair: packed bits0..7 select the
    TrackHealth EntityExtra, bits8..15 are completed natural-repair percent,
    and the f32 is the remaining native animation duration in seconds.  The
    controller interpolates the supplied start rectangle to the repaired end
    rectangle; percent 0 starts a full repair tween, while 100 is already at
    that end state.
    """
    if type(entity_id) is not int or not 0 < entity_id <= 0xffffffff:
        raise ValueError('Invalid repair entity ID')
    if type(extra) is not int or extra not in TRACK_DEVICES:
        raise ValueError('Natural repair only supports TrackHealth extras')
    if type(progress) is not int or not 0 <= progress <= 100:
        raise ValueError('Repair progress must be an integer percentage')
    if (isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not math.isfinite(duration) or not 0 < duration <= 3.4e38):
        raise ValueError('Invalid repair duration')
    duration32 = struct.pack('<f', float(duration))
    if struct.unpack('<f', duration32)[0] <= 0:
        # DAVA::Animation divides elapsed time by this f32; reject values
        # that are positive in Python but underflow to zero on the wire.
        raise ValueError('Repair duration underflows native float32')
    return avatar_method(19, struct.pack('<IBI', entity_id, 7,
                                          extra | (progress << 8)) + duration32)


def marker_message(arena, vehicle):
    return gun_marker(*arena.aim_marker(vehicle, arena.simulation_time))


def gun_marker(origin, velocity, dispersion):
    # Avatar24 traces from the muzzle using the unspread shell velocity.
    # The tangent times twice the traced distance gives the circle diameter.
    return avatar_method(24, struct.pack('<7f', *origin, *velocity, dispersion))


def aim_time_message(aiming, aim_factor, progress, *, remaining=None):
    from .aiming import FULL_SETTLE_TIME_CONSTANTS, settling_time
    seconds = ((1.-progress) * FULL_SETTLE_TIME_CONSTANTS * settling_time(aiming, aim_factor)
               if getattr(aiming, 'dispersion_radius', 0.) else 0.)
    if remaining is not None:
        seconds = remaining
    tenths = min(999, math.ceil(max(0.,seconds-1e-6)*10.))
    return b'\x13' + variable8(96, b'\x03TFS1AIMT' + struct.pack('<I', tenths) + b'\0')


def salvo_hud_message(duration_ms):
    return b'\x13' + variable8(96, b'\x03TFS1SLVO' + struct.pack('<I', max(0, int(duration_ms))) + b'\0')


def autocannon_hud_message(indicator):
    return b'\x13' + variable8(96, b'\x03TFS1HEAT' + struct.pack('<I', indicator) + b'\0')


def hydro_hud_message(code):
    return b'\x13' + variable8(96, b'\x03TFS1HDRO' + struct.pack('<I', code) + b'\0')


def magazine_hud_message(vehicle, clip):
    # Only autocannon magazines use the custom HUD; regular clip and
    # autoreloader tanks keep the client's native Shells indicator.
    weapon = getattr(vehicle.definition, 'weapon', None)
    if not (getattr(vehicle, 'autocannon', None) or getattr(weapon, 'heat_per_round', 0.) > 0.):
        return b''
    capacity = (airframe.clip_capacity(vehicle) if getattr(vehicle.definition, 'name', '') == airframe.A10
                else getattr(weapon, 'clip', 1))
    if not 0 <= clip <= capacity <= 255:
        return b''
    return autocannon_hud_message(0x80000000 | capacity << 8 | clip)


# Detailed pose followed by gun and engine properties for the same entity.
_WORLD_MOTION_ROW = struct.Struct('<BI6fBIB2sBIBBB')


def _world_motion_row(entity, pose, gun, engine):
    if len(gun) != 2 or len(engine) != 2:
        return (vehicle_snapshot(entity, pose.position, pose.yaw, pose.pitch, pose.roll)
                + vehicle_property(entity, 2, gun) + vehicle_property(entity, 4, bytes(engine)))
    x, y, z = pose.position
    roll, pitch, yaw = pose.roll, pose.pitch, pose.yaw
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)
            and math.isfinite(roll) and math.isfinite(pitch) and math.isfinite(yaw)):
        raise ValueError('Non-finite vehicle pose')
    accelerator, direction = engine
    return _WORLD_MOTION_ROW.pack(0x15, entity, x, y, z, roll, pitch, yaw,
                                  0x12, entity, 160, gun, 0x12, entity, 162,
                                  accelerator, direction)


def world_motion_messages(arena, frame=None, *, team=None, vehicle_rows=None, observer_both=False):
    """Encode the live vehicles visible to the receiving team."""
    result = bytearray()
    observer_entities = getattr(arena, 'observer_entities', ())
    for _,v in present_vehicles(arena):
        if v.entity_id in observer_entities:
            continue
        if not observer_both and mad_games.concealed(v, team):
            continue
        row = vehicle_rows.get(v.entity_id) if vehicle_rows is not None else None
        if row is None:
            sample = frame.samples[v.entity_id] if frame is not None else None
            pose = sample.pose if sample is not None else v.pose
            gun = sample.gun_packed if sample is not None else v.gun.packed()
            # Property 4 drives power and belt animation independently of velocity.
            engine = sample.engine_mode if sample is not None else v.engine_mode
            row = _world_motion_row(vehicle_wire_id(arena, v.entity_id), pose, gun, engine)
            if vehicle_rows is not None:
                vehicle_rows[v.entity_id] = row
        result += row
    if getattr(arena, 'practice_client_ids', None):
        result += practice_roster_message(arena)
    for turret in getattr(arena, 'ram_turrets', {}).values():
        at = frame.at if frame is not None else arena.simulation_time
        result += vehicle_snapshot(turret.entity, *turret.pose_at(at))
    return bytes(result)


def world_motion_by_team(arena, frame, teams):
    """Build the frame for every interested FFA team in vehicle order."""
    outputs = {team: [] for team in teams}
    if not outputs:
        return outputs
    for _, vehicle in present_vehicles(arena):
        audiences = mad_games.visible_teams(vehicle)
        if audiences is None:
            receivers = outputs.values()
        else:
            receivers = [outputs[team] for team in dict.fromkeys(audiences) if team in outputs]
        if not receivers:
            continue
        entity = vehicle.entity_id
        sample = frame.samples[entity]
        row = _world_motion_row(vehicle_wire_id(arena, entity), sample.pose,
                                sample.gun_packed, sample.engine_mode)
        for receiver in receivers:
            receiver.append(row)
    suffix = practice_roster_message(arena) if getattr(arena, 'practice_client_ids', None) else b''
    turrets = getattr(arena, 'ram_turrets', {})
    if turrets:
        suffix += b''.join(vehicle_snapshot(turret.entity, *turret.pose_at(frame.at))
                           for turret in turrets.values())
    return {team: b''.join(parts) + suffix for team, parts in outputs.items()}


def practice_roster_message(arena):
    from .sandbox import token

    # Keep the legacy marker vector empty. The second vector lists the
    # currently assigned roster IDs so obsolete rows can be hidden.
    roster = tuple(vehicle_wire_id(arena, entity) for entity in arena.practice_numbers)
    payload = b'\x04TFS1DUMY' + struct.pack('<II', token(arena), 0)
    return b'\x13' + variable8(96, payload + bytes([len(roster)])
                               + struct.pack(f'<{len(roster)}I', *roster))


def motion_messages(arena, player, frame=None, *, world_messages=None):
    timeline = getattr(arena, 'time_stop', None)
    if timeline is not None and timeline.account == player.account_id:
        return temporal_motion(arena, player, timeline)
    if world_messages is None:
        world_messages = world_motion_messages(
            arena, frame, team=player.team,
            observer_both=getattr(player, 'observer_mode', 0) == 2)
    result = bytearray(world_messages)
    own = arena.vehicles[player.vehicle_id]
    sample = frame.samples[own.entity_id] if frame is not None else None
    result += b'\x13\xa8'+struct.pack('<f',sample.gun_yaw if sample is not None else own.gun.yaw)
    if frame is None or frame.tick % 3 == 0:
        aiming = getattr(getattr(own, 'definition', None), 'aiming', None) if own.alive else None
        from .aiming import aim_time_remaining
        remaining = sample.aim_remaining if sample is not None else None
        if remaining is None:
            at = frame.at if frame is not None else arena.simulation_time
            remaining = aim_time_remaining(aiming,
                shot_age=None if own.last_shot_at is None else at-own.last_shot_at,
                aim_factor=own.effective_aiming_time_factor, movement_factor=own.gun.movement_dispersion)
        result += aim_time_message(aiming, own.effective_aiming_time_factor, own.gun.aim_progress,
                                   remaining=remaining)
    boss = getattr(arena, 'big_boss', None)
    if boss is not None and (frame is None or frame.tick % 6 == 0):
        from .sandbox import supplier_team_markers
        suppliers = [
            vehicle_wire_id(arena, entity)
            for entity, role in boss.roles.items()
            if role == big_boss.SUPPLIER and entity != own.entity_id
            and (vehicle := arena.vehicles[entity]).team == own.team and vehicle.alive
        ]
        result += supplier_team_markers(arena, suppliers)
    if own.alive:
        if sample is None:
            result += marker_message(arena,own)
        elif sample.marker is not None:
            result += gun_marker(*sample.marker)
    return bytes(result)


def temporal_motion(arena, player, timeline):
    """Frozen target snapshots and fresh owner motion share the normal aliases."""
    result = bytearray()
    present = {v.entity_id for _, v in present_vehicles(arena, player)}
    local = timeline.frame
    for tank in timeline.snapshot.tanks:
        entity = tank.identity.ident
        if entity not in present or not tank.visible:
            continue
        live = local is not None and entity == player.vehicle_id
        pose = local.pose if live else tank.body.pose
        entity = vehicle_wire_id(arena, entity)
        result += vehicle_snapshot(entity, pose.position, pose.yaw, pose.pitch, pose.roll)
        result += vehicle_property(entity, 2, local.gun_packed if live else tank.gun_packed)
        result += vehicle_property(entity, 4, bytes(local.engine_mode if live else (0, 0)))
    if local is not None:
        result += b'\x13\xa8'+struct.pack('<f', local.aim[0])
        if local.marker is not None:
            loadout = timeline.snapshot.gun_loadout
            from .aiming import aim_time_remaining
            remaining = aim_time_remaining(loadout.aiming, shot_age=local.shot_age,
                aim_factor=loadout.aiming_time_factor, movement_factor=local.movement_dispersion)
            result += aim_time_message(loadout.aiming, loadout.aiming_time_factor, local.aim_progress,
                                       remaining=remaining)
            result += gun_marker(*local.marker)
    if getattr(arena, 'practice_client_ids', None):
        result += practice_roster_message(arena)
    return bytes(result)


def time_stop_message(status, position, *, seconds=0., energy=0):
    seconds_tenths = max(0, min(65535, round(seconds*10)))
    return b'\x13' + variable8(96, b'\x04TFS1TIME'
        + struct.pack('<II', status, seconds_tenths | energy << 16)
        + b'\x03' + struct.pack('<3f', *position))


def drowning_timer_message(entity, seconds=0.):
    # Avatar client method 19, updateVehicleMiscStatus, code 4.
    # The stock HUD starts its clock on entry to state 2 and hides on state 0.
    return avatar_method(19, struct.pack('<IBIf', entity, 4, 2 if seconds > 0. else 0, seconds))


def recovery_warning_message(seconds=0):
    # Status 8 extends the private TIME envelope. Earlier patched clients
    # consume this status without forwarding it to native listeners.
    value = (2 << 16 | seconds) if seconds else 0
    return b'\x13' + variable8(96, b'\x04TFS1TIME'
        + struct.pack('<II', 8, value) + b'\x03' + bytes(12))


def hazard_warning_messages(entity, previous, warning):
    old_kind = previous[0] if previous is not None else None
    kind, seconds = warning if warning is not None else (None, 0)
    result = bytearray()
    if old_kind == 'recovery' or kind == 'recovery':
        result += recovery_warning_message(seconds if kind == 'recovery' else 0)
    if old_kind != kind and 'drowning' in (old_kind, kind):
        result += drowning_timer_message(entity, seconds if kind == 'drowning' else 0.)
    return result


def time_stop_roster_message(entity):
    return b'\x13' + variable8(96, b'\x03TFS1ROST' + struct.pack('<I', entity) + b'\0')


def projectile_trace_message(trace, *, shot_offset=0, shooter=None):
    shot = trace.shot+shot_offset
    shooter = trace.shooter if shooter is None else shooter
    if trace.guided:
        return missile_message(shooter, shot, trace.effect, trace.position, trace.velocity)
    return avatar_method(29, struct.pack('<IIB7f', shooter, shot, trace.effect,
                                         *trace.position, *trace.velocity, trace.gravity))


def stop_trace_message(shot, point, *, guided=False):
    # Avatar23 adds a final unused byte to the wire layout for missiles.
    if guided:
        return avatar_method(23, struct.pack('<I3fB', shot, *point, 0))
    return avatar_method(20, struct.pack('<I3f', shot, *point))


def _pump_reload_parts(entity, nominal, remaining, refill, clip):
    if refill is not None:
        return (avatar_method(12, struct.pack('<IBf', entity, 6, refill)),
                arena_update(15, pb_blob(14, pb_blob(1, pb_int(1, entity)
                    + pb_int(2, 6) + varint((3 << 3) | 5) + struct.pack('<f', refill)
                    + pb_int(4, clip)))))
    ready = avatar_method(12, struct.pack('<IBf', entity, 0, nominal))
    if remaining:
        return ready, avatar_method(12, struct.pack('<IBf', entity, 4, remaining))
    return (ready,)


def _reconnect_reload_parts(arena, vehicle):
    """Current private gun timer state for a replacement Avatar.

    Reload events are edge-triggered in normal play, so a new session cannot
    reconstruct one that started before its transport disappeared.  Reuse the
    same known Avatar12/UpdateArena forms as ``event_messages`` and calculate
    the remaining time from the authoritative simulation clock.
    """
    now = arena.simulation_time
    full_factor = vehicle.reload_speed_factor * getattr(
        arena, 'applied_ammo_reload_factors', {}).get(vehicle.entity_id, 1.) * getattr(
        arena, 'applied_crew_reload_factors', {}).get(vehicle.entity_id, 1.)
    config = gun_reload_configuration(vehicle, full_reload_factor=full_factor)
    remaining = max(0., vehicle.reload_at-now) if vehicle.reload_at else 0.
    if vehicle.pump_times:
        nominal = (reload_limit(vehicle) if vehicle.sandbox_fast_reload else
                   vehicle.definition.weapon.interval / vehicle.reload_speed_factor * vehicle.interval_factor)
        refill = max(0., vehicle.pump_at-now) if vehicle.pump_at else None
        return (config, *_pump_reload_parts(vehicle.entity_id, nominal, remaining, refill, vehicle.clip))
    # A normal ready gun deliberately receives state0 plus its nominal next
    # reload value, matching the existing ready/reload path.
    return (config,
            avatar_method(12, struct.pack('<IBf', vehicle.entity_id,
                                           4 if remaining else 0,
                                           remaining or vehicle.reload_total)))


def reconnect_message_parts(arena, player, *, refresh_period=True, kept_timed_fx=()):
    """Authoritative owner/private state that is not retained by entity spawn."""
    own = arena.vehicles[player.vehicle_id]
    stats = b''.join(pb_blob(1, pb_int(1, vehicle_wire_id(arena, v.entity_id))+pb_int(2, v.kills))
                     for _,v in present_vehicles(arena, player))
    parts = [arena_update(4, pb_blob(4, stats)),
             *base_capture_messages(arena), *supremacy_messages(arena, player),
             ammo_message(own), *provision_messages(own), b'\x13\xa9'+struct.pack('<I',own.damage),
             b'\x13\xaa'+struct.pack('<I',own.blocked_damage),
             b'\x13\xab'+struct.pack('<I',own.assisted_damage)]
    if own.hazard_warning is not None:
        parts.append(hazard_warning_messages(vehicle_wire_id(arena, own.entity_id), None, own.hazard_warning))
    if getattr(arena, 'mad_games_mode', False) and own.mad_revenge:
        parts.append(revenge_targets_message(arena, own))
    if (resurrection := getattr(arena, 'uprising', None)) is not None:
        if resurrection.gravitizing:
            parts.append(sandbox_advertisement(arena, account_id=player.account_id))
        parts.append(uprising_elixir_message(resurrection.elixir(own.entity_id)))
        time_left = max(0., arena.respawn_at.get(own.entity_id, 0.) - arena.simulation_time)
        if time_left and not arena.finished_at:
            parts.append(uprising_offers_message(resurrection.offers(own.entity_id)))
        parts.append(uprising_respawn_time_message(time_left))
    timeline = getattr(arena, 'time_stop', None)
    if timeline is not None and timeline.entity is not None and timeline.account != player.account_id:
        parts.append(time_stop_roster_message(timeline.entity))
        if (clock := timeline.peer_clock(player.account_id)) is not None:
            position, remaining = clock
            parts.append(time_stop_message(6, position, seconds=remaining))
    boss = getattr(arena, 'big_boss', None)
    if boss is not None:
        parts.extend(team_points_message(team, score) for team, score in enumerate(boss.tickets, 1))
        parts.extend(boss_role_messages(arena))
        parts.append(gravity_traps_message(public_gravity_traps(arena)))
        if player.vehicle_id in boss.bosses:
            parts.append(boss_lives_message(boss.lives[player.vehicle_id]))
    elif getattr(arena, 'battle_mode', None) == uprising.GRAVITIZING:
        parts.extend(gravitizing_team_lives(arena, team) for team in (1, 2))
    elif getattr(arena, 'unlimited_lives', False) and arena.supremacy is None:
        parts.append(team_kill_score(arena, player))
    battle_seconds = 0 if getattr(arena, 'endless', False) else arena.battle_seconds
    if refresh_period and arena.finished_at:
        parts.append(period_message(4, max(0., arena.finished_at+arena.POSTBATTLE_SECONDS-arena.simulation_time),
                                    viewer_winner(arena, player, arena.winner), battle_seconds, finish_reason=arena.finish_reason))
    elif refresh_period and arena.started and getattr(arena, 'endless', False):
        parts.append(period_message(3, 0, battle_seconds=0))
    elif refresh_period and arena.started:
        ends = getattr(arena, 'practice_timer_at', 0.) or arena.started+arena.battle_seconds
        parts.append(period_message(3, max(0., ends-arena.simulation_time),
                                    battle_seconds=battle_seconds))
    elif refresh_period and getattr(arena, 'prebattle_end', 0.):
        parts.append(period_message(2, max(0., arena.prebattle_end-arena.simulation_time),
                                    battle_seconds=battle_seconds))
    if getattr(arena, 'boss_role_picker', False) and not arena.finished_at:
        entity = player.vehicle_id
        picking = ((not arena.started and arena.prebattle_end and entity not in arena.boss_first_picks)
                   or (entity in arena.respawn_at and entity not in arena.boss_pending_roles))
        parts.append(boss_picker_message(arena, 2 if picking else 1))
    if getattr(arena, 'battle_mode', None) == 'sense_leakage':
        parts.append(sandbox_advertisement(arena, account_id=player.account_id))
        remaining = max(0., arena.respawn_at.get(own.entity_id, 0.) - arena.simulation_time)
        parts.append(uprising_respawn_time_message(remaining))
        loadouts = getattr(arena, 'sense_abilities', None)
        if loadouts is not None and not arena.finished_at:
            if own.alive:
                parts.append(_sense_intro_draw(arena, player, own))
            elif remaining and (pending := loadouts.preview(own)):
                parts.append(sense_draw_message(arena, *pending, min(5., remaining)))
        hell = uprising.effects(arena)
        parts.append(enemy_reload_visibility_message(
            hell is not None and hell.has(own.entity_id, uprising.ENEMY_RELOAD)))
        parts.append(sense_avatar_effects_message(arena, own, public_gravity_traps(arena)))
    for state in own.consumables:
        if state and (state.spec is uprising.RESPAWN_CLOAK
                      or state.spec in ability_specs(arena, own)):
            continue
        if state:
            view = state.state_at(arena.simulation_time)
            parts.append(consumable_message(big_boss.hud_consumable_id(state.spec.compact_id),
                                                 view.state, view.remaining, view.total))
        else:
            parts.append(consumable_message(0, 0))
    if own.alive or getattr(arena, 'sense_abilities', None) is None:
        parts.append(ability_slot_snapshot(arena, own))
    else:
        parts.append(clear_ability_slots(arena))
    if passive := mad_games_passive_message(own):
        parts.append(passive)
    if resurrection is not None:
        parts.append(uprising_passive_message(resurrection, own.entity_id))
        parts.append(uprising_shot_upgrade_messages(resurrection, own.entity_id, arena.simulation_time))
        if resurrection.has(own.entity_id, uprising.ENEMY_RELOAD):
            parts.append(enemy_reload_visibility_message(True))
    parts.extend((avatar_method(7, struct.pack('<BI', 0, own.shell_id)),
                  targeting_info(own), *_reconnect_reload_parts(arena, own)))
    parts.extend(_allied_reload_parts(arena, player))
    # Creation does carry these state vectors, but repeat full snapshots after
    # the new Avatar owns its vehicle.  This also covers client-side reset of
    # damaged-module visuals during a BaseApp replacement.
    for _, vehicle in present_vehicles(arena, player):
        entity = vehicle_wire_id(arena, vehicle.entity_id)
        health = _observer_health(arena, player, vehicle)
        parts.append(vehicle_property(entity, 1, bytes([vehicle.alive and health > 0])))
        parts.append(vehicle_property(entity, 3, struct.pack('<h', health)))
        critical, destroyed = module_snapshot(arena, vehicle)
        parts.append(module_state_messages(entity, critical, destroyed))
        parts.append(state_modifiers_message(entity, _visible_modifiers(
            arena, player, vehicle, getattr(arena, 'state_modifiers', lambda _: ())(vehicle))))
        if (marks := getattr(vehicle, 'hit_marks', ())) and not mad_games.concealed(vehicle, player.team):
            parts.append(hit_marks_message(entity, marks))
        if vehicle is own:
            # A reconnect creates new TrackHealth extras; let property7
            # register them before the owner-only Avatar19 lookup by index.
            for extra,progress,duration in getattr(
                    arena, 'track_repair_status', lambda _: ())(vehicle):
                parts.append(module_repair_message(vehicle.entity_id, extra, progress, duration))
        parts.append(active_equipment_message(arena, vehicle))
        if resurrection is not None and resurrection.gravitizing:
            parts.append(vehicle_client_effects_message(arena, entity, resurrection.vehicle_effects(vehicle.entity_id)))
        parts.append(_sense_item_snapshot(arena, player, vehicle))
        if getattr(arena, 'sense_abilities', None) is not None:
            parts.append(vehicle_client_effects_message(arena, entity, _sense_effects(arena, vehicle.entity_id)))
            if vehicle.alive and not mad_games.concealed(vehicle, player.team):
                # The public indicator has its own lifecycle. Restore the
                # active model effect after the client takes control as well.
                kept = kept_timed_fx if vehicle is own else ()
                if (mad_games.REFLECTOR.compact_id not in kept and
                        mad_games.active(vehicle, mad_games.REFLECTOR, arena.simulation_time)):
                    parts.append(provision_effect_message(entity, mad_games.REFLECTOR.compact_id))
                for spec in (uprising.BERSERK, *mad_games.SENSE_BOOST_FX):
                    if spec.compact_id not in kept and mad_games.active(vehicle, spec, arena.simulation_time):
                        parts.append(sense_timed_ability_fx_message(entity, spec.compact_id, True))
                if (vehicle is own and uprising.PLAY_DEAD.compact_id not in kept
                        and uprising.active(vehicle, uprising.PLAY_DEAD, arena.simulation_time)):
                    parts.append(sense_timed_ability_fx_message(entity, uprising.PLAY_DEAD.compact_id, True))
                if vehicle.mad_cloaked:
                    for cloak in arena.sense_hell.cloaks.get((vehicle.entity_id, vehicle.generation), ()):
                        if cloak.compact_id not in kept:
                            parts.append(provision_effect_message(entity, cloak.compact_id, argument=1))
        if resurrection is not None and vehicle.team == player.team and vehicle.mad_cloaked:
            cloak = uprising.active_cloak(vehicle, arena.simulation_time)
            if cloak is not None:
                parts.append(uprising_effect_message(resurrection, vehicle.entity_id, cloak.compact_id, 1))
            if cloak in uprising.RESPAWN_CLOAKS:
                state = next(slot for slot in vehicle.consumables if slot and slot.spec is cloak)
                parts.append(active_equipment_message(arena, vehicle,
                    ((cloak.ident, ACTIVE, state.activated_at, state.duration),)))
        armor_state = movable_armor_states_message(vehicle, entity_id=entity)
        if armor_state:
            parts.append(armor_state)
    if (media := getattr(arena, 'sense_media', None)) is not None:
        parts.append(sense_media.clear_messages(arena))
        parts.extend(media.snapshot(arena, player, vehicle_wire_id))
    if resurrection is not None and time_left and not arena.finished_at:
        parts.append(uprising_wait_respawn_message(own.entity_id, own.killer))
    for person in getattr(arena, 'injured_crew', lambda vehicle: ())(own):
        parts.append(module_damage_message(own.entity_id, 0, person.spec.extra_health_index))
    return tuple(part for part in parts if part)


def _message_batches(parts, limit=900):
    """Coalesce complete known protocol units without splitting headers."""
    if type(limit) is not int or limit <= 0:
        raise ValueError('Batch limit must be a positive integer')
    batches, pending = [], bytearray()
    for part in parts:
        if pending and len(pending)+len(part) > limit:
            batches.append(bytes(pending))
            pending.clear()
        if len(part) > limit:
            batches.append(part)
        else:
            pending.extend(part)
    if pending:
        batches.append(bytes(pending))
    return tuple(batches)


def reconnect_batches(arena, player, limit=900):
    """Packet-safe reconnect replay, separate from generic event delivery."""
    return _message_batches(reconnect_message_parts(arena, player), limit)
