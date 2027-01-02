"""Shared, conservative ground navigation; never moves a physics body.

Static collision triangles are rasterised during arena loading, not during
combat. Paths use an arena-wide expansion budget. The grid represents the
terrain layer: elevated decks are conservatively obstacles, not invented
connections to the ground below them.
"""
from collections import deque, OrderedDict
import ctypes as C
from dataclasses import dataclass, field
from array import array
import hashlib
import heapq
import math
import time

import numpy as np

from . import native_navigation
from .mobility import engine_acceleration, rolling_acceleration
from .navigation_cache import NavigationCache, sample_coordinates


_OCTILE_INCREMENT = math.sqrt(2) - 1
# An edge byte encodes the same eight neighbors for every map. Preserve
# ascending direction order, including equal-score heap insertion order.
_DIRECTIONS_BY_MASK = tuple(tuple(bit for bit in range(8) if mask & (1 << bit))
                            for mask in range(256))


@dataclass
class Route:
    """Completed geometry, shared read-only with later searches."""
    path: tuple
    points: tuple
    remaining: tuple
    reverse_index: dict
    generation: int = 0
    cost_policy: bytes | None = None
    effort_remaining: tuple = ()


@dataclass
class Search:
    start: int
    goal: int
    generation: int
    frontier: list = field(default_factory=list)
    costs: dict = field(default_factory=dict)
    parents: dict = field(default_factory=dict)
    path: tuple = ()
    done: bool = False
    expanded: int = 0
    route: Route | None = None
    reuse: Route | None = None
    tracing: bool = False
    trace_node: int | None = None
    tail_at: int = -1
    tail_stop: int = -1
    nodes_back: list = field(default_factory=list)
    points_back: list = field(default_factory=list)
    remaining_back: list = field(default_factory=list)
    reverse_index: dict = field(default_factory=dict)
    previous_route: Route | None = None
    blocked: frozenset = field(default_factory=frozenset)
    climb_edges: np.ndarray | None = None
    effort_back: list = field(default_factory=list)
    climb_costs: bytes | None = None
    landmark_terms: tuple = ()
    replanned_at: float = -math.inf
    actor_id: int | None = None
    native: native_navigation.Frontier | None = None

    def release(self):
        if self.native is not None:
            self.native.close()
            self.native = None
        self.frontier.clear()
        self.costs.clear()
        self.parents.clear()


_NATIVE_NAV_RASTER = False
_NATIVE_NAV_DIJKSTRA = False


def _load_native_nav_raster():
    global _NATIVE_NAV_RASTER
    if _NATIVE_NAV_RASTER is not False:
        return _NATIVE_NAV_RASTER
    try:
        from . import native_physics
        lib = native_physics.load_library()
        fn = lib.solbreaker_raster_nav_mesh
        fn.argtypes = (
            C.c_void_p, C.c_size_t,
            C.c_void_p, C.c_size_t,
            C.c_void_p, C.c_void_p,
            C.c_size_t, C.c_size_t,
            C.c_double, C.c_double, C.c_double, C.c_double, C.c_double,
        )
        fn.restype = C.c_int32
        _NATIVE_NAV_RASTER = fn
    except Exception:
        _NATIVE_NAV_RASTER = None
    return _NATIVE_NAV_RASTER


def _load_native_nav_dijkstra():
    global _NATIVE_NAV_DIJKSTRA
    if _NATIVE_NAV_DIJKSTRA is not False:
        return _NATIVE_NAV_DIJKSTRA
    try:
        from . import native_physics
        lib = native_physics.load_library()
        fn = lib.solbreaker_nav_landmark_dijkstra
        fn.argtypes = (
            C.c_void_p, C.c_size_t, C.c_size_t,
            C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p,
            C.c_uint32, C.c_uint32, C.c_uint8, C.c_void_p,
        )
        fn.restype = C.c_int32
        _NATIVE_NAV_DIJKSTRA = fn
    except Exception:
        _NATIVE_NAV_DIJKSTRA = None
    return _NATIVE_NAV_DIJKSTRA


