"""Uprising / Hell Games mode helpers mixed into Arena."""
from copy import copy
import dataclasses
import math
import time

from . import mad_games, sandbox, uprising
from .aiming import wrap
from .bot_ai import TrainingBot
from .consumables import ConsumableState
from .modules import (AMMO_RACK_EXTRA as _AMMO_RACK_EXTRA, ENGINE_EXTRA as _ENGINE_EXTRA,
                      FUEL_EXTRA as _FUEL_EXTRA, GUN_EXTRA as _GUN_EXTRA,
                      TRACK_EXTRAS as _TRACK_EXTRAS)


class _ArenaUprisingMixin:
    def uprising_team_lives(self, team):
        """Count future lives on the respawn screen as well as active tanks."""
        return sum(self.uprising.remaining(tank.entity_id) for tank in self._mode_vehicles()
                   if tank.team == team and (tank.alive or tank.entity_id in self.respawn_at))

    def _add_uprising_respawn_cloak(self, vehicle, now):
        cloak = ConsumableState(self.uprising.respawn_cloak)
        if self.uprising.gravitizing:
            uprising.gravitizing_timers(cloak, vehicle.definition)
        cloak.activate(now)
        vehicle.consumables = tuple(slot for slot in vehicle.consumables
                                    if slot is None or slot.spec not in uprising.RESPAWN_CLOAKS) + (cloak,)

    def select_uprising_upgrade(self, account_id, compact_id, selected, now=None):
        if self.uprising is None:
            return False
        self.step(time.monotonic() if now is None else now)
        player = self.players[account_id]
        entity = player.vehicle_id
        if (self.finished_at or not player.attached or not player.loaded
                or self.vehicles[entity].alive or entity not in self.respawn_at):
            return False
        balance = self.uprising.select(entity, compact_id, selected)
        if balance is None:
            return False
        self.emit('uprising_elixir', entity, balance=balance)
        self.emit('uprising_offers', entity, offers=self.uprising.offers(entity))
        return True

    def _advance_uprising_income(self, now):
        if not self.started:
            return
        points = self.uprising.income_since_tick(now - self.started)
        if points:
            for vehicle in self.vehicles.values():
                if self._player_attached(vehicle):
                    self._award_elixir(vehicle, points)

    def _training_bot_uprising_mobility(self, bot, target, now):
        if (target is None or bot.mad_cloaked or not bot.flags & TrainingBot.REVERSE
                or bot.health > bot.max_health * .5 or bot.reload_at <= now + 1.):
            return
        shadow = next((slot for slot in bot.consumables if slot and slot.spec in uprising.MANUAL_CLOAKS), None)
        if shadow is not None and now >= shadow.ready_at:
            self._activate_consumable(bot, shadow, now)

    def _activate_uprising_play_dead(self, vehicle, ability, now):
        if not self._activate_consumable(vehicle, ability, now):
            return False
        self._stop_fire(vehicle, now, 'play_dead', fire_advanced=True)
        self._clear_uprising_mark(vehicle.entity_id)
        self._clear_uprising_curse(vehicle.entity_id)
        return True

    def _end_uprising_play_dead(self, vehicle, at):
        for slot in vehicle.consumables:
            if slot and slot.spec is uprising.PLAY_DEAD and slot.stop(at):
                self._consumables(vehicle, max(self.simulation_time, vehicle.consumable_clock, at))
                return True
        return False

    @property
    def hell_effects(self):
        return uprising.effects(self)

    def _uprising_blocks_shell(self, target, shot, at):
        key = (shot, target.entity_id)
        if key in self.hell_effects.protected_shots:
            return True
        if self._end_uprising_play_dead(target, at):
            self.hell_effects.protected_shots.add(key)
            return True
        return False

    def _rewind_modules(self):
        return ((_ENGINE_EXTRA, self.engines), (_AMMO_RACK_EXTRA, self.ammo_racks),
                (_FUEL_EXTRA, self.fuels), (_GUN_EXTRA, self.guns))

    def _record_uprising_rewinds(self, now):
        if self.world is None:
            return
        for tank in self.vehicles.values():
            if (not tank.alive or not self._player_attached(tank)
                    or not any(slot and slot.spec is uprising.TIME_JUMP for slot in tank.consumables)):
                continue
            entity = tank.entity_id
            self.hell_effects.record(entity, uprising.RewindFrame(
                now, tank.pose, copy(self.world.motion[entity]), tank.speed, tank.health,
                tuple((part, state.shifted(0.)) for part, state in tank.tracks.items()),
                tuple((part, copy(states[entity])) for part, states in self._rewind_modules() if entity in states),
                tuple((index, person.injured) for index, person in self.crews.get(entity, {}).items()),
            ))

    def _activate_uprising_time_jump(self, tank, ability, now):
        entity = tank.entity_id
        frame = self.hell_effects.rewind_frame(entity, now)
        world = self.world
        if (not tank.alive or frame is None or world is None or now < ability.ready_at
                or not world.can_resume_pose(entity, frame.pose, grounded=frame.motion.grounded, recorded=True)):
            return False
        if not self._activate_consumable(tank, ability, now):
            return False
        world.relocate_training_body(entity, frame.pose, motion=copy(frame.motion))
        tank.pose, tank.speed = frame.pose, frame.speed
        self.motion_frame = None
        for states in (self._sandbox_flights, self._landing_airborne_since, self._landing_skids,
                       self._track_drive_motion, self._track_drive_yaw_rates, self._track_drive_track_rates,
                       self.fall_hp_carry):
            states.pop(entity, None)
        for part in tank.tracks:
            self.track_fall_peaks.pop((entity, part), None)
        hp = min(frame.health, tank.max_health)
        if hp > tank.health:
            self._heal_health(tank, tank, hp - tank.health, reason=7 if self.hell_effects.gravitizing else 0)
        elif hp != tank.health:
            tank.health = hp
            self.emit('health', entity, entity, health=hp)
        self._stop_fire(tank, now, 'time_jump', fire_advanced=True)
        self._clear_uprising_mark(entity)
        self._clear_uprising_curse(entity)
        self._restore_uprising_rewind_modules(tank, frame, now)
        self.emit('orientation_rebased', entity, position=tank.pose.position,
                  yaw=tank.pose.yaw, pitch=tank.pose.pitch, roll=tank.pose.roll)
        if self.sense_match or self.hell_effects.gravitizing:
            self.emit('uprising_rewind_fx', entity, modifiers=self.state_modifiers(tank))
        return True

    def _restore_uprising_rewind_modules(self, tank, frame, now):
        entity = tank.entity_id
        previous_critical, previous_destroyed = map(set, self.module_state(tank))
        shift = now - frame.at
        tank.tracks = {part: state.shifted(shift) for part, state in frame.tracked}
        tank.track_assist_sources.clear()
        modules = dict(frame.modules)
        for part, states in self._rewind_modules():
            if part in modules:
                states[entity] = copy(modules[part])
        critical, destroyed = map(set, self.module_state(tank))
        for part, extra in (*_TRACK_EXTRAS.items(), *((key, key) for key in modules)):
            before = 1 if extra in previous_destroyed else 0 if extra in previous_critical else 19
            after = 1 if extra in destroyed else 0 if extra in critical else 19
            if before != after or extra in _TRACK_EXTRAS.values() and after == 1:
                self._module_changed(tank, part, after, now)
        for index, injured in frame.crew:
            person = self.crews[entity][index]
            if (person.injure() if injured else person.heal()):
                self._crew_changed(tank, person, 0 if injured else 19, now)
        self._consumables(tank, now)

    def _activate_uprising_targeted(self, vehicle, state, now, requested, *, aim_ray=None):
        entity, point, ray = self._targeted_ability_hit(
            vehicle, requested, aim_ray=aim_ray, play_dead_now=now)
        target = self.vehicles.get(entity)
        if target is None:
            return False
        if state.spec is uprising.TORNADO:
            return self._activate_uprising_tornado(vehicle, state, target, now)
        curse = state.spec in uprising.CURSES
        effects = self.hell_effects
        range_origin = vehicle.pose.position if aim_ray is not None or requested is not None else ray[0]
        if curse and math.dist(range_origin, point) > uprising.CURSE_RANGE:
            return False
        effect = effects.curses.get(entity) if curse else effects.mark_for(entity, vehicle.team)
        if effect and now < effect.end:
            return False
        if not self._activate_consumable(vehicle, state, now):
            return False
        end = state.active_until
        if state.spec is uprising.GRAVITIZING_CURSE:
            # The victim's clock is independent of the caster's instant use.
            end = now + state.spec.duration * getattr(vehicle.definition, 'equipment_duration_factor', 1.)
        applied = uprising.TargetAbility(vehicle.entity_id, vehicle.team, now, end)
        if curse:
            effects.curses[entity] = applied
            self._publish_uprising_target(entity, curse=True)
        else:
            effects.put_mark(entity, applied)
            self._publish_uprising_target(entity)
            self._consumables(vehicle, now)
        return True

    def _activate_uprising_tornado(self, source, ability, target, now):
        if now < ability.ready_at:
            return False
        return self._uprising_rotate_target(target, now=now,
                                            activate=lambda: self._activate_consumable(source, ability, now))

    def _uprising_rotate_target(self, target, *, now, activate=None):
        entity = target.entity_id
        world = self.world
        if world is None or entity in world.dynamic_bodies:
            return False
        motion = world.motion[entity]
        current = target.pose
        x, y, z = current.position
        angle = math.radians(self.rng.uniform(120., 180.))
        if self.rng.getrandbits(1):
            angle = -angle
        for turn in (angle, -angle):
            yaw = wrap(current.yaw + turn)
            if motion.grounded:
                pose = world.training_placement(entity, x, z, yaw, stationary=True, reference=y)
            else:
                candidate = dataclasses.replace(current, yaw=yaw)
                pose = candidate if world.can_resume_pose(entity, candidate, grounded=False) else None
            if pose is not None:
                break
        else:
            return False
        if activate is not None and not activate():
            return False
        stopped = dataclasses.replace(motion, velocity=(0., 0. if motion.grounded else motion.velocity[1], 0.))
        world.relocate_training_body(entity, pose, motion=stopped)
        target.speed = 0.
        target.pose = pose
        self.motion_frame = None
        self.emit('orientation_rebased', entity, position=pose.position,
                  yaw=pose.yaw, pitch=pose.pitch, roll=pose.roll)
        # The Dust Devil indicator belongs to the rotated vehicle. The
        # caster gets a cooldown, never a self-targeted status effect.
        self.emit('uprising_tornado_fx', entity)
        return True

    def _publish_uprising_target(self, entity, *, curse=False):
        state = self.hell_effects
        if state.gravitizing:
            self._publish_state_modifiers(self.vehicles[entity])
        elif curse:
            self.emit('uprising_curse_fx', entity, active=entity in state.curses)
            return
        # Both abilities share one authoritative Vehicle.clientEffects list.
        self.emit('uprising_mark_fx', entity, effects=state.vehicle_effects(entity))

    def _clear_uprising_mark(self, entity, team=None):
        if self.hell_effects.remove_mark(entity, team):
            self._publish_uprising_target(entity)

    def _clear_uprising_curse(self, entity):
        if self.hell_effects.curses.pop(entity, None) is not None:
            self._publish_uprising_target(entity, curse=True)

    def _clear_sense_hell_life(self, entity):
        state = self.sense_hell
        if state is None:
            return
        self._clear_uprising_mark(entity)
        for target, mark in tuple(state.iter_marks()):
            if entity == mark.source:
                self._clear_uprising_mark(target, mark.team)
        for target, curse in tuple(state.curses.items()):
            if entity in (target, curse.source):
                self._clear_uprising_curse(target)
        state.lightning_hits[:] = [hit for hit in state.lightning_hits if entity not in hit[1:3]]
        state.history.pop(entity, None)
        state.protected_shots = {key for key in state.protected_shots if key[1] != entity}

    def _advance_uprising_targeted(self, now, before):
        state = self.hell_effects
        for entity, compact_id in state.advance_shot_upgrades(now):
            if (tank := self.vehicles.get(entity)) is not None and tank.alive and tank.account_id is not None:
                self.emit('uprising_shot_upgrade_ready', entity, compact_id=compact_id)
        if state.lightning_hits:
            for at, source, entity, generation, damage, arc, origin_entity, origin in sorted(state.lightning_hits):
                if at > now + 1e-9:
                    break
                target = self.vehicles.get(entity)
                if (source in self.vehicles and target is not None and target.generation == generation
                        and target.alive and not target.sandbox_god_mode and self._player_attached(target)):
                    x, y, z = target.pose.position
                    self.emit('uprising_lightning_fx', source, entity, arc=arc,
                              start_entity=origin_entity, start=origin, end=(x, y + 1., z))
                    self._damage_health(target, damage, source, now, shell_hit=False)
            state.lightning_hits[:] = (hit for hit in state.lightning_hits if hit[0] > now + 1e-9)
        for entity, mark in tuple(state.iter_marks()):
            target = self.vehicles[entity]
            if (not target.alive or not self._player_attached(target)
                    or mad_games.concealed(target, mark.team) or now >= mark.end):
                self._clear_uprising_mark(entity, mark.team)
        for entity, curse in tuple(state.curses.items()):
            target = self.vehicles[entity]
            if not target.alive or not self._player_attached(target):
                self._clear_uprising_curse(entity)
                continue
            if self.sense_match or state.gravitizing:
                # Account for the distance every physics step, but coalesce
                # the resulting HP updates to at most ten per second.
                if now <= curse.end + 1e-9 and not target.sandbox_god_mode:
                    old_x, _, old_z = before[entity].pose.position
                    x, _, z = target.pose.position
                    travelled = math.hypot(x - old_x, z - old_z)
                    factor = uprising.GRAVITIZING_CURSE_DAMAGE if state.gravitizing else uprising.CURSE_DAMAGE
                    curse.damage_carry += travelled * target.max_health * factor / uprising.CURSE_DISTANCE
                last = curse.start if curse.last_damage_at is None else curse.last_damage_at
                if now >= curse.end or now - last >= uprising.CURSE_DAMAGE_INTERVAL - 1e-9:
                    damage = int(curse.damage_carry + 1e-9)
                    if damage and not target.sandbox_god_mode:
                        curse.damage_carry -= damage
                        curse.last_damage_at = now
                        self._damage_health(target, damage, curse.source, now, shell_hit=False,
                                            reason=1 if state.gravitizing else 0)
                if now >= curse.end:
                    self._clear_uprising_curse(entity)
                continue
            if now >= curse.end:
                self._clear_uprising_curse(entity)
                continue
            previous = before[entity].pose.position
            position = target.pose.position
            curse.distance += math.hypot(position[0] - previous[0], position[2] - previous[2])
            pulses, curse.distance = divmod(curse.distance, uprising.CURSE_DISTANCE)
            if pulses and not target.sandbox_god_mode:
                damage = int(pulses * target.max_health * uprising.CURSE_DAMAGE + .5)
                self._damage_health(target, damage, curse.source, now, shell_hit=False)

    def _install_uprising_ability(self, vehicle):
        limit = sandbox.reload_limit(vehicle)
        uprising.install_ability(vehicle, self._uprising_game, mode=self.uprising.mode, cooldown_limit=limit)
        self.uprising.configure_timers(vehicle)

    def _apply_uprising_inferno(self, shooter, event, fire_at):
        if self.hell_effects is None or not shooter.alive or not (event.collision or event.result.hit):
            return
        limit = sandbox.reload_limit(shooter)
        result = self.hell_effects.trigger_shot_upgrades(shooter.entity_id, 'inferno', event.at, limit)
        if not result:
            return
        (upgrade, cooldown), = result
        damage = int(shooter.health * upgrade.damage_factors[0] + .5)
        now = max(self.module_clock, event.at if fire_at is None else fire_at)
        self.emit('uprising_shot_upgrade', shooter.entity_id, point=event.point,
                  compact_id=upgrade.compact_id, cooldown=cooldown)
        for target in self.vehicles.values():
            if (target.alive and target.team != shooter.team and not target.sandbox_god_mode
                    and math.dist(target.pose.position, event.point) <= upgrade.radius):
                if upgrade is uprising.GRAVITIZING_INFERNO:
                    self._inferno_impulse(target, event.point)
                self._damage_health(target, damage, shooter.entity_id, now, shell_hit=False)

    def _inferno_impulse(self, target, point):
        if self.world is None or not target.definition:
            return
        x, y, z = (v - o for v, o in zip(target.pose.position, point))
        y = max(1., y)
        # burstForce is in client units. Isolated secondary victims of the
        # blast in 11.22 receive roughly 1.1 MN s of radial momentum.
        scale = uprising.INFERNO_MOMENTUM / (target.definition.mass * math.hypot(x, y, z))
        self.world.add_flight_velocity(target.entity_id, (x * scale, y * scale, z * scale))

    def _queue_uprising_lightning(self, shooter, primary, shell, upgrade, cooldown, event, now):
        suspended = self._suspended_entities()
        nearby = []
        for target in self.vehicles.values():
            eligible = target.team != shooter.team if self.sense_match else target.team == primary.team
            if (target is primary or not eligible or not target.alive
                    or target.sandbox_god_mode or target.entity_id in suspended):
                continue
            distance = math.dist(target.pose.position, primary.pose.position)
            if distance <= upgrade.radius:
                nearby.append((distance, target.entity_id, target.generation))
        hops = sorted(nearby)[:len(upgrade.damage_factors) - 1]
        self.emit('uprising_shot_upgrade', shooter.entity_id, primary.entity_id,
                  compact_id=upgrade.compact_id, cooldown=cooldown,
                  targets=tuple(entity for _, entity, _ in hops))
        origin_entity, origin = primary.entity_id, event.point
        for i, ((_, entity, generation), factor) in enumerate(zip(hops, upgrade.damage_factors[1:]), 1):
            # A chain segment is a separate native tracer with no shell collision.
            bank = 0x60000000 if self.sense_match and upgrade is uprising.CHAIN_LIGHTNING_II else 0x50000000
            arc = bank | ((event.shot & 0x03ffffff) << 2) | i
            self.hell_effects.lightning_hits.append((now + i * uprising.CHAIN_HOP_SECONDS,
                shooter.entity_id, entity, generation, int(shell.damage * factor + .5),
                arc, origin_entity, origin))
            x, y, z = self.vehicles[entity].pose.position
            origin_entity, origin = entity, (x, y + 1., z)
