# Solbreaker Engineering Rules

- **Migrations are not closed until the old path is deleted.** Never leave a
  legacy fallback, dead feature flag, or parallel code path behind after a
  replacement lands (for example, `d3d11.dll` replaced on-disk exe patching,
  and native Rust physics replaced the Python ground solver).
- **Keep `d3d11.dll` critical hooks isolated from optional graphics hooks.**
  TLS, recon, battle settings, and sandbox bridges must stay independent of
  DX11/DXGI shader hooks (which are opt-in via `SOLBREAKER_DX11_SHADERS=1`).
- **Verify before tagging a release.** Run the unit test suite,
  `tools/audit_repository.py`, and the Windows `d3d11.dll` smoke check
  (`tools/smoke_client_dll.py`). Proton does not catch native Windows DX11
  swapchain/loader failures.
- **Maintain `release-files.txt`.** Every tracked source/asset file added or
  removed must be reflected in `release-files.txt`.
