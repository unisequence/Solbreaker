//! Unified 6DOF rigid-body + 16-station raycast suspension physics core (`rapier3d-f64`).
//!
//! Eliminates the grounded kinematic <-> airborne PyBullet split: every tank is
//! one continuous 6DOF rigid body at all times, sub-stepped at 240 Hz.

use crate::ground::{self, Heightfield};
use crate::vector;
use rapier3d_f64::na::{DMatrix, Isometry3, Matrix3, Point3, Quaternion, UnitQuaternion, Vector3};
use rapier3d_f64::prelude::*;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::f64::consts::{FRAC_PI_2, PI, TAU};
use std::ffi::{c_char, c_void, CStr};
use std::num::NonZeroUsize;
use std::panic::{catch_unwind, AssertUnwindSafe};
use tfs_sim_core::Pose;

const GROUP_TERRAIN: Group = Group::GROUP_1;
const GROUP_MAP_SOLID: Group = Group::GROUP_2;
const GROUP_BREAKABLE: Group = Group::GROUP_3;
const GROUP_TANK_NORMAL: Group = Group::GROUP_4;
const GROUP_TANK_ZONE: Group = Group::GROUP_5;
const GROUP_STATIC_RAY: Group = Group::from_bits_truncate(
    GROUP_TERRAIN.bits() | GROUP_MAP_SOLID.bits() | GROUP_BREAKABLE.bits(),
);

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
struct Station {
    a: f64,
    b: f64,
    p: f64,
    weight: f64,
    preload: f64,
}

#[derive(Clone)]
struct TankSpec {
    body_id: i32,
    mass: f64,
    local_com: Point3<f64>,
    inertia_diag: Vector3<f64>,
    stations: Vec<Station>,
    var_a: f64,
    var_b: f64,
    max_slope: f64,
    hull_clearance: f64,
    chassis_boxes: Vec<([f64; 3], [f64; 3])>,
    dynamic_bounds: ([f64; 3], [f64; 3]),
    compound_shape: SharedShape,
}

struct TankBody {
    spec: TankSpec,
    rb_handle: RigidBodyHandle,
    col_handle: ColliderHandle,
    present: bool,
    frozen: bool,
    in_zone: bool,
    grounded: bool,
    sandbox_landing: bool,
    pose: Pose,
    road: Pose,
    turret_yaw: f64,
    bounds_override: Option<[f64; 4]>,
    circle: Option<[f64; 3]>,
    fall_peak_y: f64,
    fall_episode: u32,
    fall_gap_steps: u32,
    stationary_anchor: Option<[f64; 3]>,
    stationary_time: f64,
    restore_air_damping: bool,
    last_contact_kind: i32,
    deep_static_embed: bool,
}

#[derive(Clone)]
struct RamRecord {
    entity_a: u32,
    entity_b: u32,
    airborne: bool,
    closing_speed: f64,
    separation: f64,
    point_a: [f64; 3],
    point_b: [f64; 3],
    normal_xz: [f64; 2],
    normal_impulse: f64,
    tangent_impulse: f64,
    mass_a: f64,
    mass_b: f64,
    velocity_a: [f64; 2],
    velocity_b: [f64; 2],
    yaw_rate_a: f64,
    yaw_rate_b: f64,
    ram: bool,
    ram_energy: f64,
    ram_energy_a: f64,
    ram_energy_b: f64,
}

#[derive(Clone)]
struct FallWitness {
    entity: u32,
    episode: u32,
    local_point: [f64; 3],
    local_normal: [f64; 3],
    world_point: [f64; 3],
    world_normal: [f64; 3],
    speed: f64,
    center_closing: f64,
    drop_height: f64,
}

pub struct UnifiedWorld {
    pub error: String,
    gravity: f64,
    skin: f64,
    support_reach: f64,
    suspension_travel: f64,
    suspension_omega: f64,
    angular_omega: f64,
    default_bounds: [f64; 4],
    tank_collisions: bool,
    collision_zone: Option<[f64; 3]>,

    heightfield: Heightfield,
    map_aabb: Option<([f64; 3], [f64; 3])>,

    rigid_body_set: RigidBodySet,
    collider_set: ColliderSet,
    integration_parameters: IntegrationParameters,
    physics_pipeline: PhysicsPipeline,
    island_manager: IslandManager,
    broad_phase: DefaultBroadPhase,
    narrow_phase: NarrowPhase,
    impulse_joint_set: ImpulseJointSet,
    multibody_joint_set: MultibodyJointSet,
    ccd_solver: CCDSolver,
    query_pipeline: QueryPipeline,

    collider_to_body_id: HashMap<ColliderHandle, i32>,
    collider_to_entity: HashMap<ColliderHandle, u32>,
    solid_map_colliders: HashSet<ColliderHandle>,
    breakable_keys: BTreeMap<String, Vec<(i32, ColliderHandle)>>,
    collider_breakable_key: HashMap<ColliderHandle, String>,
    parked_props: BTreeMap<String, Vec<(i32, ColliderHandle)>>,

    tanks: BTreeMap<u32, TankBody>,

    // Per-step / accumulated events
    destroyed_events: Vec<(Value, [f64; 2])>,
    fall_witnesses: Vec<FallWitness>,
    ram_records: Vec<RamRecord>,
    recoveries: Vec<(u32, [f64; 3], [f64; 3])>,
    orientation_resets: Vec<(u32, Pose)>,
    ram_clear_steps: BTreeMap<(u32, u32), u32>,
}

fn quat_from_pose(pose: Pose) -> UnitQuaternion<f64> {
    let [qx, qy, qz, qw] = ground::quaternion(pose);
    UnitQuaternion::new_normalize(Quaternion::new(qw, qx, qy, qz))
}

fn isometry_from_pose(pose: Pose) -> Isometry3<f64> {
    Isometry3::from_parts(
        Vector3::new(pose.x, pose.y, pose.z).into(),
        quat_from_pose(pose),
    )
}

fn nearest_turn(value: f64, previous: f64) -> f64 {
    value + TAU * ((previous - value) / TAU).round()
}

fn pose_from_matrix(origin: Vector3<f64>, rot: &Matrix3<f64>, reference: Option<Pose>) -> Pose {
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

fn canonical_ground_pose(pose: Pose) -> (Pose, bool) {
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

fn parse_points(value: &Value) -> Result<Vec<Point3<f64>>, String> {
    let arr = value.as_array().ok_or("Expected vertex list")?;
    let mut pts = Vec::with_capacity(arr.len());
    for row in arr {
        let v = vector::<3>(row)?;
        pts.push(Point3::new(v[0], v[1], v[2]));
    }
    Ok(pts)
}

impl TankSpec {
    fn from_json(entry: &Value, suspension_travel: f64) -> Result<Self, String> {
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
            compound_shape: SharedShape::compound(subshapes),
        })
    }
}

impl UnifiedWorld {
    pub fn create(
        config: &Value,
        heights: &[u16],
        meshes: &[UnifiedMeshInput],
    ) -> Result<Self, String> {
        let gravity = config["gravity"]
            .as_f64()
            .filter(|v| v.is_finite() && *v > 0.0)
            .unwrap_or(9.81);
        let skin = config["skin"].as_f64().unwrap_or(0.008);
        let support_reach = config["support_reach"].as_f64().unwrap_or(0.28);
        let suspension_travel = config["suspension_travel"].as_f64().unwrap_or(0.10);
        let suspension_omega = config["suspension_omega"].as_f64().unwrap_or(20.0);
        let angular_omega = config["angular_omega"].as_f64().unwrap_or(12.0);
        let default_bounds = vector::<4>(&config["bounds"])?;
        let tank_collisions = config["tank_collisions"].as_bool().unwrap_or(true);
        let collision_zone = config.get("zone").map(vector::<3>).transpose()?;

        let heightfield = Heightfield::new(&config["terrain"], heights)?;

        let mut integration_parameters = IntegrationParameters::default();
        integration_parameters.dt = 1.0 / 240.0;
        integration_parameters.num_solver_iterations = NonZeroUsize::new(8).unwrap();
        integration_parameters.contact_damping_ratio = 1.0;
        integration_parameters.contact_natural_frequency = 30.0;

        let mut world = Self {
            error: String::new(),
            gravity,
            skin,
            support_reach,
            suspension_travel,
            suspension_omega,
            angular_omega,
            default_bounds,
            tank_collisions,
            collision_zone,
            heightfield,
            map_aabb: None,
            rigid_body_set: RigidBodySet::new(),
            collider_set: ColliderSet::new(),
            integration_parameters,
            physics_pipeline: PhysicsPipeline::new(),
            island_manager: IslandManager::new(),
            broad_phase: DefaultBroadPhase::new(),
            narrow_phase: NarrowPhase::new(),
            impulse_joint_set: ImpulseJointSet::new(),
            multibody_joint_set: MultibodyJointSet::new(),
            ccd_solver: CCDSolver::new(),
            query_pipeline: QueryPipeline::new(),
            collider_to_body_id: HashMap::new(),
            collider_to_entity: HashMap::new(),
            solid_map_colliders: HashSet::new(),
            breakable_keys: BTreeMap::new(),
            collider_breakable_key: HashMap::new(),
            parked_props: BTreeMap::new(),
            tanks: BTreeMap::new(),
            destroyed_events: Vec::new(),
            fall_witnesses: Vec::new(),
            ram_records: Vec::new(),
            recoveries: Vec::new(),
            orientation_resets: Vec::new(),
            ram_clear_steps: BTreeMap::new(),
        };

        world.install_terrain(&config["terrain"], heights)?;
        world.install_meshes(config, meshes)?;

        if let Some(entities) = config["entities"].as_array() {
            for entry in entities {
                world.install_tank(entry)?;
            }
        }
        world.refresh_queries();
        Ok(world)
    }

