#!/usr/bin/env python3
"""Deterministic 5-scenario 'Blitz-feel' physics benchmark and A/B comparator.

Scenarios:
  1. launch_and_brake: 0 -> top speed -> passive brake stop -> reverse
  2. pivot_and_cornering: stationary pivot + high-speed cornering & recovery
  3. slope_climb_and_hold: 20 deg hill climb & zero-throttle hold + 42 deg wall reject
  4. ramp_jump_and_landing: asymmetric ramp takeoff -> air -> touchdown -> roll-out
  5. wall_slide_and_ram: 30 deg multi-triangle wall slide + off-center tank-on-tank ram
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from solbreaker.arena import Arena
from solbreaker.collision import CollisionWorld, Motion, Pose, matrix
from solbreaker.mesh_files import MeshFiles
from solbreaker.physics_proxy import vehicle_proxies
from solbreaker.terrain import MapTerrain


def _box_vertices(low, high):
    return np.asarray(
        [(x, y, z) for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])],
        dtype=float,
    )


BOX_FACES = np.asarray(
    (
        (0, 1, 3), (0, 3, 2),
        (4, 6, 7), (4, 7, 5),
        (0, 4, 5), (0, 5, 1),
        (2, 3, 7), (2, 7, 6),
        (0, 2, 6), (0, 6, 4),
        (1, 5, 7), (1, 7, 3),
    ),
    dtype=np.int32,
)


def _append_mesh(parts_v, parts_f, verts, faces):
    offset = sum(len(v) for v in parts_v)
    parts_v.append(np.asarray(verts, dtype=float))
    parts_f.append(np.asarray(faces, dtype=np.int32) + offset)


def _oriented_box(center, half_extents, yaw=0.0, pitch=0.0, roll=0.0, subdivide_z=1):
    """Build a triangulated box, optionally subdivided along local Z to create internal seams."""
    hx, hy, hz = half_extents
    zs = np.linspace(-hz, hz, subdivide_z + 1)
    verts = []
    faces = []
    rot = matrix(yaw, pitch, roll)
    center = np.asarray(center, dtype=float)
    for i in range(subdivide_z):
        z0, z1 = float(zs[i]), float(zs[i + 1])
        local = _box_vertices((-hx, -hy, z0), (hx, hy, z1))
        world = local @ rot.T + center
        base = len(verts)
        verts.extend(world)
        faces.extend(BOX_FACES + base)
    return np.asarray(verts, dtype=float), np.asarray(faces, dtype=np.int32)


def make_terrain(height_fn=None, *, size=129, span=256.0, h_min=-16.0, h_range=64.0):
    t = object.__new__(MapTerrain)
    t.size = size
    t.MIN = -span * 0.5
    t.MIN_Z = -span * 0.5
    t.WIDTH = span
    t.DEPTH = span
    t.HEIGHT_MIN = h_min
    t.HEIGHT = h_range
    if height_fn is None:
        raw = round((0.0 - h_min) * 65535.0 / h_range)
        t.heights = np.full(size * size, raw, dtype=np.uint16)
    else:
        xs = t.MIN + np.arange(size, dtype=float) * (t.WIDTH / size)
        zs = t.MIN_Z + np.arange(size, dtype=float) * (t.DEPTH / size)
        gx, gz = np.meshgrid(xs, zs)
        hy = np.vectorize(height_fn)(gx, gz)
        scaled = np.clip(np.rint((hy - h_min) * 65535.0 / h_range), 0, 65535).astype(np.uint16)
        t.heights = scaled.ravel()
    return t


class BenchAssets:
    """Medium-tank-like test vehicle (~36 t, 15.5 m/s forward, 38 deg/s traverse)."""

    def __init__(self, vertices=None, triangles=None):
        self.mesh_files = MeshFiles()
        self.vertices = np.empty((0, 3), dtype=float) if vertices is None else np.asarray(vertices, dtype=float)
        self.triangles = np.empty((0, 3), dtype=np.int32) if triangles is None else np.asarray(triangles, dtype=np.int32)
        self.destructibles = {}
        self.tank_shapes = (
            ('hull', _box_vertices((-1.05, 0.42, -2.75), (1.05, 1.48, 2.75))),
            ('chassis_track_L', _box_vertices((-1.55, 0.0, -2.95), (-1.05, 0.78, 2.95))),
            ('chassis_track_R', _box_vertices((1.05, 0.0, -2.95), (1.55, 0.78, 2.95))),
            ('turret', _box_vertices((-0.95, 0.0, -1.25), (0.95, 0.72, 1.25))),
        )
        self.turret_node = 'turret'
        self.hull_center = (0.0, 0.95, 0.0)
        self.support = (1.30, 2.35)
        self.max_slope = math.radians(35.0)
        self.forward_speed = 56.0 / 3.6  # 15.556 m/s
        self.reverse_speed = 20.0 / 3.6  # 5.556 m/s
        self.rotation_speed = math.radians(38.0)
        self.bounds = (-115.0, -115.0, 115.0, 115.0)
        self.definition = SimpleNamespace(
            nation='ussr',
            name='T_44_Bench',
            mass=36000.0,
            hull=SimpleNamespace(mass=16000.0),
            chassis=SimpleNamespace(mass=8000.0),
            turret=SimpleNamespace(mass=6500.0),
            gun=SimpleNamespace(mass=1800.0),
            engine=SimpleNamespace(mass=2200.0, power=680.0),
            fuel=SimpleNamespace(mass=800.0),
            radio=SimpleNamespace(mass=700.0),
            aiming=SimpleNamespace(turret_position=(0.0, 1.48, 0.15)),
            weapon=None,
            drive=SimpleNamespace(
                engine_power_hp=680.0,
                power_bonus_factor=1.0,
                brake_force=36000.0 * 0.72,
                terrain_resistance=(1.0, 1.1, 1.9),
            ),
        )
        self.contact_proxies = vehicle_proxies(self.tank_shapes, self.turret_node, self.support)

    def prepare_terrain(self, terrain):
        # Generate triangle mesh for terrain so PyBullet dynamic bodies collide with terrain too!
        size = terrain.size
        xs = terrain.MIN + np.arange(size, dtype=float) * (terrain.WIDTH / size)
        zs = terrain.MIN_Z + np.arange(size, dtype=float) * (terrain.DEPTH / size)
        gx, gz = np.meshgrid(xs, zs)
        hy = terrain.HEIGHT_MIN + np.asarray(terrain.heights, dtype=float).reshape(size, size) * (terrain.HEIGHT / 65535.0)
        verts = np.column_stack((gx.ravel(), hy.ravel(), gz.ravel()))
        idx = np.arange(size * size, dtype=np.int32).reshape(size, size)
        a = idx[:-1, :-1].ravel()
        b = idx[:-1, 1:].ravel()
        c = idx[1:, :-1].ravel()
        d = idx[1:, 1:].ravel()
        tris = np.vstack((np.column_stack((a, c, b)), np.column_stack((b, c, d))))
        return self.mesh_files.partition(verts, tris)

    def close(self):
        self.mesh_files.close()


def make_harness(assets: BenchAssets, terrain: MapTerrain, p1=(-0.0, 0.0, -40.0), p2=(40.0, 0.0, 40.0), yaw1=0.0, yaw2=0.0):
    arena = Arena(
        [dict(id=1, nickname='Pilot'), dict(id=2, nickname='Peer')],
        b'',
        terrain,
        now=1.0,
        solo=False,
    )
    arena.ready(1, 1.0)
    arena.ready(2, 1.0)
    arena.started = 1.0
    arena.last_tick = 1.0
    arena.simulation_time = 1.0
    v1 = arena.vehicle_for(1)
    v2 = arena.vehicle_for(2)
    vehicles = {
        v1.entity_id: Pose((p1[0], terrain.height(p1[0], p1[2]) + p1[1], p1[2]), yaw1),
        v2.entity_id: Pose((p2[0], terrain.height(p2[0], p2[2]) + p2[1], p2[2]), yaw2),
    }
    world = CollisionWorld(assets, terrain, vehicles=vehicles, experimental_ground_impacts=True)
    arena.world = world
    for v in (v1, v2):
        v.definition = assets.definition
        v.pose = world.poses[v.entity_id]
    return arena, world, v1, v2


def step_arena(arena: Arena, v1, flags1: int, *, v2=None, flags2: int = 0, dt: float = 1.0 / 60.0):
    now = arena.simulation_time + dt
    v1.flags = flags1
    v1.last_input = now
    if v2 is not None:
        v2.flags = flags2
        v2.last_input = now
    arena.step(now)


def angular_rate(prev_pose: Pose, cur_pose: Pose, dt: float):
    before = matrix(prev_pose.yaw, prev_pose.pitch, prev_pose.roll)
    after = matrix(cur_pose.yaw, cur_pose.pitch, cur_pose.roll)
    rel = after @ before.T
    vec = np.array((rel[2, 1] - rel[1, 2], rel[0, 2] - rel[2, 0], rel[1, 0] - rel[0, 1]), dtype=float)
    sine = 0.5 * float(np.linalg.norm(vec))
    cosine = max(-1.0, min(1.0, (float(np.trace(rel)) - 1.0) * 0.5))
    angle = math.atan2(sine, cosine)
    if angle <= 1e-10 or sine <= 1e-10:
        return np.zeros(3)
    return vec * (angle / (2.0 * sine * dt))


def scenario_launch_and_brake():
    terrain = make_terrain()
    assets = BenchAssets()
    arena, world, v1, _ = make_harness(assets, terrain, p1=(0.0, 0.0, -60.0))
    dt = arena.STEP
    speeds, pitches, zs = [], [], []
    try:
        # 210 steps (3.5s) full forward
        for _ in range(210):
            step_arena(arena, v1, 1, dt=dt)
            speeds.append(float(v1.speed))
            pitches.append(math.degrees(v1.pose.pitch))
            zs.append(float(v1.pose.position[2]))
        z_before_brake = v1.pose.position[2]
        speed_before_brake = v1.speed
        # 90 steps (1.5s) coast/passive brake (flags=0)
        stop_step = None
        brake_pitches = []
        for i in range(90):
            step_arena(arena, v1, 0, dt=dt)
            speeds.append(float(v1.speed))
            brake_pitches.append(math.degrees(v1.pose.pitch))
            if stop_step is None and abs(v1.speed) < 0.05:
                stop_step = i + 1
        stop_dist = v1.pose.position[2] - z_before_brake
        # 90 steps (1.5s) reverse (flags=2)
        for _ in range(90):
            step_arena(arena, v1, 2, dt=dt)
            speeds.append(float(v1.speed))
        return {
            'speed_1s': round(speeds[59], 4),
            'speed_2s': round(speeds[119], 4),
            'speed_3_5s': round(speed_before_brake, 4),
            'launch_distance_3_5s': round(z_before_brake - (-60.0), 4),
            'peak_squat_pitch_deg': round(min(pitches), 4),
            'passive_stop_time_s': round((stop_step or 90) * dt, 4),
            'passive_stop_dist_m': round(stop_dist, 4),
            'peak_dive_pitch_deg': round(max(brake_pitches), 4),
            'reverse_speed_1_5s': round(v1.speed, 4),
        }
    finally:
        arena.close()
        assets.close()


def scenario_pivot_and_cornering():
    terrain = make_terrain()
    assets = BenchAssets()
    arena, world, v1, _ = make_harness(assets, terrain, p1=(0.0, 0.0, -40.0))
    dt = arena.STEP
    try:
        # Part A: 120 steps (2.0s) stationary right pivot (flags=8)
        for _ in range(120):
            step_arena(arena, v1, 8, dt=dt)
        pivot_yaw_deg = math.degrees(v1.pose.yaw)
        pivot_drift_m = math.hypot(v1.pose.position[0], v1.pose.position[2] - (-40.0))

        # Part B: High-speed cornering from 15.0 m/s
        eid = v1.entity_id
        world.relocate_training_body(eid, Pose((0.0, terrain.height(0.0, -40.0), -40.0), 0.0))
        v1.pose = world.poses[eid]
        v1.speed = 15.0
        world.motion[eid].velocity = (0.0, 0.0, 15.0)
        slips, rolls, turn_speeds = [], [], []
        prev_yaw = v1.pose.yaw
        yaw_rates = []
        for _ in range(150):  # 2.5s W+D
            step_arena(arena, v1, 1 | 8, dt=dt)
            vx, _, vz = world.motion[eid].velocity
            fx, fz = math.sin(v1.pose.yaw), math.cos(v1.pose.yaw)
            slip = abs(vx * fz - vz * fx)
            slips.append(slip)
            rolls.append(math.degrees(v1.pose.roll))
            turn_speeds.append(float(v1.speed))
            dyaw = math.remainder(v1.pose.yaw - prev_yaw, math.tau)
            yaw_rates.append(math.degrees(dyaw / dt))
            prev_yaw = v1.pose.yaw

        # 60 steps (1.0s) straight W recovery
        for _ in range(60):
            step_arena(arena, v1, 1, dt=dt)
        vx, _, vz = world.motion[eid].velocity
        fx, fz = math.sin(v1.pose.yaw), math.cos(v1.pose.yaw)
        recovery_slip = abs(vx * fz - vz * fx)

        # Part C: Super-speed (34 m/s / ~122 km/h) drift & recovery check
        assets.forward_speed = 34.0
        world.relocate_training_body(eid, Pose((0.0, terrain.height(0.0, -40.0), -40.0), 0.0))
        v1.pose = world.poses[eid]
        v1.speed = 34.0
        world.motion[eid].velocity = (0.0, 0.0, 34.0)
        world.ground_motion[eid].velocity = (0.0, 34.0)
        world.ground_motion[eid].active = True
        fast_slip_angles = []
        for frame in range(96):
            step_arena(arena, v1, 1 | (8 if frame < 36 else 0), dt=dt)
            vx, _, vz = world.motion[eid].velocity
            if math.hypot(vx, vz) > 0.5:
                fast_slip_angles.append(
                    abs(math.degrees(math.remainder(v1.pose.yaw - math.atan2(vx, vz), math.tau)))
                )

        return {
            'pivot_yaw_2s_deg': round(pivot_yaw_deg, 4),
            'pivot_center_drift_m': round(pivot_drift_m, 4),
            'mean_turn_rate_deg_s': round(float(np.mean(yaw_rates[15:])), 4),
            'normal_15ms_lateral_slip': round(max(slips), 4),
            'peak_roll_lean_deg': round(max(abs(r) for r in rolls), 4),
            'signed_steady_roll_deg': round(float(np.mean(rolls[-30:])), 4),
            'min_corner_speed_m_s': round(min(turn_speeds), 4),
            'fast_34ms_peak_slip_deg': round(max(fast_slip_angles[:36]), 4),
            'fast_34ms_recovered_slip_deg': round(fast_slip_angles[-1], 4),
        }
    finally:
        arena.close()
        assets.close()


def scenario_slope_climb_and_hold():
    # Smooth 20 deg hill for x < 0 (z from -10 to +30), steep 42 deg wall for x > 20 (z from -5 to +15)
    slope_20 = math.tan(math.radians(20.0))
    slope_42 = math.tan(math.radians(42.0))

    def height_fn(x, z):
        if x < 10.0:
            if z <= -10.0:
                return 0.0
            if z >= 30.0:
                return 40.0 * slope_20
            # Smooth C1 transition over 4m at toe
            if z < -6.0:
                t = (z - (-10.0)) / 4.0
                return 0.5 * 4.0 * slope_20 * t * t
            return (z - (-8.0)) * slope_20
        else:
            if z <= -5.0:
                return 0.0
            if z >= 15.0:
                return 20.0 * slope_42
            return (z - (-5.0)) * slope_42

    terrain = make_terrain(height_fn)
    assets = BenchAssets()
    arena, world, v1, _ = make_harness(assets, terrain, p1=(-20.0, 0.0, -12.0))
    dt = arena.STEP
    try:
        eid = v1.entity_id
        v1.speed = 9.0
        world.motion[eid].velocity = (0.0, 0.0, 9.0)
        # Part A: Climb 20 deg slope for 2.5s (150 steps), then release controls for 2.0s (120 steps)
        for _ in range(150):
            step_arena(arena, v1, 1, dt=dt)
        climb_y = v1.pose.position[1]
        climb_z = v1.pose.position[2]
        climb_pitch_deg = math.degrees(v1.pose.pitch)

        # Let it brake to rest (first 45 steps), then measure hill-hold drift over final 75 steps (1.25s)
        for _ in range(45):
            step_arena(arena, v1, 0, dt=dt)
        hold_anchor = v1.pose.position
        for _ in range(75):
            step_arena(arena, v1, 0, dt=dt)
        hold_drift = math.dist(hold_anchor, v1.pose.position)

        # Part B: Approach 42 deg slope (> max_slope=35 deg) at x=35
        start_pose = world.ground_pose(35.0, -10.0, 0.0, entity=eid)
        world.relocate_training_body(eid, start_pose)
        v1.pose = world.poses[eid]
        v1.speed = 10.0
        world.motion[eid].velocity = (0.0, 0.0, 10.0)
        max_steep_y = v1.pose.position[1]
        for _ in range(150):
            step_arena(arena, v1, 1, dt=dt)
            max_steep_y = max(max_steep_y, v1.pose.position[1])

        return {
            'walkable_climb_y_m': round(climb_y, 4),
            'walkable_climb_z_m': round(climb_z, 4),
            'walkable_pitch_deg': round(climb_pitch_deg, 4),
            'hill_hold_drift_1_25s_m': round(hold_drift, 5),
            'steep_42deg_max_y_m': round(max_steep_y, 4),
        }
    finally:
        arena.close()
        assets.close()


def scenario_ramp_jump_and_landing():
    # Build an 18 deg static ramp from z=-12 to z=+4 (height ~5.2m * tan(18) = 5.2m? Wait: length 16m * tan(16 deg) = 4.58m;
    # let's make length 14m * sin(14 deg) -> ~2.4m drop so tank lands cleanly without dying, with 3 deg roll bank!)
    parts_v, parts_f = [], []
    # Ramp centered at z=-3, half-length 8.5m, pitched nose-up (-14 deg) and rolled (+3.5 deg) so right track is slightly higher
    rv, rf = _oriented_box(
        center=(0.0, 0.85, -3.0),
        half_extents=(4.5, 1.2, 8.5),
        yaw=0.0,
        pitch=-math.radians(14.0),
        roll=math.radians(3.5),
        subdivide_z=4,
    )
    _append_mesh(parts_v, parts_f, rv, rf)
    terrain = make_terrain()
    assets = BenchAssets(np.vstack(parts_v), np.vstack(parts_f))
    arena, world, v1, _ = make_harness(assets, terrain, p1=(0.0, 0.0, -26.0))
    dt = arena.STEP
    try:
        eid = v1.entity_id
        v1.speed = 14.5
        world.motion[eid].velocity = (0.0, 0.0, 14.5)
        ys, grounded_flags, dynamic_flags = [], [], []
        omegas = []
        prev_pose = v1.pose
        regime_switches = 0
        prev_dyn = False
        prev_grounded = True
        grounded_switches = 0
        fall_damage_events = 0
        arena_events = []

        for step in range(240):  # 4.0s
            step_arena(arena, v1, 1, dt=dt)
            cur_pose = v1.pose
            ys.append(float(cur_pose.position[1]))
            g = bool(world.motion[eid].grounded)
            d = eid in world.dynamic_bodies
            grounded_flags.append(g)
            dynamic_flags.append(d)
            if d != prev_dyn:
                regime_switches += 1
                prev_dyn = d
            if g != prev_grounded:
                grounded_switches += 1
                prev_grounded = g
            omegas.append(angular_rate(prev_pose, cur_pose, dt))
            prev_pose = cur_pose
            for ev in arena.drain_events():
                arena_events.append(ev.kind)
                if ev.kind == 'damage':
                    fall_damage_events += 1

        jerks = [float(np.linalg.norm(omegas[i] - omegas[i - 1]) / dt) for i in range(1, len(omegas))]
        air_indices = [i for i, g in enumerate(grounded_flags) if not g]
        apex_y = max(ys)
        # Find touchdown: first grounded=True after apex (or minimum y after apex)
        apex_idx = int(np.argmax(ys))
        after_apex = ys[apex_idx:]
        # Find first local minimum after apex (initial touchdown compression)
        min_after_idx = apex_idx
        for i in range(apex_idx + 1, len(ys) - 1):
            if ys[i] <= 0.35 and ys[i] <= ys[i - 1] and ys[i] <= ys[i + 1]:
                min_after_idx = i
                break
        else:
            min_after_idx = int(apex_idx + np.argmin(after_apex))
        rebound_peak = max(ys[min_after_idx:]) - ys[min_after_idx]

        return {
            'apex_y_m': round(apex_y, 4),
            'air_time_s': round(len(air_indices) * dt, 4),
            'dynamic_regime_switches': regime_switches,
            'grounded_state_switches': grounded_switches,
            'max_angular_jerk_rad_s2': round(max(jerks) if jerks else 0.0, 3),
            'post_touchdown_rebound_m': round(rebound_peak, 4),
            'final_z_m': round(v1.pose.position[2], 4),
            'final_speed_m_s': round(v1.speed, 4),
            'final_roll_deg': round(math.degrees(v1.pose.roll), 4),
        }
    finally:
        arena.close()
        assets.close()


def scenario_wall_slide_and_ram():
    # Part A: Wall angled at 30 deg across +Z path (normal pointing (-cos30, 0, -sin30)), subdivided into 8 segments
    wall_yaw = math.radians(-30.0)  # tangent along (-sin30, 0, cos30)
    wv, wf = _oriented_box(
        center=(1.8, 1.5, 8.0),
        half_extents=(0.6, 2.0, 18.0),
        yaw=wall_yaw,
        subdivide_z=8,
    )
    terrain = make_terrain()
    assets = BenchAssets(wv, wf)
    arena, world, v1, v2 = make_harness(
        assets, terrain,
        p1=(0.0, 0.0, -10.0),
        p2=(40.0, 0.0, -10.0),
    )
    dt = arena.STEP
    try:
        eid1, eid2 = v1.entity_id, v2.entity_id
        v1.speed = 14.0
        world.motion[eid1].velocity = (0.0, 0.0, 14.0)
        snag_frames = 0
        max_wall_roll = 0.0
        for _ in range(120):  # 2.0s holding W into 30 deg wall
            prev_pos = v1.pose.position
            step_arena(arena, v1, 1, dt=dt)
            step_dist = math.hypot(v1.pose.position[0] - prev_pos[0], v1.pose.position[2] - prev_pos[2])
            if step_dist < 0.01:
                snag_frames += 1
            max_wall_roll = max(max_wall_roll, abs(math.degrees(v1.pose.roll)))
        wall_final_z = v1.pose.position[2]
        wall_final_x = v1.pose.position[0]
        wall_final_yaw_deg = math.degrees(v1.pose.yaw)
        wall_final_speed = v1.speed

        # Part B: Tank-on-tank ram on open ground (x=40)
        p_att = world.ground_pose(40.6, -22.0, 0.0, entity=eid1)
        p_tgt = world.ground_pose(40.0, -8.0, math.radians(15.0), entity=eid2)
        world.relocate_training_body(eid1, p_att)
        world.relocate_training_body(eid2, p_tgt)
        v1.pose = world.poses[eid1]
        v2.pose = world.poses[eid2]
        v1.speed = 14.5
        v2.speed = 0.0
        world.motion[eid1].velocity = (0.0, 0.0, 14.5)
        world.motion[eid2].velocity = (0.0, 0.0, 0.0)
        arena.drain_events()

        ram_energies = []
        max_tgt_speed = 0.0
        initial_tgt_yaw = v2.pose.yaw
        for _ in range(90):  # 1.5s
            step_arena(arena, v1, 1, v2=v2, flags2=0, dt=dt)
            for imp in world.last_ground_impacts:
                if imp.get('ram'):
                    ram_energies.append(float(imp['ram_energy']))
            for imp in getattr(world, 'air_ram_impacts', {}).values():
                if imp.get('ram'):
                    ram_energies.append(float(imp['ram_energy']))
            tgt_v = world.motion[eid2].velocity
            max_tgt_speed = max(max_tgt_speed, math.hypot(tgt_v[0], tgt_v[2]))
        tgt_disp = math.hypot(v2.pose.position[0] - 40.0, v2.pose.position[2] - (-8.0))
        tgt_yaw_delta_deg = math.degrees(math.remainder(v2.pose.yaw - initial_tgt_yaw, math.tau))

        return {
            'wall_final_x_m': round(wall_final_x, 4),
            'wall_final_z_m': round(wall_final_z, 4),
            'wall_final_yaw_deg': round(wall_final_yaw_deg, 4),
            'wall_final_speed_m_s': round(wall_final_speed, 4),
            'wall_snag_frames': snag_frames,
            'wall_max_roll_deg': round(max_wall_roll, 4),
            'ram_peak_energy_j': round(max(ram_energies) if ram_energies else 0.0, 1),
            'ram_target_peak_speed_m_s': round(max_tgt_speed, 4),
            'ram_target_displacement_m': round(tgt_disp, 4),
            'ram_target_yaw_delta_deg': round(tgt_yaw_delta_deg, 4),
        }
    finally:
        arena.close()
        assets.close()


def run_all():
    started = time.perf_counter()
    results = {
        'backend': os.environ.get('SOLBREAKER_PHYSICS_CORE', 'split_v055'),
        'scenarios': {
            '1_launch_and_brake': scenario_launch_and_brake(),
            '2_pivot_and_cornering': scenario_pivot_and_cornering(),
            '3_slope_climb_and_hold': scenario_slope_climb_and_hold(),
            '4_ramp_jump_and_landing': scenario_ramp_jump_and_landing(),
            '5_wall_slide_and_ram': scenario_wall_slide_and_ram(),
        },
        'elapsed_ms': round((time.perf_counter() - started) * 1000.0, 2),
    }
    return results


def compare_reports(ref: dict, cur: dict):
    print(f"=== Physics Feel Comparison: {ref.get('backend')} -> {cur.get('backend')} ===")
    print(f"Elapsed: {ref.get('elapsed_ms')} ms -> {cur.get('elapsed_ms')} ms\n")
    for scen_name, ref_metrics in ref['scenarios'].items():
        cur_metrics = cur['scenarios'].get(scen_name, {})
        print(f"[{scen_name}]")
        for k, rv in ref_metrics.items():
            cv = cur_metrics.get(k)
            if isinstance(rv, (int, float)) and isinstance(cv, (int, float)):
                diff = cv - rv
                print(f"  {k:30s}: ref={rv:10.4f} | cur={cv:10.4f} | diff={diff:+10.4f}")
            else:
                print(f"  {k:30s}: ref={rv} | cur={cv}")
        print()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--save', type=Path, help='Write benchmark JSON to path')
    parser.add_argument('--compare', type=Path, help='Compare current run against saved reference JSON')
    args = parser.parse_args()

    report = run_all()
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(f'Saved benchmark report to {args.save}')
    if args.compare:
        ref = json.loads(args.compare.read_text(encoding='utf-8'))
        compare_reports(ref, report)
    else:
        print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
