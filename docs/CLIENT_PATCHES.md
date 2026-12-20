# Client runtime proxy (`d3d11.dll`)

Solbreaker leaves `wotblitz.exe` unmodified on disk and loads a freestanding
32-bit Win32 `d3d11.dll` proxy next to it. Windows loads the local DLL
automatically; on Linux with Proton, the launcher sets `WINEDLLOVERRIDES=d3d11=n,b`.
The original Blitz installation stays untouched.

## Supported build

Solbreaker targets Blitz build `11.22.0.1379_7407169`. Setup verifies the
executable against the pinned SHA-256 below:

| File | Size in bytes | SHA-256 |
| --- | ---: | --- |
| Stock `wotblitz.exe` | 74,615,296 | `1a33f2ac03e7bc101d8642a8cc82a1cbef31d9bf696d051e32d1d28348878eaf` |

## What `d3d11.dll` patches in memory

All hooks live under [`solbreaker/native/client_dll/`](../solbreaker/native/client_dll/)
and are cross-compiled for `i686-pc-windows-msvc` by
[`client_dll.py`](../solbreaker/client_dll.py):

| Module | Purpose |
| --- | --- |
| [`dllmain.c`](../solbreaker/native/client_dll/dllmain.c) & [`patcher.c`](../solbreaker/native/client_dll/patcher.c) | Real `System32\d3d11.dll` forwarding and in-memory code patching with original-byte verification |
| [`core_patches.c`](../solbreaker/native/client_dll/core_patches.c) | Local region picker, damage popup timing, gun-marker ray, hold-fire, replay controls, battle stats, private Windows documents profile, TLS `CURLOPT_SSL_VERIFYPEER` + CA bundle, ATGM target lock |
| [`recon_bridge.c`](../solbreaker/native/client_dll/recon_bridge.c) & [`recon_client.c`](../solbreaker/native/recon_client.c) | Server visibility updates, enemy markers, minimap, silhouettes, detection light and armor overlays |
| [`battle_settings_bridge.c`](../solbreaker/native/client_dll/battle_settings_bridge.c) | Standalone Battle Settings screen (`SolbreakerBotV4!`), navigation hook and save/load replies |
| [`sandbox_bridge.c`](../solbreaker/native/client_dll/sandbox_bridge.c) & [`sandbox_client.c`](../solbreaker/native/sandbox_client.c) | Sandbox input and missile camera, aiming circle, FOV, controls/zoom persistence, in-battle graphics settings, Sense Leakage HUD/items |
| [`dx11_hook.c`](../solbreaker/native/client_dll/dx11_hook.c) & [`shader_pack.c`](../solbreaker/native/client_dll/shader_pack.c) | Optional DX11 post-processing shader pack (ACES, Bloom, SSAO, presets, DXBC overrides) |

## Installation and migration from 0.4.x

[`client_setup.prepare`](../solbreaker/client_setup.py) copies the stock
`wotblitz.exe`, installs `d3d11.dll`, writes connection settings and patches
local UI resources in `client/Data/`.

For 11.21, use [Update to 11.22](INSTALL.md#upgrading-from-blitz-1121) in the launcher. It upgrades the executable, matching game resources and proxy DLL together. The legacy executable repair table only repairs the same game build.
