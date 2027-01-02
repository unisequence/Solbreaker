"""Mad Games mode helpers mixed into Arena."""
import math

from . import mad_games, sandbox, uprising
from .aiming import wrap
from .bot_ai import TrainingBot
from .bot_roster import vehicle_class
from .collision import CollisionScene
from .consumables import READY


class _ArenaMadGamesMixin:
    def _mad_heal(self, source, target, amount):
        if self._heal_health(source, target, amount):
            self.emit('mad_regenerator_fx', target.entity_id, source.entity_id)

    def _training_bot_mad_attack(self, bot, target, now):
        if self.gun_destroyed(bot) or bot.pump_times and not bot.clip or bot.burst_pending:
            return
        state = next((slot for slot in bot.consumables if slot and slot.spec in (
            mad_games.DISCHARGE, mad_games.IRRADIATOR)), None)
        if state is None or now < state.ready_at:
            return
        if state.spec is mad_games.IRRADIATOR:
            self._activate_mad_irradiator(bot, state, now, target.entity_id)
        elif bot.health > bot.max_health * .30:
            self._activate_consumable(bot, state, now)

    def _training_bot_mad_mobility(self, bot, target, now):
        state = next((slot for slot in bot.consumables if slot and slot.spec in (
            mad_games.HIGH_OCTANE, mad_games.ACCELERATOR, mad_games.CHAMELEON)), None)
        if state is None or now < state.ready_at:
            return
        if state.spec is mad_games.CHAMELEON:
            if (target is not None and bot.flags & TrainingBot.REVERSE
                    and bot.health <= bot.max_health * .50 and bot.reload_at > now + 1.):
                self._activate_consumable(bot, state, now)
            return
        if bot.flags != TrainingBot.FORWARD or bot.speed < 2.:
            return
        if state.spec is mad_games.HIGH_OCTANE:
            self._activate_consumable(bot, state, now)
        elif target is not None:
            dx = target.pose.position[0] - bot.pose.position[0]
            dz = target.pose.position[2] - bot.pose.position[2]
            if 12. <= math.hypot(dx, dz) <= 48. and abs(wrap(math.atan2(dx, dz) - bot.pose.yaw)) < .18:
                self._activate_mad_dash(bot, state, now)

    def _install_mad_games_ability(self, vehicle):
        game = self._mad_games_game
        limit = sandbox.reload_limit(vehicle)
        mad_games.install_ability(vehicle, vehicle_class(game, vehicle.definition), game, cooldown_limit=limit)
        vehicle.mad_unspotted = True

    def _activate_mad_irradiator(self, vehicle, state, now, requested, *, aim_ray=None):
        entity, _, _ = self._targeted_ability_hit(vehicle, requested, aim_ray=aim_ray)
        target = self.vehicles.get(entity)
        if target is None:
            return False
        if (mark := self.mad_irradiated.get(entity)) and now < mark.end:
            return False
        if not self._activate_consumable(vehicle, state, now):
            return False
        mark = mad_games.Irradiated(vehicle.team, now, state.active_until, vehicle.entity_id)
        self.mad_irradiated[entity] = mark
        self._set_mad_spotted(vehicle, True, now)
        self._publish_state_modifiers(target)
        self.emit('mad_vehicle_effects', entity, effects=mad_games.irradiation_effects(mark))
        return True

    def _clear_mad_irradiator(self, vehicle):
        if self.mad_irradiated.pop(vehicle.entity_id, None) is not None:
            self._publish_state_modifiers(vehicle)
            self.emit('mad_vehicle_effects', vehicle.entity_id, effects=())

    def _clear_owned_irradiation(self, source):
        for entity, mark in tuple(self.mad_irradiated.items()):
            if mark.source == source.entity_id:
                self._clear_mad_irradiator(self.vehicles[entity])

    def _mad_outgoing_factor(self, shooter, target, at):
        factor = mad_games.discharge_factor(shooter, at)
        mark = self.mad_irradiated.get(target.entity_id)
        if mark is not None and mark.team == shooter.team and mark.start <= at < mark.end:
            factor *= mad_games.IRRADIATED_DAMAGE
        return factor

    def _update_mad_games(self, now):
        living = tuple(vehicle for vehicle in self.vehicles.values()
                       if vehicle.entity_id not in self.practice_slots
                       and vehicle.alive and self._player_attached(vehicle))
        for vehicle in living:
            if vehicle.mad_revenge:
                self._expire_mad_revenge(vehicle, now)
            if not mad_games.has_passive(vehicle, mad_games.COORDINATOR):
                continue
            allies = min(mad_games.COORDINATOR_LIMIT, sum(
                other is not vehicle and (self.sense_match or other.team == vehicle.team)
                and math.dist(vehicle.pose.position, other.pose.position) <= mad_games.COORDINATOR_RADIUS
                for other in living))
            if allies != vehicle.mad_coordinator_allies:
                vehicle.mad_coordinator_allies = allies
                vehicle.aiming_time_factor = 1. / (1. + allies * mad_games.COORDINATOR_BONUS)
                self._publish_state_modifiers(vehicle)
                self.emit('targeting', vehicle.entity_id, yaw_rate=vehicle.gun.yaw_rate,
                          pitch_rate=vehicle.gun.pitch_rate)
        if self.mad_games_mode:
            self._update_mad_spotting(living, now)
        elif self.sense_match and not self.team_spotting:
            uprising_state = uprising.effects(self)
            permeable = tuple(v for v in living if v.mad_unspotted or
                              mad_games.has_passive(v, mad_games.SABOTEUR) or
                              uprising_state is not None and uprising_state.has(v.entity_id, uprising.GHOST))
            if permeable:
                self._update_mad_spotting(living, now, permeable)
        for entity, mark in tuple(self.mad_irradiated.items()):
            target = self.vehicles[entity]
            if (not target.alive or mad_games.concealed(target, mark.team)
                    or not self._player_attached(target) or now >= mark.end):
                self._clear_mad_irradiator(target)

    def _set_mad_spotted(self, vehicle, spotted, now=None):
        now = self.simulation_time if now is None else now
        if vehicle.sense_spotted_by is not None:
            viewers = ({other.team: now + mad_games.SPOT_RETENTION for other in self.vehicles.values()
                        if other.team != vehicle.team and other.alive and self._player_attached(other)}
                       if spotted and not vehicle.mad_cloaked else {})
            self.sense_rules.set_spotted(vehicle, viewers, now)
            return
        was_hidden = vehicle.mad_cloaked or vehicle.mad_unspotted
        vehicle.mad_unspotted = not (spotted or self._is_boss(vehicle))
        self._publish_mad_visibility(vehicle, was_hidden, now)

    def _emit_mad_visibility(self, vehicle, hidden, *, viewers=None):
        supply = self.boss_effects is not None and vehicle.entity_id in self.boss_effects.supply_auras
        self.emit('mad_cloak', vehicle.entity_id, enabled=hidden, pose=vehicle.pose, health=vehicle.health,
                  supply_modifiers=self.state_modifiers(vehicle) if supply else None, viewers=viewers)

    def _publish_mad_visibility(self, vehicle, was_hidden, now):
        hidden = vehicle.mad_cloaked or vehicle.mad_unspotted
        if hidden != was_hidden:
            if hidden:
                self._lose_target(vehicle.entity_id, include_owner=False)
            self._emit_mad_visibility(vehicle, hidden)
        ghost = self.hell_effects is not None and self.hell_effects.has(vehicle.entity_id, uprising.GHOST)
        if not self.team_spotting and not (self.sense_match and
                (ghost or mad_games.has_passive(vehicle, mad_games.SABOTEUR))):
            return
        if hidden or not vehicle.alive or self._is_boss(vehicle):
            vehicle.mad_observation_due = None
            if vehicle.mad_observation_warning:
                vehicle.mad_observation_warning = False
                self.emit('mad_observation_warning', vehicle.entity_id, observed=False)
        elif not vehicle.mad_observation_warning:
            if vehicle.mad_observation_due is None:
                delay = mad_games.OBSERVATION_WARNING_DELAY
                if ghost:
                    delay = uprising.GHOST_WARNING_DELAY
                elif mad_games.has_passive(vehicle, mad_games.SABOTEUR):
                    delay = mad_games.SABOTEUR_WARNING_DELAY
                vehicle.mad_observation_due = now + delay
            if now >= vehicle.mad_observation_due:
                vehicle.mad_observation_due = None
                vehicle.mad_observation_warning = True
                self.emit('mad_observation_warning', vehicle.entity_id, observed=True)

    def _update_mad_spotting(self, living, now, targets=None, *, force=False):
        targets = living if targets is None else targets
        individual = self.sense_spotting
        spotted = {}
        candidates, starts, ends = [], [], []
        proximity = mad_games.PROXIMITY_RANGE
        scene = getattr(self.world, 'assets', None)
        environment = scene.environment if isinstance(scene, CollisionScene) else None
        concealment = {target.entity_id: self._spotting_concealment(target, now) for target in targets}
        foliage = environment is not None and bool(environment.foliage)
        recent_shots = ({target.entity_id for target in targets if self._spotting_fired_recently(target, now)}
                        if foliage else set())
        short_retention = {t.entity_id for t in targets if mad_games.has_passive(t, mad_games.SABOTEUR)
                           or self.hell_effects is not None and self.hell_effects.has(t.entity_id, uprising.GHOST)}
        previous_checks = self._spotting_checks
        checks = {} if not force else previous_checks
        for observer in living:
            x, y, z = observer.pose.position
            sight = mad_games.view_range(observer)
            optics = getattr(observer.definition, 'spotting', None)
            if optics is not None and 114 in observer.definition.optional_devices:
                sight *= 1. + optics.optics_bonus
            for target in targets:
                key = (target.entity_id, observer.team) if individual else target.entity_id
                if target.team == observer.team or target.mad_cloaked or key in spotted:
                    continue
                distance = math.dist(observer.pose.position, target.pose.position)
                effective_sight = min(445., sight - (sight - proximity) * concealment[target.entity_id])
                if distance <= proximity or self.world is None and distance <= effective_sight:
                    spotted[key] = observer
                elif distance <= effective_sight:
                    pair = (observer.entity_id, observer.generation, target.entity_id, target.generation)
                    last, previous_shot = previous_checks.get(pair, (-math.inf, None))
                    fired = target.last_shot_at is not None and target.last_shot_at != previous_shot
                    stopped = (not target.spotting_moving and target.spotting_last_motion_at is not None
                               and target.spotting_last_motion_at >= last)
                    interval = (.1 if target.entity_id in short_retention else
                                .5 if distance <= 150. else 1. if distance <= 270. else 2.)
                    if not (force or fired or stopped or now + 1e-9 >= last + interval):
                        checks[pair] = last, previous_shot
                        continue
                    # Stagger subsequent periodic rechecks across 0.1s buckets in large
                    # battles (15v15) so 450 pairs do not all expire in one 16ms herd.
                    stagger = (((observer.entity_id * 7 + target.entity_id) % 5) * .1
                               if last == -math.inf and interval >= .5 and len(living) > 16 else 0.)
                    checks[pair] = now - stagger, target.last_shot_at
                    tx, ty, tz = target.pose.position
                    geometry = getattr(type(self.world), 'spotting_rays', None)
                    rays = (geometry(self.world, observer.entity_id, target.entity_id, int(now/interval) % 2)
                            if callable(geometry) else (((x, y+1.4, z), (tx, ty+1.1, tz)),))
                    if foliage:
                        maximum_camo = min(1., concealment[target.entity_id] + environment.FOLIAGE_BONUS)
                        can_hide = distance > sight - (sight - proximity) * maximum_camo
                    else:
                        can_hide = False
                    candidate = (target.entity_id, observer, distance, sight, can_hide)
                    for start, end in rays:
                        candidates.append(candidate)
                        starts.append(start)
                        ends.append(end)
        self._spotting_checks = checks
        if candidates:
            hits = self.world._visibility_rays(starts, ends)
            for (entity, observer, distance, sight, can_hide), start, end, hit in zip(candidates, starts, ends, hits):
                key = (entity, observer.team) if individual else entity
                if key in spotted or hit[0] >= 0 and hit[2] < .999:
                    continue
                if can_hide:
                    bonus = environment.foliage_bonus(start, end, self.world.destroyed, entity in recent_shots)
                    camo = min(1., concealment[entity] + bonus)
                    if distance > min(445., sight - (sight - proximity) * camo):
                        continue
                spotted[key] = observer
        observer_teams = {observer.team for observer in living} if individual else ()
        for vehicle in targets:
            retention = mad_games.SPOT_RETENTION
            if vehicle.entity_id in short_retention:
                retention *= (mad_games.SABOTEUR_RETENTION_FACTOR if mad_games.has_passive(vehicle, mad_games.SABOTEUR)
                              else uprising.GHOST_RETENTION_FACTOR)
            if individual:
                previous = vehicle.sense_spotted_by or {}
                viewers = {}
                if not vehicle.mad_cloaked:
                    exposed = (mad_games.active(vehicle, mad_games.IRRADIATOR, now)
                               or self.hell_effects.exposes(vehicle.entity_id, now))
                    for team in observer_teams - {vehicle.team}:
                        if exposed or (vehicle.entity_id, team) in spotted:
                            viewers[team] = now + retention
                        elif previous.get(team, 0.) > now:
                            viewers[team] = previous[team]
                self.sense_rules.set_spotted(vehicle, viewers, now)
                continue
            if vehicle.mad_cloaked:
                vehicle.mad_spotted_until = 0.
                self._set_mad_spotted(vehicle, False, now)
                continue
            if (observer := spotted.get(vehicle.entity_id)) is not None:
                vehicle.mad_spotted_until = now + retention
                if self.uprising is not None and self.uprising.first_spot(vehicle.entity_id):
                    self._award_elixir(observer, uprising.ELIXIR_PER_SPOT)
            visible = (self._is_boss(vehicle)
                       or now < vehicle.mad_spotted_until
                       or mad_games.active(vehicle, mad_games.IRRADIATOR, now)
                       or self.hell_effects is not None and self.hell_effects.exposes(vehicle.entity_id, now))
            self._set_mad_spotted(vehicle, visible, now)

    def _expire_mad_revenge(self, vehicle, now):
        before = len(vehicle.mad_revenge)
        for key, end in tuple(vehicle.mad_revenge.items()):
            entity, generation = key
            target = self.vehicles[entity]
            if now >= end or not target.alive or target.generation != generation:
                del vehicle.mad_revenge[key]
        if len(vehicle.mad_revenge) != before:
            self._publish_mad_revenge(vehicle)

    def _publish_mad_revenge(self, vehicle):
        self._publish_state_modifiers(vehicle)
        self.emit('mad_revenge_targets', vehicle.entity_id)

    def _activate_mad_dash(self, vehicle, state, now):
        entity = vehicle.entity_id
        engine = self.engines.get(entity)
        if (self.world is None
                or any(track.broken for track in vehicle.tracks.values())
                or engine is not None and (engine.critical or engine.destroyed)):
            return False
        flags = self._active_control_flags(vehicle, now)
        impulse, dx, dz = mad_games.dash_velocity(flags, self.world.poses[entity].yaw)
        airborne = self._vehicle_airborne(vehicle)
        if airborne:
            if not self.started or self.finished_at or not vehicle.alive or state.state_at(now).state != READY:
                return False
            if not self.world.add_airborne_velocity(entity, (dx, 0., dz)):
                return False
        if not self._activate_consumable(vehicle, state, now):
            return False
        if not airborne:
            motion = self.world.motion[entity]
            vehicle.speed += impulse
            ground = self.world.ground_motion.get(entity)
            slides = (ground if ground and ground.active else None,
                      self._landing_skids.get(entity), self._track_drive_motion.get(entity))
            mad_games.ground_dash(motion, slides, dx, dz)
        return True

    def _apply_mad_reflected_damage(self, reflector, attacker, amount, at):
        if attacker.alive and not attacker.sandbox_god_mode:
            self._damage_health(attacker, int(amount+.5), reflector.entity_id, at,
                                shell_hit=False, reflected=True)

    def _mad_shield_damage(self, target, damage, at):
        if damage <= target.max_health * mad_games.SHIELD_THRESHOLD:
            return damage
        for slot in target.consumables:
            if slot and slot.spec is mad_games.URANIUM_SHIELD and slot.activate(at):
                self.emit('provision_effect', target.entity_id, compact_id=slot.spec.compact_id)
                return int(damage * mad_games.SHIELD_DAMAGE + .5)
        return damage
