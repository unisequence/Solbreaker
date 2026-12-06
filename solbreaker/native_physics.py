"""Native physics library loader and terrain heightfield packing."""
import ctypes as C
from pathlib import Path
import sys

import numpy as np

from .terrain import MapTerrain

_LIBRARY = None


def height_grid(terrain):
    if not isinstance(terrain, MapTerrain):
        return None
    if getattr(terrain.height, '__func__', None) is not MapTerrain.height:
        return None
    return np.ascontiguousarray(terrain.heights, dtype=np.uint16)


def library_path():
    filename = ('solbreaker_physics_core.dll' if sys.platform == 'win32'
                else 'libsolbreaker_physics_core.so')
    return Path(__file__).resolve().parent / 'native/physics_core' / filename


def load_library():
    global _LIBRARY
    if _LIBRARY is not None:
        return _LIBRARY
    path = library_path()
    try:
        library = C.CDLL(str(path))
    except OSError as error:
        raise RuntimeError(f'Missing native physics library {path}: {error}') from error
    from .unified_physics import UnifiedStepCommand, UnifiedStepResult
    library.solbreaker_unified_abi_sizes.argtypes = ()
    library.solbreaker_unified_abi_sizes.restype = C.c_uint64
    expected = (C.sizeof(UnifiedStepCommand) << 32) | C.sizeof(UnifiedStepResult)
    actual = int(library.solbreaker_unified_abi_sizes())
    if actual != expected:
        raise RuntimeError(
            f'Incompatible native physics ABI in {path}: expected {expected:#x}, got {actual:#x}')
    _LIBRARY = library
    return library
