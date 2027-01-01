//! 6DOF rigid-body + 16-station raycast suspension physics core (`rapier3d-f64`).

pub mod commands;
pub mod ffi;
pub mod navigation;
pub mod recovery;
pub mod step;
pub mod terrain;
pub mod types;
pub mod world;

pub use ffi::*;
pub use types::*;

use serde_json::Value;
use std::sync::OnceLock;

/// Bounded Rayon worker pool (2..=4 threads) so 240 Hz substeps never contend
/// with the game client (Proton/Wine) or the Python event loop on the same host.
pub(crate) fn physics_pool() -> &'static rayon::ThreadPool {
    static POOL: OnceLock<rayon::ThreadPool> = OnceLock::new();
    POOL.get_or_init(|| {
        let threads = std::env::var("SOLBREAKER_PHYSICS_THREADS")
            .ok()
            .and_then(|v| v.parse::<usize>().ok())
            .filter(|&n| n >= 1)
            .unwrap_or_else(|| {
                std::thread::available_parallelism()
                    .map(|n| (n.get() / 4).clamp(2, 4))
                    .unwrap_or(4)
            });
        rayon::ThreadPoolBuilder::new()
            .num_threads(threads)
            .thread_name(|i| format!("sb-phys-{i}"))
            .build()
            .expect("failed to build physics_core rayon pool")
    })
}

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
