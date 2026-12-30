"""Frozen arena statistics and the pinned native battle-results resource.

Fetching and serializing a report never award credits. The simulator owns the
counters; this adapter snapshots them before the world is released.
"""
from dataclasses import asdict
import math
import struct
import zlib

from . import uprising
from .account import system_message, pickle_document, variable16
from .battle import (BATTLE_CLIENT_MODES, FINISH_REASONS, pb_int, pb_blob, participant_ids,
                     tied_ffa_side, viewer_team, viewer_winner)
from .mercury import packed_blob
from .sense_leakage.match import MODE as SENSE_MODE


def snapshot(arena, account_id, credits=None):
    if getattr(arena, 'sense_match', None) and hasattr(arena, 'sense_rules'):
        arena = arena.sense_rules.result_view(account_id)
    if not arena.started or not arena.finished_at:
        raise ValueError('Results require a finished battle')
    player = arena.players[account_id]
    own_reward = arena.vehicle_for(account_id).battle_reward(arena.winner == player.team)
    if credits is not None and credits != own_reward.credits:
        raise ValueError('Explicit credits do not match the battle reward')
    credits = own_reward.credits
    vehicles = []
    practice_slots = getattr(arena, 'practice_slots', ())
    for v in arena.vehicles.values():
        if v.entity_id in practice_slots:
            continue
        reward = v.battle_reward(arena.winner == v.team)
        vehicles.append(dict(entity_id=v.entity_id, account_id=v.account_id or 0,
            name=v.nickname, team=viewer_team(arena, player, v.team), vehicle_type=int.from_bytes(v.descriptor[:2], 'little'),
            health=v.health, max_health=v.max_health, shots=v.shots, hits=v.hits,
            credits=reward.credits if v.account_id in arena.players else 0,
            economy=asdict(reward),
            damage=v.damage, kills=v.kills, direct_hits=v.direct_hits,
            piercings=v.piercings, damage_received=v.damage_received,
            blocked_damage=getattr(v, 'blocked_damage', 0),
            hits_received=v.hits_received, piercings_received=v.piercings_received,
            killer=v.killer, mileage=int(v.distance),
            capture_points=getattr(v, 'capture_points', 0),
            defense_points=math.floor(getattr(v, 'defense_points', 0.) + 1e-8),
            camouflage=getattr(v, 'camouflage', 0),
            custom_set=getattr(v, 'custom_set', 0),
            life_time=max(0,int((v.death_at or arena.finished_at)-arena.started))))
        interactions = getattr(v, 'interactions', None)
        if interactions:
            vehicles[-1]['interactions'] = {int(tid): dict(entry) for tid, entry in interactions.items()}
        participant = arena.players.get(v.account_id)
        if participant is None:
            vehicles[-1]['xp'] = reward.vehicle_xp
        elif (participant.inventory_id is not None
                and v.account_id not in getattr(arena, 'training_swappers', ())):
            vehicles[-1].update(xp=reward.vehicle_xp, free_xp=reward.free_xp)
    own_veh = arena.vehicle_for(account_id)
    report = dict(unique_id=arena.unique_id, account_id=account_id,
        vehicle_id=player.vehicle_id, team=viewer_team(arena, player, player.team),
        arena_type=getattr(arena, 'client_map_id', arena.map_id), bonus_type=2,
        created=int(arena.created_at), duration=max(0, int(arena.finished_at-arena.started)),
        winner=viewer_winner(arena, player, arena.winner), reason=arena.finish_reason, credits=credits,
        is_premium=bool(getattr(own_veh, 'premium_account', False)),
        daily_x2=bool(getattr(own_veh, 'daily_x2', False) and arena.winner == player.team),
        vehicles=vehicles)
    if getattr(arena, 'battle_mode', None) in BATTLE_CLIENT_MODES:
        report['battle_mode'] = arena.battle_mode
        if arena.battle_mode == uprising.GRAVITIZING:
            report['bonus_type'] = uprising.GRAVITIZING_CLIENT_MODE
    if player.inventory_id is not None and account_id not in getattr(arena, 'training_swappers', ()):
        own = next(v for v in vehicles if v['entity_id']==player.vehicle_id)
        report.update(inventory_id=player.inventory_id, vehicle_xp=own['xp'], free_xp=own['free_xp'])
    return report


