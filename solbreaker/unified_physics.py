"""Unified 6DOF Rust physics owner (`rapier3d-f64`) with zero regime transitions."""
from __future__ import annotations

import ctypes as C
import json
import math
import struct
import threading

import numpy as np

from . import airframe
from .fall_damage import MIN_HULL_DAMAGE_SPEED, evaluate_fall_impact, impact_damage_speed
from .native_physics import height_grid, library_path
from .orientation import matrix
from .physics_proxy import swept_turret
from .sim_native import NativePose

CMD_HAS_DRIVE = 1 << 0
CMD_INSTANT_BRAKE = 1 << 1
CMD_PILOTED_FLIGHT = 1 << 2
CMD_STATELESS = 1 << 3

OUT_MOVED = 1 << 0
OUT_GROUNDED = 1 << 1
OUT_BLOCKED = 1 << 2
OUT_REBASED = 1 << 3


class UnifiedMeshInput(C.Structure):
    _fields_ = [
        ('body_id', C.c_int32),
        ('kind', C.c_uint32),
        ('vertex_count', C.c_uint32),
        ('triangle_count', C.c_uint32),
        ('vertices', C.POINTER(C.c_double)),
        ('triangles', C.POINTER(C.c_uint32)),
    ]


class UnifiedStepCommand(C.Structure):
    _fields_ = [
        ('entity', C.c_uint32),
        ('flags', C.c_uint32),
        ('vx_cmd', C.c_double),
        ('vz_cmd', C.c_double),
        ('yaw_rate_cmd', C.c_double),
        ('track_yaw_rate', C.c_double),
        ('max_long_accel', C.c_double),
        ('grip_accel', C.c_double),
        ('effort', C.c_double * 3),
        ('turret_yaw', C.c_double),
    ]


class UnifiedStepResult(C.Structure):
    _fields_ = [
        ('entity', C.c_uint32),
        ('flags', C.c_uint32),
        ('contact_kind', C.c_int32),
        ('event_flags', C.c_uint32),
        ('pose', NativePose),
        ('road', NativePose),
        ('velocity', C.c_double * 3),
        ('angular_velocity', C.c_double * 3),
        ('rotation_row0', C.c_double * 3),
        ('rotation_row1', C.c_double * 3),
        ('rotation_row2', C.c_double * 3),
        ('auto_recovery_remaining', C.c_double),
    ]


class UnifiedRayInput(C.Structure):
    _fields_ = [
        ('start', C.c_double * 3),
        ('end', C.c_double * 3),
    ]


class UnifiedSightQuery(C.Structure):
    _fields_ = [
        ('start', C.c_double * 3),
        ('ends', C.c_double * 3 * 10),
        ('count', C.c_uint64),
    ]


_SIGHT_QUERY = struct.Struct('@33dQ')
assert _SIGHT_QUERY.size == C.sizeof(UnifiedSightQuery)


class UnifiedRayOutput(C.Structure):
    _fields_ = [
        ('body', C.c_int32),
        ('link', C.c_int32),
        ('fraction', C.c_double),
        ('point', C.c_double * 3),
        ('normal', C.c_double * 3),
    ]


# Read the same native records in bulk. Visibility batches can contain
# hundreds of hits. Repeated ctypes field access allocates temporary arrays
# for each component of the impact point and normal.
_RAY_START_END = struct.Struct('@6d')
_RAY_HIT = struct.Struct('@iid6d')
assert _RAY_START_END.size == C.sizeof(UnifiedRayInput)
assert _RAY_HIT.size == C.sizeof(UnifiedRayOutput)


_UNIFIED_LIB = None
_UNIFIED_LIB_LOCK = threading.Lock()


