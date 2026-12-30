"""Battle event wire serialization extracted from battle.py."""
import math
import struct

from . import big_boss, mad_games, uprising
from .account import variable16
from .consumables import ACTIVE, COOLDOWN, READY
from .mercury import variable8
from .sandbox import (BRANCH_SHOT_BASE, HP_RESTORED, PRACTICE_FEEDBACK, PRACTICE_NOTICE,
                      TARGET_AI_CHANGED, TARGET_AI_MISSING, TARGET_PLACED, TARGET_SELECTED,
                      TARGET_UNAVAILABLE, TELEPORTED, ability_slot_message, ability_slot_snapshot,
                      ability_specs, assigned_ability_message, boss_picker_message,
                      clear_ability_slots, cutscene_message, reload_limit, advertisement as sandbox_advertisement,
                      sense_draw_message, sense_item_message, sense_item_notice_message,
                      supply_bonus_message, supply_pulse_message, training_roster_refresh,
                      vehicle_wire_id)
from .sense_leakage import media as sense_media


class _EventState:
    __slots__ = (
        'arena', 'player', 'result', 'allied_reload', 'changed_destructibles',
        'public_parts', 'update_gravity_traps', 'update_revenge_targets',
        'update_team_score', 'enemy_sighted',
    )

    def __init__(self, arena, player, public_parts):
        self.arena = arena
        self.player = player
        self.result = bytearray()
        self.allied_reload = set()
        self.changed_destructibles = set()
        self.public_parts = public_parts
        self.update_gravity_traps = False
        self.update_revenge_targets = False
        self.update_team_score = False
        self.enemy_sighted = False


def _event_target_hidden(data, victim, team):
    if 'visible_teams' in data:
        visible = data['visible_teams']
        return visible is not None and team not in visible
    if 'hidden_from_team' in data:
        return data['hidden_from_team'] == team
    return victim is not None and mad_games.concealed(victim, team)


def _public_equipment_change(w, arena, actor, entity, event):
    equipment = event['equipment']
    active = tuple(row for row in equipment if row[1] == ACTIVE)
    stopped = tuple(row for row in equipment if row[0] == event['ident'] and row[1] != ACTIVE)
    if stopped:
        if event.get('instant'):
            ident, _, at, _ = stopped[0]
            start = w.active_equipment_message(arena, actor, ((ident, ACTIVE, at, 0.),), entity_id=entity)
            return start + w.active_equipment_message(arena, actor, stopped + active, entity_id=entity)
        return (w.active_equipment_message(arena, actor, stopped, entity_id=entity)
                + w.active_equipment_message(arena, actor, active, entity_id=entity))
    if any(row[0] == event['ident'] for row in active):
        return w.active_equipment_message(arena, actor, active, entity_id=entity)
    return b''


def _handle_time_stop(w, ctx, event, actor, own, client_actor, d, media):
    arena = ctx.arena
    player = ctx.player
    result = ctx.result
    kind = event.kind
    if kind == 'time_stop_begin':
        if own and media is not None:
            result += sense_media.clear_messages(arena)
        result += w.time_stop_message(1 if own else 2, d['position'],
                                      seconds=d['seconds'], energy=d['energy'])
        if own:
            result += w.drowning_timer_message(client_actor) + w.recovery_warning_message()
            for trace in d['traces']:
                result += w.projectile_trace_message(trace, shooter=vehicle_wire_id(arena, trace.shooter))
        else:
            # Special-mode HUD and effect controllers retain VehicleGameLogic
            # references. Move the same session entity out of the scene.
            result += w.time_stop_roster_message(event.actor)
            pose = d['parked']
            result += b'\x14' + struct.pack('<III6f', event.actor, arena.space_id, 0,
                                            *pose.position, pose.roll, pose.pitch, pose.yaw)
    elif kind == 'time_stop_rejected' and own and d['reason'] == 'active_equipment':
        result += w.time_stop_message(7, (0., 0., 0.))
    elif kind == 'time_stop_energy' and own:
        result += w.time_stop_message(5, (0., 0., 0.), energy=d['energy'])
    elif kind == 'time_stop_shot' and own:
        count = d['shooting_count']
        if count == uprising.DUPLET_SHOOTING:
            result += w.shooting_message(event.actor, unpredicted=True)
        elif count:
            result += w.shooting_message(event.actor, count)
        result += w.projectile_trace_message(d['shot'], shot_offset=BRANCH_SHOT_BASE)
    elif kind == 'time_stop_missile_move' and own:
        result += w.projectile_trace_message(d['trace'], shot_offset=BRANCH_SHOT_BASE)
    elif kind == 'time_stop_autoaim_lost' and own:
        result += w.avatar_method(0, b'\0')
    elif kind == 'time_stop_gun_state' and own:
        shell = d['shell']
        if d['selected_changed']:
            result += w.avatar_method(7, struct.pack('<BI', 0, shell))
        counts = d['counts']
        result += w._ammo_rows(counts, shell, dict(counts)[shell], d['clip'])
        result += w.magazine_hud_message(actor, d['clip'])
        if d['remaining'] is not None:
            remaining = d['remaining']
            pump = d['pump']
            if pump:
                result += w._gun_reload_config(event.actor, pump)
                result += b''.join(w._pump_reload_parts(event.actor, pump[1], remaining,
                                                        d['refill'], d['clip']))
            else:
                result += w.avatar_method(12, struct.pack('<IBf', event.actor,
                                                          4 if remaining else 0, remaining or d['total']))
    elif kind == 'time_stop_shot_end' and own:
        shot = BRANCH_SHOT_BASE + d['shot']
        if d['explosion'] is not None:
            shell, material, direction = d['explosion']
            result += w.avatar_method(27, struct.pack('<IIB6fB', shot, shell, material,
                                                      *d['point'], *direction, 0))
        result += w.stop_trace_message(shot, d['point'], guided=d['guided'])
    elif kind == 'time_stop_consumable' and own:
        slot = next(((i, spec) for i, spec in enumerate(ability_specs(arena, actor))
                     if spec.compact_id == d['compact_id']), None)
        if slot is None:
            result += w.consumable_message(d['compact_id'], d['state'], d['remaining'], d['total'])
        else:
            i, spec = slot
            result += assigned_ability_message(arena, i, d['state'], d['remaining'], spec)
    elif kind == 'time_stop_ability' and own and d['kind_name'] in ('shockwave', 'explosion'):
        result += w.provision_effect_message(client_actor, d['compact_id'])
    elif kind == 'time_stop_provision_fx' and own:
        argument = 2 if d['compact_id'] == mad_games.DISCHARGE.compact_id else 0
        result += w.provision_effect_message(client_actor, d['compact_id'], argument=argument)
    elif kind == 'time_stop_equipment_fx' and own:
        result += w.sense_timed_ability_fx_message(client_actor, d['compact_id'], d['active'])
    elif kind == 'time_stop_uprising_inferno_fx' and own:
        result += w.uprising_inferno_effect_message(d['point'])
    elif kind == 'time_stop_uprising_lightning_fx' and own:
        result += w.uprising_lightning_effect_message(vehicle_wire_id(arena, d['start_entity']), d)
    elif kind == 'time_stop_rewind_fx' and own:
        result += w.uprising_rewind_effect_message(client_actor, d['modifiers'])
    elif kind == 'time_stop_traps' and own:
        if getattr(arena, 'sense_match', None):
            result += w.sense_avatar_effects_message(arena, actor, d['traps'])
        else:
            result += w.gravity_traps_message(d['traps'])
    elif kind == 'time_stop_owner_effects' and own:
        result += w.vehicle_client_effects_message(arena, client_actor, d['effects'])
    elif kind == 'time_stop_modifiers' and own:
        result += w.state_modifiers_message(client_actor, d['modifiers'])
    elif kind == 'time_stop_supply_pulse' and own:
        result += supply_pulse_message(arena, client_actor, d['position'])
    elif kind == 'time_stop_end':
        result += w.time_stop_message(4 if d['aborted'] else 3, d['position'])
        if own:
            for ident in d.get('ended_timed_fx', ()):
                result += w.sense_timed_ability_fx_message(client_actor, ident, False)
            for trace in d['retired_traces']:
                result += w.stop_trace_message(trace.shot, trace.position, guided=trace.guided)
            for trace in d['live_traces']:
                result += w.projectile_trace_message(trace, shooter=vehicle_wire_id(arena, trace.shooter))
            ctx.changed_destructibles.update(d['missed_destructions'])
            result += b''.join(w.reconnect_message_parts(arena, player, refresh_period=False,
                                                         kept_timed_fx=d.get('kept_timed_fx', ())))
        else:
            result += w.time_stop_roster_message(0)
            result += w.module_state_messages(event.actor, *w.module_snapshot(arena, actor))
            result += w.state_modifiers_message(event.actor, w._visible_modifiers(arena, player, actor))
            result += w.active_equipment_message(arena, actor)
        pose = w.chameleon_pose(actor.pose) if not own and mad_games.concealed(actor, player.team) else actor.pose
        result += b'\x14' + struct.pack('<III6f', event.actor, arena.space_id, 0,
                                        *pose.position, pose.roll, pose.pitch, pose.yaw)


