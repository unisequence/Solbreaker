"""Tracked vehicle exporter (WoT PC -> Blitz 11.21) built on shared pipeline stages.

Handles only tracked-specific geometry:
- Concatenated left/right track meshes (chassis_track_L/R) with WoT PC track PBR maps.
- Roadwheels + suspension in chassis_chassis_L/R (0 chassis_wheel_* nodes).
- Track dust/splash hardpoints (HP_Track_* / HP_TrackUp_*).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..connection import atomic_write
from .. import dvpl
from .bigworld import (
    PackagePool,
    PrimitiveMesh,
    _bw_to_dava_norm,
    _bw_to_dava_pos,
    _extract_submesh,
    parse_packed_xml,
)
from .icons import render_tank_icons
from .pipeline import (
    AltGunSpec,
    ShellOverride,
    StockSpec,
    add_hull_effect_hardpoints,
    append_upper_body_nodes,
    build_and_write_collision,
    export_pbr_maps,
    find_tex_prefix,
    flip_winding,
    prepare_client_dirs,
    read_part_primitives,
    read_pc_vehicle_meta,
    register_vehicle_and_modules,
    seat_chassis_meshes,
    write_parameters_yaml,
)
from .sc2_patcher import _build_tank_sc2_from_template, select_donor_sc2


@dataclass(frozen=True)
class TrackedSpec:
    tag: str
    user_name: str
    tier: int
    vehicle_id: int
    chassis_id: int
    turret_id: int
    gun_id: int
    gun_tag: str
    gun_template: str
    speed_fwd: int
    speed_bwd: int
    hull_hp: int
    turret_hp: int
    armor_mm: int
    reload_s: float
    aim_s: float
    disp: float
    vision_m: int
    price: int
    tree_row: int | None
    tex_stem: str
    nation: str = 'ussr'
    nation_dir: str = 'USSR'
    wot_nation: str = 'russian'
    vehicle_class: str = 'heavyTank'
    engine_template: str = 'M-50TV2'
    default_engine: str = 'M-50TV2'
    radio: str = '_10RK-26'
    emblem_default: str = 'ussr_star'
    description: str = 'Soviet heavy tank (Solbreaker)'
    premium: bool = False
    parent_unlock: tuple[str, int] | None = None
    next_unlock: tuple[str, int] | None = None
    stock: StockSpec | None = None
    rotation_speed: int = 30
    turret_rotation_speed: int = 26
    fallback_track_prefix: str = 'vehicles/russian/tracks/Object_705_A_track'
    user_name_ru: str | None = None
    description_ru: str | None = None
    custom_shells: tuple[ShellOverride, ...] = ()
    clip: tuple[int, int] | None = None
    pump_reloads: tuple[float, ...] | None = None
    double_barrel: bool = False
    alt_gun: AltGunSpec | None = None
    icon_pad: float | None = None
    burst: tuple[int, int] | None = None
    gun_effects: str | None = None
    max_ammo: int | None = None
    default_engine_id: int | None = None
    default_engine_power: int | None = None
    combat_roles: tuple[str, str] | None = None
    wot_xml_nation: str | None = None


def _concat_meshes(meshes: list[PrimitiveMesh]) -> PrimitiveMesh:
    if len(meshes) == 1:
        return meshes[0]
    pos_parts, nrm_parts, uv_parts, idx_parts, tan_parts, bin_parts = [], [], [], [], [], []
    has_tb = all(m.tangents is not None and m.binormals is not None for m in meshes)
    v_off = 0
    for m in meshes:
        pos_parts.append(m.positions)
        nrm_parts.append(m.normals)
        uv_parts.append(m.uvs)
        idx_parts.append(m.indices + v_off)
        if has_tb:
            tan_parts.append(m.tangents)
            bin_parts.append(m.binormals)
        v_off += len(m.positions)
    return PrimitiveMesh(
        positions=np.concatenate(pos_parts, axis=0),
        normals=np.concatenate(nrm_parts, axis=0),
        uvs=np.concatenate(uv_parts, axis=0),
        indices=np.concatenate(idx_parts, axis=0).astype('<u2'),
        groups=(),
        tangents=np.concatenate(tan_parts, axis=0) if has_tb else None,
        binormals=np.concatenate(bin_parts, axis=0) if has_tb else None,
    )


def _find_track_tex_prefix(pool: PackagePool, base_path: str, fallback: str) -> str | None:
    for lod in ('lod1', 'lod0', 'lod2'):
        key = f'{base_path}/normal/{lod}/Chassis.visual_processed'
        if not pool.exists(key):
            continue
        root = parse_packed_xml(pool.read(key))
        for rs in root.iter('renderSet'):
            if 'track' not in (rs.findtext('geometry/vertices') or '').lower():
                continue
            for prop in rs.iter('property'):
                if (prop.text or '').strip() == 'diffuseMap':
                    tex = (prop.findtext('Texture') or '').strip()
                    if tex.endswith('_AM.dds') and pool.exists(tex):
                        return tex[:-len('_AM.dds')]
    if fallback and pool.exists(f'{fallback}_AM.dds'):
        return fallback
    return None


def _extract_wheel_components(smesh: PrimitiveMesh) -> list[np.ndarray]:
    """Split a side's chassis mesh into intact wheel triangle-index arrays via 3D connected components.

    Groups concentric wheel halves (outer + inner roadwheel discs, sprocket rings, hub caps)
    whose (y, z) centers lie within 0.16 m, sorted front-to-back (+Z to -Z).
    """
    pts = smesh.positions
    tris = smesh.indices
    if len(tris) == 0:
        return []
    keys = np.round(pts * 1000.0).astype(np.int64)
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

    # First pass: collect circular wheel/sprocket/idler components (dy ~= dz in 0.40..1.05 m)
    clusters: list[dict] = []
    remaining: list[tuple[float, float, float, float, list[int]]] = []
    for tlist in comps.values():
        if len(tlist) < 6:
            continue
        p = pts[np.unique(tris[tlist])]
        dy = float(p[:, 1].max() - p[:, 1].min())
        dz = float(p[:, 2].max() - p[:, 2].min())
        yc = 0.5 * float(p[:, 1].min() + p[:, 1].max())
        zc = 0.5 * float(p[:, 2].min() + p[:, 2].max())
        if len(tlist) >= 12 and 0.40 <= dy <= 1.05 and 0.40 <= dz <= 1.05 and 0.80 <= dy / dz <= 1.25:
            merged = False
            for cl in clusters:
                if np.hypot(cl['y'] - yc, cl['z'] - zc) <= 0.18:
                    cl['tris'].extend(tlist)
                    cl['y'] = 0.5 * (cl['y'] + yc)
                    cl['z'] = 0.5 * (cl['z'] + zc)
                    merged = True
                    break
            if not merged:
                clusters.append({'y': yc, 'z': zc, 'tris': list(tlist)})
        else:
            remaining.append((yc, zc, dy, dz, tlist))

    # Second pass: absorb concentric hub caps, bolt rings, and inner wheel discs (dy, dz <= 0.50 m)
    # so they move and rotate with their roadwheel instead of floating in static chassis_chassis_L/R.
    for yc, zc, dy, dz, tlist in remaining:
        if dy > 0.50 or dz > 0.50:
            continue
        best = min(clusters, key=lambda cl: float(np.hypot(cl['y'] - yc, cl['z'] - zc)), default=None)
        if best is not None and float(np.hypot(best['y'] - yc, best['z'] - zc)) <= 0.15:
            best['tris'].extend(tlist)

    clusters.sort(key=lambda c: -c['z'])
    return [np.asarray(c['tris'], dtype=np.int32) for c in clusters]


def _build_tracked_chassis_nodes(
    chassis_meshes: dict,
    spec: TrackedSpec,
    albedo_rgba: dict[str, np.ndarray],
    vis_nodes: list[dict],
    icon_parts: list,
) -> int:
    track_groups: dict[str, list[PrimitiveMesh]] = {'L': [], 'R': []}
    chass_groups: dict[str, list[PrimitiveMesh]] = {'L': [], 'R': []}
    for cname, cmesh in chassis_meshes.items():
        side = 'L' if float(cmesh.positions[:, 0].mean()) < 0.0 else 'R'
        (track_groups if 'track' in cname.lower() else chass_groups)[side].append(cmesh)

    max_wheels = 0
    for side in ('L', 'R'):
        if track_groups[side]:
            tmesh = _concat_meshes(track_groups[side])
            track_dava_pos = _bw_to_dava_pos(tmesh.positions)
            track_dava_nrm = _bw_to_dava_norm(tmesh.normals)
            track_dava_tan = _bw_to_dava_norm(tmesh.tangents) if tmesh.tangents is not None else None
            track_dava_bin = _bw_to_dava_norm(tmesh.binormals) if tmesh.binormals is not None else None
            track_tris = flip_winding(tmesh.indices)
            icon_parts.append((track_dava_pos, track_dava_nrm, tmesh.uvs, tmesh.indices, albedo_rgba['track']))
            vis_nodes.append({
                'name': f'chassis_track_{side}',
                'positions': track_dava_pos,
                'normals': track_dava_nrm,
                'tangents': track_dava_tan,
                'binormals': track_dava_bin,
                'uvs': tmesh.uvs,
                'indices': track_tris,
                'mat_name': f'{spec.tag}_track_{side}_mat',
                'albedo_tex': f'images/{spec.tag}_track.tex',
                'part_key': f'{spec.tag}_track',
            })
            # Native TrackHealth / death visuals switch to chassis_track_crash_L/R when a track breaks.
            crash_pos = track_dava_pos.copy()
            crash_pos[:, 2] = np.maximum(0.0, crash_pos[:, 2] - 0.025)
            vis_nodes.append({
                'name': f'chassis_track_crash_{side}',
                'positions': crash_pos,
                'normals': track_dava_nrm,
                'tangents': track_dava_tan,
                'binormals': track_dava_bin,
                'uvs': tmesh.uvs,
                'indices': track_tris,
                'mat_name': f'{spec.tag}_track_crash_{side}_mat',
                'albedo_tex': f'images/{spec.tag}_track.tex',
                'part_key': f'{spec.tag}_track',
            })
        if chass_groups[side]:
            smesh = _concat_meshes(chass_groups[side])
            icon_parts.append((_bw_to_dava_pos(smesh.positions), _bw_to_dava_norm(smesh.normals), smesh.uvs, smesh.indices, albedo_rgba['chassis']))
            wheel_clusters = _extract_wheel_components(smesh)
            used_mask = np.zeros(len(smesh.indices), dtype=bool)
            for w_idx, tri_idxs in enumerate(wheel_clusters, start=1):
                wmask = np.zeros(len(smesh.indices), dtype=bool)
                wmask[tri_idxs] = True
                used_mask |= wmask
                wmesh = _extract_submesh(smesh, wmask)
                vis_nodes.append({
                    'name': f'chassis_wheel_{side}_{w_idx:02d}',
                    'positions': _bw_to_dava_pos(wmesh.positions),
                    'normals': _bw_to_dava_norm(wmesh.normals),
                    'tangents': _bw_to_dava_norm(wmesh.tangents) if wmesh.tangents is not None else None,
                    'binormals': _bw_to_dava_norm(wmesh.binormals) if wmesh.binormals is not None else None,
                    'uvs': wmesh.uvs,
                    'indices': flip_winding(wmesh.indices),
                    'mat_name': f'{spec.tag}_wheel_{side}_{w_idx:02d}_mat',
                    'albedo_tex': f'images/{spec.tag}_chassis.tex',
                    'part_key': f'{spec.tag}_chassis',
                })
            max_wheels = max(max_wheels, len(wheel_clusters))
            rem_mask = ~used_mask
            rem_mesh = _extract_submesh(smesh, rem_mask) if rem_mask.any() else smesh
            vis_nodes.append({
                'name': f'chassis_chassis_{side}',
                'positions': _bw_to_dava_pos(rem_mesh.positions),
                'normals': _bw_to_dava_norm(rem_mesh.normals),
                'tangents': _bw_to_dava_norm(rem_mesh.tangents) if rem_mesh.tangents is not None else None,
                'binormals': _bw_to_dava_norm(rem_mesh.binormals) if rem_mesh.binormals is not None else None,
                'uvs': rem_mesh.uvs,
                'indices': flip_winding(rem_mesh.indices),
                'mat_name': f'{spec.tag}_chass_{side}_mat',
                'albedo_tex': f'images/{spec.tag}_chassis.tex',
                'part_key': f'{spec.tag}_chassis',
            })
    return max_wheels


def _add_track_hardpoints(vis_nodes: list[dict], muzzle_map: dict[str, tuple[float, float, float]]) -> None:
    for side in ('L', 'R'):
        t_node = next((n['positions'] for n in vis_nodes if n['name'] == f'chassis_track_{side}'), None)
        if t_node is None:
            continue
        tx = float(0.5 * (t_node[:, 0].min() + t_node[:, 0].max()))
        ymin, ymax = float(t_node[:, 1].min()), float(t_node[:, 1].max())
        zmin, zmax = max(0.0, float(t_node[:, 2].min())), float(t_node[:, 2].max())
        muzzle_map[f'HP_Track_{side}Front'] = (tx, ymax - 0.55, zmin)
        muzzle_map[f'HP_Track_{side}Rear'] = (tx, ymin + 0.55, zmin)
        muzzle_map[f'HP_TrackUp_{side}Front'] = (tx, ymax, zmax)
        muzzle_map[f'HP_TrackUp_{side}Rear'] = (tx, ymin, zmax)


def install_tracked_vehicle(
    packages_dir: Path,
    client_dir: Path,
    spec: TrackedSpec,
    *,
    render_icons: bool = True,
) -> dict:
    """Convert and install a single tracked WoT PC vehicle into a Blitz 11.21 client."""
    packages_dir, client_dir = Path(packages_dir), Path(client_dir)
    prepare_client_dirs(client_dir, spec.nation, spec.nation_dir)

    pool = PackagePool(packages_dir)
    try:
        meta = read_pc_vehicle_meta(
            pool, spec.wot_xml_nation or spec.nation, spec.wot_nation, spec.tag, spec.stock,
            default_hull_pos=(0.0, 1.1, 0.0), default_turret_pos=(0.0, 0.5, 0.0),
            default_gun_pos=(0.0, 0.3, 1.0), default_weights=('35000', '12000', '14000'),
            default_carrying='1.45 2.15',
        )
        turret_pref = find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'turret', turret_prim=meta.turret_prim)
        track_pref = _find_track_tex_prefix(pool, meta.base_path, spec.fallback_track_prefix)
        chassis_pref = find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'chassis', turret_prim=meta.turret_prim)
        tex_jobs: list[tuple[str, str | None]] = [
            ('chassis', chassis_pref),
            ('hull', find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'hull', turret_prim=meta.turret_prim)),
            ('turret', turret_pref),
            ('gun', find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'gun', turret_prim=meta.turret_prim) or turret_pref),
            ('track', track_pref or chassis_pref),
        ]
        if meta.has_two_turrets and meta.stock_turret_prim is not None:
            tex_jobs.append(('turret_stock', find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'turret', turret_prim=meta.stock_turret_prim)))
        albedo_rgba, fallback_maps = export_pbr_maps(pool, client_dir, spec.nation_dir, spec.tag, tex_jobs, record_ao_fallback=False)

        vis_lods = ('lod1', 'lod2', 'lod0', 'lod3', 'lod4')
        _, chassis_meshes = read_part_primitives(pool, meta.base_path, 'Chassis', vis_lods)
        seat_chassis_meshes(chassis_meshes, -0.015, meta)

        vis_nodes: list[dict] = []
        icon_parts: list = []
        wheel_pairs = _build_tracked_chassis_nodes(
            chassis_meshes, spec, albedo_rgba, vis_nodes, icon_parts,
        )
        muzzle_map, has_stock_gun, has_stock_turret_gun = append_upper_body_nodes(
            pool, meta, spec.tag, spec.stock, albedo_rgba, vis_lods, vis_nodes, icon_parts,
            double_barrel=spec.double_barrel,
        )
        _add_track_hardpoints(vis_nodes, muzzle_map)
        add_hull_effect_hardpoints(pool, meta.base_path, meta.hull_pos, muzzle_map)

        req_turrets = ('turret_01', 'turret_02') if meta.has_two_turrets else ('turret_01',)
        req_guns = tuple(g for g, p in (('gun_02', has_stock_turret_gun), ('gun_03', has_stock_gun), ('gun_05', True)) if p)
        donor_sc2, donor_scg = select_donor_sc2(
            client_dir, spec.nation_dir, turrets=req_turrets, guns=req_guns, min_wheel_pairs=wheel_pairs,
            require_gun_mask=spec.double_barrel,
        )
        vis_dir = client_dir / f'Data/3d/Tanks/{spec.nation_dir}'
        vis_sc2, vis_scg = _build_tank_sc2_from_template(donor_sc2, donor_scg, spec.tag, vis_nodes, muzzle_dava_map=muzzle_map)
        atomic_write(vis_dir / f'{spec.tag}.sc2.dvpl', dvpl.encode(vis_sc2), replace_symlink=True)
        atomic_write(vis_dir / f'{spec.tag}.scg.dvpl', dvpl.encode(vis_scg), replace_symlink=True)

        build_and_write_collision(pool, client_dir, spec.nation, spec.tag, meta, spec.stock)
        icon_stem = f'{spec.nation}-{spec.tag}'
        if render_icons:
            render_tank_icons(client_dir, icon_stem, icon_parts, pad_big=spec.icon_pad)
        write_parameters_yaml(
            client_dir, spec.nation, spec.nation_dir, spec.tag, icon_stem,
            vis_nodes, spec.armor_mm, spec.vehicle_class,
            has_stock=(spec.stock is not None), has_stock_turret_gun=has_stock_turret_gun,
            chassis_node_prefix='chassis_',
            recoil_fwd=0.05 if spec.burst else 0.75,
            recoil_dists=(0.14, 0.14, 0.14) if spec.burst else (0.42, 0.38, 0.36),
            marker_height=2.85, shadow_scale=(3.8, 7.2, 1.8),
            enable_suspension=True, suspension_travel=(0.09, 0.04),
            double_barrel=spec.double_barrel,
        )
        gun_fx = 'wpn_shot_large' if spec.vehicle_class == 'heavyTank' else 'wpn_shot_main'
        register_vehicle_and_modules(
            client_dir, meta, spec, has_stock_turret_gun=has_stock_turret_gun,
            gun_fx=gun_fx, pitch_str='-15 5', pitch_default=(-15.0, 5.0), max_ammo='32',
            gun_price_mult=16000, engine_price_mult=14000, chassis_price_mult=10000, turret_price_mult=11000,
            chassis_rot_top=spec.rotation_speed, chassis_rot_stock=max(20, spec.rotation_speed - 5),
            turret_rot_top=spec.turret_rotation_speed, turret_rot_stock=max(18, spec.turret_rotation_speed - 4),
            effects_class='heavy' if spec.vehicle_class == 'heavyTank' else 'medium',
        )
        return {
            'tag': spec.tag, 'tier': spec.tier, 'vehicle_id': spec.vehicle_id,
            'gun_tag': spec.gun_tag, 'fallback_maps': fallback_maps,
            'vis_sc2_bytes': len(vis_sc2), 'vis_scg_bytes': len(vis_scg),
        }
    finally:
        pool.close()
