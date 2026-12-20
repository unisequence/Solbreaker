# Blitz Engine Internals & Binary Formats

Reference for reverse-engineered DAVA/BigWorld formats used by **World of Tanks Blitz `11.22.0.1379_7407169`** (32-bit x86 Windows PE, `ImageBase = 0x00400000`, MSVC) and **Solbreaker**.

## 1. DVPL Container (`solbreaker/dvpl.py`)

Almost every asset under `Data/` is wrapped in a `.dvpl` file: `[payload][20-byte footer]`.

Footer layout (`struct.Struct("<IIII4s")`, little-endian):
- `raw_size` (`uint32`): uncompressed byte length (Solbreaker cap: `128 MiB`).
- `comp_size` (`uint32`): payload byte length (`len(data) - 20`).
- `crc32` (`uint32`): `zlib.crc32(payload)`.
- `compression` (`uint32`):
  - `0` — uncompressed raw payload (accepted natively by Blitz; used by `dvpl.encode()`).
  - `1` / `2` — LZ4 raw block (`lz4.block.decompress(payload, uncompressed_size=raw_size)`).
- `magic` (`4s`): `b"DVPL"`.

In Python:
```python
from solbreaker import dvpl
raw_bytes = dvpl.read(Path("Data/maps.yaml.dvpl"))
wrapped = dvpl.encode(raw_bytes)  # type=0 uncompressed DVPL
```

## 2. DAVA Scene Format `SFV2` (`.sc2`) & `KeyedArchive` (`solbreaker/dava_scene.py`)

### `KeyedArchive` (`KA`)
- Magic: `b"KA"` + `version` (`uint16`):
  - `1`: inline length-prefixed string keys.
  - `2`: root string table (`count` `uint32`, then `count` `uint16`-prefixed strings mapped to `uint32` IDs, followed by entry `count` `uint32`).
  - `258` (`0x0102`): nested archive reusing its parent's string table.
  - `0xff02` at EOF: compact empty-archive marker (`KA 02 FF`).
- VariantType IDs:
  - `0` = None, `1` = bool (`B`), `2` = int32 (`i`), `3` = float32 (`f`), `4/5/18/20` = string/filepath (table index in v2/258, length-prefixed in v1), `6` = byte array, `7` = uint32 (`I`), `8` = nested `KeyedArchive`, `9` = int64 (`q`), `10` = uint64 (`Q`), `11` = vec2 (`2f`), `12` = vec3 (`3f`), `13` = vec4/quat (`4f`), `14` = mat2 (`4f`), `15` = mat3 (`9f`), `16` = mat4 (`16f`), `17` = color (`4f`), `19` = aabbox3 (`6f`), `21` = float64 (`d`), `22..25` = `i8/u8/i16/u16`, `27` = array, `29` = transform (`10f`).

### `SFV2` Envelope
- Header: `b"SFV2"` (`4s`), `version` (`uint32`), `node_count` (`uint32`).
- Followed by scene metadata `KeyedArchive`, then a `uint32`-length-prefixed descriptor block:
  - Legacy versions `30`, `35`, `41`, `43` use 12-byte descriptors.
  - Modern versions `47`, `48`, `49` use 20-byte descriptors (`11.22` maps/hangar/some vehicles use `v49`, same layout as `v48`).
- Client scenes follow with a root `KA v2` archive containing `#hierarchy` and material/render objects.

## 3. DAVA Geometry Format `SCPG` v1 (`.scg`)

Every `.sc2` references geometry batches by 64-bit `rb.datasource` ID inside the sibling `.scg` file:
- Header: `b"SCPG"` (`4s`), `version = 1` (`uint32`), `mesh_count` (`uint32`), `id_count` (`uint32`).
- Stores vertex streams (`POSITION`, `NORMAL`, `TEXCOORD0`, `TANGENT`, `BINORMAL`, etc.) and 16-bit or 32-bit triangle index buffers.
- Coordinate system: **Right-handed, X = right, Y = forward, Z = up**, units in **meters** (tank sits on `Z = 0`, facing `+Y`).
  - **WoT PC / glTF / FBX (`Y-up`, `+Z` forward)**: convert `(x, y_up, z_fwd) -> (x, z_fwd, y_up)` and verify outward triangle winding (`_orient_tris`).
  - **Blender (already `Z-up` by default)**: do **NOT** swap Y/Z again! In Blender, simply orient the tank facing `+Y` (or rotate `180°` around Z if it faces `-Y`) and export with `+Y` forward, `+Z` up.
  - **Note on `<Tag>.xml.dvpl` positions**: BigWorld XML tags (`hullPosition`, `turretPositions/turret`, `gunPosition`) use **BigWorld `Y-up`** `(x_right, y_up, z_fwd)`, whereas `SC2`/`SCG` geometry uses **DAVA `Z-up`** `(x_right, y_fwd, z_up)`.