    fn install_terrain(&mut self, terrain_cfg: &Value, heights: &[u16]) -> Result<(), String> {
        let size = terrain_cfg["size"].as_u64().ok_or("Missing terrain size")? as usize;
        let origin = vector::<2>(&terrain_cfg["origin"])?;
        let dims = vector::<2>(&terrain_cfg["dimensions"])?;
        let vert = vector::<2>(&terrain_cfg["vertical"])?;
        let terrain_body_id = terrain_cfg["body"].as_i64().unwrap_or(0) as i32;

        if size >= 2 {
            let cell_x = dims[0] / size as f64;
            let cell_z = dims[1] / size as f64;
            let span_x = cell_x * (size - 1) as f64;
            let span_z = cell_z * (size - 1) as f64;
            let center_x = origin[0] + 0.5 * span_x;
            let center_z = origin[1] + 0.5 * span_z;
            // In parry3d HeightField, row `i` spans Z and col `j` spans X!
            let mat = DMatrix::from_fn(size, size, |i, j| {
                let raw = heights[i * size + j] as f64;
                vert[0] + raw * vert[1] / 65535.0
            });
            let collider = ColliderBuilder::heightfield_with_flags(
                mat,
                Vector3::new(span_x, 1.0, span_z),
                HeightFieldFlags::FIX_INTERNAL_EDGES,
            )
            .translation(Vector3::new(center_x, 0.0, center_z))
            .friction(0.0)
            .friction_combine_rule(CoefficientCombineRule::Min)
            .restitution(0.0)
            .restitution_combine_rule(CoefficientCombineRule::Min)
            .collision_groups(InteractionGroups::new(
                GROUP_TERRAIN,
                GROUP_TANK_NORMAL | GROUP_TANK_ZONE,
            ))
            .build();
            let handle = self.collider_set.insert(collider);
            self.collider_to_body_id.insert(handle, terrain_body_id);
        }
        Ok(())
    }

    fn install_meshes(&mut self, config: &Value, meshes: &[UnifiedMeshInput]) -> Result<(), String> {
        let mut breakable_map: BTreeMap<i32, String> = BTreeMap::new();
        if let Some(props) = config["breakables"].as_array() {
            for item in props {
                let bid = item["body"].as_i64().ok_or("Missing breakable body")? as i32;
                let key = item["key"].to_string();
                breakable_map.insert(bid, key);
            }
        }

        let mut map_low = [f64::INFINITY; 3];
        let mut map_high = [f64::NEG_INFINITY; 3];
        let mut has_solid = false;

        for mesh in meshes {
            if mesh.vertex_count < 3 || mesh.triangle_count == 0 {
                continue;
            }
            let v_slice = unsafe {
                std::slice::from_raw_parts(mesh.vertices, mesh.vertex_count as usize * 3)
            };
            let t_slice = unsafe {
                std::slice::from_raw_parts(mesh.triangles, mesh.triangle_count as usize * 3)
            };
            let mut vertices = Vec::with_capacity(mesh.vertex_count as usize);
            for chunk in v_slice.chunks_exact(3) {
                if !chunk.iter().all(|v| v.is_finite()) {
                    return Err("Nonfinite static mesh vertex".into());
                }
                if mesh.kind == 0 {
                    for axis in 0..3 {
                        map_low[axis] = map_low[axis].min(chunk[axis]);
                        map_high[axis] = map_high[axis].max(chunk[axis]);
                    }
                    has_solid = true;
                }
                vertices.push(Point3::new(chunk[0], chunk[1], chunk[2]));
            }
            let mut indices = Vec::with_capacity(mesh.triangle_count as usize);
            for chunk in t_slice.chunks_exact(3) {
                if chunk.iter().any(|&idx| idx >= mesh.vertex_count) {
                    return Err("Out-of-bounds static mesh triangle index".into());
                }
                indices.push([chunk[0], chunk[1], chunk[2]]);
            }

            let is_breakable = mesh.kind == 1;
            let builder = if is_breakable {
                ColliderBuilder::trimesh(vertices, indices)
                    .sensor(true)
                    .collision_groups(InteractionGroups::new(
                        GROUP_BREAKABLE,
                        GROUP_TANK_NORMAL | GROUP_TANK_ZONE,
                    ))
            } else {
                ColliderBuilder::trimesh_with_flags(
                    vertices,
                    indices,
                    TriMeshFlags::FIX_INTERNAL_EDGES,
                )
                .friction(0.0)
                .friction_combine_rule(CoefficientCombineRule::Min)
                .restitution(0.0)
                .restitution_combine_rule(CoefficientCombineRule::Min)
                .collision_groups(InteractionGroups::new(
                    GROUP_MAP_SOLID,
                    GROUP_TANK_NORMAL | GROUP_TANK_ZONE,
                ))
            };
            let handle = self.collider_set.insert(builder.build());
            self.collider_to_body_id.insert(handle, mesh.body_id);
            if is_breakable {
                if let Some(key) = breakable_map.get(&mesh.body_id) {
                    self.breakable_keys
                        .entry(key.clone())
                        .or_default()
                        .push((mesh.body_id, handle));
                    self.collider_breakable_key.insert(handle, key.clone());
                }
            } else {
                self.solid_map_colliders.insert(handle);
            }
        }

        if has_solid {
            self.map_aabb = Some((map_low, map_high));
        }
        Ok(())
    }

    fn tank_interaction_groups(&self, in_zone: bool) -> InteractionGroups {
        let my_group = if in_zone {
            GROUP_TANK_ZONE
        } else {
            GROUP_TANK_NORMAL
        };
        let mut filter = GROUP_TERRAIN | GROUP_MAP_SOLID | GROUP_BREAKABLE;
        if self.tank_collisions {
            filter |= my_group;
        }
        InteractionGroups::new(my_group, filter)
    }

    fn zone_contains(&self, x: f64, z: f64) -> bool {
        match self.collision_zone {
            Some([cx, cz, r]) => (x - cx).hypot(z - cz) <= r,
            None => false,
        }
    }

    pub fn install_tank(&mut self, entry: &Value) -> Result<(), String> {
        let entity = entry["id"].as_u64().ok_or("Missing entity id")? as u32;
        let pose_arr = vector::<6>(&entry["pose"])?;
        let pose = Pose {
            x: pose_arr[0],
            y: pose_arr[1],
            z: pose_arr[2],
            yaw: pose_arr[3],
            pitch: pose_arr[4],
            roll: pose_arr[5],
        };
        let grounded = entry["grounded"].as_bool().unwrap_or(true);
        let spec = TankSpec::from_json(entry, self.suspension_travel)?;

        if let Some(old) = self.tanks.remove(&entity) {
            self.collider_to_body_id.remove(&old.col_handle);
            self.collider_to_entity.remove(&old.col_handle);
            self.rigid_body_set.remove(
                old.rb_handle,
                &mut self.island_manager,
                &mut self.collider_set,
                &mut self.impulse_joint_set,
                &mut self.multibody_joint_set,
                true,
            );
        }

        let in_zone = self.zone_contains(pose.x, pose.z);
        let rb = RigidBodyBuilder::dynamic()
            .position(isometry_from_pose(pose))
            .additional_mass_properties(MassProperties::new(
                spec.local_com,
                spec.mass,
                spec.inertia_diag,
            ))
            .linear_damping(0.003)
            .angular_damping(0.05)
            .ccd_enabled(true)
            .can_sleep(false)
            .build();
        let rb_handle = self.rigid_body_set.insert(rb);

        let col = ColliderBuilder::new(spec.compound_shape.clone())
            .density(0.0)
            .friction(0.45)
            .friction_combine_rule(CoefficientCombineRule::Average)
            .restitution(0.0)
            .restitution_combine_rule(CoefficientCombineRule::Min)
            .collision_groups(self.tank_interaction_groups(in_zone))
            .build();
        let col_handle =
            self.collider_set
                .insert_with_parent(col, rb_handle, &mut self.rigid_body_set);

        self.collider_to_body_id.insert(col_handle, spec.body_id);
        self.collider_to_entity.insert(col_handle, entity);

        self.tanks.insert(
            entity,
            TankBody {
                spec,
                rb_handle,
                col_handle,
                present: true,
                frozen: false,
                in_zone,
                grounded,
                sandbox_landing: false,
                pose,
                road: pose,
                turret_yaw: 0.0,
                bounds_override: None,
                circle: None,
                fall_peak_y: pose.y,
                fall_episode: if grounded { 0 } else { 1 },
                fall_gap_steps: 0,
                stationary_anchor: None,
                stationary_time: 0.0,
                restore_air_damping: false,
                last_contact_kind: 0,
                deep_static_embed: false,
            },
        );
        Ok(())
    }

    fn refresh_queries(&mut self) {
        self.query_pipeline.update(&self.collider_set);
    }

    fn terrain_height_and_normal(&self, x: f64, z: f64) -> (f64, Vector3<f64>) {
        let h0 = self.heightfield.height(x, z);
        let eps = 0.25;
        let hx_p = self.heightfield.height(x + eps, z);
        let hx_m = self.heightfield.height(x - eps, z);
        let hz_p = self.heightfield.height(x, z + eps);
        let hz_m = self.heightfield.height(x, z - eps);
        let dhdx = (hx_p - hx_m) / (2.0 * eps);
        let dhdz = (hz_p - hz_m) / (2.0 * eps);
        let n = Vector3::new(-dhdx, 1.0, -dhdz).normalize();
        (h0, n)
    }

    fn sample_road_surface(&self, x: f64, z: f64, ref_y: f64) -> (f64, Vector3<f64>, bool) {
        let (terrain_y, terrain_n) = self.terrain_height_and_normal(x, z);
        let Some((low, high)) = self.map_aabb else {
            return (terrain_y, terrain_n, false);
        };
        let top_y = terrain_y.max(ref_y) + self.support_reach.max(0.75);
        let bot_y = terrain_y - 0.4;
        if x < low[0] - 0.1
            || x > high[0] + 0.1
            || z < low[2] - 0.1
            || z > high[2] + 0.1
            || top_y < low[1] - 0.1
            || bot_y > high[1] + 0.1
        {
            return (terrain_y, terrain_n, false);
        }
        let len = (top_y - bot_y).max(0.05);
        let ray = Ray::new(Point3::new(x, top_y, z), Vector3::new(0.0, -1.0, 0.0));
        let filter = QueryFilter::default().groups(InteractionGroups::new(
            GROUP_TANK_NORMAL,
            GROUP_MAP_SOLID,
        ));
        if let Some((_handle, hit)) =
            self.query_pipeline
                .cast_ray_and_get_normal(&self.rigid_body_set, &self.collider_set, &ray, len, false, filter)
        {
            let hit_y = top_y - hit.time_of_impact;
            let n = if hit.normal.y < 0.0 {
                -hit.normal
            } else {
                hit.normal
            };
            if n.y > 0.50 && hit_y >= terrain_y - 1e-4 {
                return (hit_y, n, true);
            }
        }
        (terrain_y, terrain_n, false)
    }