_PRACTICE_KINDS = frozenset((
    'practice_retire', 'practice_spawn', 'practice_clear', 'sandbox_restore_hp',
    'practice_notice', 'practice_feedback', 'practice_catalog_status', 'practice_quick_state',
    'sandbox_ai', 'sandbox_map_border',
))


def _handle_practice(w, ctx, event, actor, own, client_actor, d):
    arena = ctx.arena
    player = ctx.player
    result = ctx.result
    kind = event.kind
    if kind == 'practice_retire':
        # Move the dead hull away before dropping its client entity. Its
        # replacement enters with a fresh ID and the same movement alias.
        result += b'\x14' + struct.pack('<III6f', client_actor, arena.space_id, 0,
                                        -4096., 0., -4096., 0., 0., 0.)
        result += variable16(12, struct.pack('<I', client_actor))
    elif kind == 'practice_spawn':
        entity = client_actor
        participants = w.participant_ids((v.entity_id, v.account_id) for v in arena.vehicles.values())
        info = w.vehicle_info(entity, w.battle_nickname(arena, actor), w.viewer_team(arena, player, actor.team),
                              participants[actor.entity_id], actor.descriptor,
                              camouflage=actor.camouflage, custom_set=getattr(actor, 'custom_set', 0))
        if d['first']:
            result += w.arena_update(2, w.pb_blob(2, w.pb_blob(1, info)))
            alias = tuple(arena.vehicles).index(actor.entity_id)
            pose = w.chameleon_pose(actor.pose) if mad_games.concealed(actor, player.team) else None
            result += b''.join(w.vehicle_spawn_parts(arena, actor, alias, pose=pose, viewer=player))
            result += w.health_changed(entity, actor.health, 0)
        else:
            pose = w.chameleon_pose(actor.pose) if mad_games.concealed(actor, player.team) else actor.pose
            result += b'\x14' + struct.pack('<III6f', entity, arena.space_id, 0,
                                            *pose.position, pose.roll, pose.pitch, pose.yaw)
            result += w.module_state_messages(entity, *w.module_snapshot(arena, actor))
            if own:
                for extra in d['repaired']:
                    result += w.module_damage_message(entity, 19, extra)
            result += w.movable_armor_states_message(actor, entity_id=entity)
            health = d.get('health', actor.health)
            if 'max_health' in d or getattr(arena, 'boss_role_picker', False):
                result += w.vehicle_property(entity, 13, struct.pack('<h', d.get('max_health', actor.max_health)))
            result += w.vehicle_property(entity, 3, struct.pack('<h', health))
            result += w.vehicle_property(entity, 1, b'\1')
            # Refresh observers' health/appearance listeners after reviving the model.
            reason = d.get('health_reason', 9 if getattr(arena, 'battle_mode', None) == uprising.GRAVITIZING else 0)
            result += w.health_changed(entity, health, 0, reason=reason)
            # Update the roster alive flag as well as the world entity.
            # Native equipment input consults the arena's player record.
            result += w.arena_update(11, w.pb_blob(10, w.pb_blob(1, info)))
            result += w.arena_update(20, w.pb_blob(6, w.pb_int(1, entity)))
            respawn_mods = tuple(m for m in w._visible_modifiers(arena, player, actor)
                                 if m not in (big_boss.BOSS_AURA_MODIFIER, big_boss.SUPPLY_AURA_MODIFIER))
            result += w.state_modifiers_message(entity, respawn_mods)
            result += w.hit_marks_message(entity, tuple(getattr(actor, 'hit_marks', ())))
            if getattr(arena, 'sense_abilities', None) is not None:
                result += w.vehicle_client_effects_message(arena, entity, w._sense_effects(arena, actor.entity_id))
            else:
                result += w.vehicle_client_effects_message(arena, entity, ())
        if d.get('placed_by') == player.vehicle_id:
            result += sandbox_advertisement(arena, account_id=player.account_id, notice=TARGET_PLACED)
    elif kind == 'practice_clear':
        entity = client_actor
        result += b'\x14' + struct.pack('<III6f', entity, arena.space_id, 0, *d['position'], 0., 0., 0.)
        result += w.vehicle_property(entity, 3, b'\0\0')
        result += w.vehicle_property(entity, 1, b'\0')
        result += w.health_changed(entity, 0, 0)
        result += w.arena_update(6, w.pb_blob(6, w.pb_int(1, entity) + w.pb_int(2, 0)))
    elif kind == 'sandbox_restore_hp':
        result += w.vehicle_property(event.actor, 3, struct.pack('<h', d['health']))
        result += w.health_changed(event.actor, d['health'], 0)
        if own:
            result += sandbox_advertisement(arena, account_id=player.account_id, notice=HP_RESTORED)
    elif kind == 'practice_notice' and own:
        result += sandbox_advertisement(
            arena, account_id=player.account_id, notice=PRACTICE_NOTICE | (d['notice'] << 11))
    elif kind == 'practice_feedback' and own:
        result += sandbox_advertisement(
            arena, account_id=player.account_id, notice=PRACTICE_FEEDBACK | (d['notice'] << 11))
    elif kind == 'practice_catalog_status' and own:
        result += sandbox_advertisement(arena, account_id=player.account_id,
            notice=TARGET_SELECTED if d['selected'] else TARGET_UNAVAILABLE)
    elif kind == 'practice_quick_state' and own:
        from .sandbox import token

        payload = struct.pack('<IIHHI', token(arena), d['session'], d['selected'],
                              d['target_model'], d['returns_fire'])
        result += b'\x13' + variable8(96, b'\x06TFS1QTRG' + payload + b'\0')
    elif kind == 'sandbox_ai' and own:
        result += sandbox_advertisement(
            arena, account_id=player.account_id,
            notice=TARGET_AI_CHANGED if d['count'] else TARGET_AI_MISSING)
    elif kind == 'sandbox_map_border' and own:
        result += sandbox_advertisement(arena, account_id=player.account_id, notice=d['notice'])


