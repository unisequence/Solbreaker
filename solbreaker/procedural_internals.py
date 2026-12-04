"""Procedural internal module volume generator from installed hull/turret collision meshes.

WoT Blitz client assets contain armor meshes and module health/chance metadata,
but not server-side internal module coordinates. This module synthesizes a
plausible, deterministic ``PreparedInternalGeometry`` (engine, fuel tanks,
ammo rack, and XML crew members) directly from each vehicle's actual hull and
turret collision geometry and pivot positions:

- Classical layout (front/mid turret): driver in front hull, ammo stowage under
  the turret ring (plus turret bustle when present), engine in the rear bay,
  and twin fuel tanks flanking the engine.
- Rear-turret layout (detected automatically from ``turret_position``): engine
  and fuel tanks move forward ahead of the fighting compartment, while ammo
  moves under the rear turret.
- Turretless casemates (no turret collision surface): crew and ammo sit inside
  the hull fighting compartment around the gun pivot.
"""
from collections import OrderedDict
import math
from pathlib import Path

import numpy as np

from .dava_scene import active_nodes, geometry, scene, world_vertices
from .internal_geometry import (
    AuthoredProvenance,
    GeometryConfiguration,
    InternalGeometry,
    InternalMesh,
    LOCAL_AUTHORED,
)
from .modules import crew_specs_from_metadata

DEFAULT_PROCEDURAL_FIRE = {
    'source_classification': 'local_sandbox',
    'hp_fraction_per_second': 0.04,
    'module_damage_per_second': 15.0,
    'duration': 8.0,
}

# Vehicles well-known for a forward right-hull fuel tank alongside the driver.
_FRONT_FUEL_HINTS = (
    'T-44', 'T-54', 'T-55', 'T62A', 'Object_140', 'Object_907',
    'Object_430', 'WZ-120', '121', 'Type_59',
)

_PROVENANCE = AuthoredProvenance(
    author='Solbreaker procedural layout',
    tool='solbreaker.procedural_internals',
    tool_version='1.0',
    authored_at='2026-12-04T00:00:00+00:00',
    approximation_notice='Procedurally placed internal module volumes derived from hull/turret collision bounds.',
)


def _box_triangles(x0, y0, z0, x1, y1, z1):
    """Return 12 outward-wound triangles for an axis-aligned box."""
    if x1 <= x0 or y1 <= y0 or z1 <= z0:
        raise ValueError('Degenerate internal module box')
    p000 = (float(x0), float(y0), float(z0))
    p100 = (float(x1), float(y0), float(z0))
    p010 = (float(x0), float(y1), float(z0))
    p110 = (float(x1), float(y1), float(z0))
    p001 = (float(x0), float(y0), float(z1))
    p101 = (float(x1), float(y0), float(z1))
    p011 = (float(x0), float(y1), float(z1))
    p111 = (float(x1), float(y1), float(z1))
    return (
        # +Z front
        (p001, p101, p111), (p001, p111, p011),
        # -Z rear
        (p000, p010, p110), (p000, p110, p100),
        # +X right
        (p100, p110, p111), (p100, p111, p101),
        # -X left
        (p000, p001, p011), (p000, p011, p010),
        # +Y top
        (p010, p011, p111), (p010, p111, p110),
        # -Y bottom
        (p000, p100, p101), (p000, p101, p001),
    )


def _clamp_box(x0, y0, z0, x1, y1, z1, *, min_size=0.18):
    """Ensure every box dimension meets at least ``min_size`` around its center."""
    def fix(lo, hi):
        if hi - lo >= min_size:
            return float(lo), float(hi)
        mid = 0.5 * (lo + hi)
        half = 0.5 * min_size
        return float(mid - half), float(mid + half)

    x0, x1 = fix(x0, x1)
    y0, y1 = fix(y0, y1)
    z0, z1 = fix(z0, z1)
    return x0, y0, z0, x1, y1, z1


