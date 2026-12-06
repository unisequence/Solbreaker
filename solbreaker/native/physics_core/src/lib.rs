//! 6DOF rigid-body + 16-station raycast suspension physics core (`rapier3d-f64`).

pub mod commands;
pub mod ffi;
pub mod recovery;
pub mod step;
pub mod terrain;
pub mod types;
pub mod world;

pub use ffi::*;
pub use types::*;

use serde_json::Value;

pub(crate) fn vector<const N: usize>(value: &Value) -> Result<[f64; N], String> {
    let array = value.as_array().ok_or("Expected a numeric array")?;
    if array.len() != N {
        return Err("Invalid vector size".into());
    }
    let mut result = [0.; N];
    for (destination, source) in result.iter_mut().zip(array) {
        *destination = source.as_f64().ok_or("Expected a number")?;
        if !destination.is_finite() {
            return Err("Nonfinite vector".into());
        }
    }
    Ok(result)
}
