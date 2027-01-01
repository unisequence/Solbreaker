//! World setup, terrain/mesh installation, raycasts, and border/terrain guards.

use crate::terrain::Heightfield;
use crate::types::*;
use crate::vector;
use rapier3d_f64::na::{DMatrix, Isometry3, Point3, Vector3};
use rapier3d_f64::prelude::*;
use serde_json::Value;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::num::NonZeroUsize;
use tfs_sim_core::Pose;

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
            pitch_acceleration: config["pitch_acceleration"]
                .as_f64()
                .filter(|v| v.is_finite() && *v > 0.0)
                .unwrap_or(0.0),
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
            road_mask: crate::terrain::RoadMask::new(default_bounds),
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

    pub(crate) fn install_terrain(&mut self, terrain_cfg: &Value, heights: &[u16]) -> Result<(), String> {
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

    pub(crate) fn install_meshes(&mut self, config: &Value, meshes: &[UnifiedMeshInput]) -> Result<(), String> {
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
                let triangle = [chunk[0], chunk[1], chunk[2]];
                if mesh.kind == 0 {
                    self.road_mask.insert(triangle.map(|idx| {
                        let p = vertices[idx as usize];
                        [p.x, p.z]
                    }));
                }
                indices.push(triangle);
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

    pub(crate) fn tank_interaction_groups(&self, in_zone: bool) -> InteractionGroups {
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

    pub(crate) fn zone_contains(&self, x: f64, z: f64) -> bool {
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
            .friction(0.08)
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

    pub(crate) fn refresh_queries(&mut self) {
        self.query_pipeline.update(&self.collider_set);
    }

    pub(crate) fn terrain_height_and_normal(&self, x: f64, z: f64) -> (f64, Vector3<f64>) {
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

    pub(crate) fn sample_road_surface(&self, x: f64, z: f64, ref_y: f64) -> (f64, Vector3<f64>, bool) {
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
            || !self.road_mask.may_intersect(x, z)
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

    fn static_hit(&self, ray: &Ray, dist: f64) -> Option<(ColliderHandle, RayIntersection)> {
        // Group filters alone exclude breakable props. Match only live static
        // geometry for both the nearest-hit and line-of-sight queries.
        let pred = |handle: ColliderHandle, collider: &Collider| {
            collider.is_enabled()
                && self.collider_to_body_id.contains_key(&handle)
                && !self.collider_to_entity.contains_key(&handle)
        };
        self.query_pipeline.cast_ray_and_get_normal(
            &self.rigid_body_set,
            &self.collider_set,
            ray,
            dist,
            true,
            QueryFilter::default().predicate(&pred),
        )
    }

    /// Re-test recently hit faces in the same batch of nearby sight lines.
    /// One confirmed occluder suffices. A miss always uses the full pipeline.
    fn sight_tester(&self) -> impl FnMut([f64; 3], [f64; 3]) -> bool + '_ {
        use rapier3d_f64::parry::shape::{FeatureId, Triangle};
        const END: f64 = 0.999;
        let mut faces: [Option<(&Collider, Triangle)>; 4] = [None; 4];
        let mut next = 0;
        move |start, end| {
            let start = Point3::from(start);
            let delta = Point3::from(end) - start;
            let dist = delta.norm();
            if !dist.is_finite() || dist <= 1e-12 {
                return true;
            }
            let ray = Ray::new(start, delta / dist);
            if faces.iter().flatten().any(|(collider, tri)| {
                tri.cast_ray(collider.position(), &ray, dist, true)
                    .is_some_and(|t| t / dist < END)
            }) {
                return false;
            }
            let Some((handle, hit)) = self.static_hit(&ray, dist) else {
                return true;
            };
            if hit.time_of_impact / dist >= END || self.collider_to_body_id[&handle] < 0 {
                return true;
            }
            let FeatureId::Face(face) = hit.feature else {
                return false;
            };
            // Parry numbers back faces after the front faces.
            let collider = &self.collider_set[handle];
            let shape = collider.shape();
            let tri = if let Some(mesh) = shape.as_trimesh() {
                Some(mesh.triangle(face % mesh.num_triangles() as u32))
            } else if let Some(grid) = shape.as_heightfield() {
                grid.triangle_at_id(face % (2 * grid.nrows() * grid.ncols()) as u32)
            } else {
                None
            };
            if let Some(tri) = tri {
                faces[next] = Some((collider, tri));
                next = (next + 1) % faces.len();
            }
            false
        }
    }

    /// The length of the occluded prefix is the first visible sample,
    /// or the entire group length when even the turret is occluded.
    pub(crate) fn first_visible(&self, inputs: &[UnifiedSightQuery], out: &mut [u8]) {
        let probe = |q: &UnifiedSightQuery, index: &mut u8| {
            let mut clear = self.sight_tester();
            let ends = &q.ends[..q.count as usize];
            *index = ends.iter().position(|&end| clear(q.start, end)).unwrap_or(ends.len()) as u8;
        };
        if inputs.len() >= 4 {
            use rayon::prelude::*;
            crate::physics_pool().install(|| {
                inputs.par_iter().zip(out.par_iter_mut()).for_each(|(q, i)| probe(q, i));
            });
        } else {
            for (q, i) in inputs.iter().zip(out) {
                probe(q, i);
            }
        }
    }

    pub(crate) fn visibility_mask(&self, inputs: &[UnifiedRayInput], out: &mut [u8]) {
        let probe = |rays: &[UnifiedRayInput], mask: &mut [u8]| {
            let mut clear = self.sight_tester();
            for (input, visible) in rays.iter().zip(mask) {
                *visible = u8::from(clear(input.start, input.end));
            }
        };
        if inputs.len() >= 18 {
            use rayon::prelude::*;
            crate::physics_pool().install(|| {
                // Nine consecutive samples usually cover one target.
                inputs.par_chunks(9).zip(out.par_chunks_mut(9)).for_each(|(r, m)| probe(r, m));
            });
        } else {
            probe(inputs, out);
        }
    }

    pub fn cast_static_rays(&self, inputs: &[UnifiedRayInput], outputs: &mut [UnifiedRayOutput]) {
        let cast_one = |inp: &UnifiedRayInput, out: &mut UnifiedRayOutput| {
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
                return;
            }
            let ray = Ray::new(start, delta / dist);
            if let Some((handle, hit)) = self.static_hit(&ray, dist) {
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
        };
        if inputs.len() >= 16 {
            use rayon::prelude::*;
            crate::physics_pool().install(|| {
                inputs
                    .par_iter()
                    .zip(outputs.par_iter_mut())
                    .for_each(|(inp, out)| cast_one(inp, out));
            });
        } else {
            for (inp, out) in inputs.iter().zip(outputs.iter_mut()) {
                cast_one(inp, out);
            }
        }
    }

    pub(crate) fn movement_bounds(&self, tank: &TankBody) -> [f64; 4] {
        tank.bounds_override.unwrap_or(self.default_bounds)
    }

    pub(crate) fn constrain_borders_and_terrain(&mut self, entity: u32) -> bool {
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

}
