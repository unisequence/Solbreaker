"""Shared multi-stage export pipeline for WoT PC -> Blitz vehicles.

Both wheeled (wheeled.py) and tracked (tracked.py) importers compose these
stages and supply only their chassis geometry & track/wheel hardpoint logic.
"""
from __future__ import annotations

from dataclasses import dataclass, replace as _dc_replace
import io
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np

from ..connection import atomic_write
from .. import dvpl
from .bigworld import (
    PackagePool,
    PrimitiveMesh,
    _bw_to_dava_norm,
    _bw_to_dava_pos,
    _connected_triangles,
    _parse_vec3,
    extract_pc_pitch_limits,
    extract_visual_hardpoints,
    load_primitives_from_bytes,
    parse_packed_xml,
)
from .blitz_xml import (
    _materialize_dir,
    build_vehicle_xml,
    register_component,
    register_shell,
    register_tech_tree_entries,
)
from .sc2_patcher import _build_sc2_scg
from .textures import (
    _dxt1_to_bc1_srgb,
    _dxt5nm_force_red,
    _make_bgra_dds,
    _make_pvr_l8,
    _make_solid_dds,
)


@dataclass(frozen=True)
class ShellOverride:
    tag: str
    shell_id: int
    damage: int
    pen100: int
    pen500: int | None = None
    caliber_mm: int | None = None
    damage_devices: int | None = None


@dataclass(frozen=True)
class AltGunSpec:
    gun_id: int
    gun_tag: str
    gun_template: str
    reload_s: float
    aim_s: float
    disp: float
    unlock_xp: int = 100
    custom_shells: tuple[ShellOverride, ...] = ()
    clip: tuple[int, int] | None = None


@dataclass(frozen=True)
class StockSpec:
    chassis_id: int
    chassis_xp: int
    engine_stock_id: int
    engine_top_id: int
    engine_stock_tag: str
    engine_top_tag: str
    engine_power_stock: int
    engine_power_top: int
    engine_xp: int
    gun_id: int
    gun_tag: str
    gun_template: str
    gun_prim: str
    gun_reload_s: float
    gun_aim_s: float
    gun_disp: float
    gun_xp: int
    turret_id: int | None = None
    turret_hp_stock: int | None = None
    turret_vision_stock: int | None = None
    turret_xp: int = 0
    gun_clip: tuple[int, int] | None = None
    gun_pump_reloads: tuple[float, ...] | None = None
    gun_burst: tuple[int, int] | None = None
    gun_max_ammo: int | None = None
    custom_shells: tuple[ShellOverride, ...] = ()


@dataclass
class PcVehicleMeta:
    base_path: str
    pc_xml: ET.Element
    pc_gun: ET.Element
    turret_prim: str
    gun_prim: str
    hull_pos: tuple[float, float, float]
    turret_pos: tuple[float, float, float]
    gun_pos: tuple[float, float, float]
    stock_gun_pos: tuple[float, float, float]
    turret_world: tuple[float, float, float]
    gun_world: tuple[float, float, float]
    stock_gun_world: tuple[float, float, float]
    hull_weight: str
    chassis_weight: str
    turret_weight: str
    carrying_point: str
    has_two_turrets: bool
    stock_turret_prim: str | None
    stock_turret_gun_prim: str | None


