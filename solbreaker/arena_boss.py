"""Big Boss mode helpers mixed into Arena."""
import math

from . import big_boss, sandbox
from .bot_roster import vehicle_class
from .consumables import ACTIVE
from .roster import training_spawn, training_yaw


class _ArenaBossMixin:
    @property
    def boss_effects(self):
        return self.big_boss or self._sense_boss_effects

    def _sense_boss_rank(self, vehicle, spec):
        return big_boss.rank(vehicle.consumables[3:], spec) if self.sense_match is not None else None

    def _boss_damage_factor(self, vehicle):
        if self.big_boss is not None:
            return self.big_boss.damage_factor(vehicle.entity_id)
        level = self._sense_boss_rank(vehicle, big_boss.KINETIC_SHIELD)
        return 1. - big_boss.TRAP_SHIELD[level] if level is not None else 1.

    def _boss_mobility(self, vehicle):
        if self.big_boss is not None:
            return self.big_boss.mobility(vehicle.entity_id)
        level = self._sense_boss_rank(vehicle, big_boss.BOMBER_BOOST)
        return big_boss.BOMB_MOBILITY[level] if level is not None else 1.

    def _is_boss(self, vehicle):
        return self.big_boss is not None and vehicle.entity_id in self.big_boss.bosses

    def _set_boss_role_ability(self, vehicle):
        entity = vehicle.entity_id
        role, level = self.big_boss.roles.get(entity), self.big_boss.levels.get(entity, 0)
        poisoned_barrel = any(slot and slot.spec in big_boss.ROLE_ACTIVE[big_boss.CATALYST]
                              and vehicle.consumable_status.get(slot.spec.ident) == ACTIVE
                              for slot in vehicle.consumables)
        ability_specs = big_boss.ROLE_SPECS | {big_boss.BLAST_WAVE, big_boss.MEGASHOT}
        previous = tuple(big_boss.hud_consumable_id(slot.spec.compact_id) for slot in vehicle.consumables
                         if slot and slot.spec in ability_specs)
        supply = next((slot for slot in vehicle.consumables
                       if slot and slot.spec in big_boss.SUPPLY_SPECS), None)
        slots = tuple(slot for slot in vehicle.consumables if slot is None or slot.spec not in ability_specs)
        abilities = ((big_boss.BLAST_WAVE, big_boss.MEGASHOT) if role is None else
                     (big_boss.ROLE_ACTIVE[role][level],))
        if role == big_boss.REGENERATOR:
            abilities += (big_boss.SHIELD_SPECS[level],)
        replacement = tuple(self._new_consumable(vehicle, spec) for spec in abilities)
        if role == big_boss.SUPPLIER and supply is not None:
            upgrade, = replacement
            upgrade.uses, upgrade.ready_at = supply.uses, supply.ready_at
            upgrade.activated_at, upgrade.active_until = supply.activated_at, supply.active_until
        vehicle.consumables = slots + (None,) * max(0, 3 - len(slots)) + replacement
        vehicle.aiming_time_factor = big_boss.CATALYST_AIM[level] if role == big_boss.CATALYST else 1.
        for spec in ability_specs:
            vehicle.consumable_status.pop(spec.ident, None)
        if poisoned_barrel:
            self._publish_state_modifiers(vehicle)
        return previous

    def _emit_boss_role(self, entity, previous):
        abilities = self.big_boss.abilities(entity)
        supply = next((slot for slot in self.vehicles[entity].consumables
                       if slot and slot.spec in big_boss.SUPPLY_SPECS), None)
        view = supply.state_at(self.simulation_time) if supply is not None else None
        supply_snapshot = (dict(state=view.state, remaining=view.remaining, total=view.total)
                           if view is not None else None)
        self.emit('boss_role', entity, role=self.big_boss.roles.get(entity), level=self.big_boss.levels.get(entity, 0),
                  supply=supply_snapshot,
                  progress=self.big_boss.role_progress(entity, self.vehicles[entity].max_health),
                  abilities=tuple((compact_id, 0) for compact_id in abilities),
                  previous=tuple(compact_id for compact_id in previous if compact_id not in abilities))

    def _pin_boss_role(self, vehicle, role, level):
        boss = self.big_boss
        entity = vehicle.entity_id
        was_boss = entity in boss.bosses
        if role == big_boss.BOSS and not was_boss:
            boss.bosses.add(entity)
            boss.lives.setdefault(entity, big_boss.LIVES)
            boss.roles.pop(entity, None)
        elif role != big_boss.BOSS:
            boss.bosses.discard(entity)
            boss.roles[entity] = role
            if level is None:
                boss.levels.setdefault(entity, 0)
            else:
                boss.levels[entity] = level
                boss.experience[entity] = float(level)
        boss.selected[entity] = role
        previous = self._set_boss_role_ability(vehicle)
        self.emit('boss_lives', entity, lives=boss.lives[entity] if role == big_boss.BOSS else 1)
        return previous

    def _pick_boss_role(self, player, number):
        if not self.boss_role_picker or self.finished_at:
            return
        vehicle = self.vehicles[player.vehicle_id]
        try:
            selection = sandbox.decode_boss_pick(number)
        except ValueError:
            return
        if self.started:
            if vehicle.entity_id in self.respawn_at:
                if vehicle.entity_id in self.boss_pending_roles:
                    return
                self.boss_pending_roles[vehicle.entity_id] = selection
                self.respawn_at[vehicle.entity_id] = min(self.respawn_at[vehicle.entity_id],
                                                       self.simulation_time + .25)
                self.emit('boss_picker', vehicle.entity_id, state=1)
            return
        if not self.prebattle_end or vehicle.entity_id in self.boss_first_picks:
            return
        self.boss_first_picks.add(vehicle.entity_id)
        was_boss = self._is_boss(vehicle)
        previous = self._pin_boss_role(vehicle, *selection)
        is_boss = self._is_boss(vehicle)
        if is_boss != was_boss:
            multiplier = big_boss.HEALTH_MULTIPLIER
            vehicle.max_health = vehicle.max_health * multiplier if is_boss else vehicle.max_health // multiplier
            vehicle.health = vehicle.max_health
            self.emit('boss_health', vehicle.entity_id, health=vehicle.health, max_health=vehicle.max_health)
            self._publish_state_modifiers(vehicle)
        self._emit_boss_role(vehicle.entity_id, previous)
        self._consumables(vehicle, self.simulation_time)
        self.emit('ready', vehicle.entity_id, yaw_rate=vehicle.gun.yaw_rate,
                  pitch_rate=vehicle.gun.pitch_rate, respawn=True)
        self.emit('boss_picker', vehicle.entity_id, state=1)

    def _refresh_boss_picker(self, now):
        # The native HUD and local avatar can initialize after the first packet.
        if not self.boss_role_picker or self.finished_at or now < self.boss_picker_refresh_at:
            return
        self.boss_picker_refresh_at = now + 1.
        for player in self.players.values():
            entity = player.vehicle_id
            picking = (entity in self.respawn_at and entity not in self.boss_pending_roles
                       if self.started else entity not in self.boss_first_picks)
            if player.attached and player.loaded and picking:
                self.emit('boss_picker', entity, state=2)

    def _boss_blast(self, source):
        now = self.simulation_time
        state = next((slot for slot in source.consumables if slot and slot.spec is big_boss.BLAST_WAVE), None)
        if (self.boss_effects is None or self.world is None or state is None or not self.started
                or self.finished_at or not source.alive or not self._player_attached(source)
                or not state.activate(now)):
            return False
        origin = source.pose.position
        affected = []
        for target in self.vehicles.values():
            if not target.alive or target.team == source.team or not self._player_attached(target):
                continue
            target_class = vehicle_class(self._boss_game, target.definition)
            impulse = big_boss.blast_impulse(origin, target.pose.position,
                                            getattr(target.definition, 'mass', big_boss.BLAST_REFERENCE_MASS),
                                            source.pose.yaw, target_class)
            if impulse is None:
                continue
            entity = target.entity_id
            velocity, spin = impulse
            grounded = self.world.motion[entity].grounded
            sliding = spin is None and self.world.add_ground_velocity(entity, velocity[0], velocity[2])
            light = target_class == 'lightTank'
            if sliding or self.world.add_flight_velocity(
                    entity, velocity, angular_delta=spin,
                    linear_damping=big_boss.LIGHT_BLAST_AIR_DAMPING if light else None):
                self.boss_effects.impulses[entity] = source.entity_id, now + (12. if light else 4.)
                if not sliding and entity not in self.boss_effects.blast_landings:
                    self.boss_effects.blast_landings[entity] = target.pose if grounded else None
            self._damage_health(target, max(1, round(target.max_health * big_boss.BLAST_DAMAGE)),
                                source.entity_id, now, shell_hit=False, kinetic=True)
            affected.append(entity)
        self._consumables(source, now)
        self.emit('boss_blast', source.entity_id, targets=tuple(affected), position=source.pose.position)
        return True

    def _recover_blast_landings(self):
        world = self.world
        low_x, low_z, high_x, high_z = world.assets.bounds
        for entity, origin in tuple(self.boss_effects.blast_landings.items()):
            if world.motion[entity].grounded:
                del self.boss_effects.blast_landings[entity]
                continue
            current = world.poses[entity]
            x, y, z = current.position
            if low_x <= x <= high_x and low_z <= z <= high_z and y >= self.terrain.height(x, z) - 8.:
                continue
            for margin in (5., 10., 18.):
                safe_x = min(high_x-margin, max(low_x+margin, x))
                safe_z = min(high_z-margin, max(low_z+margin, z))
                pose = world.training_placement(entity, safe_x, safe_z, current.yaw, stationary=True)
                if pose is not None:
                    break
            else:
                pose = None
                if origin is not None:
                    origin_x, _, origin_z = origin.position
                    pose = world.training_placement(entity, origin_x, origin_z, origin.yaw, stationary=True)
                if pose is None and self.sense_match:
                    for x, z, yaw in self.sense_match.respawns(self.vehicles[entity], self.vehicles):
                        pose = world.training_placement(entity, x, z, yaw, stationary=True)
                        if pose is not None:
                            break
                    if pose is None:
                        continue
                if pose is None:
                    # Use the same validated team spawns as a normal respawn.
                    from .map_catalog import map_team_capacity
                    team = self.vehicles[entity].team
                    for slot in range(map_team_capacity(self.map_id)):
                        spawn_x, spawn_z = training_spawn(self.map_spec, team, slot)
                        yaw = training_yaw(self.map_spec, team, slot)
                        pose = world.training_placement(entity, spawn_x, spawn_z, yaw, stationary=True)
                        if pose is not None:
                            break
                    else:
                        continue
            world.relocate_training_body(entity, pose)
            world.dynamic_recoveries.append((entity, current.position, pose.position))
            del self.boss_effects.blast_landings[entity]

    def _bomber_blast(self, source, level, health, at):
        origin = source.pose.position
        start = (origin[0], origin[1]+1., origin[2])
        damage = max(1, round(health * big_boss.BOMB_DAMAGE[level]))
        targets = []
        for target in self.vehicles.values():
            if (not target.alive or target.team == source.team or not self._player_attached(target)
                    or math.dist(origin, target.pose.position) > big_boss.BOMB_RADIUS):
                continue
            x,y,z = target.pose.position
            if self.world.static_segment(start, (x,y+1.,z))[0] is None:
                targets.append(target.entity_id)
        self.emit('bomber_blast', source.entity_id, targets=tuple(targets), position=origin,
                  compact_id=big_boss.ROLE_ACTIVE[big_boss.BOMBER][level].compact_id)
        for entity in targets:
            if self._consume_boss_shield(self.vehicles[entity], at):
                continue
            self._damage_health(self.vehicles[entity], damage, source.entity_id, at,
                                shell_hit=False, kinetic=True)

    def _activate_boss_role_ability(self, vehicle, state, now, view=None):
        entity = vehicle.entity_id
        return self._activate_boss_effect(vehicle, state, now, self.big_boss.roles[entity],
                                          self.big_boss.levels[entity], view)

    def _activate_boss_effect(self, vehicle, state, now, role, level, view=None):
        if self.world is None or now < state.ready_at:
            return False
        entity = vehicle.entity_id
        if role == big_boss.GRAVITON:
            # A miss at the sky cannot put a trap at arbitrary range.
            ray = self._ability_ray(vehicle) if view is None else None
            center = big_boss.graviton_center(self.world, vehicle.pose.position, ray,
                                              self.shell_for(vehicle).max_distance, view)
            if center is None or not state.activate(now):
                return False
            trap = big_boss.GravityTrap(self.boss_effects.next_trap, entity, vehicle.team, center, level,
                                       now+big_boss.TRAP_DURATION,
                                       now+big_boss.TRAP_ACTIVATION_DELAY)
            self.boss_effects.next_trap += 1
            self.boss_effects.traps.append(trap)
            self.emit('gravitrap', entity, position=center, expires_at=trap.expires_at,
                      compact_id=state.spec.compact_id, traps=tuple(self.boss_effects.traps))
        elif not state.activate(now):
            return False
        elif role == big_boss.BOMBER:
            self._bomber_blast(vehicle, level, vehicle.health, now)
        elif role == big_boss.REGENERATOR:
            previous = self.boss_effects.heal_waves.get(entity)
            due = previous[0] if self.sense_match and previous else now + big_boss.HEAL_INTERVAL
            self.boss_effects.heal_waves[entity] = (due, level+2, level)
            self._publish_state_modifiers(vehicle)
        elif role == big_boss.SUPPLIER:
            previous = self.boss_effects.supply_auras.get(entity)
            due = previous.next_pulse if self.sense_match and previous else now
            self.boss_effects.supply_auras[entity] = big_boss.SupplyAura(state.active_until, level, due)
            self._publish_state_modifiers(vehicle)
            self._advance_supply_auras(now)
        self._consumables(vehicle, now)
        return True

    def _clear_sense_boss_sources(self, entity, now):
        effects = self.boss_effects
        traps = [trap for trap in effects.traps if trap.owner != entity]
        if len(traps) != len(effects.traps):
            effects.traps[:] = traps
            self.emit('gravitrap_expired', traps=tuple(traps))
        for victim, poisons in tuple(effects.poison.items()):
            if poisons.pop(entity, None):
                if not poisons:
                    del effects.poison[victim]
                self._emit_boss_vehicle_effects(self.vehicles[victim])
        effects.impulses.pop(entity, None)
        effects.blast_landings.pop(entity, None)
        for target, (source, _) in tuple(effects.impulses.items()):
            if source == entity:
                del effects.impulses[target]
        if entity in effects.supply_bonuses:
            self._advance_supply_auras(now)

    def _clear_boss_vehicle(self, target, at):
        effects = self.boss_effects
        entity = target.entity_id
        supply = effects.supply_auras.pop(entity, None)
        wave = effects.heal_waves.pop(entity, None)
        if supply or wave:
            self._publish_state_modifiers(target)
        shield = effects.shields.pop(entity, None)
        poison = effects.poison.pop(entity, None)
        if shield or poison:
            self._emit_boss_vehicle_effects(target)
        if self.sense_match:
            self._clear_sense_boss_sources(entity, at)

    def _emit_boss_vehicle_effects(self, vehicle):
        effects = self.boss_effects.vehicle_effects(vehicle.entity_id)
        self.emit('boss_vehicle_effects', vehicle.entity_id, effects=effects)

    def _consume_boss_shield(self, target, at, *, ident=None):
        if self.boss_effects is None or not self.boss_effects.take_shield(target.entity_id, at, ident=ident):
            return False
        self._emit_boss_vehicle_effects(target)
        return True

    def _boss_heal(self, source, target, amount):
        healed = self._heal_health(source, target, amount)
        if self.boss_effects.poison.pop(target.entity_id, None):
            self._emit_boss_vehicle_effects(target)
            return True
        return healed > 0

    def _grant_regenerator_shield(self, target, level, at):
        if self._fire_active(target):
            self._stop_fire(target, at, 'energy_shield')
        if target.alive:
            previous = self.boss_effects.active_shield(target.entity_id, at)
            if self.sense_match and previous and previous.expires >= at + big_boss.SHIELD_DURATION[level]:
                return
            self.boss_effects.grant_shield(target.entity_id, at, big_boss.SHIELD_DURATION[level])
            self._emit_boss_vehicle_effects(target)

    def _boss_healing_shot(self, shooter, target, shell, at):
        level = shell.healing_level
        self._boss_heal(shooter, target,
                        shell.damage * (big_boss.HEAL_SHOT[level]+self.rng.uniform(-.15, .15)))
        self.emit('boss_role_effect', target.entity_id, compact_id=big_boss.HEAL_SHOT_EFFECTS[level])
        if not shooter.alive:
            return
        shield = next((slot for slot in shooter.consumables
                       if slot and slot.spec in big_boss.SHIELD_SPECS), None)
        if shield is not None and shield.activate(at):
            self._grant_regenerator_shield(target, self.big_boss.levels[shooter.entity_id], at)

    def _supply_recipients(self, source):
        return (target for target in self._mode_vehicles()
                if target.alive and target.team == source.team and self._player_attached(target)
                and math.dist(source.pose.position, target.pose.position) <= big_boss.SUPPLY_RADIUS)

    def _resupply_ammo(self, vehicle, now):
        changed = False
        for shell, count in vehicle.starting_ammo:
            if vehicle.ammo_by_shell[shell] < count:
                vehicle.ammo_by_shell[shell] += 1
                changed = True
        if not changed:
            return
        vehicle.ammo = vehicle.ammo_by_shell[vehicle.shell_id]
        self.emit('ammo', vehicle.entity_id)
        if not vehicle.ammo or vehicle.burst_pending:
            return
        if vehicle.pump_times and not (vehicle.pump_at or vehicle.pump_waiting or vehicle.reload_at):
            self._pump_segment(vehicle, now)
            if not vehicle.clip:
                self._emit_pump_gate(vehicle, now)
            self._emit_pump(vehicle, now)
        elif not vehicle.pump_times and not vehicle.clip and not vehicle.reload_at:
            vehicle.reload_kind = 'reload'
            vehicle.reload_total = self._magazine_duration(vehicle, 'reload')
            vehicle.reload_at = now + vehicle.reload_total
            self.emit('reload', vehicle.entity_id, delay=vehicle.reload_total, total=vehicle.reload_total)

    def _advance_supply_auras(self, now):
        boss = self.boss_effects
        if not (boss.supply_auras or boss.supply_bonuses):
            return
        bonuses = {}
        refill = {}
        for entity, aura in tuple(boss.supply_auras.items()):
            source = self.vehicles[entity]
            if self.sense_match:
                active = [(s, big_boss.SUPPLY_LEVELS[s.spec.compact_id] - 1) for s in source.consumables[3:]
                          if s and s.spec.compact_id in big_boss.SUPPLY_LEVELS and s.uses and now < s.active_until]
                if active:
                    aura.level = max(level for _, level in active)
                    aura.ends = max(s.active_until for s, _ in active)
            if (now >= aura.ends or not source.alive or
                    self.big_boss is not None and self.big_boss.roles.get(entity) != big_boss.SUPPLIER):
                del boss.supply_auras[entity]
                self._publish_state_modifiers(source)
                continue
            pulse = now >= aura.next_pulse
            if pulse:
                elapsed = (now - aura.next_pulse) // big_boss.SUPPLY_INTERVAL
                aura.next_pulse += (elapsed + 1) * big_boss.SUPPLY_INTERVAL
            if not self._player_attached(source):
                continue
            for target in self._supply_recipients(source):
                bonuses[target.entity_id] = max(aura.level, bonuses.get(target.entity_id, -1))
                if pulse:
                    refill[target.entity_id] = target
        previous = boss.supply_bonuses
        boss.supply_bonuses = bonuses
        for entity in previous.keys() | bonuses.keys():
            if previous.get(entity) != bonuses.get(entity):
                target = self.vehicles[entity]
                self.emit('supply_bonus', entity, level=bonuses.get(entity))
                if target.alive and self._player_attached(target):
                    self._consumables(target, now)
        for target in refill.values():
            self._resupply_ammo(target, now)
            self.emit('supply_pulse', target.entity_id, position=target.pose.position)

    def _boss_poison(self, shooter, target, level, at):
        effects = self.boss_effects.poison.setdefault(target.entity_id, {})
        previous = effects.get(shooter.entity_id)
        damage = max(1, round(target.max_health*big_boss.POISON_DAMAGE[level]))
        poison = big_boss.Poison(max(previous.damage, damage) if previous and self.sense_match else
                                previous.damage if previous else damage,
                                previous.next_tick if previous else at+big_boss.POISON_INTERVAL,
                                big_boss.POISON_TICKS, previous.started if previous else at)
        effects[shooter.entity_id] = poison
        self._emit_boss_vehicle_effects(target)

    def _advance_boss_roles(self, now):
        boss = self.boss_effects
        self._advance_supply_auras(now)
        for entity, (due, count, level) in tuple(boss.heal_waves.items()):
            if now < due:
                continue
            source = self.vehicles[entity]
            if not source.alive or entity not in boss.heal_waves:
                continue
            if self.sense_match:
                wave = big_boss.healing_wave(source.consumables[3:], due)
                if wave is None:
                    del boss.heal_waves[entity]
                    self._publish_state_modifiers(source)
                    continue
                count, level = wave
            if count == 1:
                del boss.heal_waves[entity]
                self._publish_state_modifiers(source)
            else:
                boss.heal_waves[entity] = (due+big_boss.HEAL_INTERVAL, count-1, level)
            for target in self._mode_vehicles():
                if (not target.alive or not self._player_attached(target)
                        or math.dist(source.pose.position, target.pose.position) > big_boss.HEAL_RADIUS):
                    continue
                if target.team == source.team:
                    fraction = big_boss.HEAL_FRACTION * (.5 if target is source else 1.)
                    if target.health < target.max_health:
                        self.emit('boss_role_effect', target.entity_id,
                                  compact_id=big_boss.HEAL_SHOT_EFFECTS[level])
                    self._boss_heal(source, target, target.max_health*fraction)
                elif not target.sandbox_god_mode:
                    self._damage_health(target, round(target.max_health*big_boss.HEAL_ENEMY_FRACTION),
                                        source.entity_id, now, shell_hit=False)
                    if self.finished_at or not source.alive:
                        break
            if self.finished_at:
                return
        for entity, shield in tuple(boss.shields.items()):
            if now >= shield.expires:
                del boss.shields[entity]
                self._emit_boss_vehicle_effects(self.vehicles[entity])
        for entity, poisons in tuple(boss.poison.items()):
            target = self.vehicles[entity]
            for source, poison in tuple(poisons.items()):
                if not target.alive or self.finished_at:
                    break
                if now < poison.next_tick:
                    continue
                if poison.remaining == 1:
                    del poisons[source]
                    if not poisons:
                        del boss.poison[entity]
                        self._emit_boss_vehicle_effects(target)
                else:
                    poisons[source] = poison._replace(next_tick=poison.next_tick+big_boss.POISON_INTERVAL,
                                                      remaining=poison.remaining-1)
                self._damage_health(target, poison.damage, source, poison.next_tick, shell_hit=False)
