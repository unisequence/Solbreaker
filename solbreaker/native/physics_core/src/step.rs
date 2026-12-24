//! 60 Hz 6DOF physics step: suspension, track grip, slopes, contacts, and recovery ticks.

use crate::types::*;
use rapier3d_f64::na::{Matrix3, Point3, Vector3};
use rapier3d_f64::prelude::RigidBodyHandle;
use rayon::prelude::*;
use std::collections::{BTreeMap, BTreeSet};
use std::f64::consts::{PI, TAU};
use tfs_sim_core::Pose;

struct TankSubstepWork {
    eid: u32,
    rb_handle: RigidBodyHandle,
    pre_state: (Point3<f64>, Matrix3<f64>, Vector3<f64>, Vector3<f64>, bool),
    origin_y: f64,
    was_grounded: bool,
    now_grounded: bool,
    new_road: Option<Pose>,
    steep_spinout: bool,
    fall_witnesses: Vec<FallWitness>,
    linear_impulse: Vector3<f64>,
    torque_impulse: Vector3<f64>,
}

impl UnifiedWorld {
    pub fn step(&mut self, dt: f64, commands: &[UnifiedStepCommand]) -> Result<Vec<UnifiedStepResult>, String> {
        if !dt.is_finite() || dt <= 0.0 || dt > 1.0 {
            return Err("Invalid unified physics dt".into());
        }
        // Suspension and Rapier share the same bounded pool for the whole
        // tick. The caller waits once instead of twice per substep.
        crate::physics_pool().install(|| self.step_in_pool(dt, commands))
    }