class Navigation:
    CELL = 2.
    MAX_CELLS = 262144
    EXPANSIONS_PER_STEP = 96
    MAX_SEARCH_NODES = 65536
    MAX_PATH_NODES = 16384
    MAX_CACHED_ROUTES = 32
    MAX_BLOCKED_NODES = 32
    COST_SCALE = 16
    MAX_UPHILL_COST = 255 / COST_SCALE
    JOIN_RINGS = 4
    _JOIN_OFFSETS = tuple(
        tuple((dx, dz) for dz in range(-r, r+1) for dx in range(-r, r+1)
              if max(abs(dx), abs(dz)) == r)
        for r in range(JOIN_RINGS + 1)
    )
    MAX_ROUTE_JOIN_CHECKS = 8
    LANDMARK_SCALE = 256
    LANDMARK_INFINITY = 2**32-1
    LANDMARK_BATCH = 256
    MAX_LANDMARK_POLICIES = 16
    NEIGHBOURS = ((1,0,1.),(0,1,1.),(-1,0,1.),(0,-1,1.),
                  (1,1,math.sqrt(2)),(-1,1,math.sqrt(2)),
                  (-1,-1,math.sqrt(2)),(1,-1,math.sqrt(2)))
    _DIRECTION_BITS = {(dx,dz):1<<bit for bit,(dx,dz,_) in enumerate(NEIGHBOURS)}
    _DIRECTION_INDEX = {(dx,dz):bit for bit,(dx,dz,_) in enumerate(NEIGHBOURS)}

    @classmethod
    def dimensions(cls, bounds):
        x0,z0,x1,z1=bounds
        if not all(math.isfinite(v) for v in bounds) or x1<=x0 or z1<=z0:
            raise ValueError('Invalid navigation bounds')
        # Larger installed maps use a coarser grid instead of refusing a
        # previously supported battle or allocating an unbounded raster.
        cell=max(cls.CELL,math.ceil(math.sqrt((x1-x0)*(z1-z0)/cls.MAX_CELLS)*4)/4)
        return cell,math.floor((x1-x0)/cell),math.floor((z1-z0)/cell)

    def __init__(self, bounds, heights, blocked, *, cell=CELL, radius=0., slope=.4):
        self.bounds = tuple(bounds)
        self.cell, self.radius, self.slope = cell, radius, slope
        self.heights = np.asarray(heights, dtype=float)
        self.base = np.asarray(blocked, dtype=bool).copy()
        self.nz, self.nx = self.heights.shape
        if self.base.shape != self.heights.shape or self.nx*self.nz > self.MAX_CELLS:
            raise ValueError('Invalid navigation grid')
        self.counts = np.zeros(self.base.shape, dtype=np.uint16)
        self.walkable = ~self.base
        self.breakables = {}
        self.footprints = {}
        self._actor_grids = {}
        self._children = []
        self.actor_slopes = {}
        # Retained for explicit legacy callers; an engine estimate is never
        # installed as a hard gate by build(). XML/static slope stays hard.
        self.actor_climb_edges = {}
        self.actor_climb_costs = {}
        self.removed = set()
        self.generation = 0
        self.searches = {}
        self.queue = deque()
        self.routes = OrderedDict()
        self._landmark_fields = {}
        self._shared_landmarks = False
        self._landmark_builder = None
        self._edges = np.zeros(self.nx*self.nz,dtype=np.uint8)
        self._edges_mv = memoryview(self._edges)
        self._walkable_mv = memoryview(self.walkable.ravel())
        self._inv_cell = 1.0 / self.cell
        self._slope_limit = math.tan(self.slope) * self.cell
        self._component = np.zeros(self.nx*self.nz,dtype=np.int32)
        self._component_sizes = {}
        self._main_component = 0
        self._objective_goals = {}
        self._offsets = tuple(dz*self.nx+dx for dx,dz,_ in self.NEIGHBOURS)
        self._search_directions = tuple((dx, dz * self.nx, length)
                                        for dx, dz, length in self.NEIGHBOURS)
        self._update_edges()
        self.stats = dict(native_expanded=0,expanded=0, max_expanded_per_step=0, requests=0, completed=0, failed=0,
                          path_work=0,max_work_per_step=0,reused=0,waypoint_probes=0)

    def for_actor(self, entity):
        """Return the clearance grid for an arena actor. Unknown hulls keep the widest disc."""
        return self._actor_grids.get(entity, self)

    def _attach(self, grid, members):
        # Only the agenda and vehicle data are global. Connectivity, destruction,
        # admissible heuristics and route tails all depend on the clearance.
        grid.queue, grid.searches, grid.stats = self.queue, self.searches, self.stats
        grid.footprints, grid.actor_slopes = self.footprints, self.actor_slopes
        grid.actor_climb_edges = self.actor_climb_edges
        grid.actor_climb_costs = self.actor_climb_costs
        self._children.append(grid)
        for entity in members:
            self._actor_grids[entity] = grid

    @classmethod
    def build(cls, world, entities, goals=None, *, defer_landmarks=False):
        """Build incrementally. An arena goal callback may settle the formation."""
        entities=tuple(entities)
        assets = [world.assets_for(e) for e in entities]
        # A disc enclosing the chassis permits turning at a waypoint without
        # clipping a long nose through the corner of a building.
        height = 0.
        footprints = {}
        radii = {}
        for entity,scene in zip(entities,assets):
            half_width = half_length = radius = 0.
            for name, vertices in scene.tank_shapes:
                if name == scene.turret_node:
                    continue
                low, high = vertices.min(0), vertices.max(0)
                half_width=max(half_width,float(max(abs(low[0]),abs(high[0]))))
                half_length=max(half_length,float(max(abs(low[2]),abs(high[2]))))
                radius = max(radius, math.hypot(max(abs(low[0]),abs(high[0])),
                                               max(abs(low[2]),abs(high[2]))))
                height = max(height, float(high[1])+1.)
            footprints[entity]=(half_width+.3,half_length+.3)
            radii[entity] = radius + .3
        # Humans are traffic obstacles too. Their dimensions do not enlarge
        # the NPC navigation disc, but must not fall back to that largest disc
        # as if it were their actual half-width and half-length.
        for entity in getattr(world,'poses',{}):
            if entity in footprints:continue
            scene=world.assets_for(entity);half_width=half_length=0.
            for name,vertices in scene.tank_shapes:
                if name==scene.turret_node:continue
                low,high=vertices.min(0),vertices.max(0)
                half_width=max(half_width,float(max(abs(low[0]),abs(high[0]))))
                half_length=max(half_length,float(max(abs(low[2]),abs(high[2]))))
            footprints[entity]=(half_width+.3,half_length+.3)
        slope = min(s.max_slope for s in assets)*.85
        bounds = world.assets.bounds
        cell,nx,nz = cls.dimensions(bounds)
        # Three bounded size bands, independent of the tank's tactical role.
        # Always round clearance UP to the largest actual chassis in its band.
        groups = {}
        for entity, radius in radii.items():
            radius = max(radius, cell * .72)
            band = 'light' if radius <= 3.5 else 'medium' if radius <= 4.2 else 'heavy'
            groups.setdefault(band, {})[entity] = radius
        layers = sorted(((max(group.values()), tuple(group)) for group in groups.values()), reverse=True)
        if nx*nz > cls.MAX_CELLS or min(nx,nz) < 2:
            raise ValueError('Map exceeds navigation grid budget')

        started = time.monotonic()
        prepared = getattr(getattr(world.assets, 'mesh_files', None), 'prepared', None)
        cache = None
        if prepared is not None:
            from .collision import CollisionWorld
            from .terrain import MapTerrain
            if (getattr(world._terrain_heights, '__func__', None) is CollisionWorld._terrain_heights
                    and type(world.terrain) is MapTerrain
                    and getattr(world.terrain.height, '__func__', None) is MapTerrain.height):
                cache = NavigationCache(prepared)
        if cache is None:
            xs,zs = sample_coordinates(bounds, cell, nx, nz)
            heights = world._terrain_heights(xs.ravel(),zs.ravel()).reshape(nz,nx)
        else:
            heights = yield from cache.heights(bounds, cell, nx, nz, world._terrain_heights)
        grids = []
        for radius, members in layers:
            def build():
                return cls._raster(world, bounds, cell, nx, nz, radius, height, slope, heights)

            grid_key = None
            if cache is None:
                raster = yield from build()
            else:
                grid_key = cache.key('clearance', cell, nx, nz, radius, height, slope)
                raster = yield from cache.get(grid_key, build)
            if not grids:
                ground = raster['terrain']
                blocked = raster['base']
            else:
                # A narrower street is useful. A cliff missed by shorter
                # terrain samples is not. Keep both sets of slope probes.
                blocked = raster['base'] | ground
                grid_key = (grid_key, layers[0][0])
            grid = cls(bounds, heights, blocked, cell=cell, radius=radius, slope=slope)
            grid._load_breakables(world, raster)
            if not grids:
                nav = grid
                nav.footprints = footprints
            else:
                nav._attach(grid, members)
            grids.append((grid, members, grid_key))
            yield
        climb_costs={}
        for entity,scene in zip(entities,assets):
            angle=nav._configured_uphill_slope(getattr(scene,'definition',None))
            if angle is None:continue
            nav.actor_slopes[entity]=angle
            if angle<nav.slope:
                if angle not in climb_costs:
                    if cache is None:
                        climb_costs[angle]=nav._uphill_costs(angle)
                        yield
                    else:
                        def build_costs():
                            table = np.frombuffer(nav._uphill_costs(angle), dtype=np.uint8)
                            yield
                            return {'table': table}

                        key = cache.key('uphill', cell, nx, nz, angle)
                        arrays = yield from cache.get(key, build_costs)
                        climb_costs[angle] = arrays['table'].tobytes()
                nav.actor_climb_costs[entity]=climb_costs[angle]
        for grid, members, _ in grids[1:]:
            grid._price_tight_cells(nav.base, members)
        # Resolve formation changes before collecting landmark seeds or
        # warming routes. The arena only publishes nav once loading finishes.
        if callable(goals):
            goals = goals(nav)
            yield
        landmark_started = time.monotonic()
        poses = getattr(world, 'poses', {})
        for grid, members, grid_key in grids:
            spawns = tuple((e, getattr(poses.get(e), 'position', None)) for e in members)
            if defer_landmarks:
                grid._shared_landmarks = True
                grid._landmark_builder = grid._prepare_landmarks(spawns, policies=(None,))
            else:
                yield from grid._prepare_landmarks(spawns, cache=cache, grid_key=grid_key)
        route_started = time.monotonic()
        for entity,goal in (goals or {}).items():
            nav.request(entity,world.poses[entity].position,goal)
            while not defer_landmarks and nav.queue:
                nav.step()
                yield
        nav.build_timings = dict(nav_grid_ms=(landmark_started-started)*1000,
            nav_landmarks_ms=(route_started-landmark_started)*1000,
            nav_routes_ms=(time.monotonic()-route_started)*1000)
        if cache is not None:
            nav.build_timings.update(nav_cache_hits=cache.hits, nav_cache_misses=cache.misses)
        return nav

    def _price_tight_cells(self, wide, members):
        """Prefer passing room if a wider detour costs less than slowing down."""
        tight = np.flatnonzero(wide & ~self.base)
        if not len(tight):
            return
        tables = {}
        for entity in members:
            base = self.actor_climb_costs.get(entity)
            if base not in tables:
                if base is None:
                    costs = np.full((self._edges.size, 8), self.COST_SCALE, dtype=np.uint8)
                else:
                    costs = np.frombuffer(base, dtype=np.uint8).reshape(-1, 8).copy()
                # Model half-speed travel in a single-file lane. Preserve the
                # reserved 255 marker for slopes that need a rolling start.
                old = costs[tight].astype(np.uint16)
                costs[tight] = np.where(old == 255, old, np.minimum(old + self.COST_SCALE, 254))
                tables[base] = costs.tobytes()
            self.actor_climb_costs[entity] = tables[base]

    def _load_breakables(self, world, raster):
        offsets, indices = raster['offsets'], raster['indices']
        for index, key in enumerate(raster['keys']):
            # Unified physics handles crushable sensors itself.
            if getattr(world, '_unified_physics', None) is not None and world.object_bodies.get(int(key)):
                continue
            cells = indices[offsets[index]:offsets[index+1]]
            self.breakables[int(key)] = cells
            self.counts.ravel()[cells] += 1
        if self.breakables:
            # Keep the backing array of _walkable_mv alive and current.
            self.walkable[:] = ~self.base & (self.counts == 0)
            self._update_edges()

    @staticmethod
    def _raster(world, bounds, cell, nx, nz, radius, height, slope, heights):
        x0,z0,x1,z1 = bounds
        xs,zs = sample_coordinates(bounds, cell, nx, nz)
        blocked = np.zeros((nz,nx),bool)
        # Sample the complete footprint, not just the centre, at slopes/edges.
        for dx,dz in ((radius,0),(-radius,0),(0,radius),(0,-radius),
                      (radius*.707,radius*.707),(-radius*.707,radius*.707),
                      (-radius*.707,-radius*.707),(radius*.707,-radius*.707)):
            other = world._terrain_heights((xs+dx).ravel(),(zs+dz).ravel()).reshape(nz,nx)
            blocked |= np.abs(other-heights) > math.tan(slope)*math.hypot(dx,dz)
            yield
        blocked |= (xs<x0+radius)|(xs>x1-radius)|(zs<z0+radius)|(zs>z1-radius)
        terrain = blocked.copy()
        keys, object_offsets, all_indices = [], [0], []
        objects = [(None,world.assets.vertices,world.assets.triangles)]
        objects += [(key,obj.vertices,obj.triangles) for key,obj in world.assets.destructibles.items()]
        native_raster = _load_native_nav_raster()
        heights_c = np.ascontiguousarray(heights, dtype=np.float64) if native_raster is not None else None
        for key,vertices,triangles in objects:
            marked = np.zeros((nz,nx),bool)
            if native_raster is not None and len(triangles):
                verts_c = np.ascontiguousarray(vertices, dtype=np.float64)
                tris_c = np.ascontiguousarray(triangles, dtype=np.int32)
                if verts_c.ndim == 2 and verts_c.shape[1] == 3 and tris_c.ndim == 2 and tris_c.shape[1] == 3:
                    rc = int(native_raster(
                        verts_c.ctypes.data, len(verts_c),
                        tris_c.ctypes.data, len(tris_c),
                        heights_c.ctypes.data, marked.ctypes.data,
                        nx, nz, float(x0), float(z0), float(cell), float(radius), float(height),
                    ))
                    if rc != 0:
                        raise RuntimeError(f'Native navigation rasterizer failed with code {rc}')
                    yield
                else:
                    native_raster = None
            if native_raster is None:
                for begin in range(0,len(triangles),256):
                    faces = vertices[triangles[begin:begin+256]]
                    # One chunk can include a very large roof; split again before
                    # allocating repeated cell/triangle arrays.
                    pending = [faces]
                    while pending:
                        faces = pending.pop()
                        low,high = faces.min(1),faces.max(1)
                        ix0 = np.maximum(0,np.ceil((low[:,0]-radius-x0)/cell-.5).astype(int))
                        iz0 = np.maximum(0,np.ceil((low[:,2]-radius-z0)/cell-.5).astype(int))
                        ix1 = np.minimum(nx-1,np.floor((high[:,0]+radius-x0)/cell-.5).astype(int))
                        iz1 = np.minimum(nz-1,np.floor((high[:,2]+radius-z0)/cell-.5).astype(int))
                        widths = np.maximum(0,ix1-ix0+1)
                        counts = widths*np.maximum(0,iz1-iz0+1)
                        total = int(counts.sum())
                        if total > 131072 and len(faces)>1:
                            middle=len(faces)//2;pending += [faces[middle:],faces[:middle]]
                            continue
                        if total:
                            owners = np.repeat(np.arange(len(faces)),counts)
                            offsets = np.arange(total)-np.repeat(np.cumsum(counts)-counts,counts)
                            ix = ix0[owners]+offsets%widths[owners]
                            iz = iz0[owners]+offsets//widths[owners]
                            px,pz = x0+(ix+.5)*cell,z0+(iz+.5)*cell
                            selected = faces[owners]
                            distance2 = np.full(total,math.inf)
                            signs=[]
                            for a,b in ((0,1),(1,2),(2,0)):
                                ax,az = selected[:,a,0],selected[:,a,2]
                                dx,dz = selected[:,b,0]-ax,selected[:,b,2]-az
                                fraction=np.clip(((px-ax)*dx+(pz-az)*dz)/np.maximum(1e-20,dx*dx+dz*dz),0,1)
                                distance2=np.minimum(distance2,(px-ax-fraction*dx)**2+(pz-az-fraction*dz)**2)
                                signs.append(dx*(pz-az)-dz*(px-ax))
                            area=(selected[:,1,0]-selected[:,0,0])*(selected[:,2,2]-selected[:,0,2])-(selected[:,1,2]-selected[:,0,2])*(selected[:,2,0]-selected[:,0,0])
                            inside=((np.minimum.reduce(signs)>=-1e-8)|(np.maximum.reduce(signs)<=1e-8))&(np.abs(area)>1e-8)
                            covered=inside|(distance2<=radius*radius)
                            normal=np.cross(selected[:,1]-selected[:,0],selected[:,2]-selected[:,0])
                            horizontal=np.abs(normal[:,1])>np.hypot(normal[:,0],normal[:,2])
                            plane_y=selected[:,0,1]-(normal[:,0]*(px-selected[:,0,0])+normal[:,2]*(pz-selected[:,0,2]))/np.where(horizontal,normal[:,1],1.)
                            # Broad vertical faces use their height interval. A
                            # shallow surface uses its plane, avoiding false walls
                            # where a mesh follows an ordinary terrain slope.
                            bottom=np.where(horizontal,plane_y,low[owners,1])
                            top=np.where(horizontal,plane_y,high[owners,1])
                            ground=heights[iz,ix]
                            hit=covered&(top>ground+.28)&(bottom<ground+height)
                            marked[iz[hit],ix[hit]]=True
                        yield
            if key is None:
                blocked |= marked
            else:
                indices = np.flatnonzero(marked)
                keys.append(key)
                object_offsets.append(object_offsets[-1]+len(indices))
                all_indices.append(indices)
        return dict(base=blocked, terrain=terrain, keys=np.asarray(keys, dtype=np.int64),
                    offsets=np.asarray(object_offsets, dtype=np.intp),
                    indices=np.concatenate(all_indices) if all_indices else np.empty(0, dtype=np.intp))

    def _landmark_field(self, edges, seed, policy, costs, *, reverse=False):
        """Cooperative directed Dijkstra over permanent geometry only."""
        native_dijkstra = _load_native_nav_dijkstra()
        if native_dijkstra is not None:
            edges_c = np.ascontiguousarray(edges, dtype=np.uint8)
            offsets_c = np.ascontiguousarray(self._offsets, dtype=np.int32)
            opposites_c = np.ascontiguousarray(
                [self._DIRECTION_INDEX[(-dx, -dz)] for dx, dz, _ in self.NEIGHBOURS], dtype=np.uint8
            )
            costs_c = np.ascontiguousarray(costs, dtype=np.uint32)
            out_c = np.empty(self.nx * self.nz, dtype=np.uint32)
            policy_c = (
                np.frombuffer(policy, dtype=np.uint8)
                if policy is not None else None
            )
            if policy_c is not None and not policy_c.flags['C_CONTIGUOUS']:
                policy_c = np.ascontiguousarray(policy_c, dtype=np.uint8)
            rc = int(native_dijkstra(
                edges_c.ctypes.data, self.nx * self.nz, int(seed),
                offsets_c.ctypes.data, opposites_c.ctypes.data,
                policy_c.ctypes.data if policy_c is not None else 0,
                costs_c.ctypes.data,
                int(self.COST_SCALE), int(self.LANDMARK_INFINITY),
                1 if reverse else 0,
                out_c.ctypes.data,
            ))
            if rc != 0:
                raise RuntimeError(f'Native landmark Dijkstra failed with code {rc}')
            yield
            return self._field_from_array(out_c)
        distance=array('I',[self.LANDMARK_INFINITY])*(self.nx*self.nz)
        if distance.itemsize!=4:raise RuntimeError('Navigation landmarks require uint32 arrays')
        distance[seed]=0
        frontier=[(0,seed)]
        opposites=tuple(self._DIRECTION_INDEX[(-dx,-dz)] for dx,dz,_ in self.NEIGHBOURS)
        work=0
        while frontier:
            cost,node=heapq.heappop(frontier)
            if distance[node]==cost:
                mask=int(edges[node])
                for bit,offset in enumerate(self._offsets):
                    if not mask&(1<<bit):continue
                    other=node+offset
                    value=self.COST_SCALE
                    if policy is not None:
                        origin=other if reverse else node
                        direction=opposites[bit] if reverse else bit
                        value=policy[origin*8+direction]
                    candidate=cost+costs[bit][value]
                    if candidate<distance[other]:
                        distance[other]=candidate
                        heapq.heappush(frontier,(candidate,other))
            work+=1
            if work>=self.LANDMARK_BATCH:
                yield
                work=0
        if work:yield
        return distance

    def _prepare_landmarks(self, spawns, *, cache=None, grid_key=None, policies=None):
        """Publish complete lower-bound fields for future searches."""
        if not any(position is not None for _,position in spawns):return
        # Breakables can disappear. Their initial barriers must never inflate
        # a lower bound used after destruction has opened a shortcut.
        permanent=Navigation(self.bounds,self.heights,self.base,cell=self.cell,
                             radius=self.radius,slope=self.slope)
        yield
        seed=None
        for _,position in spawns:
            if position is not None:
                seed=permanent.nearest(position)
                if seed is not None:break
        if seed is None:return
        costs=tuple(tuple(int(length*self.LANDMARK_SCALE*value/self.COST_SCALE)
                          for value in range(256)) for _,_,length in self.NEIGHBOURS)
        def build_seeds():
            unweighted = yield from self._landmark_field(permanent._edges, seed, None, costs)
            farthest = seed
            for begin in range(0,len(unweighted),self.LANDMARK_BATCH):
                for node in range(begin,min(begin+self.LANDMARK_BATCH,len(unweighted))):
                    value=unweighted[node]
                    if value!=self.LANDMARK_INFINITY and value>unweighted[farthest]:
                        farthest=node
                yield
            seeds = (seed,farthest) if farthest!=seed else (seed,)
            return dict(seeds=np.asarray(seeds, dtype=np.intp), forward=np.asarray(unweighted))

        if cache is None:
            anchors = yield from build_seeds()
        else:
            anchors = yield from cache.get(cache.key('anchors', grid_key, seed), build_seeds)
        seeds = tuple(map(int, anchors['seeds']))
        unweighted = self._field_from_array(anchors['forward'])
        if policies is None:
            policies = tuple(dict.fromkeys(self.actor_climb_costs.get(entity) for entity, _ in spawns))
        prepared={}
        for policy in policies[:self.MAX_LANDMARK_POLICIES]:
            if cache is None:
                fields = yield from self._policy_landmarks(permanent._edges, seeds, policy, costs, unweighted)
            else:
                policy_key = None if policy is None else hashlib.sha256(policy).hexdigest()

                def build_policy():
                    fields = yield from self._policy_landmarks(permanent._edges, seeds, policy, costs, unweighted)
                    # An undirected field uses the same distances in both directions.
                    return {'fields': np.asarray([pair[:1] if policy is None else pair for pair in fields])}

                key = cache.key('policy', grid_key, seed, policy_key)
                arrays = yield from cache.get(key, build_policy)
                fields = []
                for pair in arrays['fields']:
                    forward = self._field_from_array(pair[0])
                    reverse = forward if policy is None else self._field_from_array(pair[1])
                    fields.append((forward, reverse))
            prepared[policy]=tuple(fields)
        self._landmark_fields=prepared

    def close(self):
        for search in self.searches.values():
            search.release()
        self.queue.clear()
        for grid in (self, *self._children):
            if grid._landmark_builder is not None:
                grid._landmark_builder.close()
                grid._landmark_builder = None

    @staticmethod
    def _field_from_array(values):
        field = array('I')
        field.frombytes(np.asarray(values, dtype=np.uint32).tobytes())
        return field

    def _policy_landmarks(self, edges, seeds, policy, costs, unweighted):
        fields = []
        for landmark in seeds:
            if policy is None and landmark == seeds[0]:
                forward = unweighted
            else:
                forward = yield from self._landmark_field(edges, landmark, policy, costs)
            if policy is None:
                reverse = forward
            else:
                reverse = yield from self._landmark_field(edges, landmark, policy, costs, reverse=True)
            fields.append((forward, reverse))
        return fields

    def refresh(self, destroyed):
        for grid in (self, *self._children):
            grid._refresh(destroyed, self)

    def _refresh(self, destroyed, root):
        changed=sorted(set(destroyed)-self.removed)
        touched=[]
        for key in changed:
            indices=self.breakables.get(key)
            if indices is not None:
                self.counts.ravel()[indices]-=1
                if len(indices):touched.append(indices)
            self.removed.add(key)
        if not touched:return
        cells=np.unique(np.concatenate(touched))
        flat=self.walkable.ravel()
        before=flat[cells]
        flat[cells]=~self.base.ravel()[cells]&(self.counts.ravel()[cells]==0)
        opened=cells[flat[cells]&~before]
        if not len(opened):return
        # Destruction only opens cells: every existing route remains valid.
        # Finish an in-flight search on this conservative graph instead of
        # losing its entire frontier whenever another prop is destroyed.
        previous = self.generation
        self.generation+=1
        for search in self.searches.values():
            if (not search.done and search.generation == previous
                    and root.for_actor(search.actor_id) is self):
                search.generation = self.generation
        # Completed routes keep their generation so later requests can find
        # newly opened shortcuts while following the existing valid route.
        z,x=np.divmod(opened,self.nx);neighbours=[]
        for dz in (-1,0,1):
            for dx in (-1,0,1):
                xx,zz=x+dx,z+dz
                valid=(xx>=0)&(xx<self.nx)&(zz>=0)&(zz<self.nz)
                neighbours.append(zz[valid]*self.nx+xx[valid])
        self._update_edges(np.unique(np.concatenate(neighbours)))

    def _update_edges(self, nodes=None):
        """Cache the same static edge gates used by traversable().

        Initial work belongs to loading. A destruction touches only affected
        cells and their neighbours, not a full-map rebuild in a battle tick.
        """
        self._objective_goals.clear()
        full = nodes is None
        nodes=np.arange(self.nx*self.nz) if full else nodes
        z,x=np.divmod(nodes,self.nx)
        flat=self.walkable.ravel();height=self.heights.ravel()
        masks=np.zeros(len(nodes),dtype=np.uint8)
        limit=math.tan(self.slope)*self.cell
        for bit,(dx,dz,length) in enumerate(self.NEIGHBOURS):
            xx,zz=x+dx,z+dz
            valid=(xx>=0)&(xx<self.nx)&(zz>=0)&(zz<self.nz)
            xx=np.clip(xx,0,self.nx-1);zz=np.clip(zz,0,self.nz-1)
            target=zz*self.nx+xx
            allowed=valid&flat[nodes]&flat[target]&(np.abs(height[target]-height[nodes])<=limit*length)
            if dx and dz:
                horizontal=z*self.nx+xx;vertical=zz*self.nx+x
                allowed &= (flat[horizontal]&flat[vertical]
                    &(np.abs(height[horizontal]-height[nodes])<=limit)
                    &(np.abs(height[vertical]-height[nodes])<=limit)
                    &(np.abs(height[target]-height[horizontal])<=limit)
                    &(np.abs(height[target]-height[vertical])<=limit))
            masks |= allowed.astype(np.uint8)<<bit
        self._edges[nodes]=masks
        if full:
            self._rebuild_components()
        else:
            self._merge_components(nodes)

    def _rebuild_components(self):
        edges = self._edges
        comp = np.zeros(len(edges), dtype=np.int32)
        offsets = self._offsets
        dirs_by_mask = _DIRECTIONS_BY_MASK
        cid = 0
        best_id = 0
        best_size = 0
        sizes = {}
        for seed in np.flatnonzero(edges):
            seed = int(seed)
            if comp[seed]:
                continue
            cid += 1
            comp[seed] = cid
            queue = [seed]
            head = 0
            while head < len(queue):
                node = queue[head]
                head += 1
                for bit in dirs_by_mask[int(edges[node])]:
                    other = node + offsets[bit]
                    if not comp[other]:
                        comp[other] = cid
                        queue.append(other)
            sizes[cid] = head
            if head > best_size:
                best_size = head
                best_id = cid
        self._component = comp
        self._component_sizes = sizes
        self._main_component = best_id

    def _merge_components(self, nodes):
        edges = self._edges
        comp = self._component
        offsets = self._offsets
        dirs_by_mask = _DIRECTIONS_BY_MASK
        for raw in nodes:
            node = int(raw)
            mask = int(edges[node])
            if not mask:
                continue
            seen = set()
            if comp[node]:
                seen.add(int(comp[node]))
            for bit in dirs_by_mask[mask]:
                other_c = int(comp[node + offsets[bit]])
                if other_c:
                    seen.add(other_c)
            if not seen:
                target = int(comp.max()) + 1
                comp[node] = target
            else:
                target = self._main_component if self._main_component in seen else min(seen)
                comp[node] = target
                if len(seen) > 1:
                    for old_id in seen:
                        if old_id != target:
                            comp[comp == old_id] = target
            for bit in dirs_by_mask[mask]:
                other = node + offsets[bit]
                if not comp[other]:
                    comp[other] = target

    def route_components(self, area=...):
        """Snapshot component IDs for goals that nearest() will not move."""
        labels = self._component.reshape(self.walkable.shape)[area].copy()
        if self._component_sizes.get(self._main_component, 0) >= 1000:
            # Match nearest()'s preference for cells with at least two exits.
            edges = self._edges.reshape(self.walkable.shape)[area]
            labels[(edges & (edges - 1)) == 0] = 0
        return labels

    def start_component(self, position):
        node = self.nearest(position)
        return int(self._component[node]) if node is not None else 0

    def objective_goal(self, start, preferred, center, radius, *, support_distance=0.):
        """Find a reachable spot inside a public circle, or a nearby defence position.

        Static objectives have just a few preferred offsets per team. Cache
        those per component until destruction opens new ground. Never use a
        distant cell outside the circle as a successful capture destination.
        """
        component = self.start_component(start)
        if not component:
            return None
        key = (component, tuple(preferred), tuple(center), radius, support_distance)
        if key in self._objective_goals:
            return self._objective_goals[key]
        node = self.nearest(preferred)
        if node is not None and self._component[node] == component:
            x, _, z = self.point(node)
            if math.hypot(x - center[0], z - center[2]) <= radius - 2.:
                self._objective_goals[key] = preferred
                return preferred

        # A base can straddle two components or contain a blocked centre.
        # Inspect only its neighbourhood, respecting nearest()'s exit rule.
        reach = max(radius, support_distance)
        col = math.floor((center[0] - self.bounds[0]) / self.cell)
        row = math.floor((center[2] - self.bounds[1]) / self.cell)
        extent = math.ceil(reach / self.cell)
        x0, z0 = max(0, col - extent), max(0, row - extent)
        x1, z1 = max(0, col + extent + 1), max(0, row + extent + 1)
        labels = self.route_components(np.s_[z0:z1, x0:x1])
        z, x = np.nonzero(labels == component)
        x, z = x + x0, z + z0
        xx = self.bounds[0] + (x + .5) * self.cell
        zz = self.bounds[1] + (z + .5) * self.cell
        dist = (xx - center[0])**2 + (zz - center[2])**2
        inside = dist <= max(0., radius - 2.)**2
        target = None
        if inside.any():
            score = (xx - preferred[0])**2 + (zz - preferred[2])**2
            index = np.where(inside, score, np.inf).argmin()
            target = self.point(int(z[index] * self.nx + x[index]))
        elif dist.size and dist.min() <= reach**2:
            index = dist.argmin()
            target = self.point(int(z[index] * self.nx + x[index]))
        self._objective_goals[key] = target
        return target

    def formation_node(self, node):
        """Check the occupied cell itself, without snapping across a gap."""
        return self.formation_component(self._component[node])

    def pocket_dead_end(self, node):
        """One local exit, confined to a disconnected strip of ground."""
        return (node is not None and self._edges_mv[node].bit_count() == 1
                and not self.formation_node(node))

    def formation_component(self, label):
        """Use the same small-island cutoff as route requests at spawn time."""
        minimum = min(500, self._component_sizes.get(self._main_component, 0) // 4)
        return bool(label) and self._component_sizes[int(label)] >= minimum

    def ground_components(self):
        """Label connected walkable cells using the same edges as pathfinding."""
        labels = array('i', [-1]) * len(self._edges)
        offsets = self._offsets
        edges = self._edges.tobytes()
        for node in np.flatnonzero(self.walkable).tolist():
            if labels[node] >= 0:
                continue
            labels[node] = node
            pending = [node]
            while pending:
                current = pending.pop()
                for bit in _DIRECTIONS_BY_MASK[edges[current]]:
                    target = current + offsets[bit]
                    if labels[target] == -1:
                        labels[target] = node
                        pending.append(target)
        return labels

    def _configured_uphill_slope(self, definition):
        """A healthy at-rest traction estimate, not a moving tank's hard limit."""
        try:
            power=definition.drive.engine_power_hp
            mass=definition.mass
            resistance=definition.drive.terrain_resistance
            if len(resistance)!=3:return None
            values=(power,mass,*resistance)
            if any(isinstance(value,bool) or not isinstance(value,(int,float))
                   or not math.isfinite(value) or value<=0 for value in values):
                return None
            acceleration=engine_acceleration(power*735.49875,mass,0.,resistance[1])
            rolling=rolling_acceleration(resistance[1],0.)
        except (AttributeError,TypeError,ValueError,OverflowError):
            return None
        return min(self.slope,.85*math.asin(max(.01,min(1.,(acceleration-rolling)/9.81))))

    def _uphill_costs(self, angle):
        """Loading-only multipliers in sixteenths, eight immutable bytes per cell.

        Normalised launch time scales as 1/sqrt(net traction). The configured
        angle includes the existing healthy drivetrain safety margin. Once
        gravity exhausts that reserve, saturate at the byte format's finite
        maximum: momentum can still carry a tank over a short steep edge.
        Downhill has no engine penalty.
        """
        nodes=np.arange(self.nx*self.nz)
        z,x=np.divmod(nodes,self.nx)
        height=self.heights.ravel()
        costs=np.empty((len(nodes),8),dtype=np.uint8)
        limit=math.tan(angle)*self.cell
        for bit,(dx,dz,length) in enumerate(self.NEIGHBOURS):
            xx=np.clip(x+dx,0,self.nx-1);zz=np.clip(z+dz,0,self.nz-1)
            target=zz*self.nx+xx
            effort=(height[target]-height[nodes])/(limit*length)
            if dx and dz:
                horizontal=z*self.nx+xx;vertical=zz*self.nx+x
                effort=np.maximum.reduce((effort,
                    (height[horizontal]-height[nodes])/limit,
                    (height[vertical]-height[nodes])/limit,
                    (height[target]-height[horizontal])/limit,
                    (height[target]-height[vertical])/limit))
            reserve = np.maximum(1. / self.MAX_UPHILL_COST ** 2,
                                 1. - np.maximum(0., effort))
            effort = 1. / np.sqrt(reserve)
            costs[:,bit]=np.rint(effort*self.COST_SCALE).astype(np.uint8)
        return costs.tobytes()

    def _uphill_edges(self, angle):
        """Loading-only height gates, independent of live destructible cells."""
        nodes=np.arange(self.nx*self.nz)
        z,x=np.divmod(nodes,self.nx)
        height=self.heights.ravel()
        masks=np.zeros(len(nodes),dtype=np.uint8)
        limit=math.tan(angle)*self.cell
        for bit,(dx,dz,length) in enumerate(self.NEIGHBOURS):
            xx,zz=x+dx,z+dz
            valid=(xx>=0)&(xx<self.nx)&(zz>=0)&(zz<self.nz)
            xx=np.clip(xx,0,self.nx-1);zz=np.clip(zz,0,self.nz-1)
            target=zz*self.nx+xx
            allowed=valid&(height[target]-height[nodes]<=limit*length)
            if dx and dz:
                horizontal=z*self.nx+xx;vertical=zz*self.nx+x
                allowed &= ((height[horizontal]-height[nodes]<=limit)
                    &(height[vertical]-height[nodes]<=limit)
                    &(height[target]-height[horizontal]<=limit)
                    &(height[target]-height[vertical]<=limit))
            masks |= allowed.astype(np.uint8)<<bit
        masks.flags.writeable=False
        return masks

    def point(self, node):
        z,x=divmod(node,self.nx)
        return (self.bounds[0]+(x+.5)*self.cell,float(self.heights[z,x]),
                self.bounds[1]+(z+.5)*self.cell)

    def node(self, position):
        x = math.floor((position[0] - self.bounds[0]) * self._inv_cell)
        z = math.floor((position[2] - self.bounds[1]) * self._inv_cell)
        return z * self.nx + x if 0 <= x < self.nx and 0 <= z < self.nz else None

    def has_exit(self, node, *, toward=None, actor=None):
        """Require a real edge and, during recovery, the intended ground."""
        mask = self._edges_mv[node]
        if not mask:
            return False
        if toward is None:
            # nearest() can move a single-exit start to a different bank.
            # Waiting for that route on a disconnected patch cannot work.
            if actor is None or mask & (mask - 1):
                return True
            search = self.searches.get(actor.entity_id)
            return (search is None or search.generation != self.generation
                    or self._component[node] == self._component[search.start]
                    or self.nearest(actor.pose.position, blocked=search.blocked) != search.start)
        target = self.node(toward)
        return target is not None and bool(self._component[node] == self._component[target])

    def nearest(self, position, rings=6, *, blocked=(), component=0):
        node = self.node(position)
        if node is None:
            return None
        nx, nz = self.nx, self.nz
        z, x = divmod(node, nx)
        edges_mv = self._edges_mv
        walkable_mv = self._walkable_mv
        comp = self._component
        prefer_multi = self._component_sizes.get(self._main_component, 0) >= 1000
        # The current cell is the only candidate on ring zero. Keep the
        # fallback search for single exits, temporary bans and other banks.
        if rings >= 0 and walkable_mv[node] and node not in blocked:
            mask = edges_mv[node]
            if (int(comp[node]) == component if component else not prefer_multi or mask & (mask - 1)):
                return node
        bx0, bz0 = self.bounds[0], self.bounds[1]
        cell = self.cell
        px, pz = position[0], position[2]
        has_blocked = bool(blocked)
        fallback = None
        for r in range(rings + 1):
            best = None
            for dz in range(-r, r + 1):
                zz = z + dz
                if not (0 <= zz < nz):
                    continue
                row_off = zz * nx
                abs_dz = -dz if dz < 0 else dz
                cz = bz0 + (zz + .5) * cell
                dz_sq = (cz - pz) ** 2
                for dx in range(-r, r + 1):
                    if (dx if dx >= 0 else -dx) != r and abs_dz != r:
                        continue
                    xx = x + dx
                    if 0 <= xx < nx:
                        candidate = row_off + xx
                        if not walkable_mv[candidate]:
                            continue
                        if has_blocked and candidate in blocked:
                            continue
                        mask = edges_mv[candidate]
                        cx = bx0 + (xx + .5) * cell
                        rank = ((cx - px) ** 2 + dz_sq, candidate)
                        if component:
                            if int(comp[candidate]) == component:
                                if best is None or rank < best:
                                    best = rank
                            elif fallback is None or rank < fallback:
                                fallback = rank
                        elif (not prefer_multi) or (mask & (mask - 1)):
                            if best is None or rank < best:
                                best = rank
                        elif mask and (fallback is None or rank < fallback):
                            fallback = rank
                        elif fallback is None:
                            fallback = (math.inf, candidate)
            if best is not None:
                return best[1]
        return fallback[1] if fallback is not None else None

    def traversable(self, a, b, *, blocked=(), climb_edges=None):
        nx = self.nx
        az, ax = divmod(a, nx)
        bz, bx = divmod(b, nx)
        ddx, ddz = bx - ax, bz - az
        if ddx < -1 or ddx > 1 or ddz < -1 or ddz > 1 or (ddx == 0 and ddz == 0):
            return False
        if blocked:
            if a in blocked or b in blocked:
                return False
            if ddx and ddz and (az * nx + bx in blocked or bz * nx + ax in blocked):
                return False
        if not self._walkable_mv[b]:
            return False
        if ddx and ddz and (not self._walkable_mv[az * nx + bx] or not self._walkable_mv[bz * nx + ax]):
            return False
        bit = self._DIRECTION_BITS[(ddx, ddz)]
        if climb_edges is not None and not (int(climb_edges[a]) & bit):
            return False
        if self._walkable_mv[a]:
            return bool(self._edges_mv[a] & bit)
        limit = self._slope_limit
        if ddx and ddz:
            if not self._walkable_mv[az * nx + bx] or not self._walkable_mv[bz * nx + ax]:
                return False
            h_aa = float(self.heights[az, ax])
            h_ab = float(self.heights[az, bx])
            h_ba = float(self.heights[bz, ax])
            h_bb = float(self.heights[bz, bx])
            if (abs(h_ab - h_aa) > limit or abs(h_ba - h_aa) > limit or
                    abs(h_bb - h_ab) > limit or abs(h_bb - h_ba) > limit):
                return False
            return abs(h_bb - h_aa) <= limit * math.SQRT2
        return abs(float(self.heights[bz, bx]) - float(self.heights[az, ax])) <= limit

    def clear(self, start, end, *, blocked=(), climb_edges=None, launch_costs=None):
        """Supercover via adjacent grid transitions, including corner gates."""
        return self._segment_effort(start, end, blocked=blocked, climb_edges=climb_edges,
                                    launch_costs=launch_costs) is not None

    def _segment_effort(self, start, end, *, blocked=(), climb_edges=None, climb_costs=None,
                        allow_blocked_start=False, launch_costs=None):
        """Validate one short corridor and optionally count its tabled effort."""
        sx, sz = start[0], start[2]
        ex, ez = end[0], end[2]
        ddx_total = ex - sx
        ddz_total = ez - sz
        distance = math.hypot(ddx_total, ddz_total)
        count = max(1, math.ceil(distance / (self.cell * .25)))
        nx = self.nx
        nz = self.nz
        bx0, bz0 = self.bounds[0], self.bounds[1]
        inv_cell = self._inv_cell
        floor = math.floor
        walkable_mv = self._walkable_mv
        edges_mv = self._edges_mv
        px = floor((sx - bx0) * inv_cell)
        pz = floor((sz - bz0) * inv_cell)
        if not (0 <= px < nx and 0 <= pz < nz):
            return None
        previous = pz * nx + px
        if not walkable_mv[previous]:
            return None
        has_blocked = bool(blocked)
        escaping = allow_blocked_start and has_blocked and previous in blocked
        if has_blocked and previous in blocked and not escaping:
            return None
        if escaping:
            tx = floor((ex - bx0) * inv_cell)
            tz = floor((ez - bz0) * inv_cell)
            if not (0 <= tx < nx and 0 <= tz < nz):
                return None
            if tz * nx + tx in blocked:
                return None
        effort = 0.
        if climb_costs is not None:
            direction = (1 if ddx_total > 0 else -1 if ddx_total < 0 else 0,
                         1 if ddz_total > 0 else -1 if ddz_total < 0 else 0)
            bit_idx = self._DIRECTION_INDEX[direction] if distance else 0
            sample = distance / count / self.COST_SCALE
        dir_bits = self._DIRECTION_BITS
        dir_idx = self._DIRECTION_INDEX
        step_x = ddx_total / count
        step_z = ddz_total / count
        prev_x, prev_z = px, pz
        for i in range(1, count + 1):
            cx = floor((sx + step_x * i - bx0) * inv_cell)
            cz = floor((sz + step_z * i - bz0) * inv_cell)
            if not (0 <= cx < nx and 0 <= cz < nz):
                return None
            node = cz * nx + cx
            if node != previous:
                dx = cx - prev_x
                dz = cz - prev_z
                if dx < -1 or dx > 1 or dz < -1 or dz > 1:
                    return None
                if has_blocked and not escaping:
                    if previous in blocked or node in blocked:
                        return None
                    if dx and dz and (prev_z * nx + cx in blocked or cz * nx + prev_x in blocked):
                        return None
                if not walkable_mv[node]:
                    return None
                if dx and dz and (not walkable_mv[prev_z * nx + cx] or not walkable_mv[cz * nx + prev_x]):
                    return None
                bit = dir_bits[(dx, dz)]
                if not (edges_mv[previous] & bit):
                    return None
                if climb_edges is not None and not (int(climb_edges[previous]) & bit):
                    return None
                if launch_costs is not None:
                    if launch_costs[previous * 8 + dir_idx[(dx, dz)]] == 255:
                        return None
                if escaping and node not in blocked:
                    escaping = False
                prev_x, prev_z = cx, cz
            if climb_costs is not None:
                effort += sample * climb_costs[previous * 8 + bit_idx]
            previous = node
        return effort

    def _blocked_snapshot(self, nodes):
        """Bound input work as well as the per-NPC learned exclusion set."""
        try:iterator=iter(nodes)
        except TypeError:raise ValueError('Invalid learned navigation cells') from None
        result=set()
        for count,node in enumerate(iterator):
            if count>=self.MAX_BLOCKED_NODES:
                raise ValueError('Too many learned navigation cells')
            if type(node) is not int or not 0<=node<self.nx*self.nz:
                raise ValueError('Invalid learned navigation cell')
            result.add(node)
        return frozenset(result)

    def request(self, entity, start, goal, *, blocked=(), restart=False):
        """Plan around one NPC's bounded snapshot; expiry belongs to its AI.

        Explicit restart reconnects from the live position to a compatible tail.
        """
        grid = self.for_actor(entity)
        if grid is not self:
            return grid.request(entity, start, goal, blocked=blocked, restart=restart)
        blocked=self._blocked_snapshot(blocked)
        a=self.nearest(start,blocked=blocked)
        start_comp=int(self._component[a]) if a is not None else 0
        b=self.nearest(goal,blocked=blocked)
        if b is not None and start_comp and int(self._component[b]) != start_comp:
            b_comp = int(self._component[b])
            main_size = self._component_sizes.get(self._main_component, 0)
            if main_size >= 1000 and self._component_sizes.get(b_comp, 0) < min(500, main_size // 4):
                b = self.nearest(goal, rings=12, blocked=blocked, component=start_comp)
        if a is None or b is None or (start_comp and int(self._component[b]) != start_comp and self._component_sizes.get(self._main_component, 0) >= 1000):
            self.cancel(entity)
            return None
        climb_edges=self.actor_climb_edges.get(entity)
        climb_costs=self.actor_climb_costs.get(entity)
        old=self.searches.get(entity)
        if (not restart and old is not None and old.goal==b and old.generation==self.generation
                and old.blocked==blocked and old.climb_edges is climb_edges
                and old.climb_costs is climb_costs):
            return old
        fields = self._landmark_fields.get(climb_costs, ())
        if self._shared_landmarks:
            # Uphill multipliers can only increase the cost of the same edges.
            fields = self._landmark_fields.get(None, ())
        terms=tuple((forward,reverse,forward[b],reverse[b]) for forward,reverse in fields)
        search=Search(a,b,self.generation,[(self._estimate(a,b,terms),0.,a)],{a:0.},
                      blocked=blocked,climb_edges=climb_edges,climb_costs=climb_costs,
                      landmark_terms=terms, actor_id=entity)
        previous_tail=None
        if (old is not None and old.goal==b and old.route is not None
                and old.climb_edges is climb_edges and old.climb_costs is climb_costs):
            # Keep driving the valid completed route while optimising it.
            # A new Search owns all mutable reconstruction state; clearing
            # the old reverse_index would also corrupt its immutable Route.
            fallback=old.route
            if (old.previous_route is not None and old.previous_route.path
                    and old.previous_route.path[-1]==b):
                fallback=old.previous_route
            # At most32 indexed probes, never a whole-path scan in a tick.
            if (fallback.path and fallback.path[-1]==b
                    and not any(node in fallback.reverse_index for node in blocked)):
                if restart:
                    # The caller could not join this route. Reconnect through
                    # budgeted A*, without advertising it as a drivable path.
                    # Learned corner bans need a fresh search, not a reused tail.
                    if not blocked:previous_tail=fallback
                else:
                    search.route=fallback
                    search.path=fallback.path
        elif (old is not None and old.goal!=b and old.climb_edges is climb_edges
                and old.climb_costs is climb_costs):
            # A new task can use a short part of the old course while A* runs.
            # Its endpoint stays distinct and every interim join is validated.
            search.previous_route=old.route if old.route is not None else old.previous_route
        # Capture one immutable tail for this search. Switching tails while
        # reconstructing an existing parent chain could introduce a cycle.
        cached=self.routes.get(b)
        # A cached tail is a valid compatible route, not an optimality proof.
        search.reuse=previous_tail
        if (search.reuse is None and not blocked and climb_edges is None and cached is not None
                and cached.path and cached.path[-1]==b and cached.generation==self.generation
                and cached.cost_policy is climb_costs):
            search.reuse=cached
        search.native = native_navigation.begin(self, search)
        if old is not None:
            old.release()
        self.searches[entity]=search
        if entity not in self.queue:self.queue.append(entity)
        self.stats['requests']+=1
        return search

    def cancel(self, entity):
        search = self.searches.pop(entity, None)
        if search is not None:
            search.release()
        try:self.queue.remove(entity)
        except ValueError:pass

    def heuristic(self, a, b):
        az,ax=divmod(a,self.nx);bz,bx=divmod(b,self.nx)
        dx,dz=abs(ax-bx),abs(az-bz)
        return dx + _OCTILE_INCREMENT * dz if dx >= dz else dz + _OCTILE_INCREMENT * dx

    def _estimate(self, node, goal, terms=()):
        value=self.heuristic(node,goal)
        for forward,reverse,from_goal,to_goal in terms:
            from_node=forward[node]
            if from_goal!=self.LANDMARK_INFINITY and from_node!=self.LANDMARK_INFINITY:
                value=max(value,(from_goal-from_node)/self.LANDMARK_SCALE)
            to_node=reverse[node]
            if to_goal!=self.LANDMARK_INFINITY and to_node!=self.LANDMARK_INFINITY:
                value=max(value,(to_node-to_goal)/self.LANDMARK_SCALE)
        return value

    def _expand(self, s, count):
        """Reference backend when the native route ABI is unavailable."""
        for used in range(count):
            if not s.frontier:
                return used, native_navigation.Frontier.EXHAUSTED
            _, cost, node = heapq.heappop(s.frontier)
            if cost != s.costs[node]:
                continue
            if node == s.goal or s.reuse is not None and node in s.reuse.reverse_index:
                return used + 1, node
            mask=int(self._edges[node])
            if s.climb_edges is not None:mask &= int(s.climb_edges[node])
            blocked, climb_costs, costs = s.blocked, s.climb_costs, s.costs
            for bit in _DIRECTIONS_BY_MASK[mask]:
                dx, row_offset, length = self._search_directions[bit]
                other=node+self._offsets[bit]
                if blocked and (other in blocked or dx and row_offset and
                        (node+dx in blocked or node+row_offset in blocked)):
                    continue
                multiplier=climb_costs[node*8+bit]/self.COST_SCALE if climb_costs is not None else 1.
                new=cost+length*multiplier
                previous = costs.get(other)
                if previous is None:
                    if len(costs)>=self.MAX_SEARCH_NODES:continue
                elif new>=previous:
                    continue
                costs[other]=new;s.parents[other]=node
                h = (self._estimate(other, s.goal, s.landmark_terms) if s.landmark_terms
                     else self.heuristic(other, s.goal))
                heapq.heappush(s.frontier,(new+h,new,other))
        return count, native_navigation.Frontier.PENDING

    def step(self, budget=EXPANSIONS_PER_STEP):
        expanded=work=0
        quantum = 32
        current_entity = None
        current_used = 0
        # Count heap pops too: stale entries must not evade the frame budget.
        while self.queue and work<budget:
            entity=self.queue.popleft();s=self.searches.get(entity)
            if entity != current_entity:
                current_entity = entity
                current_used = 0
            if s is None or s.done:continue
            grid = self.for_actor(entity)
            if s.generation != grid.generation:
                # Leave a completed fallback available until the director
                # requests a fresh search from the vehicle's live position.
                continue
            if s.tracing:
                # Reconstruct/cache one vertex per work unit. Long paths do
                # not add an unbudgeted Python loop to their completion tick.
                work+=1;current_used+=1;self.stats['path_work']+=1
                if len(s.nodes_back)>=self.MAX_PATH_NODES:
                    s.done=True;s.tracing=False;s.reuse=None
                    s.release()
                    s.nodes_back.clear();s.points_back.clear();s.remaining_back.clear();s.reverse_index.clear()
                    s.effort_back.clear()
                    self.stats['failed']+=1
                    continue
                if s.tail_at>s.tail_stop:
                    node=s.reuse.path[s.tail_at]
                    point=s.reuse.points[s.tail_at]
                    remaining=s.reuse.remaining[s.tail_at]
                    effort=s.reuse.effort_remaining[s.tail_at] if s.climb_costs is not None else 0.
                    s.tail_at-=1
                else:
                    node=s.trace_node;point=self.point(node)
                    distance=(math.hypot(point[0]-s.points_back[-1][0],point[2]-s.points_back[-1][2])
                              if s.points_back else 0.)
                    remaining=s.remaining_back[-1]+distance if s.points_back else 0.
                    effort=0.
                    if s.climb_costs is not None and s.nodes_back:
                        az,ax=divmod(node,self.nx);bz,bx=divmod(s.nodes_back[-1],self.nx)
                        bit=self._DIRECTION_INDEX[(bx-ax,bz-az)]
                        effort=s.effort_back[-1]+distance*s.climb_costs[node*8+bit]/self.COST_SCALE
                    s.trace_node = (s.native.parent(node) if s.native is not None
                                    else s.parents.get(node))
                s.reverse_index[node]=len(s.nodes_back)
                s.nodes_back.append(node);s.points_back.append(point);s.remaining_back.append(remaining)
                if s.climb_costs is not None:s.effort_back.append(effort)
                if node==s.start:
                    s.path=tuple(reversed(s.nodes_back))
                    # The vehicle may have travelled far along the old
                    # detour while this shortcut was being searched. Retire
                    # that one useful fallback only after a successful join.
                    if s.route is not None:s.previous_route=s.route
                    s.route=Route(s.path,tuple(reversed(s.points_back)),tuple(reversed(s.remaining_back)),
                        s.reverse_index,s.generation,s.climb_costs,tuple(reversed(s.effort_back)))
                    s.done=True;s.tracing=False;s.reuse=None
                    s.release()
                    s.nodes_back.clear();s.points_back.clear();s.remaining_back.clear()
                    s.effort_back.clear()
                    grid.routes[s.goal] = s.route
                    grid.routes.move_to_end(s.goal)
                    if len(grid.routes) > self.MAX_CACHED_ROUTES:
                        grid.routes.popitem(last=False)
                    self.stats['completed']+=1
                elif current_used < quantum:
                    self.queue.appendleft(entity)
                else:
                    self.queue.append(entity)
                continue
            # Bound a native call by this actor's fair share of heap pops.
            # An uncontended search may consume the remaining frame budget.
            count = min(budget - work, self.MAX_SEARCH_NODES - s.expanded)
            if self.queue:
                count = min(count, quantum - current_used)
            if count <= 0:
                used, node = 0, native_navigation.Frontier.EXHAUSTED
            elif s.native is not None:
                used, node = s.native.advance(count)
                self.stats['native_expanded'] += used
            else:
                used, node = grid._expand(s, count)
            expanded += used
            work += used
            current_used += used
            s.expanded += used
            if node == native_navigation.Frontier.EXHAUSTED:
                s.done = True
                s.release()
                self.stats['failed'] += 1
                continue
            if node >= 0:
                s.tracing = True
                s.trace_node = node
                if node != s.goal:
                    s.tail_at = len(s.reuse.path) - 1
                    s.tail_stop = s.tail_at - s.reuse.reverse_index[node]
                    self.stats['reused'] += 1
            if current_used < quantum:
                self.queue.appendleft(entity)
            else:
                self.queue.append(entity)
        self.stats['expanded']+=expanded
        self.stats['max_expanded_per_step']=max(self.stats['max_expanded_per_step'],expanded)
        self.stats['max_work_per_step']=max(self.stats['max_work_per_step'],work)
        if work < budget:
            for grid in (self, *self._children):
                if grid._landmark_builder is not None:
                    try:
                        next(grid._landmark_builder)
                    except StopIteration:
                        grid._landmark_builder = None
                    break
        return work

    def _nearest_route_index(self, route, position):
        node=self.node(position)
        if node is None:return None
        z,x=divmod(node,self.nx);best=None
        # A route point is a cell centre. Once the closest candidate lies
        # inside the distance to all unvisited rings, it is the exact nearest
        # point (including the original first-index tie break).
        nx, nz = self.nx, self.nz
        lookup = route.reverse_index.get
        for r, offsets in enumerate(self._JOIN_OFFSETS):
            probes = 0
            for dx, dz in offsets:
                xx, zz = x + dx, z + dz
                if not (0 <= xx < nx and 0 <= zz < nz):
                    continue
                probes += 1
                reverse = lookup(zz * nx + xx)
                if reverse is None:
                    continue
                index = len(route.path) - 1 - reverse
                point = route.points[index]
                rank = ((position[0] - point[0])**2 + (position[2] - point[2])**2, index)
                if best is None or rank < best:
                    best = rank
            self.stats['waypoint_probes'] += probes
            left=self.bounds[0]+(x-r-.5)*self.cell
            right=self.bounds[0]+(x+r+1.5)*self.cell
            low=self.bounds[1]+(z-r-.5)*self.cell
            high=self.bounds[1]+(z+r+1.5)*self.cell
            distance=min(position[0]-left,right-position[0],position[2]-low,high-position[2])
            if best is not None and best[0]<distance*distance:return best[1]
        return None

    def waypoint(self, search, position, speed):
        if not search or search.done and not search.path:return None
        grid = self.for_actor(search.actor_id)
        if grid is not self:
            return grid.waypoint(search, position, speed)
        if search.path:
            following=self._route_waypoint(search.route,position,speed,
                blocked=search.blocked,climb_edges=search.climb_edges,climb_costs=search.climb_costs)
            if following is not None:
                search.previous_route=None
                return following
        if search.previous_route is not None:
            following=self._route_waypoint(search.previous_route,position,speed,
                blocked=search.blocked,climb_edges=search.climb_edges,climb_costs=search.climb_costs)
            if following is None:return None
            if search.previous_route.path[-1]!=search.goal:
                point,_=following
                goal=self.point(search.goal)
                distance=math.hypot(goal[0]-position[0],goal[2]-position[2])
                after=math.hypot(goal[0]-point[0],goal[2]-point[2])
                if after>=distance-1e-6:return None
                # The old endpoint can be nearby while the new task is far.
                # Brake against the new horizontal range during this handoff.
                return point,distance
            return following
        return None

    def _reachable_route_join(self, route, position, rejected, *, blocked=(),
                              climb_edges=None, climb_costs=None):
        """Try nearby route cells only after the closest join is obstructed."""
        node=self.node(position)
        z,x=divmod(node,self.nx)
        candidates=[]
        for zz in range(max(0,z-self.JOIN_RINGS),min(self.nz,z+self.JOIN_RINGS+1)):
            for xx in range(max(0,x-self.JOIN_RINGS),min(self.nx,x+self.JOIN_RINGS+1)):
                self.stats['waypoint_probes']+=1
                reverse=route.reverse_index.get(zz*self.nx+xx)
                if reverse is None:continue
                index=len(route.path)-1-reverse
                if index==rejected:continue
                point=route.points[index]
                distance2=(position[0]-point[0])**2+(position[2]-point[2])**2
                candidates.append((distance2,index))
        for _,index in sorted(candidates)[:self.MAX_ROUTE_JOIN_CHECKS]:
            effort=self._segment_effort(position,route.points[index],blocked=blocked,
                climb_edges=climb_edges,climb_costs=climb_costs,allow_blocked_start=True)
            if effort is not None:return index,effort
        return None

    @staticmethod
    def _funnel_corner(position, points, first, last):
        """First taut corner through ordered cell portals, relative to the live hull."""
        x, _, z = position
        left = right = None
        a, _, b = points[first]
        for i in range(first + 1, last + 2):
            # Two adjacent cells form one portal. For a diagonal the side
            # cells are already gated by the edge mask. Inset the endpoints
            # from the outer corners and close the funnel at the destination.
            c, _, d = points[i] if i <= last else points[last]
            mx, mz = .5 * (a + c) - x, .5 * (b + d) - z
            dx, dz = .4 * (c - a), .4 * (d - b)
            a, b = c, d
            lx, lz = mx - dz, mz + dx
            rx, rz = mx + dz, mz - dx
            if left is not None:
                if left[0] * rz > left[1] * rx:
                    return x + left[0], z + left[1]
                if right[0] * lz < right[1] * lx:
                    return x + right[0], z + right[1]
            if left is None or left[0] * lz < left[1] * lx:
                left = lx, lz
            if right is None or right[0] * rz > right[1] * rx:
                right = rx, rz
        return None

    def _smooth_bend(self, route, position, nearest, target, budget, blocked, climb_edges, climb_costs):
        corner = self._funnel_corner(position, route.points, nearest, target)
        if corner is None:
            return None
        x, z = corner
        end = route.points[target]
        approach = math.hypot(x - position[0], z - position[2])
        distance = approach + math.hypot(x - end[0], z - end[2])
        previous = route.points[target - 1]
        via = (math.hypot(previous[0] - position[0], previous[2] - position[2])
               + math.hypot(previous[0] - end[0], previous[2] - end[2]))
        if approach < self.cell or distance >= via - 1e-6:
            return None
        node = self.node((x, 0., z))
        if node is None:
            return None
        point = (x, self.point(node)[1], z)
        for start, finish in ((position, point), (point, end)):
            cost = self._segment_effort(start, finish, blocked=blocked,
                                        climb_edges=climb_edges, climb_costs=climb_costs)
            if cost is None or cost > budget + 1e-6:
                return None
            budget -= cost
        return point, distance + route.remaining[target]

    def _route_waypoint(self, route, position, speed, *, blocked=(), climb_edges=None, climb_costs=None):
        points=route.points
        if self.node(position) in blocked:
            # Complete the selected nearby exit before looking farther along
            # the route. A shortcut across the initial ban can retry the slope.
            entry=points[0]
            distance=math.hypot(entry[0]-position[0],entry[2]-position[2])
            if route.path[0] in blocked or distance>self.cell*self.JOIN_RINGS:return None
            if self._segment_effort(position,entry,blocked=blocked,climb_edges=climb_edges,
                                    allow_blocked_start=True) is None:return None
            if climb_costs is not None and (route.cost_policy is not climb_costs or not route.effort_remaining):
                return None
            return entry,distance+route.remaining[0]
        # Starting index follows actual progress; a blocked segment is never
        # silently skipped after a ram or a recovery moved the vehicle.
        if climb_costs is not None and (route.cost_policy is not climb_costs or not route.effort_remaining):
            return None
        nearest=self._nearest_route_index(route,position)
        if nearest is None:return None
        join=self._segment_effort(position,points[nearest],blocked=blocked,
                                  climb_edges=climb_edges,climb_costs=climb_costs,
                                  allow_blocked_start=True)
        if join is None:
            reachable=self._reachable_route_join(route,position,nearest,blocked=blocked,
                climb_edges=climb_edges,climb_costs=climb_costs)
            if reachable is None:return None
            nearest,join=reachable
        lookahead=max(14.,abs(speed)*1.35)
        index = native_navigation.pull(self, route, position, nearest, join, lookahead,
                                       blocked, climb_edges, climb_costs)
        if index is None:
            index=nearest
            for i in range(nearest+1,min(len(points),nearest+28)):
                effort=self._segment_effort(position,points[i],blocked=blocked,
                                            climb_edges=climb_edges,climb_costs=climb_costs,
                                            allow_blocked_start=True)
                if effort is None:break
                if climb_costs is not None:
                    along=join+route.effort_remaining[nearest]-route.effort_remaining[i]
                    # Always permit the first actual route edge. Off-centre
                    # steering may sample a different local slope direction;
                    # rejecting this edge strands the tank at a cell centre.
                    # Cost only governs shortcuts across subsequent route edges.
                    if i>nearest+1 and effort>along+1e-6:break
                index=i
                if math.hypot(points[i][0]-position[0],points[i][2]-position[2])>=lookahead:break
        remaining=math.hypot(points[index][0]-position[0],points[index][2]-position[2])
        # A visible straight corridor already has its best steering point.
        # Only pull a bend when a cell centre fails inside the lookahead.
        target = index + 1
        if (remaining < lookahead and index > nearest and target < min(len(points), nearest + 28)
                and self.node(position) == route.path[nearest]):
            budget = math.inf if climb_costs is None else (
                join + route.effort_remaining[nearest] - route.effort_remaining[target])
            bend = self._smooth_bend(route, position, nearest, target, budget,
                                     blocked, climb_edges, climb_costs)
            if bend is not None:
                return bend
        remaining+=route.remaining[index]
        return points[index],remaining
