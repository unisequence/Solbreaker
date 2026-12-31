"""Tracked vehicle exporter (WoT PC -> Blitz 11.21) built on shared pipeline stages.

Handles only tracked-specific geometry:
- Concatenated left/right track meshes (chassis_track_L/R) with WoT PC track PBR maps.
- Roadwheels + suspension in chassis_chassis_L/R (0 chassis_wheel_* nodes).
- Track dust/splash hardpoints (HP_Track_* / HP_TrackUp_*).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from xml.etree.ElementTree import Element

import numpy as np

from ..autocannon import HEAT_PER_ROUND
from ..connection import atomic_write
from .. import dvpl
from .bigworld import (
    PackagePool,
    PrimitiveMesh,
    _bw_to_dava_norm,
    _bw_to_dava_pos,
    _connected_triangles,
    _extract_submesh,
    load_primitives_from_bytes,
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
from .sc2_patcher import _build_tank_sc2_from_template, break_track_visuals, select_donor_sc2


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
    subnation: str | None = None
    recoil_mask_depth: float | None = None
    fit_track_chains: bool = False
    detailed_tracks: bool = False
    use_wheel_bones: bool = False
    module_names: dict[str, str] = field(default_factory=dict)
    hydropneumatic_pitch: tuple[float, float] | None = None
    pitch_limits: tuple[float, float] | None = None
    yaw_limits: tuple[float, float] | None = None
    flip_chassis: bool = False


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


def _assemble_track_links(
    link: PrimitiveMesh,
    points: np.ndarray,
    pitch: float,
    offset: float,
) -> PrimitiveMesh:
    """Space rigid shoes uniformly around a closed source spline."""
    if len(points) < 3 or pitch <= 0:
        raise ValueError('Invalid track spline or link pitch')
    edges = np.roll(points, -1, axis=0) - points
    lengths = np.linalg.norm(edges, axis=1, keepdims=True)
    if np.any(lengths <= 1e-6):
        raise ValueError('Repeated points in track spline')
    directions = edges / lengths
    tangents = directions + np.roll(directions, 1, axis=0)
    tangents /= np.linalg.norm(tangents, axis=1, keepdims=True)
    t = np.linspace(0.0, 1.0, 16, endpoint=False)[None, :, None]
    samples = (
        points[:, None] + t**2 * (3 - 2*t) * edges[:, None]
        + lengths[:, None] * (
            t * (1-t)**2 * tangents[:, None]
            - t**2 * (1-t) * np.roll(tangents, -1, axis=0)[:, None]
        )
    ).reshape(-1, 3)
    samples = np.vstack((samples, samples[0]))
    distance = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(samples, axis=0), axis=1))]
    perimeter = distance[-1]
    count = max(3, round(perimeter / pitch))
    if count * len(link.positions) > 65535:
        raise ValueError('Detailed track exceeds u16 vertex limit')
    spacing = perimeter / count
    centers = (np.arange(count) * spacing + offset) % perimeter

    def at(distances):
        return np.column_stack([np.interp(distances % perimeter, distance, axis) for axis in samples.T])

    # Source shoes have their running surface on +Y and their guide teeth on -Y.
    # The spline travels forward on the bottom run, so local +Z faces backward there.
    along = at(centers - spacing/2) - at(centers + spacing/2)
    along[:, 0] = 0.0
    along /= np.linalg.norm(along, axis=1, keepdims=True)
    across = np.broadcast_to([1.0, 0.0, 0.0], along.shape)
    outward = np.cross(along, across)
    axes = np.stack((across, outward, along), axis=1)
    origins = at(centers)
    return _concat_meshes([
        replace(
            link, positions=link.positions @ basis + origin,
            normals=link.normals @ basis,
            tangents=link.tangents @ basis if link.tangents is not None else None,
            binormals=link.binormals @ basis if link.binormals is not None else None,
        )
        for basis, origin in zip(axes, origins)
    ])


def _read_detailed_tracks(
    pool: PackagePool, pc_xml: Element,
) -> tuple[dict[str, PrimitiveMesh], str]:
    pair = list(pc_xml.find('chassis'))[-1].find('splineDesc/trackPair')
    if pair is None:
        raise ValueError(f'{pc_xml.tag} has no detailed track pair')
    pitch = float(pair.findtext('segmentLength'))
    offset = float(pair.findtext('segmentOffset', '0'))
    tracks = {}
    textures = set()
    for side, name in (('L', 'left'), ('R', 'right')):
        track = parse_packed_xml(pool.read(pair.findtext(name)))
        unit = float(track.findtext('asset/unit/meter'))
        knots = track.findall('library_visual_scenes/visual_scene/node/node')
        knots.sort(key=lambda knot: int(knot.findtext('name').rsplit('loc', 1)[1]))
        matrices = np.array([knot.findtext('matrix').split() for knot in knots], dtype=float)
        points = matrices[:, (3, 7, 11)] * unit
        model = parse_packed_xml(pool.read(pair.findtext(f'segmentModel{name.title()}')))
        path = model.findtext('nodelessVisual')
        visual = parse_packed_xml(pool.read(f'{path}.visual_processed'))
        texture = next(
            prop.findtext('Texture') for prop in visual.iter('property') if prop.text == 'diffuseMap'
        )
        if not texture or not texture.endswith('_AM.dds') or not pool.exists(texture):
            raise ValueError(f'No albedo for track segment {path}')
        textures.add(texture.removesuffix('_AM.dds'))
        link = _concat_meshes(list(load_primitives_from_bytes(pool.read(f'{path}.primitives_processed')).values()))
        tracks[side] = _assemble_track_links(link, points, pitch, offset)
    if len(textures) != 1:
        raise ValueError('Track segments use different texture sets')
    return tracks, textures.pop()


def _extract_wheel_components(smesh: PrimitiveMesh, *, include_face_details=False) -> list[np.ndarray]:
    """Split a side's chassis mesh into intact wheel triangle-index arrays via 3D connected components.

    Groups concentric wheel halves (outer + inner roadwheel discs, sprocket rings, hub caps)
    whose (y, z) centers lie within 0.16 m, sorted front-to-back (+Z to -Z).
    """
    pts = smesh.positions
    tris = smesh.indices
    if len(tris) == 0:
        return []
    # First pass: collect circular wheel/sprocket/idler components (dy ~= dz in 0.40..1.05 m)
    clusters: list[dict] = []
    remaining: list[tuple[float, float, float, float, list[int]]] = []
    for tlist in _connected_triangles(pts, tris):
        if len(tlist) < 6 and not include_face_details:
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
    if include_face_details:
        for cluster in clusters:
            vertices = pts[np.unique(tris[cluster['tris']])]
            cluster['radius'] = float(np.ptp(vertices[:, 1:3], axis=0).max()) / 2
            # Wheel face details are on the outside of the axle and inside its rim.
            inner, outer = np.sort(np.abs(vertices[:, 0]))[[0, -1]]
            cluster['face_start'] = .35 * outer + .65 * inner
    for yc, zc, dy, dz, tlist in remaining:
        if dy > 0.50 or dz > 0.50:
            continue
        best = min(clusters, key=lambda cl: float(np.hypot(cl['y'] - yc, cl['z'] - zc)), default=None)
        if best is None:
            continue
        if float(np.hypot(best['y'] - yc, best['z'] - zc)) <= .15:
            best['tris'].extend(tlist)
        elif include_face_details:
            detail = pts[np.unique(tris[tlist])]
            radius = np.hypot(detail[:, 1] - best['y'], detail[:, 2] - best['z'])
            if np.abs(detail[:, 0]).min() >= best['face_start'] and radius.max() <= best['radius'] + .025:
                best['tris'].extend(tlist)

    clusters.sort(key=lambda c: -c['z'])
    return [np.asarray(c['tris'], dtype=np.int32) for c in clusters]


def _bound_wheel_components(
    mesh: PrimitiveMesh, bones: tuple[str, ...],
) -> list[tuple[np.ndarray, bool]]:
    """Keep the original wheel triangles together, including details disconnected in space."""
    if mesh.rigid_bones is None:
        raise ValueError('Expected bone assignments in the tracked chassis mesh')
    triangle_bones = mesh.rigid_bones[mesh.indices]
    wheels = []
    for bone_id, name in enumerate(bones):
        if not (name.startswith(('W_', 'WD_')) and name.endswith('_BlendBone')):
            continue
        triangles = np.flatnonzero(np.all(triangle_bones == bone_id, axis=1))
        if len(triangles) == 0:
            raise ValueError(f'No chassis triangles bound to {name}')
        longitudinal = mesh.positions[mesh.indices[triangles], 2]
        center = (longitudinal.min() + longitudinal.max()) / 2
        wheels.append((center, triangles, name.startswith('W_')))
    if not wheels:
        raise ValueError('No wheel bones in the tracked chassis')
    wheels.sort(key=lambda wheel: -wheel[0])
    return [(triangles, road_wheel) for _, triangles, road_wheel in wheels]


def _reflect_chassis_longitudinal(mesh: PrimitiveMesh) -> PrimitiveMesh:
    """Convert a chassis with a reversed bind-space Z axis to vehicle space."""
    axes = np.array([1.0, 1.0, -1.0], dtype=np.float32)
    return replace(
        mesh,
        positions=mesh.positions * axes,
        normals=mesh.normals * axes,
        indices=flip_winding(mesh.indices),
        tangents=mesh.tangents * axes if mesh.tangents is not None else None,
        binormals=mesh.binormals * axes if mesh.binormals is not None else None,
    )


def _build_tracked_chassis_nodes(
    chassis_meshes: dict,
    spec: TrackedSpec,
    albedo_rgba: dict[str, np.ndarray],
    vis_nodes: list[dict],
    icon_parts: list,
    detailed_tracks: dict[str, PrimitiveMesh],
    bone_palettes: dict[str, tuple[str, ...]],
) -> int:
    rot_ch = bool(getattr(spec, 'flip_chassis', False))
    track_groups: dict[str, list[PrimitiveMesh]] = {'L': [], 'R': []}
    chass_groups: dict[str, list[PrimitiveMesh]] = {'L': [], 'R': []}
    palettes_by_side = {}
    for cname, cmesh in chassis_meshes.items():
        mean_x = float(cmesh.positions[:, 0].mean())
        side = 'L' if (mean_x > 0.0 if rot_ch else mean_x < 0.0) else 'R'
        if 'track' in cname.lower():
            track_groups[side].append(cmesh)
        else:
            chass_groups[side].append(cmesh)
            if bone_palettes:
                palettes_by_side[side] = bone_palettes[cname]

    max_wheels = 0
    for side in ('L', 'R'):
        if track_groups[side]:
            tmesh = _concat_meshes(track_groups[side])
            track_dava_pos = _bw_to_dava_pos(tmesh.positions, rot_y_180=rot_ch)
            track_dava_nrm = _bw_to_dava_norm(tmesh.normals, rot_y_180=rot_ch)
            track_dava_tan = _bw_to_dava_norm(tmesh.tangents, rot_y_180=rot_ch) if tmesh.tangents is not None else None
            track_dava_bin = _bw_to_dava_norm(tmesh.binormals, rot_y_180=rot_ch) if tmesh.binormals is not None else None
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
            src_side = ('R' if side == 'L' else 'L') if rot_ch else side
            if src_side in detailed_tracks:
                links = detailed_tracks[src_side]
                vis_nodes[-1]['extra_batches'] = [{
                    'lod_index': 0,
                    'positions': _bw_to_dava_pos(links.positions, rot_y_180=rot_ch),
                    'normals': _bw_to_dava_norm(links.normals, rot_y_180=rot_ch),
                    'tangents': _bw_to_dava_norm(links.tangents, rot_y_180=rot_ch) if links.tangents is not None else None,
                    'binormals': _bw_to_dava_norm(links.binormals, rot_y_180=rot_ch) if links.binormals is not None else None,
                    'uvs': links.uvs,
                    'indices': flip_winding(links.indices),
                    'albedo_tex': f'images/{spec.tag}_track_links.tex',
                    'part_key': f'{spec.tag}_track_links',
                    'scroll_track': False,
                }]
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
            icon_parts.append((_bw_to_dava_pos(smesh.positions, rot_y_180=rot_ch), _bw_to_dava_norm(smesh.normals, rot_y_180=rot_ch), smesh.uvs, smesh.indices, albedo_rgba['chassis']))
            if side in palettes_by_side:
                wheel_clusters = _bound_wheel_components(smesh, palettes_by_side[side])
            else:
                wheel_clusters = [
                    (cluster, None) for cluster in
                    _extract_wheel_components(smesh, include_face_details=spec.fit_track_chains)
                ]
            used_mask = np.zeros(len(smesh.indices), dtype=bool)
            for w_idx, (tri_idxs, road_wheel) in enumerate(wheel_clusters, start=1):
                wmask = np.zeros(len(smesh.indices), dtype=bool)
                wmask[tri_idxs] = True
                used_mask |= wmask
                wmesh = _extract_submesh(smesh, wmask)
                vis_nodes.append({
                    'name': f'chassis_wheel_{side}_{w_idx:02d}',
                    'road_wheel': road_wheel,
                    'positions': _bw_to_dava_pos(wmesh.positions, rot_y_180=rot_ch),
                    'normals': _bw_to_dava_norm(wmesh.normals, rot_y_180=rot_ch),
                    'tangents': _bw_to_dava_norm(wmesh.tangents, rot_y_180=rot_ch) if wmesh.tangents is not None else None,
                    'binormals': _bw_to_dava_norm(wmesh.binormals, rot_y_180=rot_ch) if wmesh.binormals is not None else None,
                    'uvs': wmesh.uvs,
                    'indices': flip_winding(wmesh.indices),
                    'mat_name': f'{spec.tag}_wheel_{side}_{w_idx:02d}_mat',
                    'albedo_tex': f'images/{spec.tag}_chassis.tex',
                    'part_key': f'{spec.tag}_chassis',
                })
            max_wheels = max(max_wheels, len(wheel_clusters))
            rem_mask = ~used_mask
            chass_node = {
                'name': f'chassis_chassis_{side}',
                'positions': _bw_to_dava_pos(smesh.positions, rot_y_180=rot_ch),
                'normals': _bw_to_dava_norm(smesh.normals, rot_y_180=rot_ch),
                'tangents': _bw_to_dava_norm(smesh.tangents, rot_y_180=rot_ch) if smesh.tangents is not None else None,
                'binormals': _bw_to_dava_norm(smesh.binormals, rot_y_180=rot_ch) if smesh.binormals is not None else None,
                'uvs': smesh.uvs,
                'indices': flip_winding(smesh.indices),
                'mat_name': f'{spec.tag}_chass_{side}_mat',
                'albedo_tex': f'images/{spec.tag}_chassis.tex',
                'part_key': f'{spec.tag}_chassis',
            }
            if rem_mask.any():
                rem_mesh = _extract_submesh(smesh, rem_mask)
                chass_node['extra_batches'] = [{
                    'force_lod_index': 0,
                    'positions': _bw_to_dava_pos(rem_mesh.positions, rot_y_180=rot_ch),
                    'normals': _bw_to_dava_norm(rem_mesh.normals, rot_y_180=rot_ch),
                    'tangents': _bw_to_dava_norm(rem_mesh.tangents, rot_y_180=rot_ch) if rem_mesh.tangents is not None else None,
                    'binormals': _bw_to_dava_norm(rem_mesh.binormals, rot_y_180=rot_ch) if rem_mesh.binormals is not None else None,
                    'uvs': rem_mesh.uvs,
                    'indices': flip_winding(rem_mesh.indices),
                    'albedo_tex': f'images/{spec.tag}_chassis.tex',
                    'part_key': f'{spec.tag}_chassis',
                    'scroll_track': False,
                }]
            vis_nodes.append(chass_node)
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
        hull_pref = find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'hull', turret_prim=meta.turret_prim)
        turret_pref = find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'turret', turret_prim=meta.turret_prim) or hull_pref
        track_pref = _find_track_tex_prefix(pool, meta.base_path, spec.fallback_track_prefix)
        chassis_pref = find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'chassis', turret_prim=meta.turret_prim)
        tex_jobs: list[tuple[str, str | None]] = [
            ('chassis', chassis_pref),
            ('hull', hull_pref),
            ('turret', turret_pref),
            ('gun', find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'gun', turret_prim=meta.turret_prim) or turret_pref),
            ('track', track_pref or chassis_pref),
        ]
        if meta.has_two_turrets and meta.stock_turret_prim is not None:
            tex_jobs.append(('turret_stock', find_tex_prefix(pool, meta.base_path, spec.tex_stem, 'turret', turret_prim=meta.stock_turret_prim)))
        detailed_tracks = {}
        if spec.detailed_tracks:
            detailed_tracks, links_pref = _read_detailed_tracks(pool, meta.pc_xml)
            tex_jobs.append(('track_links', links_pref))
        albedo_rgba, fallback_maps = export_pbr_maps(pool, client_dir, spec.nation_dir, spec.tag, tex_jobs, record_ao_fallback=False)

        vis_lods = ('lod1', 'lod2', 'lod0', 'lod3', 'lod4')
        chassis_lods = ('lod0', *vis_lods) if spec.detailed_tracks else vis_lods
        chassis_lod, chassis_meshes = read_part_primitives(pool, meta.base_path, 'Chassis', chassis_lods)
        bone_palettes = {}
        if spec.detailed_tracks or spec.use_wheel_bones:
            visual = parse_packed_xml(pool.read(f'{meta.base_path}/normal/{chassis_lod}/Chassis.visual_processed'))
            bone_palettes = {
                render.findtext('geometry/vertices', '').removesuffix('.vertices'):
                    tuple(node.text for node in render.findall('node'))
                for render in visual.iter('renderSet')
            }
            bind_transform = next((
                node.findtext('transform', '') for node in visual.iter('node')
                if node.findtext('identifier') == 'V_BlendBone'
            ), '')
            # The wheel positions and track splines share the chassis bind space.
            # The Škoda's V_BlendBone reverses Z relative to its hull.
            if tuple(map(float, bind_transform.split()[:9])) == (1, 0, 0, 0, 1, 0, 0, 0, -1):
                chassis_meshes = {name: _reflect_chassis_longitudinal(mesh) for name, mesh in chassis_meshes.items()}
                detailed_tracks = {side: _reflect_chassis_longitudinal(mesh) for side, mesh in detailed_tracks.items()}
        old_hull_y = meta.hull_pos[1]
        seat_chassis_meshes(chassis_meshes, -0.015, meta)
        for links in detailed_tracks.values():
            links.positions[:, 1] += meta.hull_pos[1] - old_hull_y

        vis_nodes: list[dict] = []
        icon_parts: list = []
        wheel_pairs = _build_tracked_chassis_nodes(
            chassis_meshes, spec, albedo_rgba, vis_nodes, icon_parts, detailed_tracks, bone_palettes,
        )
        muzzle_map, has_stock_gun, has_stock_turret_gun = append_upper_body_nodes(
            pool, meta, spec.tag, spec.stock, albedo_rgba, vis_lods, vis_nodes, icon_parts,
            double_barrel=spec.double_barrel, recoil_mask_depth=spec.recoil_mask_depth,
        )
        _add_track_hardpoints(vis_nodes, muzzle_map)
        add_hull_effect_hardpoints(pool, meta.base_path, meta.hull_pos, muzzle_map)

        req_turrets = ('turret_01', 'turret_02') if meta.has_two_turrets else ('turret_01',)
        req_guns = tuple(g for g, p in (('gun_02', has_stock_turret_gun), ('gun_03', has_stock_gun), ('gun_05', True)) if p)
        donor_sc2, donor_scg = select_donor_sc2(
            client_dir, spec.nation_dir, turrets=req_turrets, guns=req_guns, min_wheel_pairs=wheel_pairs,
            require_gun_mask=spec.double_barrel or spec.recoil_mask_depth is not None,
        )
        vis_dir = client_dir / f'Data/3d/Tanks/{spec.nation_dir}'
        vis_sc2, vis_scg = _build_tank_sc2_from_template(donor_sc2, donor_scg, spec.tag, vis_nodes, muzzle_dava_map=muzzle_map)
        vis_sc2, vis_scg = break_track_visuals(vis_sc2, vis_scg)
        atomic_write(vis_dir / f'{spec.tag}.sc2.dvpl', dvpl.encode(vis_sc2), replace_symlink=True)
        atomic_write(vis_dir / f'{spec.tag}.scg.dvpl', dvpl.encode(vis_scg), replace_symlink=True)

        build_and_write_collision(pool, client_dir, spec.nation, spec.tag, meta, spec.stock)
        icon_stem = f'{spec.nation}-{spec.tag}'
        if render_icons:
            render_tank_icons(client_dir, icon_stem, icon_parts, pad_big=spec.icon_pad)
        rapid_recoil = spec.burst or spec.gun_tag in HEAT_PER_ROUND
        write_parameters_yaml(
            client_dir, spec.nation, spec.nation_dir, spec.tag, icon_stem,
            vis_nodes, spec.armor_mm, spec.vehicle_class,
            has_stock=(spec.stock is not None), has_stock_turret_gun=has_stock_turret_gun,
            chassis_node_prefix='chassis_',
            recoil_fwd=0.05 if rapid_recoil else 0.75,
            recoil_dists=(0.14, 0.14, 0.14) if rapid_recoil else (0.42, 0.38, 0.36),
            marker_height=2.85, shadow_scale=(3.8, 7.2, 1.8),
            enable_suspension=True,
            suspension_travel=(0.18, 0.22) if spec.hydropneumatic_pitch is not None else (0.09, 0.04),
            fit_track_chains=spec.fit_track_chains,
            double_barrel=spec.double_barrel,
            hydropneumatic_pitch=spec.hydropneumatic_pitch,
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