def _slice_bounds(points, z0, z1, *, x_inset=0.10, y_inset_low=0.10, y_inset_high=0.10):
    """Compute conservative inner X/Y bounds of hull/turret vertices within [z0, z1]."""
    margin = max(0.15, 0.08 * (z1 - z0))
    mask = (points[:, 2] >= z0 - margin) & (points[:, 2] <= z1 + margin)
    subset = points[mask] if np.count_nonzero(mask) >= 6 else points
    x_lo, x_hi = float(np.percentile(subset[:, 0], 5)), float(np.percentile(subset[:, 0], 95))
    y_lo, y_hi = float(np.percentile(subset[:, 1], 8)), float(np.percentile(subset[:, 1], 92))
    # Shrink slightly inward so volumes sit inside armor plates.
    if x_hi - x_lo > 2.0 * x_inset + 0.25:
        x_lo += x_inset
        x_hi -= x_inset
    if y_hi - y_lo > y_inset_low + y_inset_high + 0.25:
        y_lo += y_inset_low
        y_hi -= y_inset_high
    return x_lo, y_lo, x_hi, y_hi


def _subbox(x_lo, y_lo, z_lo, x_hi, y_hi, z_hi, fx0, fx1, fy0, fy1, fz0=0.0, fz1=1.0, *, min_size=0.18):
    """Construct a box from normalized [0..1] fractions within an enclosing region."""
    wx, wy, wz = x_hi - x_lo, y_hi - y_lo, z_hi - z_lo
    return _clamp_box(
        x_lo + wx * fx0, y_lo + wy * fy0, z_lo + wz * fz0,
        x_lo + wx * fx1, y_lo + wy * fy1, z_lo + wz * fz1,
        min_size=min_size,
    )


def _extract_collision_points(definition):
    """Read raw hull and turret collision vertices in BigWorld anchor-local meters."""
    from .collision import batches, turretless

    sc = scene(Path(str(definition.collision_asset) + '.sc2.dvpl'))
    meshes = geometry(Path(str(definition.collision_asset) + '.scg.dvpl'))
    casemate = turretless(definition, sc['#hierarchy'])
    hull_chunks, turret_chunks = [], []
    hull_name = definition.hull.geometry
    turret_name = definition.turret.geometry
    for node, comps in active_nodes(sc['#hierarchy']):
        name = node['name']
        if name not in (hull_name, turret_name):
            continue
        if casemate and name == turret_name:
            continue
        for batch in batches(comps):
            mesh = meshes[batch['rb.datasource']]
            vertices = world_vertices(mesh.vertices, comps.get('TransformComponent', {}))
            if name == hull_name:
                vertices = vertices + definition.hull_position
                hull_chunks.append(vertices)
            else:
                turret_chunks.append(vertices)
    if not hull_chunks:
        raise ValueError(f'No hull collision vertices for {definition.nation}/{definition.name}')
    hull_pts = np.concatenate(hull_chunks, axis=0)
    turret_pts = np.concatenate(turret_chunks, axis=0) if turret_chunks else None
    return hull_pts, turret_pts


def _crew_mesh_names(metadata):
    """Return damageable crew mesh names matching ``crew_bindings_for_meshes``."""
    specs = crew_specs_from_metadata(metadata)
    counts = {}
    for spec in specs:
        if spec.material is None:
            continue
        counts[spec.holder] = counts.get(spec.holder, 0) + 1
    seen = {}
    names = []
    for spec in specs:
        if spec.material is None:
            continue
        holder = spec.holder
        seen[holder] = seen.get(holder, 0) + 1
        if counts[holder] == 1:
            names.append(f'crew_{holder}')
        elif holder in ('gunner', 'loader') and seen[holder] <= 2:
            names.append(f'crew_{holder}_{seen[holder]}')
    return tuple(names)


