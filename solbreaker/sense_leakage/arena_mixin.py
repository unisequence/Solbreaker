"""Sense Leakage arena setup and view helpers mixed into Arena."""
from copy import copy
import dataclasses

from .. import big_boss
from ..aiming import GunAim
from ..bot_ai import BotDirector, TrainingBot
from ..bot_roster import vehicle_class
from ..collision import Pose
from ..consumables import ConsumableState
from ..entities import Player, TrainingSpawnUnavailable, Vehicle
from . import match as sense_rules


class _ArenaSenseMixin:
    def _sense_provision(self, vehicle, spec):
        return self.sense_match is not None and big_boss.carries(vehicle.consumables[3:], spec)

    def sense_bot_slot(self):
        if not (self.sense_match or self.sense_lobby) or self.finished_at:
            return None
        seats = range(self.entity_base + 200, self.entity_base + 200 + sense_rules.CAPACITY)
        for eid in seats:
            if eid not in self.vehicles:
                return eid
        departed = [p.vehicle_id for p in self.players.values() if not p.attached]
        if departed:
            return min(departed)
        candidates = [v for v in self.vehicles.values() if v.account_id is None and
                      getattr(self.time_stop, 'entity', None) != v.entity_id]
        selected = min(candidates, key=lambda v: (v.kills, v.damage, v.entity_id), default=None)
        return selected.entity_id if selected else None

    def add_sense_player(self, account, scene, *, entity_id=None):
        """Atomically seat a joining human in the same live simulation."""
        if not (self.sense_match or self.sense_lobby) or self.finished_at or self.retiring or self.closed:
            raise ValueError('Sense arena is unavailable')
        aid = account['id']
        previous = self.players.get(aid)
        if type(aid) is not int or aid <= 0 or previous is not None and previous.attached:
            raise ValueError('Sense account already seated or invalid')
        entity = previous.vehicle_id if previous else (self.sense_bot_slot() if entity_id is None else entity_id)
        if previous is not None and entity_id is not None and previous.vehicle_id != entity_id:
            raise ValueError('Rejoin must use the previous seat')
        if entity is None or entity not in range(self.entity_base+200, self.entity_base+200+sense_rules.CAPACITY):
            raise ValueError('No sense seat available')
        old = self.vehicles.get(entity)
        if old is not None and (old.account_id is not None and self.players[old.account_id].attached
                                or entity == getattr(self.time_stop, 'entity', None)):
            raise ValueError('Sense seat is occupied')
        index = entity - self.entity_base - 200
        team = index + 1 if self.sense_match else account.get('team', index % 2 + 1)
        if old and self.sense_match:
            team = self._sense_next_team
        x, z, yaw = self.sense_seats[index]
        definition = getattr(scene, 'definition', None)
        descriptor = definition.descriptor if definition is not None else old.descriptor if old else b''
        pose = Pose((x, self.terrain.height(x,z), z), yaw)
        vehicle = Vehicle(entity, aid, account['nickname'], team, descriptor, pose,
                          generation=old.generation+1 if old else 0,
                          loadout_ammo=account.get('ammo'), camouflage=account.get('camouflage', 0),
                          loadout_shells=tuple(account['shells']) if account.get('shells') is not None else None,
                          consumables=tuple(ConsumableState(spec) if spec else None for spec in account.get('consumables', ())))
        vehicle.definition = definition
        if self.team_spotting:
            vehicle.mad_unspotted = True
        if self.sense_spotting:
            vehicle.sense_spotted_by = {}
        if self.sense_lobby:
            vehicle.consumables = ()
        vehicle.consumable_clock = self.simulation_time
        self._configure_ammunition(vehicle)
        if self.world is not None:
            pads = (self.sense_match.respawns(vehicle, self.vehicles) if self.sense_match else
                    (self.sense_seats[index], *self.sense_seats))
            place = self.world.replace_training_body if old else self.world.add_sense_body
            pose = place(entity, scene, pads, check_slope=bool(self.sense_match))
            if pose is None:
                raise TrainingSpawnUnavailable('No clear footprint for this tank')
            vehicle.pose = pose
        if old is not None:
            self._clear_vehicle_motion(old)
            self._set_hazard_warning(old, None)
            self.ram_detached_hulls.discard(entity)
            self._retire_ram_turret(entity)
            if self.sense_match:
                self._sense_next_team += 1
                self.sense_media.stop_owner(self, entity)
                self.sense_abilities.remove(self, old, self.simulation_time)
                self._clear_boss_vehicle(old, self.simulation_time)
                self._clear_owned_irradiation(old)
                self._clear_mad_irradiator(old)
                self._clear_sense_hell_life(entity)
                self._cancel_practice_projectiles({entity})
                for target_id, fire in self.fires.items():
                    if fire.active and (target_id == entity or fire.source == entity):
                        self._stop_fire(self.vehicles[target_id], self.simulation_time, 'seat_change')
                for target_id, (source, _, _) in tuple(self.pending_ignitions.items()):
                    if entity in (target_id, source):
                        self.pending_ignitions.pop(target_id)
            if old.account_id is not None:
                old_player = self.players.pop(old.account_id)
                self.hangar_players.discard(old.account_id)
                self.autopilot_accounts -= {old.account_id}
                if self.sense_match:
                    self.sense_departed.setdefault(old.account_id, []).append((old_player, dataclasses.replace(old)))
            elif self.sense_match:
                self.sense_retired_bots.append(dataclasses.replace(old))
            self.training_bots.pop(entity, None)
            self.disabled_training_bots.discard(entity)
            self.sense_bot_votes.pop(entity, None)
            self._lose_target(entity)
            self.respawn_at.pop(entity, None)
            if self.bot_director:
                self.bot_director.orders.forget_enemy(entity)
                if self.bot_director.navigation:
                    self.bot_director.navigation.cancel(entity)
        self.training_bot = next(iter(self.training_bots.values()), None)
        self.vehicles[entity] = vehicle
        player = Player(aid, vehicle.nickname, self.entity_base+101+index, entity, team)
        player.sense_intro_pending = self.sense_match is not None
        player.inventory_id = account.get('inventory_id')
        self.players[aid] = player
        self.spawn_slots[entity] = (team, index)
        if self.world is not None:
            self._configure_battle_vehicle(vehicle, scene)
        elif definition:
            vehicle.max_health = vehicle.health = definition.health
            vehicle.gun = GunAim(definition.aiming)
        if self.sense_abilities:
            self.sense_abilities.spawn(vehicle, arena=self)
        if self.recon is not None:
            self.recon.remove_vehicle(entity)
        if self.sense_match and account.get('sense_autopilot'):
            self.autopilot_accounts |= {aid}
            ai = TrainingBot(entity, self.room_settings.bot_difficulty, vehicle_class=vehicle_class(self._boss_game, definition))
            self.training_bots[entity] = ai
            self.training_bot = self.training_bot or ai
            if self.bot_director is None:
                self.bot_director = BotDirector(self)
            self.bot_director.phases[entity] = index % self.bot_director.DECISION_TICKS
        self._refresh_training_geometry()
        self.motion_frame = None
        self._record_motion_frame(self.simulation_time)
        self.emit('sense_join', entity, replaced=old is not None)
        return entity

    def _sense_placement(self, vehicle):
        pads = self.sense_match.respawns(vehicle, self.vehicles) if self.sense_match else self.sense_seats
        clear = getattr(self.world, 'sense_spawn_clear', None) if self.sense_match else None
        for x, z, yaw in pads:
            pose = self.world.training_placement(vehicle.entity_id, x, z, yaw, stationary=True)
            if (pose is not None
                    and max(abs(pose.pitch), abs(pose.roll)) <= self.world.assets_for(vehicle.entity_id).max_slope
                    and (clear is None or clear(pose))):
                return pose
        return None

    def sense_vote_positions(self):
        if not self.sense_lobby:
            return ()
        if self.world is None and hasattr(self, 'owner_vote_positions'):
            return self.owner_vote_positions
        return tuple((v.account_id if v.account_id is not None else -v.entity_id, v.pose.position)
                     for v in self.vehicles.values() if v.alive and
                     (v.account_id is None and v.entity_id in self.training_bots or v.account_id in self.players
                      and self.players[v.account_id].loaded and self.players[v.account_id].attached))

    def sense_result_view(self, account_id):
        if account_id in self.players or account_id not in self.sense_departed:
            return self
        player, vehicle = self.sense_departed[account_id][-1]
        view = copy(self)
        view.players = dict(self.players)
        view.players[account_id] = player
        view.vehicles = dict(self.vehicles)
        view.vehicles[vehicle.entity_id] = vehicle
        return view

    def sense_ready_draw(self, player):
        if player.sense_intro_pending and self.started and not self.finished_at:
            player.sense_intro_pending = False
            player.sense_intro_until = self.simulation_time + sense_rules.INTRO_SECONDS

    def _set_sense_spotted(self, vehicle, viewers, now):
        previous = vehicle.sense_spotted_by or {}
        vehicle.sense_spotted_by = viewers
        vehicle.mad_unspotted = not viewers
        lost = previous.keys() - viewers.keys()
        if lost:
            self._lose_target(vehicle.entity_id, include_owner=False, observer_teams=lost)
        for hidden, teams in ((True, lost), (False, viewers.keys() - previous.keys())):
            if teams:
                self._emit_mad_visibility(vehicle, hidden, viewers=tuple(sorted(teams)))
        self._publish_mad_visibility(vehicle, vehicle.mad_cloaked or vehicle.mad_unspotted, now)
