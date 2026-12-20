# `.sbpack` Archive & `manifest.json` Specification

Implementation reference: `solbreaker/packs.py`, `solbreaker/archives.py`.

A `.sbpack` file is a standard ZIP archive (`ZIP_DEFLATED`) containing `manifest.json` at the root and payload files under `Data/...` (plus optional `.wem` audio files referenced by `wwise_patches`).

## Archive Security & Size Limits

Enforced strictly by `solbreaker/packs.py` and `solbreaker/archives.py` before extraction:

| Limit | Constant | Value |
|---|---|---|
| Max `.sbpack` archive size | `MAX_ARCHIVE` | `1 GiB` (`1 << 30`) |
| Max total unpacked bytes | `MAX_UNPACKED` | `2 GiB` (`2 << 30`) |
| Max single file size | `MAX_MEMBER` | `256 MiB` (`256 << 20`) |
| Max `manifest.json` size | `MAX_MANIFEST` | `4 MiB` (`4 << 20`) |
| Max ZIP entries | `MAX_ENTRIES` | `32,768` |

Path rules:
- All paths must be portable POSIX relative paths (`Data/...`), no `..`, no leading `/`, no Windows reserved names, no symlinks or reparse points.
- Every payload file under `files` must stay under `Data/` (at least two path components, e.g. `Data/3d/...`).
- Every file listed in `files` must match its declared lowercase 64-char hex SHA-256 digest.

## Install, Backup & Replay Semantics

- Solbreaker stores installed archives in `<lab>/private/packs/archives/<id>.sbpack`, registry state in `<lab>/private/packs/installed.json`, and one-time originals of any modified game file in `<lab>/private/packs/backups/`.
- Installing a pack over a linked client (`resource_policy == "links"`) automatically breaks symlinked parent directories (`_materialize_parents`) and writes atomically so the original Steam installation is never modified.
- Uninstalling any pack restores backed-up originals and cleanly replays all remaining installed packs in order.
- Replacing an existing pack with the same `id` validates and stages the new archive before removing the old version, rolling back on XML or archive errors.
- Remember to restart the local Solbreaker server after CLI pack installs (the GUI launcher stops the server automatically).

## `manifest.json` Schema (`schema: 1`)

```json
{
  "schema": 1,
  "id": "wt-ussr-t72av-turms-t",
  "name": "T-72AV (TURMS-T)",
  "version": "1.2.6",
  "scope": "shared",
  "description": "USSR • X • 125 mm. Attribution / license info.",
  "files": {
    "Data/3d/Tanks/USSR/USSR_T72AV_TURMS.sc2.dvpl": "<64-hex-sha256>",
    "Data/3d/Tanks/USSR/USSR_T72AV_TURMS.scg.dvpl": "<64-hex-sha256>"
  },
  "xml_patches": [
    {
      "target": "Data/XML/item_defs/vehicles/ussr/list.xml.dvpl",
      "op": "upsert_child",
      "parent": ".",
      "tag": "USSR_T72AV_TURMS",
      "xml": "<USSR_T72AV_TURMS><id>182</id>...</USSR_T72AV_TURMS>"
    }
  ],
  "tech_tree": [
    {
      "nation": "ussr",
      "tag": "USSR_T72AV_TURMS",
      "tier": 10,
      "row": 2
    }
  ],
  "strings": {
    "Data/Strings/ru.yaml.dvpl": {
      "#ussr_vehicles:USSR_T72AV_TURMS": "Т-72АВ (ТУРМС-Т)",
      "#ussr_vehicles:USSR_T72AV_TURMS_short": "Т-72АВ"
    },
    "Data/Strings/en.yaml.dvpl": {
      "#ussr_vehicles:USSR_T72AV_TURMS": "T-72AV (TURMS-T)",
      "#ussr_vehicles:USSR_T72AV_TURMS_short": "T-72AV"
    }
  },
  "wwise_patches": [
    {
      "bank": "weapons",
      "donor": "Play_gun_122mm",
      "event": "Play_gun_custom_125mm",
      "wems": ["audio/gun_shot_1.wem"],
      "volume_db": 0.0
    }
  ]
}
```

### Field Reference

- `schema` *(required, int)*: Must be `1`.
- `id` *(required, string)*: Matches `^[a-z0-9][a-z0-9._-]{0,63}$`. Used as filename `<id>.sbpack`.
- `name`, `version` *(required, non-empty strings)*.
- `scope` *(optional, default `"client"`)*: `"client"` or `"shared"`. Use `"shared"` whenever the pack adds or modifies vehicles, weapons, shells, or maps.
- `files` *(optional, object)*: Map of `"Data/..." -> "<sha256>"` for files copied directly from the ZIP into `<client>/Data/...`.
- `xml_patches` *(optional, array)*: Declarative XML insertions/updates applied to existing `.xml.dvpl` files:
  - `target`: path under `Data/` (e.g. `Data/XML/item_defs/vehicles/<nation>/list.xml.dvpl`).
  - `op`: currently only `"upsert_child"` (replaces existing child `<tag>` under `parent`, or appends if absent).
  - `parent`: ElementTree path inside the target XML (`"."` for root, `"ids"` or `"shared"` for component XMLs).
  - `tag`: XML element tag name to upsert.
  - `xml`: well-formed XML string whose root tag equals `tag`.
