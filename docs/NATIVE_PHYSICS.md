# Arena physics

Each live arena runs a single 6DOF Rapier3D (`rapier3d-f64`) world inside the
Rust `physics_core` library. Terrain heightfields, static map meshes,
destructible props and tank rigid bodies all live in that world; separate
arenas and divergent Time Stop branches each keep their own isolated world.

## Simulation step and contacts

The fixed step runs at 60 Hz (`dt = 1/60 s`). On each tick, Rust:

- casts suspension and road queries against the heightmap and static map
  `TriMesh` colliders (including drivable roofs and bridges),
- applies spring-damper suspension, track lateral grip, slope traction limits
  and hull-on-ground sliding friction when overturned,
- advances all dynamic tank rigid bodies together through Rapier3D so rams,
  pushes, low-gravity jumps and mid-air collisions share one solver,
- reports contact pairs, ram impulses and broken props back to Python for
  damage, spotting, game events and Time Stop state handling.

An orientation-aware terrain guard prevents high-speed tunneling through thin
slopes without breaking landing impacts, and automatic recovery relocates a
tank if it flips or wedges deep inside static map geometry for more than 2.5 s.
On the Proving Ground, destroyed props are parked off-map and restored once the
footprint clears.

## Build and verify

The server, launcher and `solbreaker benchmark` share the same native physics
build. From a source checkout, compile the four Rust libraries and run the
physics test suite:

```sh
python tools/build_native.py --jobs 2
python -m unittest tests.test_unified_physics tests.test_unified_dynamics tests.test_static_visibility tests.test_proving_ground_rules tests.test_time_stop
```

The release workflow builds the Windows libraries from the tagged source, and
setup checks both library presence and ABI compatibility on launch.
