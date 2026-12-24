//! JSON command dispatcher for tank state, Time Stop freezing, impulses, and events.

use crate::types::*;
use crate::vector;
use rapier3d_f64::na::Vector3;
use rapier3d_f64::prelude::*;
use serde_json::{json, Value};
use tfs_sim_core::Pose;

impl UnifiedWorld {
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
            "reshape_jet" => {
                // A lost surface changes contacts, not the rigid body's
                // origin, momentum, fall episode or movement limits.
                let entry = &req["vehicle"];
                let entity = entry["id"].as_u64().ok_or("Missing entity")? as u32;
                let spec = TankSpec::from_json(entry, self.suspension_travel)?;
                let tank = self.tanks.get_mut(&entity).ok_or("Unknown entity")?;
                if !tank.spec.jet || !spec.jet || spec.body_id != tank.spec.body_id {
                    return Err("Not the current jet body".into());
                }
                self.collider_set[tank.col_handle].set_shape(spec.compound_shape.clone());
                tank.spec.compound_shape = spec.compound_shape;
                tank.spec.chassis_boxes = spec.chassis_boxes;
                tank.spec.dynamic_bounds = spec.dynamic_bounds;
                self.refresh_queries();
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
