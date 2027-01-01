//! Core FFI structs, collision groups, vehicle specs, and pose math helpers.

use crate::terrain::{self, Heightfield};
use crate::vector;
use rapier3d_f64::na::{Isometry3, Matrix3, Point3, Quaternion, UnitQuaternion, Vector3};
use rapier3d_f64::prelude::*;
use serde_json::Value;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::f64::consts::{FRAC_PI_2, PI, TAU};
use tfs_sim_core::Pose;

pub(crate) const GROUP_TERRAIN: Group = Group::GROUP_1;
pub(crate) const GROUP_MAP_SOLID: Group = Group::GROUP_2;
pub(crate) const GROUP_BREAKABLE: Group = Group::GROUP_3;
pub(crate) const GROUP_TANK_NORMAL: Group = Group::GROUP_4;
pub(crate) const GROUP_TANK_ZONE: Group = Group::GROUP_5;

pub const CMD_HAS_DRIVE: u32 = 1 << 0;
pub const CMD_INSTANT_BRAKE: u32 = 1 << 1;
pub const CMD_PILOTED_FLIGHT: u32 = 1 << 2;
pub const CMD_STATELESS: u32 = 1 << 3;

pub const OUT_MOVED: u32 = 1 << 0;
pub const OUT_GROUNDED: u32 = 1 << 1;
pub const OUT_BLOCKED: u32 = 1 << 2;
pub const OUT_REBASED: u32 = 1 << 3;

