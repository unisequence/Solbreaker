# Special Mechanics Contract & Validation Checklist

Every trigger and limitation below is verified against `solbreaker/arena.py`, `solbreaker/vehicle_data.py`, `solbreaker/autocannon.py`, `solbreaker/mobility.py`, `solbreaker/packs.py`, `solbreaker/wot_pc/wwise_patcher.py`, and `solbreaker/native/client_dll/wheel_steer.c` (`v0.8.0-alpha.1`).

## 1. Special Mechanics Trigger Matrix

| Mechanic | How to enable in `.sbpack` | Pure `.sbpack`? | Current Limitation in `v0.8.0-alpha.1` |
|---|---|---|---|
| **Helicopter flight & HUD** (`TFS1FLHT`, `TFS1ROTR`) | `<flightSpec>helicopter</flightSpec>` in `<Tag>.xml.dvpl`. Coaxial rotor joints in chassis skeleton (`wheel_steer.c` `ws_coaxial`). | Mostly | Rotor spool-down Wwise RTPC binding (`ka50_engine_bank` in `packs.py:369`) is currently hardcoded to `bank == "engine"` and `event == KA50_PLAYER_ENGINE`. |
| **SPAAG Search/Track Radar** (`TFS1RADR`) | `<radarRange>400</radarRange>` (float meters) in `<Tag>.xml.dvpl`. | **Yes** | None — emits ~10 Hz `TFS1RADR` telemetry and renders the DX11 CRT radar scope for any vehicle with `radarRange > 0`. |
| **SAM Proximity-Fuse Airburst** | `explosionRadius > 0` on shell + target with `flight_kind`. | **No** | Currently **hardcoded** in `arena.py:3822` (`_airburst`) to `shell.tag == '_30mm_2A38M_ATGM'`. Custom shell tags will not trigger airburst without a server code update. |
| **Autocannon Continuous Fire & Heat** | Gun tag in `solbreaker/autocannon.py`. | **No** | Currently **hardcoded** via `HEAT_PER_ROUND` dict in `solbreaker/autocannon.py` (`_20mm_Oerlikon_KAD`, `_30mm_2A42`, `_30mm_2A38M`, and Czech autocannon tags). A new gun tag will fire as a normal gun unless it reuses a listed tag or extends `HEAT_PER_ROUND`. |
| **ATGM Guided Missiles** | `<isATGM>true</isATGM>`, `<maxSpeed>`, `<acceleration>`, `<turnSpeed>`, `<rotationalDeceleration>` on shot/shell XML + ATGM tracer `<effects>` (`ATGMHollowCharge` or `ATGMHighExplosive`). | **Yes** | Server rejects non-ATGM `<effects>` (like bare `highExplosive`) when `isATGM` is `true` (`vehicle_data.py:733`). |
| **Wheeled Mobility & Visual Steering** | Add `wheeled` to `<tags>` in `list.xml.dvpl` (add `wheeled_pivot` for UK-style neutral-steer turn-in-place). `wheel_steer.c` steers front/rear axles generically. | **Yes** | Requires wheeled chassis node structure in `SC2` (`solbreaker/wot_pc/wheeled.py`). |
| **Auto-Hydropneumatic Suspension** (`TFS1HDRO`) | `hydropneumaticPitch: [-11.0, 11.0]` (`[lo_deg, hi_deg]`, `lo_deg <= 0 <= hi_deg`) in `Parameters/<nation>/<Tag>.yaml.dvpl`. | **Yes** | None — works purely from `Parameters.yaml`. |
| **Movable Armor (Titan-style)** | `<extras><armorsStatesController>` in `<Tag>.xml.dvpl` **and** `mechanics: [{name: MovableArmor}]` in `Parameters/<nation>/<Tag>.yaml.dvpl`. | **Yes** | XML and `Parameters.yaml` must both declare it; fixed collision parts (tracks, gun, non-moving hull/turret) stay active in all states. |

---

## 2. Custom Wwise Audio (`wwise_patches`)

Implementation: `solbreaker/packs.py` (`_apply_wwise_patches`) -> `solbreaker/wot_pc/wwise_patcher.py`.

- **Finding valid `bank` and `donor` event names**: unpack `Data/WwiseSound/SoundbanksInfo.json.dvpl` with `solbreaker.dvpl.read()` (it lists every bank stem and every `IncludedEvents` name), or verify directly with:
  ```python
  from pathlib import Path
  from solbreaker.wot_pc.wwise_patcher import bank_has_event
  print(bank_has_event(Path("<client>/Data/WwiseSound/weapons.bnk.dvpl"), "Play_gun_122mm"))
  ```
- **WEM compatibility**: Blitz `11.22` uses **Wwise 2019.2.12 (BKHD v135)**. Use Wwise Vorbis (`fmt_sz = 66` / `0xFFFF`) or PCM `.wem` files; incompatible Wwise versions fail silently or crash playback.
- **Composing multiple banks / multiple mods**: `wwise_patches` groups entries by `bank`, clones each `donor` event subtree under `event`, appends media to `DIDX`/`DATA`, and updates `Data/WwiseSound/SoundbanksInfo.json.dvpl`. Because `packs.py` backs up original `.bnk.dvpl` files once and replays all installed packs in order, multiple packs can safely patch the same bank (e.g. `weapons` or `engine`) as long as their new `event` names are unique.

