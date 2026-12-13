"""6DOF flight, impulse, and mass-property helpers backed by the Rust physics core."""
import math

import numpy as np

from .collision_scene import GroundMotion, Pose
from .mass_properties import VehicleMassModel
from .orientation import matrix


class _CollisionDynamicsMixin:
    """Flight, impulse, fall-tracking, and mass-model methods mixed into CollisionWorld."""

    def _dynamic_mass_properties(self, entity, turret_yaw):
        """Return the explicit local mass model for a vehicle at a turret yaw."""
        assets = self.assets_for(entity)
        cached = self._mass_models.get(id(assets))
        if cached is None:
            model = VehicleMassModel(assets.definition, assets.tank_shapes, assets.turret_node)
            self._mass_models[id(assets)] = (assets, model)
        else:
            _, model = cached
        return model.at_yaw(turret_yaw)

    @staticmethod
    def _center_velocity(velocity, angular, offset):
        vx, vy, vz = velocity
        wx, wy, wz = angular
        x, y, z = offset
        return vx + (wy * z - wz * y), vy + (wz * x - wx * z), vz + (wx * y - wy * x)

    @property
    def supports_flight(self):
        return True

    def flight_spin(self, entity):
        return self._unified_physics.angular_velocities.get(entity, (0., 0., 0.))

    def set_flight_velocity(self, entity, velocity, angular=(0., 0., 0.), *, sandbox_landing: bool | None = None):
        pose, state = self.poses[entity], self.motion[entity]
        if not self._unified_physics.pose_clear(entity, pose):
            return False
        self._unified_physics.set_velocity(
            entity, velocity, angular, grounded=False, sandbox_landing=sandbox_landing
        )
        state.velocity, state.grounded = tuple(float(v) for v in velocity), False
        self._synced[entity] = (pose, state)
        self._unified_physics._synced_kinematics[entity] = (pose, state.velocity, False)
        return True

    def add_flight_velocity(self, entity, delta, *, angular_delta=None, linear_damping=None):
        state = self.motion[entity]
        velocity = tuple(current + extra for current, extra in zip(state.velocity, delta))
        angular = self.flight_spin(entity)
        if angular_delta is not None:
            angular = tuple(current + extra for current, extra in zip(angular, angular_delta))
        pose = self.poses[entity]
        if not self._unified_physics.pose_clear(entity, pose):
            return False
        self._unified_physics.set_velocity(
            entity, velocity, angular, grounded=False, linear_damping=linear_damping
        )
        state.velocity, state.grounded = tuple(float(v) for v in velocity), False
        self._synced[entity] = (pose, state)
        self._unified_physics._synced_kinematics[entity] = (pose, state.velocity, False)
        return True

    def set_flight_spin(self, entity, angular):
        """Change the spin without changing the rigid body's linear momentum."""
        pose = self.poses[entity]
        com = self.ground_mass_properties[entity].center_of_mass
        offset = matrix(pose.yaw, pose.pitch, pose.roll) @ com
        spin_delta = tuple(old - new for old, new in zip(self.flight_spin(entity), angular))
        origin_velocity = self._center_velocity(self.motion[entity].velocity, spin_delta, offset)
        return self.set_flight_velocity(entity, origin_velocity, angular)

    def add_airborne_velocity(self, entity, delta, *, angular_delta=None):
        if self.motion[entity].grounded:
            return False
        return self.add_flight_velocity(entity, delta, angular_delta=angular_delta)

    def add_ground_velocity(self, entity, x, z):
        if not self.experimental_ground_impacts or not self.motion[entity].grounded:
            return False
        state = self.ground_motion[entity]
        motion = self.motion[entity]
        vx, vy, vz = motion.velocity
        if state.active and state.velocity is not None:
            vx, vz = state.velocity
        new_vx, new_vz = float(vx + x), float(vz + z)
        self.ground_motion[entity] = GroundMotion((new_vx, new_vz), state.yaw_rate, True)
        if getattr(self, '_unified_physics', None) is not None:
            velocity = (new_vx, float(vy), new_vz)
            self._unified_physics.set_velocity(
                entity, velocity, self.flight_spin(entity), grounded=True
            )
            motion.velocity = velocity
            pose = self.poses[entity]
            self._synced[entity] = (pose, motion)
            self._unified_physics._synced_kinematics[entity] = (pose, velocity, True)
        return True

    def deferred_impulse(self, entity, delta, spin, *, dt, max_speed, damping=None):
        """Test a queued impulse against the live hull and its next swept pose."""
        if entity not in self.bodies:
            return False
        pose = self.poses[entity]
        state = self.motion[entity]
        slides = spin is None and state.grounded and self.experimental_ground_impacts
        current = state.velocity
        ground = self.ground_motion[entity]
        if slides and ground.active and ground.velocity is not None:
            current = ground.velocity[0], 0., ground.velocity[1]
        velocity = tuple(a + b for a, b in zip(current, delta))
        if not all(map(math.isfinite, velocity)):
            return False
        length = math.hypot(*velocity)
        if length > max_speed:
            velocity = tuple(v * max_speed / length for v in velocity)
        ahead = Pose(tuple(p + v * dt for p, v in zip(pose.position, velocity)),
                     pose.yaw, pose.pitch, pose.roll)
        if (
            not self._inside(pose, entity)
            or not self._inside(ahead, entity)
            or not self._unified_physics.pose_clear(entity, pose)
            or not self._unified_physics.pose_clear(entity, ahead)
        ):
            return False
        if slides:
            return self.add_ground_velocity(entity, velocity[0] - current[0], velocity[2] - current[2])
        angular = self.flight_spin(entity)
        omega = tuple(a + b for a, b in zip(angular, spin)) if spin is not None else angular
        angular_speed = math.hypot(*omega)
        limit = self.DYNAMIC_MAX_LAUNCH_ANGULAR_SPEED
        if angular_speed > limit:
            omega = tuple(v * limit / angular_speed for v in omega)
        return self.add_flight_velocity(entity, tuple(v - c for v, c in zip(velocity, current)),
                                        angular_delta=tuple(v - c for v, c in zip(omega, angular)),
                                        linear_damping=damping)

    def dynamic_commit(self, dt, *, piloted=()):
        if not (math.isfinite(dt) and dt > 0):
            raise ValueError('Invalid dynamic motion interval')
        outcomes = self._unified_physics.step_world(self, {}, dt, piloted=piloted)
        return any(moved for _, moved in outcomes.values())

    def _begin_fall(self, entity, pose):
        self._fall_episodes[entity] = self._fall_episodes.get(entity, 0) + 1
        self._fall_peaks[entity] = float(pose.position[1])
        self._track_impact_peaks.pop(entity, None)
        self._lean_states.pop(entity, None)
        self._drive_blocked.pop(entity, None)

    def _record_track_impact(self, entity, point, normal, speed, height):
        """Record a contact with a lower track surface, with one peak per side."""
        if normal[1] < .25 or speed <= 0.:
            return
        candidates = []
        for name, low, high in self._component_bounds(entity):
            if not name.startswith('chassis_track_'):
                continue
            if (low[0] - .12 <= point[0] <= high[0] + .12
                    and low[2] - .12 <= point[2] <= high[2] + .12
                    and point[1] <= low[1] + max(.2, (high[1] - low[1]) * .55)):
                candidates.append((abs(float(point[0]) - (low[0] + high[0]) * .5), name))
        if not candidates:
            return
        name = min(candidates)[1]
        peaks = self._track_impact_peaks.setdefault(entity, {})
        old_speed, old_height = peaks.get(name, (0., 0.))
        if speed <= old_speed + 1e-6 and height <= old_height + 1e-6:
            return
        peaks[name] = max(old_speed, speed), max(old_height, height)
        self.track_impacts.append(dict(entity=entity, track=name, speed=float(speed),
            height=float(height), episode=self._fall_episodes.get(entity, 0)))