def _turret_crew_slots(turret_pts):
    """Anchor-local crew boxes inside a rotating turret."""
    tz0, tz1 = float(turret_pts[:, 2].min()), float(turret_pts[:, 2].max())
    tx0, ty0, tx1, ty1 = _slice_bounds(turret_pts, tz0, tz1, x_inset=0.08, y_inset_low=0.06, y_inset_high=0.08)
    slots = {
        'crew_commander': _subbox(tx0, ty0, tz0, tx1, ty1, tz1, 0.14, 0.44, 0.30, 0.92, 0.22, 0.56, min_size=0.22),
        'crew_gunner': _subbox(tx0, ty0, tz0, tx1, ty1, tz1, 0.14, 0.44, 0.16, 0.78, 0.54, 0.84, min_size=0.22),
        'crew_gunner_1': _subbox(tx0, ty0, tz0, tx1, ty1, tz1, 0.14, 0.44, 0.16, 0.78, 0.54, 0.84, min_size=0.22),
        'crew_gunner_2': _subbox(tx0, ty0, tz0, tx1, ty1, tz1, 0.56, 0.86, 0.16, 0.78, 0.54, 0.84, min_size=0.22),
        'crew_loader': _subbox(tx0, ty0, tz0, tx1, ty1, tz1, 0.56, 0.86, 0.18, 0.82, 0.28, 0.68, min_size=0.22),
        'crew_loader_1': _subbox(tx0, ty0, tz0, tx1, ty1, tz1, 0.56, 0.86, 0.18, 0.82, 0.42, 0.74, min_size=0.22),
        'crew_loader_2': _subbox(tx0, ty0, tz0, tx1, ty1, tz1, 0.56, 0.86, 0.18, 0.82, 0.14, 0.42, min_size=0.22),
    }
    return slots


def _casemate_crew_slots(hull_pts, fight_z0, fight_z1):
    """Hull-anchored crew boxes inside a casemate fighting compartment."""
    fx0, fy0, fx1, fy1 = _slice_bounds(hull_pts, fight_z0, fight_z1)
    return {
        'crew_commander': _subbox(fx0, fy0, fight_z0, fx1, fy1, fight_z1, 0.16, 0.44, 0.36, 0.90, 0.18, 0.52, min_size=0.22),
        'crew_gunner': _subbox(fx0, fy0, fight_z0, fx1, fy1, fight_z1, 0.16, 0.44, 0.24, 0.80, 0.54, 0.86, min_size=0.22),
        'crew_gunner_1': _subbox(fx0, fy0, fight_z0, fx1, fy1, fight_z1, 0.16, 0.44, 0.24, 0.80, 0.54, 0.86, min_size=0.22),
        'crew_gunner_2': _subbox(fx0, fy0, fight_z0, fx1, fy1, fight_z1, 0.56, 0.84, 0.24, 0.80, 0.54, 0.86, min_size=0.22),
        'crew_loader': _subbox(fx0, fy0, fight_z0, fx1, fy1, fight_z1, 0.56, 0.84, 0.24, 0.82, 0.24, 0.66, min_size=0.22),
        'crew_loader_1': _subbox(fx0, fy0, fight_z0, fx1, fy1, fight_z1, 0.56, 0.84, 0.24, 0.82, 0.44, 0.78, min_size=0.22),
        'crew_loader_2': _subbox(fx0, fy0, fight_z0, fx1, fy1, fight_z1, 0.56, 0.84, 0.24, 0.82, 0.12, 0.42, min_size=0.22),
    }