## 4. UI Icons: `.packed.webp.dvpl` (`solbreaker/wot_pc/icons.py`)

Blitz UI does not read bare WebP dimensions for tank icons; it reads sprite bounds from a custom **RIFF `extr` chunk** appended to the WebP container:
```text
1

<logical_w> <logical_h>
1
<x> <y> <crop_w> <crop_h> <dx> <dy> 0 frame0
```
- `BigTankIcons/<nation>-<Tag>.packed.webp.dvpl` (`160x100`) and `@2x` (`320x200`): lossless WebP (`VP8L`), orthographic camera at `yaw = 34°`, `pitch = 41°`.
- `SmallTankIcons/<nation>-<Tag>.packed.webp.dvpl` (`128x32`, logical `76x24`) and `@2x` (`256x64`, logical `152x48`): **MUST be lossy `VP8X + ALPH + VP8`** (`quality=97`), because Blitz ignores the packed sprite offset on bare lossless `VP8L` in the battle team list. Silhouette view is `yaw = -90°`, `pitch = 0°` with the glyph anchored at `(0, 0)` in the atlas.
- Use `solbreaker.wot_pc.icons.render_tank_icons()` directly instead of hand-rolling WebP headers.

## 5. Audio: Wwise `2019.2.12` (Bank Format 135)

- Blitz `11.21` / `11.22` Win32 uses **Wwise 2019.2.12**, SoundBank format version **135** (`Data/WwiseSound/*.bnk.dvpl`).
- Custom sounds should be encoded as Wwise `.wem` (Vorbis `fmt_sz=66` / `0xFFFF` or PCM) and injected via `manifest.json` `wwise_patches` (implemented in `solbreaker/wot_pc/wwise_patcher.py`), which clones a donor event inside an existing bank, embeds media into `DIDX`/`DATA`, and registers the new event in `Data/WwiseSound/SoundbanksInfo.json.dvpl`.

## 6. Protocol & Native Proxy (`11.22.0.1379_7407169`)

- **Network**: BigWorld/Mercury over UDP (login/base/cell) + HTTPS/XMPP for hangar/chat/shop.
- **`11.22` protocol changes vs `11.21`**:
  - `Avatar::readCellProperties` inserted a 1-byte `u8` at `+0xe8`, shifting subsequent Avatar property IDs and `create_avatar_cell` wire format (`<BIBBfBHB`).
  - Avatar cell method indices `12..16` were reordered; Vehicle method indices (`0..8`) stayed unchanged.
  - `BattleResultsClient.proto` and `Arena.proto` are unchanged; `AccountCommands.proto` appended two optional commands.
- **Client DLL (`d3d11.dll`, `solbreaker/native/client_dll/`)**:
  - Loaded as a DX11 proxy into `wotblitz.exe` (`solbreaker-dx11.log` logs every hook on startup).
  - Installs core patches (`20`), sandbox bridge (`39` calls, `31` slots, `12` jmps), recon bridge (`14` jmps), battle settings (`2` hooks), wheeled steering / rotor animation (`wheel_steer.c`), flight audio RTPC hook (`flight_audio`), and `GunRecoilSystem` hook (`double_recoil.c`).
  - Receives server-to-client custom telemetry frames prefixed with `TFS1<4-char-tag>` (e.g. `TFS1FLHT` flight HUD, `TFS1ROTR` rotor spool state, `TFS1RADR` SPAAG CRT radar contacts, `TFS1HDRO` hydropneumatic suspension, `TFS1SBOX` sandbox flags).
  - DX11 HUD localization reads the live client language directly from `DAVA::LocalizationSystem` (auto-switching RU/EN).
