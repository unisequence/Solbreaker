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
    let res = catch_unwind(AssertUnwindSafe(|| -> Result<Vec<UnifiedStepResult>, String> {
        let cmd_slice = if command_count == 0 {
            &[]
        } else {
            std::slice::from_raw_parts(commands, command_count as usize)
        };
        world.step(dt, cmd_slice)
    }));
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

#[cfg(test)]
mod tests {
    use super::*;
    use rapier3d_f64::na::Vector3;
    use serde_json::json;
    use tfs_sim_core::Pose;

    #[test]
    fn low_gravity_free_flight_is_mass_independent_and_pitch_sensitive() {
        for (mass, pitch) in [
            (16000.0, 0.0_f64),
            (76000.0, 0.0),
            (33000.0, 0.33),
            (49000.0, -0.5),
        ] {
            let bounds = [[-1., 0., -2.], [1., 1., 2.]];
            let cfg = json!({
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
            });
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
                let raw = ((y - h_min) * 65535.0 / h_range).round().clamp(0.0, 65535.0) as u16;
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