#[repr(C)]
#[derive(Clone, Copy)]
pub struct UnifiedMeshInput {
    pub body_id: i32,
    pub kind: u32, // 0 = solid map, 1 = breakable
    pub vertex_count: u32,
    pub triangle_count: u32,
    pub vertices: *const f64,
    pub triangles: *const u32,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct UnifiedStepCommand {
    pub entity: u32,
    pub flags: u32,
    pub vx_cmd: f64,
    pub vz_cmd: f64,
    pub yaw_rate_cmd: f64,
    pub track_yaw_rate: f64,
    pub max_long_accel: f64,
    pub grip_accel: f64,
    pub effort: [f64; 3],
    pub turret_yaw: f64,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct UnifiedStepResult {
    pub entity: u32,
    pub flags: u32,
    pub contact_kind: i32,
    pub event_flags: u32,
    pub pose: Pose,
    pub road: Pose,
    pub velocity: [f64; 3],
    pub angular_velocity: [f64; 3],
    pub rotation_row0: [f64; 3],
    pub rotation_row1: [f64; 3],
    pub rotation_row2: [f64; 3],
    pub auto_recovery_remaining: f64,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct UnifiedRayInput {
    pub start: [f64; 3],
    pub end: [f64; 3],
}

/// A centre line and up to nine ordered vehicle samples, all from one eye.
#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct UnifiedSightQuery {
    pub start: [f64; 3],
    pub ends: [[f64; 3]; 10],
    pub count: u64,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct UnifiedRayOutput {
    pub body: i32,
    pub link: i32,
    pub fraction: f64,
    pub point: [f64; 3],
    pub normal: [f64; 3],
}

#[derive(Clone)]
pub(crate) struct Station {
    pub(crate) a: f64,
    pub(crate) b: f64,
    pub(crate) p: f64,
    pub(crate) weight: f64,
    pub(crate) preload: f64,
}

#[derive(Clone)]
pub(crate) struct TankSpec {
    pub(crate) body_id: i32,
    pub(crate) mass: f64,
    pub(crate) local_com: Point3<f64>,
    pub(crate) inertia_diag: Vector3<f64>,
    pub(crate) stations: Vec<Station>,
    pub(crate) var_a: f64,
    pub(crate) var_b: f64,
    pub(crate) max_slope: f64,
    pub(crate) hull_clearance: f64,
    pub(crate) chassis_boxes: Vec<([f64; 3], [f64; 3])>,
    pub(crate) dynamic_bounds: ([f64; 3], [f64; 3]),
    pub(crate) jet: bool,
    pub(crate) compound_shape: SharedShape,
}

pub(crate) struct TankBody {
    pub(crate) spec: TankSpec,
    pub(crate) rb_handle: RigidBodyHandle,
    pub(crate) col_handle: ColliderHandle,
    pub(crate) present: bool,
    pub(crate) frozen: bool,
    pub(crate) in_zone: bool,
    pub(crate) grounded: bool,
    pub(crate) sandbox_landing: bool,
    pub(crate) pose: Pose,
    pub(crate) road: Pose,
    pub(crate) turret_yaw: f64,
    pub(crate) bounds_override: Option<[f64; 4]>,
    pub(crate) circle: Option<[f64; 3]>,
    pub(crate) fall_peak_y: f64,
    pub(crate) fall_episode: u32,
    pub(crate) fall_gap_steps: u32,
    pub(crate) stationary_anchor: Option<[f64; 3]>,
    pub(crate) stationary_time: f64,
    pub(crate) restore_air_damping: bool,
    pub(crate) last_contact_kind: i32,
    pub(crate) deep_static_embed: bool,
}

#[derive(Clone)]
pub(crate) struct RamRecord {
    pub(crate) entity_a: u32,
    pub(crate) entity_b: u32,
    pub(crate) airborne: bool,
    pub(crate) closing_speed: f64,
    pub(crate) separation: f64,
    pub(crate) point_a: [f64; 3],
    pub(crate) point_b: [f64; 3],
    pub(crate) normal_xz: [f64; 2],
    pub(crate) normal_impulse: f64,
    pub(crate) tangent_impulse: f64,
    pub(crate) mass_a: f64,
    pub(crate) mass_b: f64,
    pub(crate) velocity_a: [f64; 2],
    pub(crate) velocity_b: [f64; 2],
    pub(crate) yaw_rate_a: f64,
    pub(crate) yaw_rate_b: f64,
    pub(crate) ram: bool,
    pub(crate) ram_energy: f64,
    pub(crate) ram_energy_a: f64,
    pub(crate) ram_energy_b: f64,
}

#[derive(Clone)]
pub(crate) struct FallWitness {
    pub(crate) entity: u32,
    pub(crate) episode: u32,
    pub(crate) local_point: [f64; 3],
    pub(crate) local_normal: [f64; 3],
    pub(crate) world_point: [f64; 3],
    pub(crate) world_normal: [f64; 3],
    pub(crate) speed: f64,
    pub(crate) center_closing: f64,
    pub(crate) drop_height: f64,
}

pub struct UnifiedWorld {
    pub error: String,
    pub(crate) gravity: f64,
    pub(crate) pitch_acceleration: f64,
    pub(crate) skin: f64,
    pub(crate) support_reach: f64,
    pub(crate) suspension_travel: f64,
    pub(crate) suspension_omega: f64,
    pub(crate) angular_omega: f64,
    pub(crate) default_bounds: [f64; 4],
    pub(crate) tank_collisions: bool,
    pub(crate) collision_zone: Option<[f64; 3]>,

    pub(crate) heightfield: Heightfield,
    pub(crate) road_mask: terrain::RoadMask,
    pub(crate) map_aabb: Option<([f64; 3], [f64; 3])>,

    pub(crate) rigid_body_set: RigidBodySet,
    pub(crate) collider_set: ColliderSet,
    pub(crate) integration_parameters: IntegrationParameters,
    pub(crate) physics_pipeline: PhysicsPipeline,
    pub(crate) island_manager: IslandManager,
    pub(crate) broad_phase: DefaultBroadPhase,
    pub(crate) narrow_phase: NarrowPhase,
    pub(crate) impulse_joint_set: ImpulseJointSet,
    pub(crate) multibody_joint_set: MultibodyJointSet,
    pub(crate) ccd_solver: CCDSolver,
    pub(crate) query_pipeline: QueryPipeline,

    pub(crate) collider_to_body_id: HashMap<ColliderHandle, i32>,
    pub(crate) collider_to_entity: HashMap<ColliderHandle, u32>,
    pub(crate) solid_map_colliders: HashSet<ColliderHandle>,
    pub(crate) breakable_keys: BTreeMap<String, Vec<(i32, ColliderHandle)>>,
    pub(crate) collider_breakable_key: HashMap<ColliderHandle, String>,
    pub(crate) parked_props: BTreeMap<String, Vec<(i32, ColliderHandle)>>,

    pub(crate) tanks: BTreeMap<u32, TankBody>,

    // Per-step / accumulated events
    pub(crate) destroyed_events: Vec<(Value, [f64; 2])>,
    pub(crate) fall_witnesses: Vec<FallWitness>,
    pub(crate) ram_records: Vec<RamRecord>,
    pub(crate) recoveries: Vec<(u32, [f64; 3], [f64; 3])>,
    pub(crate) orientation_resets: Vec<(u32, Pose)>,
    pub(crate) ram_clear_steps: BTreeMap<(u32, u32), u32>,
}

pub(crate) fn quat_from_pose(pose: Pose) -> UnitQuaternion<f64> {
    let [qx, qy, qz, qw] = terrain::quaternion(pose);
    UnitQuaternion::new_normalize(Quaternion::new(qw, qx, qy, qz))
}

pub(crate) fn isometry_from_pose(pose: Pose) -> Isometry3<f64> {
    Isometry3::from_parts(
        Vector3::new(pose.x, pose.y, pose.z).into(),
        quat_from_pose(pose),
    )
}

pub(crate) fn nearest_turn(value: f64, previous: f64) -> f64 {
    value + TAU * ((previous - value) / TAU).round()
}

pub(crate) fn pose_from_matrix(origin: Vector3<f64>, rot: &Matrix3<f64>, reference: Option<Pose>) -> Pose {
    let sine = (-rot[(1, 2)]).clamp(-1.0, 1.0);
    let cosine = rot[(0, 2)].hypot(rot[(2, 2)]);
    if cosine <= 1e-7 {
        let mut pitch = FRAC_PI_2.copysign(sine);
        let (yaw, roll) = if sine >= 0.0 {
            let combined = rot[(0, 1)].atan2(rot[(0, 0)]);
            if let Some(ref_p) = reference {
                let c = nearest_turn(combined, ref_p.yaw - ref_p.roll);
                let y = (c + ref_p.yaw + ref_p.roll) * 0.5;
                (y, y - c)
            } else {
                (combined, 0.0)
            }
        } else {
            let combined = (-rot[(0, 1)]).atan2(rot[(0, 0)]);
            if let Some(ref_p) = reference {
                let c = nearest_turn(combined, ref_p.yaw + ref_p.roll);
                let y = (c + ref_p.yaw - ref_p.roll) * 0.5;
                (y, c - y)
            } else {
                (combined, 0.0)
            }
        };
        if let Some(ref_p) = reference {
            pitch = nearest_turn(pitch, ref_p.pitch);
        }
        return Pose {
            x: origin.x,
            y: origin.y,
            z: origin.z,
            yaw,
            pitch,
            roll,
        };
    }

    let pitch = sine.atan2(cosine);
    let yaw = rot[(0, 2)].atan2(rot[(2, 2)]);
    let roll = rot[(1, 0)].atan2(rot[(1, 1)]);
    let Some(ref_p) = reference else {
        return Pose {
            x: origin.x,
            y: origin.y,
            z: origin.z,
            yaw,
            pitch,
            roll,
        };
    };
    let candidates = [
        [yaw, pitch, roll],
        [yaw + PI, PI - pitch, roll + PI],
    ];
    let ref_angles = [ref_p.yaw, ref_p.pitch, ref_p.roll];
    let mut best = [yaw, pitch, roll];
    let mut best_dist = f64::INFINITY;
    for cand in candidates {
        let mut unwrapped = [0.0; 3];
        let mut dist = 0.0;
        for i in 0..3 {
            unwrapped[i] = nearest_turn(cand[i], ref_angles[i]);
            let d = unwrapped[i] - ref_angles[i];
            dist += d * d;
        }
        if dist < best_dist {
            best_dist = dist;
            best = unwrapped;
        }
    }
    Pose {
        x: origin.x,
        y: origin.y,
        z: origin.z,
        yaw: best[0],
        pitch: best[1],
        roll: best[2],
    }
}

pub(crate) fn canonical_ground_pose(pose: Pose) -> (Pose, bool) {
    if (-FRAC_PI_2..=FRAC_PI_2).contains(&pose.pitch) && (-PI..=PI).contains(&pose.roll) {
        return (pose, false);
    }
    let mut pitch = pose.pitch - TAU * (pose.pitch / TAU).round();
    let mut roll = pose.roll - TAU * (pose.roll / TAU).round();
    let mut yaw = pose.yaw;
    if pitch > FRAC_PI_2 {
        yaw += PI;
        pitch = PI - pitch;
        roll += PI;
    } else if pitch < -FRAC_PI_2 {
        yaw += PI;
        pitch = -PI - pitch;
        roll += PI;
    }
    roll -= TAU * (roll / TAU).round();
    (
        Pose {
            x: pose.x,
            y: pose.y,
            z: pose.z,
            yaw,
            pitch,
            roll,
        },
        true,
    )
}

pub(crate) fn parse_points(value: &Value) -> Result<Vec<Point3<f64>>, String> {
    let arr = value.as_array().ok_or("Expected vertex list")?;
    let mut pts = Vec::with_capacity(arr.len());
    for row in arr {
        let v = vector::<3>(row)?;
        pts.push(Point3::new(v[0], v[1], v[2]));
    }
    Ok(pts)
}

impl TankSpec {
    pub(crate) fn from_json(entry: &Value, suspension_travel: f64) -> Result<Self, String> {
        let body_id = entry["body"]
            .as_i64()
            .and_then(|v| i32::try_from(v).ok())
            .ok_or("Invalid tank body_id")?;
        let mass = entry["mass"]
            .as_f64()
            .filter(|v| v.is_finite() && *v > 0.0)
            .ok_or("Invalid tank mass")?;
        let com = vector::<3>(&entry["com"])?;
        let inertia = vector::<3>(&entry["inertia"])?;
        if inertia.iter().any(|v| *v <= 0.0) {
            return Err("Invalid tank inertia".into());
        }
        let max_slope = entry["slope"]
            .as_f64()
            .filter(|v| v.is_finite() && *v > 0.0 && *v < FRAC_PI_2)
            .ok_or("Invalid tank slope")?;
        let hull_clearance = entry["clearance"]
            .as_f64()
            .filter(|v| v.is_finite() && *v >= 0.0)
            .ok_or("Invalid hull clearance")?;

        let a_arr = entry["a"].as_array().ok_or("Missing station a")?;
        let b_arr = entry["b"].as_array().ok_or("Missing station b")?;
        let p_arr = entry["p"].as_array().ok_or("Missing station p")?;
        let w_arr = entry["weights"].as_array().ok_or("Missing station weights")?;
        if a_arr.len() < 3
            || a_arr.len() != b_arr.len()
            || a_arr.len() != p_arr.len()
            || a_arr.len() != w_arr.len()
        {
            return Err("Invalid station arrays".into());
        }

        let mut raw_stations = Vec::with_capacity(a_arr.len());
        let mut w_sum = 0.0;
        for i in 0..a_arr.len() {
            let a = a_arr[i].as_f64().ok_or("Invalid station a")?;
            let b = b_arr[i].as_f64().ok_or("Invalid station b")?;
            let p = p_arr[i].as_f64().ok_or("Invalid station p")?;
            let w = w_arr[i].as_f64().ok_or("Invalid station w")?;
            if ![a, b, p, w].iter().all(|v| v.is_finite()) || w < 0.0 {
                return Err("Nonfinite station value".into());
            }
            w_sum += w;
            raw_stations.push((a, b, p, w));
        }
        if w_sum <= 0.0 {
            return Err("Zero total station weight".into());
        }

        let mut var_a = 0.0;
        let mut var_b = 0.0;
        for &(a, b, _, w) in &raw_stations {
            let wn = w / w_sum;
            var_a += wn * a * a;
            var_b += wn * b * b;
        }
        var_a = var_a.max(0.05);
        var_b = var_b.max(0.05);

        let mut stations = Vec::with_capacity(raw_stations.len());
        let mut preload_sum = 0.0;
        for &(a, b, p, w) in &raw_stations {
            let wn = w / w_sum;
            let preload = if wn > 0.0 {
                let raw = 1.0 + (com[0] * a / var_a) + (com[2] * b / var_b);
                wn * raw.max(0.15)
            } else {
                0.0
            };
            preload_sum += preload;
            stations.push(Station {
                a,
                b,
                p,
                weight: wn,
                preload,
            });
        }
        if preload_sum > 0.0 {
            for s in &mut stations {
                s.preload /= preload_sum;
            }
        }

        let chassis_boxes = entry["chassis_boxes"]
            .as_array()
            .ok_or("Missing chassis_boxes")?
            .iter()
            .map(|row| Ok((vector::<3>(&row[0])?, vector::<3>(&row[1])?)))
            .collect::<Result<Vec<_>, String>>()?;

        let dyn_bounds_arr = &entry["dynamic_bounds"];
        let dynamic_bounds = (
            vector::<3>(&dyn_bounds_arr[0])?,
            vector::<3>(&dyn_bounds_arr[1])?,
        );

        let parts = entry["colliders"]
            .as_array()
            .ok_or("Missing tank colliders")?;
        let mut subshapes: Vec<(Isometry3<f64>, SharedShape)> = Vec::with_capacity(parts.len());
        let track_floor_cut = suspension_travel + 0.14;
        for part in parts {
            let kind = part["kind"].as_str().ok_or("Missing part kind")?;
            let is_track = part["track"].as_bool().unwrap_or(false);
            match kind {
                "box" => {
                    let center = vector::<3>(&part["center"])?;
                    let half = vector::<3>(&part["half_extents"])?;
                    let (cy, hy) = if is_track {
                        let low_y = center[1] - half[1];
                        let high_y = center[1] + half[1];
                        let cut = low_y.max(track_floor_cut.min(high_y - 0.08));
                        (0.5 * (cut + high_y), 0.5 * (high_y - cut))
                    } else {
                        (center[1], half[1])
                    };
                    subshapes.push((
                        Isometry3::translation(center[0], cy, center[2]),
                        SharedShape::cuboid(half[0], hy.max(0.02), half[2]),
                    ));
                }
                "cylinder_y" => {
                    let center = vector::<3>(&part["center"])?;
                    let radius = part["radius"].as_f64().ok_or("Missing cylinder radius")?;
                    let half_h = part["half_height"]
                        .as_f64()
                        .ok_or("Missing cylinder half_height")?;
                    subshapes.push((
                        Isometry3::translation(center[0], center[1], center[2]),
                        SharedShape::cylinder(half_h.max(0.02), radius.max(0.02)),
                    ));
                }
                "convex" => {
                    let mut pts = parse_points(&part["vertices"])?;
                    if is_track && !pts.is_empty() {
                        let high_y = pts.iter().map(|p| p.y).fold(f64::NEG_INFINITY, f64::max);
                        let cut = track_floor_cut.min(high_y - 0.10);
                        for p in &mut pts {
                            if p.y < cut {
                                p.y = cut;
                            }
                        }
                    }
                    let shape = SharedShape::convex_hull(&pts)
                        .ok_or("Failed to build convex hull for vehicle part")?;
                    subshapes.push((Isometry3::identity(), shape));
                }
                _ => return Err(format!("Unknown tank collider kind: {kind}")),
            }
        }
        if subshapes.is_empty() {
            return Err("Empty vehicle compound collider".into());
        }

        Ok(Self {
            body_id,
            mass,
            local_com: Point3::new(com[0], com[1], com[2]),
            inertia_diag: Vector3::new(inertia[0], inertia[1], inertia[2]),
            stations,
            var_a,
            var_b,
            max_slope,
            hull_clearance,
            chassis_boxes,
            dynamic_bounds,
            jet: entry["jet"].as_bool().unwrap_or(false),
            compound_shape: SharedShape::compound(subshapes),
        })
    }
}