def flip_winding(idx: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(idx[:, (0, 2, 1)], dtype='<u2')


def model_stem(model_path: str | None, fallback: str) -> str:
    if not model_path:
        return fallback
    return Path(model_path.strip()).stem


def read_part_primitives(
    pool: PackagePool,
    base_path: str,
    part_name: str,
    lods: tuple[str, ...],
) -> tuple[str, dict[str, PrimitiveMesh]]:
    for lod in lods:
        key = f'{base_path}/normal/{lod}/{part_name}.primitives_processed'
        if pool.exists(key):
            return lod, load_primitives_from_bytes(pool.read(key))
    if part_name.startswith('Gun_'):
        for lod in lods:
            prefix = f'{base_path}/normal/{lod}/Gun_'
            cands = sorted(k for k in pool._index if k.startswith(prefix) and k.endswith('.primitives_processed'))
            if cands:
                return lod, load_primitives_from_bytes(pool.read(cands[-1]))
    raise FileNotFoundError(f'No {part_name}.primitives_processed found under {base_path} for LODs {lods}')


def find_tex_prefix(
    pool: PackagePool,
    base_path: str,
    tex_stem: str,
    part_kind: str,
    *,
    turret_prim: str = 'Turret_01',
) -> str | None:
    if part_kind == 'chassis':
        cands = [f'{base_path}/{tex_stem}_chassis_01', f'{base_path}/{tex_stem}_chassis']
    elif part_kind == 'hull':
        cands = [f'{base_path}/{tex_stem}_hull_01', f'{base_path}/{tex_stem}_hull']
    elif part_kind == 'turret':
        t_idx = turret_prim.split('_')[-1] if '_' in turret_prim else '01'
        cands = [
            f'{base_path}/{tex_stem}_turret_{t_idx}',
            f'{base_path}/{tex_stem}_turret_01',
            f'{base_path}/{tex_stem}_turret_02',
            f'{base_path}/{tex_stem}_turret',
        ]
    elif part_kind == 'gun':
        cands = [f'{base_path}/{tex_stem}_guns', f'{base_path}/{tex_stem}_gun', f'{base_path}/{tex_stem}_gun_01']
    else:
        cands = []
    for c in cands:
        if pool.exists(f'{c}_AM.dds'):
            return c
    return None


def prepare_client_dirs(client_dir: Path, nation: str, nation_dir: str) -> None:
    for rel in (
        f'Data/3d/Tanks/{nation_dir}/images',
        f'Data/3d/Tanks/{nation_dir}/images_pbr',
        f'Data/3d/Tanks/{nation_dir}/CamouflageMasks',
        'Data/3d/Tanks/CollisionMeshes',
        f'Data/3d/Tanks/Parameters/{nation}',
        f'Data/XML/item_defs/vehicles/{nation}',
        f'Data/XML/item_defs/vehicles/{nation}/components',
        'Data/Configs/TechTree',
    ):
        _materialize_dir(client_dir / rel)


def read_pc_vehicle_meta(
    pool: PackagePool,
    nation: str,
    wot_nation: str,
    tag: str,
    stock: StockSpec | None,
    *,
    default_hull_pos: tuple[float, float, float] = (0.0, 1.2, 0.0),
    default_turret_pos: tuple[float, float, float] = (0.0, 0.22, 0.0),
    default_gun_pos: tuple[float, float, float] = (0.0, 0.29, 0.85),
    default_weights: tuple[str, str, str] = ('8131', '3000', '2200'),
    default_carrying: str = '1.26626 1.72671',
) -> PcVehicleMeta:
    base_path = f'vehicles/{wot_nation}/{tag}'
    pc_xml = parse_packed_xml(pool.read(f'scripts/item_defs/vehicles/{nation}/{tag}.xml'), tag)
    pc_chassis = list(pc_xml.find('chassis'))[-1]
    pc_turrets_all = list(pc_xml.find('turrets0'))
    pc_turret = pc_turrets_all[-1]
    pc_gun = list(pc_turret.find('guns'))[-1]
    turret_prim = model_stem(pc_turret.findtext('models/undamaged'), 'Turret_01')
    gun_prim = model_stem(pc_gun.findtext('models/undamaged'), 'Gun_01')
    hull_pos = _parse_vec3(pc_chassis.findtext('hullPosition'), default_hull_pos)
    turret_pos = _parse_vec3(pc_xml.findtext('hull/turretPositions/turret'), default_turret_pos)
    gun_pos = _parse_vec3(pc_turret.findtext('gunPosition'), default_gun_pos)
    hull_weight = pc_xml.findtext('hull/weight') or default_weights[0]
    chassis_weight = pc_chassis.findtext('weight') or default_weights[1]
    turret_weight = pc_turret.findtext('weight') or default_weights[2]
    carrying_point = (pc_chassis.findtext('topRightCarryingPoint') or default_carrying).strip()

    has_two_turrets = (stock is not None and stock.turret_id is not None and len(pc_turrets_all) >= 2)
    stock_turret_prim = None
    stock_turret_gun_prim = None
    stock_gun_pos = gun_pos
    if has_two_turrets:
        pc_stock_turret = pc_turrets_all[0]
        stock_turret_prim = model_stem(pc_stock_turret.findtext('models/undamaged'), 'Turret_01')
        stock_gun_pos = _parse_vec3(pc_stock_turret.findtext('gunPosition'), gun_pos)
        pc_st_gun = list(pc_stock_turret.find('guns'))[0]
        stock_turret_gun_prim = model_stem(pc_st_gun.findtext('models/undamaged'), stock.gun_prim)

    turret_world = tuple(a + b for a, b in zip(hull_pos, turret_pos))
    gun_world = tuple(a + b for a, b in zip(turret_world, gun_pos))
    stock_gun_world = tuple(a + b for a, b in zip(turret_world, stock_gun_pos))
    return PcVehicleMeta(
        base_path=base_path,
        pc_xml=pc_xml,
        pc_gun=pc_gun,
        turret_prim=turret_prim,
        gun_prim=gun_prim,
        hull_pos=hull_pos,
        turret_pos=turret_pos,
        gun_pos=gun_pos,
        stock_gun_pos=stock_gun_pos,
        turret_world=turret_world,
        gun_world=gun_world,
        stock_gun_world=stock_gun_world,
        hull_weight=hull_weight,
        chassis_weight=chassis_weight,
        turret_weight=turret_weight,
        carrying_point=carrying_point,
        has_two_turrets=has_two_turrets,
        stock_turret_prim=stock_turret_prim,
        stock_turret_gun_prim=stock_turret_gun_prim,
    )


def export_pbr_maps(
    pool: PackagePool,
    client_dir: Path,
    nation_dir: str,
    tag: str,
    tex_jobs: list[tuple[str, str | None]],
    *,
    record_ao_fallback: bool = True,
) -> tuple[dict[str, np.ndarray], list[str]]:
    """Export DDS albedo + Blitz PBR BC/NM/RM/MISC + flat mask/camo maps."""
    from PIL import Image

    tex_dir = client_dir / f'Data/3d/Tanks/{nation_dir}/images'
    pbr_dir = client_dir / f'Data/3d/Tanks/{nation_dir}/images_pbr'
    cm_dir = client_dir / f'Data/3d/Tanks/{nation_dir}/CamouflageMasks'

    albedo_rgba: dict[str, np.ndarray] = {}
    fallback_maps: list[str] = []
    hull_camo_l8: np.ndarray | None = None
    for key, pref in tex_jobs:
        if pref is None:
            raise FileNotFoundError(f'No {key} _AM.dds texture found for {tag}')
        am = pool.read(f'{pref}_AM.dds')
        albedo_rgba[key] = np.asarray(Image.open(io.BytesIO(am)).convert('RGBA'), dtype=np.uint8)
        atomic_write(tex_dir / f'{tag}_{key}.dx11.dds.dvpl', dvpl.encode(am), replace_symlink=True)
        atomic_write(pbr_dir / f'{tag}_{key}_BC.dx11.dds.dvpl', dvpl.encode(_dxt1_to_bc1_srgb(am)), replace_symlink=True)

        if pool.exists(f'{pref}_ANM.dds'):
            nm = _dxt5nm_force_red(pool.read(f'{pref}_ANM.dds'))
        else:
            nm = _make_solid_dds(255, 128, 0, 128)
            fallback_maps.append(f'{key}_ANM')
        atomic_write(pbr_dir / f'{tag}_{key}_NM.dx11.dds.dvpl', dvpl.encode(nm), replace_symlink=True)

        if pool.exists(f'{pref}_GMM.dds'):
            gmm = np.asarray(Image.open(io.BytesIO(pool.read(f'{pref}_GMM.dds'))).convert('RGBA'), dtype=np.uint8)
            rm = np.empty_like(gmm)
            rm[:, :, 0] = 255
            rm[:, :, 1] = gmm[:, :, 2]
            rm[:, :, 2] = 0
            rm[:, :, 3] = 255 - gmm[:, :, 0]
            rm_dds = _make_bgra_dds(rm)
        else:
            rm_dds = _make_solid_dds(255, 20, 0, 180)
            fallback_maps.append(f'{key}_GMM')
        atomic_write(pbr_dir / f'{tag}_{key}_RM.dx11.dds.dvpl', dvpl.encode(rm_dds), replace_symlink=True)

        is_paintable = not any(tok in key for tok in ('chassis', 'track'))
        if pool.exists(f'{pref}_AO.dds'):
            ao = np.asarray(Image.open(io.BytesIO(pool.read(f'{pref}_AO.dds'))).convert('RGBA'), dtype=np.uint8)
            misc = np.zeros_like(ao)
            misc[:, :, 0] = 255
            misc[:, :, 3] = ao[:, :, 1]
            misc_dds = _make_bgra_dds(misc)
            # Blitz PBR MASK: R=255, G=map dirt/snow/dust coverage, B=0, A=camouflage paint mask.
            # WoT PC _AO.dds stores camo EXCLUSION mask in R (255 = do not paint, 0 = paint armor);
            # chassis _AO.dds has A=255 which would wash tracks/wheels out white if copied directly,
            # so we use a subtle native-like dirt factor (45 on chassis/track, 25 hull, 15 turret, 0 gun).
            camo_paint = (255 - ao[:, :, 0]).astype(np.uint8)
            dirt_val = (
                45 if key in ('chassis', 'track') else
                25 if key == 'hull' else
                15 if key == 'turret' else
                0
            )
            mask_arr = np.zeros_like(ao)
            mask_arr[:, :, 0] = 255
            mask_arr[:, :, 1] = dirt_val
            mask_arr[:, :, 3] = camo_paint if is_paintable else 0
            mask_dds = _make_bgra_dds(mask_arr)
            if key == 'hull':
                hull_camo_l8 = np.asarray(
                    Image.fromarray(camo_paint, mode='L').resize((256, 256), Image.Resampling.BILINEAR),
                    dtype=np.uint8,
                )
        else:
            misc_dds = _make_solid_dds(255, 0, 0, 255)
            mask_dds = _make_solid_dds(255, 0, 0, 255 if is_paintable else 0)
            if record_ao_fallback:
                fallback_maps.append(f'{key}_AO')
        atomic_write(pbr_dir / f'{tag}_{key}_MISC.dx11.dds.dvpl', dvpl.encode(misc_dds), replace_symlink=True)
        atomic_write(pbr_dir / f'{tag}_{key}_MASK.dx11.dds.dvpl', dvpl.encode(mask_dds), replace_symlink=True)

    atomic_write(pbr_dir / 'F108_EBR_flat_MASK.dx11.dds.dvpl', dvpl.encode(_make_solid_dds(255, 0, 0, 0)), replace_symlink=True)
    atomic_write(pbr_dir / 'F108_EBR_invisible.dx11.dds.dvpl', dvpl.encode(_make_solid_dds(0, 0, 0, 0)), replace_symlink=True)
    camouflage = hull_camo_l8 if hull_camo_l8 is not None else np.full((256, 256), 255, dtype=np.uint8)
    atomic_write(cm_dir / f'{tag}_CM.dx11.pvr.dvpl', dvpl.encode(_make_pvr_l8(camouflage)), replace_symlink=True)
    return albedo_rgba, fallback_maps


def seat_chassis_meshes(
    chassis_meshes: dict[str, PrimitiveMesh],
    target_ymin: float,
    meta: PcVehicleMeta,
) -> None:
    """Shift chassis meshes and hull/turret/gun pivots so wheels/tracks sit flush on ground."""
    chassis_ymin = min(float(m.positions[:, 1].min()) for m in chassis_meshes.values())
    shift_y = target_ymin - chassis_ymin
    if abs(shift_y) <= 1e-4:
        return
    for k, cmesh in list(chassis_meshes.items()):
        shifted = cmesh.positions.copy()
        shifted[:, 1] += shift_y
        chassis_meshes[k] = _dc_replace(cmesh, positions=shifted)
    meta.hull_pos = (meta.hull_pos[0], meta.hull_pos[1] + shift_y, meta.hull_pos[2])
    meta.turret_world = tuple(a + b for a, b in zip(meta.hull_pos, meta.turret_pos))
    meta.gun_world = tuple(a + b for a, b in zip(meta.turret_world, meta.gun_pos))
    meta.stock_gun_world = tuple(a + b for a, b in zip(meta.turret_world, meta.stock_gun_pos))


def add_hull_effect_hardpoints(
    pool: PackagePool,
    base_path: str,
    hull_pos: tuple[float, float, float],
    muzzle_map: dict[str, tuple[float, float, float]],
) -> None:
    """Translate HP_Track_Exhaus_01/02 and HP_Fire_01/02 from WoT PC Hull.visual_processed."""
    hull_hps = extract_visual_hardpoints(pool, base_path, 'Hull', ('lod0', 'lod1', 'lod2', 'lod3'))

    def _to_dava(pt: tuple[float, float, float]) -> tuple[float, float, float]:
        return (
            float(hull_pos[0] + pt[0]),
            float(hull_pos[2] + pt[2]),
            float(hull_pos[1] + pt[1]),
        )

    exhaust_pts = [_to_dava(v) for k, v in sorted(hull_hps.items()) if k.startswith('HP_Track_Exhaus_')]
    if exhaust_pts:
        left_ex = sorted((p for p in exhaust_pts if p[0] < -0.05), key=lambda p: p[1])
        right_ex = sorted((p for p in exhaust_pts if p[0] > 0.05), key=lambda p: p[1])
        if left_ex and right_ex:
            muzzle_map['HP_Track_Exhaus_01'] = left_ex[0]
            muzzle_map['HP_Track_Exhaus_02'] = right_ex[0]
        elif len(exhaust_pts) >= 2:
            muzzle_map['HP_Track_Exhaus_01'] = exhaust_pts[0]
            muzzle_map['HP_Track_Exhaus_02'] = exhaust_pts[1]
        else:
            muzzle_map['HP_Track_Exhaus_01'] = exhaust_pts[0]
            muzzle_map['HP_Track_Exhaus_02'] = exhaust_pts[0]
    if 'HP_Fire_1' in hull_hps:
        muzzle_map['HP_Fire_01'] = _to_dava(hull_hps['HP_Fire_1'])
    if 'HP_Fire_2' in hull_hps:
        muzzle_map['HP_Fire_02'] = _to_dava(hull_hps['HP_Fire_2'])
    elif 'HP_Fire_01' in muzzle_map:
        muzzle_map['HP_Fire_02'] = muzzle_map['HP_Fire_01']


def _compact_submesh(
    pos: np.ndarray,
    nrm: np.ndarray,
    uvs: np.ndarray,
    tris: np.ndarray,
    tan: np.ndarray | None,
    binorm: np.ndarray | None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None]:
    used = np.unique(tris.ravel())
    remap = np.full(len(pos), -1, dtype=np.int32)
    remap[used] = np.arange(len(used), dtype=np.int32)
    return (
        pos[used],
        nrm[used],
        uvs[used],
        remap[tris],
        tan[used] if tan is not None else None,
        binorm[used] if binorm is not None else None,
    )


def _append_collar_plug(
    pos: np.ndarray,
    nrm: np.ndarray,
    uvs: np.ndarray,
    tris: np.ndarray,
    tan: np.ndarray | None,
    binorm: np.ndarray | None,
    *,
    radius: float = 0.52,
    z_lo: float = -0.38,
    z_hi: float = 0.08,
    segments: int = 20,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None]:
    """Append an inner dark cylinder plug under an oscillating turret collar to hide pitch gaps."""
    # Sample UV from the lowest-Z vertex of the oscillating turret (dark rubber boot / underside).
    dark_uv = uvs[int(np.argmin(pos[:, 2]))].copy()
    angles = np.linspace(0.0, 2.0 * np.pi, segments, endpoint=False, dtype=np.float32)
    ca, sa = np.cos(angles), np.sin(angles)
    ring_lo = np.stack([radius * ca, radius * sa, np.full(segments, z_lo, dtype=np.float32)], axis=1)
    ring_hi = np.stack([radius * ca, radius * sa, np.full(segments, z_hi, dtype=np.float32)], axis=1)
    plug_pos = np.concatenate([ring_lo, ring_hi], axis=0)
    plug_nrm = np.concatenate([
        np.stack([ca, sa, np.zeros(segments, dtype=np.float32)], axis=1),
        np.stack([ca, sa, np.zeros(segments, dtype=np.float32)], axis=1),
    ], axis=0)
    plug_uv = np.tile(dark_uv, (2 * segments, 1)).astype(np.float32)
    base = len(pos)
    plug_tris = []
    for i in range(segments):
        j = (i + 1) % segments
        a, b = base + i, base + j
        c, d = base + segments + i, base + segments + j
        plug_tris.append([a, b, d])
        plug_tris.append([a, d, c])
    plug_tris_arr = np.asarray(plug_tris, dtype=tris.dtype)
    new_pos = np.concatenate([pos, plug_pos], axis=0)
    new_nrm = np.concatenate([nrm, plug_nrm], axis=0)
    new_uv = np.concatenate([uvs, plug_uv], axis=0)
    new_tris = np.concatenate([tris, plug_tris_arr], axis=0)
    new_tan = np.concatenate([tan, np.tile(np.array([[1.0, 0.0, 0.0]], dtype=np.float32), (2 * segments, 1))], axis=0) if tan is not None else None
    new_bin = np.concatenate([binorm, np.tile(np.array([[0.0, 0.0, 1.0]], dtype=np.float32), (2 * segments, 1))], axis=0) if binorm is not None else None
    return new_pos, new_nrm, new_uv, new_tris, new_tan, new_bin


def _append_mantlet_plug(
    pos: np.ndarray,
    nrm: np.ndarray,
    uvs: np.ndarray,
    tris: np.ndarray,
    tan: np.ndarray | None,
    binorm: np.ndarray | None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None]:
    """Append an inner dark box plug behind a rigid gun mantlet to seal pitch/canvas-boot gaps."""
    if len(pos) == 0:
        return pos, nrm, uvs, tris, tan, binorm
    dark_uv = uvs[int(np.argmin(pos[:, 2]))].copy()
    x_half = min(0.45, max(0.25, min(abs(float(pos[:, 0].min())), abs(float(pos[:, 0].max()))) - 0.05))
    y_lo, y_hi = -0.18, min(0.32, float(pos[:, 1].max()) - 0.08)
    z_lo = max(-0.24, float(pos[:, 2].min()) + 0.01)
    z_hi = min(0.24, float(pos[:, 2].max()) - 0.05)
    if y_hi <= y_lo or z_hi <= z_lo:
        return pos, nrm, uvs, tris, tan, binorm
    # Axis-aligned closed box with outward normals (DAVA winding).
    corners = np.array([
        [-x_half, y_lo, z_lo], [x_half, y_lo, z_lo], [x_half, y_hi, z_lo], [-x_half, y_hi, z_lo],
        [-x_half, y_lo, z_hi], [x_half, y_lo, z_hi], [x_half, y_hi, z_hi], [-x_half, y_hi, z_hi],
    ], dtype=np.float32)
    faces = [
        ((0, 3, 2, 1), (0.0, 0.0, -1.0)),  # bottom
        ((4, 5, 6, 7), (0.0, 0.0, 1.0)),   # top
        ((0, 4, 7, 3), (-1.0, 0.0, 0.0)),  # left
        ((1, 2, 6, 5), (1.0, 0.0, 0.0)),   # right
        ((3, 7, 6, 2), (0.0, 1.0, 0.0)),   # front
        ((0, 1, 5, 4), (0.0, -1.0, 0.0)),  # back
    ]
    p_list, n_list, t_list = [], [], []
    base = len(pos)
    for (a, b, c, d), fn in faces:
        p_list.extend([corners[a], corners[b], corners[c], corners[d]])
        n_list.extend([fn, fn, fn, fn])
        t_list.append([base, base + 1, base + 2])
        t_list.append([base, base + 2, base + 3])
        base += 4
    plug_pos = np.asarray(p_list, dtype=np.float32)
    plug_nrm = np.asarray(n_list, dtype=np.float32)
    plug_uv = np.tile(dark_uv, (len(plug_pos), 1)).astype(np.float32)
    plug_tris = np.asarray(t_list, dtype=tris.dtype)
    new_pos = np.concatenate([pos, plug_pos], axis=0)
    new_nrm = np.concatenate([nrm, plug_nrm], axis=0)
    new_uv = np.concatenate([uvs, plug_uv], axis=0)
    new_tris = np.concatenate([tris, plug_tris], axis=0)
    new_tan = np.concatenate([tan, np.tile(np.array([[1.0, 0.0, 0.0]], dtype=np.float32), (len(plug_pos), 1))], axis=0) if tan is not None else None
    new_bin = np.concatenate([binorm, np.tile(np.array([[0.0, 0.0, 1.0]], dtype=np.float32), (len(plug_pos), 1))], axis=0) if binorm is not None else None
    return new_pos, new_nrm, new_uv, new_tris, new_tan, new_bin


def _split_gun_mantlet(pos, nrm, uvs, tris, tan, binorm, depth):
    """Separate the moving tubes from the mount and optics on imported guns."""
    barrel = np.zeros(len(tris), dtype=bool)
    for indices in _connected_triangles(pos, tris):
        points = pos[tris[indices].ravel()]
        lo, hi = points.min(axis=0), points.max(axis=0)
        # Some barrel sleeves extend backwards into the mount.
        narrow_tube = hi[0] - lo[0] < .3 and hi[1] > depth + .35
        if lo[1] >= depth or narrow_tube:
            barrel[indices] = True
    if not barrel.any() or barrel.all():
        raise ValueError(f'Could not separate the barrel and mantlet at {depth:.2f} m.')
    return (_compact_submesh(pos, nrm, uvs, tris[barrel], tan, binorm),
            _compact_submesh(pos, nrm, uvs, tris[~barrel], tan, binorm))


def _split_oscillating_gun(
    pos: np.ndarray,
    nrm: np.ndarray,
    uvs: np.ndarray,
    tris: np.ndarray,
    tan: np.ndarray | None,
    binorm: np.ndarray | None,
):
    """Split an oscillating-turret gun mesh into (barrel_submesh, turret_mask_submesh) or None.

    Oscillating turrets (e.g. EBR 75 FL 10, EBR 90 FL 11) put the entire upper turret inside
    Gun_XX in WoT PC. Putting it all in Blitz's gun_XX makes gunRecoil slide the whole turret
    backwards; splitting into gun_XX (barrel) + gun_XX_mask (upper turret) matches native AMX/BatChat.
    """
    if len(tris) == 0:
        return None
    if not (float(pos[:, 1].min()) < -0.5 and float(pos[:, 0].max() - pos[:, 0].min()) > 1.0):
        return None

    q = np.round(pos * 200.0).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    n_u = int(inv.max()) + 1
    parent = list(range(n_u))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    tri_u = inv[tris]
    for a, b, c in tri_u:
        ra, rb, rc = _find(int(a)), _find(int(b)), _find(int(c))
        if ra != rb:
            parent[rb] = ra
        if ra != rc:
            parent[rc] = ra

    comps: dict[int, list[int]] = {}
    for ti, row in enumerate(tri_u):
        comps.setdefault(_find(int(row[0])), []).append(ti)

    barrel_mask = np.zeros(len(tris), dtype=bool)
    for tis in comps.values():
        vp = pos[tris[tis].ravel()]
        y_lo, y_hi = float(vp[:, 1].min()), float(vp[:, 1].max())
        x_abs = float(np.abs(vp[:, 0]).max())
        if y_lo >= 0.85 or (y_hi >= 1.5 and x_abs < 0.35):
            barrel_mask[tis] = True

    if not barrel_mask.any() or barrel_mask.all():
        return None

    barrel = _compact_submesh(pos, nrm, uvs, tris[barrel_mask], tan, binorm)
    mask = _compact_submesh(pos, nrm, uvs, tris[~barrel_mask], tan, binorm)
    mask = _append_collar_plug(*mask)
    return barrel, mask


def _split_double_barrel_gun(
    pos: np.ndarray,
    nrm: np.ndarray,
    uvs: np.ndarray,
    tris: np.ndarray,
    tan: np.ndarray | None,
    binorm: np.ndarray | None,
):
    """Split a twin-barrel gun mesh into (left_barrel, right_barrel, mantlet) or None.

    Connected components extending forward along +Y (y_max > 0.95 m) are barrels/muzzle
    brakes and are partitioned by X-center into left_barrel (gun_XX) and right_barrel
    (gun_XX_mask). Remaining breech/mantlet components stay stationary.
    """
    if len(tris) == 0:
        return None
    keys = np.round(pos * 1000.0).astype(np.int64)
    _, inv = np.unique(keys, axis=0, return_inverse=True)
    n = int(inv.max()) + 1
    parent = list(range(n))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    tri_inv = inv[tris]
    for a, b, c in tri_inv:
        ra, rb, rc = _find(int(a)), _find(int(b)), _find(int(c))
        if ra != rb:
            parent[rb] = ra
        if ra != rc:
            parent[rc] = ra

    comps: dict[int, list[int]] = {}
    for ti, a in enumerate(tri_inv[:, 0]):
        comps.setdefault(_find(int(a)), []).append(ti)

    barrel_comps: list[tuple[float, list[int]]] = []
    mantlet_tris: list[int] = []
    for tlist in comps.values():
        vp = pos[tris[tlist].ravel()]
        y_hi = float(vp[:, 1].max())
        x_span = float(vp[:, 0].max() - vp[:, 0].min())
        if y_hi > 0.95 and x_span < 0.45:
            xc = 0.5 * float(vp[:, 0].min() + vp[:, 0].max())
            barrel_comps.append((xc, tlist))
        else:
            mantlet_tris.extend(tlist)

    if len(barrel_comps) < 2:
        return None
    xs = [xc for xc, _ in barrel_comps]
    x_mid = 0.5 * (min(xs) + max(xs))
    left_tris: list[int] = []
    right_tris: list[int] = []
    for xc, tlist in barrel_comps:
        (left_tris if xc < x_mid else right_tris).extend(tlist)
    if not left_tris or not right_tris:
        return None

    left_sub = _compact_submesh(pos, nrm, uvs, tris[left_tris], tan, binorm)
    right_sub = _compact_submesh(pos, nrm, uvs, tris[right_tris], tan, binorm)
    mantlet_sub = (
        _append_mantlet_plug(*_compact_submesh(pos, nrm, uvs, tris[mantlet_tris], tan, binorm))
        if mantlet_tris else None
    )
    return left_sub, right_sub, mantlet_sub


def _dummy_turret_mesh() -> PrimitiveMesh:
    """Tiny valid hidden pivot mesh for turretless tank destroyers without Turret_01 primitives."""
    s = 0.01
    pos = np.array([
        [0.0, 0.0, 0.0],
        [s, 0.0, 0.0],
        [0.0, s, 0.0],
        [0.0, 0.0, s],
    ], dtype=np.float32)
    nrm = np.array([
        [0.0, 1.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.0, 1.0, 0.0],
    ], dtype=np.float32)
    uv = np.zeros((4, 2), dtype=np.float32)
    tris = np.array([[0, 1, 2], [0, 2, 3], [0, 3, 1], [1, 3, 2]], dtype=np.int32)
    return PrimitiveMesh(positions=pos, normals=nrm, uvs=uv, indices=tris)


def append_upper_body_nodes(
    pool: PackagePool,
    meta: PcVehicleMeta,
    tag: str,
    stock: StockSpec | None,
    albedo_rgba: dict[str, np.ndarray],
    vis_lods: tuple[str, ...],
    vis_nodes: list[dict],
    icon_parts: list,
    *,
    double_barrel: bool = False,
    recoil_mask_depth: float | None = None,
) -> tuple[dict[str, tuple[float, float, float]], bool, bool]:
    """Load hull/turrets/guns, append to vis_nodes & icon_parts, and build muzzle map."""
    _, hull_meshes = read_part_primitives(pool, meta.base_path, 'Hull', vis_lods)
    try:
        _, turret_meshes = read_part_primitives(pool, meta.base_path, meta.turret_prim, vis_lods)
        turret_mesh = next(iter(turret_meshes.values()))
    except FileNotFoundError:
        turret_mesh = _dummy_turret_mesh()
    _, gun_meshes = read_part_primitives(pool, meta.base_path, meta.gun_prim, vis_lods)
    hull_mesh = next(iter(hull_meshes.values()))
    gun_mesh = next(iter(gun_meshes.values()))

    stock_gun_mesh = None
    if stock is not None:
        _, sgun_meshes = read_part_primitives(pool, meta.base_path, stock.gun_prim, vis_lods)
        stock_gun_mesh = next(iter(sgun_meshes.values()))

    stock_turret_mesh = None
    stock_turret_gun_mesh = None
    if meta.has_two_turrets and meta.stock_turret_prim is not None:
        _, sturret_meshes = read_part_primitives(pool, meta.base_path, meta.stock_turret_prim, vis_lods)
        stock_turret_mesh = next(iter(sturret_meshes.values()))
        if meta.stock_turret_gun_prim is not None:
            _, stg_meshes = read_part_primitives(pool, meta.base_path, meta.stock_turret_gun_prim, vis_lods)
            stock_turret_gun_mesh = next(iter(stg_meshes.values()))

    top_turret_node = 'turret_02' if meta.has_two_turrets else 'turret_01'
    vis_part_list = [
        ('hull', hull_mesh, meta.hull_pos, False, 'hull'),
        (top_turret_node, turret_mesh, (0.0, 0.0, 0.0), False, 'turret'),
        ('gun_05', gun_mesh, (0.0, 0.0, 0.0), True, 'gun'),
    ]
    if stock_turret_mesh is not None:
        vis_part_list.append(('turret_01', stock_turret_mesh, (0.0, 0.0, 0.0), False, 'turret_stock'))
    if stock_turret_gun_mesh is not None:
        vis_part_list.append(('gun_02', stock_turret_gun_mesh, (0.0, 0.0, 0.0), True, 'gun'))
    if stock_gun_mesh is not None:
        vis_part_list.append(('gun_03', stock_gun_mesh, (0.0, 0.0, 0.0), True, 'gun'))

    for part_name, mesh, offset, rot180, pkey in vis_part_list:
        p_pos = _bw_to_dava_pos(mesh.positions, offset, rot_y_180=rot180)
        p_nrm = _bw_to_dava_norm(mesh.normals, rot_y_180=rot180)
        p_tan = _bw_to_dava_norm(mesh.tangents, rot_y_180=rot180) if mesh.tangents is not None else None
        p_bin = _bw_to_dava_norm(mesh.binormals, rot_y_180=rot180) if mesh.binormals is not None else None
        p_uvs = mesh.uvs
        p_idx = flip_winding(mesh.indices)
        if double_barrel and part_name in ('gun_05', 'gun_03', 'gun_02'):
            db = _split_double_barrel_gun(p_pos, p_nrm, p_uvs, p_idx, p_tan, p_bin)
            if db is not None:
                left_b, right_b, mantlet_b = db
                # Merge both barrels into gun_XX (recoils together) and keep the mantlet in
                # gun_XX_mask (pitches cleanly with the barrels on all elevation/depression angles).
                lp, ln, lu, li, lt, lb = left_b
                rp, rn, ru, ri, rt, rb = right_b
                bp = np.concatenate([lp, rp], axis=0)
                bn = np.concatenate([ln, rn], axis=0)
                bu = np.concatenate([lu, ru], axis=0)
                bi = np.concatenate([li, ri + len(lp)], axis=0)
                bt = np.concatenate([lt, rt], axis=0) if (lt is not None and rt is not None) else None
                bb = np.concatenate([lb, rb], axis=0) if (lb is not None and rb is not None) else None
                vis_nodes.append({
                    'name': part_name,
                    'positions': bp, 'normals': bn, 'tangents': bt, 'binormals': bb,
                    'uvs': bu, 'indices': bi,
                    'mat_name': f'{tag}_{pkey}_mat',
                    'albedo_tex': f'images/{tag}_{pkey}.tex',
                    'part_key': f'{tag}_{pkey}',
                })
                if mantlet_b is not None:
                    mp, mn, mu, mi, mt, mb = mantlet_b
                    vis_nodes.append({
                        'name': f'{part_name}_mask',
                        'positions': mp, 'normals': mn, 'tangents': mt, 'binormals': mb,
                        'uvs': mu, 'indices': mi,
                        'mat_name': f'{tag}_{pkey}_mat',
                        'albedo_tex': f'images/{tag}_{pkey}.tex',
                        'part_key': f'{tag}_{pkey}',
                    })
                continue
        split = None
        if part_name.startswith('gun_') and recoil_mask_depth is not None:
            split = _split_gun_mantlet(p_pos, p_nrm, p_uvs, p_idx, p_tan, p_bin, recoil_mask_depth)
        elif part_name in ('gun_05', 'gun_03'):
            split = _split_oscillating_gun(p_pos, p_nrm, p_uvs, p_idx, p_tan, p_bin)
        if split is not None:
            barrel, mask = split
            for sub_name, (sp, sn, su, si, st, sb) in ((part_name, barrel), (f'{part_name}_mask', mask)):
                vis_nodes.append({
                    'name': sub_name,
                    'positions': sp, 'normals': sn, 'tangents': st, 'binormals': sb,
                    'uvs': su, 'indices': si,
                    'mat_name': f'{tag}_{pkey}_mat',
                    'albedo_tex': f'images/{tag}_{pkey}.tex',
                    'part_key': f'{tag}_{pkey}',
                })
        else:
            vis_nodes.append({
                'name': part_name,
                'positions': p_pos, 'normals': p_nrm, 'tangents': p_tan, 'binormals': p_bin,
                'uvs': p_uvs, 'indices': p_idx,
                'mat_name': f'{tag}_{pkey}_mat',
                'albedo_tex': f'images/{tag}_{pkey}.tex',
                'part_key': f'{tag}_{pkey}',
            })

    icon_parts.append((_bw_to_dava_pos(hull_mesh.positions, meta.hull_pos), _bw_to_dava_norm(hull_mesh.normals), hull_mesh.uvs, hull_mesh.indices, albedo_rgba['hull']))
    icon_parts.append((_bw_to_dava_pos(turret_mesh.positions, meta.turret_world), _bw_to_dava_norm(turret_mesh.normals), turret_mesh.uvs, turret_mesh.indices, albedo_rgba['turret']))
    icon_parts.append((_bw_to_dava_pos(gun_mesh.positions, meta.gun_world, rot_y_180=True), _bw_to_dava_norm(gun_mesh.normals, rot_y_180=True), gun_mesh.uvs, gun_mesh.indices, albedo_rgba['gun']))

    def _muzzle_tip_local(mesh) -> tuple[float, float, float]:
        pts = _bw_to_dava_pos(mesh.positions, rot_y_180=True)
        y_max = float(pts[:, 1].max())
        tip = pts[pts[:, 1] >= y_max - 0.15]
        if len(tip) == 0:
            tip = pts
        return (float(tip[:, 0].mean()), y_max, float(tip[:, 2].mean()))

    # HP_gunFire_* is attached to gun_XX, which Blitz transforms by turretPosition + gunPosition.
    # Since our exported gun_XX vertices are in gun-local space, HP_gunFire_* must also be in gun-local space.
    muzzle_map: dict[str, tuple[float, float, float]] = {
        'HP_gunFire_05': _muzzle_tip_local(gun_mesh),
    }
    if stock_gun_mesh is not None:
        muzzle_map['HP_gunFire_03'] = _muzzle_tip_local(stock_gun_mesh)
    if stock_turret_gun_mesh is not None:
        muzzle_map['HP_gunFire_02'] = _muzzle_tip_local(stock_turret_gun_mesh)
    return muzzle_map, (stock_gun_mesh is not None), (stock_turret_gun_mesh is not None)


def _trim_collision_outliers(pts: np.ndarray, *, is_turret: bool = False) -> np.ndarray:
    """Clamp thin visual protrusions (radio antennas, AA MGs, mudguards) out of collision meshes."""
    out = pts.copy()
    if len(out) < 16:
        return out
    if is_turret:
        x_lo, x_hi = np.percentile(out[:, 0], [2.0, 98.0])
        y_lo, y_hi = np.percentile(out[:, 1], [3.0, 97.0])
        z_lo = float(np.percentile(out[:, 2], 1.0))
        z_hi = float(np.percentile(out[:, 2], 94.0)) + 0.12
    else:
        x_lo, x_hi = np.percentile(out[:, 0], [1.5, 98.5])
        y_lo, y_hi = np.percentile(out[:, 1], [1.5, 98.5])
        z_lo, z_hi = np.percentile(out[:, 2], [1.0, 98.5])
    out[:, 0] = np.clip(out[:, 0], x_lo, x_hi)
    out[:, 1] = np.clip(out[:, 1], y_lo, y_hi)
    out[:, 2] = np.clip(out[:, 2], z_lo, z_hi)
    return out


def _assign_zone_armor_ids(
    pos: np.ndarray,
    nrm: np.ndarray,
    tris: np.ndarray,
    pc_part: ET.Element | None,
    *,
    is_turret: bool = False,
) -> np.ndarray:
    """Assign Blitz armor_N mat_id per triangle from WoT PC <armor>/<primaryArmor> and face orientation."""
    m = len(tris)
    if m == 0 or pc_part is None:
        return np.ones(m, dtype=np.int32)

    armor_el = pc_part.find('armor')
    armor_vals: dict[int, float] = {}
    if armor_el is not None:
        for ch in armor_el:
            if ch.tag.startswith('armor_'):
                try:
                    aid = int(ch.tag.split('_', 1)[1])
                    val = float((ch.text or '').strip())
                    if val > 0.0:
                        armor_vals[aid] = val
                except (ValueError, IndexError):
                    pass
    if not armor_vals:
        return np.ones(m, dtype=np.int32)

    pa = (pc_part.findtext('primaryArmor') or '').strip().split()
    def _aid(tok: str, default: int) -> int:
        if tok.startswith('armor_'):
            try:
                v = int(tok.split('_', 1)[1])
                if v in armor_vals:
                    return v
            except ValueError:
                pass
        return default if default in armor_vals else next(iter(armor_vals))

    front_id = _aid(pa[0] if len(pa) > 0 else 'armor_1', 1)
    side_id = _aid(pa[1] if len(pa) > 1 else 'armor_3', 3)
    rear_id = _aid(pa[2] if len(pa) > 2 else 'armor_4', 4)
    roof_id = 5 if 5 in armor_vals else side_id
    floor_id = 6 if 6 in armor_vals else rear_id
    if not is_turret and 2 in armor_vals and armor_vals[2] != armor_vals.get(front_id, 0.0):
        # Some USSR hulls (ST-II: 150/180, IS-2-II: 110/155) store the stronger UFP in armor_2
        # and weaker LFP in armor_1. Always put the stronger front plate on UFP and weaker on LFP.
        if armor_vals[2] > armor_vals.get(front_id, 0.0):
            lfp_id = front_id
            front_id = 2
        else:
            lfp_id = 2
    else:
        lfp_id = front_id

    # Average outward vertex normal per triangle in DAVA space (X right, Y fwd, Z up)
    tn = nrm[tris].mean(axis=1)
    lens = np.linalg.norm(tn, axis=1, keepdims=True)
    tn = np.divide(tn, np.maximum(lens, 1e-6))
    tc = pos[tris].mean(axis=1)
    z_lo, z_hi = float(pos[:, 2].min()), float(pos[:, 2].max())
    z_span = max(z_hi - z_lo, 0.1)
    y_mid = 0.5 * (float(pos[:, 1].min()) + float(pos[:, 1].max()))
    lfp_z_cut = z_lo + 0.42 * z_span
    roof_z_cut = z_lo + 0.65 * z_span
    floor_z_cut = z_lo + 0.35 * z_span
    cupola_z_cut = z_lo + 0.78 * z_span

    ids = np.full(m, side_id, dtype=np.int32)
    # Rear faces (-Y)
    ids[tn[:, 1] < -0.35] = rear_id
    # Front faces (+Y), including extreme wedge UFPs (Strv 103 / UDES 03 up to ~82 deg); split UFP/LFP on hull
    wedge_ufp = ((tn[:, 1] > 0.14) & (tc[:, 1] > y_mid) & (tn[:, 2] > 0.5)) if not is_turret else np.zeros(m, dtype=bool)
    front_mask = (tn[:, 1] > 0.28) | wedge_ufp
    ids[front_mask] = front_id
    if not is_turret and lfp_id != front_id:
        ids[front_mask & (tc[:, 2] < lfp_z_cut)] = lfp_id
    # Turret commander's cupola (vertical/sloped hatch walls above the turret roof) is a weakspot.
    if is_turret:
        ids[(tc[:, 2] > cupola_z_cut) & (tn[:, 2] <= 0.92)] = rear_id
    # Only truly flat upper/lower plates count as roof/floor so sloped UFPs stay front armor
    ids[(tn[:, 2] > 0.92) & (tc[:, 2] > roof_z_cut) & ~wedge_ufp] = roof_id
    ids[(tn[:, 2] < -0.90) & (tc[:, 2] < floor_z_cut)] = floor_id
    return ids


def _strip_small_hull_attachments(
    pos: np.ndarray,
    tris: np.ndarray,
    *,
    max_extent: float = 0.65,
) -> np.ndarray:
    """Drop small disconnected decorative sub-meshes (external fuel drums, boxes, lights) from hull collision."""
    if len(tris) == 0:
        return tris
    q = np.round(pos * 200.0).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    n_u = int(inv.max()) + 1
    parent = list(range(n_u))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    tri_u = inv[tris]
    for a, b, c in tri_u:
        ra, rb, rc = _find(int(a)), _find(int(b)), _find(int(c))
        if ra != rb:
            parent[rb] = ra
        if ra != rc:
            parent[rc] = ra

    comps: dict[int, list[int]] = {}
    for ti, row in enumerate(tri_u):
        comps.setdefault(_find(int(row[0])), []).append(ti)
    if len(comps) <= 1:
        return tris

    keep_mask = np.zeros(len(tris), dtype=bool)
    for tis in comps.values():
        vp = pos[tris[tis].ravel()]
        extent = float((vp.max(axis=0) - vp.min(axis=0)).max())
        if extent >= max_extent:
            keep_mask[tis] = True
    if not keep_mask.any():
        return tris
    return tris[keep_mask]


def _decimate_collision_mesh(
    pos: np.ndarray,
    nrm: np.ndarray,
    uvs: np.ndarray,
    tris: np.ndarray,
    max_tris: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Reduce a lod3 collision mesh via 3D vertex clustering to fit native Blitz budget (~30-55 KB SCG)."""
    if len(tris) <= max_tris:
        return pos, nrm, uvs, tris

    def _cluster(cell: float):
        q = np.floor(pos / cell).astype(np.int64)
        _, inv = np.unique(q, axis=0, return_inverse=True)
        ctris = inv[tris]
        keep = (ctris[:, 0] != ctris[:, 1]) & (ctris[:, 1] != ctris[:, 2]) & (ctris[:, 0] != ctris[:, 2])
        ctris = ctris[keep]
        if len(ctris) == 0:
            return None
        # Deduplicate unordered triangles that collapsed onto the same 3 cells.
        s = np.sort(ctris, axis=1)
        _, uniq_t = np.unique(s, axis=0, return_index=True)
        ctris = ctris[np.sort(uniq_t)]
        n_c = int(inv.max()) + 1
        counts = np.bincount(inv, minlength=n_c).astype(np.float32)[:, None]
        counts = np.maximum(counts, 1.0)
        cpos = np.zeros((n_c, 3), dtype=np.float32)
        cnrm = np.zeros((n_c, 3), dtype=np.float32)
        cuvs = np.zeros((n_c, 2), dtype=np.float32)
        np.add.at(cpos, inv, pos)
        np.add.at(cnrm, inv, nrm)
        np.add.at(cuvs, inv, uvs)
        cpos /= counts
        cuvs /= counts
        nlen = np.linalg.norm(cnrm, axis=1, keepdims=True)
        cnrm = np.where(nlen > 1e-6, cnrm / np.maximum(nlen, 1e-6), np.array([0.0, 0.0, 1.0], dtype=np.float32))
        # Compact to referenced vertices only.
        used, remap = np.unique(ctris.ravel(), return_inverse=True)
        return (
            np.ascontiguousarray(cpos[used], dtype='<f4'),
            np.ascontiguousarray(cnrm[used], dtype='<f4'),
            np.ascontiguousarray(cuvs[used], dtype='<f4'),
            np.ascontiguousarray(remap.reshape(-1, 3), dtype='<u2'),
        )

    lo, hi = 0.03, 0.30
    best = None
    for _ in range(9):
        mid = 0.5 * (lo + hi)
        res = _cluster(mid)
        if res is None:
            hi = mid
            continue
        if len(res[3]) <= max_tris:
            best = res
            hi = mid
        else:
            lo = mid
    return best if best is not None else (_cluster(hi) or (pos, nrm, uvs, tris))


def build_and_write_collision(
    pool: PackagePool,
    client_dir: Path,
    nation: str,
    tag: str,
    meta: PcVehicleMeta,
    stock: StockSpec | None,
) -> None:
    """Build CollisionMeshes/{nation}-{tag}.sc2/.scg.dvpl with directional armor zones.

    Uses WoT PC lod3 decimated to native Blitz collision budget (~30-55 KB SCG) so sniper
    armor highlights stay smooth while the arena physics worker stays within tick budget.
    """
    col_lods = ('lod3', 'lod2', 'lod4', 'lod1', 'lod0')
    _, hull_cols = read_part_primitives(pool, meta.base_path, 'Hull', col_lods)
    try:
        _, turret_cols = read_part_primitives(pool, meta.base_path, meta.turret_prim, col_lods)
        turret_col = next(iter(turret_cols.values()))
        # WoT PC turretless TDs ship a 1-triangle (3-vertex, <10 cm) pivot stub as Turret_01.
        # Omit it from CollisionMeshes so Blitz/Solbreaker recognizes the vehicle as casemate/turretless.
        if (len(turret_col.positions) < 4
                or float(np.max(turret_col.positions.max(axis=0) - turret_col.positions.min(axis=0))) < 0.2):
            turret_col = None
    except FileNotFoundError:
        turret_col = None
    _, gun_cols = read_part_primitives(pool, meta.base_path, meta.gun_prim, col_lods)
    hull_col = next(iter(hull_cols.values()))
    gun_col = next(iter(gun_cols.values()))
    top_turret_node = 'turret_02' if meta.has_two_turrets else 'turret_01'

    pc_hull = meta.pc_xml.find('hull') if meta.pc_xml is not None else None
    pc_turrets = list(meta.pc_xml.find('turrets0') or ()) if meta.pc_xml is not None else []
    pc_top_turret = pc_turrets[-1] if pc_turrets else None
    pc_stock_turret = pc_turrets[0] if pc_turrets else None

    hull_pos = _bw_to_dava_pos(hull_col.positions, meta.hull_pos)
    hull_nrm = _bw_to_dava_norm(hull_col.normals)
    hull_tris = _strip_small_hull_attachments(hull_pos, flip_winding(hull_col.indices))
    hull_pos, hull_nrm, hull_uvs, hull_tris = _decimate_collision_mesh(hull_pos, hull_nrm, hull_col.uvs, hull_tris, 320)

    gun_pos, gun_nrm, gun_uvs, gun_tris = _decimate_collision_mesh(
        _bw_to_dava_pos(gun_col.positions, rot_y_180=True),
        _bw_to_dava_norm(gun_col.normals, rot_y_180=True),
        gun_col.uvs,
        flip_winding(gun_col.indices),
        80,
    )

    coll_nodes = [
        {
            'name': 'hull', 'positions': hull_pos, 'normals': hull_nrm, 'uvs': hull_uvs,
            'indices': hull_tris, 'mat_name': 'armor_1', 'armor_id': 1,
            'tri_armor_ids': _assign_zone_armor_ids(hull_pos, hull_nrm, hull_tris, pc_hull, is_turret=False),
        },
    ]
    if turret_col is not None:
        tur_pos = _bw_to_dava_pos(turret_col.positions)
        tur_nrm = _bw_to_dava_norm(turret_col.normals)
        tur_tris = _strip_small_hull_attachments(tur_pos, flip_winding(turret_col.indices), max_extent=0.80)
        tur_pos, tur_nrm, tur_uvs, tur_tris = _decimate_collision_mesh(tur_pos, tur_nrm, turret_col.uvs, tur_tris, 240)
        coll_nodes.append({
            'name': top_turret_node, 'positions': tur_pos, 'normals': tur_nrm, 'uvs': tur_uvs,
            'indices': tur_tris, 'mat_name': 'armor_1', 'armor_id': 1,
            'tri_armor_ids': _assign_zone_armor_ids(tur_pos, tur_nrm, tur_tris, pc_top_turret, is_turret=True),
        })
    coll_nodes.append({
        'name': 'gun_05', 'positions': gun_pos, 'normals': gun_nrm, 'uvs': gun_uvs,
        'indices': gun_tris, 'mat_name': 'armor_1', 'armor_id': 1,
    })
    if meta.has_two_turrets and meta.stock_turret_prim is not None:
        _, st_cols = read_part_primitives(pool, meta.base_path, meta.stock_turret_prim, col_lods)
        st_col = next(iter(st_cols.values()))
        st_pos = _bw_to_dava_pos(st_col.positions)
        st_nrm = _bw_to_dava_norm(st_col.normals)
        st_tris = _strip_small_hull_attachments(st_pos, flip_winding(st_col.indices), max_extent=0.80)
        st_pos, st_nrm, st_uvs, st_tris = _decimate_collision_mesh(st_pos, st_nrm, st_col.uvs, st_tris, 240)
        coll_nodes.append({
            'name': 'turret_01', 'positions': st_pos, 'normals': st_nrm, 'uvs': st_uvs,
            'indices': st_tris, 'mat_name': 'armor_1', 'armor_id': 1,
            'tri_armor_ids': _assign_zone_armor_ids(st_pos, st_nrm, st_tris, pc_stock_turret, is_turret=True),
        })
        if meta.stock_turret_gun_prim is not None:
            _, stg_cols = read_part_primitives(pool, meta.base_path, meta.stock_turret_gun_prim, col_lods)
            stg_col = next(iter(stg_cols.values()))
            stg_pos, stg_nrm, stg_uvs, stg_tris = _decimate_collision_mesh(
                _bw_to_dava_pos(stg_col.positions, rot_y_180=True),
                _bw_to_dava_norm(stg_col.normals, rot_y_180=True),
                stg_col.uvs,
                flip_winding(stg_col.indices),
                80,
            )
            coll_nodes.append({'name': 'gun_02', 'positions': stg_pos, 'normals': stg_nrm, 'uvs': stg_uvs, 'indices': stg_tris, 'mat_name': 'armor_1', 'armor_id': 1})
    if stock is not None:
        _, sgun_cols = read_part_primitives(pool, meta.base_path, stock.gun_prim, col_lods)
        sgun_col = next(iter(sgun_cols.values()))
        sg_pos, sg_nrm, sg_uvs, sg_tris = _decimate_collision_mesh(
            _bw_to_dava_pos(sgun_col.positions, rot_y_180=True),
            _bw_to_dava_norm(sgun_col.normals, rot_y_180=True),
            sgun_col.uvs,
            flip_winding(sgun_col.indices),
            80,
        )
        coll_nodes.append({'name': 'gun_03', 'positions': sg_pos, 'normals': sg_nrm, 'uvs': sg_uvs, 'indices': sg_tris, 'mat_name': 'armor_1', 'armor_id': 1})
    coll_sc2, coll_scg = _build_sc2_scg(f'{nation}-{tag}', coll_nodes, flat_root=True, collision_mode=True)
    coll_dir = client_dir / 'Data/3d/Tanks/CollisionMeshes'
    atomic_write(coll_dir / f'{nation}-{tag}.sc2.dvpl', dvpl.encode(coll_sc2), replace_symlink=True)
    atomic_write(coll_dir / f'{nation}-{tag}.scg.dvpl', dvpl.encode(coll_scg), replace_symlink=True)


def _track_chain(track, wheels, flags, *, fit=False):
    """Build the native track wrap, optionally using the dimensions of each side."""
    import math

    def axis(node):
        p = node['positions'][:, 1:3]
        return (p.min(axis=0) + p.max(axis=0)) / 2 if fit else p.mean(axis=0)

    ty_lo, ty_hi = float(track[:, 1].min()), float(track[:, 1].max())
    tz_lo = max(.002, float(track[:, 2].min()))
    tz_hi = float(track[:, 2].max())
    road = sorted(float(axis(n)[0]) for n, flag in zip(wheels, flags) if flag)
    if not road:
        road = sorted(float(axis(n)[0]) for n in wheels)
    rear = min(wheels, key=lambda n: axis(n)[0])
    front = max(wheels, key=lambda n: axis(n)[0])
    fy, fz = axis(front)
    ry, rz = axis(rear)

    def wrap(node, center_y, center_z, extent, angles, minimum):
        radius = float(np.ptp(node['positions'][:, 2])) / 2 + .03
        if fit:
            horizontal = max(.1, extent)
            up = min(radius, tz_hi - center_z)
            down = min(radius, center_z - minimum)
        else:
            horizontal = up = down = min(max(.28, min(.45, radius)),
                                         max(.25, extent), max(.25, tz_hi - center_z))
        for deg in angles:
            rad = math.radians(deg)
            sin = math.sin(rad)
            yield (center_y + horizontal * math.cos(rad),
                   max(minimum, min(tz_hi, center_z + (up if sin >= 0 else down) * sin)), 1)

    front_wrap = list(wrap(front, fy, fz, ty_hi - fy, (-65, -35, 0, 35, 65, 90), tz_lo + .05))
    rear_wrap = list(wrap(rear, ry, rz, ry - ty_lo, (90, 115, 145, 180, 215, 245), tz_lo + .05))

    def span(start, end, intervals):
        y, z, _ = start
        ey, ez, _ = end
        return [(y + (ey - y) * i / intervals, z + (ez - z) * i / intervals, 0)
                for i in range(1, intervals)]

    bottom = [(y, tz_lo, 1) for y in road]
    return (bottom + span(bottom[-1], front_wrap[0], 4) + front_wrap
            + span(front_wrap[-1], rear_wrap[0], 16) + rear_wrap
            + span(rear_wrap[-1], bottom[0], 4))


def write_parameters_yaml(
    client_dir: Path,
    nation: str,
    nation_dir: str,
    tag: str,
    icon_stem: str,
    vis_nodes: list[dict],
    armor_mm: int,
    vehicle_class: str,
    has_stock: bool,
    has_stock_turret_gun: bool,
    *,
    chassis_node_prefix: str = 'chassis_wheel_',
    recoil_fwd: float = 0.70,
    recoil_dists: tuple[float, float, float] = (0.35, 0.32, 0.30),
    marker_height: float = 2.65,
    shadow_scale: tuple[float, float, float] = (3.4, 5.8, 1.6),
    enable_suspension: bool = False,
    suspension_travel: tuple[float, float] = (0.12, 0.14),
    double_barrel: bool = False,
    fit_track_chains: bool = False,
    hydropneumatic_pitch: tuple[float, float] | None = None,
) -> None:
    """Write Data/3d/Tanks/Parameters/<nation>/<tag>.yaml.dvpl with collision bbox & averageThickness."""
    recoil_bwd = 0.050000
    recoil_block = f'''gunRecoil:
    gun_05:
        enabled: true
        durationForward: {recoil_fwd:.6f}
        durationBackward: {recoil_bwd:.6f}
        distance: {recoil_dists[0]:.6f}'''
    if has_stock:
        recoil_block += f'''
    gun_03:
        enabled: true
        durationForward: {recoil_fwd:.6f}
        durationBackward: {recoil_bwd:.6f}
        distance: {recoil_dists[1]:.6f}'''
    if has_stock_turret_gun:
        recoil_block += f'''
    gun_02:
        enabled: true
        durationForward: {recoil_fwd:.6f}
        durationBackward: {recoil_bwd:.6f}
        distance: {recoil_dists[2]:.6f}'''

    def _fmt_vec3(v) -> str:
        return f'[{float(v[0]):.6f}, {float(v[1]):.6f}, {float(v[2]):.6f}]'

    ch_pts = np.concatenate([n['positions'] for n in vis_nodes if n['name'].startswith(chassis_node_prefix)], axis=0)
    ch_min, ch_max = ch_pts.min(axis=0), ch_pts.max(axis=0)
    coll_lines = [
        'collision:',
        '    chassis:',
        '        points: [0.000000, 0.000000, 0.000000]',
        '        bbox:',
        f'            min: {_fmt_vec3(ch_min)}',
        f'            max: {_fmt_vec3(ch_max)}',
    ]
    turret_names = [n['name'] for n in vis_nodes if n['name'].startswith('turret_')]
    for n in vis_nodes:
        nm = n['name']
        if nm == 'hull' or (nm.startswith(('turret_', 'gun_')) and not nm.endswith('_mask')):
            pts = (
                _trim_collision_outliers(n['positions'], is_turret=nm.startswith('turret_'))
                if (nm == 'hull' or nm.startswith('turret_'))
                else n['positions']
            )
            pmin = pts.min(axis=0)
            pmax = pts.max(axis=0)
            coll_lines.extend([
                f'    {nm}:',
                '        points: [0.000000, 0.000000, 0.000000]',
                '        bbox:',
                f'            min: {_fmt_vec3(pmin)}',
                f'            max: {_fmt_vec3(pmax)}',
            ])
            if nm == 'hull':
                coll_lines.append('        averageThickness:')
                for tn in turret_names:
                    coll_lines.append(f'            {tn}: {float(armor_mm):.6f}')
    collision_block = '\n'.join(coll_lines)

    snd_map = {'heavyTank': 'ht', 'mediumTank': 'mt', 'lightTank': 'lt', 'AT-SPG': 'ht'}
    snd_cls = snd_map.get(vehicle_class, 'lt')
    mechanics_line = 'mechanics: [{name: "LTCamo"}]\n' if vehicle_class == 'lightTank' else ''
    if hydropneumatic_pitch is not None:
        mechanics_line += f'hydropneumaticPitch: [{float(hydropneumatic_pitch[0]):.1f}, {float(hydropneumatic_pitch[1]):.1f}]\n'
    tex_xform_lines = ['textureTransform:']
    for n in vis_nodes:
        nm = n['name']
        if nm == 'hull' or nm.startswith(('turret_', 'gun_')):
            sc = 2.80 if nm == 'hull' else (2.20 if nm.startswith('turret_') else 2.00)
            tex_xform_lines.extend([
                f'    {nm}:',
                '        shear: [0.000000, 0.000000]',
                f'        scale: [{sc:.6f}, {sc:.6f}]',
                '        rotation: 0.000000',
                '        offset: [0.000000, 0.000000]',
                '        enabled: true',
            ])
    tex_xform_block = '\n'.join(tex_xform_lines) + '\n' if len(tex_xform_lines) > 1 else ''
    suspension_block = ''
    if enable_suspension:
        import base64
        import struct as _struct
        wheel_nodes = sorted(
            (n for n in vis_nodes if n['name'].startswith('chassis_wheel_L_')),
            key=lambda n: n['name'],
        )
        wheel_count = len(wheel_nodes)
        if wheel_count > 0:
            up_m, dn_m = float(suspension_travel[0]), float(suspension_travel[1])
            track_l = next((n for n in vis_nodes if n['name'] == 'chassis_track_L'), None)
            is_tracked = track_l is not None and not track_l.get('hidden')
            if is_tracked:
                # On tracked tanks, front/rear sprockets & idlers and upper return rollers
                # stay on fixed axles (flag=0); ground roadwheels get raycasted suspension (flag=1).
                y_centers = [float(n['positions'][:, 1].mean()) for n in wheel_nodes]
                y_min_w, y_max_w = min(y_centers), max(y_centers)
                wheel_flags = []
                for n, yc in zip(wheel_nodes, y_centers):
                    if n.get('road_wheel') is not None:
                        wheel_flags.append(int(n['road_wheel']))
                        continue
                    z_lo = float(n['positions'][:, 2].min())
                    is_end = wheel_count > 2 and (abs(yc - y_min_w) < 0.15 or abs(yc - y_max_w) < 0.15)
                    wheel_flags.append(0 if (is_end or z_lo >= 0.25) else 1)
                if not any(wheel_flags):
                    wheel_flags = [1] * wheel_count
            else:
                wheel_flags = [1] * wheel_count
            wheels_blob = b''.join(_struct.pack('<Iff', fl, up_m, dn_m) for fl in wheel_flags)
            wheels_b64 = base64.b64encode(wheels_blob).decode('ascii') + r'\f'
            # Suspension.cpp asserts info->index < leftTrackChains.size(); build a closed
            # (y, z, flag) chain matching the actual track silhouette (or wheel extents).
            right_chain_pts = None
            if is_tracked and fit_track_chains:
                track_r = next(n for n in vis_nodes if n['name'] == 'chassis_track_R')
                right_wheels = sorted(
                    (n for n in vis_nodes if n['name'].startswith('chassis_wheel_R_')),
                    key=lambda n: n['name'],
                )
                chain_pts = _track_chain(track_l['positions'], wheel_nodes, wheel_flags, fit=True)
                right_chain_pts = _track_chain(track_r['positions'], right_wheels, wheel_flags, fit=True)
            elif is_tracked:
                chain_pts = _track_chain(track_l['positions'], wheel_nodes, wheel_flags)
            else:
                ys = sorted(float(n['positions'][:, 1].mean()) for n in wheel_nodes)
                z_top = max(float(n['positions'][:, 2].max()) for n in wheel_nodes)
                y_lo, y_hi = ys[0] - 0.35, ys[-1] + 0.35
                chain_pts = (
                    [(y_lo, 0.0, 1)]
                    + [(y, 0.0, 1) for y in ys]
                    + [(y_hi, 0.0, 1), (y_hi, z_top, 0), (y_lo, z_top, 0)]
                )
            def encode_chain(points):
                blob = b''.join(_struct.pack('<ffI', y, z, fl) for y, z, fl in points)
                return base64.b64encode(blob).decode('ascii') + r'\f'

            chain_b64 = encode_chain(chain_pts)
            right_chain_b64 = encode_chain(right_chain_pts) if right_chain_pts is not None else chain_b64
            reaction_spd = 1.100000 if is_tracked else 1.000000
            suspension_block = f'''suspension:
    enabled: true
    wheelsReactionSpeed: {reaction_spd:.6f}
    chunkPrototypeExtending: 0.100000
    wheels: "{wheels_b64}"
    leftTrackChains:
        00: "{chain_b64}"
    rightTrackChains:
        00: "{right_chain_b64}"
    trackBendingInfo:
        frontDriveWheel: false
        upperMin: 0.050000
        upperFactor: 0.100000
        frontFactor: 0.200000
        backFactor: 0.200000
        lengthPower: 0.350000
        speed: 0.600000
    trackLayingInfo:
        bendingFactor: 0.700000
        lengthPower: 0.900000
        pointCountPower: 0.900000
        pressurePower: 0.250000
        primaryPower: 0.650000
'''
    tread_tex_by_nation = {
        'ussr': 'USSR_01_tread.tex',
        'france': 'France_01_tread.tex',
        'uk': 'GB_01_tread.tex',
        'germany': 'German_01_tread.tex',
        'usa': 'USA_01_tread.tex',
        'china': 'China_01_tread.tex',
        'japan': 'Japan_01_tread.tex',
        'european': 'European_01_tread.tex',
    }
    tread_tex = tread_tex_by_nation.get(nation, 'Tread.tex')
    track_nodes = [n for n in vis_nodes if n['name'] == 'chassis_track_L' and not n.get('hidden')]
    if track_nodes:
        tpos = track_nodes[0]['positions']
        tread_width = float(np.clip(tpos[:, 0].max() - tpos[:, 0].min(), 0.35, 0.95))
    else:
        tread_width = 0.38 if enable_suspension else (0.76 if snd_cls == 'ht' else 0.56)
    tread_block = f'''treadParameters:
    forceManualWidth: true
    manualWidth: {tread_width:.6f}
    forceManualSpace: false
    manualSpace: 1.000000
    texturePath: "~res:/3d/Tanks/Common/images/{tread_tex}"
'''
    detached_lines = [
        'detachedTurret:',
        '    cylinderPos: [0.000000, 0.000000, -0.050000]',
        '    cylinderXYScale: 1.000000',
        '    cylinderZScale: 1.000000',
    ]
    for n in vis_nodes:
        if n['name'].startswith('turret_'):
            clip_z = float(n['positions'][:, 2].min()) if len(n['positions']) else 1.5
            detached_lines.extend([
                f"    {n['name']}:",
                '        shouldClipGun: true',
                f'        clippingPlaneZPos: {clip_z:.6f}',
                '        textureScaleFactor: -0.900000',
            ])
    detached_block = '\n'.join(detached_lines) + '\n' if len(detached_lines) > 4 else ''
    eng_nation = {'ussr': 'ussr', 'uk': 'uk', 'usa': 'usa'}.get(nation, 'de')
    track_l_node = next((n for n in vis_nodes if n['name'] == 'chassis_track_L'), None)
    is_tracked_audio = track_l_node is not None and not track_l_node.get('hidden')
    use_wheeled_audio = False
    if enable_suspension and not is_tracked_audio:
        from .wwise_patcher import bank_has_event
        use_wheeled_audio = (
            bank_has_event(client_dir / 'Data/WwiseSound/tracks.bnk.dvpl', 'tanks/pc/treads/wheeled')
            and bank_has_event(client_dir / 'Data/WwiseSound/engine.bnk.dvpl', 'tanks/pc/engine/fr/wheeled')
        )
    if use_wheeled_audio:
        eng_pc = 'tanks/pc/engine/fr/wheeled'
        eng_npc = 'tanks/npc/engine/fr/wheeled'
        tread_pc = 'tanks/pc/treads/wheeled'
        tread_npc = 'tanks/npc/treads/wheeled'
    else:
        eng_pc = f'tanks/pc/engine/{eng_nation}/{snd_cls}'
        eng_npc = f'tanks/npc/engine/{eng_nation}/{snd_cls}'
        tread_pc = f'tanks/pc/treads/{snd_cls}'
        tread_npc = f'tanks/npc/treads/{snd_cls}'
    params_yaml = f'''resourcesPath:
    smallIconPath: "~res:/Gfx/UI/BattleScreenHUD/SmallTankIcons/{icon_stem}"
    bigIconPath: "~res:/Gfx/UI/BigTankIcons/{icon_stem}"
    carouselBackgroundImagePath: ""
    statisticBackgroundImagePath: ""
    favoriteBackgroundImagePath: ""
    blitzModelPath: "Tanks/{nation_dir}/{tag}.sc2"
    collisionMesh: "CollisionMeshes/{nation}-{tag}.sc2"
    smokeEffectPath: "FX/smoke_tank_type_black_new_2.sc2"
    fireEffectPathAlive: "FX/SmokeFire_tank_movement_new.sc2"
    fireEffectPathDead: "FX/Fire_and_Smoke.sc2"
    engineSoundPC: "{eng_pc}"
    engineSoundNPC: "{eng_npc}"
    chassisSoundPC: "{tread_pc}"
    chassisSoundNPC: "{tread_npc}"
{tex_xform_block}{tread_block}{recoil_block}
markerPosition:
    markerHeight: {marker_height:.6f}
hitMarks: {{}}
{suspension_block}shadowDecal:
    scale: [{shadow_scale[0]:.6f}, {shadow_scale[1]:.6f}, {shadow_scale[2]:.6f}]
    offset: [0.000000, 0.000000, 0.000000]
    textureScale: -0.977943
    cylinderXYScale: 1.246000
    cylinderZScale: 0.070422
{detached_block}{mechanics_line}{collision_block}
'''
    atomic_write(client_dir / f'Data/3d/Tanks/Parameters/{nation}/{tag}.yaml.dvpl', dvpl.encode(params_yaml.encode('utf-8')), replace_symlink=True)


def ensure_unlock_vehicle(xml_path: Path, target_tag: str, cost: int) -> None:
    """Ensure parent vehicle XML unlocks target_tag and update custom TechTree/<nation>/<parent>.yaml if present."""
    if not xml_path.exists():
        return
    root = ET.fromstring(dvpl.read(xml_path))
    has_unlock = any((v.text or '').strip() == target_tag for v in root.findall('.//unlocks/vehicle'))
    if not has_unlock:
        unlock_parent = None
        for u in root.findall('.//unlocks'):
            if u.find('vehicle') is not None:
                unlock_parent = u
                break
        if unlock_parent is None:
            return
        v_el = ET.SubElement(unlock_parent, 'vehicle')
        v_el.text = target_tag
        c_el = ET.SubElement(v_el, 'cost')
        c_el.text = str(cost)
        atomic_write(xml_path, dvpl.encode(ET.tostring(root, encoding='utf-8')), replace_symlink=True)

    nation = xml_path.parent.name
    parent_tag = xml_path.name[:-len('.xml.dvpl')] if xml_path.name.endswith('.xml.dvpl') else xml_path.stem
    client_dir = xml_path.parents[5]
    tt_dir = client_dir / f'Data/Configs/TechTree/{nation}'
    tt_yaml = tt_dir / f'{parent_tag}.yaml.dvpl'
    if tt_yaml.exists():
        import yaml
        _materialize_dir(tt_dir)
        text = dvpl.read(tt_yaml).decode('utf-8')
        key = f'#vehicle:{target_tag}'
        if key not in text:
            parsed = yaml.safe_load(text) or {}
            mods = parsed.get('modules', {}) if isinstance(parsed, dict) else {}
            used = {tuple(v['position']) for v in mods.values() if isinstance(v, dict) and 'position' in v}
            veh_cols = [v['position'][0] for k, v in mods.items() if str(k).startswith('#vehicle:') and isinstance(v, dict) and 'position' in v]
            col = max(veh_cols) if veh_cols else 4
            row = next((r for r in (1, 2, 3, 4, 5, 6) if (col, r) not in used), None)
            if row is None:
                col += 1
                row = 2
            nl = '\r\n' if '\r\n' in text else '\n'
            trimmed = text.rstrip('\r\n')
            addition = f'{nl}    "{key}":{nl}        position: [{col}, {row}]{nl}'
            atomic_write(tt_yaml, dvpl.encode((trimmed + addition).encode('utf-8')), replace_symlink=True)


def _strings_namespace(nation: str) -> str:
    return {'uk': 'gb_vehicles', 'ussr': 'ussr_vehicles', 'france': 'france_vehicles'}.get(
        nation, f'{nation}_vehicles',
    )


def ensure_string_localization(
    client_dir: Path,
    nation: str,
    tag: str,
    en_name: str,
    ru_name: str,
    en_descr: str,
    ru_descr: str,
) -> None:
    """Register #<ns>_vehicles:<tag> keys in Data/Strings/en.yaml.dvpl and ru.yaml.dvpl."""
    ns = _strings_namespace(nation)
    strings_dir = client_dir / 'Data/Strings'
    if not strings_dir.is_dir():
        return
    for lang, name, descr in (('en', en_name, en_descr), ('ru', ru_name, ru_descr)):
        p = strings_dir / f'{lang}.yaml.dvpl'
        if not p.exists():
            continue
        txt = dvpl.read(p).decode('utf-8', errors='replace')
        entries = {
            f"'#{ns}:{tag}'": name,
            f"'#{ns}:{tag}_short'": name,
            f"'#{ns}:{tag}_descr'": descr,
        }
        lines = txt.splitlines()
        seen: set[str] = set()
        out_lines: list[str] = []
        for line in lines:
            matched = None
            for k in entries:
                if line.startswith(k + ':'):
                    matched = k
                    break
            if matched is not None:
                val = entries[matched].replace("'", "''")
                out_lines.append(f"{matched}: '{val}'")
                seen.add(matched)
            else:
                out_lines.append(line)
        for k, v in entries.items():
            if k not in seen:
                val = v.replace("'", "''")
                out_lines.append(f"{k}: '{val}'")
        new_txt = '\n'.join(out_lines) + '\n'
        atomic_write(p, dvpl.encode(new_txt.encode('utf-8')), replace_symlink=True)


def _prepare_custom_shots(
    client_dir: Path,
    nation: str,
    gun_template: str,
    custom_shells: tuple[ShellOverride, ...],
) -> list[str] | None:
    if not custom_shells:
        return None
    guns_root = ET.fromstring(dvpl.read(Path(client_dir) / f'Data/XML/item_defs/vehicles/{nation}/components/guns.xml.dvpl'))
    tmpl_gun = guns_root.find(f'shared/{gun_template}')
    if tmpl_gun is None:
        raise ValueError(f'Gun template {gun_template} not found in {nation}/components/guns.xml')
    tmpl_shots = [s.tag for s in tmpl_gun.findall('shots/*')]
    if not tmpl_shots:
        raise ValueError(f'Gun template {gun_template} has no shots in {nation}/components/guns.xml')
    out = []
    for idx, sh in enumerate(custom_shells):
        tmpl_sh = tmpl_shots[min(idx, len(tmpl_shots) - 1)]
        p500 = sh.pen500 if sh.pen500 is not None else (sh.pen100 if idx >= 2 else max(1, int(sh.pen100 * 0.94)))
        register_shell(client_dir, nation, sh.tag, sh.shell_id, tmpl_sh,
                       damage_armor=sh.damage, caliber_mm=sh.caliber_mm,
                       damage_devices=sh.damage_devices, piercing_power=(sh.pen100, p500))
        out.append(sh.tag)
    return out


def register_vehicle_and_modules(
    client_dir: Path,
    meta: PcVehicleMeta | None,
    spec,
    *,
    has_stock_turret_gun: bool,
    gun_fx: str = 'wpn_shot_main',
    pitch_str: str = '-15 7',
    pitch_default: tuple[float, float] = (-15.0, 7.0),
    max_ammo: str = '36',
    gun_price_mult: int = 14000,
    engine_price_mult: int = 12000,
    chassis_price_mult: int = 8000,
    turret_price_mult: int = 9000,
    chassis_rot_top: int = 55,
    chassis_rot_stock: int = 46,
    turret_rot_top: int = 66,
    turret_rot_stock: int = 56,
    effects_class: str = 'medium',
) -> None:
    """Register components and a vehicle, retaining its existing XML on upgrade."""
    nation = spec.nation
    names = getattr(spec, 'module_names', {})
    gun_fx = getattr(spec, 'gun_effects', None) or gun_fx
    top_max_ammo = getattr(spec, 'max_ammo', None)
    top_burst = getattr(spec, 'burst', None)
    pitch_override = getattr(spec, 'pitch_limits', None)
    if isinstance(pitch_override, (tuple, list)) and len(pitch_override) == 2:
        pc_pitch = f'{float(pitch_override[0]):g} {float(pitch_override[1]):g}'
        gun_pitch_str = pc_pitch
    elif isinstance(pitch_override, str) and pitch_override.strip():
        pc_pitch = pitch_override.strip()
        gun_pitch_str = pc_pitch
    else:
        pc_pitch = extract_pc_pitch_limits(meta.pc_gun, default=pitch_default) if meta else pitch_str
        gun_pitch_str = pitch_str
    chassis_tag = f'Chassis_{spec.tag}'
    turret_tag = f'Turret_1_{spec.tag}'
    register_component(client_dir, nation, 'chassis', chassis_tag, spec.chassis_id)
    register_component(client_dir, nation, 'turrets', turret_tag, spec.turret_id)
    top_custom_shots = _prepare_custom_shots(
        client_dir, nation, spec.gun_template, getattr(spec, 'custom_shells', ()),
    )
    top_clip = getattr(spec, 'clip', None)
    gun_name = names.get(spec.gun_tag, spec.gun_tag.lstrip('_').replace('_', ' '))
    register_component(
        client_dir, nation, 'guns', spec.gun_tag, spec.gun_id,
        shared_template=spec.gun_template,
        shared_overrides={
            'userString': gun_name,
            'shortUserString': gun_name,
            'description': gun_name,
            'level': str(spec.tier),
            'price': str(spec.tier * gun_price_mult) if spec.stock is not None else '0',
            'effects': gun_fx,
            'reloadTime': str(spec.reload_s),
            'aimingTime': str(spec.aim_s),
            'shotDispersionRadius': str(spec.disp),
            'pitchLimits': gun_pitch_str,
            'rotationSpeed': str(float(turret_rot_top)),
            'maxAmmo': top_max_ammo or max_ammo,
        },
        clip=top_clip,
        burst=top_burst,
        pump_reloads=getattr(spec, 'pump_reloads', None),
        custom_shots=top_custom_shots,
    )
    alt_gun: AltGunSpec | None = getattr(spec, 'alt_gun', None)
    if alt_gun is not None:
        alt_custom_shots = _prepare_custom_shots(
            client_dir, nation, alt_gun.gun_template, alt_gun.custom_shells,
        )
        register_component(
            client_dir, nation, 'guns', alt_gun.gun_tag, alt_gun.gun_id,
            shared_template=alt_gun.gun_template,
            shared_overrides={
                'userString': alt_gun.gun_tag.lstrip('_').replace('_', ' '),
                'shortUserString': alt_gun.gun_tag.lstrip('_').replace('_', ' '),
                'description': alt_gun.gun_tag.lstrip('_').replace('_', ' '),
                'level': str(spec.tier),
                'price': '0',
                'effects': gun_fx,
                'reloadTime': str(alt_gun.reload_s),
                'aimingTime': str(alt_gun.aim_s),
                'shotDispersionRadius': str(alt_gun.disp),
                'pitchLimits': gun_pitch_str,
                'rotationSpeed': str(float(turret_rot_top)),
                'maxAmmo': max_ammo,
            },
            clip=alt_gun.clip,
            custom_shots=alt_custom_shots,
        )
    stock_chassis_tag = f'Chassis_{spec.tag}_stock'
    stock_turret_tag = f'Turret_1_{spec.tag}_stock'
    if spec.stock is not None:
        st = spec.stock
        stock_gun_name = names.get(st.gun_tag, st.gun_tag.lstrip('_').replace('_', ' '))
        register_component(client_dir, nation, 'chassis', stock_chassis_tag, st.chassis_id)
        if st.turret_id is not None:
            register_component(client_dir, nation, 'turrets', stock_turret_tag, st.turret_id)
        stock_custom_shots = _prepare_custom_shots(
            client_dir, nation, st.gun_template, st.custom_shells,
        )
        register_component(
            client_dir, nation, 'guns', st.gun_tag, st.gun_id,
            shared_template=st.gun_template,
            shared_overrides={
                'userString': stock_gun_name,
                'shortUserString': stock_gun_name,
                'description': stock_gun_name,
                'level': str(max(1, spec.tier - 1)),
                'price': '0',
                'effects': gun_fx,
                'reloadTime': str(st.gun_reload_s),
                'aimingTime': str(st.gun_aim_s),
                'shotDispersionRadius': str(st.gun_disp),
                'pitchLimits': gun_pitch_str,
                'maxAmmo': st.gun_max_ammo or max_ammo,
            },
            clip=st.gun_clip,
            burst=st.gun_burst,
            pump_reloads=st.gun_pump_reloads,
            custom_shots=stock_custom_shots,
        )
        for eid, etag, epwr, elvl, eprice in (
            (st.engine_stock_id, st.engine_stock_tag, st.engine_power_stock, max(1, spec.tier - 1), 0),
            (st.engine_top_id, st.engine_top_tag, st.engine_power_top, spec.tier, spec.tier * engine_price_mult),
        ):
            register_component(
                client_dir, nation, 'engines', etag, eid,
                shared_template=spec.engine_template,
                shared_overrides={
                    'userString': names.get(etag, etag.replace('_', ' ')),
                    'description': names.get(etag, etag.replace('_', ' ')),
                    'level': str(elvl),
                    'price': str(eprice),
                    'power': str(epwr),
                },
            )

    if getattr(spec, 'default_engine_id', None) is not None:
        register_component(
            client_dir, nation, 'engines', spec.default_engine, spec.default_engine_id,
            shared_template=spec.engine_template,
            shared_overrides={
                'userString': names.get(spec.default_engine, spec.default_engine.replace('_', ' ')),
                'description': names.get(spec.default_engine, spec.default_engine.replace('_', ' ')),
                'level': str(spec.tier),
                'price': '0',
                'power': str(spec.default_engine_power),
            },
        )

    if meta is None:
        # Already imported models and their vehicle XML are independent of
        # the stock catalogs. Do not require the original WoT PC archives.
        _register_vehicle_entry(client_dir, spec)
        return
    top_chassis_entry = {
        'tag': chassis_tag,
        'user_name': names.get(chassis_tag, f'{spec.user_name} Top' if spec.stock is not None else spec.user_name),
        'description': spec.user_name,
        'level': spec.tier,
        'price': spec.tier * chassis_price_mult if spec.stock is not None else 0,
        'weight': meta.chassis_weight,
        'carrying_point': meta.carrying_point,
        'rotation_speed': chassis_rot_top,
    }
    chassis_list = [top_chassis_entry]
    if spec.stock is not None:
        st = spec.stock
        chassis_list.insert(0, {
            'tag': stock_chassis_tag,
            'user_name': names.get(stock_chassis_tag, f'{spec.user_name} Stock'),
            'description': spec.user_name,
            'level': max(1, spec.tier - 1),
            'price': 0,
            'weight': meta.chassis_weight,
            'carrying_point': meta.carrying_point,
            'rotation_speed': chassis_rot_stock,
            'unlock': (chassis_tag, st.chassis_xp),
        })

    top_gun_entry = {
        'tag': spec.gun_tag,
        'model': 'Gun_05.model',
        'reload_s': spec.reload_s,
        'aim_s': spec.aim_s,
        'disp': spec.disp,
        'pitch_limits': pc_pitch,
        'effects': gun_fx,
        'clip': top_clip,
        'burst': top_burst,
        'pump_reloads': getattr(spec, 'pump_reloads', None),
        'unlock': (
            ('gun', alt_gun.gun_tag, alt_gun.unlock_xp) if alt_gun is not None
            else (('vehicle', spec.next_unlock[0], spec.next_unlock[1]) if spec.next_unlock else None)
        ),
    }
    if top_max_ammo is not None:
        top_gun_entry['max_ammo'] = top_max_ammo
    alt_gun_entry = (
        {
            'tag': alt_gun.gun_tag,
            'model': 'Gun_05.model',
            'reload_s': alt_gun.reload_s,
            'aim_s': alt_gun.aim_s,
            'disp': alt_gun.disp,
            'pitch_limits': pc_pitch,
            'effects': gun_fx,
            'clip': alt_gun.clip,
            'unlock': ('vehicle', spec.next_unlock[0], spec.next_unlock[1]) if spec.next_unlock else None,
        }
        if alt_gun is not None
        else None
    )
    if spec.stock is not None:
        st = spec.stock
        stock_gun_entry = {
            'tag': st.gun_tag,
            'model': 'Gun_03.model',
            'reload_s': st.gun_reload_s,
            'aim_s': st.gun_aim_s,
            'disp': st.gun_disp,
            'pitch_limits': pc_pitch,
            'effects': gun_fx,
            'clip': st.gun_clip,
            'burst': st.gun_burst,
            'pump_reloads': st.gun_pump_reloads,
            'unlock': ('gun', spec.gun_tag, st.gun_xp),
        }
        if st.gun_max_ammo is not None:
            stock_gun_entry['max_ammo'] = st.gun_max_ammo
        if st.turret_id is not None:
            stock_gun_no_unlock = dict(
                stock_gun_entry,
                model='Gun_02.model' if has_stock_turret_gun else 'Gun_03.model',
                unlock=None,
            )
            stock_gun_top_turret = dict(stock_gun_entry, unlock=None)
            turret_list = [
                {
                    'tag': stock_turret_tag,
                    'user_name': names.get(stock_turret_tag, f'{spec.user_name} Stock'),
                    'description': spec.user_name,
                    'model': 'Turret_01.model',
                    'level': max(1, spec.tier - 1),
                    'price': 0,
                    'weight': meta.turret_weight,
                    'max_health': st.turret_hp_stock or spec.turret_hp,
                    'rotation_speed': turret_rot_stock,
                    'vision_m': st.turret_vision_stock or spec.vision_m,
                    'gun_pos': meta.stock_gun_pos,
                    'unlock': ('turret', turret_tag, st.turret_xp),
                    'guns': [stock_gun_no_unlock],
                },
                {
                    'tag': turret_tag,
                    'user_name': names.get(turret_tag, f'{spec.user_name} Top'),
                    'description': spec.user_name,
                    'model': 'Turret_02.model' if meta.has_two_turrets else 'Turret_01.model',
                    'level': spec.tier,
                    'price': spec.tier * turret_price_mult,
                    'weight': meta.turret_weight,
                    'max_health': spec.turret_hp,
                    'rotation_speed': turret_rot_top,
                    'vision_m': spec.vision_m,
                    'gun_pos': meta.gun_pos,
                    'unlock': ('gun', spec.gun_tag, st.gun_xp),
                    'guns': [stock_gun_top_turret, top_gun_entry],
                },
            ]
        else:
            turret_list = [{
                'tag': turret_tag,
                'user_name': spec.user_name,
                'description': spec.user_name,
                'level': spec.tier,
                'price': 0,
                'weight': meta.turret_weight,
                'max_health': spec.turret_hp,
                'rotation_speed': turret_rot_top,
                'vision_m': spec.vision_m,
                'gun_pos': meta.gun_pos,
                'guns': [stock_gun_entry, top_gun_entry],
            }]
        engine_list = [
            {'tag': st.engine_stock_tag, 'unlock': (st.engine_top_tag, st.engine_xp)},
            {'tag': st.engine_top_tag},
        ]
    else:
        turret_list = [{
            'tag': turret_tag,
            'user_name': spec.user_name,
            'description': spec.user_name,
            'level': spec.tier,
            'price': 0,
            'weight': meta.turret_weight,
            'max_health': spec.turret_hp,
            'rotation_speed': turret_rot_top,
            'vision_m': spec.vision_m,
            'gun_pos': meta.gun_pos,
            'guns': [top_gun_entry] + ([alt_gun_entry] if alt_gun_entry is not None else []),
        }]
        engine_list = [{'tag': spec.default_engine}]

    yaw_override = getattr(spec, 'yaw_limits', None)
    if yaw_override is not None:
        yaw_str = f'{float(yaw_override[0]):g} {float(yaw_override[1]):g}'
        for tu in turret_list:
            tu['yaw_limits'] = yaw_str

    veh_xml = build_vehicle_xml(
        client_dir,
        nation=nation,
        tag=spec.tag,
        base_path=meta.base_path,
        pc_xml=meta.pc_xml,
        speed_fwd=spec.speed_fwd,
        speed_bwd=spec.speed_bwd,
        hull_weight=meta.hull_weight,
        hull_hp=spec.hull_hp,
        armor_mm=spec.armor_mm,
        turret_world=meta.turret_world,
        chassis_list=chassis_list,
        turret_list=turret_list,
        engine_list=engine_list,
        opt_device_preset='HEprotectionPreset',
        premium=spec.premium,
        turretless=False,
        effects_class=effects_class,
        fuel_tank='Large',
        radio=spec.radio,
        emblem_default=spec.emblem_default,
    )
    if subnation := getattr(spec, 'subnation', None):
        ET.SubElement(veh_xml, 'subnation').text = subnation
    if radio_name := names.get(spec.radio):
        ET.SubElement(veh_xml.find('radios/' + spec.radio), 'userString').text = radio_name
    veh_xml_path = client_dir / f'Data/XML/item_defs/vehicles/{nation}/{spec.tag}.xml.dvpl'
    atomic_write(veh_xml_path, dvpl.encode(ET.tostring(veh_xml, encoding='utf-8')), replace_symlink=True)

    _register_vehicle_entry(client_dir, spec)


def _register_vehicle_entry(client_dir, spec):
    nation = spec.nation
    list_path = client_dir / f'Data/XML/item_defs/vehicles/{nation}/list.xml.dvpl'
    list_root = ET.fromstring(dvpl.read(list_path))
    for other in list_root:
        if other.tag != spec.tag and int(other.findtext('id') or -1) == spec.vehicle_id:
            raise ValueError(f'vehicle_id={spec.vehicle_id} for {spec.tag} collides with {other.tag}')
    existing = list_root.find(spec.tag)
    if existing is not None:
        list_root.remove(existing)
    ns = _strings_namespace(nation)
    ru_name = getattr(spec, 'user_name_ru', None) or spec.user_name
    ru_descr = getattr(spec, 'description_ru', None) or spec.description
    ensure_string_localization(
        client_dir, nation, spec.tag,
        spec.user_name, ru_name, spec.description, ru_descr,
    )
    entry = ET.SubElement(list_root, spec.tag)
    ET.SubElement(entry, 'id').text = str(spec.vehicle_id)
    ET.SubElement(entry, 'userString').text = f'#{ns}:{spec.tag}'
    ET.SubElement(entry, 'shortUserString').text = f'#{ns}:{spec.tag}_short'
    ET.SubElement(entry, 'description').text = f'#{ns}:{spec.tag}_descr'
    price_el = ET.SubElement(entry, 'price')
    price_el.text = str(spec.price)
    if spec.premium:
        ET.SubElement(price_el, 'gold')
    ET.SubElement(entry, 'tags').text = spec.vehicle_class
    ET.SubElement(entry, 'level').text = str(spec.tier)
    combat_roles = getattr(spec, 'combat_roles', None)
    if isinstance(combat_roles, (tuple, list)) and len(combat_roles) >= 2:
        combat_roles = {'arcade': combat_roles[0], 'hellgames': combat_roles[1]}
    elif not combat_roles:
        if nation == 'france' and spec.vehicle_class == 'lightTank':
            combat_roles = {'arcade': 'stormtrooper', 'hellgames': 'vampire_2'}
        elif nation == 'uk' and spec.vehicle_class == 'mediumTank':
            combat_roles = {'arcade': 'devastator', 'hellgames': 'hunter'}
        elif nation == 'ussr' and spec.vehicle_class == 'heavyTank':
            if getattr(spec, 'double_barrel', False):
                combat_roles = {'arcade': 'close_assault', 'hellgames': 'berserk'}
            else:
                combat_roles = {'arcade': 'halfheavy', 'hellgames': 'hunter_2'}
    if combat_roles:
        cr = ET.SubElement(entry, 'combatRole')
        for mode_name, role_name in combat_roles.items():
            ET.SubElement(cr, mode_name).text = role_name
    if spec.tree_row is not None:
        register_tech_tree_entries(client_dir, nation, {spec.tag: (spec.tier, spec.tree_row)})
    parent_unlock = spec.parent_unlock
    if parent_unlock is None and spec.tag == 'F109_AMD_Panhard_178B':
        parent_unlock = ('ELC_AMX', 28000)
    if parent_unlock is not None:
        parent_tag, parent_cost = parent_unlock
        ensure_unlock_vehicle(
            client_dir / f'Data/XML/item_defs/vehicles/{nation}/{parent_tag}.xml.dvpl',
            spec.tag,
            parent_cost,
        )
    atomic_write(list_path, dvpl.encode(ET.tostring(list_root, encoding='utf-8')), replace_symlink=True)