- `tech_tree` *(optional, array)*: Places a vehicle in the nation's TechTree YAML:
  - `nation`: `ussr`, `germany`, `usa`, `china`, `france`, `uk`, `japan`, `european`, `other`.
  - `tag`: vehicle XML tag (`[A-Za-z0-9_-]{1,128}`).
  - `tier`: integer `1..10`.
  - `row`: integer grid row.
- `strings` *(optional, object)*: Map of `"Data/Strings/<lang>.yaml.dvpl"` -> `{ "key": "localized string" }`. Always provide at least `ru.yaml.dvpl` and `en.yaml.dvpl`.
- `wwise_patches` *(optional, array)*: Clones an existing Wwise event inside an installed `.bnk.dvpl` (format 135) with custom `.wem` media via `solbreaker.wot_pc.wwise_patcher.clone_event_with_wems()` and registers it in `Data/WwiseSound/SoundbanksInfo.json.dvpl`:
  - `bank`: existing bank stem (`[A-Za-z0-9_-]{1,64}`) corresponding to `Data/WwiseSound/<bank>.bnk.dvpl` (e.g. `"engine"`, `"weapons"`, `"tracks"`).
  - `donor`: existing Wwise event name inside that bank to clone (e.g. `"Play_gun_122mm"`), **not** a file path.
  - `event`: new Wwise event name to create.
  - `wems`: non-empty list of archive paths to `.wem` files inside the `.sbpack` (passed via `extra_entries` in `packs.build_pack()`).
  - `volume_db`: optional float (default `0.0`).
  - `plugin_id`: optional integer codec/plugin ID.

### Building a `.sbpack` Programmatically (`solbreaker.packs.build_pack`)

```python
from pathlib import Path
from solbreaker import packs

packs.build_pack(
    Path("my-tank.sbpack"),
    pack_id="my-ussr-tank",
    name="My Custom Tank",
    version="1.0.0",
    scope="shared",
    description="USSR • X • 125 mm.",
    files={"Data/3d/Tanks/USSR/USSR_MyTank.sc2.dvpl": sc2_dvpl_bytes},
    xml_patches=xml_patches_list,
    tech_tree=[{"nation": "ussr", "tag": "USSR_MyTank", "tier": 10, "row": 2}],
    strings={"Data/Strings/ru.yaml.dvpl": {...}, "Data/Strings/en.yaml.dvpl": {...}},
    wwise_patches=None,      # optional list[dict]
    extra_entries=None,      # optional {"audio/shot.wem": wem_bytes} for wwise_patches
)
```

## Nation Mapping Table

Linux filesystems are case-sensitive. Always use these exact directory names and prefixes (verified against Blitz `11.22` `Data/3d/Tanks/` and `Data/Gfx/UI/`):

| `nation` (XML & `Parameters/`) | `nation_id` | `Data/3d/Tanks/<Dir>` | Icon filename prefix (`BigTankIcons` / `SmallTankIcons`) |
|---|---|---|---|
| `ussr` | `0` | `USSR` | `ussr-` |
| `germany` | `1` | `German` | `germany-` |
| `usa` | `2` | `USA` | `usa-` |
| `china` | `3` | `China` | `china-` |
| `france` | `4` | `France` | `france-` |
| `uk` | `5` | `GB` | `british-` |
| `japan` | `6` | `Japan` | `japan-` |
| `other` | `7` | `Other` | `other-` |
| `european` | `8` | `European` | `european-` |

## Safe Numeric ID Ranges

Every nation has its own numeric ID namespace for vehicles (`list.xml`), modules (`<ids>` in `chassis.xml`, `turrets.xml`, `guns.xml`, `engines.xml`), and shells (`<id>` in `shells.xml`).

Compact descriptor (`compactDescr`) encoding in BigWorld/Blitz:
- `cd = (item_id << 8) | (nation_id << 4) | type_id`
- `type_id`: `1` = vehicle, `2` = chassis, `3` = turret, `4` = gun, `5` = engine, `10` = shell.
- Nation IDs: `0` = `ussr`, `1` = `germany`, `2` = `usa`, `3` = `china`, `4` = `france`, `5` = `uk`, `6` = `japan`, `7` = `other`, `8` = `european`.

**Critical rule**: Never allocate IDs by taking `max_id + 1` from a previous Blitz patch. For example, Blitz `11.22` added stock USSR shells at `2172..2174`, colliding with earlier `11.21` mod packs and triggering `Duplicate shell catalog CD` at server startup.

Recommended mod ID ranges (per nation, well above stock `11.22` ceilings and safely within 16-bit signed/unsigned bounds):
- **Vehicle `list.xml` `<id>`**: `180..254` (check stock `list.xml` first — stock max is `~255`; vehicle `id` is 8-bit `0..255` in `typeCompDescr`!).
- **Modules (`chassis`, `turrets`, `guns`, `engines` `<ids>`)**: `4000..30000` (stock max is `~2100`).
- **Shells (`shells.xml` `<id>`)**: `5000..30000` (stock max in `11.22` is `~2360`).

Before finalizing a pack, always verify uniqueness against the target client's `Data/XML/item_defs/vehicles/<nation>/` XMLs.