_LIFECYCLE_KINDS = frozenset((
    'ready', 'training_reentry', 'sense_join', 'destruction', 'targeting', 'autoaim_lost',
    'auto_recovered', 'orientation_rebased', 'sandbox_teleport', 'period',
    'base_points', 'base_captured', 'supremacy',
))


def _handle_lifecycle(w, ctx, event, actor, own, client_actor, d):
    arena = ctx.arena
    player = ctx.player
    result = ctx.result
    kind = event.kind
    if kind == 'ready' and own:
        boss = getattr(arena, 'big_boss', None)
        if getattr(arena, 'battle_mode', None) == 'sense_leakage':
            result += sandbox_advertisement(arena, account_id=player.account_id,
                                            resume_aim=d.get('respawn', False))
            result += w.uprising_respawn_time_message(0.) + w.boss_lives_message(2)
            hell = uprising.effects(arena)
            result += w.enemy_reload_visibility_message(
                hell is not None and hell.has(actor.entity_id, uprising.ENEMY_RELOAD))
        if (boss is not None or getattr(arena, 'mad_games_mode', False)
                or getattr(arena, 'battle_mode', None) == uprising.GRAVITIZING):
            ability = boss is not None or mad_games.irradiator_state(actor) is not None
            result += sandbox_advertisement(arena, account_id=player.account_id, ability=ability)
        if boss is not None and not d.get('respawn'):
            result += b''.join(w.boss_role_messages(arena))
        ctx.allied_reload.update(v.entity_id for v in arena.vehicles.values()
                                 if w._can_view_reload(arena, player, v))
        result += w.ammo_message(actor)
        if not d.get('respawn'):
            result += b''.join(w.provision_messages(actor))
        if (resurrection := getattr(arena, 'uprising', None)) is not None:
            result += w.boss_lives_message(resurrection.remaining(actor.entity_id))
            result += w.uprising_elixir_message(resurrection.elixir(actor.entity_id))
            if d.get('respawn'):
                result += w.uprising_offers_message(())
                if resurrection.has(actor.entity_id, uprising.ENEMY_RELOAD):
                    result += w.enemy_reload_visibility_message(True)
            result += w.uprising_respawn_time_message(0.)
        for state in actor.consumables:
            if state and (state.spec is uprising.RESPAWN_CLOAK
                          or state.spec in ability_specs(arena, actor)):
                continue
            if state:
                view = state.state_at(arena.simulation_time)
                result += w.consumable_message(big_boss.hud_consumable_id(state.spec.compact_id),
                                               view.state, view.remaining, view.total)
            elif not d.get('respawn'):
                # Preserve empty slot positions: CD0 increments the native
                # consumable slot cursor at AvatarGameLogic+0x5b4.
                result += w.consumable_message(0, 0)
        result += ability_slot_snapshot(arena, actor)
        if getattr(arena, 'sense_abilities', None) is not None and not arena.finished_at:
            if d.get('respawn'):
                result += sense_draw_message(arena)
            elif arena.started:
                result += w._sense_intro_draw(arena, player, actor)
        result += w.mad_games_passive_message(actor)
        if resurrection is not None:
            result += w.uprising_passive_message(resurrection, actor.entity_id)
            result += w.uprising_shot_upgrade_messages(resurrection, actor.entity_id, arena.simulation_time)
        result += w.avatar_method(7, struct.pack('<BI', 0, actor.shell_id)) + w.targeting_info(
            actor, d.get('yaw_rate'), d.get('pitch_rate'))
        full_factor = actor.reload_speed_factor * getattr(
            arena, 'applied_ammo_reload_factors', {}).get(actor.entity_id, 1.) * getattr(
            arena, 'applied_crew_reload_factors', {}).get(actor.entity_id, 1.)
        result += w.gun_reload_configuration(actor, full_reload_factor=full_factor)
        result += w.avatar_method(12, struct.pack('<IBf', actor.entity_id, 0, actor.reload_total))
        result += w.marker_message(arena, actor)
    elif kind in ('training_reentry', 'sense_join') and not own:
        entity = event.actor
        info = w.vehicle_info(entity, w.battle_nickname(arena, actor), w.viewer_team(arena, player, actor.team),
                              actor.account_id, actor.descriptor,
                              camouflage=actor.camouflage, custom_set=getattr(actor, 'custom_set', 0))
        replaced = kind == 'training_reentry' or d.get('replaced')
        if replaced:
            result += variable16(12, struct.pack('<I', entity))
        result += (w.arena_update(11, w.pb_blob(10, w.pb_blob(1, info))) if replaced
                   else w.arena_update(2, w.pb_blob(2, w.pb_blob(1, info))))
        alias = tuple(arena.vehicles).index(entity)
        pose = w.chameleon_pose(actor.pose) if mad_games.concealed(actor, player.team) else actor.pose
        result += b''.join(w.vehicle_spawn_parts(arena, actor, alias, pose=pose, viewer=player,
                                                 health=w._observer_health(arena, player, actor)))
        if replaced:
            result += w.arena_update(20, w.pb_blob(6, w.pb_int(1, entity)))
            # Replacement retains the old row and its cached tank icon.
            result += training_roster_refresh(arena, entity)
        else:
            result += w.health_changed(entity, w._observer_health(arena, player, actor), 0)
        result += w.state_modifiers_message(entity, w._visible_modifiers(arena, player, actor))
        if getattr(arena, 'big_boss', None) is not None:
            boss = arena.big_boss
            result += w.boss_role_message(entity, boss.roles.get(entity), boss.levels.get(entity, 0),
                                          boss.role_progress(entity, actor.max_health))
    elif kind == 'destruction':
        ctx.changed_destructibles.add(d['key'])
    elif kind == 'targeting' and own:
        result += w.targeting_info(actor, d['yaw_rate'], d.get('pitch_rate'))
    elif kind == 'autoaim_lost' and own:
        # Avatar client method 0, decoder 0x16a72ac: one bool byte.
        result += w.avatar_method(0, b'\0')
    elif kind in ('auto_recovered', 'orientation_rebased', 'sandbox_teleport') and actor is not None:
        if mad_games.concealed(actor, player.team):
            return
        # forcedPosition snaps viewers to an instantaneous pose change.
        result += b'\x14' + struct.pack('<III6f', client_actor, arena.space_id, 0,
                                        *d['position'], d['roll'], d['pitch'], d['yaw'])
        if own and kind == 'sandbox_teleport':
            result += sandbox_advertisement(arena, account_id=player.account_id, notice=TELEPORTED)
    elif kind == 'period':
        if d['period'] == 4 and getattr(arena, 'sense_lobby', False):
            # The ballot's winner is the final lobby message. Native
            # postbattle navigation belongs to the scored FFA rounds.
            return
        if getattr(arena, 'sense_abilities', None) is not None:
            if d['period'] == 4:
                result += sense_draw_message(arena)
            elif d['period'] == 3:
                result += w._sense_intro_draw(arena, player, arena.vehicles[player.vehicle_id])
        if d['period'] == 4 and getattr(arena, 'boss_role_picker', False):
            result += boss_picker_message(arena, 0)
        winner = (w.viewer_winner(arena, player, d['winner']) if d['period'] == 4
                  else w.viewer_team(arena, player, d['winner']))
        result += w.period_message(d['period'], d['seconds'], winner,
                                   0 if getattr(arena, 'endless', False) else getattr(arena, 'battle_seconds', 600),
                                   finish_reason=getattr(arena, 'finish_reason', None))
        if d['period'] == 2 and getattr(arena, 'battle_mode', None) == 'sense_leakage':
            # The stock GUI builds its countdown after the initial entity snapshot.
            duration = struct.pack('<I', max(1, round(d['seconds'])))
            result += b'\x13' + variable8(96, b'\x03TFS1GOAL' + duration + b'\0')
    elif kind == 'base_points':
        for team in (1, 2):
            result += w.base_points_message(team, d['points'][team - 1],
                                            d['blocked'], d['base_id'])
    elif kind == 'base_captured':
        result += w.arena_update(9, w.pb_blob(9, w.pb_int(1, 3 - d['team'])
                                              + w.pb_int(2, d['base_id'])))
    elif kind == 'supremacy':
        result += b''.join(w.supremacy_messages(arena, player, d['state'], d.get('previous')))


