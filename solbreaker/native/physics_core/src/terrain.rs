//! Terrain heightfield sampling and Blitz Euler/quaternion orientation helpers.

use crate::vector;
use serde_json::Value;
use tfs_sim_core::drive::terrain_height;
use tfs_sim_core::{Pose, Terrain};

pub struct Heightfield {
    pub heights: Vec<u16>,
    size: u32,
    origin: [f64; 2],
    dimensions: [f64; 2],
    vertical: [f64; 2],
}

impl Heightfield {
    pub fn new(value: &Value, heights: &[u16]) -> Result<Self, String> {
        let size = value["size"].as_u64().ok_or("Missing terrain size")?;
        if size == 0 || size > 8192 {
            return Err("Invalid terrain size".into());
        }
        if heights.len() != (size * size) as usize {
            return Err("Invalid terrain grid".into());
        }
        let dimensions = vector::<2>(&value["dimensions"])?;
        if dimensions.iter().any(|v| *v <= 0.) {
            return Err("Invalid terrain dimensions".into());
        }
        Ok(Self {
            heights: heights.to_vec(),
            size: size as u32,
            origin: vector::<2>(&value["origin"])?,
            dimensions,
            vertical: vector::<2>(&value["vertical"])?,
        })
    }

    pub fn parameters(&self) -> Terrain {
        Terrain {
            heights: self.heights.as_ptr(),
            size: self.size,
            min_x: self.origin[0],
            min_z: self.origin[1],
            width: self.dimensions[0],
            depth: self.dimensions[1],
            height_min: self.vertical[0],
            height_range: self.vertical[1],
        }
    }

    pub fn height(&self, x: f64, z: f64) -> f64 {
        terrain_height(self.parameters(), &self.heights, x, z)
    }
}

pub fn rotation(pose: Pose) -> [[f64; 3]; 3] {
    let (cy, sy) = (pose.yaw.cos(), pose.yaw.sin());
    let (cp, sp) = (pose.pitch.cos(), pose.pitch.sin());
    let (cr, sr) = (pose.roll.cos(), pose.roll.sin());
    [
        [cy * cr + sy * sp * sr, -cy * sr + sy * sp * cr, sy * cp],
        [cp * sr, cp * cr, -sp],
        [-sy * cr + cy * sp * sr, sy * sr + cy * sp * cr, cy * cp],
    ]
}

pub fn quaternion(pose: Pose) -> [f64; 4] {
    let (cy, sy) = ((pose.yaw / 2.).cos(), (pose.yaw / 2.).sin());
    let (cp, sp) = ((pose.pitch / 2.).cos(), (pose.pitch / 2.).sin());
    let (cr, sr) = ((pose.roll / 2.).cos(), (pose.roll / 2.).sin());
    [
        cy * sp * cr + sy * cp * sr,
        sy * cp * cr - cy * sp * sr,
        cy * cp * sr - sy * sp * cr,
        cy * cp * cr + sy * sp * sr,
    ]
}
