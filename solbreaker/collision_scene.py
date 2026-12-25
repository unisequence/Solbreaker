"""Static map scene loading, vehicle pose/motion types, and track support layouts."""
from dataclasses import dataclass
from functools import cached_property
import math
from pathlib import Path
import time

import numpy as np

from . import classic_maps
from .dava_scene import Archive, active_nodes, components, geometry, scene, world_vertices
from .dvpl import read
from .map_catalog import load_map_spec
from .map_materials import (MapEnvironment, foliage_material, material_chain,
                            permeable_water_plant, water_material)
from .mesh_files import MeshFiles

_BREAKABLE_TYPES = (3, 4, 5, 8)
_RAY_GROUP = 1  # Bullet's default ray query group.
_TRACKED_GROUP = 2
_DYNAMIC_GROUP = 4
_STATIC_GROUP = 8
_ZONE_TRACKED_GROUP = 16
_ZONE_DYNAMIC_GROUP = 32


# Pinned New Bay blocks split solid facades into untyped render parts. The
# parent assemblies also omit CollisionTypeComponent in the 11.21 resources.
_FORGECITY_BUILDING_ASSEMBLIES = frozenset(
    [f'district_{number}.sc2' for number in range(1, 13)]
    + [f'residetial_ditrict_{number:02d}.sc2' for number in range(2, 8)]
    + ['residetial_ditrict_01_01.sc2', 'residetial_ditrict_01_02.sc2'])


def _soften_himmelsdorf_dock(verts):
    """Widen the ~31 deg edge bevels of Himmelsdorf railway platforms inward.

    The five env_hm_dock.sc2 platforms rise 0.95 m over a 1.57 m bevel (~31.2 deg),
    causing tracked tanks to stall or hop off the rim when crossing the railway yard.
    Shifting only the upper rim vertices inward by 1.45 m lowers the bevel to ~17 deg
    without expanding the outer footprint into neighbouring tracks or carriages.
    """
    if len(verts) < 4:
        return verts
    mn = verts.min(axis=0)
    mx = verts.max(axis=0)
    if (mx[0] - mn[0]) < 12. or (mx[2] - mn[2]) < 12. or not (.5 <= mx[1] - mn[1] <= 1.5):
        return verts
    out = verts.copy()
    top = out[:, 1] > mn[1] + .5
    left_rim = top & (out[:, 0] > mn[0] + .3) & (out[:, 0] < mn[0] + 2.2)
    right_rim = top & (out[:, 0] < mx[0] - .3) & (out[:, 0] > mx[0] - 2.2)
    south_rim = top & (out[:, 2] > mn[2] + .3) & (out[:, 2] < mn[2] + 2.2)
    north_rim = top & (out[:, 2] < mx[2] - .3) & (out[:, 2] > mx[2] - 2.2)
    out[left_rim, 0] += 1.45
    out[right_rim, 0] -= 1.45
    out[south_rim, 2] += 1.45
    out[north_rim, 2] -= 1.45
    return out


def _exterior_faces(vertices, faces, bounds):
    """Keep only triangles wholly beyond a side of the tank playfield."""
    x0, z0, x1, z1 = bounds
    x, z = vertices[faces, 0], vertices[faces, 2]
    outside = ((x.max(axis=1) < x0) | (x.min(axis=1) > x1)
               | (z.max(axis=1) < z0) | (z.min(axis=1) > z1))
    return faces[outside]


def batches(comps, *, classic=False):
    obj = comps.get('RenderComponent', {}).get('rc.renderObj', {})
    values = obj.get('ro.batches', {})
    if classic and 'SwitchComponent' in comps:
        # Legacy breakables store intact and ruined batches on the same node.
        active = comps['SwitchComponent'].get('sc.switchindex', 0)
        values = {k: v for k, v in values.items()
                  if obj.get(f'rb{int(k)}.switchIndex', -1) in (-1, active)}
    lods = [obj.get(f'rb{int(k)}.lodIndex', -1) for k in values]
    lod = min(lods, default=-1)
    seen = set()
    for key, value in values.items():
        if obj.get(f'rb{int(key)}.lodIndex', -1) != lod:
            continue
        pg = value['rb.datasource']
        if pg not in seen:
            seen.add(pg)
            yield value