_WEAPON_DAMAGE_KINDS = frozenset((
    'shot', 'missile_move', 'ammo', 'shell_selected', 'reload', 'pump_reload', 'flight_hud', 'radar_hud', 'aps_hud',
    'rotor_state', 'jet_state',
    'module_state', 'module_repair', 'state_modifiers', 'armor_states',
    'ram_detonated', 'ammo_bay_exploded', 'ram_shockwave', 'ram_turret_created', 'ram_turret_restored',
    'ram_turret_removed', 'explosion', 'impact', 'hit_marks', 'shot_end', 'splash',
    'feedback', 'fire_started', 'fire_stopped', 'damage_statistics', 'blocked_statistics',
    'assisted_statistics', 'health', 'killed',
))


def _handle_weapons_and_damage(w, ctx, event, actor, own, client_actor, client_target, d, reflector_hit):
    arena = ctx.arena
    player = ctx.player
    result = ctx.result
    kind = event.kind
    if kind == 'shot':
        count = d.get('shooting_count', 1)
        if d.get('a10_launch') or (own and d.get('a10_gun')):
            # bit 0 = local, bit 1 = pod pair, bit 2 = Avenger. A pilot's
            # gun clears launch attenuation. Remote guns use the 3P effect.
            flags = 5 if d.get('a10_gun') else int(own) | (int(d['a10_launch'] == 2) << 1)
            body = struct.pack('<II3f', d['shot'], flags, *d['origin'])
            result += b'\x13' + variable8(96, b'\x07TFS1A10S' + body + b'\0')
        if count == uprising.DUPLET_SHOOTING:
            result += w.shooting_message(client_actor, unpredicted=own)
        elif count:
            result += w.shooting_message(client_actor, count)
        if d.get('guided'):
            result += w.missile_message(client_actor, d['shot'], d['effect_index'], d['origin'], d['velocity'])
        else:
            result += w.avatar_method(29, struct.pack('<IIB7f', client_actor, d['shot'],
                                                      d.get('effect_index', 0), *d['origin'],
                                                      *d['velocity'], d['gravity']))
    elif kind == 'missile_move':
        result += w.missile_message(client_actor, d['shot'], d['effect_index'], d['origin'], d['velocity'])
    elif kind == 'ammo' and own:
        result += w.ammo_message(actor)
    elif kind == 'shell_selected' and own:
        result += w.avatar_method(7, struct.pack('<BI', 0, d['shell']))
    elif kind == 'reload' and own:
        full_factor = actor.reload_speed_factor * getattr(
            arena, 'applied_ammo_reload_factors', {}).get(actor.entity_id, 1.) * getattr(
            arena, 'applied_crew_reload_factors', {}).get(actor.entity_id, 1.)
        if d['delay'] and w.gun_reload_configuration(actor, full_reload_factor=full_factor):
            # Native 6->4 does not clear the pump flag or partial progress;
            # a known 0->4 does. Send state0 (nominal interval B) first.
            result += w.avatar_method(12, struct.pack('<IBf', event.actor, 0,
                reload_limit(actor) if actor.sandbox_fast_reload else
                actor.definition.weapon.interval / actor.reload_speed_factor * actor.interval_factor))
        result += w.avatar_method(12, struct.pack('<IBf', event.actor, 4 if d['delay'] else 0,
                                                  d['delay'] or d.get('total', 0.)))
    elif kind == 'pump_reload' and own:
        # remaining>0 is checked first: a nonempty refill may also have
        # readyGun=True and must start the state6 secondary timer.
        # Ready (remaining0) sends Avatar12 state0 with nominal B, but
        # UpdateArena time_left 0. A waiting intershot (remaining0, not
        # ready) sends nothing so it cannot override the reload gate.
        full_factor = actor.reload_speed_factor * getattr(
            arena, 'applied_ammo_reload_factors', {}).get(actor.entity_id, 1.) * getattr(
            arena, 'applied_crew_reload_factors', {}).get(actor.entity_id, 1.)
        config = w.gun_reload_configuration(actor, full_reload_factor=full_factor)
        if not config:
            return
        if d['remaining'] > 0:
            state, value, nominal = 6, d['remaining'], d['remaining']
        elif d['readyGun']:
            state, value = 0, 0.
            nominal = (reload_limit(actor) if actor.sandbox_fast_reload else
                       actor.definition.weapon.interval / actor.reload_speed_factor * actor.interval_factor)
        else:
            return
        result += config
        result += w.avatar_method(12, struct.pack('<IBf', event.actor, state, nominal))
        result += w.arena_update(15, w.pb_blob(14, w.pb_blob(1, w.pb_int(1, event.actor) + w.pb_int(2, state)
            + w.varint((3 << 3) | 5) + struct.pack('<f', value) + w.pb_int(4, d['clip']))))
    elif kind == 'module_state':
        # Immutable snapshots from the event, not the live vehicle state.
        result += w.module_state_messages(client_actor, d['critical'], d['destroyed'])
        if own:
            result += w.module_damage_message(event.actor, d['reason'], d['extra'])
            if d.get('track_just_broke') and d['reason'] in (0, 1):
                result += w.crew_voice_message(w.VOICE_TRACK_DESTROYED)
    elif kind == 'module_repair' and own:
        result += w.module_repair_message(event.actor, d['extra'], d['progress'], d['duration'])
    elif kind == 'state_modifiers':
        modifiers = w._visible_modifiers(arena, player, actor, d['modifiers'])
        if d.get('reapply_boss_aura') and big_boss.BOSS_AURA_MODIFIER in modifiers:
            cleared = tuple(m for m in modifiers if m != big_boss.BOSS_AURA_MODIFIER)
            result += w.state_modifiers_message(client_actor, cleared)
        result += w.state_modifiers_message(client_actor, modifiers)
    elif kind == 'armor_states':
        # Arena stores a complete immutable snapshot on the event.  Every
        # observer needs it because property16 controls public geometry.
        result += w.movable_armor_states_message(actor, d['states'], entity_id=client_actor)
    elif kind in ('ram_detonated', 'ammo_bay_exploded'):
        result += w.ammo_bay_explosion_message(client_target, client_actor)
    elif kind == 'ram_shockwave':
        result += w.provision_effect_message(client_actor, big_boss.BLAST_WAVE.compact_id)
    elif kind == 'ram_turret_created':
        turret = d['turret']
        result += w.detached_turret_message(turret, client_actor, turret.launched_at)
    elif kind == 'ram_turret_restored':
        result += w.restore_turret_message(client_actor)
    elif kind == 'ram_turret_removed':
        result += variable16(12, struct.pack('<I', d['turret_id']))
    elif kind == 'explosion' and not (own and d.get('skip_owner')):
        # Avatar27 / decoder0x16a8073: shot, shell CD, material, position,
        # shot direction (not surface normal), unused byte. Keep stopTracer.
        result += w.avatar_method(27, struct.pack('<IIB6fB', d['shot'], d['shell_id'], d['material'],
                                                  *d['point'], *d['direction'], 0))
    elif kind in ('impact', 'shot_end', 'splash'):
        if kind != 'splash':
            result += w.stop_trace_message(d['shot'], d['point'], guided=d.get('guided', False))
        # HP hits are reported once, immediately before their health
        # update below. Blocked/external hits have no health event but
        # still need the native hit/ricochet screen reaction for the victim
        # and armor decals/sparks for all visible observers.
        if (kind != 'shot_end' and event.target in arena.vehicles and actor is not None
                and event.actor != event.target and not d.get('applied_damage')
                and d['result'].hit is not None):
            victim = arena.vehicles[event.target]
            is_victim_or_ref = (event.target == player.vehicle_id or reflector_hit)
            if is_victim_or_ref:
                outcome = d['result'].outcome
                blocked_damage = d.get('blocked_damage', 0)
                # The incoming HUD shows armor-block amounts for kind 1.
                if event.target == player.vehicle_id and (track_blocked := d.get('track_blocked_damage')):
                    outcome = 'not_penetrated'
                    blocked_damage = track_blocked
                result += w.received_damage_message(client_target, client_actor, 0,
                    outcome=outcome, blocked_damage=min(0xffff, blocked_damage),
                    hit_effect=d.get('hit_effect'), reflector_hit=reflector_hit)
            elif d.get('hit_effect') is not None and not _event_target_hidden(d, victim, player.team):
                result += w.received_damage_message(client_target, client_actor, 0,
                    outcome=d['result'].outcome, blocked_damage=0,
                    hit_effect=d['hit_effect'])
    elif kind == 'hit_marks':
        victim = arena.vehicles.get(event.target)
        if not _event_target_hidden(d, victim, player.team):
            result += w.hit_marks_message(client_target, d['marks'])
    elif kind in ('feedback', 'fire_started', 'fire_stopped'):
        victim = arena.vehicles.get(event.target)
        if kind == 'fire_started' and event.target == player.vehicle_id:
            result += w.module_damage_message(client_target, 8, w.ENGINE_DEVICE)
        elif (kind == 'fire_stopped' and event.target == player.vehicle_id
              and d.get('reason') != 'death' and victim is not None and victim.alive):
            result += w.module_damage_message(client_target, 32, w.ENGINE_DEVICE)
        if own and kind in ('feedback', 'fire_started'):
            hidden = _event_target_hidden(d, victim, player.team)
            if not hidden:
                if kind == 'feedback':
                    result += w.shot_feedback(client_target, d['outcome'], damage=d.get('damage'),
                                              direct_he=d.get('direct_he', False))
                elif victim is not None and victim.team != player.team:
                    result += w.crew_voice_message(w.VOICE_ENEMY_FIRE_STARTED)
    elif kind == 'damage_statistics' and own:
        # Avatar cell property 11 (+0x11c): cumulative damage dealt.
        result += b'\x13\xa9' + struct.pack('<I', d['damage'])
    elif kind == 'blocked_statistics' and own:
        # Property 12 (+0x120): cumulative damage blocked by armor.
        result += b'\x13\xaa' + struct.pack('<I', d['damage'])
    elif kind == 'assisted_statistics' and own:
        # Property 13 (+0x124): damage assisted by immobilisation.
        result += b'\x13\xab' + struct.pack('<I', d['damage'])
    elif kind == 'health':
        victim = arena.vehicles.get(event.target)
        hidden = _event_target_hidden(d, victim, player.team)
        if hidden and d['health'] > 0:
            return
        # Incoming hit notification (screen reaction for victim; armor decals/sparks
        # for all visible observers when impact geometry was encoded). Send while
        # the native vehicle is still alive, including a lethal hit; HP follows below.
        if d.get('received_damage'):
            if event.target == player.vehicle_id or reflector_hit:
                result += w.received_damage_message(client_target, client_actor, d['received_damage'],
                                                    hit_effect=d.get('hit_effect'), reflector_hit=reflector_hit)
            elif d.get('hit_effect') is not None and not hidden:
                result += w.received_damage_message(client_target, client_actor, d['received_damage'],
                                                    hit_effect=d['hit_effect'])
        result += w.vehicle_property(client_target, 3, struct.pack('<h', d['health']))
        healed = d.get('healed')
        health_value = -1 if d.get('ammo_bay_exploded') and d['health'] <= 0 else d['health']
        result += w.health_changed(client_target, health_value, 0 if hidden else client_actor,
            reason=d.get('health_reason', 0),
            healing_marker=bool(healed and event.target != player.vehicle_id
                                and arena.vehicles[event.target].team == player.team))
        # 11.22 already draws the restored HP for the native rewind.
        if healed and d.get('health_reason') != 7 and (own or event.target == player.vehicle_id):
            result += b'\x13' + variable8(96, b'\x03TFS1HEAL' + struct.pack('<I', healed) + b'\0')
    elif kind == 'rotor_state':
        visible = d['visible_teams']
        if (actor is not None and (visible is None or player.team in visible)
                and not mad_games.concealed(actor, player.team)):
            flags = int(own) | (int(d['stopped']) << 1)
            result += b'\x13' + variable8(96, b'\x04TFS1ROTR' + struct.pack('<II', client_actor, flags) + b'\0')
    elif kind == 'jet_state':
        visible = d['visible_teams']
        if (actor is not None and (visible is None or player.team in visible)
                and not mad_games.concealed(actor, player.team)):
            # JET1 byte 9 uses its top two bits only for repaired empty racks.
            # Ordinary counts and the damage byte retain their wire positions.
            racks = d['missiles'] | ((d.get('empty_wings', 0) & 3) << 6)
            body = struct.pack('<IbbbBBBBB', client_actor, *d['axes'], d['throttle'],
                               d['flags'], racks, int(d.get('damage', 0)) & 0x0F,
                               d.get('travel', 0))
            result += b'\x13' + variable8(96, b'\x05TFS1JET1' + body + b'\0')
    elif kind == 'flight_hud':
        if own:
            packed_ammo = (int(d['cannon_ammo']) & 0xFFFF) | ((int(d['missile_ammo']) & 0xFFFF) << 16)
            packed_state = (
                (int(d['hud_flags']) & 0xFF)
                | ((int(d['coll_pct']) & 0xFF) << 8)
                | ((int(d['cd_tenths']) & 0xFF) << 16)
                | ((int(d.get('aircraft_flags', 0)) & 0xFF) << 24)
            )
            payload = struct.pack(
                '<6fIII',
                float(d['speed_kmh']), float(d['alt_agl']), float(d['vspeed_ms']),
                float(d['yaw_deg']), float(d['pitch_deg']), float(d['roll_deg']),
                packed_ammo, packed_state, (int(d.get('rocket_ammo', 0)) & 0xFFFF)
                | ((int(d.get('seeker_range', 0)) & 0xFFFF) << 16),
            )
            # Keep the original nine telemetry words. The optional second
            # vector gives the pilot a tracking gate on the actual lock.
            point = d.get('seeker_point')
            target = b'\x03' + struct.pack('<3f', *point) if point is not None else b'\0'
            result += b'\x13' + variable8(96, b'\x0bTFS1FLHT' + payload + target)
    elif kind == 'radar_hud':
        if own:
            contacts = d.get('contacts', ())[:12]
            count = len(contacts)
            locked_idx = int(d.get('locked_idx', 0xFF)) & 0xFF
            packed_meta = (int(d['range_m']) & 0xFFFF) | (count << 16) | (locked_idx << 24)
            header = struct.pack(
                '<2fI3f',
                float(d['yaw_deg']), float(d['sweep_deg']), packed_meta,
                float(d.get('lock_dist_m', 0.0)),
                float(d.get('lock_vrad_ms', 0.0)),
                float(d.get('lock_alt_m', 0.0)),
            )
            body = struct.pack(f'<{count}I', *(int(c) & 0xFFFFFFFF for c in contacts)) if count else b''
            total_words = 2 + 6 + count
            result += b'\x13' + variable8(96, bytes([total_words]) + b'TFS1RADR' + header + body + b'\0')
    elif kind == 'aps_hud':
        if own:
            packed_meta = (
                (int(d['charges']) & 0xFF)
                | ((int(d['max_charges']) & 0xFF) << 8)
                | ((int(d.get('flags', 0)) & 0xFF) << 16)
                | ((int(d.get('last_event', 0)) & 0xFF) << 24)
            )
            ev_word = (int(d.get('event_val', 0)) & 0xFFFF) | ((int(d.get('event_seq', 0)) & 0xFFFF) << 16)
            payload = struct.pack(
                '<4I',
                packed_meta,
                max(0, int(d.get('cd_ms', 0))) & 0xFFFFFFFF,
                max(0, int(d.get('cd_total_ms', 0))) & 0xFFFFFFFF,
                ev_word,
            )
            result += b'\x13' + variable8(96, b'\x06TFS1APSH' + payload + b'\0')
    elif kind == 'killed':
        victim = arena.vehicles.get(event.target)
        if own and actor is not None and victim is not None and victim.team != actor.team:
            result += w.crew_voice_message(w.VOICE_ENEMY_KILLED)
        result += w.vehicle_property(client_target, 1, b'\0')
        if getattr(arena, 'battle_mode', None) == 'sense_leakage':
            result += w.uprising_wait_respawn_message(client_target, client_actor)
            if event.target == player.vehicle_id:
                result += clear_ability_slots(arena)
        # The vehicle still dies in the world. Keep its roster entry active
        # while it waits for the next life and update kills independently.
        if not d.get('keep_roster'):
            killed_pb = w.pb_int(1, client_target) + w.pb_int(2, client_actor)
            if d.get('ammo_bay_exploded'):
                killed_pb += w.pb_int(5, 1)
            result += w.arena_update(6, w.pb_blob(6, killed_pb))
            if victim is not None and getattr(arena, 'battle_mode', None) == uprising.GRAVITIZING:
                result += w.gravitizing_team_lives(arena, victim.team)
        if actor is not None:
            result += w.arena_update(5, w.pb_blob(5, w.pb_blob(1, w.pb_int(1, client_actor) + w.pb_int(2, actor.kills))))
            ctx.update_team_score = ctx.update_team_score or (
                getattr(arena, 'unlimited_lives', False) and arena.supremacy is None
                and getattr(arena, 'big_boss', None) is None)