    pub fn cast_static_rays(&self, inputs: &[UnifiedRayInput], outputs: &mut [UnifiedRayOutput]) {
        let filter = QueryFilter::default().groups(InteractionGroups::new(
            GROUP_STATIC_RAY,
            GROUP_STATIC_RAY,
        ));
        // Note: breakable colliders have membership GROUP_BREAKABLE (in GROUP_STATIC_RAY) and filter GROUP_TANK_*.
        // QueryPipeline checks `(col.membership & q.filter) != 0 && (q.membership & col.filter) != 0`,
        // so use predicate instead of InteractionGroups to match all active static colliders!
        let pred = |handle: ColliderHandle, collider: &Collider| {
            collider.is_enabled()
                && self.collider_to_body_id.contains_key(&handle)
                && !self.collider_to_entity.contains_key(&handle)
        };
        let pred_filter = QueryFilter::default().predicate(&pred);
        let _ = filter;
        for (inp, out) in inputs.iter().zip(outputs.iter_mut()) {
            let start = Point3::new(inp.start[0], inp.start[1], inp.start[2]);
            let delta = Vector3::new(
                inp.end[0] - inp.start[0],
                inp.end[1] - inp.start[1],
                inp.end[2] - inp.start[2],
            );
            let dist = delta.norm();
            if !dist.is_finite() || dist <= 1e-12 {
                *out = UnifiedRayOutput {
                    body: -1,
                    link: -1,
                    fraction: 1.0,
                    point: [0.0; 3],
                    normal: [0.0; 3],
                };
                continue;
            }
            let ray = Ray::new(start, delta / dist);
            if let Some((handle, hit)) = self.query_pipeline.cast_ray_and_get_normal(
                &self.rigid_body_set,
                &self.collider_set,
                &ray,
                dist,
                true,
                pred_filter,
            ) {
                let body = self.collider_to_body_id.get(&handle).copied().unwrap_or(-1);
                let pt = start + (delta / dist) * hit.time_of_impact;
                *out = UnifiedRayOutput {
                    body,
                    link: -1,
                    fraction: (hit.time_of_impact / dist).clamp(0.0, 1.0),
                    point: [pt.x, pt.y, pt.z],
                    normal: [hit.normal.x, hit.normal.y, hit.normal.z],
                };
            } else {
                *out = UnifiedRayOutput {
                    body: -1,
                    link: -1,
                    fraction: 1.0,
                    point: [0.0; 3],
                    normal: [0.0; 3],
                };
            }
        }
    }

    fn movement_bounds(&self, tank: &TankBody) -> [f64; 4] {
        tank.bounds_override.unwrap_or(self.default_bounds)
    }

    fn constrain_borders_and_terrain(&mut self, entity: u32) -> bool {
        let mut hit_border = false;
        let Some(tank) = self.tanks.get(&entity) else {
            return false;
        };
        if !tank.present || tank.frozen {
            return false;
        }
        let bounds = self.movement_bounds(tank);
        let circle = tank.circle;
        let rb_handle = tank.rb_handle;
        let grounded = tank.grounded;
        let local_com = tank.spec.local_com;
        let chassis_boxes = &tank.spec.chassis_boxes;
        let dyn_bounds = tank.spec.dynamic_bounds;
        let skin = self.skin;

        let rb = &self.rigid_body_set[rb_handle];
        let iso = *rb.position();
        let rot = iso.rotation.to_rotation_matrix();
        let r_mat = rot.matrix();
        let mut origin = iso.translation.vector;
        let v_com = *rb.linvel();
        let omega = *rb.angvel();
        let com_offset = r_mat * local_com.coords;
        let mut v_origin = v_com - omega.cross(&com_offset);

        // 1. Playable rectangle clamp
        let [low_x, low_z, high_x, high_z] = bounds;
        let margin = skin + 0.001;
        let (min_dx, max_dx, min_dz, max_dz) = if grounded {
            let mut mnx = 0.0_f64;
            let mut mxx = 0.0_f64;
            let mut mnz = 0.0_f64;
            let mut mxz = 0.0_f64;
            let row0 = r_mat.row(0);
            let row2 = r_mat.row(2);
            for &(lo, hi) in chassis_boxes {
                let x0 = (row0[0] * lo[0]).min(row0[0] * hi[0])
                    + (row0[2] * lo[2]).min(row0[2] * hi[2]);
                let x1 = (row0[0] * lo[0]).max(row0[0] * hi[0])
                    + (row0[2] * lo[2]).max(row0[2] * hi[2]);
                let z0 = (row2[0] * lo[0]).min(row2[0] * hi[0])
                    + (row2[2] * lo[2]).min(row2[2] * hi[2]);
                let z1 = (row2[0] * lo[0]).max(row2[0] * hi[0])
                    + (row2[2] * lo[2]).max(row2[2] * hi[2]);
                mnx = mnx.min(x0);
                mxx = mxx.max(x1);
                mnz = mnz.min(z0);
                mxz = mxz.max(z1);
            }
            (mnx, mxx, mnz, mxz)
        } else {
            let (lo, hi) = dyn_bounds;
            let axis_ext = |row: usize| -> (f64, f64) {
                let r = r_mat.row(row);
                let mut a = 0.0;
                let mut b = 0.0;
                for k in 0..3 {
                    a += (r[k] * lo[k]).min(r[k] * hi[k]);
                    b += (r[k] * lo[k]).max(r[k] * hi[k]);
                }
                (a, b)
            };
            let (mnx, mxx) = axis_ext(0);
            let (mnz, mxz) = axis_ext(2);
            (mnx, mxx, mnz, mxz)
        };

        let left = low_x + margin - min_dx;
        let right = high_x - margin - max_dx;
        let near = low_z + margin - min_dz;
        let far = high_z - margin - max_dz;

        let clamped_x = origin.x.clamp(left, right);
        let clamped_z = origin.z.clamp(near, far);
        if (clamped_x - origin.x).abs() > 1e-9 {
            if (clamped_x - origin.x) * v_origin.x < 0.0 {
                v_origin.x = 0.0;
            }
            origin.x = clamped_x;
            hit_border = true;
        }
        if (clamped_z - origin.z).abs() > 1e-9 {
            if (clamped_z - origin.z) * v_origin.z < 0.0 {
                v_origin.z = 0.0;
            }
            origin.z = clamped_z;
            hit_border = true;
        }

        // 2. Optional circular zone bound (`movement_circle`)
        if let Some([cx, cz, radius]) = circle {
            let dist = (origin.x - cx).hypot(origin.z - cz);
            if dist > radius {
                let nx = (origin.x - cx) / dist;
                let nz = (origin.z - cz) / dist;
                let outward = (v_origin.x * nx + v_origin.z * nz).max(0.0);
                origin.x = cx + nx * radius;
                origin.z = cz + nz * radius;
                v_origin.x -= outward * nx;
                v_origin.z -= outward * nz;
                hit_border = true;
            }
        }

        // 3. Anti-tunneling terrain floor guard (allows normal suspension & fall-impact
        //    compression while preventing high-speed/upside-down CoM tunneling)
        let terrain_y = self.heightfield.height(origin.x, origin.z);
        let up_y = r_mat[(1, 1)];
        let min_origin_y = if up_y > 0.3 {
            terrain_y - self.suspension_travel - 0.15
        } else {
            // Keep CoM at least 0.35 m above terrain when flipped/sideways
            terrain_y + 0.35 - com_offset.y
        };
        let mut changed = hit_border;
        if origin.y < min_origin_y {
            origin.y = min_origin_y;
            if v_origin.y < 0.0 {
                v_origin.y = 0.0;
            }
            changed = true;
        }

        if changed {
            let rb_mut = &mut self.rigid_body_set[rb_handle];
            rb_mut.set_position(Isometry3::from_parts(origin.into(), iso.rotation), true);
            let new_v_com = v_origin + omega.cross(&com_offset);
            rb_mut.set_linvel(new_v_com, true);
        }
        hit_border
    }

