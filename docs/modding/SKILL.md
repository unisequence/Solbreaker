---
name: solbreaker-modding
description: Build, convert, validate, and debug Solbreaker .sbpack mods (custom vehicles, skins, audio, maps, hangars) for World of Tanks Blitz 11.22.0.1379_7407169.
---

# Solbreaker Modding Guide for AI Agents

Use this directory as the authoritative technical reference whenever creating, porting, or debugging a `.sbpack` mod for **Solbreaker** (target client: **World of Tanks Blitz `11.22.0.1379_7407169`**, 32-bit x86 Windows DAVA/BigWorld engine).

## Reading Order

1. [SBPACK_SPEC.md](SBPACK_SPEC.md) — `.sbpack` ZIP layout, `manifest.json` schema (`schema: 1`), `xml_patches`, `tech_tree`, `strings`, `wwise_patches`, archive security limits, nation directory mapping, and safe numeric ID ranges.
2. [EXAMPLES.md](EXAMPLES.md) — Copy-pasteable minimal working templates for `<Tag>.xml.dvpl`, `Parameters/<nation>/<Tag>.yaml.dvpl`, full `xml_patches` for Blitz `11.22`, and a stock-donor cloning checklist.
3. [ENGINE_AND_FORMATS.md](ENGINE_AND_FORMATS.md) — Binary internals of `DVPL`, `SFV2` (`.sc2`), `KeyedArchive`, `SCPG` v1 (`.scg`), coordinate systems (Blender vs glTF/WoT PC), `.packed.webp` (`extr` chunk), `Wwise` bank format 135, `11.22` protocol notes, and the `d3d11.dll` DX11 proxy (`TFS1*` telemetry).
4. [VEHICLE_AND_PBR.md](VEHICLE_AND_PBR.md) — End-to-end vehicle pipeline: exact Python API signatures (`sc2_patcher`, `textures`, `icons`, `packs`), `SC2`/`SCG` donor patching, `CollisionMeshes` & `ArmorModel`, `11.22` XML rules, and Blitz PBR DDS/PVR encoding.
5. [SPECIAL_MECHANICS_AND_VALIDATION.md](SPECIAL_MECHANICS_AND_VALIDATION.md) — Exact triggers and current code limitations for helicopters, SPAAG radar/SAMs, ATGMs, autocannons, wheeled steering, hydropneumatic suspension, movable armor, and Wwise audio, plus the mandatory pre-release validation commands.

## Non-Negotiable Rules

- **Never distribute Wargaming or Gaijin copyrighted files** in Git repositories. A `.sbpack` must only contain original, CC-licensed (with attribution in `description`), or user-converted mod assets.
- **Target `11.22` shell XML layout**: in Blitz `11.22`, `<defaultPortion>`, `<speed>`, `<gravity>`, `<maxDistance>`, and `<piercingPower>` MUST be present inside `shells.xml.dvpl` (not only inside `guns.xml.dvpl`). Omitting them from `shells.xml.dvpl` crashes `InventoryAmmoController` when the player opens the Ammo tab.
- **Never pick `max_id + 1` from stock XMLs**: WG adds new IDs every patch (e.g. `11.22` claimed USSR shell IDs `2172..2174`). Use high, collision-free IDs (see [SBPACK_SPEC.md](SBPACK_SPEC.md#safe-numeric-id-ranges)).
- **Compress all PBR textures properly**: never ship uncompressed 4K RGBA8888 DDS (a single 4096x4096 RGBA8888 texture is 89 MiB and breaks 32-bit `wotblitz.exe`). Use `DX10` `BC1_UNORM_SRGB` for `_BC` and `DXT5` for `_NM`/`_RM`/`_MISC`/`_MASK`, with full mip chains, max `2048x2048`.
- **Keep geometry budgets sane**: decimate third-party meshes so `<vehicle>.scg.dvpl` stays in the **1–5 MiB** range (stock Blitz tanks are 0.5–1.5 MiB) and `<nation>-<vehicle>.scg.dvpl` collision mesh stays under **100 KiB**.
- **Verify before shipping**: every `.sbpack` must pass `solbreaker.packs.inspect_pack`, a dry-run install into a prepared lab client, `solbreaker.catalog.load_catalog`, `solbreaker.vehicle_data.load_vehicle`, and `solbreaker.armor.load_battle_vehicle` before testing in-game.

## Standard Modding Workflow

1. **Choose scope**:
   - `client` — visual remodels, skins, hangars, UI, audio that do not alter server gameplay data.
   - `shared` — new vehicles, weapons, armor, or maps that modify `Data/XML/...` and must match between server and client.
2. **Convert 3D geometry** to DAVA coordinates (**X right, Y forward, Z up**, meters) and write `Data/3d/Tanks/<Nation>/<Tag>.{sc2,scg}.dvpl` plus `CollisionMeshes/<nation>-<Tag>.{sc2,scg}.dvpl`.
3. **Bake Blitz PBR textures** (`images_pbr/*_{BC,NM,RM,MISC,MASK}.dx11.dds.dvpl`), non-PBR fallbacks (`images/*.dx11.dds.dvpl`), and `CamouflageMasks/*_CM.dx11.pvr.dvpl`.
4. **Author XML & Parameters**: `<Tag>.xml.dvpl`, `Parameters/<nation>/<Tag>.yaml.dvpl`, and `manifest.json` `xml_patches` for `list.xml.dvpl`, `chassis.xml.dvpl`, `turrets.xml.dvpl`, `guns.xml.dvpl`, `engines.xml.dvpl`, and `shells.xml.dvpl`.
5. **Generate all 4 icon sprites** (`BigTankIcons` 1x/2x and `SmallTankIcons` 1x/2x `.packed.webp.dvpl` with RIFF `extr` metadata).
6. **Package into `.sbpack`**, compute exact lowercase SHA-256 digests in `manifest.json`, and run the validation checklist in [SPECIAL_MECHANICS_AND_VALIDATION.md](SPECIAL_MECHANICS_AND_VALIDATION.md).