---

## 3. Pre-Release Validation Checklist

### Preparing `<LAB>` for Dry-Run Testing
You need a prepared Blitz `11.22` Solbreaker lab directory (`<LAB>`, containing `<LAB>/client/Data/...` and `<LAB>/private/`):
- **Easiest**: use the `lab-client` directory created by the Solbreaker desktop launcher (e.g. `<Solbreaker>/lab-client`), or
- **Headless CLI**: create an isolated disposable lab without touching your main installation:
  ```bash
  <SOLBREAKER>/.venv/bin/python <SOLBREAKER>/tools/setup.py \
    --game "/path/to/World of Tanks Blitz" \
    --state /tmp/sb-mod-test/data \
    --client /tmp/sb-mod-test/lab-client \
    --skip-build --skip-dependencies
  ```

### Step 1: Validate archive integrity & `manifest.json`
```bash
<SOLBREAKER>/.venv/bin/python -c '
from pathlib import Path
from solbreaker import packs
m = packs.inspect_pack(Path("/path/to/my-mod.sbpack"))
print("OK:", m["id"], m["version"], "scope=", m.get("scope"), "files=", len(m.get("files", {})))
'
```

### Step 2: Check for ID collisions & `11.22` shell fields
Verify against the target `11.22` client:
- Vehicle `<id>` in `list.xml.dvpl`: `0..255`, unique per nation.
- Module `<ids>` (`chassis`, `turrets`, `guns`, `engines`): `4000..30000`.
- Shell `<id>` in `shells.xml.dvpl`: `5000..30000` (must not collide with stock `11.22` IDs up to `~2360`).
- All five `11.22` ballistic tags (`defaultPortion`, `speed`, `gravity`, `maxDistance`, `piercingPower`) are present in `shells.xml.dvpl`.

### Step 3: Check texture compression & geometry budgets
```bash
<SOLBREAKER>/.venv/bin/python -c '
import zipfile, struct
from solbreaker import dvpl
with zipfile.ZipFile("/path/to/my-mod.sbpack") as z:
    for info in z.infolist():
        if info.filename.endswith(".scg.dvpl"):
            print(f"SCG {info.file_size/1048576:.2f} MiB  {info.filename}")
        if info.filename.endswith(".dds.dvpl"):
            raw = dvpl.decode(z.read(info.filename))
            h, w = struct.unpack_from("<II", raw, 12)
            mips = struct.unpack_from("<I", raw, 28)[0]
            fourcc = raw[84:88]
            print(f"DDS {w:4d}x{h:<4d} mips={mips:2d} fourcc={fourcc!r} {len(raw)/1048576:.2f} MiB  {info.filename}")
'
```
Fail conditions to fix before shipping:
- Any `_BC` texture not using `DX10` (sRGB) or larger than `2048x2048`.
- Any uncompressed (`fourcc=b'\x00\x00\x00\x00'`) texture larger than `128x128`.
- Any `_NM` / `_RM` / `_MISC` / `_MASK` missing mipmaps (`mips <= 1`).
- Visual `.scg.dvpl` > `8 MiB` or Collision `.scg.dvpl` > `250 KiB`.

### Step 4: Dry-run install & full server loader verification
```bash
<SOLBREAKER>/.venv/bin/python -c '
from pathlib import Path
from solbreaker import packs, catalog, vehicle_data, armor, dava_scene

lab = Path("/tmp/sb-mod-test/lab-client")
client = lab / "client"
packs.install_pack(lab, Path("/path/to/my-mod.sbpack"))

# 1. Full catalog (catches Duplicate shell catalog CD & broken XML)
catalog.load_catalog(client)
print("Catalog loaded OK")

# 2. Vehicle XML + ArmorModel + CollisionMeshes
veh = vehicle_data.load_vehicle(client, "ussr", "USSR_MyTank")
armor.load_battle_vehicle(client, "ussr", "USSR_MyTank")
print("Vehicle + Armor loaded OK:", veh.name)

# 3. Visual SC2 + SCG parse check
sc2 = client / "Data/3d/Tanks/USSR/USSR_MyTank.sc2.dvpl"
scg = client / "Data/3d/Tanks/USSR/USSR_MyTank.scg.dvpl"
dava_scene.scene(sc2)
meshes = dava_scene.geometry(scg)
print("Scene + Geometry OK, meshes:", len(meshes))
'
```

### Step 5: Live client smoke test (mandatory)
1. **Restart the local Solbreaker server** so it reloads the updated catalog from disk.
2. Select the vehicle in the **Hangar**: check proportions, PBR roughness/metallic (no chrome blowout), tracks, turret/gun pivots, and carousel icon (`BigTankIcons`).
3. Open the **Ammo tab (`Боекомплект`)**: verify no `InventoryAmmoController` crash, shell icons are visible, stats match, and saving a custom shell count succeeds.
4. Enter a **Proving Ground / 7×7 battle**: verify team-list silhouette (`SmallTankIcons`), turret traverse, gun elevation, firing all shell types, armor hits, and post-battle results screen.
5. Uninstall the `.sbpack` via `packs.uninstall_pack(lab, "<id>")` (or launcher UI) and confirm clean restoration.
