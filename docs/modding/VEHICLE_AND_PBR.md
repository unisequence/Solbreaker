# Custom Vehicle & Blitz PBR Texture Pipeline

Implementation references: `solbreaker/wot_pc/{sc2_patcher.py,textures.py,blitz_xml.py,icons.py,validator.py}`, `solbreaker/vehicle_data.py`, `solbreaker/armor.py`, `solbreaker/collision_scene.py`.

## 1. Required Files for a Standalone Vehicle (`scope: "shared"`)

For a vehicle with nation `<nation>` (e.g. `ussr`), exact case-sensitive directory `<NationDir>` (`USSR`, `German`, `USA`, `China`, `France`, `GB`, `Japan`, `Other`, `European` — see [Nation Mapping Table](SBPACK_SPEC.md#nation-mapping-table)), icon prefix `<iconNation>` (`british` for `uk`, otherwise `<nation>`), and tag `<Tag>`:

```text
Data/
├── 3d/Tanks/
│   ├── <Nation>/
│   │   ├── <Tag>.sc2.dvpl                         # Visual scene (SFV2 v47/v48/v49)
│   │   ├── <Tag>.scg.dvpl                         # Visual geometry (SCPG v1, 1–5 MiB target)
│   │   ├── CamouflageMasks/<Stem>_CM.dx11.pvr.dvpl
│   │   ├── images/<Stem>.dx11.dds.dvpl            # Non-PBR fallback albedo (1024x1024 DXT1)
│   │   ├── images/<Stem>_NM.dx11.dds.dvpl         # Optional non-PBR normal map
│   │   └── images_pbr/
│   │       ├── <Stem>_BC.dx11.dds.dvpl            # Base Color (2048x2048 DX10 BC1_UNORM_SRGB)
│   │       ├── <Stem>_NM.dx11.dds.dvpl            # Normal Map (2048x2048 DXT5, R=255!)
│   │       ├── <Stem>_RM.dx11.dds.dvpl            # Roughness/Metallic (2048x2048 DXT5)
│   │       ├── <Stem>_MISC.dx11.dds.dvpl          # AO/Detail/Emissive (512–1024 DXT5)
│   │       └── <Stem>_MASK.dx11.dds.dvpl          # Camo/Dirt/Detail mask (512–1024 DXT5)
│   ├── CollisionMeshes/
│   │   ├── <nation>-<Tag>.sc2.dvpl                # Armor/physics collision scene
│   │   └── <nation>-<Tag>.scg.dvpl                # Collision geometry (< 100 KiB target)
│   └── Parameters/<nation>/<Tag>.yaml.dvpl        # Visual/audio paths, textureTransform, mechanics
├── Gfx/UI/
│   ├── BigTankIcons/<iconNation>-<Tag>.packed.webp.dvpl
│   ├── BigTankIcons/<iconNation>-<Tag>@2x.packed.webp.dvpl
│   └── BattleScreenHUD/SmallTankIcons/
│       ├── <iconNation>-<Tag>.packed.webp.dvpl
│       └── <iconNation>-<Tag>@2x.packed.webp.dvpl
└── XML/item_defs/vehicles/<nation>/<Tag>.xml.dvpl
```

Plus `manifest.json` entries:
- `xml_patches` for:
  - `Data/XML/item_defs/vehicles/<nation>/list.xml.dvpl` (`parent: "."`)
  - `Data/XML/item_defs/vehicles/<nation>/components/chassis.xml.dvpl` (`parent: "ids"`)
  - `Data/XML/item_defs/vehicles/<nation>/components/turrets.xml.dvpl` (`parent: "ids"`)
  - `Data/XML/item_defs/vehicles/<nation>/components/engines.xml.dvpl` (`parent: "ids"` and `"shared"`)
  - `Data/XML/item_defs/vehicles/<nation>/components/guns.xml.dvpl` (`parent: "ids"` and `"shared"`)
  - `Data/XML/item_defs/vehicles/<nation>/components/shells.xml.dvpl` (`parent: "."`, one patch per shell)
- `tech_tree` entry (`nation`, `tag`, `tier`, `row`).
- `strings` entries for `Data/Strings/ru.yaml.dvpl` and `Data/Strings/en.yaml.dvpl`.

## 2. `SC2` / `SCG` Node Hierarchy & Coordinate System

- DAVA space: **X right, Y forward, Z up** (meters), tank standing on `Z = 0` ground plane, facing `+Y`.
- Standard visual scene child nodes under root:
  - `hull` — hull mesh, positioned at `hullPosition` from XML.
  - `turret_01` (or `turret`) — turret mesh, origin at turret ring pivot (`turretPositions/turret`).
  - `gun_01` (or `gun`) — child of turret, origin at gun trunnion pivot (`gunPosition`), barrel pointing along `+Y`.
  - `chassis_track_L`, `chassis_track_R` — intact left/right track belts.
  - `chassis_track_crash_L`, `chassis_track_crash_R` — broken/drooped track belts (`sc2_patcher.break_track_visuals()` can generate these automatically).
  - Road wheels / drive sprockets / idlers (named to match `Parameters/<nation>/<Tag>.yaml.dvpl`, or wheeled nodes `w_L_0`..`w_R_N` for wheeled vehicles).
- **LODs**: make sure LOD1/LOD2 keep all hull/turret sub-parts (do not accidentally drop parts at distance).
- **Zero-area triangles**: avoid degenerate pivot triangles in collision meshes (they break rigid-body inertia; see `collision_scene.py`). For icon rasterization, `icons.py` filters out zero-area triangles automatically.

## 3. Blitz PBR Textures (DDS & PVR)

### Format & Size Rules
- **NEVER ship uncompressed 32-bit RGBA8888 textures above `128x128`**. A `4096x4096` uncompressed DDS is **89 MiB** and can fail to allocate in 32-bit `wotblitz.exe`.
- Always include a **full mipmap chain** (`mips = floor(log2(max(w, h))) + 1`).
- Target resolutions:
  - `_BC`, `_NM`, `_RM`: `2048x2048` (tracks: `1024x1024`).
  - `_MISC`, `_MASK`, `_CM`: `512x512` or `1024x1024`.
  - Non-PBR fallback (`images/<Stem>.dx11.dds.dvpl`): `1024x1024` legacy `DXT1`.

### Exact Channel Mapping & Headers (`solbreaker/wot_pc/textures.py`)

| Texture | Format | Channels / Notes |
|---|---|---|
| `*_BC.dx11.dds` | **`DX10` `BC1_UNORM_SRGB`** (DXGI `72`) or `BC3_UNORM_SRGB` (`78`) | Albedo in sRGB. Use `_dxt1_to_bc1_srgb()` to re-wrap legacy `DXT1` into `DX10` sRGB. |
| `*_NM.dx11.dds` | Legacy **`DXT5`** (BC3) | **Blitz quirk**: shader computes `nx = R * A`, `ny = G`. **`R` MUST be `255`** (`0xF800` in RGB565 endpoints); WoT PC `_ANM` sets `R = 0`, which flattens/breaks normals unless patched with `_dxt5nm_force_red()`. |
| `*_RM.dx11.dds` | Legacy **`DXT5`** (BC3) | `R` = Roughness (higher = matte; `0` = mirror chrome!), `G` = Metallic (`0` = painted steel/rubber, `255` = bare metal). **Common mistake**: leaving `_RM` black/zero turns the tank into liquid chrome. Safe matte paint baseline: `R ≈ 160..210`, `G ≈ 15..50`. |
| `*_MISC.dx11.dds` | Legacy **`DXT5`** (BC3) | Ambient Occlusion & detail channels (`R` = AO, keep bright `200..255` if unbaked). |
| `*_MASK.dx11.dds` | Legacy **`DXT5`** (BC3) | Dirt / wear / paintable mask channels. |
| `*_CM.dx11.pvr` | **PVR v3 `L8`** (`0x03525650`) | Single-channel 8-bit grayscale camouflage mask with full mip chain (`_make_pvr_l8()`). White = camo applied, black = excluded (tracks, optics, rubber). |

## 4. Blitz `11.22` Vehicle & Shell XML Rules (`solbreaker/vehicle_data.py`)

### Breaking Change in `11.22` (Shells vs Guns)
In Blitz `11.22`, Wargaming moved five ballistic tags out of `guns.xml.dvpl` into `shells.xml.dvpl`:

```xml
<_125mm_T72AV_3BM42>
  <blitz><blitzIconFrame>2</blitzIconFrame></blitz>
  <id>5072</id>
  <userString>#ussr_vehicles:_125mm_T72AV_3BM42</userString>
  <icon>ap_cr</icon>
  <price>0</price>
  <kind>ARMOR_PIERCING_CR</kind>
  <caliber>125</caliber>
  <isTracer>true</isTracer>
  <effects>mediumAPCR</effects>
  <damage><armor>420</armor><devices>165</devices></damage>
  <normalizationAngle>2</normalizationAngle>
  <ricochetAngle>70</ricochetAngle>
  <!-- REQUIRED IN 11.22 (also keep in gun <shots> for 11.21 compatibility) -->
  <defaultPortion>0.64</defaultPortion>
  <speed>1480</speed>
  <gravity>9.81</gravity>
  <maxDistance>720</maxDistance>
  <piercingPower>265 250</piercingPower>
</_125mm_T72AV_3BM42>
```

If these five tags are missing from `shells.xml.dvpl`:
- Solbreaker server falls back via `overlay(source, shot)`,
- **but `wotblitz.exe` `11.22` crashes when opening the Ammo tab (`InventoryAmmoController`)!**

Valid shell `<icon>` names in `11.22`: `ap`, `ap_premium`, `ap_cr`, `ap_cr_premium`, `hc_premium`, `he`.
Valid ATGM `<effects>` name: `ATGMHollowCharge` or `ATGMHighExplosive` (never bare `highExplosive`, which the server rejects).

## 5. `CollisionMeshes` & `ArmorModel` (`solbreaker/armor.py`)

- Collision scene `Data/3d/Tanks/CollisionMeshes/<nation>-<Tag>.{sc2,scg}.dvpl` contains `hull`, `turret`, `gun` (and optional `chassis` / track prisms) with material names `armor_1`, `armor_2`, ... matching `<armor><armor_1>...</armor_1></armor>` in `<Tag>.xml.dvpl`.
- All collision polygons must have outward-facing normals (`_orient_tris`) and non-zero area.
- Movable-armor vehicles (e.g. Titans) declare `<extras><armorsStatesController>` in `<Tag>.xml.dvpl` and `mechanics: [{name: MovableArmor}]` in `Parameters/<nation>/<Tag>.yaml.dvpl` — fixed collision parts (tracks, gun, non-moving hull/turret) remain active across all armor states.

## 6. Python API Reference (`solbreaker.wot_pc.*`)

All signatures below are verified directly against `solbreaker/wot_pc/`.

### Patching a Visual Tank `SC2`/`SCG` From a Stock Donor (`solbreaker.wot_pc.sc2_patcher`)

```python
from pathlib import Path
import numpy as np
from solbreaker import dvpl
from solbreaker.wot_pc.sc2_patcher import (
    select_donor_sc2,
    _build_tank_sc2_from_template,
    _build_sc2_scg,
    break_track_visuals,
)

# 1. Pick a native Blitz PBR donor SC2/SCG matching your node layout
donor_sc2, donor_scg = select_donor_sc2(
    client_dir=Path("/path/to/client"),
    nation_dir="USSR",                      # exact case-sensitive folder under Data/3d/Tanks/
    turrets=("turret_01",),
    guns=("gun_01",),
    min_wheel_pairs=4,
    require_pbr=True,
    require_gun_mask=False,
)

# 2. Prepare node specs (all vertices/normals in DAVA Z-up meters: X right, Y forward, Z up)
# Each node dict accepts:
#   name: str                 # 'hull', 'turret_01', 'gun_01', 'chassis_track_L', ...
#   positions: np.ndarray     # (N, 3) float32
#   normals: np.ndarray       # (N, 3) float32
#   uvs: np.ndarray           # (N, 2) float32
#   indices: np.ndarray       # (M, 3) uint16
#   mat_name: str             # material name (e.g. 'my_hull_mat')
#   albedo_tex: str           # optional relative .tex path (e.g. 'images/MyTank.tex')
visual_sc2, visual_scg = _build_tank_sc2_from_template(
    donor_sc2,
    donor_scg,
    root_name="USSR_MyTank",
    nodes_spec=visual_nodes_spec,
    muzzle_dava=(0.0, 4.85, 1.85),          # optional gun muzzle point in DAVA Z-up
)

# Optional: synthesize drooped broken tracks (chassis_track_crash_L/R) from intact tracks
visual_sc2, visual_scg = break_track_visuals(visual_sc2, visual_scg)

# Wrap as DVPL (type=0 uncompressed, accepted natively by Blitz)
sc2_dvpl = dvpl.encode(visual_sc2)
scg_dvpl = dvpl.encode(visual_scg)
```

### Building `CollisionMeshes` (`_build_sc2_scg(..., collision_mode=True)`)

```python
# In collision_mode=True, each node spec may include:
#   tri_armor_ids: np.ndarray  # (M,) int/float armor group index per triangle (1 -> armor_1, 2 -> armor_2, ...)
# Vertices are deduplicated per (position, normal, armor_id) so armor highlight zone borders stay crisp.
col_sc2, col_scg = _build_sc2_scg(
    root_name="ussr-USSR_MyTank",
    nodes_spec=collision_nodes_spec,  # nodes named 'hull', 'turret', 'gun' (with mat_name='armor_1', ...)
    flat_root=False,
    collision_mode=True,
)
col_sc2_dvpl = dvpl.encode(col_sc2)
col_scg_dvpl = dvpl.encode(col_scg)
```

### Texture Encoding Helpers (`solbreaker.wot_pc.textures`)

```python
from solbreaker.wot_pc.textures import (
    _dxt1_to_bc1_srgb,   # (dds: bytes) -> bytes  | re-wrap legacy DXT1/DXT3/DXT5 as DX10 BC*_UNORM_SRGB
    _dxt5nm_force_red,   # (dds: bytes) -> bytes  | patch DXT5 normal map endpoints to R=255 (Blitz nx=R*A)
    _make_pvr_l8,        # (gray: np.ndarray) -> bytes | encode (H, W) uint8 as PVR v3 L8 with full mip chain
    _make_bgra_dds,      # (rgba: np.ndarray) -> bytes | uncompressed BGRA DDS with mip chain (small maps only!)
    _make_solid_dds,     # (r, g, b, a=255, size=16) -> bytes | tiny 16x16 flat PBR map
)
```

### Generating All 4 Tank Icon Sprites (`solbreaker.wot_pc.icons`)

```python
from solbreaker.wot_pc.icons import render_tank_icons

# parts: list of (pos_dava, nrm_dava, uvs, tris, albedo_rgba_uint8)
# Writes BigTankIcons/<stem>{,@2x}.packed.webp.dvpl and SmallTankIcons/<stem>{,@2x}.packed.webp.dvpl
# with valid RIFF 'extr' sprite metadata and VP8X+ALPH+VP8 for SmallTankIcons.
written = render_tank_icons(
    client_dir=Path("/path/to/client"),
    icon_stem="ussr-USSR_MyTank",   # use 'british-<Tag>' for uk!
    parts=render_parts,
    pad_big=None,
    pad_small=None,
)
```
