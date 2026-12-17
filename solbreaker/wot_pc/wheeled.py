"""Wheeled vehicle exporter (WoT PC -> Blitz 11.21) built on shared pipeline stages.

Handles only wheeled-specific geometry:
- 4-group UK separated wheels_L/R + chassis_L/R splitting by Z bands, or
- 2-group French combined chassis_L/R radial wheel extraction around each tire axle.
- Wheel-axle dust/splash hardpoints (HP_Track_* / HP_TrackUp_*).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..connection import atomic_write
from .. import dvpl
from .bigworld import (
    PackagePool,
    _bw_to_dava_norm,
    _bw_to_dava_pos,
    _extract_submesh,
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
from .tracked import _concat_meshes


@dataclass(frozen=True)
class WheeledSpec:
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
    wheel_pairs: int
    tex_stem: str
    premium: bool = False
    next_unlock: tuple[str, int] | None = None
    stock: StockSpec | None = None
    nation: str = 'france'
    nation_dir: str = 'France'
    wot_nation: str = 'french'
    vehicle_class: str = 'lightTank'
    engine_template: str = 'SOFAM_8Gxb'
    default_engine: str = 'Hispano-Suiza_HS110'
    radio: str = 'SCR_528'
    emblem_default: str = 'french_rose'
    parent_unlock: tuple[str, int] | None = None
    description: str = 'French wheeled light tank (Solbreaker)'
    custom_shells: tuple[ShellOverride, ...] = ()
    clip: tuple[int, int] | None = None
    alt_gun: AltGunSpec | None = None
    icon_pad: float | None = None


def _auto_wheel_z_bands(cmesh, n_wheels: int, side: str) -> list[tuple[str, float, float]]:
    tc = cmesh.positions[cmesh.indices].mean(axis=1)
    sign = -1.0 if side == 'L' else 1.0
    side_x = tc[:, 0] * sign
    max_side_x = float(side_x.max())
    outer_z = tc[side_x >= max_side_x * 0.78, 2]
    zmin, zmax = float(outer_z.min()), float(outer_z.max())
    edges = np.linspace(zmax + 0.05, zmin - 0.05, n_wheels + 1)
    return [(f'{i + 1:02d}', float(edges[i + 1]), float(edges[i])) for i in range(n_wheels)]


def _build_wheeled_chassis_nodes(
    chassis_meshes: dict,
    spec: WheeledSpec,
    chassis_rgba: np.ndarray,
    vis_nodes: list[dict],
    icon_parts: list,
) -> None:
    side_groups: dict[str, list[tuple[str, object]]] = {'L': [], 'R': []}
    for cname, cmesh in chassis_meshes.items():
        side = 'L' if ('_L' in cname or 'LShape' in cname or float(cmesh.positions[:, 0].mean()) < 0.0) else 'R'
        side_groups[side].append((cname, cmesh))
        icon_parts.append((
            _bw_to_dava_pos(cmesh.positions),
            _bw_to_dava_norm(cmesh.normals),
            cmesh.uvs,
            cmesh.indices,
            chassis_rgba,
        ))

    for side in ('L', 'R'):
        entries = side_groups[side]
        if not entries:
            continue
        wheel_entries = [(n, m) for n, m in entries if 'wheel' in n.lower()]
        susp_entries = [(n, m) for n, m in entries if 'wheel' not in n.lower()]
        track_mesh = wheel_entries[0][1] if wheel_entries else entries[0][1]
        vis_nodes.append({
            'name': f'chassis_track_{side}',
            'positions': _bw_to_dava_pos(track_mesh.positions),
            'normals': _bw_to_dava_norm(track_mesh.normals),
            'tangents': _bw_to_dava_norm(track_mesh.tangents) if track_mesh.tangents is not None else None,
            'binormals': _bw_to_dava_norm(track_mesh.binormals) if track_mesh.binormals is not None else None,
            'uvs': track_mesh.uvs,
            'indices': flip_winding(track_mesh.indices),
            'mat_name': f'{spec.tag}_track_{side}_mat',
            'albedo_tex': 'images_pbr/F108_EBR_invisible.tex',
            'part_key': 'invisible',
            'hidden': True,
        })

        if wheel_entries:
            wsrc = wheel_entries[0][1]
            tc = wsrc.positions[wsrc.indices].mean(axis=1)
            zmin, zmax = float(tc[:, 2].min()), float(tc[:, 2].max())
            edges = np.linspace(zmax + 0.05, zmin - 0.05, spec.wheel_pairs + 1)
            for i in range(spec.wheel_pairs):
                widx = f'{i + 1:02d}'
                zlo, zhi = float(edges[i + 1]), float(edges[i])
                wmask = (tc[:, 2] >= zlo) & (tc[:, 2] <= zhi)
                if not wmask.any():
                    continue
                wmesh = _extract_submesh(wsrc, wmask)
                vis_nodes.append({
                    'name': f'chassis_wheel_{side}_{widx}',
                    'positions': _bw_to_dava_pos(wmesh.positions),
                    'normals': _bw_to_dava_norm(wmesh.normals),
                    'tangents': _bw_to_dava_norm(wmesh.tangents) if wmesh.tangents is not None else None,
                    'binormals': _bw_to_dava_norm(wmesh.binormals) if wmesh.binormals is not None else None,
                    'uvs': wmesh.uvs,
                    'indices': flip_winding(wmesh.indices),
                    'mat_name': f'{spec.tag}_wheel_{side}_{widx}_mat',
                    'albedo_tex': f'images/{spec.tag}_chassis.tex',
                    'part_key': f'{spec.tag}_chassis',
                })
            full_mesh = _concat_meshes([m for _, m in entries])
            chass_node = {
                'name': f'chassis_chassis_{side}',
                'positions': _bw_to_dava_pos(full_mesh.positions),
                'normals': _bw_to_dava_norm(full_mesh.normals),
                'tangents': _bw_to_dava_norm(full_mesh.tangents) if full_mesh.tangents is not None else None,
                'binormals': _bw_to_dava_norm(full_mesh.binormals) if full_mesh.binormals is not None else None,
                'uvs': full_mesh.uvs,
                'indices': flip_winding(full_mesh.indices),
                'mat_name': f'{spec.tag}_susp_{side}_mat',
                'albedo_tex': f'images/{spec.tag}_chassis.tex',
                'part_key': f'{spec.tag}_chassis',
            }
            if susp_entries:
                smesh = susp_entries[0][1]
                chass_node['extra_batches'] = [{
                    'force_lod_index': 0,
                    'positions': _bw_to_dava_pos(smesh.positions),
                    'normals': _bw_to_dava_norm(smesh.normals),
                    'tangents': _bw_to_dava_norm(smesh.tangents) if smesh.tangents is not None else None,
                    'binormals': _bw_to_dava_norm(smesh.binormals) if smesh.binormals is not None else None,
                    'uvs': smesh.uvs,
                    'indices': flip_winding(smesh.indices),
                    'albedo_tex': f'images/{spec.tag}_chassis.tex',
                    'part_key': f'{spec.tag}_chassis',
                    'scroll_track': False,
                }]
            vis_nodes.append(chass_node)
        else:
            cmesh = entries[0][1]
            tc = cmesh.positions[cmesh.indices].mean(axis=1)
            sign = -1.0 if side == 'L' else 1.0
            side_x = tc[:, 0] * sign
            max_side_x = float(side_x.max())
            wheel_z_bands = _auto_wheel_z_bands(cmesh, spec.wheel_pairs, side)
            used_mask = np.zeros(len(cmesh.indices), dtype=bool)
            for widx, zlo, zhi in wheel_z_bands:
                outer = (tc[:, 2] >= zlo) & (tc[:, 2] <= zhi) & (side_x >= max_side_x * 0.74)
                if not outer.any():
                    continue
                opts = cmesh.positions[np.unique(cmesh.indices[outer])]
                yc = 0.5 * (opts[:, 1].min() + opts[:, 1].max())
                zc = 0.5 * (opts[:, 2].min() + opts[:, 2].max())
                r = 0.5 * max(opts[:, 1].max() - opts[:, 1].min(), opts[:, 2].max() - opts[:, 2].min()) + 0.02
                v_dist = np.hypot(cmesh.positions[:, 1] - yc, cmesh.positions[:, 2] - zc)
                wmask = (v_dist[cmesh.indices].max(axis=1) <= r) & (side_x >= max_side_x * 0.67)
                if not wmask.any():
                    continue
                used_mask |= wmask
                wmesh = _extract_submesh(cmesh, wmask)
                vis_nodes.append({
                    'name': f'chassis_wheel_{side}_{widx}',
                    'positions': _bw_to_dava_pos(wmesh.positions),
                    'normals': _bw_to_dava_norm(wmesh.normals),
                    'tangents': _bw_to_dava_norm(wmesh.tangents) if wmesh.tangents is not None else None,
                    'binormals': _bw_to_dava_norm(wmesh.binormals) if wmesh.binormals is not None else None,
                    'uvs': wmesh.uvs,
                    'indices': flip_winding(wmesh.indices),
                    'mat_name': f'{spec.tag}_wheel_{side}_{widx}_mat',
                    'albedo_tex': f'images/{spec.tag}_chassis.tex',
                    'part_key': f'{spec.tag}_chassis',
                })
            susp_mask = ~used_mask
            chass_node = {
                'name': f'chassis_chassis_{side}',
                'positions': _bw_to_dava_pos(cmesh.positions),
                'normals': _bw_to_dava_norm(cmesh.normals),
                'tangents': _bw_to_dava_norm(cmesh.tangents) if cmesh.tangents is not None else None,
                'binormals': _bw_to_dava_norm(cmesh.binormals) if cmesh.binormals is not None else None,
                'uvs': cmesh.uvs,
                'indices': flip_winding(cmesh.indices),
                'mat_name': f'{spec.tag}_susp_{side}_mat',
                'albedo_tex': f'images/{spec.tag}_chassis.tex',
                'part_key': f'{spec.tag}_chassis',
            }
            if susp_mask.any():
                smesh = _extract_submesh(cmesh, susp_mask)
                chass_node['extra_batches'] = [{
                    'force_lod_index': 0,
                    'positions': _bw_to_dava_pos(smesh.positions),
                    'normals': _bw_to_dava_norm(smesh.normals),
                    'tangents': _bw_to_dava_norm(smesh.tangents) if smesh.tangents is not None else None,
                    'binormals': _bw_to_dava_norm(smesh.binormals) if smesh.binormals is not None else None,
                    'uvs': smesh.uvs,
                    'indices': flip_winding(smesh.indices),
                    'albedo_tex': f'images/{spec.tag}_chassis.tex',
                    'part_key': f'{spec.tag}_chassis',
                    'scroll_track': False,
                }]
            vis_nodes.append(chass_node)


def _add_wheel_hardpoints(vis_nodes: list[dict], muzzle_map: dict[str, tuple[float, float, float]]) -> None:
    for side in ('L', 'R'):
        side_wheels = [n['positions'] for n in vis_nodes if n['name'].startswith(f'chassis_wheel_{side}_')]
        if not side_wheels:
            continue
        front_w = max(side_wheels, key=lambda p: float(p[:, 1].mean()))
        rear_w = min(side_wheels, key=lambda p: float(p[:, 1].mean()))
        fx = float(0.5 * (front_w[:, 0].min() + front_w[:, 0].max()))
        fy = float(0.5 * (front_w[:, 1].min() + front_w[:, 1].max()))
        rx = float(0.5 * (rear_w[:, 0].min() + rear_w[:, 0].max()))
        ry = float(0.5 * (rear_w[:, 1].min() + rear_w[:, 1].max()))
        muzzle_map[f'HP_Track_{side}Front'] = (fx, fy, max(0.0, float(front_w[:, 2].min())))
        muzzle_map[f'HP_Track_{side}Rear'] = (rx, ry, max(0.0, float(rear_w[:, 2].min())))
        muzzle_map[f'HP_TrackUp_{side}Front'] = (fx, float(front_w[:, 1].max()), float(front_w[:, 2].max()))
        muzzle_map[f'HP_TrackUp_{side}Rear'] = (rx, float(rear_w[:, 1].min()), float(rear_w[:, 2].max()))


def install_wheeled_vehicle(
    packages_dir: Path,
    client_dir: Path,
    spec: WheeledSpec,
    *,
    render_icons: bool = True,
) -> dict:
    """Convert and install a single wheeled WoT PC vehicle into a Blitz 11.21 client."""
    packages_dir, client_dir = Path(packages_dir), Path(client_dir)
    prepare_client_dirs(client_dir, spec.nation, spec.nation_dir)
    from .wwise_patcher import install_wheeled_wwise_audio
    install_wheeled_wwise_audio(client_dir, packages_dir)

    pool = PackagePool(packages_dir)
    try:
        meta = read_pc_vehicle_meta(pool, spec.nation, spec.wot_nation, spec.tag, spec.stock)
        turret_pref = find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'turret', turret_prim=meta.turret_prim)
        gun_pref = find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'gun', turret_prim=meta.turret_prim)
        extra_fb = []
        if gun_pref is None and turret_pref is not None:
            gun_pref = turret_pref
            extra_fb.append('gun_AM<-turret')
        tex_jobs: list[tuple[str, str | None]] = [
            ('chassis', find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'chassis', turret_prim=meta.turret_prim)),
            ('hull', find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'hull', turret_prim=meta.turret_prim)),
            ('turret', turret_pref),
            ('gun', gun_pref),
        ]
        if meta.has_two_turrets and meta.stock_turret_prim is not None:
            tex_jobs.append(('turret_stock', find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'turret', turret_prim=meta.stock_turret_prim)))
        albedo_rgba, fallback_maps = export_pbr_maps(pool, client_dir, spec.nation_dir, spec.tag, tex_jobs, record_ao_fallback=True)
        fallback_maps = extra_fb + fallback_maps

        vis_lods = ('lod1', 'lod2', 'lod0', 'lod3', 'lod4')
        _, chassis_meshes = read_part_primitives(pool, meta.base_path, 'Chassis', vis_lods)
        seat_chassis_meshes(chassis_meshes, -0.055, meta)

        vis_nodes: list[dict] = []
        icon_parts: list = []
        _build_wheeled_chassis_nodes(chassis_meshes, spec, albedo_rgba['chassis'], vis_nodes, icon_parts)
        muzzle_map, has_stock_gun, has_stock_turret_gun = append_upper_body_nodes(
            pool, meta, spec.tag, spec.stock, albedo_rgba, vis_lods, vis_nodes, icon_parts,
        )
        _add_wheel_hardpoints(vis_nodes, muzzle_map)
        add_hull_effect_hardpoints(pool, meta.base_path, meta.hull_pos, muzzle_map)

        req_turrets = ('turret_01', 'turret_02') if meta.has_two_turrets else ('turret_01',)
        req_guns = tuple(g for g, p in (('gun_02', has_stock_turret_gun), ('gun_03', has_stock_gun), ('gun_05', True)) if p)
        donor_sc2, donor_scg = select_donor_sc2(
            client_dir, spec.nation_dir, turrets=req_turrets, guns=req_guns, min_wheel_pairs=spec.wheel_pairs,
        )
        vis_dir = client_dir / f'Data/3d/Tanks/{spec.nation_dir}'
        vis_sc2, vis_scg = _build_tank_sc2_from_template(donor_sc2, donor_scg, spec.tag, vis_nodes, muzzle_dava_map=muzzle_map)
        atomic_write(vis_dir / f'{spec.tag}.sc2.dvpl', dvpl.encode(vis_sc2), replace_symlink=True)
        atomic_write(vis_dir / f'{spec.tag}.scg.dvpl', dvpl.encode(vis_scg), replace_symlink=True)

        build_and_write_collision(pool, client_dir, spec.nation, spec.tag, meta, spec.stock)
        icon_stem = f'{spec.nation}-{spec.tag}'
        if render_icons:
            pad_big = spec.icon_pad if spec.icon_pad is not None else (0.84 if spec.nation == 'uk' else 0.74)
            render_tank_icons(client_dir, icon_stem, icon_parts, pad_big=pad_big)
        write_parameters_yaml(
            client_dir, spec.nation, spec.nation_dir, spec.tag, icon_stem,
            vis_nodes, spec.armor_mm, spec.vehicle_class,
            has_stock=(spec.stock is not None), has_stock_turret_gun=has_stock_turret_gun,
            chassis_node_prefix='chassis_wheel_',
            enable_suspension=True,
        )
        t_rot_top = 44 if spec.vehicle_class == 'mediumTank' else 66
        t_rot_stock = 38 if spec.vehicle_class == 'mediumTank' else 56
        register_vehicle_and_modules(
            client_dir, meta, spec, has_stock_turret_gun=has_stock_turret_gun,
            turret_rot_top=t_rot_top, turret_rot_stock=t_rot_stock,
        )
        return {
            'tag': spec.tag, 'tier': spec.tier, 'vehicle_id': spec.vehicle_id,
            'wheel_pairs': spec.wheel_pairs, 'gun_tag': spec.gun_tag,
            'turret_prim': meta.turret_prim, 'gun_prim': meta.gun_prim,
            'fallback_maps': fallback_maps, 'vis_sc2_bytes': len(vis_sc2), 'vis_scg_bytes': len(vis_scg),
        }
    finally:
        pool.close()
