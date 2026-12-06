"""6DOF rigid-body dynamics, airborne flight, and fall/air-ram helpers for CollisionWorld."""
from functools import partial
import math
from pathlib import Path

import numpy as np
import pybullet as bullet

from .collision_scene import (DynamicBody, GroundMotion, Motion, Pose,
                              _DYNAMIC_GROUP, _TRACKED_GROUP)
from .dava_scene import components
from .fall_damage import MIN_HULL_DAMAGE_SPEED, evaluate_fall_impact, impact_damage_speed
from .mass_properties import VehicleMassModel
from .mesh_files import bullet_mesh_paths
from .orientation import matrix, quaternion
from .vector_math import vector_length as _vector_length


class _CollisionDynamicsMixin:
    def _dynamic_shape(self, entity):
        """Compound convex hulls from the selected vehicle's collision mesh.

        Dynamic concave triangle meshes are static-only in the pinned Bullet
        build. Passing the same mesh vertex clouds as GEOM_MESH children of a
        positive-mass body makes Bullet build convex hulls instead. This keeps
        component cavities/angles that an AABB fit would fill, while retaining
        hull and track pieces as separate convex shapes. The turret is a
        convex hull of its full yaw sweep, so live aim cannot create another
        native collision shape each frame.
        """
        assets = self.assets_for(entity)
        if getattr(assets, 'contact_proxies', None):
            return self._dynamic_proxy_shape(entity, assets)
        file_names, temporary_files, positions, orientations = [], [], [], []
        shape_lows, shape_highs = [], []
        for name, vertices in (getattr(assets, '_convex_shapes', None) or assets.tank_shapes):
            position, orientation = (0., 0., 0.), (0., 0., 0., 1.)
            if name == assets.turret_node:
                pivot = np.asarray(assets.definition.aiming.turret_position, dtype=float)
                vertices = np.array(vertices, dtype=float, copy=True)
                # Scale the 16-gon beyond its circumradius so the polygon
                # circumscribes each vertex's continuous yaw circle.
                vertices[:,(0,2)] *= 1. / math.cos(math.pi / 16.)
                vertices = np.concatenate([vertices @ matrix(yaw).T + pivot
                    for yaw in np.linspace(0., math.tau, 16, endpoint=False)],axis=0)
            if (np.asarray(vertices).ndim != 2 or np.asarray(vertices).shape[1:] != (3,)
                    or not len(vertices) or not np.isfinite(vertices).all()):
                raise ValueError('Invalid vehicle dynamic collision geometry')
            extent = np.ptp(vertices, axis=0)
            if not np.isfinite(extent).all() or np.any(extent <= 0):
                raise ValueError('Degenerate vehicle dynamic collision geometry')
            shape_lows.append(np.min(vertices,axis=0))
            shape_highs.append(np.max(vertices,axis=0))
            filename, created = assets.mesh_files.mesh_with_creation_status(vertices)
            file_names.append(filename)
            if created:
                temporary_files.append(filename)
            positions.append(position)
            orientations.append(orientation)
        if not file_names:
            raise ValueError('Vehicle has no dynamic collision geometry')
        self.dynamic_bounds[entity] = (
            tuple(float(value) for value in np.min(shape_lows,axis=0)),
            tuple(float(value) for value in np.max(shape_highs,axis=0)))
        try:
            with bullet_mesh_paths(file_names) as compatible:
                shape = bullet.createCollisionShapeArray(shapeTypes=[bullet.GEOM_MESH]*len(file_names),
                    fileNames=compatible, meshScales=[(1.,1.,1.)]*len(file_names),
                    collisionFramePositions=positions,
                    collisionFrameOrientations=orientations,
                    physicsClientId=self.cid)
        finally:
            # PyBullet reads OBJ files synchronously. Remove these temporary
            # convex-mesh inputs; Bullet keeps the loaded shape until the
            # bounded collision world is disconnected.
            for filename in temporary_files:
                Path(filename).unlink(missing_ok=True)
        return shape

    def _dynamic_proxy_shape(self, entity, assets):
        """Four small parts, including one analytic full-yaw turret cylinder."""
        from .physics_proxy import swept_turret
        kinds, files, halves, radii, lengths, positions, orientations = [], [], [], [], [], [], []
        lows, highs = [], []
        for source in assets.contact_proxies:
            part = swept_turret(source) if source.name == assets.turret_node else source
            offset = (np.asarray(assets.definition.aiming.turret_position, dtype=float)
                      if source.name == assets.turret_node else np.zeros(3))
            if part.kind == 'prism':
                kinds.append(bullet.GEOM_MESH)
                files.append(assets.mesh_files.mesh(part.vertices))
                position = offset
                low, high = np.min(part.vertices, axis=0), np.max(part.vertices, axis=0)
            else:
                kinds.append(bullet.GEOM_CYLINDER if part.kind == 'cylinder' else bullet.GEOM_BOX)
                files.append('')
                position = np.asarray(part.center)+offset
                extent = (np.asarray((part.radius,part.length*.5,part.radius))
                          if part.kind == 'cylinder' else np.asarray(part.half_extents))
                low, high = np.asarray(part.center)-extent, np.asarray(part.center)+extent
            halves.append(part.half_extents)
            radii.append(part.radius)
            lengths.append(part.length)
            positions.append(tuple(position))
            # Bullet cylinders are Z-up; all TFS vehicle dimensions are Y-up.
            orientations.append((math.sqrt(.5),0.,0.,math.sqrt(.5))
                                if part.kind == 'cylinder' else (0.,0.,0.,1.))
            lows.append(low+offset);highs.append(high+offset)
        with bullet_mesh_paths(files) as compatible:
            shape = bullet.createCollisionShapeArray(shapeTypes=kinds, fileNames=compatible,
                halfExtents=halves, radii=radii, lengths=lengths,
                meshScales=[(1.,1.,1.)]*len(kinds), collisionFramePositions=positions,
                collisionFrameOrientations=orientations, physicsClientId=self.cid)
        self.dynamic_bounds[entity] = (tuple(np.min(lows,axis=0)),tuple(np.max(highs,axis=0)))
        return shape

    def _dynamic_mass_properties(self, entity, turret_yaw):
        """Return the explicit local mass model for an airborne hull.

        The tracked solver never uses this.  Experimental Bullet bodies use
        exactly the named collision meshes and XML component masses that are
        already selected for this vehicle, so a body is never given a generic
        cube's inertia merely because it has left the ground.
        """
        assets = self.assets_for(entity)
        cached = self._mass_models.get(id(assets))
        if cached is None:
            model = VehicleMassModel(assets.definition, assets.tank_shapes, assets.turret_node)
            self._mass_models[id(assets)] = (assets, model)
        else:
            _, model = cached
        return model.at_yaw(turret_yaw)

    @staticmethod
    def _pose_from_quaternion(position, orientation, reference=None, *, rotation=None):
        """Convert Bullet's quaternion to the project's Y-up angle order.

        One orientation has infinitely many Euler descriptions.  Picking the
        usual principal values on every Bullet tick makes an airborne hull
        appear to jump by π in yaw and roll as pitch crosses ±π/2.  ``reference``
        is the previous mirrored pose, so choose the equivalent description
        nearest to it.  The result still recreates Bullet's rotation matrix;
        this is continuity selection, not an approximation of the attitude.
        """
        if rotation is None:
            rotation = np.asarray(bullet.getMatrixFromQuaternion(orientation), dtype=float).reshape(3,3)
        sine = max(-1., min(1., -float(rotation[1,2])))
        cosine = math.hypot(float(rotation[0,2]), float(rotation[2,2]))

        def nearest_turn(value, previous):
            return value + math.tau*round((previous-value)/math.tau)

        # At a gimbal singularity the matrix determines yaw-roll (pitch +π/2)
        # or yaw+roll (pitch -π/2), rather than either angle independently.
        # Solve that constraint for the pair nearest to the old pair.  Merely
        # applying atan2 to zero entries loses a real rotation here.
        if cosine <= 1e-7:
            pitch = math.copysign(math.pi/2, sine)
            if sine >= 0.:
                combined = math.atan2(float(rotation[0,1]), float(rotation[0,0]))
                if reference is None:
                    yaw, roll = combined, 0.
                else:
                    combined = nearest_turn(combined, reference.yaw-reference.roll)
                    yaw = (combined+reference.yaw+reference.roll)*.5
                    roll = yaw-combined
            else:
                combined = math.atan2(-float(rotation[0,1]), float(rotation[0,0]))
                if reference is None:
                    yaw, roll = combined, 0.
                else:
                    combined = nearest_turn(combined, reference.yaw+reference.roll)
                    yaw = (combined+reference.yaw-reference.roll)*.5
                    roll = combined-yaw
            if reference is not None:
                pitch = nearest_turn(pitch, reference.pitch)
            return Pose(tuple(float(value) for value in position), yaw, pitch, roll)

        # ``orientation.matrix`` has pitch at -m[1,2], yaw at m[0,2]/m[2,2]
        # and roll at m[1,0]/m[1,1].  The second branch has the same matrix:
        # (yaw+π, π-pitch, roll+π).  Compare both after unwrapping by full
        # turns relative to the old pose.
        pitch = math.atan2(sine, cosine)
        yaw = math.atan2(float(rotation[0,2]), float(rotation[2,2]))
        roll = math.atan2(float(rotation[1,0]), float(rotation[1,1]))
        if reference is None:
            return Pose(tuple(float(value) for value in position), yaw, pitch, roll)
        candidates = []
        for candidate in ((yaw, pitch, roll),
                          (yaw+math.pi, math.pi-pitch, roll+math.pi)):
            unwrapped = tuple(nearest_turn(value, previous) for value,previous in zip(
                candidate, (reference.yaw, reference.pitch, reference.roll)))
            distance = sum((value-previous)**2 for value,previous in zip(
                unwrapped, (reference.yaw, reference.pitch, reference.roll)))
            candidates.append((distance, unwrapped))
        _, (yaw, pitch, roll) = min(candidates, key=lambda item: item[0])
        return Pose(tuple(float(value) for value in position), yaw, pitch, roll)

    def _dynamic_start_contact(self, body, obstacles):
        """Use the contact manifold only if a nearby collider overlaps."""
        low, high = bullet.getAABB(body, physicsClientId=self.cid)
        low = tuple(value-self.SKIN for value in low)
        high = tuple(value+self.SKIN for value in high)
        nearby = {other for other, _ in bullet.getOverlappingObjects(
            low, high, physicsClientId=self.cid) or () if other in obstacles}
        # A hull corrected away from a surface can still be within the query
        # skin. Only actual overlap needs another full-world manifold pass.
        if not any(bullet.getClosestPoints(body, other, 0., physicsClientId=self.cid)
                   for other in nearby):
            return None
        # Pair queries can report a different normal at a mesh edge. Preserve
        # the original depenetration direction whenever there is contact.
        bullet.performCollisionDetection(physicsClientId=self.cid)
        points = bullet.getContactPoints(bodyA=body, physicsClientId=self.cid)
        return min((point for point in points if point[2] in obstacles and point[8] < -self.SKIN),
                   key=lambda point: point[8], default=None)

    def _launch_environment(self, entity, bounds):
        """Fingerprint the actual bodies a stationary handoff could touch."""
        nearby = {body for body, _ in bullet.getOverlappingObjects(*bounds, physicsClientId=self.cid) or ()}
        nearby.discard(self.bodies[entity])
        static = frozenset((body, bullet.getBasePositionAndOrientation(body, physicsClientId=self.cid),
                            self.breakable_bodies.get(body))
                           for body in nearby if body in self.map_bodies or body in self.terrain_bodies)
        peers = nearby - {row[0] for row in static}
        placement = frozenset((body, bullet.getBasePositionAndOrientation(body, physicsClientId=self.cid),
                               self.gun_angles.get(self.body_entities.get(body)),
                               body in self.body_entities)
                              for body in peers)
        return (static, placement, self.gun_angles.get(entity), self.dynamic_mass_yaws.get(entity),
                self.dynamic_shapes.get(entity), tuple(self.movement_bounds(entity)),
                self.movement_circle, tuple(self._contact_support_cache.get(entity, ())))

    def _rises_clear_of_terrain(self, body, delta):
        """Prove that every point gains height relative to the traversed terrain triangles."""
        dx, dy, dz = delta
        if not (dx or dz):
            return dy > 0.
        low, high = bullet.getAABB(body, physicsClientId=self.cid)
        terrain = self.terrain
        cell_x, cell_z = terrain.WIDTH / terrain.size, terrain.DEPTH / terrain.size
        def cells(lo, hi, shift, origin, cell):
            first = math.floor((lo + min(0., shift) - origin) / cell)
            last = math.floor((hi + max(0., shift) - origin) / cell)
            return slice(max(0, min(terrain.size-2, first)), max(0, min(terrain.size-2, last)) + 2)
        xs = cells(low[0], high[0], dx, terrain.MIN, cell_x)
        zs = cells(low[2], high[2], dz, terrain.MIN_Z, cell_z)
        heights = np.asarray(terrain.heights).reshape(terrain.size, terrain.size)[zs, xs].astype(float)
        heights *= terrain.HEIGHT / 65535.
        # The two triangles of a cell share its (x+1,z)–(x,z+1) edge.
        # Their directional slopes bound the rise everywhere along this slice.
        bottom, left = heights[:-1, 1:], heights[1:, :-1]
        rise_a = (bottom - heights[:-1, :-1])*(dx/cell_x) + (left - heights[:-1, :-1])*(dz/cell_z)
        rise_b = (heights[1:, 1:] - left)*(dx/cell_x) + (heights[1:, 1:] - bottom)*(dz/cell_z)
        return dy - max(rise_a.max(), rise_b.max()) > 1e-9

    def _separate_blocked_launch(self, entity, pose, body, contact, obstacles):
        """Move one swept slice away from a static face that blocks rigid takeoff."""
        terrain = contact[2] in self.terrain_bodies
        # Start above the heightfield or on the occupied side of the wall.
        # The neighboring contact planes can constrain this initial direction.
        normal = np.asarray((0., 1., 0.) if terrain else contact[7], dtype=float)
        if not terrain and (contact[2] not in self.map_bodies or contact[2] in self.breakable_bodies
                or not np.isfinite(normal).all() or abs(normal[1]) > .50
                or np.dot(normal, np.subtract(pose.position, contact[6])) <= 0.):
            return None
        previous = bullet.getContactPoints(bodyA=body, physicsClientId=self.cid)
        nearby_map = {p[2] for p in previous if p[2] in self.map_bodies and p[8] < self.STEP}
        # Find a direction tangent to adjacent faces. A vertical lift by a
        # sloping wall, or a sideward retreat on a ramp, must separate both.
        normals = np.asarray([p[7] for other in nearby_map
            for p in bullet.getClosestPoints(body, other, 0., physicsClientId=self.cid)])
        if normals.size:
            for _ in range(12):
                speeds = normals @ normal
                i = int(speeds.argmin())
                if speeds[i] >= -1e-7:
                    break
                normal -= speeds[i] * normals[i]
        # The full-yaw rigid turret can be wider than the tracked sensor. A
        # large side overlap cannot be resolved in a single handoff. Retain a
        # small separating movement only if both collider representations allow it.
        step = min(self.STEP, self.DYNAMIC_MAX_START_CORRECTION)
        delta = normal * step
        if terrain and not self._rises_clear_of_terrain(body, delta):
            return None
        candidate = Pose(tuple(map(float, pose.position + delta)), pose.yaw, pose.pitch, pose.roll)
        if self.collision_zone and self.collision_zone(pose.position) != self.collision_zone(candidate.position):
            return None
        if not self._valid_retreat(candidate, pose, entity)[0]:
            self.set_pose(self.bodies[entity], pose)
            return None
        center, orientation = bullet.getBasePositionAndOrientation(body, physicsClientId=self.cid)
        bullet.resetBasePositionAndOrientation(body, tuple(center + delta), orientation, physicsClientId=self.cid)
        next_contact = self._dynamic_start_contact(body, obstacles)
        if next_contact is not None:
            contacts = bullet.getContactPoints(bodyA=body, physicsClientId=self.cid)
            # Do not trade this overlap for another one behind the hull. A
            # Bullet map body can contain several nearby, outward-facing walls.
            for point in contacts:
                if point[2] not in obstacles or point[8] >= -self.SKIN:
                    continue
                if terrain and point[2] in self.terrain_bodies:
                    continue
                if point[2] in nearby_map and np.dot(normal, point[7]) >= -1e-7:
                    continue
                if not any(old[2:5] == point[2:5] and old[8] <= point[8] + 1e-6
                           and np.dot(old[7], point[7]) >= .95
                           and abs(np.dot(old[7], np.subtract(old[6], point[6]))) <= self.SKIN
                           for old in previous):
                    break
            else:
                # The heightfield is solid below its upper surface. Bullet's
                # double-sided triangles can report a larger back-face depth
                # during a proven upward escape. Only a non-terrain blocker
                # needs a decreasing penetration in the rigid manifold.
                if terrain or next_contact[8] > contact[8] + 1e-5:
                    return candidate
            self.set_pose(self.bodies[entity], pose)
            return None
        return candidate

    @staticmethod
    def _center_velocity(velocity, angular, offset):
        vx, vy, vz = velocity
        wx, wy, wz = angular
        x, y, z = offset
        return vx + (wy*z - wz*y), vy + (wz*x - wx*z), vz + (wx*y - wy*x)

    def _activate_dynamic(self, entity, pose, velocity, angular_velocity=(0.,0.,0.),
                          *, initialize_bullet_velocity=True, allow_separation=False):
        """Transfer a released hull to Bullet, returning its corrected pose."""
        if entity in self.dynamic_bodies:
            return None
        if entity not in self._fall_peaks or self.motion.get(entity,Motion()).grounded:
            self._begin_fall(entity,pose)
        angular_velocity = tuple(float(value) for value in angular_velocity)
        if (len(angular_velocity) != 3
                or not all(math.isfinite(value) for value in angular_velocity)):
            raise ValueError('Invalid dynamic angular velocity')
        turret_yaw = self.dynamic_mass_yaws.setdefault(
            entity, float(self.gun_angles.get(entity, (0.,0.))[0]))
        launch_angular = self.dynamic_launch_angular_velocities.setdefault(
            entity, angular_velocity)
        shape = self.dynamic_shapes.get(entity)
        if shape is None:
            shape = self.dynamic_shapes[entity] = self._dynamic_shape(entity)
        self.dynamic_fall_peak[entity] = 0.
        self.dynamic_fall_gap[entity] = 0
        properties = self._dynamic_mass_properties(entity,turret_yaw)
        launch_orientation = quaternion(pose.yaw, pose.pitch, pose.roll)
        body = bullet.createMultiBody(baseMass=properties.mass, baseCollisionShapeIndex=shape,
                    basePosition=pose.position,
                    baseOrientation=launch_orientation,
                    baseInertialFramePosition=properties.center_of_mass,
                    baseInertialFrameOrientation=(0., 0., 0., 1.),
                    physicsClientId=self.cid)
        self._sensor_filter(entity, 0, 0)
        inside = bool(self.collision_zone and self.collision_zone(pose.position))
        self._set_dynamic_zone(body, inside)
        launch_basis = matrix(pose.yaw, pose.pitch, pose.roll)
        launch_lateral = abs(float(launch_basis[:, 0] @ velocity))
        contact_friction = self._ragdoll_friction(
            math.cos(pose.pitch)*math.cos(pose.roll), launch_lateral)
        bullet.changeDynamics(body, -1, collisionMargin=.001, lateralFriction=contact_friction, restitution=0.,
                              rollingFriction=.01, spinningFriction=.01,
                              linearDamping=self.DYNAMIC_LINEAR_DAMPING, angularDamping=self.DYNAMIC_ANGULAR_DAMPING,
                              localInertiaDiagonal=properties.inertia_diagonal,
                              physicsClientId=self.cid)
        obstacles = (self.map_bodies - self.breakable_bodies.keys()) | self.terrain_bodies
        # Explicit pair queries do not check the collision masks. Include each
        # flying tank through its rigid hull and exclude its disabled sensor.
        obstacles.update(body_id for body_id, other in self.body_entities.items()
                         if other != entity and other not in self.dynamic_bodies
                         and (not self.collision_zone or self.collision_zone(self.poses[other].position) == inside))
        obstacles.update(dynamic.body for other, dynamic in self.dynamic_bodies.items()
                         if not self.collision_zone or self.collision_zone(self.poses[other].position) == inside)
        corrected_by = 0.
        contact = self._dynamic_start_contact(body, obstacles)
        start_center = None
        for _ in range(8):
            if contact is None:
                break
            if contact[2] in self.terrain_bodies and contact[7][1] <= 0.:
                break
            depth = -float(contact[8]) + self.SKIN
            normal = np.asarray(contact[7], dtype=float)
            length = _vector_length(normal)
            if (not math.isfinite(depth) or not math.isfinite(length) or length < 1e-8
                    or corrected_by + depth > self.DYNAMIC_MAX_START_CORRECTION):
                break
            normal /= length
            correction = normal * depth
            center, orientation = bullet.getBasePositionAndOrientation(body, physicsClientId=self.cid)
            if start_center is None:
                start_center = (center, orientation)
            center = np.asarray(center, dtype=float)
            center += correction
            bullet.resetBasePositionAndOrientation(body, tuple(center), orientation,
                                                    physicsClientId=self.cid)
            corrected_by += depth
            contact = self._dynamic_start_contact(body, obstacles)
        if contact is not None:
            if allow_separation and math.isfinite(contact[8]):
                if start_center is not None:
                    # The full correction failed. Try a single safe slice
                    # from the authoritative pose, not from a discarded trial.
                    bullet.resetBasePositionAndOrientation(body, *start_center, physicsClientId=self.cid)
                    contact = self._dynamic_start_contact(body, obstacles)
                separated = (self._separate_blocked_launch(entity, pose, body, contact, obstacles)
                             if contact is not None else None)
                if separated is not None:
                    self._separating_launches[entity] = separated
                    self.poses[entity] = separated
                    self._synced[entity] = (separated, self.motion[entity])
            stationary = (allow_separation and not self.collision_zone and not self.trace_dynamic_contacts
                          and not getattr(self, '_contact_query_observer', None)
                          and self.poses[entity] == pose and velocity[0] == velocity[2] == 0.)
            if stationary:
                # The temporary body may have moved within the correction
                # budget. Include every position a future attempt may query.
                low, high = bullet.getAABB(body, physicsClientId=self.cid)
                margin = 2*self.DYNAMIC_MAX_START_CORRECTION + self.STEP + self.SKIN
                bounds = (tuple(x-margin for x in low), tuple(x+margin for x in high))
            bullet.removeBody(body, physicsClientId=self.cid)
            self._sensor_filter(entity, _TRACKED_GROUP, _DYNAMIC_GROUP)
            if stationary:
                self._blocked_launches[entity] = (pose, velocity, angular_velocity, bounds,
                                                  self._launch_environment(entity, bounds))
            return None
        if initialize_bullet_velocity:
            launch_rotation = np.asarray(bullet.getMatrixFromQuaternion(launch_orientation)).reshape(3, 3)
            offset = launch_rotation @ properties.center_of_mass
            com_velocity = self._center_velocity(velocity, launch_angular, offset)
            bullet.resetBaseVelocity(body, linearVelocity=com_velocity,
                                     angularVelocity=launch_angular, physicsClientId=self.cid)
        center, orientation = bullet.getBasePositionAndOrientation(
            body, physicsClientId=self.cid)
        rotation = np.asarray(bullet.getMatrixFromQuaternion(orientation),
                              dtype=float).reshape(3,3)
        origin = np.asarray(center, dtype=float) - rotation @ np.asarray(
            properties.center_of_mass, dtype=float)
        active_pose = Pose(tuple(float(value) for value in origin),
                           pose.yaw, pose.pitch, pose.roll)
        self.dynamic_bodies[entity] = DynamicBody(
            body, properties.mass, properties.center_of_mass,
            properties.inertia_diagonal, contact_friction=contact_friction)
        self.dynamic_launch_angular_velocities.pop(entity,None)
        self.set_pose(self.bodies[entity], active_pose)
        return active_pose

    def _ground_angular_velocity(self, entity, pose):
        """World-space angular velocity from the grounded controller's rates."""
        state = self.motion.get(entity)
        if state is None:
            return (0., 0., 0.)
        vpitch, vroll = state.support_angular_rates
        if vpitch == 0. and vroll == 0.:
            _, vpitch, vroll = state.suspension_velocity
        vyaw = float(self.ground_commands.get(entity, (None, 0.))[1])
        if vpitch == 0. and vroll == 0. and vyaw == 0.:
            return (0., 0., 0.)
        cy, sy = math.cos(pose.yaw), math.sin(pose.yaw)
        forward = matrix(pose.yaw, pose.pitch, pose.roll)[:, 2]
        omega = (
            vpitch * cy + vroll * float(forward[0]),
            vyaw + vroll * float(forward[1]),
            -vpitch * sy + vroll * float(forward[2]),
        )
        if not all(math.isfinite(value) for value in omega):
            return (0., 0., 0.)
        magnitude = math.hypot(*omega)
        limit = self.TRACKED_MAX_LAUNCH_ANGULAR_SPEED
        if magnitude > limit:
            scale = limit / magnitude
            omega = tuple(value * scale for value in omega)
        return tuple(float(value) for value in omega)

    def _queue_dynamic(self, entity, pose, velocity, angular_velocity=None):
        """Defer a kinematic-to-rigid handoff until this arena tick has ended.

        CollisionWorld.move may spend part or all of the current fixed step
        advancing the swept fallback. Creating a Bullet body immediately would
        make dynamic_commit integrate it again for that same interval. Keep the
        final measured state here; dynamic_commit activates it after stepping
        bodies that were already live at the start of the tick.
        """
        if entity in self.dynamic_bodies:
            return False
        if angular_velocity is None:
            previous = self.pending_dynamics.get(entity)
            if previous is not None and any(previous[2]):
                angular_velocity = previous[2]
            else:
                angular_velocity = self._ground_angular_velocity(entity, pose)
        if (len(velocity) != 3 or len(angular_velocity) != 3
                or not all(math.isfinite(value) for value in (*velocity,*angular_velocity))):
            raise ValueError('Invalid pending dynamic state')
        self.pending_dynamics[entity] = (
            pose, tuple(float(value) for value in velocity),
            tuple(float(value) for value in angular_velocity))
        return True

    def _activate_pending_dynamics(self):
        pending, self.pending_dynamics = self.pending_dynamics, {}
        moved = False
        for entity, (pose, velocity, angular_velocity) in pending.items():
            if entity in self.dynamic_bodies:
                continue
            blocked = self._blocked_launches.get(entity)
            if blocked is not None:
                old_pose, old_velocity, old_spin, bounds, environment = blocked
                if (not self.collision_zone and not self.trace_dynamic_contacts
                        and not getattr(self, '_contact_query_observer', None)
                        and (pose, velocity, angular_velocity) == (old_pose, old_velocity, old_spin)
                        and self._launch_environment(entity, bounds) == environment):
                    continue
                del self._blocked_launches[entity]
            active = self._activate_dynamic(entity, pose, velocity, angular_velocity,
                                            allow_separation=True)
            if active is None:
                moved |= self.poses[entity] != pose
                continue
            state = self.motion[entity]
            state.velocity, state.grounded = velocity, False
            self.short_flight_spins.pop(entity,None)
            self.poses[entity] = active
            self._synced[entity] = (active,state)
            moved = True
        return moved

    @staticmethod
    def _ground_handoff_pose(pose):
        """Keep the physical attitude in the Euler branch used by ground springs.

        Free flight deliberately preserves complete turns and both equivalent
        Euler branches. The ground solver's road fits use principal pitch/roll;
        handing it a roll near 2*pi makes an ordinary spring unwind a full turn.
        This only relabels the same rotation, without moving or uprighting it.
        """
        if -math.pi/2 <= pose.pitch <= math.pi/2 and -math.pi <= pose.roll <= math.pi:
            return pose
        pitch = math.remainder(pose.pitch, math.tau)
        roll = math.remainder(pose.roll, math.tau)
        yaw = pose.yaw
        if pitch > math.pi/2:
            yaw, pitch, roll = yaw+math.pi, math.pi-pitch, roll+math.pi
        elif pitch < -math.pi/2:
            yaw, pitch, roll = yaw+math.pi, -math.pi-pitch, roll+math.pi
        return Pose(pose.position, yaw, pitch, math.remainder(roll, math.tau))

    def _commit_dynamic_handoff(self, entity, handoff, pose, previous,
                                velocity, yaw_rate, dt, *,
                                angular_velocity=None, rotation=None):
        ground_pose = self._ground_handoff_pose(pose)
        rebased = ground_pose is not pose
        limit = self.DYNAMIC_SETTLE_ANGULAR_SPEED
        if angular_velocity is not None:
            basis = (matrix(ground_pose.yaw, ground_pose.pitch, ground_pose.roll)
                     if rotation is None else rotation)
            omega = np.asarray(angular_velocity, dtype=float)
            pitch_rate = float(np.dot(omega, basis[:, 0]))
            roll_rate = float(np.dot(omega, basis[:, 2]))
        else:
            rates_pose, rates_previous = pose, previous
            if (rebased
                    or self._ground_handoff_pose(previous) is not previous
                    or abs(pose.pitch-previous.pitch) > math.pi
                    or abs(pose.roll-previous.roll) > math.pi):
                rates_pose = ground_pose
                rates_previous = self._pose_from_quaternion(previous.position,
                    quaternion(previous.yaw, previous.pitch, previous.roll), ground_pose)
            pitch_rate = float((rates_pose.pitch-rates_previous.pitch)/dt)
            roll_rate = float((rates_pose.roll-rates_previous.roll)/dt)
        pitch_rate = max(-limit, min(limit, pitch_rate))
        roll_rate = max(-limit, min(limit, roll_rate))
        self._deactivate_dynamic(entity, handoff, velocity, yaw_rate)
        self.motion[entity].suspension_velocity = (
            float(velocity[1]), pitch_rate, roll_rate)
        self.motion[entity].support_angular_rates = (pitch_rate, roll_rate)
        if rebased:
            self._spring_rates.pop(entity, None)
            self.dynamic_orientation_resets.append((entity, handoff))

    def _deactivate_dynamic(self, entity, pose, velocity=None, yaw_rate=0.):
        dynamic = self.dynamic_bodies.pop(entity)
        self.dynamic_fall_peak.pop(entity,None)
        self.dynamic_fall_gap.pop(entity,None)
        if velocity is None:
            center, orientation = bullet.getBasePositionAndOrientation(
                dynamic.body, physicsClientId=self.cid)
            linear, angular = bullet.getBaseVelocity(dynamic.body,
                                                       physicsClientId=self.cid)
            rotation = np.asarray(bullet.getMatrixFromQuaternion(orientation),
                                  dtype=float).reshape(3, 3)
            offset = rotation @ np.asarray(dynamic.center_of_mass, dtype=float)
            velocity = np.asarray(linear, dtype=float) - np.cross(
                np.asarray(angular, dtype=float), offset)
        bullet.removeBody(dynamic.body, physicsClientId=self.cid)
        self.dynamic_launch_angular_velocities.pop(entity,None)
        self.short_flight_spins.pop(entity,None)
        self.dynamic_mass_yaws.pop(entity,None)
        self._sensor_filter(entity, _TRACKED_GROUP, _DYNAMIC_GROUP)
        self.poses[entity] = pose
        # Keep the small residual velocity that qualified this quiet landing.
        # Removing the Bullet body must not turn touchdown into a one-frame
        # brake. Ground motion stores a scalar along the hull, so retain the
        # in-plane component and remove its normal component rather than
        # carrying a bounce into the tracked solver.
        road = self._road_poses.get(entity,pose)
        up = matrix(road.yaw,road.pitch,road.roll)[:,1]
        residual = np.asarray(velocity, dtype=float)
        tangent = residual-up*float(np.dot(residual,up))
        self.motion[entity] = Motion(tuple(float(value) for value in tangent), True,
                                     protect_jump_landing=self.motion[entity].protect_jump_landing)
        self._seed_support_memory(entity,pose,tangent[1])
        if self.experimental_ground_impacts:
            planar = (float(tangent[0]),float(tangent[2]))
            active = (math.hypot(*planar) > self.GROUND_IMPACT_MIN_CLOSING_SPEED
                      or abs(yaw_rate) > .01)
            self.ground_motion[entity] = GroundMotion(
                planar if active else (0.,0.), float(yaw_rate) if active else 0., active)
        self.set_pose(self.bodies[entity], pose)
        self._synced[entity] = (pose, self.motion[entity])

    def _dynamic_can_handoff(self, entity, dynamic, pose, velocity, angular_velocity, up, contacts):
        """Return a quiet, terrain-supported pose that matches its support fit."""
        def decay_settled():
            dynamic.settled_steps = max(0, dynamic.settled_steps - 1)

        spin = math.sqrt(sum(value*value for value in angular_velocity))
        if spin > self.DYNAMIC_SETTLE_ANGULAR_SPEED:
            if spin > self.DYNAMIC_SETTLE_ANGULAR_SPEED * 1.5:
                dynamic.settled_steps = 0
            else:
                decay_settled()
            return None
        ground_contacts = [point for point in contacts
                           if (point[2] in self.map_bodies or point[2] in self.terrain_bodies)
                           and point[7][1] > .35]
        has_support_contact = any(point[8] <= self.SKIN and point[9] > 0.
                                  for point in ground_contacts)
        if not has_support_contact:
            # 1-tick contact impulse dropout near the surface decays settled_steps
            # instead of wiping it; genuine separation resets completely.
            if any(point[8] <= self.DYNAMIC_HANDOFF_DISTANCE for point in ground_contacts):
                decay_settled()
            else:
                dynamic.settled_steps = 0
            return None
        # A terrain support fit has an upward normal. For an overturned hull,
        # its horizontal up-vector component bounds the best possible alignment
        # with any such normal, even on a vertical slope.
        if up[1] < 0. and math.hypot(up[0], up[2]) + 1e-12 < self.DYNAMIC_GROUND_ALIGNMENT:
            dynamic.settled_steps = 0
            return None
        ground_pose = self._ground_handoff_pose(pose)
        candidate = self._landing_support(pose.position[0],pose.position[2],ground_pose.yaw,
                                         pose.position[1],entity)
        candidate_up = matrix(candidate.yaw,candidate.pitch,candidate.roll)[:,1]
        distance = math.dist(candidate.position, pose.position)
        aligned = float(np.dot(up, candidate_up)) >= self.DYNAMIC_GROUND_ALIGNMENT
        if distance > self.DYNAMIC_HANDOFF_DISTANCE or not aligned:
            # A low-speed body can be wedged against a wall or resting on its
            # side. Only return it to the tracked solver when both its origin
            # and its up direction agree with the terrain-supported fit.
            dynamic.settled_steps = 0
            return None
        vn = float(np.dot(velocity, candidate_up))
        normal_speed = abs(vn)
        if .05 < vn <= self.DYNAMIC_SETTLE_SPEED * 1.5:
            # Tracks are in support contact and upright: softly damp small
            # upward micro-bounces before handoff so the hull settles cleanly.
            damped = tuple(float(v - .65 * vn * u) for v, u in zip(velocity, candidate_up))
            bullet.resetBaseVelocity(dynamic.body, linearVelocity=damped,
                                     angularVelocity=angular_velocity,
                                     physicsClientId=self.cid)
        if normal_speed > self.DYNAMIC_SETTLE_SPEED:
            # A hull still falling or bouncing hard must reset; small 1-tick
            # normal-speed noise decays settled_steps instead.
            if normal_speed > self.DYNAMIC_SETTLE_SPEED * 1.5:
                dynamic.settled_steps = 0
            else:
                decay_settled()
            return None
        if self._has_suspension(entity) and not self._can_carry_origin(entity,ground_pose):
            decay_settled()
            return None
        dynamic.settled_steps += 1
        if dynamic.settled_steps < self.DYNAMIC_SETTLE_STEPS:
            return None
        self._sensor_filter(entity, _TRACKED_GROUP, _DYNAMIC_GROUP)
        handoff = ground_pose
        valid, _ = self._valid(handoff, pose, entity=entity, climb=False,
                               suspension=self._has_suspension(entity))
        self._sensor_filter(entity, 0, 0)
        if not valid:
            decay_settled()
            return None
        self._road_poses[entity] = candidate
        # Keep the actual settled attitude/height and let the sprung hull
        # converge over the next drive ticks. The contact normal and endpoint
        # tangent velocity already belong to the road fit.
        return handoff

    def _recover_dynamic(self, entity, dynamic, pose, rotation):
        """Find a clear supported track pose after a rigid hull stays stuck."""
        forward = rotation[:,2]
        yaw = (math.atan2(float(forward[0]),float(forward[2]))
               if math.hypot(float(forward[0]),float(forward[2])) > .1
               else pose.yaw)
        x, _, z = pose.position
        offsets = [(0.,0.)]
        for radius in (.75,1.5,2.5,3.5):
            offsets.extend((radius*math.sin(i*math.tau/12),
                            radius*math.cos(i*math.tau/12)) for i in range(12))
        suspension = self._has_suspension(entity)
        from . import collision as _col
        reuse_contacts = (suspension
            and getattr(self._landing_support, '__func__', None) is _col._LANDING_SUPPORT_IMPL
            and getattr(self._contact_supports, '__func__', None) is _col._CONTACT_SUPPORTS_IMPL
            and getattr(self._valid, '__func__', None) is _col._VALID_IMPL
            and getattr(self._contacts, '__func__', None) is _col._CONTACTS_IMPL
            and getattr(self, '_contact_query_observer', None) is None
            and getattr(self, 'collision_zone', None) is None
            and not self.trace_dynamic_contacts)
        self._sensor_filter(entity,_TRACKED_GROUP,_DYNAMIC_GROUP)
        prepare_contacts = (reuse_contacts
            and getattr(self._compressed_track_contact, '__func__', None) is _col._COMPRESSED_CONTACT_IMPL
            and getattr(self._track_incline, '__func__', None) is _col._TRACK_INCLINE_IMPL)
        if prepare_contacts:
            rotations = {}
            self._compressed_track_contact = partial(self._recovery_track_contact, rotations)
        batch_contacts = prepare_contacts and self._can_batch_incline_rays()
        if batch_contacts:
            self._recovery_batch_active = True
        cache_raw = (reuse_contacts and _col._contact_queries is not None
                     and bullet.getClosestPoints is _col._RECOVERY_CLOSEST)
        if cache_raw:
            self._recovery_closest = _col._RecoveryClosestQueries(
                self.map_bodies, _col.CollisionWorld._blocking_contacts is _col._RECOVERY_BLOCKING_CONTACTS)
        try:
            for dx,dz in offsets:
                contacts = []
                landing_options = {'contact_result': contacts} if reuse_contacts else {}
                candidate = self._landing_support(x+dx,z+dz,yaw,pose.position[1],entity,
                                                  **landing_options)
                validation = {'measured_contacts': contacts[0]} if contacts else {}
                if (abs(candidate.position[1]-pose.position[1]) > 4.
                        or not self._valid(candidate,pose,entity=entity,climb=False,
                                           suspension=suspension, **validation)[0]
                        or (suspension and not self._can_carry_origin(entity,candidate))):
                    continue
                self._road_poses[entity] = candidate
                self._deactivate_dynamic(entity,candidate,(0.,0.,0.))
                self.dynamic_recoveries.append((entity,pose.position,candidate.position))
                return True
        finally:
            if cache_raw:
                del self._recovery_closest
            if batch_contacts:
                del self._recovery_batch_active
            if prepare_contacts:
                del self._compressed_track_contact
            if entity in self.dynamic_bodies:
                self._sensor_filter(entity,0,0)
        return False

    def _ragdoll_friction(self, alignment, lateral_speed=0.):
        """Continuous roof/side → track-supported grip, without an added force.

        When an upright hull lands sideways out of a drift, reduce lateral
        friction so the tracks slide instead of biting the ground and tripping
        the hull into a roll.
        """
        t = max(0., min(1., (alignment-.15)/.55))
        t = t*t*(3.-2.*t)
        base = self.DYNAMIC_HULL_FRICTION + t*(self.DYNAMIC_TRACK_FRICTION-self.DYNAMIC_HULL_FRICTION)
        if lateral_speed > 1.5 and alignment > .45:
            slip = min(1., (lateral_speed - 1.5) / 6.)
            floor = min(base, self.DYNAMIC_SLIP_FRICTION)
            base += slip * (floor - base)
        return base

    def _update_ragdoll_friction(self, dynamic, basis, blend, contacts=None, linear=None):
        ux, uy, uz = basis[1], basis[4], basis[7]
        if contacts is None:
            contacts = bullet.getContactPoints(bodyA=dynamic.body, physicsClientId=self.cid)
        total_weight = weighted_alignment = 0.
        for point in contacts:
            nx, ny, nz = point[7]
            if ny > .15 and point[8] <= self.SKIN and (
                    point[2] in self.map_bodies or point[2] in self.terrain_bodies):
                weight = max(1., point[9])
                total_weight += weight
                weighted_alignment += weight * (ux*nx + uy*ny + uz*nz)
        # Before first touchdown, use gravity-up as the contact prediction.
        # Once supported, the actual slope normal owns the alignment: a hull
        # following a hill on its tracks keeps ordinary track contact grip.
        alignment = weighted_alignment / total_weight if total_weight else uy
        lateral_speed = (abs(linear[0]*basis[0] + linear[1]*basis[3] + linear[2]*basis[6])
                         if linear is not None else 0.)
        target = self._ragdoll_friction(alignment, lateral_speed)
        value = dynamic.contact_friction + (target-dynamic.contact_friction)*blend
        if abs(value-dynamic.contact_friction) > 1e-5:
            dynamic.contact_friction = value
            # Sliding grip is independent of the existing rotational contact
            # resistance; reducing both would prolong a roof/side wobble.
            bullet.changeDynamics(dynamic.body, -1, lateralFriction=value,
                physicsClientId=self.cid)

    @property
    def supports_flight(self):
        return True

    def flight_spin(self, entity):
        if self._unified_physics is not None:
            return self._unified_physics.angular_velocities.get(entity, (0., 0., 0.))
        dynamic = self.dynamic_bodies.get(entity)
        if dynamic is None:
            return (0., 0., 0.)
        return bullet.getBaseVelocity(dynamic.body, physicsClientId=self.cid)[1]

    def set_flight_velocity(self, entity, velocity, angular=(0., 0., 0.), *, sandbox_landing: bool | None = None):
        if self._unified_physics is not None:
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
        pose, state = self.poses[entity], self.motion[entity]
        if entity not in self.dynamic_bodies:
            # Bullet receives the requested velocity below before it can step.
            active = self._activate_dynamic(entity, pose, state.velocity, initialize_bullet_velocity=False)
            if active is None:
                return False
            pose = self.poses[entity] = active
            self.pending_dynamics.pop(entity, None)
            self.short_flight_spins.pop(entity, None)
        dynamic = self.dynamic_bodies[entity]
        if sandbox_landing is not None:
            dynamic.sandbox_landing = sandbox_landing
        offset = matrix(pose.yaw, pose.pitch, pose.roll) @ dynamic.center_of_mass
        com_velocity = self._center_velocity(velocity, angular, offset)
        bullet.resetBaseVelocity(dynamic.body, com_velocity, angular, physicsClientId=self.cid)
        state.velocity, state.grounded = velocity, False
        self._wall_glances.pop(entity,None)
        self._synced[entity] = (pose, state)
        return True

    def add_flight_velocity(self, entity, delta, *, angular_delta=None, linear_damping=None):
        if not self.supports_flight:
            return False
        state = self.motion[entity]
        velocity = tuple(current+extra for current, extra in zip(state.velocity, delta))
        angular = self.flight_spin(entity)
        if angular_delta is not None:
            angular = tuple(current+extra for current, extra in zip(angular, angular_delta))
        if self._unified_physics is not None:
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
        if not self.set_flight_velocity(entity, velocity, angular):
            return False
        if linear_damping is not None:
            dynamic = self.dynamic_bodies[entity]
            bullet.changeDynamics(dynamic.body, -1, linearDamping=linear_damping, physicsClientId=self.cid)
            dynamic.restore_air_damping = True
        return True

    def set_flight_spin(self, entity, angular):
        """Change the spin without changing the rigid body's linear momentum."""
        pose = self.poses[entity]
        if self._unified_physics is not None:
            com = self.ground_mass_properties[entity].center_of_mass
        else:
            com = self.dynamic_bodies[entity].center_of_mass
        offset = matrix(pose.yaw, pose.pitch, pose.roll) @ com
        spin_delta = tuple(old - new for old, new in zip(self.flight_spin(entity), angular))
        origin_velocity = self._center_velocity(self.motion[entity].velocity, spin_delta, offset)
        return self.set_flight_velocity(entity, origin_velocity, angular)

    def add_airborne_velocity(self, entity, delta, *, angular_delta=None):
        state = self.motion[entity]
        if state.grounded:
            return False
        if self._unified_physics is not None or entity in self.dynamic_bodies:
            return self.add_flight_velocity(entity, delta, angular_delta=angular_delta)
        # Keep swept flight and its stored spin until the usual dynamic handoff.
        state.velocity = tuple(current + extra for current, extra in zip(state.velocity, delta))
        pending = self.pending_dynamics.get(entity)
        angular = pending[2] if pending is not None else self.short_flight_spins.get(entity, (0., 0., 0.))
        if angular_delta is not None:
            angular = tuple(before + added for before, added in zip(angular, angular_delta))
            self.short_flight_spins[entity] = angular
        if pending is not None:
            self.pending_dynamics[entity] = pending[0], state.velocity, angular
        return True

    def _terrain_probe_points(self, entity):
        assets = self.assets_for(entity)
        cached = self._terrain_probes.get(id(assets))
        if cached is not None and cached[0] is assets:
            return cached[1]
        proxies = getattr(assets, 'contact_proxies', None)
        if proxies:
            components = []
            for part in proxies:
                if part.name == assets.turret_node:
                    continue
                if part.kind == 'box':
                    cx, cy, cz = part.center
                    hx, hy, hz = part.half_extents
                    components.append([(x, y, z) for x in (cx-hx, cx+hx)
                                       for y in (cy-hy, cy+hy) for z in (cz-hz, cz+hz)])
                else:
                    components.append(part.vertices)
        else:
            shapes = getattr(assets, '_convex_shapes', None) or assets.tank_shapes
            components = [verts for name, verts in shapes if name != assets.turret_node]
        points = np.concatenate(components)
        points.setflags(write=False)
        self._terrain_probes[id(assets)] = assets, points
        return points

    def _terrain_penetration(self, pose, rotation, points):
        world_points = points @ rotation.T + pose.position
        heights = self._terrain_heights(world_points[:, 0], world_points[:, 2])
        return float(np.max(heights - world_points[:, 1]))

    def _constrain_dynamic_pose(self, entity, pose, velocity, rotation):
        """Keep dynamic hulls inside the red line and above terrain overlaps."""
        bounds = self.dynamic_bounds[entity]
        clipped = self._border_pose(pose, entity, flight_bounds=bounds, rotation=rotation)
        x, y, z = clipped.position
        vx, vy, vz = velocity
        if (x - pose.position[0]) * vx < 0.:
            vx = 0.
        if (z - pose.position[2]) * vz < 0.:
            vz = 0.
        clipped, (vx, vy, vz) = self._clip_circle(entity, clipped, (vx, vy, vz))
        x, y, z = clipped.position
        low, high = bounds
        up = rotation[1]
        down = -float(np.minimum(up * low, up * high).sum())
        # The box is only a broad-phase bound. Its corners can stick out from
        # a sloped hull or track nose and must not trigger depenetration.
        if y - down < self.terrain.height(x, z) + 2.:
            dynamic = self.dynamic_bodies[entity]
            penetration = self._terrain_penetration(clipped, rotation, self._terrain_probe_points(entity))
            from . import collision as _col
            overlap = (self.LOW_GRAVITY_TERRAIN_OVERLAP if self.GRAVITY < _col.CollisionWorld.GRAVITY
                       else self.DYNAMIC_DEEP_TERRAIN_OVERLAP)
            if dynamic.sandbox_landing:
                # Keep the tracks within the compression allowed by the ground handoff.
                overlap = self.SUSPENSION_TRAVEL
            if penetration > overlap:
                # Leave a small contact overlap so the solver can still settle
                # the landing through its contact manifold.
                residual = min(overlap, self.SKIN)
                clipped = Pose((x, y + penetration - residual, z), pose.yaw, pose.pitch, pose.roll)
                vy = max(0., vy)
        return clipped, (vx, vy, vz)

    def add_ground_velocity(self, entity, x, z):
        if not self.experimental_ground_impacts or not self.motion[entity].grounded:
            return False
        state = self.ground_motion[entity]
        vx, _, vz = self.motion[entity].velocity
        if state.active and state.velocity is not None:
            vx, vz = state.velocity
        self.ground_motion[entity] = GroundMotion((vx+x, vz+z), state.yaw_rate, True)
        return True

    def deferred_impulse(self, entity, delta, spin, *, dt, max_speed, damping=None):
        """Test a queued impulse against the live hull and its next swept pose."""
        if entity not in self.bodies or entity in self.pending_dynamics:
            return False
        pose = self.poses[entity]
        state = self.motion[entity]
        slides = spin is None and state.grounded and self.experimental_ground_impacts
        current = state.velocity
        ground = self.ground_motion[entity]
        if slides and ground.active and ground.velocity is not None:
            current = ground.velocity[0], 0., ground.velocity[1]
        velocity = tuple(a+b for a, b in zip(current, delta))
        if not all(map(math.isfinite, velocity)):
            return False
        length = math.hypot(*velocity)
        if length > max_speed:
            velocity = tuple(v*max_speed/length for v in velocity)
        ahead = Pose(tuple(p+v*dt for p, v in zip(pose.position, velocity)),
                     pose.yaw, pose.pitch, pose.roll)
        if self._unified_physics is not None:
            if (
                not self._inside(pose, entity)
                or not self._inside(ahead, entity)
                or not self._unified_physics.pose_clear(entity, pose)
                or not self._unified_physics.pose_clear(entity, ahead)
            ):
                return False
        else:
            try:
                if (not self._inside(pose, entity) or not self._inside(ahead, entity)
                        or self._contacts(pose, entity, suspension=state.grounded)
                        or self._contacts(ahead, entity, suspension=slides)):
                    return False
            finally:
                self.set_pose(self.bodies[entity], pose)
        if slides:
            return self.add_ground_velocity(entity, velocity[0]-current[0], velocity[2]-current[2])
        angular = self.flight_spin(entity)
        omega = tuple(a+b for a, b in zip(angular, spin)) if spin is not None else angular
        angular_speed = math.hypot(*omega)
        limit = self.DYNAMIC_MAX_LAUNCH_ANGULAR_SPEED
        if angular_speed > limit:
            omega = tuple(v*limit/angular_speed for v in omega)
        return self.add_flight_velocity(entity, tuple(v-c for v, c in zip(velocity, current)),
                                        angular_delta=tuple(v-c for v, c in zip(omega, angular)),
                                        linear_damping=damping)

    def _break_props_at_rigid_body(self, body, direction):
        if not self.breakable_bodies:
            return
        low, high = bullet.getAABB(body, physicsClientId=self.cid)
        nearby = bullet.getOverlappingObjects(
            tuple(v-self.SKIN for v in low), tuple(v+self.SKIN for v in high),
            physicsClientId=self.cid) or ()
        keys = set()
        for other, _ in nearby:
            if other in self.breakable_bodies and bullet.getClosestPoints(
                    body, other, self.SKIN, physicsClientId=self.cid):
                keys.add(self.breakable_bodies[other])
        for key in sorted(keys):
            self.destroy(key, direction)

    def dynamic_commit(self, dt, *, piloted=()):
        if not (math.isfinite(dt) and dt > 0):
            raise ValueError('Invalid dynamic motion interval')
        if self._unified_physics is not None:
            outcomes = self._unified_physics.step_world(self, {}, dt, piloted=piloted)
            return any(moved for _, moved in outcomes.values())
        moved = False
        previous_contacts = {}
        if self.dynamic_bodies:
            steps = max(1, math.ceil(dt / self.DYNAMIC_MAX_STEP))
            sub_dt = dt / steps
            blend = -math.expm1(-self.DYNAMIC_GRIP_BLEND_RATE * sub_dt)
            bullet.setTimeStep(sub_dt, physicsClientId=self.cid)
            for _ in range(steps):
                before = {}
                for entity,dynamic in self.dynamic_bodies.items():
                    center,orientation = bullet.getBasePositionAndOrientation(
                        dynamic.body,physicsClientId=self.cid)
                    linear,angular = bullet.getBaseVelocity(dynamic.body,
                                                            physicsClientId=self.cid)
                    basis = bullet.getMatrixFromQuaternion(orientation)
                    self._update_ragdoll_friction(dynamic, basis, blend,
                                                  contacts=previous_contacts.get(entity),
                                                  linear=linear)
                    before[entity] = (center,basis,linear,angular)
                if self.collision_zone:
                    self.refresh_collision_zones()
                bullet.stepSimulation(physicsClientId=self.cid)
                # Breakable meshes remain available for explicit contact and
                # ray queries, but cannot exert a rigid-body solver impulse.
                current_contacts = {}
                for entity,dynamic in tuple(self.dynamic_bodies.items()):
                    linear = before[entity][2]
                    self._break_props_at_rigid_body(dynamic.body, (linear[0], linear[2]))
                    contacts = bullet.getContactPoints(bodyA=dynamic.body,
                                                       physicsClientId=self.cid)
                    current_contacts[entity] = contacts
                    if contacts:
                        if dynamic.restore_air_damping and any(point[8] <= 0. for point in contacts):
                            bullet.changeDynamics(dynamic.body, -1, linearDamping=self.DYNAMIC_LINEAR_DAMPING,
                                                  physicsClientId=self.cid)
                            dynamic.restore_air_damping = False
                    self._record_fall_contacts(entity,dynamic,before[entity],contacts)
                self._record_air_rams(before, current_contacts, bullet_bodies=True)
                previous_contacts = current_contacts
        for entity, dynamic in list(self.dynamic_bodies.items()):
            contacts = previous_contacts.get(entity)
            if contacts is None:
                contacts = bullet.getContactPoints(bodyA=dynamic.body, physicsClientId=self.cid)
            if self.trace_dynamic_contacts:
                self.dynamic_contact_trace[entity] = tuple(
                    dict(body_id=int(point[2]),
                         kind=self._dynamic_contact_kind(point[2]),
                         point_on_vehicle=tuple(float(value) for value in point[5]),
                         point_on_other=tuple(float(value) for value in point[6]),
                         normal=tuple(float(value) for value in point[7]),
                         distance=float(point[8]),
                         normal_force=float(point[9]))
                    for point in contacts[:8])
            center, orientation = bullet.getBasePositionAndOrientation(dynamic.body,
                                                                          physicsClientId=self.cid)
            velocity, angular = bullet.getBaseVelocity(dynamic.body, physicsClientId=self.cid)
            rotation = np.asarray(bullet.getMatrixFromQuaternion(orientation),
                                  dtype=float).reshape(3, 3)
            ox, oy, oz = rotation @ dynamic.center_of_mass
            # Bullet reports the inertial (centre-of-mass) frame.  The rest
            # of the server, collision sensor and Mercury pose retain the
            # hull origin, so mirror back both the origin and its velocity.
            # v_origin = v_com - omega x r_com.
            origin = (center[0]-ox, center[1]-oy, center[2]-oz)
            self._fall_peaks[entity] = max(self._fall_peaks.get(entity, origin[1]), origin[1])
            wx, wy, wz = angular
            origin_velocity = (velocity[0] - (wy*oz-wz*oy),
                               velocity[1] - (wz*ox-wx*oz),
                               velocity[2] - (wx*oy-wy*ox))
            pose = self._pose_from_quaternion(origin, orientation, self.poses[entity],
                                              rotation=rotation)
            if (not all(math.isfinite(value) for value in (*pose.position, pose.yaw, pose.pitch, pose.roll))
                    or not all(math.isfinite(value) for value in (*origin_velocity, *angular))):
                raise ValueError('Non-finite experimental dynamic body state')
            clipped, clipped_velocity = self._constrain_dynamic_pose(entity, pose, origin_velocity, rotation)
            if clipped.position != pose.position:
                center = tuple(current + new - old for current, new, old
                               in zip(center, clipped.position, pose.position))
                velocity = tuple(current + new - old for current, new, old
                                 in zip(velocity, clipped_velocity, origin_velocity))
                bullet.resetBasePositionAndOrientation(dynamic.body, center, orientation, physicsClientId=self.cid)
                bullet.resetBaseVelocity(dynamic.body, velocity, angular, physicsClientId=self.cid)
                pose, origin_velocity = clipped, clipped_velocity
            previous = self.poses[entity]
            self.poses[entity] = pose
            self.motion[entity] = Motion(tuple(map(float, origin_velocity)), False,
                                         protect_jump_landing=self.motion[entity].protect_jump_landing)
            # The sensor mirrors the rigid body's exact position and rotation.
            bullet.resetBasePositionAndOrientation(self.bodies[entity], pose.position,
                                                   orientation, physicsClientId=self.cid)
            self._synced[entity] = (pose, self.motion[entity])
            moved |= math.dist(previous.position, pose.position) > 1e-7
            if entity in piloted:
                dynamic.settled_steps = 0
                dynamic.stationary_time = 0.
                continue
            handoff = self._dynamic_can_handoff(entity, dynamic, pose, velocity, angular,
                                                 rotation[:,1], contacts)
            if handoff is not None:
                # Heading is atan2(forward.x, forward.z). Its derivative
                # differs from world omega.y on a pitched/rolled landing.
                forward = rotation[:,2]
                forward_rate = np.cross(np.asarray(angular),forward)
                yaw_rate = float((forward[2]*forward_rate[0]
                                  -forward[0]*forward_rate[2])
                                 / max(1e-8,forward[0]**2+forward[2]**2))
                self._commit_dynamic_handoff(entity, handoff, pose, previous,
                                              origin_velocity, yaw_rate, dt,
                                              angular_velocity=angular,
                                              rotation=rotation)
                continue
            if dynamic.stationary_anchor is None or math.dist(
                    dynamic.stationary_anchor,pose.position) > self.DYNAMIC_STUCK_RADIUS:
                dynamic.stationary_anchor = pose.position
                dynamic.stationary_time = 0.
            else:
                dynamic.stationary_time += dt
            if dynamic.stationary_time >= self.DYNAMIC_RECOVER_AFTER:
                if not self._recover_dynamic(entity,dynamic,pose,rotation):
                    dynamic.stationary_time = 0.
        return self._activate_pending_dynamics() or moved

    def _record_fall_contacts(self, entity, dynamic, before, contacts):
        """Use pre-impulse point velocity; one HP peak per contact episode."""
        center,basis,linear,angular = before
        cx,cy,cz = dynamic.center_of_mass
        origin_y = center[1] - (basis[3]*cx + basis[4]*cy + basis[5]*cz)
        peak_height = max(self._fall_peaks.get(entity,origin_y),origin_y)
        self._fall_peaks[entity] = peak_height
        contacts = [point for point in contacts
                    if point[8] <= self.SKIN and
                    (point[2] in self.map_bodies or point[2] in self.terrain_bodies)]
        if not contacts:
            gap = self.dynamic_fall_gap.get(entity,0)+1
            self.dynamic_fall_gap[entity] = gap
            if gap >= self.DYNAMIC_FALL_GAP_STEPS:
                self.dynamic_fall_peak[entity] = 0.
            return
        self.dynamic_fall_gap[entity] = 0
        low,high = self.dynamic_bounds[entity]
        best = None
        mass_ratios = None
        rotation = np.asarray(basis).reshape(3,3)
        origin = center-rotation @ np.asarray(dynamic.center_of_mass,dtype=float)
        wx,wy,wz = angular
        for contact in contacts:
            point = contact[5]
            length = math.hypot(*contact[7])
            if not .99 <= length <= 1.01 or not all(map(math.isfinite,point)):
                continue
            nx,ny,nz = normal = tuple(value/length for value in contact[7])
            rx,ry,rz = (value-com for value,com in zip(point,center))
            center_closing = -(linear[0]*nx + linear[1]*ny + linear[2]*nz)
            speed = (center_closing - (wy*rz-wz*ry)*nx
                     - (wz*rx-wx*rz)*ny - (wx*ry-wy*rx)*nz)
            if speed <= 0. or not math.isfinite(speed):
                continue
            local_point = rotation.T @ (point-origin)
            local_normal = rotation.T @ normal
            self._record_track_impact(entity,local_point,local_normal,speed,
                                      peak_height-origin_y)
            if speed <= MIN_HULL_DAMAGE_SPEED:
                continue
            # Bullet contact points may lie a little outside the fitted mesh
            # due to penetration. Clamp only to the measured proxy bounds.
            witness_local = local_point
            local_point = np.clip(local_point,low,high)
            kind,fraction = evaluate_fall_impact(speed,tuple(local_point),
                tuple(local_normal),(low,high))
            damage_speed = speed
            if fraction > 0.:
                # A rotating corner does not carry the whole vehicle mass.
                # Use the backend's actual COM/inertia and the UNCLIPPED
                # witness lever. This changes gameplay HP only; belt damage
                # above and all physical velocities retain the raw closing.
                if mass_ratios is None:
                    mass_ratios = tuple(dynamic.mass/value for value in dynamic.inertia_diagonal)
                rx,ry,rz = (float(witness_local[i])-dynamic.center_of_mass[i] for i in range(3))
                nx,ny,nz = (float(value) for value in local_normal)
                kx,ky,kz = ry*nz-rz*ny,rz*nx-rx*nz,rx*ny-ry*nx
                effective_mass_fraction = 1./(1.+kx*kx*mass_ratios[0]
                    +ky*ky*mass_ratios[1]+kz*kz*mass_ratios[2])
                damage_speed = impact_damage_speed(speed,center_closing,effective_mass_fraction)
                kind,fraction = evaluate_fall_impact(damage_speed,tuple(local_point),
                    tuple(local_normal),(low,high))
            if best is None or fraction > best['fraction']:
                best = dict(entity=entity,kind=kind,fraction=fraction,
                            speed=speed,damage_speed=damage_speed,
                            point=tuple(float(value) for value in point),
                            normal=tuple(float(value) for value in normal))
        if best is None:
            return
        peak = self.dynamic_fall_peak.get(entity,0.)
        if best['fraction'] > peak + 1e-9:
            best['fraction'] -= peak
            self.dynamic_fall_peak[entity] = peak+best['fraction']
            self.fall_impacts.append(best)

    def _ram_body_snapshot(self, entity, pose, velocity, angular):
        props = self.ground_mass_properties[entity]
        basis = matrix(pose.yaw, pose.pitch, pose.roll)
        offset = basis @ props.center_of_mass
        return (np.asarray(pose.position) + offset, basis,
                np.asarray(velocity) + np.cross(angular, offset), angular)

    def _record_air_rams(self, before, contacts, *, bullet_bodies=False, swept=False):
        """Measure damage from hull contact before the flight solver dissipates it."""
        if not self.experimental_ground_impacts:
            return
        if not getattr(self, 'tank_collisions', True):
            return
        dynamic_ids = ({body.body: entity for entity, body in self.dynamic_bodies.items()}
                       if bullet_bodies else {})
        grounded = {}

        def contact_motion(entity, point, normal):
            if entity in before:
                center, basis, linear, angular = before[entity]
                props = self.dynamic_bodies.get(entity) or self.ground_mass_properties[entity]
            else:
                props = self.ground_mass_properties[entity]
                if entity not in grounded:
                    omega = self.ground_commands.get(entity, (None, 0.))[1]
                    grounded[entity] = self._ram_body_snapshot(entity, self.poses[entity],
                                                                 self.motion[entity].velocity,
                                                                 (0., omega, 0.))
                center, basis, linear, angular = grounded[entity]
            arm = np.asarray(point) - center
            angular_arm = np.cross(arm, normal) @ np.asarray(basis).reshape(3, 3)
            inverse_mass = 1. / props.mass + float(np.sum(angular_arm**2 / props.inertia_diagonal))
            normal_speed = float(np.dot(linear, normal) + np.dot(angular, np.cross(arm, normal)))
            return normal_speed, inverse_mass

        for entity, rows in contacts.items():
            for contact in rows:
                body = contact[2]
                other = dynamic_ids.get(body, self.body_entities.get(body))
                if (other is None or other == entity or contact[8] > self.SKIN
                        or (not swept and contact[9] <= 0.)):
                    continue
                pair = (min(entity, other), max(entity, other))
                self._air_tank_contacts.add(pair)
                if pair in self.ground_contact_pairs:
                    continue
                normal = np.asarray(contact[7])
                speed_a, inverse_a = contact_motion(entity, contact[5], normal)
                speed_b, inverse_b = contact_motion(other, contact[6], normal)
                closing = speed_a - speed_b
                if not math.isfinite(closing) or closing > -self.RAM_MIN_CLOSING_SPEED:
                    continue
                energy = .5 * closing**2 / (inverse_a + inverse_b)
                previous = self.air_ram_impacts.get(pair)
                if previous is not None and previous['ram_energy'] >= energy:
                    continue
                forward = entity == pair[0]
                share = (inverse_a if forward else inverse_b) / (inverse_a + inverse_b)
                self.air_ram_impacts[pair] = dict(
                    entity_a=pair[0], entity_b=pair[1], airborne=True, ram=True,
                    closing_speed=closing, separation=contact[8],
                    point_a=tuple(contact[5 if forward else 6]),
                    point_b=tuple(contact[6 if forward else 5]),
                    ram_energy=energy, ram_energy_a=energy*share, ram_energy_b=energy*(1.-share))

    def _begin_fall(self, entity, pose):
        self._fall_episodes[entity] = self._fall_episodes.get(entity,0)+1
        self._fall_peaks[entity] = float(pose.position[1])
        self._track_impact_peaks.pop(entity,None)
        self._lean_states.pop(entity,None)
        self._drive_blocked.pop(entity,None)

    def _record_track_impact(self, entity, point, normal, speed, height):
        """Record a contact with a lower track surface, with one peak per side."""
        if normal[1] < .25 or speed <= 0.:
            return
        candidates = []
        for name,low,high in self._component_bounds(entity):
            if not name.startswith('chassis_track_'):
                continue
            # Compound Bullet shapes do not report the child index. Match
            # the contact to the actual belt footprint in the hull frame.
            if (low[0]-.12 <= point[0] <= high[0]+.12
                    and low[2]-.12 <= point[2] <= high[2]+.12
                    and point[1] <= low[1]+max(.2,(high[1]-low[1])*.55)):
                candidates.append((abs(float(point[0])-(low[0]+high[0])*.5),name))
        if not candidates:
            return
        name = min(candidates)[1]
        peaks = self._track_impact_peaks.setdefault(entity,{})
        old_speed,old_height = peaks.get(name,(0.,0.))
        if speed <= old_speed+1e-6 and height <= old_height+1e-6:
            return
        peaks[name] = max(old_speed,speed),max(old_height,height)
        self.track_impacts.append(dict(entity=entity,track=name,speed=float(speed),
            height=float(height),episode=self._fall_episodes.get(entity,0)))

    def _swept_track_landing(self, entity, pose, velocity):
        """Contact-side data for short ballistic hops that never need Bullet."""
        rotation = matrix(pose.yaw,pose.pitch,pose.roll)
        normal = rotation[:,1]
        speed = max(0.,-float(np.dot(velocity,normal)))
        height = max(0.,self._fall_peaks.get(entity,pose.position[1])-pose.position[1])
        for name,low,high in self._component_bounds(entity):
            if not name.startswith('chassis_track_'):
                continue
            local = np.array(((low[0]+high[0])*.5,low[1],(low[2]+high[2])*.5))
            point = rotation @ local+pose.position
            ground = self.ground_height(float(point[0]),float(point[2]),pose.position[1])
            if point[1]-ground <= self.SUSPENSION_TRAVEL+.08:
                self._record_track_impact(entity,local,(0.,1.,0.),speed,height)

    def _dynamic_contact_kind(self, body_id):
        if body_id in self.breakable_bodies:
            return 'breakable'
        if body_id in self.terrain_bodies:
            return 'terrain'
        if body_id in self.map_bodies:
            return 'map'
        if body_id in self.bodies.values():
            return 'vehicle'
        return 'other'
