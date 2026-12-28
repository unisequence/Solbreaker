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

In standalone mode the Steam store never reports a country. For the first
local shop sync, `core_patches.c` shortens the 11.22 client's one-time
wait for `CountryFetched` from 30 seconds to 250 ms. It checks the timer
instructions and delay before changing them in memory. Catalog refreshes
still run every 120 seconds and notification checks every 60 seconds.
The local shop also drops the transparent CDN backdrop in `Shop.yaml`
while preserving the hangar blur and particle effects.

## Shop and Storage

The shop uses the local GGM service and the player's Solbreaker balance.
No WG account link or payment details are required. Open a card, select
the quantity and review the total before confirming.

| Container | Gold per item |
| --- | ---: |
| Black Box I | 500 |
| Old School | 1,000 |
| Collect 'Em All | 1,500 |
| Mega Container | 3,000 |
| Snow Globe | 25,000 |

Choose ×1, ×2, ×5, ×10, ×20, ×25 or ×35. The entire pack arrives unopened
in **Storage → Other**. The server charges the total once. Insufficient
gold cancels the whole order.

Mystery I keeps its own bundles and discounts, starting at ×2 for 500 gold.
The first Mystery I in a bundle opens immediately. The rest and all nested
boxes stay in Storage. Charms accrue in the background.
At 15 charms for Mystery I or 10 for II and III, the next box appears as
a separate reward. Black Boxes III–IX share a counter and grant one charm
each. Collecting 33 charms or opening Box X grants a Tier VIII–X vehicle
certificate.

The server saves free openings per player. Small Containers have three
free openings per day, seven minutes apart, resetting at 00:00 UTC. Big
and Huge Containers refresh every 60 and 156 hours respectively. The
sandbox uses the Tier X table and grants Free XP certificates in place
of orders and the extra garage slot. Select ⓘ to see drop rates.

The optional `solbreaker-shop-storage-11.22.sbpack` contains the offline
images for both Shop and Storage. Close the game, choose **Mods → Install
.sbpack…**, then restart the local server and client. For a separate server,
install the pack in the lab specified by the server's `--resource-client`.
No Steam image cache or private `market-art.json` is required. The pack
only supplies images. Quantity selection requires the updated Solbreaker
server and client UI.

To supply custom icons, install a client `.sbpack` with
`Data/SolbreakerShop/<id>.webp` or `.png` files. For Black Box I the
shop SKU `3006` takes precedence over item `10292`. The charm uses `6643`
and the certificate uses `6644`. The server serves icons at `/market/art/`.
Built-in artwork works without a pack or a private local cache.

## Installation and migration from 0.4.x

[`client_setup.prepare`](../solbreaker/client_setup.py) copies the stock
`wotblitz.exe`, installs `d3d11.dll`, writes connection settings and patches
local UI resources in `client/Data/`.

For 11.21, use [Update to 11.22](INSTALL.md#upgrading-from-blitz-1121) in the launcher. It upgrades the executable, matching game resources and proxy DLL together. The legacy executable repair table only repairs the same game build.
