"""Sense Leakage game-mode rule object (replaces _ArenaSenseMixin)."""
from __future__ import annotations

from copy import copy
import dataclasses

from .. import big_boss
from ..aiming import GunAim
from ..bot_ai import BotDirector, TrainingBot
from ..bot_roster import vehicle_class
from ..collision import Pose
from ..consumables import ConsumableState
from ..entities import Player, TrainingSpawnUnavailable, Vehicle
from ..mode_rules import BaseModeRules
from . import match as sense_rules


class SenseModeRules(BaseModeRules):
    """Rule object handling Sense Leakage seats, spawns, visibility and result views."""

    def __init__(self, arena):
        self.arena = arena

    def on_spawn(self, arena, vehicle, *, now: float) -> None:
        if arena.sense_abilities:
            arena.sense_abilities.spawn(vehicle, arena=arena)

    def on_step(self, arena, dt: float, now: float) -> None:
        if arena.sense_equipment is not None:
            arena.sense_equipment.tick(arena, now)
        if getattr(arena, '_fish_beatdowns', None):
            from . import fish as sense_fish
            sense_fish.advance_beatdowns(arena, now)
        if arena.sense_media is not None and not arena.finished_at:
            arena.sense_media.tick(arena, now)
            if arena.sense_media_demo is not None and arena.started:
                arena.sense_media_demo.tick(arena, now)

    def has_provision(self, vehicle, spec) -> bool:
        arena = self.arena
        return arena.sense_match is not None and big_boss.carries(vehicle.consumables[3:], spec)

    def bot_slot(self):
        arena = self.arena
        if not (arena.sense_match or arena.sense_lobby) or arena.finished_at:
            return None
        seats = range(arena.entity_base + 200, arena.entity_base + 200 + sense_rules.CAPACITY)
        for eid in seats:
            if eid not in arena.vehicles:
                return eid
        departed = [p.vehicle_id for p in arena.players.values() if not p.attached]
        if departed:
            return min(departed)
        candidates = [v for v in arena.vehicles.values() if v.account_id is None and
                      getattr(arena.time_stop, 'entity', None) != v.entity_id]
        selected = min(candidates, key=lambda v: (v.kills, v.damage, v.entity_id), default=None)
        return selected.entity_id if selected else None

    def add_player(self, account, scene, *, entity_id=None):
        """Atomically seat a joining human in the same live simulation."""
        arena = self.arena
        if not (arena.sense_match or arena.sense_lobby) or arena.finished_at or arena.retiring or arena.closed:
            raise ValueError('Sense arena is unavailable')
        aid = account['id']
        previous = arena.players.get(aid)
        if type(aid) is not int or aid <= 0 or previous is not None and previous.attached:
            raise ValueError('Sense account already seated or invalid')
        entity = previous.vehicle_id if previous else (self.bot_slot() if entity_id is None else entity_id)
        if previous is not None and entity_id is not None and previous.vehicle_id != entity_id:
            raise ValueError('Rejoin must use the previous seat')
        if entity is None or entity not in range(arena.entity_base+200, arena.entity_base+200+sense_rules.CAPACITY):
            raise ValueError('No sense seat available')
        old = arena.vehicles.get(entity)
        if old is not None and (old.account_id is not None and arena.players[old.account_id].attached
                                or entity == getattr(arena.time_stop, 'entity', None)):
            raise ValueError('Sense seat is occupied')
        index = entity - arena.entity_base - 200
        team = index + 1 if arena.sense_match else account.get('team', index % 2 + 1)
        if old and arena.sense_match:
            team = arena._sense_next_team
        x, z, yaw = arena.sense_seats[index]
        definition = getattr(scene, 'definition', None)
        descriptor = definition.descriptor if definition is not None else old.descriptor if old else b''
        pose = Pose((x, arena.terrain.height(x, z), z), yaw)
        vehicle = Vehicle(entity, aid, account['nickname'], team, descriptor, pose,
                          generation=old.generation+1 if old else 0,
                          loadout_ammo=account.get('ammo'), camouflage=account.get('camouflage', 0),
                          loadout_shells=tuple(account['shells']) if account.get('shells') is not None else None,
                          consumables=tuple(ConsumableState(spec) if spec else None for spec in account.get('consumables', ())))
        vehicle.definition = definition
        if arena.team_spotting:
            vehicle.mad_unspotted = True
        if arena.sense_spotting:
            vehicle.sense_spotted_by = {}
        if arena.sense_lobby:
            vehicle.consumables = ()
        vehicle.consumable_clock = arena.simulation_time
        arena._configure_ammunition(vehicle)
        if arena.world is not None:
            pads = (arena.sense_match.respawns(vehicle, arena.vehicles) if arena.sense_match else
                    (arena.sense_seats[index], *arena.sense_seats))
            place = arena.world.replace_training_body if old else arena.world.add_sense_body
            pose = place(entity, scene, pads, check_slope=bool(arena.sense_match))
            if pose is None:
                raise TrainingSpawnUnavailable('No clear footprint for this tank')
            vehicle.pose = pose
        if old is not None:
            arena._clear_vehicle_motion(old)
            arena._set_hazard_warning(old, None)
            arena.ram_detached_hulls.discard(entity)
            arena._retire_ram_turret(entity)
            if arena.sense_match:
                arena._sense_next_team += 1
                arena.sense_media.stop_owner(arena, entity)
                arena.sense_abilities.remove(arena, old, arena.simulation_time)
                arena._clear_boss_vehicle(old, arena.simulation_time)
                arena._clear_owned_irradiation(old)
                arena._clear_mad_irradiator(old)
                arena._clear_sense_hell_life(entity)
                arena._cancel_practice_projectiles({entity})
                for target_id, fire in arena.fires.items():
                    if fire.active and (target_id == entity or fire.source == entity):
                        arena._stop_fire(arena.vehicles[target_id], arena.simulation_time, 'seat_change')
                for target_id, (source, _, _) in tuple(arena.pending_ignitions.items()):
                    if entity in (target_id, source):
                        arena.pending_ignitions.pop(target_id)
            if old.account_id is not None:
                old_player = arena.players.pop(old.account_id)
                arena.hangar_players.discard(old.account_id)
                arena.autopilot_accounts -= {old.account_id}
                if arena.sense_match:
                    arena.sense_departed.setdefault(old.account_id, []).append((old_player, dataclasses.replace(old)))
            elif arena.sense_match:
                arena.sense_retired_bots.append(dataclasses.replace(old))
            arena.training_bots.pop(entity, None)
            arena.disabled_training_bots.discard(entity)
            arena.sense_bot_votes.pop(entity, None)
            arena._lose_target(entity)
            arena.respawn_at.pop(entity, None)
            if arena.bot_director:
                arena.bot_director.orders.forget_enemy(entity)
                if arena.bot_director.navigation:
                    arena.bot_director.navigation.cancel(entity)
        arena.training_bot = next(iter(arena.training_bots.values()), None)
        arena.vehicles[entity] = vehicle
        player = Player(aid, vehicle.nickname, arena.entity_base+101+index, entity, team)
        player.sense_intro_pending = arena.sense_match is not None
        player.inventory_id = account.get('inventory_id')
        arena.players[aid] = player
        arena.spawn_slots[entity] = (team, index)
        if arena.world is not None:
            arena._configure_battle_vehicle(vehicle, scene)
        elif definition:
            vehicle.max_health = vehicle.health = definition.health
            vehicle.gun = GunAim(definition.aiming)
        arena._spawn_mode_rules(vehicle, now=arena.simulation_time)
        if arena.recon is not None:
            arena.recon.remove_vehicle(entity)
        if arena.sense_match and account.get('sense_autopilot'):
            arena.autopilot_accounts |= {aid}
            ai = TrainingBot(entity, arena.room_settings.bot_difficulty,
                             vehicle_class=vehicle_class(arena._boss_game, definition))
            arena.training_bots[entity] = ai
            arena.training_bot = arena.training_bot or ai
            if arena.bot_director is None:
                arena.bot_director = BotDirector(arena)
            arena.bot_director.phases[entity] = index % arena.bot_director.DECISION_TICKS
        arena._refresh_training_geometry()
        arena.motion_frame = None
        arena._record_motion_frame(arena.simulation_time)
        arena.emit('sense_join', entity, replaced=old is not None)
        return entity

    def placement(self, vehicle):
        arena = self.arena
        pads = arena.sense_match.respawns(vehicle, arena.vehicles) if arena.sense_match else arena.sense_seats
        clear = getattr(arena.world, 'sense_spawn_clear', None) if arena.sense_match else None
        for x, z, yaw in pads:
            pose = arena.world.training_placement(vehicle.entity_id, x, z, yaw, stationary=True)
            if (pose is not None
                    and max(abs(pose.pitch), abs(pose.roll)) <= arena.world.assets_for(vehicle.entity_id).max_slope
                    and (clear is None or clear(pose))):
                return pose
        return None

    def vote_positions(self):
        arena = self.arena
        if not arena.sense_lobby:
            return ()
        if arena.world is None and hasattr(arena, 'owner_vote_positions'):
            return arena.owner_vote_positions
        return tuple((v.account_id if v.account_id is not None else -v.entity_id, v.pose.position)
                     for v in arena.vehicles.values() if v.alive and
                     (v.account_id is None and v.entity_id in arena.training_bots or v.account_id in arena.players
                      and arena.players[v.account_id].loaded and arena.players[v.account_id].attached))

    def result_view(self, account_id):
        arena = self.arena
        if account_id in arena.players or account_id not in arena.sense_departed:
            return arena
        player, vehicle = arena.sense_departed[account_id][-1]
        view = copy(arena)
        view.players = dict(arena.players)
        view.players[account_id] = player
        view.vehicles = dict(arena.vehicles)
        view.vehicles[vehicle.entity_id] = vehicle
        return view

    def ready_draw(self, player):
        arena = self.arena
        if player.sense_intro_pending and arena.started and not arena.finished_at:
            player.sense_intro_pending = False
            player.sense_intro_until = arena.simulation_time + sense_rules.INTRO_SECONDS

    def set_spotted(self, vehicle, viewers, now):
        arena = self.arena
        previous = vehicle.sense_spotted_by or {}
        vehicle.sense_spotted_by = viewers
        vehicle.mad_unspotted = not viewers
        lost = previous.keys() - viewers.keys()
        if lost:
            arena._lose_target(vehicle.entity_id, include_owner=False, observer_teams=lost)
        for hidden, teams in ((True, lost), (False, viewers.keys() - previous.keys())):
            if teams:
                arena._emit_mad_visibility(vehicle, hidden, viewers=tuple(sorted(teams)))
        arena._publish_mad_visibility(vehicle, vehicle.mad_cloaked or vehicle.mad_unspotted, now)
