//! C-ABI entry points for `libsolbreaker_physics_core`.

use crate::types::*;
use serde_json::Value;
use std::ffi::{c_char, c_void, CStr};
use std::panic::{catch_unwind, AssertUnwindSafe};

thread_local! {
    static UNIFIED_CREATE_ERROR: std::cell::RefCell<String> = const { std::cell::RefCell::new(String::new()) };
}

#[no_mangle]
pub extern "C" fn solbreaker_unified_abi_sizes() -> u64 {
    ((std::mem::size_of::<UnifiedStepCommand>() as u64) << 32)
        | (std::mem::size_of::<UnifiedStepResult>() as u64)
}

#[no_mangle]
pub unsafe extern "C" fn solbreaker_unified_create(
    config_json: *const c_char,
    heights: *const u16,
    height_count: usize,
    meshes: *const UnifiedMeshInput,
    mesh_count: usize,
) -> *mut c_void {
    let result = catch_unwind(AssertUnwindSafe(|| -> Result<UnifiedWorld, String> {
        if config_json.is_null() {
            return Err("Missing unified config JSON".into());
        }
        let cfg: Value = serde_json::from_slice(CStr::from_ptr(config_json).to_bytes())
            .map_err(|e| e.to_string())?;
        if heights.is_null() || !heights.is_aligned() || height_count == 0 {
            return Err("Invalid unified height grid".into());
        }
        let h_slice = std::slice::from_raw_parts(heights, height_count);
        let m_slice = if mesh_count == 0 || meshes.is_null() {
            &[]
        } else {
            std::slice::from_raw_parts(meshes, mesh_count)
        };
        UnifiedWorld::create(&cfg, h_slice, m_slice)
    }));
    match result {
        Ok(Ok(world)) => Box::into_raw(Box::new(world)).cast(),
        Ok(Err(err)) => {
            UNIFIED_CREATE_ERROR.with(|slot| *slot.borrow_mut() = err);
            std::ptr::null_mut()
        }
        Err(_) => {
            UNIFIED_CREATE_ERROR
                .with(|slot| *slot.borrow_mut() = "Panic creating unified physics world".into());
            std::ptr::null_mut()
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn solbreaker_unified_close(handle: *mut c_void) {
    if !handle.is_null() {
        drop(Box::from_raw(handle.cast::<UnifiedWorld>()));
    }
}

#[no_mangle]
pub unsafe extern "C" fn solbreaker_unified_error(
    handle: *mut c_void,
    output: *mut u8,
    capacity: usize,
) -> usize {
    if output.is_null() || capacity == 0 {
        return 0;
    }
    let msg = if handle.is_null() {
        UNIFIED_CREATE_ERROR.with(|slot| slot.borrow().clone())
    } else {
        (&*handle.cast::<UnifiedWorld>()).error.clone()
    };
    let len = msg.len().min(capacity - 1);
    std::ptr::copy_nonoverlapping(msg.as_ptr(), output, len);
    *output.add(len) = 0;
    len
}

#[no_mangle]
pub unsafe extern "C" fn solbreaker_unified_command(
    handle: *mut c_void,
    request_json: *const c_char,
    output: *mut u8,
    capacity: usize,
) -> i32 {
    if handle.is_null() || request_json.is_null() || output.is_null() || capacity == 0 {
        return -1;
    }
    let world = &mut *handle.cast::<UnifiedWorld>();
    let res = catch_unwind(AssertUnwindSafe(|| -> Result<Value, String> {
        let req: Value = serde_json::from_slice(CStr::from_ptr(request_json).to_bytes())
            .map_err(|e| e.to_string())?;
        world.command(&req)
    }));
    match res {
        Ok(Ok(val)) => {
            let bytes = serde_json::to_vec(&val).unwrap();
            if bytes.len() >= capacity {
                world.error = "Unified command buffer too small".into();
                return -5;
            }
            std::ptr::copy_nonoverlapping(bytes.as_ptr(), output, bytes.len());
            bytes.len() as i32
        }
        Ok(Err(err)) => {
            world.error = err;
            -3
        }
        Err(_) => {
            world.error = "Panic in solbreaker_unified_command".into();
            -4
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn solbreaker_unified_step(
    handle: *mut c_void,
    dt: f64,
    commands: *const UnifiedStepCommand,
    command_count: u32,
    outputs: *mut UnifiedStepResult,
    output_capacity: u32,
) -> i32 {
    if handle.is_null() || (command_count > 0 && commands.is_null()) || outputs.is_null() {
        return -1;
    }
    let world = &mut *handle.cast::<UnifiedWorld>();
    let res = catch_unwind(AssertUnwindSafe(
        || -> Result<Vec<UnifiedStepResult>, String> {
            let cmd_slice = if command_count == 0 {
                &[]
            } else {
                std::slice::from_raw_parts(commands, command_count as usize)
            };
            world.step(dt, cmd_slice)
        },
    ));
    match res {
        Ok(Ok(rows)) => {
            if rows.len() > output_capacity as usize {
                world.error = "Unified step output capacity exceeded".into();
                return -5;
            }
            std::ptr::copy_nonoverlapping(rows.as_ptr(), outputs, rows.len());
            rows.len() as i32
        }
        Ok(Err(err)) => {
            world.error = err;
            -3
        }
        Err(_) => {
            world.error = "Panic in solbreaker_unified_step".into();
            -4
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn solbreaker_unified_cast_rays(
    handle: *mut c_void,
    inputs: *const UnifiedRayInput,
    outputs: *mut UnifiedRayOutput,
    count: u32,
) -> i32 {
    if handle.is_null() || (count > 0 && (inputs.is_null() || outputs.is_null())) {
        return -1;
    }
    if count == 0 {
        return 0;
    }
    let world = &*handle.cast::<UnifiedWorld>();
    let res = catch_unwind(AssertUnwindSafe(|| {
        let in_slice = std::slice::from_raw_parts(inputs, count as usize);
        let out_slice = std::slice::from_raw_parts_mut(outputs, count as usize);
        world.cast_static_rays(in_slice, out_slice);
    }));
    match res {
        Ok(()) => 0,
        Err(_) => -4,
    }
}

/// Same endpoints and terrain as cast_rays, returning visibility only.
#[no_mangle]
pub unsafe extern "C" fn solbreaker_unified_visibility(
    handle: *mut c_void,
    inputs: *const UnifiedRayInput,
    outputs: *mut u8,
    count: u32,
) -> i32 {
    if handle.is_null() || (count > 0 && (inputs.is_null() || outputs.is_null() || !inputs.is_aligned())) {
        return -1;
    }
    if count == 0 {
        return 0;
    }
    let world = &*handle.cast::<UnifiedWorld>();
    let result = catch_unwind(AssertUnwindSafe(|| {
        let rays = std::slice::from_raw_parts(inputs, count as usize);
        let mask = std::slice::from_raw_parts_mut(outputs, count as usize);
        world.visibility_mask(rays, mask);
    }));
    if result.is_ok() { 0 } else { -4 }
}

/// Index of the first visible endpoint, or count if the whole group is blocked.
#[no_mangle]
pub unsafe extern "C" fn solbreaker_unified_first_visible(
    handle: *mut c_void,
    inputs: *const UnifiedSightQuery,
    outputs: *mut u8,
    count: u32,
) -> i32 {
    if handle.is_null() || (count > 0 && (inputs.is_null() || outputs.is_null() || !inputs.is_aligned())) {
        return -1;
    }
    if count == 0 {
        return 0;
    }
    let world = &*handle.cast::<UnifiedWorld>();
    let result = catch_unwind(AssertUnwindSafe(|| {
        let queries = std::slice::from_raw_parts(inputs, count as usize);
        let indices = std::slice::from_raw_parts_mut(outputs, count as usize);
        if queries.iter().any(|q| q.count > q.ends.len() as u64) {
            return -2;
        }
        world.first_visible(queries, indices);
        0
    }));
    result.unwrap_or(-4)
}

/// Fast Wavefront OBJ writer for PyBullet collision mesh staging.
///
/// Writes `vert_count` 3D vertices (`f64`, stride 3) and `tri_count` 0-based
/// triangle index triples (`i32`, stride 3) to `path_ptr..path_len` (UTF-8)
/// using `create_new` semantics (`0` = created, `1` = already exists,
/// `-1` = invalid input or I/O error, `-4` = panic).
#[no_mangle]
pub unsafe extern "C" fn solbreaker_write_obj_mesh(
    path_ptr: *const u8,
    path_len: usize,
    verts_ptr: *const f64,
    vert_count: usize,
    tris_ptr: *const i32,
    tri_count: usize,
) -> i32 {
    use std::fs::OpenOptions;
    use std::io::{ErrorKind, Write};

    if path_ptr.is_null()
        || path_len == 0
        || (vert_count > 0 && verts_ptr.is_null())
        || (tri_count > 0 && tris_ptr.is_null())
    {
        return -1;
    }
    let res = catch_unwind(AssertUnwindSafe(|| {
        let path_bytes = std::slice::from_raw_parts(path_ptr, path_len);
        let path_str = match std::str::from_utf8(path_bytes) {
            Ok(s) => s,
            Err(_) => return -1,
        };
        let mut file = match OpenOptions::new().write(true).create_new(true).open(path_str) {
            Ok(f) => f,
            Err(err) if err.kind() == ErrorKind::AlreadyExists => return 1,
            Err(_) => return -1,
        };
        let verts = if vert_count > 0 {
            std::slice::from_raw_parts(verts_ptr, vert_count * 3)
        } else {
            &[]
        };
        let tris = if tri_count > 0 {
            std::slice::from_raw_parts(tris_ptr, tri_count * 3)
        } else {
            &[]
        };
        let mut buf = Vec::with_capacity(vert_count * 48 + tri_count * 24);
        for chunk in verts.chunks_exact(3) {
            let _ = writeln!(buf, "v {} {} {}", chunk[0], chunk[1], chunk[2]);
        }
        for chunk in tris.chunks_exact(3) {
            let _ = writeln!(
                buf,
                "f {} {} {}",
                chunk[0] as i64 + 1,
                chunk[1] as i64 + 1,
                chunk[2] as i64 + 1
            );
        }
        if file.write_all(&buf).is_err() {
            return -1;
        }
        0
    }));
    res.unwrap_or(-4)
}

/// Fast 2D navigation mesh rasterizer matching `Navigation._raster` in `bot_navigation.py`.
///
/// Marks every `(iz, ix)` cell covered by any triangle in `tris_ptr` (within `radius`
/// horizontally and overlapping `[ground + 0.28, ground + height]` vertically) by writing
/// `1` into `marked_ptr[iz * nx + ix]`.
#[no_mangle]
pub unsafe extern "C" fn solbreaker_raster_nav_mesh(
    verts_ptr: *const f64,
    vert_count: usize,
    tris_ptr: *const i32,
    tri_count: usize,
    heights_ptr: *const f64,
    marked_ptr: *mut u8,
    nx: usize,
    nz: usize,
    x0: f64,
    z0: f64,
    cell: f64,
    radius: f64,
    height: f64,
) -> i32 {
    if nx == 0
        || nz == 0
        || cell <= 0.0
        || heights_ptr.is_null()
        || marked_ptr.is_null()
        || (vert_count > 0 && verts_ptr.is_null())
        || (tri_count > 0 && tris_ptr.is_null())
    {
        return -1;
    }
    if tri_count == 0 || vert_count == 0 {
        return 0;
    }
    let res = catch_unwind(AssertUnwindSafe(|| {
        let verts = std::slice::from_raw_parts(verts_ptr, vert_count * 3);
        let tris = std::slice::from_raw_parts(tris_ptr, tri_count * 3);
        let grid_len = nx * nz;
        let heights = std::slice::from_raw_parts(heights_ptr, grid_len);
        let marked = std::slice::from_raw_parts_mut(marked_ptr, grid_len);
        let r2 = radius * radius;
        let inv_cell = 1.0 / cell;
        let nx_max = (nx - 1) as isize;
        let nz_max = (nz - 1) as isize;

        for tri in tris.chunks_exact(3) {
            let i0 = tri[0] as usize;
            let i1 = tri[1] as usize;
            let i2 = tri[2] as usize;
            if i0 >= vert_count || i1 >= vert_count || i2 >= vert_count {
                return -1;
            }
            let p0x = verts[i0 * 3];
            let p0y = verts[i0 * 3 + 1];
            let p0z = verts[i0 * 3 + 2];
            let p1x = verts[i1 * 3];
            let p1y = verts[i1 * 3 + 1];
            let p1z = verts[i1 * 3 + 2];
            let p2x = verts[i2 * 3];
            let p2y = verts[i2 * 3 + 1];
            let p2z = verts[i2 * 3 + 2];

            let low_x = p0x.min(p1x).min(p2x);
            let high_x = p0x.max(p1x).max(p2x);
            let low_y = p0y.min(p1y).min(p2y);
            let high_y = p0y.max(p1y).max(p2y);
            let low_z = p0z.min(p1z).min(p2z);
            let high_z = p0z.max(p1z).max(p2z);

            let ix0 = (((low_x - radius - x0) * inv_cell - 0.5).ceil() as isize).max(0);
            let iz0 = (((low_z - radius - z0) * inv_cell - 0.5).ceil() as isize).max(0);
            let ix1 = (((high_x + radius - x0) * inv_cell - 0.5).floor() as isize).min(nx_max);
            let iz1 = (((high_z + radius - z0) * inv_cell - 0.5).floor() as isize).min(nz_max);
            if ix0 > ix1 || iz0 > iz1 {
                continue;
            }

            let e0x = p1x - p0x;
            let e0y = p1y - p0y;
            let e0z = p1z - p0z;
            let e1x = p2x - p1x;
            let e1z = p2z - p1z;
            let e2x = p0x - p2x;
            let e2z = p0z - p2z;
            let e02x = p2x - p0x;
            let e02y = p2y - p0y;
            let e02z = p2z - p0z;

            let d0_den = (e0x * e0x + e0z * e0z).max(1e-20);
            let d1_den = (e1x * e1x + e1z * e1z).max(1e-20);
            let d2_den = (e2x * e2x + e2z * e2z).max(1e-20);
            let area = e0x * e02z - e0z * e02x;
            let has_area = area.abs() > 1e-8;

            // Cross product (p1 - p0) x (p2 - p0)
            let nx_v = e0y * e02z - e0z * e02y;
            let ny_v = e0z * e02x - e0x * e02z;
            let nz_v = e0x * e02y - e0y * e02x;
            let horizontal = ny_v.abs() > nx_v.hypot(nz_v);
            let inv_ny = if horizontal { 1.0 / ny_v } else { 0.0 };

            for iz in (iz0 as usize)..=(iz1 as usize) {
                let pz = z0 + (iz as f64 + 0.5) * cell;
                let row = iz * nx;
                for ix in (ix0 as usize)..=(ix1 as usize) {
                    let idx = row + ix;
                    if marked[idx] != 0 {
                        continue;
                    }
                    let px = x0 + (ix as f64 + 0.5) * cell;

                    let f0 = (((px - p0x) * e0x + (pz - p0z) * e0z) / d0_den).clamp(0.0, 1.0);
                    let rx0 = px - p0x - f0 * e0x;
                    let rz0 = pz - p0z - f0 * e0z;
                    let mut dist2 = rx0 * rx0 + rz0 * rz0;
                    let s0 = e0x * (pz - p0z) - e0z * (px - p0x);

                    let f1 = (((px - p1x) * e1x + (pz - p1z) * e1z) / d1_den).clamp(0.0, 1.0);
                    let rx1 = px - p1x - f1 * e1x;
                    let rz1 = pz - p1z - f1 * e1z;
                    dist2 = dist2.min(rx1 * rx1 + rz1 * rz1);
                    let s1 = e1x * (pz - p1z) - e1z * (px - p1x);

                    let f2 = (((px - p2x) * e2x + (pz - p2z) * e2z) / d2_den).clamp(0.0, 1.0);
                    let rx2 = px - p2x - f2 * e2x;
                    let rz2 = pz - p2z - f2 * e2z;
                    dist2 = dist2.min(rx2 * rx2 + rz2 * rz2);
                    let s2 = e2x * (pz - p2z) - e2z * (px - p2x);

                    let inside = has_area
                        && (s0.min(s1).min(s2) >= -1e-8 || s0.max(s1).max(s2) <= 1e-8);
                    if !(inside || dist2 <= r2) {
                        continue;
                    }

                    let (bottom, top) = if horizontal {
                        let py = p0y - (nx_v * (px - p0x) + nz_v * (pz - p0z)) * inv_ny;
                        (py, py)
                    } else {
                        (low_y, high_y)
                    };
                    let ground = heights[idx];
                    if top > ground + 0.28 && bottom < ground + height {
                        marked[idx] = 1;
                    }
                }
            }
        }
        0
    }));
    res.unwrap_or(-4)
}

/// Exact directed Dijkstra over the 8-neighbour navigation grid, matching
/// `Navigation._landmark_field` in `solbreaker/bot_navigation.py`.
#[no_mangle]
pub unsafe extern "C" fn solbreaker_nav_landmark_dijkstra(
    edges_ptr: *const u8,
    node_count: usize,
    seed: usize,
    offsets_ptr: *const i32,
    opposites_ptr: *const u8,
    policy_ptr: *const u8,
    costs_ptr: *const u32,
    cost_scale: u32,
    infinity: u32,
    reverse: u8,
    out_dist_ptr: *mut u32,
) -> i32 {
    use std::collections::BinaryHeap;

    if node_count == 0
        || seed >= node_count
        || edges_ptr.is_null()
        || offsets_ptr.is_null()
        || opposites_ptr.is_null()
        || costs_ptr.is_null()
        || out_dist_ptr.is_null()
        || cost_scale >= 256
    {
        return -1;
    }
    let res = catch_unwind(AssertUnwindSafe(|| {
        let edges = std::slice::from_raw_parts(edges_ptr, node_count);
        let offsets = std::slice::from_raw_parts(offsets_ptr, 8);
        let opposites = std::slice::from_raw_parts(opposites_ptr, 8);
        let costs = std::slice::from_raw_parts(costs_ptr, 8 * 256);
        let policy = if policy_ptr.is_null() {
            None
        } else {
            Some(std::slice::from_raw_parts(policy_ptr, node_count * 8))
        };
        let dist = std::slice::from_raw_parts_mut(out_dist_ptr, node_count);
        dist.fill(infinity);
        dist[seed] = 0;

        let rev = reverse != 0;
        let default_val = cost_scale as usize;
        // Encode (cost, node) inverted in a single u64 so BinaryHeap acts as a min-heap
        // without tuple/Reverse overhead.
        let mut heap = BinaryHeap::<u64>::with_capacity(node_count.min(4096));
        heap.push(u64::MAX - (seed as u64));

        while let Some(packed) = heap.pop() {
            let inv = u64::MAX - packed;
            let cost = (inv >> 32) as u32;
            let node = (inv & 0xffff_ffff) as usize;
            if dist[node] != cost {
                continue;
            }
            let mask = edges[node];
            if mask == 0 {
                continue;
            }
            let mut m = mask;
            while m != 0 {
                let bit = m.trailing_zeros() as usize;
                m &= m - 1;
                let other = (node as isize + offsets[bit] as isize) as usize;
                let value = match policy {
                    Some(pol) => {
                        let origin = if rev { other } else { node };
                        let direction = if rev { opposites[bit] as usize } else { bit };
                        pol[origin * 8 + direction] as usize
                    }
                    None => default_val,
                };
                let step_cost = costs[bit * 256 + value];
                let candidate = cost.saturating_add(step_cost);
                if candidate < dist[other] {
                    dist[other] = candidate;
                    heap.push(u64::MAX - (((candidate as u64) << 32) | (other as u64)));
                }
            }
        }
        0
    }));
    res.unwrap_or(-4)
}

#[cfg(test)]
mod tests {
    use super::*;
    use rapier3d_f64::na::Vector3;
    use serde_json::json;
    use tfs_sim_core::Pose;

    fn tank_config(mass: f64, pitch: f64) -> serde_json::Value {
        let bounds = [[-1., 0., -2.], [1., 1., 2.]];
        json!({
            "gravity": 3.53, "pitch_acceleration": 5.0,
            "bounds": [-60., -60., 60., 60.],
            "terrain": {"body": 0, "size": 9, "origin": [-64., -64.],
                        "dimensions": [128., 128.], "vertical": [0., 64.]},
            "entities": [{
                "id": 1, "body": 1, "grounded": false,
                "pose": [0., 32., 0., 0., pitch, 0.],
                "mass": mass, "com": [0., 0., 0.], "inertia": [mass, mass, mass],
                "slope": 0.75, "clearance": 0.35,
                "a": [-1., -1., 1., 1.], "b": [-2., 2., -2., 2.],
                "p": [0., 0., 0., 0.], "weights": [1., 1., 1., 1.],
                "dynamic_bounds": bounds, "chassis_boxes": [bounds],
                "colliders": [{"kind": "box", "center": [0., 0.5, 0.],
                               "half_extents": [1., 0.5, 2.]}]
            }]
        })
    }

    #[test]
    fn fast_tanks_stop_at_thin_walls_in_both_gravity_modes() {
        let vertices = [5., 0., -15., 5., 60., -15., 5., 60., 15., 5., 0., 15.];
        let triangles = [0, 2, 1, 0, 3, 2];
        let wall = UnifiedMeshInput {
            body_id: 2,
            kind: 0,
            vertex_count: 4,
            triangle_count: 2,
            vertices: vertices.as_ptr(),
            triangles: triangles.as_ptr(),
        };
        for gravity in [9.81, 3.53] {
            for speed in [32., 96.] {
                let mut cfg = tank_config(42000., 0.);
                cfg["gravity"] = json!(gravity);
                cfg["entities"][0]["dynamic_bounds"] = json!([[-1., 0., -6.], [1., 1., 6.]]);
                let mut w =
                    UnifiedWorld::create(&cfg, &[0; 81], std::slice::from_ref(&wall)).unwrap();
                let h = w.tanks[&1].rb_handle;
                w.rigid_body_set[h].set_linvel(Vector3::new(speed, 0., 0.), true);
                let mut nearest = 0f64;
                for _ in 0..30 {
                    let result = w.step(1. / 60., &[]).unwrap()[0];
                    nearest = nearest.max(result.pose.x);
                    assert!(result.pose.x < 5., "tunnel at g={gravity}, speed={speed}");
                }
                assert!(nearest > 3.5 && nearest < 4.5, "wall x={nearest}");
                assert!(w.rigid_body_set[h].is_ccd_enabled());
            }
        }
    }

    #[test]
    fn contact_witness_keeps_an_offset_panel_in_body_coordinates() {
        let vertices = [5., 0., -15., 5., 60., -15., 5., 60., 15., 5., 0., 15.];
        let triangles = [0, 2, 1, 0, 3, 2];
        let wall = UnifiedMeshInput {
            body_id: 2,
            kind: 0,
            vertex_count: 4,
            triangle_count: 2,
            vertices: vertices.as_ptr(),
            triangles: triangles.as_ptr(),
        };
        let mut cfg = tank_config(14000., 0.);
        let entry = &mut cfg["entities"][0];
        entry["jet"] = json!(true);
        entry["com"] = json!([0.3, 1.2, 0.1]);
        entry["colliders"].as_array_mut().unwrap().push(json!({
            "kind": "box", "center": [2.85, 3.56, -7.2], "half_extents": [0.18, 1.25, 0.95]
        }));
        let mut w = UnifiedWorld::create(&cfg, &[0; 81], &[wall]).unwrap();
        let h = w.tanks[&1].rb_handle;
        w.rigid_body_set[h].set_linvel(Vector3::new(54., 0., 0.), true);
        for _ in 0..8 {
            w.step(1. / 60., &[]).unwrap();
            if let Some(hit) = w.fall_witnesses.iter().find(|f| f.speed > 15.) {
                let [x, y, z] = hit.local_point;
                assert!((x - 3.03).abs() < 0.001, "panel x={x}");
                assert!((2.30..4.82).contains(&y), "panel y={y}");
                assert!((-8.16..-6.24).contains(&z), "panel z={z}");
                return;
            }
        }
        panic!("no panel impact");
    }

    #[test]
    fn fine_substeps_skip_ccd_only_for_jets() {
        for jet in [false, true] {
            let mut fast = tank_config(16000., 0.);
            fast["entities"][0]["jet"] = json!(jet);
            fast["entities"][0]["dynamic_bounds"] = json!([[-1., 0., -6.], [1., 1., 6.]]);
            let mut w = UnifiedWorld::create(&fast, &[0; 81], &[]).unwrap();
            let h = w.tanks[&1].rb_handle;
            w.rigid_body_set[h].set_linvel(Vector3::new(48., 4., 1.), true);
            w.step(1. / 60., &[]).unwrap();
            assert_eq!(w.rigid_body_set[h].is_ccd_enabled(), !jet);
        }
    }

    #[test]
    fn low_gravity_free_flight_is_mass_independent_and_pitch_sensitive() {
        for (mass, pitch) in [
            (16000.0, 0.0_f64),
            (76000.0, 0.0),
            (33000.0, 0.33),
            (49000.0, -0.5),
        ] {
            let cfg = tank_config(mass, pitch);
            let mut world = UnifiedWorld::create(&cfg, &[0; 81], &[]).unwrap();
            let handle = world.tanks[&1].rb_handle;
            world.rigid_body_set[handle].set_linvel(Vector3::new(8., 4., 1.), true);
            for tick in 1..=120 {
                let t = f64::from(tick) / 60.;
                let result = world.step(1. / 60., &[]).unwrap()[0];
                let [vx, vy, vz] = result.velocity;
                assert!(!world.tanks[&1].grounded);
                assert!((vx - 8.).abs() < 1e-8, "horizontal drag at t={t}: {vx}");
                let down = 3.53 + 5. * pitch.sin().powi(2);
                assert!(
                    (vy - (4. - down * t)).abs() < 1e-8,
                    "t={t} pitch={pitch} vy={vy}"
                );
                assert!((vz - (1. + 5. * pitch.sin() * pitch.cos() * t)).abs() < 1e-8);
                assert!((result.pose.y - (32. + 4. * t - down * t * t / 2.)).abs() < 0.03);
            }
        }
    }

    #[test]
    fn suspension_keeps_exact_bridge_hits_inside_and_outside_the_road_mask() {
        let vertices = [-4., 3., -2., 72., 3., -2., 72., 3., 2., -4., 3., 2.];
        let triangles = [0, 2, 1, 0, 3, 2];
        let bridge = UnifiedMeshInput {
            body_id: 2,
            kind: 0,
            vertex_count: 4,
            triangle_count: 2,
            vertices: vertices.as_ptr(),
            triangles: triangles.as_ptr(),
        };
        let w = UnifiedWorld::create(&tank_config(16000., 0.), &[0; 81], &[bridge]).unwrap();
        assert!(!w.road_mask.may_intersect(9., 7.));
        assert!(w.road_mask.may_intersect(-4., -2.));
        for x in [-3.99, 0., 2., 59., 61., 71.9] {
            for z in [-1.999, 0., 1.999] {
                let (y, n, hit) = w.sample_road_surface(x, z, 3.2);
                assert!(hit && (y - 3.).abs() < 1e-8 && n.y > 0.99);
                assert!(!w.sample_road_surface(x, z, 0.).2);
            }
        }
        assert!(!w.sample_road_surface(8., 2.01, 3.2).2);
    }

    #[test]
    fn heightfield_axes_match_scalar_terrain_height() {
        let size = 33usize;
        let mut heights = vec![0u16; size * size];
        let min_x = -64.0;
        let min_z = -64.0;
        let width = 128.0;
        let depth = 128.0;
        let h_min = -16.0;
        let h_range = 64.0;
        for iz in 0..size {
            for ix in 0..size {
                let x = min_x + ix as f64 * (width / size as f64);
                let z = min_z + iz as f64 * (depth / size as f64);
                let y = 0.08 * x - 0.15 * z + 2.0;
                let raw = ((y - h_min) * 65535.0 / h_range)
                    .round()
                    .clamp(0.0, 65535.0) as u16;
                heights[iz * size + ix] = raw;
            }
        }
        let cfg = json!({
            "gravity": 9.81,
            "bounds": [-60.0, -60.0, 60.0, 60.0],
            "terrain": {
                "body": 0,
                "size": size,
                "origin": [min_x, min_z],
                "dimensions": [width, depth],
                "vertical": [h_min, h_range],
            },
            "entities": []
        });
        let world = UnifiedWorld::create(&cfg, &heights, &[]).expect("create world");
        // A visible ray next to a blocked sample must still get a full
        // query. Include both faces, degenerate lines and a partial chunk.
        let rays: Vec<_> = (0..121)
            .map(|i| {
                let h = if i % 4 == 0 { -18. } else { 18. };
                UnifiedRayInput {
                    start: [-10., h, -8.],
                    end: [-10. + (i % 7) as f64, if i % 3 == 0 { h } else { -h }, -8.],
                }
            })
            .collect();
        let mut hits = vec![UnifiedRayOutput::default(); rays.len()];
        let mut mask = vec![0; rays.len()];
        world.cast_static_rays(&rays, &mut hits);
        world.visibility_mask(&rays, &mut mask);
        let queries: Vec<_> = (0..=10).map(|i| {
            let mut q = UnifiedSightQuery {
                start: [-10., 40., -8.],
                ends: [[-10., -40., -8.]; 10],
                count: 10,
            };
            if i < 10 {
                q.ends[i] = [-10., 40., -7.];
            }
            q
        }).collect();
        let mut first = [0; 11];
        world.first_visible(&queries, &mut first);
        assert_eq!(first, [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
        for (i, hit) in hits.iter().enumerate() {
            assert_eq!(mask[i] != 0, hit.body < 0 || hit.fraction >= 0.999);
        }
        for &(tx, tz) in &[(18.3, -27.4), (-35.1, 19.8), (0.0, 0.0)] {
            let expected = world.heightfield.height(tx, tz);
            let mut out = [UnifiedRayOutput::default(); 1];
            world.cast_static_rays(
                &[UnifiedRayInput {
                    start: [tx, 40.0, tz],
                    end: [tx, -40.0, tz],
                }],
                &mut out,
            );
            assert_eq!(out[0].body, 0);
            assert!(
                (out[0].point[1] - expected).abs() < 0.02,
                "at ({tx}, {tz}): ray_y={} vs expected={expected}",
                out[0].point[1]
            );
        }
    }

    #[test]
    fn orientation_roundtrip_matches_ground_matrix() {
        for (yaw, pitch, roll) in [(0.4, -0.25, 0.12), (-2.1, 0.35, -0.3), (1.57, -0.05, 0.0)] {
            let p = Pose {
                x: 1.0,
                y: 2.0,
                z: -3.0,
                yaw,
                pitch,
                roll,
            };
            let q = quat_from_pose(p);
            let r_na = q.to_rotation_matrix();
            let r_gr = crate::terrain::rotation(p);
            for i in 0..3 {
                for j in 0..3 {
                    assert!(
                        (r_na.matrix()[(i, j)] - r_gr[i][j]).abs() < 1e-12,
                        "mismatch at ({i},{j})"
                    );
                }
            }
            let recovered = pose_from_matrix(Vector3::new(p.x, p.y, p.z), r_na.matrix(), Some(p));
            assert!((recovered.yaw - p.yaw).abs() < 1e-12);
            assert!((recovered.pitch - p.pitch).abs() < 1e-12);
            assert!((recovered.roll - p.roll).abs() < 1e-12);
        }
    }
}
