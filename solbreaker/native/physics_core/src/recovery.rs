//! Ground fitting, clearance checks, tank relocation, and breakable destruction.

use crate::types::*;
use rapier3d_f64::na::{Matrix3, Vector3};
use rapier3d_f64::prelude::*;
use serde_json::Value;
use std::f64::consts::TAU;
use tfs_sim_core::Pose;

impl UnifiedWorld {
    pub(crate) fn fit_ground_pose(&self, eid: u32, x: f64, z: f64, yaw: f64, ref_y: f64) -> Pose {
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

    pub(crate) fn pose_clear(&self, eid: u32, pose: Pose) -> bool {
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

    pub(crate) fn find_recovery_pose(&self, eid: u32, origin: Vector3<f64>, yaw: f64) -> Option<Pose> {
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

    pub(crate) fn relocate_tank(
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

    pub(crate) fn destroy_breakable_by_key(&mut self, key: &str, event_dir: Option<[f64; 2]>) {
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

}