    pub fn step(&mut self, dt: f64, commands: &[UnifiedStepCommand]) -> Result<Vec<UnifiedStepResult>, String> {
        if !dt.is_finite() || dt <= 0.0 || dt > 1.0 {
            return Err("Invalid unified physics dt".into());
        }
        self.destroyed_events.clear();
        self.fall_witnesses.clear();
        self.ram_records.clear();
        self.recoveries.clear();
        self.orientation_resets.clear();

        let mut cmd_map: BTreeMap<u32, UnifiedStepCommand> = BTreeMap::new();
        for cmd in commands {
            cmd_map.insert(cmd.entity, *cmd);
            if let Some(tank) = self.tanks.get_mut(&cmd.entity) {
                tank.turret_yaw = cmd.turret_yaw;
                tank.last_contact_kind = 0;
                tank.deep_static_embed = false;
            }
        }

        let start_positions: BTreeMap<u32, Vector3<f64>> = self
            .tanks
            .iter()
            .map(|(&eid, t)| (eid, self.rigid_body_set[t.rb_handle].position().translation.vector))
            .collect();

        let substeps = ((dt * 240.0).ceil() as usize).clamp(1, 16);
        let h = dt / substeps as f64;
        self.integration_parameters.dt = h;
        let gravity_vec = Vector3::new(0.0, -self.gravity, 0.0);

        let mut touched_tank_pairs: BTreeSet<(u32, u32)> = BTreeSet::new();
        let mut step_ram_best: BTreeMap<(u32, u32), RamRecord> = BTreeMap::new();

        for _sub in 0..substeps {
            self.refresh_queries();

            // Update circular collision zone memberships if configured
            if self.collision_zone.is_some() {
                let entity_ids: Vec<u32> = self.tanks.keys().copied().collect();
                for eid in entity_ids {
                    let pos = {
                        let t = &self.tanks[&eid];
                        if !t.present || t.frozen {
                            continue;
                        }
                        self.rigid_body_set[t.rb_handle].position().translation.vector
                    };
                    let inside = self.zone_contains(pos.x, pos.z);
                    if inside != self.tanks[&eid].in_zone {
                        self.tanks.get_mut(&eid).unwrap().in_zone = inside;
                        let groups = self.tank_interaction_groups(inside);
                        let col_h = self.tanks[&eid].col_handle;
                        self.collider_set[col_h].set_collision_groups(groups);
                    }
                }
            }

            // Snapshot pre-substep rigid states for impact closing speeds
            let mut pre_states: BTreeMap<u32, (Point3<f64>, Matrix3<f64>, Vector3<f64>, Vector3<f64>, bool)> =
                BTreeMap::new();

            let entity_ids: Vec<u32> = self.tanks.keys().copied().collect();
            for &eid in &entity_ids {
                let (present, rb_handle, spec_mass, local_com, inertia_diag, max_slope, var_a, var_b, was_grounded) = {
                    let t = &self.tanks[&eid];
                    (
                        t.present && !t.frozen,
                        t.rb_handle,
                        t.spec.mass,
                        t.spec.local_com,
                        t.spec.inertia_diag,
                        t.spec.max_slope,
                        t.spec.var_a,
                        t.spec.var_b,
                        t.grounded,
                    )
                };
                if !present {
                    continue;
                }

                let cmd = cmd_map.get(&eid).copied().unwrap_or(UnifiedStepCommand {
                    entity: eid,
                    flags: 0,
                    vx_cmd: 0.0,
                    vz_cmd: 0.0,
                    yaw_rate_cmd: 0.0,
                    track_yaw_rate: 0.0,
                    max_long_accel: 12.0,
                    grip_accel: 1.8 * self.gravity,
                    effort: [0.0; 3],
                    turret_yaw: 0.0,
                });
                let piloted = (cmd.flags & CMD_PILOTED_FLIGHT) != 0;

                let (iso, v_com, omega) = {
                    let rb = &self.rigid_body_set[rb_handle];
                    (*rb.position(), *rb.linvel(), *rb.angvel())
                };
                let origin = iso.translation.vector;
                let rot_mat = *iso.rotation.to_rotation_matrix().matrix();
                let com_world = Point3::from(origin + rot_mat * local_com.coords);
                pre_states.insert(eid, (com_world, rot_mat, v_com, omega, was_grounded));

                if !was_grounded {
                    let t_mut = self.tanks.get_mut(&eid).unwrap();
                    t_mut.fall_peak_y = t_mut.fall_peak_y.max(origin.y);
                }

                let right = rot_mat.column(0).into_owned();
                let up = rot_mat.column(1).into_owned();
                let fwd = rot_mat.column(2).into_owned();

                // 16-station suspension & road sampling
                let mut total_sus_impulse = Vector3::zeros();
                let mut total_sus_torque_impulse = Vector3::zeros();
                let mut contact_weight = 0.0;
                let mut road_n_accum = Vector3::zeros();
                let mut road_y_accum = 0.0;
                let mut min_a = f64::INFINITY;
                let mut max_a = f64::NEG_INFINITY;
                let mut min_b = f64::INFINITY;
                let mut max_b = f64::NEG_INFINITY;

                let omega_h = self.suspension_omega; // heave natural frequency
                let static_sag = self.gravity / (omega_h * omega_h);
                let max_droop = if was_grounded {
                    self.suspension_travel + 0.14
                } else {
                    self.suspension_travel + 0.04
                };

                if !piloted && up.y > 0.22 {
                    let stations = self.tanks[&eid].spec.stations.clone();
                    let peak_y = self.tanks[&eid].fall_peak_y;
                    let episode = self.tanks[&eid].fall_episode;

                    for st in &stations {
                        let rel_origin = rot_mat * Vector3::new(st.a, st.p, st.b);
                        let p_world = origin + rel_origin;
                        let (ground_y, n_surf, _on_map) =
                            self.sample_road_surface(p_world.x, p_world.z, p_world.y.max(origin.y));
                        let gap_y = p_world.y - ground_y;
                        let d_perp = gap_y * n_surf.y;

                        // Active contact if within droop / compression range
                        if d_perp <= max_droop {
                            if st.weight > 0.0 {
                                contact_weight += st.weight;
                                road_n_accum += n_surf * st.weight;
                                road_y_accum += (ground_y - st.p) * st.weight;
                                min_a = min_a.min(st.a);
                                max_a = max_a.max(st.a);
                                min_b = min_b.min(st.b);
                                max_b = max_b.max(st.b);
                            }
                        }

                        // Spring-damper normal force: primary stations carry preload sag;
                        // zero-weight bevel stations act only on actual nose/tail surface contact (`d_perp < 0`).
                        let comp = if st.weight > 0.0 {
                            static_sag * n_surf.y - d_perp
                        } else {
                            -d_perp
                        };
                        if comp > 0.0 {
                            let r_arm = Point3::from(p_world) - com_world;
                            let v_pt = v_com + omega.cross(&r_arm);
                            let v_n = v_pt.dot(&n_surf); // < 0 compressing, > 0 rebounding

                            let w_eff = if st.weight > 0.0 { st.preload } else { 0.12 };
                            let k_i = w_eff * spec_mass * omega_h * omega_h;
                            let mut f_spring = k_i * comp;

                            // Progressive bump-stop past nominal suspension travel
                            let excess = (-d_perp) - self.suspension_travel;
                            if excess > 0.0 {
                                f_spring += 3.5 * k_i * excess;
                            }

                            let zeta = if v_n < 0.0 { 1.02 } else { 1.48 };
                            let c_i = w_eff * 2.0 * spec_mass * omega_h * zeta;
                            let f_total = (f_spring - c_i * v_n).max(0.0);

                            // Record track touchdown witness on fast downward compression
                            if !was_grounded && v_n < -1.5 && st.weight > 0.0 {
                                let drop_h = (peak_y - origin.y).max(0.0);
                                let local_n = rot_mat.transpose() * n_surf;
                                self.fall_witnesses.push(FallWitness {
                                    entity: eid,
                                    episode,
                                    local_point: [st.a, st.p, st.b],
                                    local_normal: [local_n.x, local_n.y, local_n.z],
                                    world_point: [p_world.x, ground_y, p_world.z],
                                    world_normal: [n_surf.x, n_surf.y, n_surf.z],
                                    speed: -v_n,
                                    center_closing: (-v_com.dot(&n_surf)).max(0.0),
                                    drop_height: drop_h,
                                });
                            }

                            let j_vec = n_surf * (f_total * h);
                            total_sus_impulse += j_vec;
                            // Compute torque using unshifted geometric lever `[a - cx, 0, b - cz]`
                            // so vertical CoM height doesn't pitch the hull on static slopes!
                            let level_arm = rot_mat
                                * Vector3::new(
                                    st.a - local_com.x,
                                    0.0,
                                    st.b - local_com.z,
                                );
                            total_sus_torque_impulse += level_arm.cross(&j_vec);
                        }
                    }
                }

                let road_n = if road_n_accum.norm_squared() > 1e-8 {
                    road_n_accum.normalize()
                } else {
                    Vector3::new(0.0, 1.0, 0.0)
                };

                // Update road reference pose
                if contact_weight > 0.15 {
                    let yaw_cur = self.tanks[&eid].pose.yaw;
                    let fwd_raw = Vector3::new(yaw_cur.sin(), 0.0, yaw_cur.cos());
                    let fwd_proj = fwd_raw - road_n * fwd_raw.dot(&road_n);
                    let (r_pitch, r_roll) = if fwd_proj.norm_squared() > 1e-8 {
                        let fwd_r = fwd_proj.normalize();
                        let right_r = road_n.cross(&fwd_r).normalize();
                        let rot_r = Matrix3::from_columns(&[right_r, road_n, fwd_r]);
                        let p_r = pose_from_matrix(Vector3::zeros(), &rot_r, None);
                        (p_r.pitch, p_r.roll)
                    } else {
                        (0.0, 0.0)
                    };
                    let road_y = road_y_accum / contact_weight;
                    self.tanks.get_mut(&eid).unwrap().road = Pose {
                        x: origin.x,
                        y: road_y,
                        z: origin.z,
                        yaw: yaw_cur,
                        pitch: r_pitch,
                        roll: r_roll,
                    };
                }

                // Grounded state determination with clean hysteresis
                let footprint_spans_center =
                    min_a <= 0.15 && max_a >= -0.15 && min_b <= 0.25 && max_b >= -0.25;
                let aligned = up.dot(&road_n) >= 38.0_f64.to_radians().cos();
                let vn_road = v_com.dot(&road_n);

                let now_grounded = if piloted {
                    false
                } else if was_grounded {
                    contact_weight >= 0.25 && aligned && vn_road <= 1.35 && footprint_spans_center
                } else {
                    contact_weight >= 0.35 && aligned && vn_road <= 1.8 && footprint_spans_center
                };

                {
                    let t_mut = self.tanks.get_mut(&eid).unwrap();
                    if was_grounded && !now_grounded {
                        t_mut.fall_episode += 1;
                        t_mut.fall_peak_y = origin.y;
                        t_mut.fall_gap_steps = 0;
                    } else if !was_grounded && now_grounded {
                        t_mut.sandbox_landing = false;
                        if t_mut.restore_air_damping {
                            t_mut.restore_air_damping = false;
                            self.rigid_body_set[rb_handle].set_linear_damping(0.003);
                        }
                    }
                    t_mut.grounded = now_grounded;
                }

                // Track Traction, Lateral Grip, Hill-Hold & Inertial Lean
                let mut track_linear_impulse = Vector3::zeros();
                let mut track_torque_impulse = Vector3::zeros();

                if now_grounded {
                    let traction_scale = (contact_weight / 0.50).clamp(0.55, 1.0);
                    // `assets.max_slope` (~25 deg on heavy tanks) is Blitz's grip-reduction angle
                    // already applied in `Arena`; hard cliff rejection only kicks in on true >38 deg cliffs.
                    let cliff_angle = max_slope.max(38.0_f64.to_radians());
                    let walkable = road_n.y >= cliff_angle.cos();

                    // Gravity component tangent to the road plane:
                    let g_normal = road_n * gravity_vec.dot(&road_n);
                    let g_tangent = gravity_vec - g_normal;

                    let (vx_des, vz_des) = if (cmd.flags & CMD_HAS_DRIVE) != 0 {
                        (cmd.vx_cmd, cmd.vz_cmd)
                    } else {
                        (0.0, 0.0)
                    };

                    // Project desired XZ velocity onto the 3D road tangent plane
                    let vy_des = -(road_n.x * vx_des + road_n.z * vz_des) / road_n.y.max(0.25);
                    let v_des = Vector3::new(vx_des, vy_des, vz_des);

                    // Current tangential velocity of CoM on the road plane (free of pitch/roll pendulum swing!)
                    let v_curr_tan = v_com - road_n * v_com.dot(&road_n);
                    let has_drive = (cmd.flags & CMD_HAS_DRIVE) != 0;

                    // On cliffs steeper than `cliff_angle` (>38 deg), tracks lose uphill traction
                    // instead of hitting an artificial brake wall: standstill/slow crawls slide back
                    // under real `g * sin(slope)`, while high-speed run-ups carry up on momentum.
                    let mut steep_downhill: Option<Vector3<f64>> = None;
                    let mut steep_spinout = false;
                    if !walkable {
                        let horiz_n = Vector3::new(road_n.x, 0.0, road_n.z);
                        let hn_len = horiz_n.norm();
                        if hn_len > 1e-6 {
                            let downhill_dir = (horiz_n / hn_len
                                - road_n * ((horiz_n / hn_len).dot(&road_n)))
                            .normalize();
                            steep_downhill = Some(downhill_dir);
                            if v_des.dot(&downhill_dir) < -0.05
                                || v_curr_tan.dot(&downhill_dir) < -0.05
                            {
                                steep_spinout = true;
                                self.tanks.get_mut(&eid).unwrap().last_contact_kind = 3;
                            }
                        }
                    }

                    let dv = v_des - v_curr_tan;

                    // Decompose velocity correction into longitudinal (along hull fwd on road) and lateral
                    let fwd_road = (fwd - road_n * fwd.dot(&road_n))
                        .try_normalize(1e-6)
                        .unwrap_or(fwd);
                    let right_road = road_n.cross(&fwd_road).try_normalize(1e-6).unwrap_or(right);

                    let dv_long = dv.dot(&fwd_road);
                    let dv_lat = dv.dot(&right_road);

                    let instant_brake = (cmd.flags & CMD_INSTANT_BRAKE) != 0;
                    let max_dv_long = if instant_brake {
                        100.0
                    } else if steep_spinout {
                        0.0
                    } else if has_drive {
                        (cmd.max_long_accel.max(6.0)) * traction_scale * h
                    } else {
                        14.0 * traction_scale * h
                    };
                    let max_dv_lat = if instant_brake {
                        100.0
                    } else {
                        let lat_mult = if walkable { 2.85 } else { 1.10 };
                        (cmd.grip_accel.max(17.658) * lat_mult) * traction_scale * h
                    };

                    let applied_long = dv_long.clamp(-max_dv_long, max_dv_long);
                    let applied_lat = dv_lat.clamp(-max_dv_lat, max_dv_lat);

                    let mut dv_applied = fwd_road * applied_long + right_road * applied_lat;

                    if let Some(downhill_dir) = steep_downhill {
                        let up_push = -dv_applied.dot(&downhill_dir);
                        if up_push > 0.0 {
                            dv_applied += downhill_dir * up_push;
                        }
                    }

                    // Cancel Rapier's tangential slope gravity on walkable slopes (`Arena` already accounted
                    // for `g * sin(pitch) * cos(pitch)` in `v_des`, and parked tanks hold on hills!)
                    if walkable {
                        dv_applied -= g_tangent * h;
                    }

                    track_linear_impulse = dv_applied * spec_mass;

                    // Yaw torque around hull up (fast response so turn entry has zero lag)
                    let omega_up = omega.dot(&up);
                    let target_yaw_rate = if has_drive {
                        cmd.yaw_rate_cmd
                    } else {
                        omega_up * (-10.0 * h).exp()
                    };
                    let d_omega_y = (target_yaw_rate - omega_up) * traction_scale;
                    let i_yy = inertia_diag.y;
                    let max_d_omega = 64.0 * traction_scale * h;
                    track_torque_impulse += up * (i_yy * d_omega_y.clamp(-max_d_omega, max_d_omega));

                    // Inertial pitch (squat/dive) & roll lean torque matched to Blitz feel.
                    // Scaled smoothly by full-footprint contact so an unloading track can never self-excite roll!
                    let lean_authority = ((contact_weight - 0.65) / 0.35).clamp(0.0, 1.0);
                    if lean_authority > 0.0 {
                        let pitch_lean_target = (-cmd.effort[0] * 0.0056).clamp(-0.045, 0.045);
                        let roll_lean_target = (-cmd.effort[1] * 0.0045).clamp(-0.042, 0.042);
                        let k_pitch = spec_mass * omega_h * omega_h * var_b;
                        let k_roll = spec_mass * omega_h * omega_h * var_a;
                        let _ = self.angular_omega;
                        track_torque_impulse +=
                            right * (k_pitch * pitch_lean_target * lean_authority * h);
                        track_torque_impulse +=
                            fwd * (k_roll * roll_lean_target * lean_authority * h);
                    }
                } else if contact_weight > 0.05 && aligned && !piloted {
                    // Partial track touchdown: firm lateral bite & yaw stabilization so
                    // asymmetric landings and micro-hops track straight instead of kicking sideways.
                    let fwd_road = (fwd - road_n * fwd.dot(&road_n))
                        .try_normalize(1e-6)
                        .unwrap_or(fwd);
                    let right_road = road_n.cross(&fwd_road).try_normalize(1e-6).unwrap_or(right);
                    let v_lat = v_com.dot(&right_road);
                    let max_dv_lat = (cmd.grip_accel.max(17.658) * 1.15) * contact_weight * h;
                    let applied_lat = (-v_lat).clamp(-max_dv_lat, max_dv_lat);
                    track_linear_impulse = right_road * (applied_lat * spec_mass);

                    let omega_up = omega.dot(&up);
                    let d_omega_y = omega_up * ((-8.5 * contact_weight * h).exp() - 1.0);
                    track_torque_impulse += up * (inertia_diag.y * d_omega_y);
                }

                // Apply combined suspension + track impulses to the 6DOF RigidBody
                let rb_mut = &mut self.rigid_body_set[rb_handle];
                rb_mut.apply_impulse(total_sus_impulse + track_linear_impulse, true);
                rb_mut.apply_torque_impulse(total_sus_torque_impulse + track_torque_impulse, true);
            }

            // Step the entire 6DOF Rapier world simultaneously
            self.physics_pipeline.step(
                &gravity_vec,
                &self.integration_parameters,
                &mut self.island_manager,
                &mut self.broad_phase,
                &mut self.narrow_phase,
                &mut self.rigid_body_set,
                &mut self.collider_set,
                &mut self.impulse_joint_set,
                &mut self.multibody_joint_set,
                &mut self.ccd_solver,
                Some(&mut self.query_pipeline),
                &(),
                &(),
            );

            // Inspect post-substep contacts: wall glances, breakable props, fall impacts, and tank rams!
            for &eid in &entity_ids {
                let (present, col_handle, rb_handle, grounded) = {
                    let t = &self.tanks[&eid];
                    (t.present && !t.frozen, t.col_handle, t.rb_handle, t.grounded)
                };
                if !present {
                    continue;
                }

                // 1. Breakable sensor intersections
                let mut hit_breakables = Vec::new();
                for (c1, c2, intersecting) in self.narrow_phase.intersection_pairs_with(col_handle) {
                    if !intersecting {
                        continue;
                    }
                    let other = if c1 == col_handle { c2 } else { c1 };
                    if let Some(key) = self.collider_breakable_key.get(&other) {
                        hit_breakables.push(key.clone());
                    }
                }
                if !hit_breakables.is_empty() {
                    let v = pre_states
                        .get(&eid)
                        .map(|s| s.2)
                        .unwrap_or_else(|| *self.rigid_body_set[rb_handle].linvel());
                    let dir = if v.x.hypot(v.z) > 1e-6 {
                        [v.x, v.z]
                    } else {
                        let yaw = self.tanks[&eid].pose.yaw;
                        [yaw.sin(), yaw.cos()]
                    };
                    for key in hit_breakables {
                        self.destroy_breakable_by_key(&key, Some(dir));
                    }
                }

                // 2. Rigid contact manifolds (map walls, terrain bottom-outs, tank-on-tank rams)
                let Some(&(com_a, rot_a, v_a, w_a, pre_grounded_a)) = pre_states.get(&eid) else {
                    continue;
                };
                let mut wall_normal_accum = Vector3::zeros();
                let mut had_rigid_ground_hit = false;
                let mut scrape_normal_accum = Vector3::zeros();
                let mut scrape_normal_imp = 0.0_f64;

                let pairs: Vec<_> = self
                    .narrow_phase
                    .contact_pairs_with(col_handle)
                    .filter(|p| p.has_any_active_contact)
                    .map(|pair| {
                        let flip = pair.collider1 != col_handle;
                        let other = if flip { pair.collider1 } else { pair.collider2 };
                        let mut deepest_dist = f64::INFINITY;
                        let mut best_pt_a = Point3::origin();
                        let mut best_pt_b = Point3::origin();
                        let mut best_normal = Vector3::zeros();
                        let mut total_imp = 0.0;
                        let iso1 = *self.collider_set[pair.collider1].position();
                        let iso2 = *self.collider_set[pair.collider2].position();
                        for manifold in &pair.manifolds {
                            let n_world = if flip { -manifold.data.normal } else { manifold.data.normal };
                            for pt in &manifold.points {
                                total_imp += pt.data.impulse;
                                if pt.dist < deepest_dist {
                                    deepest_dist = pt.dist;
                                    let p1 = iso1 * pt.local_p1;
                                    let p2 = iso2 * pt.local_p2;
                                    best_pt_a = if flip { p2 } else { p1 };
                                    best_pt_b = if flip { p1 } else { p2 };
                                    best_normal = n_world;
                                }
                            }
                        }
                        (other, deepest_dist, best_pt_a, best_pt_b, best_normal, total_imp)
                    })
                    .collect();

                for (other, dist, pt_a, pt_b, normal_out_of_a, total_imp) in pairs {
                    // Note: in Rapier, `manifold.data.normal` points from collider1 toward collider2!
                    // So `normal_out_of_a` points from A toward `other`. Inward normal into A is `-normal_out_of_a`!
                    let n_into_a = -normal_out_of_a;
                    if let Some(&other_eid) = self.collider_to_entity.get(&other) {
                        self.tanks.get_mut(&eid).unwrap().last_contact_kind = 2;
                        if eid < other_eid {
                            let pair_key = (eid, other_eid);
                            touched_tank_pairs.insert(pair_key);
                            if let Some(&(com_b, _rot_b, v_b, w_b, pre_grounded_b)) =
                                pre_states.get(&other_eid)
                            {
                                // Normal pointing from B toward A is `n_into_a`!
                                let n = n_into_a;
                                let arm_a = pt_a - com_a;
                                let arm_b = pt_b - com_b;
                                let va_pt = v_a + w_a.cross(&arm_a);
                                let vb_pt = v_b + w_b.cross(&arm_b);
                                let rel = va_pt - vb_pt;
                                let closing = rel.dot(&n); // < 0 means closing!
                                if closing < -0.05 && total_imp >= 0.0 {
                                    let spec_a = &self.tanks[&eid].spec;
                                    let spec_b = &self.tanks[&other_eid].spec;
                                    let ang_a = arm_a.cross(&n).transpose() * rot_a;
                                    let ang_b = arm_b.cross(&n).transpose()
                                        * pre_states[&other_eid].1;
                                    let inv_a = 1.0 / spec_a.mass
                                        + ang_a.x * ang_a.x / spec_a.inertia_diag.x
                                        + ang_a.y * ang_a.y / spec_a.inertia_diag.y
                                        + ang_a.z * ang_a.z / spec_a.inertia_diag.z;
                                    let inv_b = 1.0 / spec_b.mass
                                        + ang_b.x * ang_b.x / spec_b.inertia_diag.x
                                        + ang_b.y * ang_b.y / spec_b.inertia_diag.y
                                        + ang_b.z * ang_b.z / spec_b.inertia_diag.z;
                                    let eff = inv_a + inv_b;
                                    let energy = if eff > 1e-9 {
                                        0.5 * closing * closing / eff
                                    } else {
                                        0.0
                                    };
                                    let share_a = if eff > 1e-9 { inv_a / eff } else { 0.5 };
                                    let is_ram = !self.ram_clear_steps.contains_key(&pair_key)
                                        && (-closing) >= 1.5;
                                    let post_va = *self.rigid_body_set[rb_handle].linvel();
                                    let post_wa = *self.rigid_body_set[rb_handle].angvel();
                                    let rb_b = self.tanks[&other_eid].rb_handle;
                                    let post_vb = *self.rigid_body_set[rb_b].linvel();
                                    let post_wb = *self.rigid_body_set[rb_b].angvel();
                                    let n_xz_len = n.x.hypot(n.z).max(1e-6);
                                    let rec = RamRecord {
                                        entity_a: eid,
                                        entity_b: other_eid,
                                        airborne: !(pre_grounded_a && pre_grounded_b),
                                        closing_speed: closing,
                                        separation: dist,
                                        point_a: [pt_a.x, pt_a.y, pt_a.z],
                                        point_b: [pt_b.x, pt_b.y, pt_b.z],
                                        normal_xz: [n.x / n_xz_len, n.z / n_xz_len],
                                        normal_impulse: total_imp,
                                        tangent_impulse: 0.0,
                                        mass_a: spec_a.mass,
                                        mass_b: spec_b.mass,
                                        velocity_a: [post_va.x, post_va.z],
                                        velocity_b: [post_vb.x, post_vb.z],
                                        yaw_rate_a: post_wa.y,
                                        yaw_rate_b: post_wb.y,
                                        ram: is_ram,
                                        ram_energy: energy,
                                        ram_energy_a: energy * share_a,
                                        ram_energy_b: energy * (1.0 - share_a),
                                    };
                                    let replace = step_ram_best
                                        .get(&pair_key)
                                        .is_none_or(|prev| energy > prev.ram_energy);
                                    if replace {
                                        step_ram_best.insert(pair_key, rec);
                                    }
                                }
                            }
                        }
                    } else {
                        // Static map or terrain contact
                        if self.solid_map_colliders.contains(&other) {
                            let t_mut = self.tanks.get_mut(&eid).unwrap();
                            t_mut.last_contact_kind = 1;
                            if dist < -0.15 {
                                t_mut.deep_static_embed = true;
                            }
                            if n_into_a.y.abs() <= 0.35 && total_imp > 0.0 {
                                wall_normal_accum += n_into_a;
                            }
                        }
                        if dist <= self.skin {
                            had_rigid_ground_hit = true;
                            if !grounded && n_into_a.y > 0.45 {
                                scrape_normal_accum += n_into_a;
                                scrape_normal_imp += total_imp.max(0.0);
                            }
                            let arm = pt_a - com_a;
                            let v_pt = v_a + w_a.cross(&arm);
                            let closing_speed = -v_pt.dot(&n_into_a);
                            let center_closing = (-v_a.dot(&n_into_a)).max(0.0);
                            if closing_speed > 0.5 && !pre_grounded_a {
                                let origin_a =
                                    com_a.coords - rot_a * self.tanks[&eid].spec.local_com.coords;
                                let local_pt = rot_a.transpose() * (pt_a.coords - origin_a);
                                let local_n = rot_a.transpose() * n_into_a;
                                let drop_h =
                                    (self.tanks[&eid].fall_peak_y - origin_a.y).max(0.0);
                                self.fall_witnesses.push(FallWitness {
                                    entity: eid,
                                    episode: self.tanks[&eid].fall_episode,
                                    local_point: [local_pt.x, local_pt.y, local_pt.z],
                                    local_normal: [local_n.x, local_n.y, local_n.z],
                                    world_point: [pt_a.x, pt_a.y, pt_a.z],
                                    world_normal: [n_into_a.x, n_into_a.y, n_into_a.z],
                                    speed: closing_speed,
                                    center_closing,
                                    drop_height: drop_h,
                                });
                            }
                        }
                    }
                }

                if had_rigid_ground_hit && self.tanks[&eid].restore_air_damping {
                    self.tanks.get_mut(&eid).unwrap().restore_air_damping = false;
                    self.rigid_body_set[rb_handle].set_linear_damping(0.003);
                }

                // Steel-on-ground sliding and spin friction when flipped or scraping on hull/turret
                if !grounded && scrape_normal_accum.norm_squared() > 1e-6 {
                    let n = scrape_normal_accum.normalize();
                    let mass = self.tanks[&eid].spec.mass.max(1.0);
                    let mu = 0.58;
                    let rb_mut = &mut self.rigid_body_set[rb_handle];
                    let v = *rb_mut.linvel();
                    let vn = v.dot(&n);
                    let vt = v - n * vn;
                    let vt_len = vt.norm();
                    if vt_len > 1e-4 {
                        let dv = (mu * self.gravity * self.integration_parameters.dt)
                            .max(mu * scrape_normal_imp / mass)
                            .min(vt_len);
                        rb_mut.set_linvel(v - (vt / vt_len) * dv, true);
                    }
                    let w = *rb_mut.angvel();
                    let spin_decay = (-4.5 * self.integration_parameters.dt).exp();
                    rb_mut.set_angvel(w * spin_decay, true);
                }

                // Smooth oblique wall glance alignment (matches WoT Blitz wall slide feel!)
                if grounded && wall_normal_accum.norm_squared() > 1e-6 {
                    let cmd = cmd_map.get(&eid);
                    let drive_fwd = cmd.map_or(0.0, |c| c.effort[2]);
                    let req_yaw = cmd.map_or(0.0, |c| c.yaw_rate_cmd);
                    if drive_fwd.abs() > 0.1 {
                        let nx = wall_normal_accum.x;
                        let nz = wall_normal_accum.z;
                        let n_len = nx.hypot(nz);
                        if n_len > 1e-6 {
                            let (nx, nz) = (nx / n_len, nz / n_len);
                            let iso = *self.rigid_body_set[rb_handle].position();
                            let cur_pose = pose_from_matrix(
                                iso.translation.vector,
                                iso.rotation.to_rotation_matrix().matrix(),
                                Some(self.tanks[&eid].pose),
                            );
                            let dir_sign = if drive_fwd >= 0.0 { 1.0 } else { -1.0 };
                            let move_x = cur_pose.yaw.sin() * dir_sign;
                            let move_z = cur_pose.yaw.cos() * dir_sign;
                            let mut tx = -nz;
                            let mut tz = nx;
                            if move_x * tx + move_z * tz < 0.0 {
                                tx = -tx;
                                tz = -tz;
                            }
                            let target_yaw =
                                tx.atan2(tz) + if drive_fwd < 0.0 { PI } else { 0.0 };
                            let mut angle_err = target_yaw - cur_pose.yaw;
                            angle_err -= TAU * (angle_err / TAU).round();
                            if angle_err.abs() > 1e-4
                                && angle_err.abs() <= PI / 3.0
                                && req_yaw * angle_err >= -1e-4
                            {
                                let max_rate = 125.0_f64.to_radians();
                                let desired_rate =
                                    (angle_err.abs() * 24.0).min(max_rate).copysign(angle_err);
                                let rb_mut = &mut self.rigid_body_set[rb_handle];
                                let mut w = *rb_mut.angvel();
                                w.y = desired_rate;
                                rb_mut.set_angvel(w, true);
                            }
                        }
                    }
                }

                if self.constrain_borders_and_terrain(eid) {
                    let t_mut = self.tanks.get_mut(&eid).unwrap();
                    if t_mut.last_contact_kind == 0 {
                        t_mut.last_contact_kind = 3;
                    }
                }
            }
        }

        // Apply ram speed retention & rearm cooldown tracking
        let mut fresh_ram_entities = BTreeSet::new();
        for (&pair_key, rec) in &step_ram_best {
            if rec.ram {
                fresh_ram_entities.insert(rec.entity_a);
                fresh_ram_entities.insert(rec.entity_b);
                self.ram_clear_steps.insert(pair_key, 0);
            }
            self.ram_records.push(rec.clone());
        }
        for eid in fresh_ram_entities {
            if let Some(tank) = self.tanks.get(&eid) {
                if tank.grounded {
                    let rb = &mut self.rigid_body_set[tank.rb_handle];
                    let mut v = *rb.linvel();
                    v.x *= 0.65;
                    v.z *= 0.65;
                    rb.set_linvel(v, true);
                }
            }
        }
        let tracked_pairs: Vec<(u32, u32)> = self.ram_clear_steps.keys().copied().collect();
        for pair in tracked_pairs {
            if touched_tank_pairs.contains(&pair) {
                self.ram_clear_steps.insert(pair, 0);
            } else {
                let next_c = self.ram_clear_steps[&pair] + 1;
                if next_c >= 15 {
                    self.ram_clear_steps.remove(&pair);
                } else {
                    self.ram_clear_steps.insert(pair, next_c);
                }
            }
        }

        self.refresh_queries();

        // Finalize poses, auto-recovery for overturned hulls, and StepResults
        let mut results = Vec::with_capacity(self.tanks.len());
        let entity_ids: Vec<u32> = self.tanks.keys().copied().collect();
        let has_any_events = !self.destroyed_events.is_empty()
            || !self.fall_witnesses.is_empty()
            || !self.ram_records.is_empty();

        for eid in entity_ids {
            if !self.tanks[&eid].present || self.tanks[&eid].frozen {
                let t = &self.tanks[&eid];
                let rot_mat = *quat_from_pose(t.pose).to_rotation_matrix().matrix();
                let mut out_flags = 0;
                if t.grounded {
                    out_flags |= OUT_GROUNDED;
                }
                results.push(UnifiedStepResult {
                    entity: eid,
                    flags: out_flags,
                    contact_kind: 0,
                    event_flags: if has_any_events { 1 } else { 0 },
                    pose: t.pose,
                    road: t.road,
                    velocity: [0.0; 3],
                    angular_velocity: [0.0; 3],
                    rotation_row0: [rot_mat[(0, 0)], rot_mat[(0, 1)], rot_mat[(0, 2)]],
                    rotation_row1: [rot_mat[(1, 0)], rot_mat[(1, 1)], rot_mat[(1, 2)]],
                    rotation_row2: [rot_mat[(2, 0)], rot_mat[(2, 1)], rot_mat[(2, 2)]],
                    auto_recovery_remaining: -1.0,
                });
                continue;
            }
            let piloted = cmd_map
                .get(&eid)
                .is_some_and(|c| (c.flags & CMD_PILOTED_FLIGHT) != 0);
            let rb_handle = self.tanks[&eid].rb_handle;
            let local_com = self.tanks[&eid].spec.local_com;
            let prev_pose = self.tanks[&eid].pose;

            let (iso, v_com, omega) = {
                let rb = &self.rigid_body_set[rb_handle];
                (*rb.position(), *rb.linvel(), *rb.angvel())
            };
            let mut rot_mat = *iso.rotation.to_rotation_matrix().matrix();
            let mut origin = iso.translation.vector;
            let com_offset = rot_mat * local_com.coords;
            // While grounded, report translational CoM road velocity (free of pitch/roll pendulum swing);
            // while airborne, report exact hull-origin 3D velocity.
            let mut v_out = if self.tanks[&eid].grounded {
                v_com
            } else {
                v_com - omega.cross(&com_offset)
            };
            let mut cur_omega = omega;

            let mut pose = pose_from_matrix(origin, &rot_mat, Some(prev_pose));
            let mut rebased = false;
            if self.tanks[&eid].grounded {
                let (canon, did_rebase) = canonical_ground_pose(pose);
                if did_rebase {
                    pose = canon;
                    rebased = true;
                    self.orientation_resets.push((eid, pose));
                }
            }

            // Overturned / wedged auto-recovery after 2.5s (also rescues hulls deeply embedded in houses/rocks)
            let mut auto_rec_rem = -1.0;
            let embedded = self.tanks[&eid].deep_static_embed;
            if (!self.tanks[&eid].grounded || embedded) && !piloted {
                let upright = pose.pitch.cos() * pose.roll.cos();
                let anchor = self.tanks[&eid].stationary_anchor;
                let moved_far = anchor.is_none_or(|a| {
                    ((origin.x - a[0]).powi(2)
                        + (origin.y - a[1]).powi(2)
                        + (origin.z - a[2]).powi(2))
                    .sqrt()
                        > 0.5
                });
                if moved_far {
                    let t_mut = self.tanks.get_mut(&eid).unwrap();
                    t_mut.stationary_anchor = Some([origin.x, origin.y, origin.z]);
                    t_mut.stationary_time = 0.0;
                } else {
                    let t_mut = self.tanks.get_mut(&eid).unwrap();
                    t_mut.stationary_time += dt;
                    if (upright < 0.5 || embedded) && t_mut.stationary_time >= 0.2 {
                        auto_rec_rem = (2.5 - t_mut.stationary_time).max(0.0);
                    }
                    if t_mut.stationary_time >= 2.5 {
                        let fwd = rot_mat.column(2);
                        let rec_yaw = if fwd.x.hypot(fwd.z) > 0.1 {
                            fwd.x.atan2(fwd.z)
                        } else {
                            pose.yaw
                        };
                        if let Some(rec_pose) = self.find_recovery_pose(eid, origin, rec_yaw) {
                            let from_pos = [origin.x, origin.y, origin.z];
                            let to_pos = [rec_pose.x, rec_pose.y, rec_pose.z];
                            self.relocate_tank(eid, rec_pose, [0.0; 3], [0.0; 3], true)?;
                            self.recoveries.push((eid, from_pos, to_pos));
                            pose = rec_pose;
                            origin = Vector3::new(pose.x, pose.y, pose.z);
                            rot_mat = *quat_from_pose(pose).to_rotation_matrix().matrix();
                            v_out = Vector3::zeros();
                            cur_omega = Vector3::zeros();
                            auto_rec_rem = -1.0;
                        } else {
                            self.tanks.get_mut(&eid).unwrap().stationary_time = 0.0;
                        }
                    }
                }
            } else {
                let t_mut = self.tanks.get_mut(&eid).unwrap();
                t_mut.stationary_anchor = None;
                t_mut.stationary_time = 0.0;
            }

            let t_mut = self.tanks.get_mut(&eid).unwrap();
            t_mut.pose = pose;
            if t_mut.grounded {
                t_mut.road.x = pose.x;
                t_mut.road.z = pose.z;
                t_mut.road.yaw = pose.yaw;
            }

            let start_p = start_positions.get(&eid).copied().unwrap_or(origin);
            let moved = (origin - start_p).norm() > 1e-5
                || (pose.yaw - prev_pose.yaw).abs() > 1e-5;
            let blocked = !moved
                && cmd_map
                    .get(&eid)
                    .is_some_and(|c| c.vx_cmd.hypot(c.vz_cmd) > 0.25);

            let mut out_flags = 0;
            if moved {
                out_flags |= OUT_MOVED;
            }
            if t_mut.grounded {
                out_flags |= OUT_GROUNDED;
            }
            if blocked {
                out_flags |= OUT_BLOCKED;
            }
            if rebased {
                out_flags |= OUT_REBASED;
            }
            let event_flags = u32::from(
                has_any_events
                    || !self.recoveries.is_empty()
                    || !self.orientation_resets.is_empty(),
            );

            results.push(UnifiedStepResult {
                entity: eid,
                flags: out_flags,
                contact_kind: t_mut.last_contact_kind,
                event_flags,
                pose,
                road: t_mut.road,
                velocity: [v_out.x, v_out.y, v_out.z],
                angular_velocity: [cur_omega.x, cur_omega.y, cur_omega.z],
                rotation_row0: [rot_mat[(0, 0)], rot_mat[(0, 1)], rot_mat[(0, 2)]],
                rotation_row1: [rot_mat[(1, 0)], rot_mat[(1, 1)], rot_mat[(1, 2)]],
                rotation_row2: [rot_mat[(2, 0)], rot_mat[(2, 1)], rot_mat[(2, 2)]],
                auto_recovery_remaining: auto_rec_rem,
            });
        }

        Ok(results)
    }