_BOSS_SENSE_KINDS = frozenset((
    'boss_score', 'boss_picker', 'boss_health', 'max_health', 'boss_lives',
    'boss_role', 'boss_role_progress', 'boss_blast', 'bomber_blast', 'boss_role_effect',
    'supply_bonus', 'supply_pulse', 'sense_item', 'sense_item_notice', 'sense_respawn',
    'consumable_state', 'salvo_hud', 'autocannon_heat', 'hydro_hud', 'provision_effect', 'gravity_jump',
    'boss_vehicle_effects', 'mad_vehicle_effects', 'uprising_mark_fx',
    'sense_timed_ability_fx', 'sense_cutscene', 'gravitrap', 'gravitrap_expired', 'gravitrap_visual_change',
    'hazard_warning',
))


def _handle_boss_and_sense(w, ctx, event, actor, own, client_actor, d):
    arena = ctx.arena
    player = ctx.player
    result = ctx.result
    kind = event.kind
    if kind == 'boss_score':
        result += b''.join(w.team_points_message(team, score) for team, score in enumerate(d['tickets'], 1))
    elif kind == 'boss_picker' and own:
        result += boss_picker_message(arena, d['state'])
    elif kind in ('boss_health', 'max_health'):
        result += w.vehicle_property(event.actor, 13, struct.pack('<h', d['max_health']))
        result += w.vehicle_property(event.actor, 3, struct.pack('<h', d['health']))
        result += w.health_changed(event.actor, d['health'], 0)
    elif kind == 'boss_lives' and own:
        result += w.boss_lives_message(d['lives'])
    elif kind in ('boss_role', 'boss_role_progress'):
        result += w.boss_role_message(event.actor, d['role'], d['level'], d['progress'])
        if own and kind == 'boss_role':
            # Avatar property 21 uses the same card array as cell creation.
            result += w.uprising_offers_message(d['abilities'])
            for compact_id in reversed(d['previous']):
                # Native equipment state 255 removes its indexed slot. State 0
                # leaves its icon in the slot and only clears its activity.
                result += w.consumable_message(compact_id, 255)
            if supply := d.get('supply'):
                result += w.consumable_message(big_boss.SUPPLY_HUD_ID, **supply)
            result += ability_slot_message(arena, 4, d['level'] + 1 if d['role'] == big_boss.SUPPLIER else 0, 0)
    elif kind == 'hazard_warning' and own:
        result += w.hazard_warning_messages(client_actor, d['previous'], d['warning'])
    elif kind == 'supply_bonus' and own:
        result += supply_bonus_message(arena, d['level'])
    elif kind == 'supply_pulse' and actor.team == player.team:
        result += supply_pulse_message(arena, client_actor, d['position'])
    elif kind == 'sense_item':
        if d['state'] is None or own or actor is not None and not mad_games.concealed(actor, player.team):
            result += sense_item_message(arena, client_actor, d['state'], own=own)
    elif kind == 'sense_item_notice' and own:
        result += sense_item_notice_message(arena, d['reason'])
    elif kind == 'sense_respawn' and own:
        result += w.uprising_respawn_time_message(d['seconds'])
        if 'draw_ids' in d and not arena.finished_at:
            result += sense_draw_message(arena, d['draw_generation'], d['draw_ids'], d['seconds'])
    elif kind == 'salvo_hud' and own:
        # Drive the native-sprite SolSalvoArc right-of-reticle arc + charge sound in d3d11.dll.
        dur_ms = int(round(d['total'] * 1000.0)) if d['state'] == ACTIVE else 0
        result += w.salvo_hud_message(dur_ms)
    elif kind == 'autocannon_heat' and own:
        result += w.autocannon_hud_message(d['indicator'])
    elif kind == 'hydro_hud' and own:
        result += w.hydro_hud_message(d['code'])
    elif kind == 'consumable_state':
        if own:
            if getattr(arena, 'battle_mode', None) != 'sense_leakage':
                if level := big_boss.SUPPLY_LEVELS.get(d['compact_id']):
                    result += ability_slot_message(arena, 4, level, 0)
            slot = next((i for i, spec in enumerate(ability_specs(arena, actor))
                         if spec.ident == d['ident']), None)
            if slot is None:
                if d.get('instant'):
                    result += w.consumable_message(d['compact_id'], ACTIVE)
                result += w.consumable_message(big_boss.hud_consumable_id(d['compact_id']),
                                               d['state'], d['remaining'], d['total'])
            else:
                specs = ability_specs(arena, actor)
                result += assigned_ability_message(arena, slot, d['state'], d['remaining'], specs[slot])
        if ctx.public_parts is None:
            result += _public_equipment_change(w, arena, actor, client_actor, d)
        else:
            key = id(event)
            if (body := ctx.public_parts.get(key)) is None:
                body = ctx.public_parts[key] = _public_equipment_change(w, arena, actor, client_actor, d)
            result += body
    elif (kind == 'provision_effect' and not (own and d.get('skip_owner'))
          and (not d.get('allies_only') or actor.team == player.team)
          and (d.get('visible_teams') is None or player.team in d['visible_teams'])):
        result += w.provision_effect_message(client_actor, d['compact_id'], argument=d.get('argument', 0))
    elif kind == 'boss_blast':
        result += w.provision_effect_message(event.actor, big_boss.BLAST_WAVE.compact_id)
    elif kind == 'gravity_jump':
        result += w.provision_effect_message(client_actor, d['compact_id'])
    elif kind in ('bomber_blast', 'boss_role_effect'):
        result += w.provision_effect_message(client_actor, d['compact_id'])
    elif kind in ('boss_vehicle_effects', 'mad_vehicle_effects', 'uprising_mark_fx'):
        effects = (w._sense_effects(arena, event.actor)
                   if getattr(arena, 'sense_abilities', None) is not None else d['effects'])
        result += w.vehicle_client_effects_message(arena, client_actor, effects)
    elif kind == 'sense_timed_ability_fx':
        if (not own or not d.get('skip_owner')) and (
                not d['active'] or not mad_games.concealed(actor, player.team)):
            result += w.sense_timed_ability_fx_message(client_actor, d['compact_id'], d['active'])
    elif kind == 'sense_cutscene':
        if player.vehicle_id in (event.actor, event.target):
            result += cutscene_message(
                arena, d['cutscene_kind'], d['duration_ms'], d['attacker_pos'], d['target_pos'],
                launch_yaw=d.get('launch_yaw', 0.))
    elif kind in ('gravitrap', 'gravitrap_expired', 'gravitrap_visual_change'):
        ctx.update_gravity_traps = True


