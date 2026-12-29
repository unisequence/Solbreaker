"""Post-export schema and integrity linter for imported WoT PC vehicles in Blitz 11.21.

Catches native Blitz crash hazards offline before launching the client:
- Missing or malformed Parameters YAML (shadowDecal.offset != 3, empty mechanics: [],
  missing collision bbox or hull averageThickness).
- Missing SC2/SCG visual/collision meshes or Big/SmallTankIcons WebP files.
- Vehicle XML <-> components/*.xml mismatches (gun <shots>, chassis/turret/engine/radio).
- Duplicate vehicle_id in <nation>/list.xml.dvpl.
- Missing "#vehicle:<tag>" slot in hand-coded TechTree/<nation>/<parent>.yaml.dvpl.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct
import xml.etree.ElementTree as ET

import yaml

from .. import dvpl
from ..dava_proving_scene import _TypedReader
from ..dava_scene import Archive


@dataclass(frozen=True)
class ValidationIssue:
    vehicle: str
    code: str
    message: str


def validate_installed_vehicle(client_dir: Path, nation: str, tag: str) -> list[ValidationIssue]:
    """Validate all generated files for one installed vehicle; returns [] if clean."""
    client_dir = Path(client_dir)
    issues: list[ValidationIssue] = []

    def err(code: str, msg: str) -> None:
        issues.append(ValidationIssue(f'{nation}/{tag}', code, msg))

    # 1. list.xml.dvpl presence + unique vehicle_id
    list_path = client_dir / f'Data/XML/item_defs/vehicles/{nation}/list.xml.dvpl'
    if not list_path.exists():
        err('LIST_MISSING', f'Missing {list_path}')
        return issues
    list_root = ET.fromstring(dvpl.read(list_path))
    seen_ids: dict[int, str] = {}
    found_in_list = False
    for el in list_root:
        vid_txt = (el.findtext('id') or '').strip()
        if vid_txt.isdigit():
            vid = int(vid_txt)
            if vid in seen_ids and (el.tag == tag or seen_ids[vid] == tag):
                err('DUP_VEHICLE_ID', f'vehicle_id={vid} collides between {seen_ids[vid]} and {el.tag}')
            seen_ids[vid] = el.tag
        if el.tag == tag:
            found_in_list = True
    if not found_in_list:
        err('NOT_IN_LIST', f'{tag} missing from {nation}/list.xml.dvpl')

    # 2. Parameters YAML schema checks
    params_path = client_dir / f'Data/3d/Tanks/Parameters/{nation}/{tag}.yaml.dvpl'
    if not params_path.exists():
        err('PARAMS_MISSING', f'Missing {params_path}')
    else:
        params = yaml.safe_load(dvpl.read(params_path))
        if not isinstance(params, dict):
            err('PARAMS_INVALID', 'Parameters YAML root is not a mapping')
        else:
            rp = params.get('resourcesPath') or {}
            sc2_rel = rp.get('blitzModelPath', '')
            col_rel = rp.get('collisionMesh', '')
            if not sc2_rel or not (client_dir / 'Data/3d' / f'{sc2_rel}.dvpl').exists():
                err('MODEL_SC2_MISSING', f'Missing visual SC2: Data/3d/{sc2_rel}.dvpl')
            elif not (client_dir / 'Data/3d' / f'{sc2_rel[:-4]}.scg.dvpl').exists():
                err('MODEL_SCG_MISSING', f'Missing visual SCG for {sc2_rel}')
            else:
                # Check DAVA SceneFileV2 uint64 #id namespace disjointness between #dataNodes and PolygonGroups
                sc_raw = dvpl.read(client_dir / 'Data/3d' / f'{sc2_rel}.dvpl')
                scg_raw = dvpl.read(client_dir / 'Data/3d' / f'{sc2_rel[:-4]}.scg.dvpl')
                desc_len = struct.unpack_from('<I', sc_raw, 20)[0]
                top = _TypedReader(sc_raw[24 + desc_len:]).load()
                mat_ids = {
                    struct.unpack('<Q', dn['#id'][1])[0]
                    for _, dn in top['#dataNodes'][1]
                    if '#id' in dn and dn['#id'][0] == 6 and len(dn['#id'][1]) == 8
                }
                pg_count = struct.unpack_from('<I', scg_raw, 8)[0]
                reader = Archive(scg_raw[16:])
                pg_ids = {struct.unpack('<Q', reader.load()['#id'])[0] for _ in range(pg_count)}
                overlap = sorted(mat_ids & pg_ids)
                if overlap:
                    err('SC2_SCG_ID_COLLISION', f'NMaterial and PolygonGroup #id collision: {overlap}')
            if not col_rel or not (client_dir / 'Data/3d/Tanks' / f'{col_rel}.dvpl').exists():
                err('COLL_SC2_MISSING', f'Missing collision SC2: Data/3d/Tanks/{col_rel}.dvpl')
            for icon_key in ('bigIconPath', 'smallIconPath'):
                ip = str(rp.get(icon_key, '')).replace('~res:/', '')
                if not ip or not (client_dir / 'Data' / f'{ip}.packed.webp.dvpl').exists():
                    err('ICON_MISSING', f'Missing {icon_key}: Data/{ip}.packed.webp.dvpl')

            sd = params.get('shadowDecal') or {}
            off = sd.get('offset')
            if not isinstance(off, list) or len(off) != 3:
                err('SHADOW_OFFSET_BAD', f'shadowDecal.offset must be 3 floats, got {off!r}')

            if 'mechanics' in params and params['mechanics'] == []:
                err('EMPTY_MECHANICS', 'mechanics: [] must be omitted when empty')

            coll = params.get('collision')
            if not isinstance(coll, dict) or 'chassis' not in coll or 'hull' not in coll:
                err('COLLISION_BBOX_MISSING', 'Parameters YAML missing collision.chassis/hull bbox')
            else:
                hull_c = coll.get('hull') or {}
                if not isinstance(hull_c.get('averageThickness'), dict) or not hull_c['averageThickness']:
                    err('AVG_THICKNESS_MISSING', 'Parameters YAML missing collision.hull.averageThickness')

    # 3. Vehicle XML <-> components/*.xml consistency
    veh_path = client_dir / f'Data/XML/item_defs/vehicles/{nation}/{tag}.xml.dvpl'
    if not veh_path.exists():
        err('VEH_XML_MISSING', f'Missing {veh_path}')
    else:
        vroot = ET.fromstring(dvpl.read(veh_path))
        comp_dir = client_dir / f'Data/XML/item_defs/vehicles/{nation}/components'
        guns_root = ET.fromstring(dvpl.read(comp_dir / 'guns.xml.dvpl'))
        eng_root = ET.fromstring(dvpl.read(comp_dir / 'engines.xml.dvpl'))
        ch_root = ET.fromstring(dvpl.read(comp_dir / 'chassis.xml.dvpl'))
        tur_root = ET.fromstring(dvpl.read(comp_dir / 'turrets.xml.dvpl'))
        rad_root = ET.fromstring(dvpl.read(comp_dir / 'radios.xml.dvpl'))

        def _children(parent, name):
            node = parent.find(name)
            return () if node is None else node

        for c_el in _children(vroot, 'chassis'):
            if ch_root.find(f'ids/{c_el.tag}') is None:
                err('MISSING_CHASSIS_ID', f'Chassis {c_el.tag} not in components/chassis.xml')
        for t_el in _children(vroot, 'turrets0'):
            if tur_root.find(f'ids/{t_el.tag}') is None:
                err('MISSING_TURRET_ID', f'Turret {t_el.tag} not in components/turrets.xml')
            for g_el in _children(t_el, 'guns'):
                sg = guns_root.find(f'shared/{g_el.tag}')
                if sg is None:
                    err('MISSING_SHARED_GUN', f'Gun {g_el.tag} missing from components/guns.xml/shared')
                else:
                    v_shots = [s.tag for s in _children(g_el, 'shots')]
                    s_shots = [s.tag for s in _children(sg, 'shots')]
                    if v_shots != s_shots:
                        err('GUN_SHOTS_MISMATCH', f'Gun {g_el.tag} shots {v_shots} != shared {s_shots}')
        for e_el in _children(vroot, 'engines'):
            if eng_root.find(f'ids/{e_el.tag}') is None:
                err('MISSING_ENGINE_ID', f'Engine {e_el.tag} not in components/engines.xml')
        for r_el in _children(vroot, 'radios'):
            if rad_root.find(f'ids/{r_el.tag}') is None:
                err('MISSING_RADIO_ID', f'Radio {r_el.tag} not in components/radios.xml')

    # 4. Hand-coded parent TechTree/<nation>/<parent>.yaml.dvpl unlock slot check
    tt_dir = client_dir / f'Data/Configs/TechTree/{nation}'
    if tt_dir.is_dir():
        for tt_yaml in tt_dir.glob('*.yaml.dvpl'):
            parent_tag = tt_yaml.name[:-len('.yaml.dvpl')]
            pxml = client_dir / f'Data/XML/item_defs/vehicles/{nation}/{parent_tag}.xml.dvpl'
            if not pxml.exists():
                continue
            proot = ET.fromstring(dvpl.read(pxml))
            unlocks_tag = any((v.text or '').strip() == tag for v in proot.findall('.//unlocks/vehicle'))
            if unlocks_tag:
                ptxt = dvpl.read(tt_yaml).decode('utf-8', errors='ignore')
                if f'#vehicle:{tag}' not in ptxt:
                    err('PARENT_TECHTREE_YAML_MISSING_SLOT',
                        f'{tt_yaml.name} lacks "#vehicle:{tag}" required by {parent_tag}.xml')

    return issues


def validate_branch(client_dir: Path, specs: dict) -> list[ValidationIssue]:
    """Validate every vehicle in a branch spec mapping."""
    all_issues: list[ValidationIssue] = []
    for tag, spec in specs.items():
        nation = getattr(spec, 'nation', 'france')
        all_issues.extend(validate_installed_vehicle(client_dir, nation, tag))
    return all_issues