    fn step_in_pool(&mut self, dt: f64, commands: &[UnifiedStepCommand]) -> Result<Vec<UnifiedStepResult>, String> {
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
        let entity_ids: Vec<u32> = self.tanks.keys().copied().collect();

        for _sub in 0..substeps {
            // QueryPipeline is already updated at the end of the previous step()/command and
            // by physics_pipeline.step(..., Some(&mut self.query_pipeline)) on each substep.

            // Update circular collision zone memberships if configured
            if self.collision_zone.is_some() {
                for &eid in &entity_ids {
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

            // Snapshot pre-substep rigid states & compute 16-station suspension/track impulses
            // in parallel across tanks via Rayon, then apply deterministically in entity order.
            let mut pre_states: BTreeMap<u32, (Point3<f64>, Matrix3<f64>, Vector3<f64>, Vector3<f64>, bool)> =
                BTreeMap::new();

            let compute_tank = |&eid: &u32| -> Option<TankSubstepWork> {
                let t = &self.tanks[&eid];
                if !t.present || t.frozen {
                    return None;
                }
                let rb_handle = t.rb_handle;
                let spec_mass = t.spec.mass;
                let local_com = t.spec.local_com;
                let inertia_diag = t.spec.inertia_diag;
                let max_slope = t.spec.max_slope;
                let var_a = t.spec.var_a;
                let var_b = t.spec.var_b;
                let was_grounded = t.grounded;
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

                let rb = &self.rigid_body_set[rb_handle];
                let iso = *rb.position();
                let v_com = *rb.linvel();
                let omega = *rb.angvel();
                let origin = iso.translation.vector;
                let rot_mat = *iso.rotation.to_rotation_matrix().matrix();
                let com_world = Point3::from(origin + rot_mat * local_com.coords);
                let pre_state = (com_world, rot_mat, v_com, omega, was_grounded);

                let peak_y = if !was_grounded {
                    t.fall_peak_y.max(origin.y)
                } else {
                    t.fall_peak_y
                };
                let episode = t.fall_episode;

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
                let mut local_witnesses: Vec<FallWitness> = Vec::new();

                let omega_h = self.suspension_omega; // heave natural frequency
                let static_sag = self.gravity / (omega_h * omega_h);
                let max_droop = if was_grounded {
                    self.suspension_travel + 0.14
                } else {
                    self.suspension_travel + 0.04
                };

                if !piloted && up.y > 0.22 {
                    for st in &t.spec.stations {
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
                                local_witnesses.push(FallWitness {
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
                let new_road = if contact_weight > 0.15 {
                    let yaw_cur = t.pose.yaw;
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
                    Some(Pose {
                        x: origin.x,
                        y: road_y,
                        z: origin.z,
                        yaw: yaw_cur,
                        pitch: r_pitch,
                        roll: r_roll,
                    })
                } else {
                    None
                };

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

                // Track Traction, Lateral Grip, Hill-Hold & Inertial Lean
                let mut track_linear_impulse = Vector3::zeros();
                let mut track_torque_impulse = Vector3::zeros();
                let mut steep_spinout = false;

                if now_grounded {
                    let traction_scale = (contact_weight / 0.50).clamp(0.55, 1.0);
                    let cliff_angle = max_slope.max(38.0_f64.to_radians());
                    let walkable = road_n.y >= cliff_angle.cos();

                    let g_normal = road_n * gravity_vec.dot(&road_n);
                    let g_tangent = gravity_vec - g_normal;

                    let (vx_des, vz_des) = if (cmd.flags & CMD_HAS_DRIVE) != 0 {
                        (cmd.vx_cmd, cmd.vz_cmd)
                    } else {
                        (0.0, 0.0)
                    };

                    let vy_des = -(road_n.x * vx_des + road_n.z * vz_des) / road_n.y.max(0.25);
                    let v_des = Vector3::new(vx_des, vy_des, vz_des);

                    let v_curr_tan = v_com - road_n * v_com.dot(&road_n);
                    let has_drive = (cmd.flags & CMD_HAS_DRIVE) != 0;

                    let mut steep_downhill: Option<Vector3<f64>> = None;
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
                            }
                        }
                    }

                    let dv = v_des - v_curr_tan;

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

                    if walkable {
                        dv_applied -= g_tangent * h;
                    }

                    track_linear_impulse = dv_applied * spec_mass;

                    let omega_up = omega.dot(&up);
                    let drive_yaw_cap = (cmd.track_yaw_rate.abs() * 1.35 + 0.55).clamp(1.5, 3.0);
                    let target_yaw_rate = if has_drive {
                        cmd.yaw_rate_cmd.clamp(-drive_yaw_cap, drive_yaw_cap)
                    } else {
                        omega_up * (-10.0 * h).exp()
                    };
                    let d_omega_y = (target_yaw_rate - omega_up) * traction_scale;
                    let i_yy = inertia_diag.y;
                    let max_d_omega = 18.0 * traction_scale * h;
                    track_torque_impulse += up * (i_yy * d_omega_y.clamp(-max_d_omega, max_d_omega));

                    let lean_authority = ((contact_weight - 0.65) / 0.35).clamp(0.0, 1.0);
                    if lean_authority > 0.0 {
                        let pitch_lean_target = (-cmd.effort[0] * 0.0034).clamp(-0.026, 0.026);
                        let roll_lean_target = (-cmd.effort[1] * 0.0026).clamp(-0.024, 0.024);
                        let k_pitch = spec_mass * omega_h * omega_h * var_b;
                        let k_roll = spec_mass * omega_h * omega_h * var_a;
                        let _ = self.angular_omega;
                        track_torque_impulse +=
                            right * (k_pitch * pitch_lean_target * lean_authority * h);
                        track_torque_impulse +=
                            fwd * (k_roll * roll_lean_target * lean_authority * h);
                    }
                } else if contact_weight > 0.05 && aligned && !piloted {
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

                Some(TankSubstepWork {
                    eid,
                    rb_handle,
                    pre_state,
                    origin_y: origin.y,
                    was_grounded,
                    now_grounded,
                    new_road,
                    steep_spinout,
                    fall_witnesses: local_witnesses,
                    linear_impulse: total_sus_impulse + track_linear_impulse,
                    torque_impulse: total_sus_torque_impulse + track_torque_impulse,
                })
            };

            let results: Vec<Option<TankSubstepWork>> = if entity_ids.len() >= 4 {
                entity_ids.par_iter().map(compute_tank).collect()
            } else {
                entity_ids.iter().map(compute_tank).collect()
            };

            for work in results.into_iter().flatten() {
                pre_states.insert(work.eid, work.pre_state);
                if !work.fall_witnesses.is_empty() {
                    self.fall_witnesses.extend(work.fall_witnesses);
                }
                let mut restore_damping = false;
                {
                    let t_mut = self.tanks.get_mut(&work.eid).unwrap();
                    if !work.was_grounded {
                        t_mut.fall_peak_y = t_mut.fall_peak_y.max(work.origin_y);
                    }
                    if let Some(road) = work.new_road {
                        t_mut.road = road;
                    }
                    if work.was_grounded && !work.now_grounded {
                        t_mut.fall_episode += 1;
                        t_mut.fall_peak_y = work.origin_y;
                        t_mut.fall_gap_steps = 0;
                    } else if !work.was_grounded && work.now_grounded {
                        t_mut.sandbox_landing = false;
                        if t_mut.restore_air_damping {
                            t_mut.restore_air_damping = false;
                            restore_damping = true;
                        }
                    }
                    t_mut.grounded = work.now_grounded;
                    if work.steep_spinout {
                        t_mut.last_contact_kind = 3;
                    }
                }
                let rb_mut = &mut self.rigid_body_set[work.rb_handle];
                // A wing against a detailed building can stall the swept TOI
                // solver. Only jets use discrete contacts at 240 Hz. Speed
                // and length alone must never disable CCD for gravity tanks.
                if self.tanks[&work.eid].spec.jet {
                    rb_mut.enable_ccd(h > (1.0 / 240.0 + 1e-9));
                }
                if self.pitch_acceleration > 0.0 && !work.now_grounded {
                    // Mode 42 flight fits g down plus the projection of
                    // another 5 m/s² down onto the hull's local +Z axis.
                    let forward = rb_mut.rotation() * Vector3::z();
                    // A newly installed body has no computed inverse mass
                    // until Rapier runs its first substep. Integrate the
                    // acceleration directly, including that first substep.
                    let dv = forward * (-self.pitch_acceleration * forward.y * h);
                    rb_mut.set_linear_damping(0.0);
                    rb_mut.set_linvel(rb_mut.linvel() + dv, true);
                } else if restore_damping || (self.pitch_acceleration > 0.0 && !work.was_grounded) {
                    rb_mut.set_linear_damping(0.003);
                }
                rb_mut.apply_impulse(work.linear_impulse, true);
                rb_mut.apply_torque_impulse(work.torque_impulse, true);
            }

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
                        for manifold in &pair.manifolds {
                            let n_world = if flip { -manifold.data.normal } else { manifold.data.normal };
                            for pt in &manifold.points {
                                total_imp += pt.data.impulse;
                                if pt.dist < deepest_dist {
                                    deepest_dist = pt.dist;
                                    // Rapier reports points local to each child of
                                    // a compound. Restore their offsets before using
                                    // the pre-impact pose for the contact arms.
                                    let p1 = manifold.subshape_pos1.map_or(pt.local_p1, |m| m * pt.local_p1);
                                    let p2 = manifold.subshape_pos2.map_or(pt.local_p2, |m| m * pt.local_p2);
                                    best_pt_a = if flip { p2 } else { p1 };
                                    best_pt_b = if flip { p1 } else { p2 };
                                    best_normal = n_world;
                                }
                            }
                        }
                        (other, deepest_dist, best_pt_a, best_pt_b, best_normal, total_imp)
                    })
                    .collect();

                for (other, dist, local_a, local_b, normal_out_of_a, total_imp) in pairs {
                    let arm_a = rot_a * (local_a - self.tanks[&eid].spec.local_com);
                    let pt_a = com_a + arm_a;
                    // Note: in Rapier, `manifold.data.normal` points from collider1 toward collider2!
                    // So `normal_out_of_a` points from A toward `other`. Inward normal into A is `-normal_out_of_a`!
                    let n_into_a = -normal_out_of_a;
                    if let Some(&other_eid) = self.collider_to_entity.get(&other) {
                        self.tanks.get_mut(&eid).unwrap().last_contact_kind = 2;
                        if eid < other_eid {
                            let pair_key = (eid, other_eid);
                            touched_tank_pairs.insert(pair_key);
                            if let Some(&(com_b, rot_b, v_b, w_b, pre_grounded_b)) =
                                pre_states.get(&other_eid)
                            {
                                // Normal pointing from B toward A is `n_into_a`!
                                let n = n_into_a;
                                let arm_b = rot_b * (local_b - self.tanks[&other_eid].spec.local_com);
                                let pt_b = com_b + arm_b;
                                let va_pt = v_a + w_a.cross(&arm_a);
                                let vb_pt = v_b + w_b.cross(&arm_b);
                                let rel = va_pt - vb_pt;
                                let closing = rel.dot(&n); // < 0 means closing!
                                if closing < -0.05 && total_imp >= 0.0 {
                                    let spec_a = &self.tanks[&eid].spec;
                                    let spec_b = &self.tanks[&other_eid].spec;
                                    let ang_a = arm_a.cross(&n).transpose() * rot_a;
                                    let ang_b = arm_b.cross(&n).transpose() * rot_b;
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
                            let v_pt = v_a + w_a.cross(&arm_a);
                            let closing_speed = -v_pt.dot(&n_into_a);
                            let center_closing = (-v_a.dot(&n_into_a)).max(0.0);
                            if closing_speed > 0.5 && !pre_grounded_a {
                                let origin_a =
                                    com_a.coords - rot_a * self.tanks[&eid].spec.local_com.coords;
                                let local_n = rot_a.transpose() * n_into_a;
                                let drop_h =
                                    (self.tanks[&eid].fall_peak_y - origin_a.y).max(0.0);
                                self.fall_witnesses.push(FallWitness {
                                    entity: eid,
                                    episode: self.tanks[&eid].fall_episode,
                                    local_point: [local_a.x, local_a.y, local_a.z],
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

                // Cap grounded yaw spin rate from track_yaw_rate (not runaway yaw_rate_cmd)
                // so close-quarters tank-to-tank contact resolution cannot whip a hull around.
                if grounded {
                    let track_yaw = cmd_map.get(&eid).map_or(0.0, |c| c.track_yaw_rate);
                    let yaw_cap = (track_yaw.abs() * 1.35 + 0.55).clamp(1.5, 3.0);
                    let rb_mut = &mut self.rigid_body_set[rb_handle];
                    let w = *rb_mut.angvel();
                    if w.y.abs() > yaw_cap {
                        rb_mut.set_angvel(Vector3::new(w.x, w.y.clamp(-yaw_cap, yaw_cap), w.z), true);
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

}