def turretless(definition, hierarchy):
    """Whether the selected turret legitimately has no collision armor.

    Casemate tank destroyers keep an XML turret for HP, the gun pivot and
    traverse limits, but their superstructure is hull armor: the selected
    turret entity is absent (SU-85, Hetzer) or empty (T110E3). Only that
    layout is accepted, with limited traverse and the gun as the sole
    rotating armor; a missing turret anywhere else is incomplete data.
    """
    turret,gun = definition.turret.geometry,definition.gun.geometry
    nodes = list(active_nodes(hierarchy))
    def meshed(name):
        return any(n['name']==name and next(batches(c),None) is not None for n,c in nodes)
    if meshed(turret):
        return False
    low,high = definition.aiming.yaw_limits
    if turret is None or not -math.pi < low <= high < math.pi:
        raise ValueError(f'Missing turret collision geometry: {turret}')
    if gun is None or not meshed(gun):
        raise ValueError(f'Turretless vehicle lacks gun collision geometry: {gun}')
    for node,_ in nodes:
        if node['name'] != turret:
            continue
        for child,comps in active_nodes(node.get('#hierarchy',[])):
            if child['name'] != gun and next(batches(comps),None) is not None:
                raise ValueError(f'Unassigned geometry under turret: {turret}/{child["name"]}')
    return True


@dataclass(frozen=True)
class Pose:
    position: tuple
    yaw: float
    pitch: float = 0.
    roll: float = 0.


@dataclass
class Motion:
    """Kinematic state of one vehicle; CollisionWorld.poses keeps its position."""
    velocity: tuple = (0.,0.,0.)
    grounded: bool = True
    suspension_velocity: tuple = (0.,0.,0.)
    # Pitch/roll momentum sampled while the suspension can exert a positive
    # support force. Unloaded visual road fitting cannot add takeoff torque.
    support_angular_rates: tuple = (0.,0.)
    protect_jump_landing: bool = False


@dataclass
class GroundMotion:
    """Optional planar and yaw momentum carried between ground steps."""
    velocity: tuple | None = None
    yaw_rate: float = 0.
    active: bool = False


@dataclass
class DynamicBody:
    """Opt-in Bullet body used while a released hull is genuinely airborne.

    The normal tracked solver deliberately remains kinematic.  A dynamic body
    exists only for the experimental cliff/drop path, and is mirrored back to
    the existing collision sensor body so armor, turret and network code keep
    their established entity identity.
    """
    body: int
    mass: float
    center_of_mass: tuple
    inertia_diagonal: tuple
    settled_steps: int = 0
    stationary_time: float = 0.
    stationary_anchor: tuple = None
    contact_friction: float = .8
    restore_air_damping: bool = False
    sandbox_landing: bool = False


@dataclass(frozen=True)
class Destructible:
    key: int
    name: str
    kind: int
    health: int
    vertices: np.ndarray
    triangles: np.ndarray

    @property
    def client_registered(self):
        # Negative keys are local to physics. The client has no entry for
        # them in the map's .lka and cannot play a networked destruction.
        return self.key >= 0