def load_unified_library():
    global _UNIFIED_LIB
    if _UNIFIED_LIB is not None:
        return _UNIFIED_LIB
    with _UNIFIED_LIB_LOCK:
        if _UNIFIED_LIB is not None:
            return _UNIFIED_LIB
        path = library_path()
        lib = C.CDLL(str(path))
        lib.solbreaker_unified_abi_sizes.argtypes = []
        lib.solbreaker_unified_abi_sizes.restype = C.c_uint64
        expected = (C.sizeof(UnifiedStepCommand) << 32) | C.sizeof(UnifiedStepResult)
        if lib.solbreaker_unified_abi_sizes() != expected:
            raise RuntimeError(f'Incompatible unified physics ABI in {path}')
        lib.solbreaker_unified_create.argtypes = [
            C.c_char_p,
            C.POINTER(C.c_uint16),
            C.c_size_t,
            C.POINTER(UnifiedMeshInput),
            C.c_size_t,
        ]
        lib.solbreaker_unified_create.restype = C.c_void_p
        lib.solbreaker_unified_close.argtypes = [C.c_void_p]
        lib.solbreaker_unified_close.restype = None
        lib.solbreaker_unified_error.argtypes = [C.c_void_p, C.c_void_p, C.c_size_t]
        lib.solbreaker_unified_error.restype = C.c_size_t
        lib.solbreaker_unified_command.argtypes = [C.c_void_p, C.c_char_p, C.c_void_p, C.c_size_t]
        lib.solbreaker_unified_command.restype = C.c_int32
        lib.solbreaker_unified_step.argtypes = [
            C.c_void_p,
            C.c_double,
            C.POINTER(UnifiedStepCommand),
            C.c_uint32,
            C.POINTER(UnifiedStepResult),
            C.c_uint32,
        ]
        lib.solbreaker_unified_step.restype = C.c_int32
        lib.solbreaker_unified_cast_rays.argtypes = [
            C.c_void_p,
            C.POINTER(UnifiedRayInput),
            C.POINTER(UnifiedRayOutput),
            C.c_uint32,
        ]
        lib.solbreaker_unified_cast_rays.restype = C.c_int32
        if hasattr(lib, 'solbreaker_unified_visibility'):
            lib.solbreaker_unified_visibility.argtypes = [
                C.c_void_p, C.POINTER(UnifiedRayInput), C.POINTER(C.c_uint8), C.c_uint32,
            ]
            lib.solbreaker_unified_visibility.restype = C.c_int32
        if hasattr(lib, 'solbreaker_unified_first_visible'):
            lib.solbreaker_unified_first_visible.argtypes = [
                C.c_void_p, C.POINTER(UnifiedSightQuery), C.POINTER(C.c_uint8), C.c_uint32,
            ]
            lib.solbreaker_unified_first_visible.restype = C.c_int32
        _UNIFIED_LIB = lib
        return lib


def build_vehicle_descriptor(world, entity: int, body_id: int, pose, *, damage=0) -> dict:
    assets = world.assets_for(entity)
    layout = world._support_layout(entity)
    mass_props = world._dynamic_mass_properties(entity, 0.0)
    world.ground_mass_properties[entity] = mass_props

    turret_pivot = np.zeros(3, dtype=float)
    if assets.turret_node is not None:
        aiming = getattr(assets.definition, 'aiming', None)
        if aiming is not None and getattr(aiming, 'turret_position', None) is not None:
            turret_pivot = np.asarray(aiming.turret_position, dtype=float)

    colliders = []
    lows, highs = [], []
    proxies = getattr(assets, 'contact_proxies', None)
    boxes = (airframe.hull_boxes(assets.tank_shapes, damage)
             if proxies and getattr(assets.definition, 'name', '') == airframe.A10 else ())
    if proxies:
        for part in proxies:
            if boxes and part.name == 'hull':
                for low, high in boxes:
                    lows.append(low)
                    highs.append(high)
                    colliders.append({
                        'kind': 'box', 'center': ((low + high) * .5).tolist(),
                        'half_extents': ((high - low) * .5).tolist(), 'track': False,
                    })
                continue
            is_track = part.name.startswith('chassis_track_')
            if part.name == assets.turret_node:
                swept = swept_turret(part)
                center = tuple(float(a + b) for a, b in zip(turret_pivot, swept.center))
                half = tuple(float(v) for v in swept.half_extents)
                lows.append(np.subtract(center, half))
                highs.append(np.add(center, half))
                colliders.append({
                    'kind': 'cylinder_y',
                    'center': list(center),
                    'radius': float(swept.radius),
                    'half_height': float(swept.length * 0.5),
                    'track': False,
                })
            elif part.kind == 'box':
                lows.append(np.subtract(part.center, part.half_extents))
                highs.append(np.add(part.center, part.half_extents))
                colliders.append({
                    'kind': 'box',
                    'center': [float(v) for v in part.center],
                    'half_extents': [float(v) for v in part.half_extents],
                    'track': is_track,
                })
            else:
                verts = np.asarray(part.vertices, dtype=float)
                lows.append(verts.min(axis=0))
                highs.append(verts.max(axis=0))
                colliders.append({
                    'kind': 'convex',
                    'vertices': verts.tolist(),
                    'track': is_track,
                })
    else:
        shapes = getattr(assets, '_convex_shapes', None) or assets.tank_shapes
        for name, raw_verts in shapes:
            is_track = name.startswith('chassis_track_')
            verts = np.array(raw_verts, dtype=float, copy=True)
            if name == assets.turret_node:
                verts[:, (0, 2)] *= 1.0 / math.cos(math.pi / 16.0)
                verts = np.concatenate(
                    [verts @ matrix(yaw).T + turret_pivot for yaw in np.linspace(0.0, math.tau, 16, endpoint=False)],
                    axis=0,
                )
            lows.append(verts.min(axis=0))
            highs.append(verts.max(axis=0))
            colliders.append({
                'kind': 'convex',
                'vertices': verts.tolist(),
                'track': is_track,
            })

    dyn_low = tuple(float(v) for v in np.min(lows, axis=0))
    dyn_high = tuple(float(v) for v in np.max(highs, axis=0))
    world.dynamic_bounds[entity] = (dyn_low, dyn_high)

    chassis_boxes = [
        (verts.min(axis=0).tolist(), verts.max(axis=0).tolist())
        for name, verts in assets.tank_shapes
        if name != assets.turret_node and not (boxes and name == 'hull')
    ]
    chassis_boxes.extend((low.tolist(), high.tolist()) for low, high in boxes)

    return {
        'id': int(entity),
        'body': int(body_id),
        'pose': [*pose.position, pose.yaw, pose.pitch, pose.roll],
        'grounded': True,
        'mass': float(mass_props.mass),
        'com': list(mass_props.center_of_mass),
        'inertia': list(mass_props.inertia_diagonal),
        'slope': float(assets.max_slope),
        'clearance': float(world._hull_clearance(entity)),
        'a': layout.a.tolist(),
        'b': layout.b.tolist(),
        'p': layout.p.tolist(),
        'weights': layout.weight.tolist(),
        'chassis_boxes': chassis_boxes,
        'dynamic_bounds': [list(dyn_low), list(dyn_high)],
        'jet': getattr(assets.definition, 'flight_kind', '') == 'jet',
        'colliders': colliders,
    }