def generate_internal_geometry_from_points(definition, hull_pts, turret_pts, *, crew_names=()):
    """Synthesize a ``PreparedInternalGeometry`` from hull/turret point clouds."""
    hull_pts = np.asarray(hull_pts, dtype=float)
    if hull_pts.ndim != 2 or hull_pts.shape[1] != 3 or len(hull_pts) < 4:
        raise ValueError('Invalid hull point cloud')
    hz0, hz1 = float(hull_pts[:, 2].min()), float(hull_pts[:, 2].max())
    length = max(1.0, hz1 - hz0)
    turret_pos = tuple(float(v) for v in definition.aiming.turret_position)
    gun_pos = tuple(float(v) for v in definition.aiming.gun_position)
    tz_norm = (turret_pos[2] - hz0) / length
    rear_turret = tz_norm < 0.38

    has_turret = False
    if turret_pts is not None:
        turret_pts = np.asarray(turret_pts, dtype=float)
        if turret_pts.ndim == 2 and turret_pts.shape[1] == 3 and len(turret_pts) >= 4:
            tsize = turret_pts.max(axis=0) - turret_pts.min(axis=0)
            has_turret = bool(tsize[0] >= 0.40 and tsize[1] >= 0.25 and tsize[2] >= 0.40)

    meshes = []
    if rear_turret:
        # Engine & fuel in front/mid hull ahead of the rear fighting compartment.
        eng_z0, eng_z1 = hz0 + 0.48 * length, hz0 + 0.80 * length
        ex0, ey0, ex1, ey1 = _slice_bounds(hull_pts, eng_z0, eng_z1)
        engine_box = _subbox(ex0, ey0, eng_z0, ex1, ey1, eng_z1, 0.26, 0.74, 0.10, 0.80)
        fuel_left = _subbox(ex0, ey0, eng_z0, ex1, ey1, eng_z1, 0.04, 0.22, 0.14, 0.74, 0.06, 0.90)
        fuel_right = _subbox(ex0, ey0, eng_z0, ex1, ey1, eng_z1, 0.78, 0.96, 0.14, 0.74, 0.06, 0.90)

        fight_z0, fight_z1 = hz0 + 0.08 * length, hz0 + 0.42 * length
        ax0, ay0, ax1, ay1 = _slice_bounds(hull_pts, fight_z0, fight_z1)
        ammo_left = _subbox(ax0, ay0, fight_z0, ax1, ay1, fight_z1, 0.05, 0.26, 0.14, 0.72, 0.12, 0.88)
        ammo_right = _subbox(ax0, ay0, fight_z0, ax1, ay1, fight_z1, 0.74, 0.95, 0.14, 0.72, 0.12, 0.88)

        drv_z0, drv_z1 = hz0 + 0.80 * length, hz0 + 0.94 * length
        dx0, dy0, dx1, dy1 = _slice_bounds(hull_pts, drv_z0, drv_z1)
        driver_box = _subbox(dx0, dy0, drv_z0, dx1, dy1, drv_z1, 0.18, 0.50, 0.18, 0.82)
    else:
        # Classical layout: rear engine bay, mid fighting compartment, front driver.
        eng_z0, eng_z1 = hz0 + 0.06 * length, hz0 + 0.34 * length
        ex0, ey0, ex1, ey1 = _slice_bounds(hull_pts, eng_z0, eng_z1)
        engine_box = _subbox(ex0, ey0, eng_z0, ex1, ey1, eng_z1, 0.24, 0.76, 0.10, 0.80)
        fuel_left = _subbox(ex0, ey0, eng_z0, ex1, ey1, eng_z1, 0.04, 0.21, 0.14, 0.74, 0.08, 0.92)
        fuel_right = _subbox(ex0, ey0, eng_z0, ex1, ey1, eng_z1, 0.79, 0.96, 0.14, 0.74, 0.08, 0.92)

        # Ammo stowage centered around the turret ring in the hull sides.
        ring_z = max(hz0 + 0.42 * length, min(hz0 + 0.70 * length, turret_pos[2]))
        fight_z0 = max(eng_z1 + 0.04, ring_z - 0.15 * length)
        fight_z1 = min(hz0 + 0.78 * length, ring_z + 0.14 * length)
        if fight_z1 - fight_z0 < 0.35:
            fight_z0, fight_z1 = hz0 + 0.38 * length, hz0 + 0.68 * length
        ax0, ay0, ax1, ay1 = _slice_bounds(hull_pts, fight_z0, fight_z1)
        ammo_left = _subbox(ax0, ay0, fight_z0, ax1, ay1, fight_z1, 0.05, 0.25, 0.14, 0.72, 0.10, 0.90)
        ammo_right = _subbox(ax0, ay0, fight_z0, ax1, ay1, fight_z1, 0.75, 0.95, 0.14, 0.72, 0.10, 0.90)

        drv_z0, drv_z1 = max(fight_z1 + 0.03, hz0 + 0.72 * length), hz0 + 0.91 * length
        if drv_z1 - drv_z0 < 0.28:
            drv_z0, drv_z1 = hz0 + 0.74 * length, hz0 + 0.92 * length
        dx0, dy0, dx1, dy1 = _slice_bounds(hull_pts, drv_z0, drv_z1)
        driver_box = _subbox(dx0, dy0, drv_z0, dx1, dy1, drv_z1, 0.18, 0.50, 0.18, 0.80)

    fuel_tris = _box_triangles(*fuel_left) + _box_triangles(*fuel_right)
    if not rear_turret and any(hint in definition.name for hint in _FRONT_FUEL_HINTS):
        # Iconic Soviet/Chinese medium front-right hull fuel tank next to driver.
        front_fuel = _subbox(dx0, dy0, drv_z0, dx1, dy1, drv_z1, 0.56, 0.92, 0.14, 0.76, 0.08, 0.92)
        fuel_tris = fuel_tris + _box_triangles(*front_fuel)

    meshes.append(InternalMesh('engine', 'hull', _box_triangles(*engine_box)))
    meshes.append(InternalMesh('fuel', 'hull', fuel_tris))
    meshes.append(InternalMesh('ammo', 'hull', _box_triangles(*ammo_left) + _box_triangles(*ammo_right)))

    if has_turret:
        tz0, tz1 = float(turret_pts[:, 2].min()), float(turret_pts[:, 2].max())
        if tz0 < -0.50 and (tz1 - tz0) >= 1.1:
            # Turret bustle ammo rack.
            bx0, by0, bx1, by1 = _slice_bounds(turret_pts, tz0, tz0 + 0.40 * (tz1 - tz0),
                                               x_inset=0.08, y_inset_low=0.08, y_inset_high=0.08)
            bustle = _subbox(bx0, by0, tz0 + 0.08, bx1, by1, tz0 + 0.38 * (tz1 - tz0),
                             0.18, 0.82, 0.16, 0.78)
            meshes.append(InternalMesh('ammo', 'turret', _box_triangles(*bustle)))

    crew_set = tuple(dict.fromkeys(crew_names))
    if crew_set:
        if 'crew_driver' in crew_set:
            meshes.append(InternalMesh('crew_driver', 'hull', _box_triangles(*driver_box)))
        anchor = 'turret' if has_turret else 'hull'
        slots = _turret_crew_slots(turret_pts) if has_turret else _casemate_crew_slots(hull_pts, fight_z0, fight_z1)
        for name in crew_set:
            if name == 'crew_driver' or name not in slots:
                continue
            meshes.append(InternalMesh(name, anchor, _box_triangles(*slots[name])))

    config = GeometryConfiguration.from_definition(definition)
    return InternalGeometry(config, LOCAL_AUTHORED, _PROVENANCE, turret_pos, gun_pos, tuple(meshes)).prepare_volume()


_CACHE = OrderedDict()
_CACHE_LIMIT = 256


def procedural_internal_geometry(game, definition, metadata):
    """Build or fetch the cached procedural internal geometry for a vehicle."""
    config = GeometryConfiguration.from_definition(definition)
    key = (str(Path(game)), config)
    cached = _CACHE.get(key)
    if cached is not None:
        _CACHE.move_to_end(key)
        return cached
    hull_pts, turret_pts = _extract_collision_points(definition)
    crew_names = _crew_mesh_names(metadata)
    model = generate_internal_geometry_from_points(definition, hull_pts, turret_pts, crew_names=crew_names)
    _CACHE[key] = model
    if len(_CACHE) > _CACHE_LIMIT:
        _CACHE.popitem(last=False)
    return model