class CollisionScene:
    """Immutable local asset data shared between successive training battles."""
    def __init__(self, game, definition=None, map_spec=None, *, map_cache=None, terrain=None):
        from .vehicle_data import load_vehicle
        game = Path(game)
        definition = definition or load_vehicle(game)
        self._init_map(map_spec or load_map_spec(game, 'rudniki'), MeshFiles())
        try:
            self.cache_metrics = (map_cache.load(self, terrain) if map_cache is not None else {})
            if self.mesh_files.prepared is None:
                started = time.monotonic()
                self._load_map()
                self.cache_metrics['geometry_ms'] = (self.cache_metrics.get('geometry_ms', 0.)
                                                    + (time.monotonic()-started)*1000)
            self._configure_vehicle(game, definition)
        except BaseException:
            self.close()
            raise

    def _init_map(self, spec, mesh_files):
        self.map_spec = spec
        self.mesh_files = mesh_files
        self.terrain_meshes = {}
        self.water_triangles = []
        self.foliage_bounds = []
        self._owns_mesh_files = True

    @classmethod
    def map_only(cls, spec, mesh_files):
        result = cls.__new__(cls)
        result._init_map(spec, mesh_files)
        result._load_map()
        return result

    @cached_property
    def environment(self):
        return MapEnvironment(self.water_triangles, self.foliage_bounds)

    def _load_map(self):
        data = scene(self.map_spec.scene_path)
        classic = self.map_spec.key in classic_maps.MAPS
        nodes = list(active_nodes(data['#hierarchy'], self.map_spec.state_tag, classic=classic))
        if self.map_spec.key == 'solbreaker_proving_ground':
            from .dava_proving_scene import AIM_TERRAIN_PREFIX
            client_terrain_meshes = {batch['rb.datasource'] for node, comps in nodes
                             if node['name'].startswith(AIM_TERRAIN_PREFIX)
                             for batch in batches(comps)}
            meshes = geometry(self.map_spec.geometry_path, exclude=client_terrain_meshes)
            nodes = [(node, comps) for node, comps in nodes if not node['name'].startswith(AIM_TERRAIN_PREFIX)]
        else:
            meshes = geometry(self.map_spec.geometry_path)
        materials = {int.from_bytes(n['#id'], 'little'): n
                     for n in data['#dataNodes'] if n.get('##name') == 'NMaterial'}
        traits = {}
        for ident in materials:
            chain = tuple(material_chain(materials, ident))
            traits[ident] = (water_material(chain), foliage_material(chain),
                             any('trunk' in m.get('materialName', '').lower() for m in chain))
        ids = Archive(read(self.map_spec.lka_path)).load()
        # State 0 meshes inherit their parent's .lka ID. Alternative ruined
        # states are excluded by active_nodes, as in the original collision map.
        owners, collision_types = {}, {}
        def assign(nodes, owner=None, local_owner=None, inherited_collision=None):
            for node in nodes:
                key = ids.get(str(node['id']), owner)
                comps = components(node)
                local_key = -node['id']-1 if 'StateSwitcherComponent' in comps else local_owner
                owners[node['id']] = key if key is not None else local_key
                own_collision = comps.get('CollisionTypeComponent')
                if classic and own_collision is None:
                    props = comps.get('CustomPropertiesComponent', {}).get('cpc.properties.archive', {})
                    if 'CollisionType' in props:
                        own_collision = props
                if (own_collision is None and self.map_spec.key == 'forgecity'
                        and node['name'] in _FORGECITY_BUILDING_ASSEMBLIES
                        and not any(batches(comps, classic=classic))):
                    own_collision = {'CollisionType': 6}
                effective = own_collision if own_collision is not None else inherited_collision
                if effective is not None:
                    collision_types[node['id']] = effective
                child_collision = inherited_collision
                if own_collision is not None:
                    # Static assemblies own their render descendants. Explicit
                    # child types, including 0, terminate that inherited scope.
                    child_collision = (own_collision if
                        own_collision.get('CollisionType') in (6, 7) and not any(batches(comps, classic=classic))
                        else None)
                assign(node.get('#hierarchy',[]), key, local_key, child_collision)
        assign(data['#hierarchy'])
        vertices, triangles, offset = [], [], 0
        parts = {}
        self.destructibles = {}
        self.object_names = []
        self.bounds = self.map_spec.bounds
        for node, comps in nodes:
            kind = collision_types.get(node['id'], {}).get('CollisionType', 0)
            key = owners[node['id']] if kind in _BREAKABLE_TYPES else None
            if kind in _BREAKABLE_TYPES and key is None:
                key = -node['id']-1
            if key is not None and key >= 0 and key & 65535 > 255:
                raise ValueError('Destructible ID exceeds native 8-bit index')
            added = False
            canopy = []
            for batch in batches(comps, classic=classic):
                material_id = batch['rb.nmatname']
                water, foliage, trunk = traits.get(material_id, (False, False, False))
                cane = permeable_water_plant(node, kind, material_id, materials)
                solid = kind in (3, 4, 5, 6, 7, 8) and not cane and (kind != 8 or trunk)
                # Flying past the last heightmap sample exposes a second
                # terrain mesh. Include its real surface in both scene
                # queries and contacts, without making sky, smoke or trees
                # solid. The tank arena and its navigation remain unchanged.
                exterior = (not solid and key is None and (
                    node['name'].startswith('plant_surroundings_')
                    or node['name'] in ('kroevaya_rd.sc2', 'bld__pn_bridge_p3.sc2')))
                if not (water or foliage or solid or exterior):
                    continue
                mesh = meshes[batch['rb.datasource']]
                verts = world_vertices(mesh.vertices, comps.get('TransformComponent', {}))
                if not len(verts):
                    continue
                if water:
                    self.water_triangles.extend(verts[mesh.triangles].tolist())
                    continue
                if foliage:
                    canopy.append((verts.min(axis=0), verts.max(axis=0)))
                if not (solid or exterior):
                    continue
                if self.map_spec.key == 'himmelsdorf' and node['name'] == 'env_hm_dock.sc2':
                    verts = _soften_himmelsdorf_dock(verts)
                faces = mesh.triangles[:, (0,2,1)]
                if exterior:
                    faces = _exterior_faces(verts, faces, self.bounds)
                    if not len(faces):
                        continue
                if key is None:
                    vertices.append(verts)
                    triangles.append(faces+offset)
                    offset += len(verts)
                else:
                    parts.setdefault(key,[]).append((node,comps,verts,faces))
                added = True
            if canopy:
                low = np.min([bounds[0] for bounds in canopy], axis=0).tolist()
                high = np.max([bounds[1] for bounds in canopy], axis=0).tolist()
                self.foliage_bounds.append((low, high, key))
            if added:
                self.object_names.append(node['name'])
        if self.bounds is None or (not vertices and not getattr(self.map_spec, 'allow_empty_obstacles', False)):
            raise ValueError(f'{self.map_spec.key} collision data is incomplete')
        self.vertices = np.concatenate(vertices) if vertices else np.empty((0, 3), dtype=float)
        self.triangles = np.concatenate(triangles) if triangles else np.empty((0, 3), dtype=np.int32)
        for key, groups in parts.items():
            verts,faces,offset = [],[],0
            for node,comps,v,t in groups:
                verts.append(v);faces.append(t+offset);offset+=len(v)
            ct = collision_types[node['id']]
            self.destructibles[key] = Destructible(key,node['name'],ct['CollisionType'],
                    max(1,int(ct.get('Health',1))),np.concatenate(verts),np.concatenate(faces))

        self.foliage_bounds = [(low, high, key if key in parts else None)
                               for low, high, key in self.foliage_bounds]

    def for_vehicle(self, game, definition):
        """Share immutable map assets/cache; load only this vehicle's geometry."""
        if self.mesh_files.closed:
            raise ValueError('Collision scene is closed')
        result = object.__new__(CollisionScene)
        result.__dict__ = self.__dict__.copy()
        result._owns_mesh_files = False
        result._configure_vehicle(Path(game), definition)
        return result

    def _configure_vehicle(self, game, definition):
        self.definition = definition
        self.tank_shapes = []
        self._convex_shapes = None
        ts = scene(Path(str(definition.collision_asset)+'.sc2.dvpl'))
        tg = geometry(Path(str(definition.collision_asset)+'.scg.dvpl'))
        # A casemate has no turret shape or joint; its gun is not a physical shape.
        self.turret_node = None if turretless(definition,ts['#hierarchy']) else definition.turret.geometry
        for node, comps in active_nodes(ts['#hierarchy']):
            if node['name'] not in ('hull', self.turret_node):
                continue
            parts = [world_vertices(tg[b['rb.datasource']].vertices,
                                    comps.get('TransformComponent', {})) for b in batches(comps)]
            if not parts:
                continue
            verts = np.concatenate(parts)
            if node['name']=='hull':
                verts = verts + definition.hull_position
            elif (len(verts) < 4 and np.linalg.norm(verts, axis=1).max() <= .35
                  and -math.pi < definition.aiming.yaw_limits[0] <= definition.aiming.yaw_limits[1] < math.pi):
                # Several casemate TDs (Titan JPanther II, Souleater, Argonaut,
                # Object Kust, WZ-131G FT BP) store a 3-vertex pivot triangle as
                # turret_01. Keep it in ArmorModel for rays, but it encloses no
                # volume for a separate rigid body or its mass distribution.
                self.turret_node = None
                continue
            self.tank_shapes.append((node['name'], verts))
        # Tracks have no armor collision mesh. Their visible dimensions and
        # lower outline supply the support layout and procedural contact prism.
        # Multi-track vehicles (e.g. AE Phase I, Projet Murat, Project Louis,
        # Forest Witch) split each side into chassis_track_L_01/02 and
        # chassis_track_R_01/02 instead of a single chassis_track_L/R node.
        vs = scene(Path(str(definition.visual_asset)+'.sc2.dvpl'))
        vg = geometry(Path(str(definition.visual_asset)+'.scg.dvpl'))
        exact_tracks = {}
        split_tracks = {'chassis_track_L': [], 'chassis_track_R': []}
        for node, comps in active_nodes(vs['#hierarchy']):
            name = node['name']
            if name in ('chassis_track_L', 'chassis_track_R'):
                target = name
                is_exact = True
            elif (name.startswith('chassis_track_L_') and 'crash' not in name.lower()):
                target = 'chassis_track_L'
                is_exact = False
            elif (name.startswith('chassis_track_R_') and 'crash' not in name.lower()):
                target = 'chassis_track_R'
                is_exact = False
            else:
                continue
            parts = [world_vertices(vg[b['rb.datasource']].vertices,
                                    comps.get('TransformComponent', {})) for b in batches(comps)]
            if not parts:
                continue
            verts = np.concatenate(parts)
            if is_exact:
                exact_tracks[target] = verts
            else:
                split_tracks[target].append(verts)
        for side in ('chassis_track_L', 'chassis_track_R'):
            if side in exact_tracks:
                self.tank_shapes.append((side, exact_tracks[side]))
            elif split_tracks[side]:
                self.tank_shapes.append((side, np.concatenate(split_tracks[side])))
        required = {'hull','chassis_track_L','chassis_track_R'}|({self.turret_node} if self.turret_node else set())
        if {name for name,_ in self.tank_shapes} != required:
            raise ValueError('Missing vehicle collision shapes')
        from .physics_proxy import vehicle_proxies
        # Detailed arrays remain dimensional/support and mass inputs only.
        # Bullet receives bounded procedural shapes; armor has its independent
        # triangle model below.
        self.contact_proxies = vehicle_proxies(self.tank_shapes, self.turret_node,
                                               definition.drive.support)
        hull = next(vertices for name,vertices in self.tank_shapes if name=='hull')
        self.hull_center = tuple((hull.min(axis=0)+hull.max(axis=0))*.5)
        self.support = definition.drive.support
        self.max_slope = definition.drive.max_slope
        self.forward_speed = definition.drive.forward
        self.reverse_speed = definition.drive.reverse
        self.rotation_speed = definition.drive.rotation
        from .armor import ArmorModel, load_movable_armor_geometry
        controller = definition.armor_states_controller
        movable_geometry = None
        if controller is not None:
            # ``load_battle_vehicle`` has already admitted this definition
            # through the independent XML-to-SC2 validation route.  Repeat
            # the identity check at the consumer boundary: accepting a
            # geometry cache for only a subset (or another ordering) of this
            # vehicle's controller would let a later state packet select a
            # collision plate which was never part of this vehicle.
            movable_geometry = load_movable_armor_geometry(game, definition.nation,
                                                            definition.name)
            if movable_geometry is None:
                raise ValueError('Missing movable armor collision geometry')
            controller_ids = tuple(state.ident for state in controller.states)
            geometry_ids = tuple(state.ident for state in movable_geometry.states)
            if controller_ids != geometry_ids:
                raise ValueError('Movable armor controller and geometry state IDs differ')
        # State-specific plates exist only for armor ray/HE queries. They must
        # not change the fixed dimensional proxy or its support/mass model.
        self.armor = ArmorModel(game,definition,movable_geometry=movable_geometry)
        from .hit_effects import load_frames
        self.hit_effects = load_frames(game, definition)

    def prepare_map(self, terrain):
        self.mesh_files.partition(self.vertices,self.triangles)
        for obj in self.destructibles.values():
            self.mesh_files.partition(obj.vertices,obj.triangles)
        return self.prepare_terrain(terrain)

    def prepare(self, terrain):
        """Prepare collision meshes and validate the vehicle armor backend."""
        self.prepare_map(terrain)
        if self.contact_proxies is None:
            for _,vertices in self.tank_shapes:
                self.mesh_files.mesh(vertices)
        else:
            for part in self.contact_proxies:
                if part.kind == 'prism':
                    self.mesh_files.mesh(part.vertices)
        # ABI/numerical validation can lazily import NumPy kernels. Keep that
        # first-use cost in scene loading rather than the first live armor ray.
        from .armor_native import load_library as load_armor_library
        load_armor_library()

    def prepare_terrain(self, terrain):
        if terrain not in self.terrain_meshes:
            n = terrain.size
            x,z = np.meshgrid(np.arange(n)*terrain.WIDTH/n+terrain.MIN,
                             np.arange(n)*terrain.DEPTH/n+terrain.MIN_Z)
            y = terrain.HEIGHT_MIN + np.asarray(terrain.heights, dtype=float).reshape(n,n)*terrain.HEIGHT/65535
            vertices = np.column_stack((x.ravel(),y.ravel(),z.ravel()))
            base = (np.arange(n-1)[:,None]*n+np.arange(n-1)).ravel()
            indices = np.concatenate((np.column_stack((base,base+n,base+1)),
                                      np.column_stack((base+1,base+n,base+n+1))))
            self.terrain_meshes[terrain] = self.mesh_files.partition(vertices,indices)
        return self.terrain_meshes[terrain]

    def close(self):
        if self._owns_mesh_files:
            self.mesh_files.close()
            self.terrain_meshes.clear()