def _handle_uprising_and_mad(w, ctx, event, actor, own, client_actor, d, media):
    arena = ctx.arena
    player = ctx.player
    result = ctx.result
    kind = event.kind
    if kind == 'uprising_elixir' and own:
        result += w.uprising_elixir_message(d['balance'])
    elif kind == 'uprising_clock' and own:
        result += w.uprising_respawn_time_message(d['seconds'])
    elif kind == 'uprising_offers' and own:
        result += w.uprising_offers_message(d['offers'])
    elif kind == 'uprising_shot_upgrade':
        if own and getattr(arena, 'sense_abilities', None) is None:
            seconds = (int if uprising.effects(arena).gravitizing else math.ceil)(d['cooldown'])
            result += w.consumable_message(d['compact_id'], COOLDOWN, seconds, seconds)
        if d['compact_id'] in (uprising.INFERNO.compact_id, uprising.GRAVITIZING_INFERNO.compact_id):
            result += w.uprising_inferno_effect_message(d['point'])
    elif kind == 'uprising_shot_upgrade_ready' and own:
        result += w.consumable_message(d['compact_id'], READY)
    elif kind == 'uprising_shot_upgrade_cooldown' and own:
        seconds = int if uprising.effects(arena).gravitizing else math.ceil
        result += w.consumable_message(d['compact_id'], COOLDOWN,
                                       seconds(d['remaining']), seconds(d['total']))
    elif kind == 'uprising_inferno_fx' and not (own and d.get('skip_owner')):
        result += w.uprising_inferno_effect_message(d['point'])
    elif kind == 'uprising_lightning_fx' and not (own and d.get('skip_owner')):
        start = arena.vehicles.get(d['start_entity'])
        target = arena.vehicles.get(event.target)
        if start and target and not (mad_games.concealed(start, player.team)
                                     or mad_games.concealed(target, player.team)):
            result += w.uprising_lightning_effect_message(vehicle_wire_id(arena, start.entity_id), d)
    elif kind == 'uprising_respawn':
        if own:
            result += w.uprising_offers_message(d['offers'])
            result += w.uprising_respawn_time_message(d['seconds'])
        result += w.uprising_wait_respawn_message(event.actor, event.target)
        if arena.uprising.gravitizing:
            result += w.gravitizing_team_lives(arena, actor.team)
    elif kind == 'mad_observation_warning' and own:
        result += w.observed_status_message(event.actor, d['observed'])
        if d['observed']:
            result += w.crew_voice_message(w.SOUND_PLAYER_SIGHTED)
    elif kind == 'mad_cloak':
        viewers = d.get('viewers')
        if actor.team != player.team and (viewers is None or player.team in viewers):
            viewer = arena.vehicles[player.vehicle_id]
            ctx.update_revenge_targets |= (event.actor, actor.generation) in viewer.mad_revenge
            hidden = d['enabled']
            supply_modifiers = d.get('supply_modifiers')
            if supply_modifiers is not None and hidden:
                result += w.state_modifiers_message(client_actor,
                    w._visible_modifiers(arena, player, actor, supply_modifiers, hidden=True))
            pose = w.chameleon_pose(d['pose']) if hidden else d['pose']
            result += b'\x14' + struct.pack('<III6f', client_actor, arena.space_id, 0,
                                            *pose.position, pose.roll, pose.pitch, pose.yaw)
            ctx.enemy_sighted |= not d['enabled'] and actor.alive
            if not d['enabled'] and actor.alive:
                health = d.get('health', actor.health)
                result += w.vehicle_property(client_actor, 3, struct.pack('<h', health))
                result += w.health_changed(client_actor, health, 0)
            if supply_modifiers is not None and not hidden:
                result += w.state_modifiers_message(client_actor, supply_modifiers)
            if actor.alive and getattr(arena, 'sense_abilities', None) is not None:
                equipment = getattr(arena, 'sense_equipment', None)
                if equipment is not None and equipment.equipped(actor):
                    if hidden:
                        result += sense_item_message(arena, client_actor, None)
                    else:
                        result += w._sense_item_snapshot(arena, player, actor)
                now = arena.simulation_time
                curse = arena.sense_hell.curses.get(actor.entity_id)
                if curse is not None and now < curse.end:
                    result += w.provision_effect_message(client_actor, uprising.CURSE.compact_id,
                                                         argument=int(hidden))
                for spec in (mad_games.REFLECTOR, uprising.BERSERK, *mad_games.SENSE_BOOST_FX):
                    if mad_games.active(actor, spec, now):
                        result += w.sense_timed_ability_fx_message(client_actor, spec.compact_id, not hidden)
            if media is not None:
                result += b''.join(media.snapshot(arena, player, vehicle_wire_id,
                                                  actor=event.actor, hide=hidden))
            if not hidden and w._can_view_reload(arena, player, actor):
                ctx.allied_reload.add(event.actor)
    elif kind == 'uprising_cloak_fx' and actor.team == player.team:
        state = uprising.effects(arena)
        result += w.uprising_effect_message(state, event.actor, d['compact_id'], int(d['active']))
        spec = state.respawn_cloak
        if d['compact_id'] == spec.compact_id:
            status = ACTIVE if d['active'] else COOLDOWN
            result += w.active_equipment_message(arena, actor,
                ((spec.ident, status, d['at'], d.get('duration', spec.duration)),),
                entity_id=client_actor)
    elif kind == 'mad_revenge_targets' and own:
        ctx.update_revenge_targets = True
    elif kind == 'mad_reflector_fx':
        visible = d.get('visible_teams')
        can_see = (visible is None or player.team in visible) if 'visible_teams' in d else (
            actor.team == player.team or d['spotted'])
        if (not own or not d.get('skip_owner')) and can_see:
            result += w.provision_effect_message(
                event.actor, mad_games.REFLECTOR.compact_id, argument=int(not d['active']))
    elif kind == 'mad_chameleon_fx':
        viewers = d.get('viewers')
        visible = d['spotted'] if viewers is None else player.team in viewers
        if (not own or not d.get('skip_owner')) and (actor.team == player.team or visible):
            # MadgamesMoonwalkEffectHandler consumes argument 1 on
            # activation and 0 on exit, using the pinned client assets.
            result += w.provision_effect_message(
                event.actor, mad_games.CHAMELEON.compact_id, argument=int(d['active']))
    elif kind == 'mad_regenerator_fx':
        healer = arena.vehicles[event.target]
        if not (mad_games.concealed(actor, player.team) or mad_games.concealed(healer, player.team)):
            # The pinned LifestealHeal handler uses zero for self-healing
            # and the healer's entity ID for a heal on another vehicle.
            result += w.provision_effect_message(event.actor, mad_games.REGENERATOR_EFFECT,
                                                 argument=0 if actor is healer else healer.entity_id)
    elif kind == 'uprising_play_dead_fx' and own and getattr(arena, 'sense_match', None):
        # The stock FakeDeathHandler changes the model without touching
        # the owner's authoritative HP or triggering the respawn UI.
        result += w.sense_timed_ability_fx_message(client_actor, uprising.PLAY_DEAD.compact_id, d['active'])
    elif kind == 'uprising_play_dead_fx' and actor.team != player.team:
        # Only the observer's model and HP marker change. Arena kill,
        # respawn and scoreboard messages still use the real tank state.
        health = 0 if d['active'] else d['health']
        result += w.vehicle_property(event.actor, 3, struct.pack('<h', health))
        result += w.vehicle_property(event.actor, 1, bytes([health > 0]))
        # Both edges must notify the native health listener. Calling
        # it only on revival leaves the enemy HP marker in its dead state.
        # Attacker zero gives the enemy observer the red damage marker
        # without crediting the visual hit to that player.
        result += w.health_changed(event.actor, health, 0)
        if not d['active'] and w._can_view_reload(arena, player, actor):
            ctx.allied_reload.add(event.actor)
    elif kind == 'uprising_curse_fx':
        if not d['active'] or not mad_games.concealed(actor, player.team):
            # CurseEffectHandler starts with argument zero.
            state = uprising.effects(arena)
            result += w.uprising_effect_message(state, event.actor, state.curse.compact_id, int(not d['active']))
    elif kind == 'uprising_tornado_fx':
        if not mad_games.concealed(actor, player.team):
            # Keep Sense's short effect on its own client bridge.
            result += w.uprising_effect_message(arena.uprising, client_actor, uprising.TORNADO.compact_id, 0)
    elif kind == 'uprising_rewind_fx':
        if (not own or not d.get('skip_owner')) and not mad_games.concealed(actor, player.team):
            modifiers = w._visible_modifiers(arena, player, actor, d['modifiers'])
            result += w.uprising_rewind_effect_message(client_actor, modifiers)