    fn fit_ground_pose(&self, eid: u32, x: f64, z: f64, yaw: f64, ref_y: f64) -> Pose {
        let tank = &self.tanks[&eid];
        let (cy, sy) = (yaw.cos(), yaw.sin());
        let mut w_sum = 0.0;
        let mut y_sum = 0.0;
        let mut n_sum = Vector3::zeros();
        let mut max_floor = self.heightfield.height(x, z) - tank.spec.hull_clearance + self.skin;

        for st in &tank.spec.stations {
            let sx = x + cy * st.a + sy * st.b;
            let sz = z - sy * st.a + cy * st.b;
            let (gy, gn, _) = self.sample_road_surface(sx, sz, ref_y);
            if st.weight > 0.0 {
                w_sum += st.weight;
                y_sum += (gy - st.p) * st.weight;
                n_sum += gn * st.weight;
            }
            max_floor = max_floor.max(gy - st.p - self.suspension_travel);
        }
        let n = if n_sum.norm_squared() > 1e-8 {
            n_sum.normalize()
        } else {
            Vector3::new(0.0, 1.0, 0.0)
        };
        let fwd_raw = Vector3::new(sy, 0.0, cy);
        let fwd_proj = fwd_raw - n * fwd_raw.dot(&n);
        let (pitch, roll) = if fwd_proj.norm_squared() > 1e-8 {
            let fwd = fwd_proj.normalize();
            let right = n.cross(&fwd).normalize();
            let rot = Matrix3::from_columns(&[right, n, fwd]);
            let p = pose_from_matrix(Vector3::zeros(), &rot, None);
            (p.pitch, p.roll)
        } else {
            (0.0, 0.0)
        };
        let y = if w_sum > 0.0 {
            (y_sum / w_sum).max(max_floor)
        } else {
            max_floor
        };
        Pose {
            x,
            y,
            z,
            yaw,
            pitch,
            roll,
        }
    }