class UnifiedPhysics:
    """Pure-Rust Rapier3D 6DOF world owner for CollisionWorld."""

    def __init__(self, world, vehicles: dict):
        self.lib = load_unified_library()
        self._lock = threading.RLock()
        self._cmd_buf = C.create_string_buffer(2 * 1024 * 1024)
        self.handle = None
        self.steps = 0
        self._limits = {}
        self._synced_kinematics = {}
        self.angular_velocities = {}
        self.rotation_matrices = {}
        self.auto_recovery = {}

        grid = height_grid(world.terrain)
        mesh_keepalive = []
        mesh_inputs = []
        breakables_meta = []

        # Body 0: Terrain heightfield
        world.terrain_bodies = {0}
        world.map_bodies = set()
        world.breakable_bodies = {}
        world.object_bodies = {}

        next_static_id = 1
        map_verts = np.asarray(world.assets.vertices, dtype=np.float64)
        map_tris = np.asarray(world.assets.triangles, dtype=np.int32)
        if len(map_verts) >= 3 and len(map_tris) > 0:
            v_arr = np.ascontiguousarray(map_verts, dtype=np.float64)
            t_arr = np.ascontiguousarray(map_tris, dtype=np.uint32)
            mesh_keepalive.append((v_arr, t_arr))
            mesh_inputs.append(
                UnifiedMeshInput(
                    next_static_id,
                    0,
                    len(v_arr),
                    len(t_arr),
                    v_arr.ctypes.data_as(C.POINTER(C.c_double)),
                    t_arr.ctypes.data_as(C.POINTER(C.c_uint32)),
                )
            )
            world.map_bodies.add(next_static_id)
            next_static_id += 1

        for key, obj in world.assets.destructibles.items():
            ov = np.ascontiguousarray(obj.vertices, dtype=np.float64)
            ot = np.ascontiguousarray(obj.triangles, dtype=np.uint32)
            if len(ov) < 3 or len(ot) == 0:
                world.object_bodies[key] = set()
                continue
            bid = next_static_id
            next_static_id += 1
            mesh_keepalive.append((ov, ot))
            mesh_inputs.append(
                UnifiedMeshInput(
                    bid,
                    1,
                    len(ov),
                    len(ot),
                    ov.ctypes.data_as(C.POINTER(C.c_double)),
                    ot.ctypes.data_as(C.POINTER(C.c_uint32)),
                )
            )
            world.object_bodies[key] = {bid}
            world.breakable_bodies[bid] = key
            world.map_bodies.add(bid)
            breakables_meta.append({'body': bid, 'key': key})

        entities_cfg = []
        for idx, (entity, init_pose) in enumerate(vehicles.items()):
            body_id = 1000 + idx
            world.bodies[entity] = body_id
            world.body_entities[body_id] = entity
            world.turret_links[entity] = 0 if world.assets_for(entity).turret_node else None
            world.track_links[entity] = frozenset(
                i
                for i, (name, _) in enumerate(
                    (pair for pair in world.assets_for(entity).tank_shapes if pair[0] != 'hull')
                )
                if name.startswith('chassis_track_')
            )
            world.gun_angles[entity] = (0.0, 0.0)
            entities_cfg.append(build_vehicle_descriptor(world, entity, body_id, init_pose))

        terrain = world.terrain
        cfg = {
            'gravity': float(world.GRAVITY),
            'pitch_acceleration': float(world.pitch_acceleration),
            'skin': float(world.SKIN),
            'step': float(world.STEP),
            'support_reach': float(world.SUPPORT_REACH),
            'suspension_travel': float(world.SUSPENSION_TRAVEL),
            'suspension_omega': 13.0,
            'angular_omega': float(world.SUSPENSION_ANGULAR_OMEGA),
            'bounds': list(world.assets.bounds),
            'tank_collisions': bool(world.tank_collisions),
            'terrain': {
                'body': 0,
                'size': int(terrain.size),
                'origin': [float(terrain.MIN), float(terrain.MIN_Z)],
                'dimensions': [float(terrain.WIDTH), float(terrain.DEPTH)],
                'vertical': [float(terrain.HEIGHT_MIN), float(terrain.HEIGHT)],
            },
            'breakables': breakables_meta,
            'entities': entities_cfg,
        }
        if world.collision_zone is not None:
            cfg['zone'] = list(tuple(world.collision_zone))

        mesh_array = (UnifiedMeshInput * len(mesh_inputs))(*mesh_inputs) if mesh_inputs else None
        payload = json.dumps(cfg, allow_nan=False).encode('utf-8')
        handle = self.lib.solbreaker_unified_create(
            payload,
            grid.ctypes.data_as(C.POINTER(C.c_uint16)),
            grid.size,
            mesh_array,
            len(mesh_inputs),
        )
        if not handle:
            raise RuntimeError(f'Failed to create unified physics world: {self.error()}')
        self.handle = handle
        self._next_body_id = 1000 + len(vehicles)

        # Snap initial poses onto exact ground surface
        from .collision import GroundMotion, Motion, Pose

        for entity, init_pose in vehicles.items():
            gp = self.ground_pose(entity, init_pose.position[0], init_pose.position[2], init_pose.yaw)
            self.relocate(entity, gp, velocity=(0.0, 0.0, 0.0), angular=(0.0, 0.0, 0.0), grounded=True)
            world.poses[entity] = gp
            world._road_poses[entity] = gp
            world.motion[entity] = Motion((0.0, 0.0, 0.0), True)
            world.ground_motion[entity] = GroundMotion()
            world._synced[entity] = (gp, world.motion[entity])
            self._synced_kinematics[entity] = (gp, (0.0, 0.0, 0.0), True)
            self.angular_velocities[entity] = (0.0, 0.0, 0.0)
            self.rotation_matrices[entity] = matrix(gp.yaw, gp.pitch, gp.roll)
            self.auto_recovery[entity] = None

    def error(self) -> str:
        buf = C.create_string_buffer(4096)
        self.lib.solbreaker_unified_error(self.handle, buf, len(buf))
        return buf.value.decode('utf-8', errors='replace')

    def command(self, **req):
        with self._lock:
            if not self.handle:
                raise RuntimeError('Unified physics world is closed')
            raw = json.dumps(req, allow_nan=False).encode('utf-8')
            size = self.lib.solbreaker_unified_command(self.handle, raw, self._cmd_buf, len(self._cmd_buf))
            if size < 0:
                raise RuntimeError(f'Unified physics command {req.get("operation")} failed ({size}): {self.error()}')
            return json.loads(C.string_at(self._cmd_buf, size))

    def close(self):
        with self._lock:
            if self.handle:
                self.lib.solbreaker_unified_close(self.handle)
                self.handle = None

    def ground_pose(self, entity: int, x: float, z: float, yaw: float, ref_y: float | None = None, *, check_clear: bool = False):
        from .collision import Pose

        req = {'operation': 'ground_pose', 'entity': int(entity), 'x': float(x), 'z': float(z), 'yaw': float(yaw), 'check_clear': bool(check_clear)}
        if ref_y is not None and math.isfinite(ref_y):
            req['ref_y'] = float(ref_y)
        res = self.command(**req)
        vals = res['pose']
        pose = Pose((vals[0], vals[1], vals[2]), vals[3], vals[4], vals[5])
        return (pose, bool(res['clear'])) if check_clear else pose

    def pose_contacts(self, entity: int, pose) -> list[int]:
        res = self.command(
            operation='pose_clear',
            entity=int(entity),
            pose=[*pose.position, pose.yaw, pose.pitch, pose.roll],
        )
        return [int(bid) for bid in res]

    def pose_clear(self, entity: int, pose) -> bool:
        return not self.pose_contacts(entity, pose)

    def set_frozen(self, entity: int, frozen: bool):
        self.command(operation='set_frozen', entity=int(entity), frozen=bool(frozen))

    def relocate(self, entity: int, pose, *, velocity=(0.0, 0.0, 0.0), angular=(0.0, 0.0, 0.0), grounded: bool = True):
        self.command(
            operation='relocate',
            entity=int(entity),
            pose=[*pose.position, pose.yaw, pose.pitch, pose.roll],
            velocity=[float(v) for v in velocity],
            angular=[float(v) for v in angular],
            grounded=bool(grounded),
        )
        self.angular_velocities[entity] = tuple(float(v) for v in angular)
        self.rotation_matrices[entity] = matrix(pose.yaw, pose.pitch, pose.roll)
        self.auto_recovery[entity] = None
        self._synced_kinematics[entity] = (pose, tuple(float(v) for v in velocity), bool(grounded))

    def set_velocity(self, entity: int, velocity, angular=(0.0, 0.0, 0.0), *, grounded: bool = False, sandbox_landing: bool | None = None, linear_damping: float | None = None):
        req = {
            'operation': 'set_velocity',
            'entity': int(entity),
            'velocity': [float(v) for v in velocity],
            'angular': [float(v) for v in angular],
            'grounded': bool(grounded),
        }
        if sandbox_landing is not None:
            req['sandbox_landing'] = bool(sandbox_landing)
        if linear_damping is not None:
            req['linear_damping'] = float(linear_damping)
        self.command(**req)
        self.angular_velocities[entity] = tuple(float(v) for v in angular)
        prev = self._synced_kinematics.get(entity)
        if prev is not None:
            self._synced_kinematics[entity] = (prev[0], tuple(float(v) for v in velocity), bool(grounded))
        return True

    def set_presence(self, entity: int, present: bool):
        self.command(operation='set_presence', entity=int(entity), present=bool(present))

    def replace_vehicle(self, world, entity: int, pose):
        body_id = world.bodies.get(entity)
        if body_id is None:
            body_id = self._next_body_id
            self._next_body_id += 1
            world.bodies[entity] = body_id
            world.body_entities[body_id] = entity
        desc = build_vehicle_descriptor(world, entity, body_id, pose)
        self.command(operation='replace_vehicle', vehicle=desc)
        self._limits.pop(entity, None)

    def reshape_jet(self, world, entity, damage):
        desc = build_vehicle_descriptor(world, entity, world.bodies[entity], world.poses[entity], damage=damage)
        self.command(operation='reshape_jet', vehicle=desc)

    def destroy_prop(self, key):
        self.command(operation='destroy', key=key)

    def restore_prop(self, key):
        self.command(operation='restore_prop', key=key)

    def first_visible(self, starts, centers, groups):
        """Return the number of occluded points before the first clear one."""
        scan = getattr(self.lib, 'solbreaker_unified_first_visible', None)
        if scan is None or any(len(group) > 9 for group in groups):
            return None
        count = len(starts)
        inputs = (UnifiedSightQuery * count)()
        indices = (C.c_uint8 * count)()
        # Multiple observers use the same end points but have different eyes.
        packed = {}
        for i, (start, center, group) in enumerate(zip(starts, centers, groups, strict=True)):
            key = id(group)
            if key not in packed:
                xyz = tuple(v for point in group for v in point)
                packed[key] = xyz + (0.,) * (27 - len(xyz))
            _SIGHT_QUERY.pack_into(inputs, i * _SIGHT_QUERY.size,
                                   *start, *center, *packed[key], 1 + len(group))
        with self._lock:
            if not self.handle:
                raise RuntimeError('Unified physics world is closed')
            status = scan(self.handle, inputs, indices, count)
            if status != 0:
                raise RuntimeError(f'Unified sight query failed ({status}): {self.error()}')
        return bytes(indices)

    def cast_rays(self, starts, ends, *, visibility_only=False):
        count = len(starts)
        if count == 0:
            return []
        in_arr = (UnifiedRayInput * count)()
        visibility = getattr(self.lib, 'solbreaker_unified_visibility', None) if visibility_only else None
        result_type = C.c_uint8 if visibility is not None else UnifiedRayOutput
        out_arr = (result_type * count)()
        for i, (s, e) in enumerate(zip(starts, ends)):
            _RAY_START_END.pack_into(in_arr, i * _RAY_START_END.size, s[0], s[1], s[2], e[0], e[1], e[2])
        with self._lock:
            if not self.handle:
                raise RuntimeError('Unified physics world is closed')
            cast = visibility if visibility is not None else self.lib.solbreaker_unified_cast_rays
            status = cast(self.handle, in_arr, out_arr, count)
            if status != 0:
                raise RuntimeError(f'Unified raycast failed ({status}): {self.error()}')
        if visibility is not None:
            return bytes(out_arr)
        if visibility_only:  # Older native library, identical visibility threshold.
            return bytes(h[0] < 0 or h[2] >= .999 for h in _RAY_HIT.iter_unpack(out_arr))
        return [(hit[0], hit[1], hit[2], hit[3:6], hit[6:])
                for hit in _RAY_HIT.iter_unpack(out_arr)]

    def _sync_limits(self, world):
        for entity in world.poses:
            policy = {}
            if entity in world.airspace_entities:
                policy['bounds'] = list(world.airspace_bounds())
            elif entity in world.open_map_borders:
                policy['bounds'] = list(world.sandbox_terrain_bounds())
            circle = world.movement_circle
            if circle and circle[0] == entity:
                policy['circle'] = [float(v) for v in circle[1:]]
            if policy != self._limits.get(entity, {}):
                self.command(operation='movement_limits', entity=int(entity), **policy)
                if policy:
                    self._limits[entity] = policy
                else:
                    self._limits.pop(entity, None)

    def step_world(self, world, requests: dict, dt: float, *, piloted=()):
        """Advance all tanks simultaneously for one fixed step `dt`."""
        from .collision import GroundMotion, Pose

        self._sync_limits(world)
        piloted_set = set(piloted)

        # Ensure externally modified poses or velocities (`world.poses[e]` / `world.motion[e].velocity`) sync to Rust
        for entity in world.poses:
            state = world._motion_state(entity)
            cur_pose = world.poses[entity]
            cur_vel = tuple(float(v) for v in state.velocity)
            cur_grounded = bool(state.grounded)
            last = self._synced_kinematics.get(entity)
            if last is None or last[0] != cur_pose:
                self.relocate(
                    entity,
                    cur_pose,
                    velocity=cur_vel,
                    angular=self.angular_velocities.get(entity, (0.0, 0.0, 0.0)),
                    grounded=cur_grounded,
                )
            elif last[1] != cur_vel or last[2] != cur_grounded:
                self.set_velocity(
                    entity,
                    cur_vel,
                    self.angular_velocities.get(entity, (0.0, 0.0, 0.0)),
                    grounded=cur_grounded,
                )

        cmd_list = []
        track_yaw_rates = {}
        all_active = set(requests.keys()) | piloted_set
        for entity in sorted(all_active):
            if entity in world.suspended_entities:
                continue
            flags = 0
            vx_cmd = vz_cmd = yaw_rate_cmd = track_yaw_rate = 0.0
            if entity in piloted_set:
                flags |= CMD_PILOTED_FLIGHT
            if entity in requests:
                distance, yaw_delta, disp, pvel, tr_rate = requests[entity]
                flags |= CMD_HAS_DRIVE
                yaw_rate_cmd = float(yaw_delta / dt)
                track_yaw_rate = float(yaw_rate_cmd if tr_rate is None else tr_rate)
                track_yaw_rates[entity] = track_yaw_rate
                if pvel is not None:
                    vx_cmd, vz_cmd = float(pvel[0]), float(pvel[1])
                elif disp is not None:
                    vx_cmd, vz_cmd = float(disp[0] / dt), float(disp[1] / dt)
                else:
                    end_yaw = world.poses[entity].yaw + yaw_delta
                    spd = distance / dt
                    vx_cmd = math.sin(end_yaw) * spd
                    vz_cmd = math.cos(end_yaw) * spd
            effort = world._drive_efforts.get(entity, (0.0, 0.0, 0.0))
            cmd = UnifiedStepCommand()
            cmd.entity = int(entity)
            cmd.flags = flags
            cmd.vx_cmd = vx_cmd
            cmd.vz_cmd = vz_cmd
            cmd.yaw_rate_cmd = yaw_rate_cmd
            cmd.track_yaw_rate = track_yaw_rate
            cmd.max_long_accel = max(12.0, abs(effort[0]) + 3.0)
            cmd.grip_accel = float(world.GROUND_LATERAL_GRIP)
            cmd.effort[:] = (float(effort[0]), float(effort[1]), float(effort[2]))
            cmd.turret_yaw = float(world.gun_angles.get(entity, (0.0, 0.0))[0])
            cmd_list.append(cmd)

        cap = max(1, len(world.poses))
        cmd_arr = (UnifiedStepCommand * len(cmd_list))(*cmd_list) if cmd_list else None
        out_arr = (UnifiedStepResult * cap)()

        with self._lock:
            if not self.handle:
                raise RuntimeError('Unified physics world is closed')
            n_out = self.lib.solbreaker_unified_step(
                self.handle,
                float(dt),
                cmd_arr,
                len(cmd_list),
                out_arr,
                cap,
            )
            if n_out < 0:
                raise RuntimeError(f'Unified physics step failed ({n_out}): {self.error()}')
            self.steps += 1
            events = self.command(operation='drain_events') if (n_out > 0 and out_arr[0].event_flags) else None

        step_outcomes = {}
        for i in range(n_out):
            row = out_arr[i]
            eid = int(row.entity)
            p = row.pose
            r = row.road
            pose = Pose((float(p.x), float(p.y), float(p.z)), float(p.yaw), float(p.pitch), float(p.roll))
            road = Pose((float(r.x), float(r.y), float(r.z)), float(r.yaw), float(r.pitch), float(r.roll))
            vel = (float(row.velocity[0]), float(row.velocity[1]), float(row.velocity[2]))
            ang = (
                float(row.angular_velocity[0]),
                float(row.angular_velocity[1]),
                float(row.angular_velocity[2]),
            )
            grounded = bool(row.flags & OUT_GROUNDED)
            moved = bool(row.flags & OUT_MOVED)
            blocked = bool(row.flags & OUT_BLOCKED)

            state = world.motion[eid]
            was_grounded = state.grounded
            state.velocity = vel
            state.grounded = grounded
            if was_grounded and not grounded:
                world._begin_fall(eid, pose)
            elif not was_grounded and grounded:
                world.dynamic_fall_peak.pop(eid, None)

            world.poses[eid] = pose
            world._road_poses[eid] = road
            world._drive_blocked[eid] = blocked
            world._synced[eid] = (pose, state)
            self._synced_kinematics[eid] = (pose, vel, grounded)
            self.angular_velocities[eid] = ang
            self.rotation_matrices[eid] = np.array(
                (
                    (row.rotation_row0[0], row.rotation_row0[1], row.rotation_row0[2]),
                    (row.rotation_row1[0], row.rotation_row1[1], row.rotation_row1[2]),
                    (row.rotation_row2[0], row.rotation_row2[1], row.rotation_row2[2]),
                ),
                dtype=float,
            )
            self.auto_recovery[eid] = (
                float(row.auto_recovery_remaining) if row.auto_recovery_remaining >= 0.0 else None
            )
            if eid in requests:
                world.last_contact = (None, 'map', 'tank', 'slope_or_border')[row.contact_kind]
            step_outcomes[eid] = (pose, moved)

        if events:
            self._apply_events(world, events, track_yaw_rates=track_yaw_rates)

        return step_outcomes

    def _apply_events(self, world, events: dict, *, track_yaw_rates=None):
        from .collision import GroundMotion, Pose

        for item in events.get('destroyed', ()):
            key = item['key']
            if isinstance(key, list):
                key = tuple(key)
            world.destroy(key, item['direction'], _from_unified=True)

        # Fall & track damage witnesses
        best_hull_fall = {}
        for w in events.get('falls', ()):
            eid = int(w['entity'])
            speed = float(w['speed'])
            drop_h = float(w['drop_height'])
            local_pt = np.asarray(w['local_point'], dtype=float)
            local_n = tuple(float(v) for v in w['local_normal'])
            world._record_track_impact(eid, local_pt, local_n, speed, drop_h)
            if speed <= MIN_HULL_DAMAGE_SPEED:
                continue
            low, high = world.dynamic_bounds[eid]
            clipped_local = tuple(float(v) for v in np.clip(local_pt, low, high))
            kind, fraction = evaluate_fall_impact(speed, clipped_local, local_n, (low, high))
            damage_speed = speed
            if fraction > 0.0:
                props = world.ground_mass_properties[eid]
                rx, ry, rz = (float(local_pt[k] - props.center_of_mass[k]) for k in range(3))
                nx, ny, nz = local_n
                kx, ky, kz = ry * nz - rz * ny, rz * nx - rx * nz, rx * ny - ry * nx
                eff_frac = 1.0 / (
                    1.0
                    + kx * kx * (props.mass / props.inertia_diagonal[0])
                    + ky * ky * (props.mass / props.inertia_diagonal[1])
                    + kz * kz * (props.mass / props.inertia_diagonal[2])
                )
                damage_speed = impact_damage_speed(speed, float(w['center_closing']), eff_frac)
                kind, fraction = evaluate_fall_impact(damage_speed, clipped_local, local_n, (low, high))
            prev = best_hull_fall.get(eid)
            if prev is None or fraction > prev['fraction']:
                best_hull_fall[eid] = {
                    'entity': eid,
                    'kind': kind,
                    'fraction': fraction,
                    'speed': speed,
                    'damage_speed': damage_speed,
                    'point': tuple(float(v) for v in w['world_point']),
                    'local_point': clipped_local,
                    'normal': tuple(float(v) for v in w['world_normal']),
                }

        for eid, best in best_hull_fall.items():
            peak = world.dynamic_fall_peak.get(eid, 0.0)
            if best['fraction'] > peak + 1e-9:
                best['fraction'] -= peak
                world.dynamic_fall_peak[eid] = peak + best['fraction']
                world.fall_impacts.append(best)

        # Tank-on-tank rams & post-impact ground momentum
        ground_impacts = []
        tr_rates = track_yaw_rates or {}
        for r in events.get('rams', ()):
            ea, eb = int(r['entity_a']), int(r['entity_b'])
            va = (float(r['velocity_a'][0]), float(r['velocity_a'][1]))
            vb = (float(r['velocity_b'][0]), float(r['velocity_b'][1]))
            if r.get('ram'):
                va = (va[0] * world.RAM_TRACK_SPEED_RETENTION, va[1] * world.RAM_TRACK_SPEED_RETENTION)
                vb = (vb[0] * world.RAM_TRACK_SPEED_RETENTION, vb[1] * world.RAM_TRACK_SPEED_RETENTION)
                # Keep only the residual yaw impulse beyond the player's own track turn rate
                # so close-quarters turning against another hull never forms a feedback loop.
                wa = max(-2.0, min(2.0, (float(r['yaw_rate_a']) - tr_rates.get(ea, 0.0)) * world.RAM_TRACK_YAW_RETENTION))
                wb = max(-2.0, min(2.0, (float(r['yaw_rate_b']) - tr_rates.get(eb, 0.0)) * world.RAM_TRACK_YAW_RETENTION))
            else:
                wa = 0.0
                wb = 0.0
            for eid, v_xz, w_y in ((ea, va, wa), (eb, vb, wb)):
                if world.motion[eid].grounded:
                    active = math.hypot(*v_xz) > 0.03 or abs(w_y) > 0.01
                    world.ground_motion[eid] = GroundMotion(
                        v_xz if active else (0.0, 0.0),
                        w_y if active else 0.0,
                        active,
                    )
            if r['airborne']:
                if r.get('ram'):
                    pair = (min(ea, eb), max(ea, eb))
                    world.air_ram_impacts[pair] = dict(r, airborne=True)
            else:
                ground_impacts.append(dict(r))

        if ground_impacts:
            world.last_ground_impacts = tuple(ground_impacts)

        for eid, start_p, end_p in events.get('recoveries', ()):
            world.dynamic_recoveries.append((int(eid), tuple(start_p), tuple(end_p)))

        for eid, vals in events.get('orientation_resets', ()):
            world.dynamic_orientation_resets.append(
                (int(eid), Pose((vals[0], vals[1], vals[2]), vals[3], vals[4], vals[5]))
            )