def event_messages(arena, player, events, *, public_parts=None):
    from . import battle as w

    events = tuple(events)
    timeline = getattr(arena, 'time_stop', None)
    if timeline is not None and timeline.account == player.account_id:
        events = tuple(event for event in events if event.kind.startswith('time_stop_'))
    ctx = _EventState(arena, player, public_parts)
    media = getattr(arena, 'sense_media', None)
    for event in events:
        actor = arena.vehicles.get(event.actor)
        own = event.actor == player.vehicle_id
        client_actor = event.actor if event.client_actor is None else event.client_actor
        client_target = event.target if event.client_target is None else event.client_target
        d = event.data
        reflector_hit = (d.get('reflector_hit') and actor is not None
                         and not mad_games.concealed(actor, player.team)
                         and not mad_games.concealed(arena.vehicles[event.target], player.team))
        kind = event.kind
        if (kind in ('ready', 'reload', 'pump_reload') and not own
                and actor is not None and w._can_view_reload(arena, player, actor)):
            ctx.allied_reload.add(event.actor)
        if kind == 'football_goal':
            from .battle_chat import COMMON_CHANNEL, PUSH, TEXT_ACTION, chat_action
            ctx.update_team_score = True
            left, right = d['score']
            text = f"GOAL! Team {d['team']} scores ({left} : {right})"
            ctx.result += chat_action(TEXT_ACTION, PUSH, 0, COMMON_CHANNEL, 'Solbreaker', text)
        elif media is not None and kind.startswith('sense_media_'):
            ctx.result += sense_media.event_message(arena, player, event, client_actor, public_parts=public_parts)
        elif kind.startswith('time_stop_'):
            _handle_time_stop(w, ctx, event, actor, own, client_actor, d, media)
        elif kind in _PRACTICE_KINDS:
            _handle_practice(w, ctx, event, actor, own, client_actor, d)
        elif kind in _LIFECYCLE_KINDS:
            _handle_lifecycle(w, ctx, event, actor, own, client_actor, d)
        elif kind in _WEAPON_DAMAGE_KINDS:
            _handle_weapons_and_damage(w, ctx, event, actor, own, client_actor, client_target, d, reflector_hit)
        elif kind in _BOSS_SENSE_KINDS:
            _handle_boss_and_sense(w, ctx, event, actor, own, client_actor, d)
        else:
            _handle_uprising_and_mad(w, ctx, event, actor, own, client_actor, d, media)
    result = ctx.result
    if ctx.enemy_sighted:
        result += w.crew_voice_message(w.SOUND_ENEMY_SIGHTED)
    if getattr(arena, 'sense_match', None) and (ctx.update_revenge_targets or ctx.update_gravity_traps):
        result += w.sense_avatar_effects_message(arena, arena.vehicles[player.vehicle_id], w.public_gravity_traps(arena))
    else:
        if ctx.update_revenge_targets:
            result += w.revenge_targets_message(arena, arena.vehicles[player.vehicle_id])
        if ctx.update_gravity_traps:
            result += w.gravity_traps_message(w.public_gravity_traps(arena))
    if ctx.update_team_score:
        result += w.team_kill_score(arena, player)
    # Reload and pump edges can share one step. Send one final authoritative
    # readiness per ally so a pump refill cannot overwrite an intershot gate.
    for entity in sorted(ctx.allied_reload):
        result += w.allied_reload_message(arena, player, arena.vehicles[entity])
    if ctx.changed_destructibles:
        state = w.destructible_state(arena)
        assets = arena.world.assets.destructibles
        state.dirty = {(key >> 16, 3 if assets[key].kind == 8 else 2 if assets[key].kind == 5 else 1)
                       for key in ctx.changed_destructibles}
        result += state.updates()
    return bytes(result)
