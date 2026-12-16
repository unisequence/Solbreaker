"""Sandbox practice / Proving Ground range helpers mixed into Arena."""
import math
from xml.etree.ElementTree import ParseError

from . import proving_ground_rules, sandbox
from .aiming import wrap
from .bot_ai import TrainingBot
from .collision import Motion, Pose


class _ArenaPracticeMixin:
    def scenario_editor_allowed(self, account_id):
        if account_id is None and len(self.scenario_editor_accounts) == 1:
            account_id = next(iter(self.scenario_editor_accounts))
        return self.scenario_editor and account_id in self.scenario_editor_accounts

    def _practice_controls(self, player):
        return self.proving_ground.selection(player) if self.proving_ground else self

    def _owned_targets(self, player):
        if self.proving_ground:
            return {entity for entity in self.practice_active
                    if self.proving_ground.owners.get(entity) == player.entity_id}
        return self.practice_active

    def _practice_gunner_pairs(self):
        for entity, gunner in self.practice_gunners.items():
            target = (self.vehicles.get(self.proving_ground.owners.get(entity)) if self.proving_ground
                      else self.vehicle_for(next(iter(self.scenario_editor_accounts))))
            bot = self.vehicles[entity]
            if target and target.alive and bot.alive and self._player_attached(target):
                yield bot, gunner, target

    def _toggle_practice_return_fire(self, player):
        controls = self._practice_controls(player)
        controls.practice_return_fire = not controls.practice_return_fire
        notice = sandbox.TARGET_FIRE_ON if controls.practice_return_fire else sandbox.TARGET_FIRE_OFF
        self.emit('practice_notice', player.entity_id, notice=notice)

    def _practice_quick_action(self, player, session, action):
        state = self.practice_quick_targets.get(player.entity_id)
        if action == sandbox.QUICK_OPEN and (state is None or state[0] != session):
            entity, _ = self.aim_hit(player, ray=self._ability_ray(player))
            target = self.vehicles.get(entity) if entity in self._owned_targets(player) else None
            state = session, target, self._practice_placement_point(player)
            self.practice_quick_targets[player.entity_id] = state
        if state is None or state[0] != session:
            return
        _, target, point = state
        if action == sandbox.QUICK_SPAWN:
            self._spawn_practice_target(player, point=point)
        elif action != sandbox.QUICK_OPEN:
            target = self._practice_quick_target(player, target)
            if target is None:
                self.emit('practice_feedback', player.entity_id, notice=sandbox.MENU_MISS)
            elif action == sandbox.QUICK_HEAL:
                target.health = target.max_health
                self.emit('health', player.entity_id, target.entity_id, health=target.health)
                self._repair_tracks(target, self.simulation_time)
                self.emit('practice_feedback', player.entity_id, notice=sandbox.MENU_REPAIRED)
            elif action == sandbox.QUICK_REMOVE:
                self._remove_practice_targets({target.entity_id})
                self._practice_controls(player).practice_reuse_slot = target.entity_id
                self.emit('practice_feedback', player.entity_id, notice=sandbox.MENU_REMOVED)
            elif action == sandbox.QUICK_RETURN_FIRE:
                entity = target.entity_id
                if entity in self.practice_gunners:
                    del self.practice_gunners[entity]
                    self._cancel_burst(target)
                    self._stop_fire(target, self.simulation_time, 'practice_return_fire')
                else:
                    self.practice_gunners[entity] = TrainingBot(entity)
        self._emit_practice_quick_state(player, state)

    def _practice_quick_target(self, player, target):
        # A respawn can reuse an entity ID but always creates a new Vehicle.
        if (target is not None and target.alive and target.entity_id in self._owned_targets(player)
                and self.vehicles.get(target.entity_id) is target):
            return target
        return None

    def _emit_practice_quick_state(self, player, state):
        session, target, _ = state
        target = self._practice_quick_target(player, target)
        controls = self._practice_controls(player)
        selected = controls.practice_target
        if selected is None and (slots := self.practice_types.get(controls.practice_selection)):
            scene = self.practice_default_scenes.get(slots[0])
            selected = scene.definition if scene is not None else None
        self.emit('practice_quick_state', player.entity_id, session=session,
                  selected=int.from_bytes(selected.descriptor[:2], 'little') if selected else 0,
                  target_model=int.from_bytes(target.descriptor[:2], 'little') if target else 0,
                  returns_fire=bool(target and target.entity_id in self.practice_gunners))

    def _practice_menu_action(self, player, action):
        if action == sandbox.MENU_SPAWN:
            self._spawn_practice_target(player)
            return
        if action == sandbox.MENU_CLEAR:
            self._clear_practice_targets(player)
            return
        if action == sandbox.MENU_RETURN_FIRE:
            self._toggle_practice_return_fire(player)
            return
        entity, _ = self.aim_hit(player, ray=self._ability_ray(player))
        target = self.vehicles.get(entity) if entity in self._owned_targets(player) else None
        notice = sandbox.MENU_MISS
        if target is not None and action == sandbox.MENU_REMOVE:
            self._remove_practice_targets({entity})
            self._practice_controls(player).practice_reuse_slot = entity
            notice = sandbox.MENU_REMOVED
        elif target is not None and target.alive:
            if action == sandbox.MENU_HEAL:
                notice = sandbox.MENU_FULL_HEALTH
                if target.health < target.max_health:
                    target.health = target.max_health
                    self.emit('health', player.entity_id, entity, health=target.health)
                    notice = sandbox.MENU_HEALED
            elif action == sandbox.MENU_DESTROY and self._damage_health(
                    target, target.health, None, self.simulation_time, shell_hit=False):
                notice = sandbox.MENU_DESTROYED
        self.emit('practice_feedback', player.entity_id, notice=notice)

    def _pick_practice_target(self, player, selection):
        from .practice_catalog import catalog, definition

        now = self.simulation_time
        controls = self._practice_controls(player)
        if now < controls.practice_next_pick:
            return
        controls.practice_next_pick = now + .4
        try:
            target = catalog(self.practice_game)[selection & 0xffff]
            if not target.installed:
                raise ValueError('Missing Polygon vehicle resources')
            selected = definition(self.practice_game, target, selection >> 16)
        except (KeyError, OSError, ValueError, ParseError):
            self.emit('practice_catalog_status', player.entity_id, selected=False)
            return
        controls.practice_target = selected
        self.emit('practice_catalog_status', player.entity_id, selected=True)
        if (state := self.practice_quick_targets.get(player.entity_id)) is not None:
            self._emit_practice_quick_state(player, state)

    def _make_practice_scene(self, definition):
        from collections import ChainMap
        from .mesh_files import MeshFiles

        root = self.world.assets
        scene = root.for_vehicle(self.practice_game, definition)
        scene.practice_shape_key = definition.descriptor
        scene.mesh_files = MeshFiles()
        scene.mesh_files.partitions = ChainMap({}, root.mesh_files.partitions)
        scene.terrain_meshes = ChainMap({}, root.terrain_meshes)
        scene._owns_mesh_files = True
        try:
            self._configure_bot_scene(scene, definition)
            scene.prepare(self.terrain)
        except BaseException:
            scene.close()
            raise
        return scene

    def _practice_placement_point(self, player):
        point = player.gun.point
        if point is None:
            _, point = self.aim_hit(player)
        elif player.gun.local:
            point = tuple(a+b for a,b in zip(point, player.pose.position))
        return point

    def _spawn_practice_target(self, player_vehicle, *, point=None):
        now = self.simulation_time
        controls = self._practice_controls(player_vehicle)
        if self.world is None or now < controls.practice_next_spawn:
            return
        controls.practice_next_spawn = now+.4
        selected = controls.practice_target
        presets = self.practice_types.get(controls.practice_selection)
        if not presets:
            self.emit('practice_notice', player_vehicle.entity_id, notice=sandbox.TARGET_SLOTS_FULL)
            return
        preset = self.practice_default_scenes.get(presets[0])
        if selected is None and preset is None:
            # Resource-free simulation fixtures do not have stock scenes.
            slots = presets
        else:
            requested = selected if selected is not None else preset.definition
            slots = sorted(self.practice_slots, key=lambda ident: (
                ident != controls.practice_reuse_slot,
                ident not in self.practice_spawned,
                self.vehicles[ident].definition != requested,
                self.practice_numbers.get(ident, ident)))
        if self.proving_ground:
            slots = (entity for entity in slots if self.vehicles[entity].team != player_vehicle.team
                     and self.proving_ground.owners.get(entity, player_vehicle.entity_id) == player_vehicle.entity_id)
        entity = next((ident for ident in slots if not self.vehicles[ident].alive), None)
        if entity is None:
            self.emit('practice_notice', player_vehicle.entity_id, notice=sandbox.TARGET_SLOTS_FULL)
            return
        if point is None:
            point = self._practice_placement_point(player_vehicle)
        x, _, z = point
        yaw = player_vehicle.pose.yaw
        if controls.practice_return_fire:
            px, _, pz = player_vehicle.pose.position
            yaw = math.atan2(px-x, pz-z)
        current = self.world.assets_for(entity)
        assets = preset if selected is None and preset is not None and current.definition != preset.definition else current
        new_scene = selected is not None and current.definition != selected
        if new_scene:
            try:
                assets = self._make_practice_scene(selected)
            except (OSError, ValueError, ParseError):
                self.emit('practice_catalog_status', player_vehicle.entity_id, selected=False)
                return
        changed = assets is not current
        # A replacement recreates the native body, including on rollback.
        # Enable it for the placement query and suspend it again on failure.
        parked = entity not in self.practice_active
        if parked:
            self.world.set_tracked_presence(entity, True)
        pose = None
        try:
            pose = (self.world.replace_training_body(entity, assets, ((x, z, yaw),)) if changed
                    else self.world.training_placement(entity, x, z, yaw))
        finally:
            if parked and pose is None:
                self.world.set_tracked_presence(entity, False)
            if new_scene and self.world.assets_for(entity) is not assets:
                self.world.release_practice_scene(assets)
        if pose is None:
            self.emit('practice_feedback', player_vehicle.entity_id, notice=sandbox.MENU_BLOCKED)
            return
        new = entity not in self.practice_spawned
        new_model = changed and not new and self.vehicles[entity].descriptor != assets.definition.descriptor
        if new_model:
            self._cancel_practice_projectiles({entity})
            self.emit('practice_retire', entity)
            self.practice_client_ids[entity] = self.practice_next_client_id
            self.practice_next_client_id += 1
        if changed:
            self._restore_vehicle(entity, pose, replacement=(assets.definition.descriptor, None, (), 0))
            previous_scene = self.practice_scenes.pop(entity, None)
            if previous_scene is not None:
                self.world.release_practice_scene(previous_scene)
            if new_scene:
                self.practice_scenes[entity] = assets
            self._refresh_training_geometry()
        else:
            self._restore_vehicle(entity, pose)
        target = self.vehicles[entity]
        target.mad_unspotted = False
        if new:
            number = self.practice_numbers[entity] = len(self.practice_numbers)+1
            target.nickname = f'dummy {number}'
        if controls.practice_return_fire:
            self.practice_gunners[entity] = TrainingBot(entity)
        else:
            self.practice_gunners.pop(entity, None)
        self.practice_spawned.add(entity)
        self.practice_active.add(entity)
        if self.proving_ground:
            self.proving_ground.placed(target, player_vehicle)
        self.motion_frame = None
        if controls.practice_reuse_slot == entity:
            controls.practice_reuse_slot = None
        self.emit('practice_spawn', entity, first=new or new_model, placed_by=player_vehicle.entity_id,
                  position=pose.position)

    def _park_practice_target(self, vehicle):
        entity = vehicle.entity_id
        low_x, low_z, _, _ = self.world.assets.bounds
        slot = entity-self.entity_base-201
        vehicle.pose = Pose((low_x-70., vehicle.pose.position[1], low_z-70.-20.*slot), 0.)
        self.world.relocate_training_body(entity, vehicle.pose)
        # Otherwise the solver clamps all off-map targets to the same corner.
        self.world.set_tracked_presence(entity, False)
        vehicle.health = vehicle.flags = 0
        vehicle.speed = 0.
        vehicle.engine_mode = (0, 0)

    def _clear_practice_targets(self, player_vehicle):
        if self.world is None:
            return
        controls = self._practice_controls(player_vehicle)
        controls.practice_reuse_slot = None
        controls.practice_next_spawn = 0.
        self._remove_practice_targets(self._owned_targets(player_vehicle).copy())
        if self.proving_ground:
            series = self.proving_ground.series.pop(player_vehicle.entity_id, None)
            if series is not None:
                self.emit('proving_range_series', player_vehicle.entity_id, **series.results())
        self.emit('practice_notice', player_vehicle.entity_id, notice=sandbox.TARGETS_CLEARED)

    def _remove_practice_targets(self, entities):
        for entity in sorted(entities):
            if self.proving_ground:
                self.proving_ground.remove(entity)
            target = self.vehicles[entity]
            self._cancel_burst(target)
            self._stop_fire(target, self.simulation_time, 'practice_clear')
            self._stop_consumables(target)
            self._lose_target(entity)
            if self.recon is not None:
                self.recon.remove_vehicle(entity)
                self._recon_camouflage_still.pop(entity, None)
            self._park_practice_target(target)
            self.emit('practice_clear', entity, position=target.pose.position)
            self.practice_gunners.pop(entity, None)
            self.respawn_at.pop(entity, None)
        self._cancel_practice_projectiles(entities)
        self.practice_active.difference_update(entities)
        self.practice_next_spawn = 0.
        self.motion_frame = None

    def _refresh_sandbox_targeting(self, vehicle):
        item = self.sense_equipment and self.sense_equipment.mobility(vehicle)
        vehicle.gun.set_factors(self._crew_role_factor(vehicle, 'gunner')
                                * sandbox.stat_bonus(vehicle, sandbox.STAT_TURRET)
                                * (item.traverse if item else 1.), 1.)
        self.emit('targeting', vehicle.entity_id, yaw_rate=vehicle.gun.yaw_rate,
                  pitch_rate=vehicle.gun.pitch_rate)

    def _update_sandbox_health(self, vehicle):
        base = vehicle.sandbox_base_health or vehicle.max_health
        bonus = sandbox.stat_bonus(vehicle, sandbox.STAT_HEALTH)
        new_max = min(32767, int(base * bonus + .5))
        vehicle.sandbox_base_health = base if bonus != 1. else None
        if new_max == vehicle.max_health:
            return False
        if vehicle.alive:
            vehicle.health = max(1, int(vehicle.health * new_max / vehicle.max_health + .5))
        vehicle.max_health = new_max
        return True

    def _set_sandbox_stat(self, vehicle, kind, strength):
        if kind == sandbox.STAT_BOOST:
            vehicle.sandbox_boost_strength = strength
            vehicle.sandbox_boost = bool(strength)
        elif kind == sandbox.STAT_RELOAD:
            # 0 restores the stock cycle, 1–100 selects 5.0–0.5 s.
            seconds = 5. - 4.5*(strength-1)/99 if strength else 0.
            self._set_fast_reload(vehicle, bool(strength), override=seconds)
        else:
            if strength:
                vehicle.sandbox_stats[kind] = strength
            else:
                vehicle.sandbox_stats.pop(kind, None)
            if kind in (sandbox.STAT_AIM, sandbox.STAT_ACCURACY, sandbox.STAT_TURRET):
                self._refresh_sandbox_targeting(vehicle)
            elif kind == sandbox.STAT_HEALTH and self._update_sandbox_health(vehicle):
                self.emit('max_health', vehicle.entity_id, max_health=vehicle.max_health, health=vehicle.health)

    def _apply_initial_preset(self, vehicle):
        for stat, strength in enumerate(vehicle.sandbox_preset):
            if strength:
                self._set_sandbox_stat(vehicle, stat, strength)

    def _clear_sandbox_stats(self, vehicle):
        if not getattr(vehicle, 'sandbox_stats', None):
            return
        refresh_aim = bool(vehicle.sandbox_stats.keys() &
                           {sandbox.STAT_AIM, sandbox.STAT_ACCURACY, sandbox.STAT_TURRET})
        vehicle.sandbox_stats.clear()
        self._update_sandbox_health(vehicle)
        if refresh_aim:
            self._refresh_sandbox_targeting(vehicle)

    def _cancel_practice_projectiles(self, entities):
        for shot, projectile in tuple(self.projectiles.items()):
            if projectile.shooter in entities:
                self.emit('shot_end', projectile.shooter, shot=shot, point=projectile.position,
                          guided=projectile.shell.missile is not None)
                del self.projectiles[shot]

    def _advance_practice(self, now):
        if self.proving_ground and self.world is not None and now >= self.proving_ground.next_service_check:
            self.proving_ground.next_service_check = now + .5
            for player in self.players.values():
                v = self.vehicles[player.vehicle_id]
                if not player.attached or not player.loaded:
                    self.proving_ground.service_since.pop(v.entity_id, None)
                    continue
                if not self.proving_ground.service_due(v, now, grounded=self.world.motion[v.entity_id].grounded):
                    continue
                if v.health < v.max_health or self._needs_restoration(v):
                    self._repair_tracks(v, now)
                    self._heal_crew(v, now)
                    self._stop_fire(v, now, 'proving_ground_service')
                    v.health = v.max_health
                    self.emit('sandbox_restore_hp', v.entity_id, health=v.health)
        if self.practice_timer_at and now >= self.practice_timer_at:
            self.practice_timer_at = now+self.battle_seconds
            self.emit('period', period=3, seconds=self.battle_seconds, winner=0)

    def _restore_range_for_reentry(self):
        if self.proving_ground and self.world and all(
                account in self.hangar_players or not player.attached and player.departure_reason == 'leave'
                for account, player in self.players.items()):
            # AreaDestructibles animates newly added records only. Every observer
            # must have unloaded the scene before restored colliders can be shown.
            restored = self.world.restore_range_sector(proving_ground_rules.in_demolition_sector)
            for key in restored:
                self.destructions.pop(key, None)
            if restored:
                self.emit('proving_sector_restored', count=len(restored))

    def training_tank_available(self, account_id):
        vehicle = self.vehicle_for(account_id)
        if (resurrection := getattr(self, 'uprising', None)) is not None:
            return (resurrection.remaining(vehicle.entity_id) > 0
                    and (vehicle.alive or account_id in self.hangar_players))
        boss = self.big_boss
        if boss is not None and boss.tickets and boss.lives.get(vehicle.entity_id, 1) <= 0:
            return False
        return self.unlimited_lives or vehicle.alive

    def _advance_proving_loop(self, now, dt, flying):
        ground = self.proving_ground
        track = proving_ground_rules
        if self.world is None:
            return None
        ride = ground.loop_ride
        if ride is None:
            entry_x = track.loop_east(0.)
            _, entry_z = track.LOOP_CENTER
            for vehicle in self.vehicles.values():
                entity = vehicle.entity_id
                x, y, z = vehicle.pose.position
                if (vehicle.account_id is not None and abs(z - entry_z) <= .74
                        and abs(x - entry_x) <= 1.7 and vehicle.speed >= 5.
                        and abs(wrap(vehicle.pose.yaw)) <= .21 and entity not in flying
                        and self.world.motion[entity].grounded
                        and self._active_control_flags(vehicle, now) & 3 == 1):
                    offset = (x - entry_x, y - self.terrain.height(*track.LOOP_CENTER), z - entry_z)
                    ground.loop_ride = ride = track.LoopRide(entity, vehicle.speed,
                                                            offset, vehicle.pose.position)
                    break
            if ride is None:
                return None
        entity = ride.entity
        vehicle = self.vehicles[entity]
        if (entity in flying or not vehicle.alive or not self._player_attached(vehicle)
                or vehicle.pose.position != ride.position):
            ground.loop_ride = None
            return None
        position, velocity, pitch, rebase = ride.advance(dt, self.terrain.height(*track.LOOP_CENTER))
        pose = Pose(position, 0., pitch)
        finished = ride.angle >= math.tau
        if finished:
            # Finish on the outgoing tangent with the same entry momentum.
            velocity = (0., 0., ride.entry_speed)
            ground.loop_ride = None
        self.world.relocate_training_body(entity, pose, motion=Motion(velocity, grounded=finished))
        vehicle.pose = pose
        vehicle.speed = math.hypot(*velocity)
        vehicle.engine_mode = (3, 1)
        self._landing_airborne_since.pop(entity, None)
        self._landing_skids.pop(entity, None)
        if rebase:
            self.emit('orientation_rebased', entity, position=position, yaw=pose.yaw,
                      pitch=pose.pitch, roll=pose.roll, at=now)
        return entity

    def _damage_scenario_target(self, target, amount, source, at, *, shell_hit,
                                hit_effect=None, reflector_hit=False):
        """Damage a physical target without feeding any battle-mode state."""
        damage = min(target.health, amount)
        if damage <= 0:
            return 0
        target.health -= damage
        target.damage_received += damage
        self.emit('health', source or 0, target.entity_id, health=target.health,
                  **({'received_damage': damage} if shell_hit and source is not None else {}),
                  **({'reflector_hit': True} if reflector_hit else {}),
                  **({'hit_effect': hit_effect} if hit_effect is not None else {}))
        if not target.alive:
            target.flags = 0
            target.engine_mode = (0, 0)
            target.killer = source or 0
            target.death_at = at
            target.submerged_since = None
            self._set_hazard_warning(target, None)
            self._stop_fire(target, at, 'scenario_target')
            self._stop_consumables(target)
            self.practice_gunners.pop(target.entity_id, None)
            self.emit('killed', source or 0, target.entity_id, keep_roster=False)
            self._lose_target(target.entity_id)
        return damage