def _xp_components(v, xp):
    economy = v.get('economy')
    damage = economy.get('damage_xp') if economy is not None else min(xp, v['damage'])
    if type(damage) is not int or not 0 <= damage <= xp:
        raise ValueError('Invalid battle XP breakdown')
    if economy is None or 'base_xp' not in economy:
        return damage, xp-damage, 0, xp
    damage, activity, victory, base = (economy.get(key) for key in
        ('damage_base_xp','other_base_xp','victory_xp','base_xp'))
    if (any(type(value) is not int or value < 0 for value in (damage,activity,victory,base))
            or damage+activity != base or base+victory != xp):
        raise ValueError('Invalid battle XP breakdown')
    return damage, activity, victory, base


def _distribute(total, weights):
    if total <= 0 or not weights:
        return [0] * len(weights)
    positive = [w if w > 0 else 0 for w in weights]
    weight_sum = sum(positive)
    if weight_sum <= 0:
        positive = [1] * len(weights)
        weight_sum = len(weights)
    shares = [total * w // weight_sum for w in positive]
    remainder = total - sum(shares)
    if remainder > 0:
        order = sorted(range(len(weights)),
                       key=lambda i: (-(total * positive[i] % weight_sum), -positive[i], i))
        for idx in order[:remainder]:
            shares[idx] += 1
    return shares


def _interaction_entries(report, actor, *, allow_fallback=True):
    explicit = actor.get('interactions')
    if isinstance(explicit, dict) and explicit:
        entries = {}
        for tid, raw in explicit.items():
            entry = dict(raw)
            if 'death_reason' not in entry:
                entry['death_reason'] = 0 if entry.get('kills', 0) > 0 else -1
            entries[int(tid)] = entry
        return entries
    sense = report.get('battle_mode') == SENSE_MODE
    actor_id = actor['entity_id']
    enemies = [v for v in report['vehicles']
               if (v['entity_id'] != actor_id if sense else v['team'] != actor['team'])]
    damage = max(0, int(actor.get('damage', 0)))
    direct_hits = max(0, int(actor.get('direct_hits', 0)))
    piercings = max(0, int(actor.get('piercings', 0)))
    kills = max(0, int(actor.get('kills', 0)))
    if not enemies or not (damage or direct_hits or piercings or kills):
        return {}
    killed_by_actor = [e for e in enemies if e.get('killer') == actor_id]
    killed_ids = {e['entity_id'] for e in killed_by_actor}
    other_hit = [e for e in enemies if e['entity_id'] not in killed_ids and (
        e.get('damage_received', 0) > 0 or e.get('hits_received', 0) > 0
        or e.get('piercings_received', 0) > 0)]
    victims = killed_by_actor + other_hit
    if not victims:
        if not allow_fallback:
            return {}
        victims = enemies[:max(1, min(kills, len(enemies)))]
    if len(victims) == 1:
        dmg_alloc = [damage]
    elif killed_by_actor and damage > 0:
        killed_caps = [max(0, int(e.get('damage_received', 0))) for e in killed_by_actor]
        killed_cap_sum = sum(killed_caps)
        if killed_cap_sum >= damage or not other_hit:
            dmg_alloc = _distribute(damage, killed_caps) + [0] * len(other_hit)
        elif killed_cap_sum > 0:
            other_caps = [max(0, int(e.get('damage_received', 0))) for e in other_hit]
            dmg_alloc = killed_caps + _distribute(damage - killed_cap_sum, other_caps)
        else:
            all_caps = [max(1, int(e.get('damage_received', 0))) for e in victims]
            dmg_alloc = _distribute(damage, all_caps)
    else:
        caps = [max(0, int(e.get('damage_received', 0))) for e in victims]
        dmg_alloc = _distribute(damage, caps)
    hit_weights = [d if d > 0 else max(0, int(e.get('hits_received', 0)))
                   for d, e in zip(dmg_alloc, victims)]
    pierce_weights = [d if d > 0 else max(0, int(e.get('piercings_received', 0)))
                      for d, e in zip(dmg_alloc, victims)]
    hits_alloc = _distribute(direct_hits, hit_weights)
    pierce_alloc = _distribute(piercings, pierce_weights)
    extra_kills = max(0, kills - len(killed_ids))
    extra_kill_ids = set()
    if extra_kills > 0:
        non_killed = [i for i, e in enumerate(victims) if e['entity_id'] not in killed_ids]
        non_killed.sort(key=lambda i: (-dmg_alloc[i], i))
        extra_kill_ids = {victims[i]['entity_id'] for i in non_killed[:extra_kills]}
    entries = {}
    for e, dmg, hits, pierce in zip(victims, dmg_alloc, hits_alloc, pierce_alloc):
        eid = e['entity_id']
        killed = eid in killed_ids or eid in extra_kill_ids
        if not (dmg or hits or pierce or killed):
            continue
        entries[eid] = {
            'damage': dmg,
            'direct_hits': hits,
            'piercings': pierce,
            'death_reason': 0 if killed else -1,
        }
    return entries


def _interaction_details_blob(interactions):
    chunks = []
    for entity_id, entry in interactions.items():
        # VehicleInteractionDetails: omitting deathReason (2) defaults to 0 (shot),
        # so non-kills must explicitly encode -1.
        fields = {2: entry.get('death_reason', -1)}
        if entry.get('spotted'):
            fields[1] = 1
        hits = max(0, int(entry.get('direct_hits', 0)))
        piercings = max(0, int(entry.get('piercings', 0)))
        damage = max(0, int(entry.get('damage', 0)))
        if hits:
            fields[3] = hits
        no_damage = max(0, hits - piercings)
        if no_damage:
            fields[4] = no_damage
        if piercings:
            fields[6] = piercings
        if damage:
            fields[7] = damage
        if entry.get('fire'):
            fields[10] = int(entry['fire'])
        detail = b''.join(pb_int(k, x) for k, x in fields.items())
        chunks.append(pb_blob(1, pb_int(1, entity_id) + pb_blob(2, detail)))
    return b''.join(chunks)


def _public(v, credits=0, *, participant_id, damaged=0):
    fields = {1:v['health'], 2:credits, 4:v['shots'], 5:v['direct_hits'],
        7:v['piercings'], 8:v['damage'], 11:v['damage_received'],
        12:v['hits_received'], 13:max(0,v['hits_received']-v['piercings_received']),
        15:v['piercings_received'], 18:v['kills'], 23:v.get('mileage',0),24:v.get('life_time',0),
        101:participant_id, 102:v['team'],
        103:v['vehicle_type'], 125:v['max_health']}
    damaged_count = v.get('damaged', damaged)
    if damaged_count:
        # VehiclePublicResults.damaged (17): distinct enemy vehicles damaged.
        fields[17] = damaged_count
    if v.get('killer'):
        fields[25] = v['killer']
    if v.get('health', 0) > 0:
        # BattleResultsVehicle.deathReason (105): -1 = survived; omitting defaults to 0 (shot).
        fields[105] = -1
    elif not v.get('killer'):
        fields[105] = 4
    if v.get('blocked_damage'):
        # BattleResultsVehicle.potentialEnemyDamage (117): armor-blocked damage in stats.
        fields[117] = v['blocked_damage']
    if v.get('capture_points'):
        fields[21] = v['capture_points']
    if v.get('defense_points'):
        fields[22] = v['defense_points']
    if v.get('camouflage'):
        fields[106] = v['camouflage']
    if v.get('custom_set'):
        fields[116] = v['custom_set']
    if 'xp' in v:
        fields.update({3:v['xp'], 124:v['xp']})
        economy = v.get('economy')
        if economy is not None and 'base_xp' in economy:
            damage, activity, victory, base = _xp_components(v, v['xp'])
            # Native economics.pureXp reads battleXP (124); xp (3) is the
            # awarded total. Verified separately from the FinalXp breakdown.
            fields.update({29:damage, 31:victory, 36:activity, 124:base})
    # Gun mark progression is unavailable in this training sandbox (status 5).
    return b''.join(pb_int(k, x) for k, x in fields.items()) + pb_blob(122,pb_int(5,5))


def _winner(report, own):
    # Older frozen sense reports stored a global draw even for the runners-up.
    if report.get('battle_mode') == SENSE_MODE and report['winner'] == 0:
        return tied_ffa_side(own['kills'], (v['kills'] for v in report['vehicles']))
    return report['winner']


def protobuf(report):
    own = next(v for v in report['vehicles'] if v['entity_id']==report['vehicle_id'])
    participants = participant_ids((v['entity_id'],v['account_id']) for v in report['vehicles'])
    # Pinned FinishReason reflection registration at 0x707998/0x7079ab.
    reason = FINISH_REASONS.get(report['reason'],1)
    data = b''.join(pb_int(k,v) for k,v in {1:report['arena_type'],
        2:report['created'], 3:_winner(report, own), 4:reason,
        5:report['duration']}.items())
    # In 11.22 Gravitizing results the game mode goes in field 9 only.
    if report.get('battle_mode') != uprising.GRAVITIZING:
        data += pb_int(6, report['bonus_type'])
    sense = report.get('battle_mode') == SENSE_MODE
    # Without BattleResultsClient.gameModeID, the native results view falls
    # back to the map's gameplay (e.g. Supremacy instead of Big Boss).
    mode = BATTLE_CLIENT_MODES.get(report.get('battle_mode'))
    if mode is not None:
        data += pb_int(9, mode)
    # Fields from the pinned BattleResultsClient.proto / BattleResultsFinalXp.
    final_xp = b''
    if 'vehicle_xp' in report:
        xp, free = report['vehicle_xp'], report['free_xp']
        damage_xp, activity_xp, victory_xp, no_modifiers = _xp_components(own, xp)
        fields = {1:damage_xp, 2:damage_xp, 5:activity_xp, 6:activity_xp,
                  7:victory_xp, 8:victory_xp,
                  13:free, 14:free, 17:no_modifiers, 18:xp, 19:xp, 20:free, 21:free}
        final_xp = b''.join(pb_int(k,v) for k,v in fields.items())
        data += pb_int(137,free)+pb_int(181,xp)+pb_int(182,free)
    if report.get('is_premium'):
        data += pb_int(12, 1) + pb_int(13, 15) + pb_int(14, 15)
    if report.get('daily_x2'):
        data += pb_int(15, 20)
    own_interactions = _interaction_entries(report, own)
    own_damaged = sum(1 for entry in own_interactions.values() if entry.get('damage', 0) > 0)
    data += pb_blob(8, _public(own, report['credits'],
                             participant_id=participants[own['entity_id']],
                             damaged=own_damaged)) + pb_blob(11, final_xp)
    # Dossier v3 validates u16 version 37 and parses protobuf after four prefix
    # bytes. Missing strings make the native parser subtract 4 from zero.
    # Dossier progress is outside the current sandbox economy.
    update = b''.join(pb_int(k,10) for k in (13,14,15,16,17))
    update += b''.join(pb_blob(k,b'\x25\0\0\0') for k in (20,21,22,23))
    if 'auto_load_cost' in report:
        cost = report['auto_load_cost']
        if (not isinstance(cost, (list, tuple)) or len(cost) != 2
                or any(type(value) is not int or not 0 <= value < 2**31 for value in cost)):
            raise ValueError('Invalid committed ammunition cost')
        # BattleResultsUpdate.autoLoadCost: credits, gold. The client derives
        # its net total from these actual post-battle charges.
        update += b''.join(pb_int(8, value) for value in cost)
    data += pb_blob(150,update) + pb_int(183,report['credits'])
    for v in report['vehicles']:
        if v['entity_id'] == own['entity_id']:
            v_damaged = own_damaged
        else:
            v_interactions = _interaction_entries(report, v, allow_fallback=False)
            v_damaged = sum(1 for entry in v_interactions.values() if entry.get('damage', 0) > 0)
        if sense:
            # The stock TeamPage sorter works on one collection at a time.
            # All FFA contestants share its single visible results table. The
            # recipient's personal victory/defeat is still field 3 above.
            v = dict(v, team=report['team'])
        info = pb_blob(1,v['name'].encode()) + pb_int(3,v['team'])
        participant = participants[v['entity_id']]
        data += pb_blob(201,pb_int(1,participant) + pb_blob(2,info))
        credits = v['credits']
        data += pb_blob(301,pb_int(1,v['entity_id'])
                        + pb_blob(2,_public(v,credits,participant_id=participant,damaged=v_damaged)))
    details_blob = _interaction_details_blob(own_interactions)
    if details_blob:
        data += pb_blob(302, details_blob)
    return data


def document(report):
    return report['unique_id'], protobuf(report)


def account_notification(report, created):
    own = next(v for v in report['vehicles'] if v['entity_id']==report['vehicle_id'])
    # The native short-result enum is 0=win, 1=defeat, 2=draw; not a bool.
    winner = _winner(report, own)
    outcome = 2 if winner == 0 else int(winner != report['team'])
    short = dict(arenaUniqueID=report['unique_id'],arenaTypeID=report['arena_type'],
        serializedVehType=own['vehicle_type'],arenaCreateTime=report['created'],
        isWinner=outcome,credits=report['credits'],xp=report.get('vehicle_xp',0))
    return system_message(2, report['unique_id'], created, short)


def avatar_resource(report):
    # Avatar subscribes to resource type 100 before battle. This uses the
    # RES_STREAM/RES_DATA transport independently of entity method responses.
    content = zlib.compress(pickle_document(document(report)))
    if len(content)>60000:
        raise ValueError('Battle report exceeds the resource limit')
    return (variable16(52,struct.pack('<H',100)+packed_blob(b''))
        + variable16(53,struct.pack('<HBB',100,0,1)+content))