    fn pose_clear(&self, eid: u32, pose: Pose) -> bool {
        let tank = &self.tanks[&eid];
        let bounds = self.movement_bounds(tank);
        let margin = self.skin + 0.05;
        if pose.x < bounds[0] + margin
            || pose.x > bounds[2] - margin
            || pose.z < bounds[1] + margin
            || pose.z > bounds[3] - margin
        {
            return false;
        }
        let iso = isometry_from_pose(pose);
        let pred = |handle: ColliderHandle, collider: &Collider| {
            collider.is_enabled()
                && handle != tank.col_handle
                && (self.solid_map_colliders.contains(&handle)
                    || (self.tank_collisions && self.collider_to_entity.contains_key(&handle)))
        };
        let filter = QueryFilter::default().predicate(&pred);
        self.query_pipeline
            .intersection_with_shape(
                &self.rigid_body_set,
                &self.collider_set,
                &iso,
                tank.spec.compound_shape.as_ref(),
                filter,
            )
            .is_none()
    }

    fn find_recovery_pose(&self, eid: u32, origin: Vector3<f64>, yaw: f64) -> Option<Pose> {
        let mut offsets = vec![(0.0, 0.0)];
        for radius in [0.75, 1.5, 2.5, 3.5] {
            for i in 0..12 {
                let ang = i as f64 * TAU / 12.0;
                offsets.push((radius * ang.sin(), radius * ang.cos()));
            }
        }
        for radius in [5.0, 7.5, 10.0, 13.0] {
            for i in 0..16 {
                let ang = i as f64 * TAU / 16.0;
                offsets.push((radius * ang.sin(), radius * ang.cos()));
            }
        }
        let max_slope = self.tanks[&eid].spec.max_slope.max(35.0_f64.to_radians());
        for (dx, dz) in offsets {
            let cand = self.fit_ground_pose(eid, origin.x + dx, origin.z + dz, yaw, origin.y);
            if (cand.y - origin.y).abs() <= 6.0
                && cand.pitch.abs() <= max_slope
                && cand.roll.abs() <= max_slope
                && self.pose_clear(eid, cand)
            {
                return Some(cand);
            }
        }
        None
    }