@dataclass(frozen=True)
class SupportLayout:
    """Track contact stations in the hull's yaw frame.

    Each station is a lateral/longitudinal offset (a, b) on one track and the
    height ``p`` of that track's lower collision surface above the carrying
    plane. Contact-patch stations (weight 1) set the compliant support plane;
    ramp stations (weight 0) only keep the sloped track ends out of the ground.
    """
    a: np.ndarray
    b: np.ndarray
    p: np.ndarray
    weight: np.ndarray
    # Per track: lateral extent and the lower (z, y) envelope above the plane.
    tracks: tuple
    patch: float

    @cached_property
    def plane_rows(self):
        return np.column_stack((np.ones_like(self.a), self.a, self.b))

    @cached_property
    def fit_rows(self):
        return np.vstack((self.plane_rows, ((1., 0., 0.),)))

    @cached_property
    def full_support(self):
        active = np.flatnonzero(self.weight > 0.)
        supported = (len(active)>0 and self.a[active].min()<=.05 and self.a[active].max()>=-.05
                     and self.b[active].min()<=.05 and self.b[active].max()>=-.05)
        rank = (np.linalg.matrix_rank(np.column_stack((np.ones(len(active)),
                        self.a[active],self.b[active]))) if len(active)>=3 else 0)
        return active,supported,rank

    def track_profile(self, a, b, margin=0.):
        """Track surface height above the carrying plane at (a, b), or None."""
        for low, high, zs, ys in self.tracks:
            if low-margin <= a <= high+margin:
                if b < zs[0]-margin or b > zs[-1]+margin:
                    return None
                return 0. if abs(b) <= self.patch else max(0., float(np.interp(b, zs, ys)))
        return None
