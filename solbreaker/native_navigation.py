"""Short-lived, arena-scheduled Rust A* searches. No native grid copies."""
from array import array
import ctypes as C
from functools import lru_cache
import weakref

import numpy as np


@lru_cache(maxsize=1)
def _api():
    from .native_physics import load_library
    try:
        lib = load_library()
        create, advance = lib.solbreaker_route_create, lib.solbreaker_route_advance
        parent, destroy = lib.solbreaker_route_parent, lib.solbreaker_route_destroy
    except (RuntimeError, AttributeError):
        # Standalone geometry tests and clients built before this optional ABI.
        return None
    ptr, uint = C.c_void_p, C.c_uint32
    create.argtypes = (uint, uint, uint, uint, uint, ptr, uint, ptr, uint)
    create.restype = ptr
    advance.argtypes = (ptr, uint, C.POINTER(uint), ptr, ptr, C.c_char_p, ptr)
    advance.restype = C.c_int32
    parent.argtypes = (ptr, uint)
    parent.restype = C.c_int32
    destroy.argtypes = (ptr,)
    destroy.restype = None
    return create, advance, parent, destroy


def begin(nav, search):
    api = _api()
    if api is None:
        return None
    n = nav.nx * nav.nz
    climb, costs = search.climb_edges, search.climb_costs
    if (climb is not None and (not isinstance(climb, np.ndarray) or climb.dtype != np.uint8
                               or not climb.flags.c_contiguous or climb.size != n)):
        return None
    if costs is not None and (not isinstance(costs, bytes) or len(costs) != n * 8):
        return None
    fields = [f for term in search.landmark_terms for f in term[:2]]
    if len(fields) > 4 or any(not isinstance(f, array) or f.itemsize != 4 or len(f) != n for f in fields):
        return None
    return Frontier(api, nav, search, fields)


class Frontier:
    """Hold references to the grid buffers while Rust borrows them per slice."""
    PENDING = -1
    EXHAUSTED = -2

    def __init__(self, api, nav, search, fields):
        create, self._step, self._parent, destroy = api
        blocked = array('I', search.blocked)
        tail = array('I', search.reuse.path if search.reuse is not None else ())
        self._grid = nav._edges, search.climb_edges, search.climb_costs, fields
        self._edges = nav._edges.ctypes.data
        self._climb = search.climb_edges.ctypes.data if search.climb_edges is not None else None
        self._fields = (C.c_void_p * 4)(*(f.buffer_info()[0] for f in fields))
        self._used = C.c_uint32()
        self._handle = create(nav.nx, nav.nx * nav.nz, search.start, search.goal, nav.MAX_SEARCH_NODES,
                              *blocked.buffer_info(), *tail.buffer_info())
        if not self._handle:
            raise RuntimeError('Invalid native route request')
        self.close = weakref.finalize(self, destroy, self._handle)

    def advance(self, budget):
        result = self._step(self._handle, budget, C.byref(self._used), self._edges,
                            self._climb, self._grid[2], self._fields)
        if result < self.EXHAUSTED:
            raise RuntimeError('Invalid native route grid')
        return self._used.value, result

    def parent(self, node):
        previous = self._parent(self._handle, node)
        if previous < 0:
            raise RuntimeError('Incomplete native route')
        return previous