    fn relocate_tank(
        &mut self,
        entity: u32,
        pose: Pose,
        velocity: [f64; 3],
        angular: [f64; 3],
        grounded: bool,
    ) -> Result<(), String> {
        let tank = self.tanks.get_mut(&entity).ok_or("Unknown tank entity")?;
        let iso = isometry_from_pose(pose);
        let rot = iso.rotation.to_rotation_matrix();
        let com_offset = rot.matrix() * tank.spec.local_com.coords;
        let w = Vector3::new(angular[0], angular[1], angular[2]);
        let v_orig = Vector3::new(velocity[0], velocity[1], velocity[2]);
        let v_com = v_orig + w.cross(&com_offset);

        let rb = &mut self.rigid_body_set[tank.rb_handle];
        rb.set_position(iso, true);
        rb.set_linvel(v_com, true);
        rb.set_angvel(w, true);
        rb.set_linear_damping(0.003);
        if let Some(col) = self.collider_set.get_mut(tank.col_handle) {
            col.set_position(iso);
        }

        tank.pose = pose;
        tank.road = pose;
        tank.grounded = grounded;
        tank.sandbox_landing = false;
        tank.restore_air_damping = false;
        tank.stationary_anchor = None;
        tank.stationary_time = 0.0;
        tank.fall_peak_y = pose.y;
        if !grounded {
            tank.fall_episode += 1;
        }
        self.refresh_queries();
        Ok(())
    }

    fn destroy_breakable_by_key(&mut self, key: &str, event_dir: Option<[f64; 2]>) {
        if let Some(items) = self.breakable_keys.remove(key) {
            for &(_, handle) in &items {
                if let Some(col) = self.collider_set.get_mut(handle) {
                    col.set_enabled(false);
                }
            }
            if let Some(dir) = event_dir {
                if let Ok(parsed_key) = serde_json::from_str::<Value>(key) {
                    self.destroyed_events.push((parsed_key, dir));
                }
            }
            if self.collision_zone.is_some() {
                self.parked_props.insert(key.to_owned(), items);
            }
        }
    }

    pub fn command(&mut self, req: &Value) -> Result<Value, String> {
        match req["operation"].as_str().ok_or("Missing operation")? {
            "relocate" => {
                let entity = req["entity"].as_u64().ok_or("Missing entity")? as u32;
                let p = vector::<6>(&req["pose"])?;
                let vel = req
                    .get("velocity")
                    .map(vector::<3>)
                    .transpose()?
                    .unwrap_or([0.0; 3]);
                let ang = req
                    .get("angular")
                    .map(vector::<3>)
                    .transpose()?
                    .unwrap_or([0.0; 3]);
                let grounded = req["grounded"].as_bool().unwrap_or(true);
                self.relocate_tank(
                    entity,
                    Pose {
                        x: p[0],
                        y: p[1],
                        z: p[2],
                        yaw: p[3],
                        pitch: p[4],
                        roll: p[5],
                    },
                    vel,
                    ang,
                    grounded,
                )?;
                Ok(Value::Null)
            }
            "set_velocity" => {
                let entity = req["entity"].as_u64().ok_or("Missing entity")? as u32;
                let vel = vector::<3>(&req["velocity"])?;
                let ang = req
                    .get("angular")
                    .map(vector::<3>)
                    .transpose()?
                    .unwrap_or([0.0; 3]);
                let grounded = req["grounded"].as_bool().unwrap_or(false);
                let tank = self.tanks.get_mut(&entity).ok_or("Unknown entity")?;
                let rb = &mut self.rigid_body_set[tank.rb_handle];
                let rot = rb.position().rotation.to_rotation_matrix();
                let com_offset = rot.matrix() * tank.spec.local_com.coords;
                let w = Vector3::new(ang[0], ang[1], ang[2]);
                let v_orig = Vector3::new(vel[0], vel[1], vel[2]);
                rb.set_linvel(v_orig + w.cross(&com_offset), true);
                rb.set_angvel(w, true);
                if let Some(damp) = req.get("linear_damping").and_then(Value::as_f64) {
                    rb.set_linear_damping(damp);
                    tank.restore_air_damping = true;
                }
                if let Some(sb) = req.get("sandbox_landing").and_then(Value::as_bool) {
                    tank.sandbox_landing = sb;
                }
                if tank.grounded && !grounded {
                    tank.fall_episode += 1;
                    tank.fall_peak_y = tank.pose.y;
                }
                tank.grounded = grounded;
                Ok(json!(true))
            }
            "set_presence" => {
                let entity = req["entity"].as_u64().ok_or("Missing entity")? as u32;
                let present = req["present"].as_bool().ok_or("Missing present")?;
                let tank = self.tanks.get_mut(&entity).ok_or("Unknown entity")?;
                tank.present = present;
                self.collider_set[tank.col_handle].set_enabled(present);
                self.rigid_body_set[tank.rb_handle].set_enabled(present);
                self.refresh_queries();
                Ok(Value::Null)
            }
            "movement_limits" => {
                let entity = req["entity"].as_u64().ok_or("Missing entity")? as u32;
                let bounds = req.get("bounds").map(vector::<4>).transpose()?;
                let circle = req.get("circle").map(vector::<3>).transpose()?;
                let tank = self.tanks.get_mut(&entity).ok_or("Unknown entity")?;
                tank.bounds_override = bounds;
                tank.circle = circle;
                Ok(Value::Null)
            }
            "replace_vehicle" => {
                self.install_tank(&req["vehicle"])?;
                self.refresh_queries();
                Ok(Value::Null)
            }
            "destroy" => {
                let key = req["key"].to_string();
                self.destroy_breakable_by_key(&key, None);
                self.refresh_queries();
                Ok(Value::Null)
            }
            "restore_prop" => {
                let key = req["key"].to_string();
                if let Some(items) = self.parked_props.remove(&key) {
                    for &(_, handle) in &items {
                        if let Some(col) = self.collider_set.get_mut(handle) {
                            col.set_enabled(true);
                        }
                    }
                    self.breakable_keys.insert(key, items);
                    self.refresh_queries();
                }
                Ok(Value::Null)
            }
            "ground_pose" => {
                let entity = req["entity"].as_u64().ok_or("Missing entity")? as u32;
                let x = req["x"].as_f64().ok_or("Missing x")?;
                let z = req["z"].as_f64().ok_or("Missing z")?;
                let yaw = req["yaw"].as_f64().ok_or("Missing yaw")?;
                let ref_y = req
                    .get("ref_y")
                    .and_then(Value::as_f64)
                    .unwrap_or_else(|| self.heightfield.height(x, z));
                let check_clear = req["check_clear"].as_bool().unwrap_or(false);
                let p = self.fit_ground_pose(entity, x, z, yaw, ref_y);
                let clear = if check_clear {
                    self.pose_clear(entity, p)
                } else {
                    true
                };
                Ok(json!({
                    "pose": [p.x, p.y, p.z, p.yaw, p.pitch, p.roll],
                    "clear": clear
                }))
            }
            "pose_clear" => {
                let entity = req["entity"].as_u64().ok_or("Missing entity")? as u32;
                let p = vector::<6>(&req["pose"])?;
                let pose = Pose {
                    x: p[0],
                    y: p[1],
                    z: p[2],
                    yaw: p[3],
                    pitch: p[4],
                    roll: p[5],
                };
                let tank = &self.tanks[&entity];
                let bounds = self.movement_bounds(tank);
                let margin = self.skin + 0.05;
                let mut hits: Vec<i32> = Vec::new();
                if pose.x < bounds[0] + margin
                    || pose.x > bounds[2] - margin
                    || pose.z < bounds[1] + margin
                    || pose.z > bounds[3] - margin
                {
                    hits.push(-2);
                }
                let iso = isometry_from_pose(pose);
                let pred = |handle: ColliderHandle, collider: &Collider| {
                    collider.is_enabled()
                        && handle != tank.col_handle
                        && (self.solid_map_colliders.contains(&handle)
                            || (self.tank_collisions && self.collider_to_entity.contains_key(&handle)))
                };
                let filter = QueryFilter::default().predicate(&pred);
                self.query_pipeline.intersections_with_shape(
                    &self.rigid_body_set,
                    &self.collider_set,
                    &iso,
                    tank.spec.compound_shape.as_ref(),
                    filter,
                    |handle| {
                        let bid = self.collider_to_body_id.get(&handle).copied().unwrap_or(-1);
                        if !hits.contains(&bid) {
                            hits.push(bid);
                        }
                        true
                    },
                );
                Ok(json!(hits))
            }
            "set_frozen" => {
                let entity = req["entity"].as_u64().ok_or("Missing entity")? as u32;
                let frozen = req["frozen"].as_bool().ok_or("Missing frozen")?;
                let tank = self.tanks.get_mut(&entity).ok_or("Unknown entity")?;
                tank.frozen = frozen;
                let rb = &mut self.rigid_body_set[tank.rb_handle];
                rb.set_body_type(
                    if frozen {
                        RigidBodyType::Fixed
                    } else {
                        RigidBodyType::Dynamic
                    },
                    true,
                );
                if frozen {
                    rb.set_linvel(Vector3::zeros(), true);
                    rb.set_angvel(Vector3::zeros(), true);
                }
                self.refresh_queries();
                Ok(Value::Null)
            }
            "drain_events" => {
                let destroyed: Vec<_> = self
                    .destroyed_events
                    .drain(..)
                    .map(|(k, dir)| json!({"key": k, "direction": dir}))
                    .collect();
                let falls: Vec<_> = self
                    .fall_witnesses
                    .drain(..)
                    .map(|w| {
                        json!({
                            "entity": w.entity,
                            "episode": w.episode,
                            "local_point": w.local_point,
                            "local_normal": w.local_normal,
                            "world_point": w.world_point,
                            "world_normal": w.world_normal,
                            "speed": w.speed,
                            "center_closing": w.center_closing,
                            "drop_height": w.drop_height,
                        })
                    })
                    .collect();
                let rams: Vec<_> = self
                    .ram_records
                    .drain(..)
                    .map(|r| {
                        json!({
                            "entity_a": r.entity_a,
                            "entity_b": r.entity_b,
                            "airborne": r.airborne,
                            "closing_speed": r.closing_speed,
                            "separation": r.separation,
                            "point_a": r.point_a,
                            "point_b": r.point_b,
                            "normal": r.normal_xz,
                            "normal_impulse": r.normal_impulse,
                            "tangent_impulse": r.tangent_impulse,
                            "mass_a": r.mass_a,
                            "mass_b": r.mass_b,
                            "mass_model": "aabb_uniform",
                            "velocity_a": r.velocity_a,
                            "velocity_b": r.velocity_b,
                            "yaw_rate_a": r.yaw_rate_a,
                            "yaw_rate_b": r.yaw_rate_b,
                            "ram": r.ram,
                            "ram_energy": r.ram_energy,
                            "ram_energy_a": r.ram_energy_a,
                            "ram_energy_b": r.ram_energy_b,
                        })
                    })
                    .collect();
                let recoveries: Vec<_> = self
                    .recoveries
                    .drain(..)
                    .map(|(e, a, b)| json!([e, a, b]))
                    .collect();
                let resets: Vec<_> = self
                    .orientation_resets
                    .drain(..)
                    .map(|(e, p)| json!([e, [p.x, p.y, p.z, p.yaw, p.pitch, p.roll]]))
                    .collect();
                Ok(json!({
                    "destroyed": destroyed,
                    "falls": falls,
                    "rams": rams,
                    "recoveries": recoveries,
                    "orientation_resets": resets,
                }))
            }
            _ => Err("Unknown unified command".into()),
        }
    }
}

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
            let r_gr = ground::rotation(p);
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
