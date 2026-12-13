"""Blitz 11.21 vehicle XML, component catalog, and TechTree YAML writers."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

from ..connection import atomic_write


def _materialize_dir(path: Path) -> Path:
    """If path (or any parent under Data/) is a symlinked directory, turn it into a real dir of child symlinks."""
    parts = list(path.parts)
    # Walk from Data/ downward so we never touch the read-only original game depot.
    cur = Path(parts[0])
    for part in parts[1:]:
        cur = cur / part
        if cur.is_symlink() and cur.is_dir():
            target = cur.resolve()
            cur.unlink()
            cur.mkdir()
            for child in target.iterdir():
                (cur / child.name).symlink_to(child)
        elif not cur.exists():
            cur.mkdir(parents=True, exist_ok=True)
    return path


def register_shell(
    client_dir: Path,
    nation: str,
    shell_tag: str,
    shell_id: int,
    template_shell: str,
    *,
    damage_armor: int,
    caliber_mm: int | None = None,
    damage_devices: int | None = None,
) -> None:
    """Register or update a unique shell in <nation>/components/shells.xml.dvpl from a native template."""
    import copy
    from .. import dvpl

    comp_dir = _materialize_dir(Path(client_dir) / 'Data/XML/item_defs/vehicles' / nation / 'components')
    path = comp_dir / 'shells.xml.dvpl'
    root = ET.fromstring(dvpl.read(path))
    for other in root:
        if other.tag != shell_tag and int(other.findtext('id', '-1')) == shell_id:
            raise ValueError(f'Shell ID {shell_id} for {shell_tag} already belongs to {other.tag}')
    tmpl = root.find(template_shell)
    if tmpl is None:
        raise ValueError(f'Template shell {template_shell} not found in {nation}/components/shells.xml')
    old = root.find(shell_tag)
    if old is not None:
        root.remove(old)
    cloned = copy.deepcopy(tmpl)
    cloned.tag = shell_tag
    id_el = cloned.find('id')
    if id_el is None:
        id_el = ET.SubElement(cloned, 'id')
    id_el.text = str(shell_id)
    dmg = cloned.find('damage')
    if dmg is None:
        dmg = ET.SubElement(cloned, 'damage')
    arm = dmg.find('armor')
    if arm is None:
        arm = ET.SubElement(dmg, 'armor')
    arm.text = str(damage_armor)
    if damage_devices is not None:
        dev = dmg.find('devices')
        if dev is None:
            dev = ET.SubElement(dmg, 'devices')
        dev.text = str(damage_devices)
    if caliber_mm is not None:
        caliber = cloned.find('caliber')
        if caliber is None:
            caliber = ET.SubElement(cloned, 'caliber')
        caliber.text = str(caliber_mm)
    root.append(cloned)
    atomic_write(path, dvpl.encode(ET.tostring(root, encoding='utf-8')), replace_symlink=True)


def register_component(
    client_dir: Path,
    nation: str,
    kind: str,
    tag: str,
    comp_id: int,
    *,
    shared_template: str | None = None,
    shared_overrides: dict[str, str] | None = None,
    clip: tuple[int, int] | None = None,
    burst: tuple[int, int] | None = None,
    pump_reloads: tuple[float, ...] | None = None,
    custom_shots: list[tuple[str, int, int]] | None = None,
) -> None:
    """Register a unique component ID (and optional <shared> entry) in <nation>/components/<kind>.xml.dvpl."""
    import copy
    from .. import dvpl

    comp_dir = _materialize_dir(Path(client_dir) / 'Data/XML/item_defs/vehicles' / nation / 'components')
    path = comp_dir / f'{kind}.xml.dvpl'
    root = ET.fromstring(dvpl.read(path))

    ids_el = root.find('ids')
    if ids_el is None:
        ids_el = ET.SubElement(root, 'ids')
    for other in ids_el:
        if other.tag != tag and int(other.text) == comp_id:
            raise ValueError(f'{kind} ID {comp_id} for {tag} already belongs to {other.tag}')
    existing = ids_el.find(tag)
    if existing is None:
        existing = ET.SubElement(ids_el, tag)
    existing.text = str(comp_id)

    nxt = root.find('nextAvailableId')
    if nxt is not None:
        cur_next = int((nxt.text or '0').strip() or '0')
        if comp_id >= cur_next:
            nxt.text = str(comp_id + 1)

    if shared_template is not None:
        shared_el = root.find('shared')
        if shared_el is None:
            shared_el = ET.SubElement(root, 'shared')
        tmpl = shared_el.find(shared_template)
        if tmpl is None:
            raise ValueError(f'Template {shared_template} not found in {nation}/components/{kind}.xml')
        old_shared = shared_el.find(tag)
        if old_shared is not None:
            shared_el.remove(old_shared)
        cloned = copy.deepcopy(tmpl)
        cloned.tag = tag
        for k, v in (shared_overrides or {}).items():
            sub = cloned.find(k)
            if sub is None:
                sub = ET.SubElement(cloned, k)
            sub.text = str(v)
        # Magazine, burst and pump settings belong to the imported gun.
        for old_tag in ('clip', 'burst', 'pumpGunMode', 'pumpGunReloadTimes'):
            old_el = cloned.find(old_tag)
            if old_el is not None:
                cloned.remove(old_el)
        if pump_reloads:
            ET.SubElement(cloned, 'pumpGunMode').text = 'true'
            ET.SubElement(cloned, 'pumpGunReloadTimes').text = ' '.join(str(x) for x in pump_reloads)
        if clip is not None:
            cl_el = ET.SubElement(cloned, 'clip')
            ET.SubElement(cl_el, 'count').text = str(clip[0])
            ET.SubElement(cl_el, 'rate').text = str(clip[1])
        if burst is not None:
            b = ET.SubElement(cloned, 'burst')
            ET.SubElement(b, 'count').text = str(burst[0])
            ET.SubElement(b, 'rate').text = str(burst[1])
        if custom_shots:
            shots_el = cloned.find('shots')
            orig_shots = list(shots_el) if shots_el is not None else []
            if shots_el is not None:
                cloned.remove(shots_el)
            new_shots = ET.SubElement(cloned, 'shots')
            for idx, (sh_tag, pen100, pen500) in enumerate(custom_shots):
                base_sh = copy.deepcopy(orig_shots[min(idx, len(orig_shots) - 1)]) if orig_shots else ET.Element(sh_tag)
                base_sh.tag = sh_tag
                pp = base_sh.find('piercingPower')
                if pp is None:
                    pp = ET.SubElement(base_sh, 'piercingPower')
                pp.text = f'{pen100} {pen500}'
                new_shots.append(base_sh)
        shared_el.append(cloned)

    atomic_write(path, dvpl.encode(ET.tostring(root, encoding='utf-8')), replace_symlink=True)


def register_tech_tree_entries(
    client_dir: Path,
    nation: str,
    positions: dict[str, tuple[int, int]],
    *,
    shift_if_occupied: bool = True,
) -> None:
    """Add or update vehicle grid positions [tier, row] in Data/Configs/TechTree/<nation>_tree.yaml.dvpl."""
    import re
    from .. import dvpl

    tt_dir = _materialize_dir(Path(client_dir) / 'Data/Configs/TechTree')
    path = tt_dir / f'{nation}_tree.yaml.dvpl'
    text = dvpl.read(path).decode('utf-8')
    lines = text.splitlines()

    # Strip any previously written block for the managed tags so repeated runs stay idempotent
    managed = set(positions.keys())
    cleaned: list[str] = []
    skip_next = False
    for line in lines:
        stripped = line.strip()
        if skip_next and stripped.startswith('position:'):
            skip_next = False
            continue
        skip_next = False
        if stripped.endswith(':') and stripped[:-1] in managed and line.startswith('    '):
            skip_next = True
            continue
        cleaned.append(line)

    if shift_if_occupied and positions:
        target_cells = set(positions.values())
        min_target_row = min(r for _, r in positions.values())
        pos_re = re.compile(r'^(\s*position:\s*\[\s*)(\d+)(\s*,\s*)(\d+)(\s*\]\s*)$')
        occupied = any(
            (m := pos_re.match(line)) is not None
            and (int(m.group(2)), int(m.group(4))) in target_cells
            for line in cleaned
        )
        if occupied:
            shifted: list[str] = []
            for line in cleaned:
                m = pos_re.match(line)
                if m and int(m.group(4)) >= min_target_row:
                    shifted.append(f'{m.group(1)}{m.group(2)}{m.group(3)}{int(m.group(4)) + 1}{m.group(5)}')
                else:
                    shifted.append(line)
            cleaned = shifted

    for tag, (tier, row) in positions.items():
        cleaned.append(f'    {tag}:')
        cleaned.append(f'        position: [{tier}, {row}]')

    out_text = '\n'.join(cleaned) + '\n'
    atomic_write(path, dvpl.encode(out_text.encode('utf-8')), replace_symlink=True)


def _sub(parent: ET.Element, tag: str, text: str | None = None) -> ET.Element:
    el = ET.SubElement(parent, tag)
    if text is not None:
        el.text = str(text)
    return el


def _add_models(parent: ET.Element, model_path: str) -> None:
    m = _sub(parent, 'models')
    _sub(m, 'undamaged', model_path)
    _sub(m, 'destroyed', model_path)
    _sub(m, 'exploded', model_path)


def _add_armor_block(
    parent: ET.Element,
    mm: int,
    *,
    include_gun: int | None = None,
    pc_part: ET.Element | None = None,
) -> str:
    """Write <armor> block from WoT PC part XML when available, else uniform fallback.

    Returns the matching ``primaryArmor`` string (three space-separated armor_N tags).
    """
    a = _sub(parent, 'armor')
    pc_armor = pc_part.find('armor') if pc_part is not None else None
    written: set[str] = set()
    if pc_armor is not None and len(pc_armor):
        for child in pc_armor:
            if not child.tag.startswith('armor_'):
                continue
            txt = (child.text or '').strip()
            if not txt:
                continue
            try:
                val = float(txt)
            except ValueError:
                continue
            # Format clean int when exact, else 1-decimal float (e.g. Saladin 31.8 / 12.7)
            val_str = str(int(val)) if val == int(val) else f'{val:.1f}'
            el = _sub(a, child.tag, val_str)
            vdf = child.find('vehicleDamageFactor')
            if vdf is not None and (vdf.text or '').strip():
                _sub(el, 'vehicleDamageFactor', (vdf.text or '').strip())
            written.add(child.tag)
        if 'armor_1' not in written:
            _sub(a, 'armor_1', str(mm))
        if include_gun is not None:
            _sub(a, 'gun', str(include_gun))
        pa = (pc_part.findtext('primaryArmor') or '').strip()
        if pa and all(tok in written or tok == 'armor_1' for tok in pa.split()):
            return pa
        return 'armor_1 armor_3 armor_4'

    for idx in (1, 2, 3, 4, 5, 6, 7, 8, 9, 16):
        _sub(a, f'armor_{idx}', str(mm))
    if include_gun is not None:
        _sub(a, 'gun', str(include_gun))
    return 'armor_1 armor_3 armor_4'


def _build_shared_shots(client_dir: Path, nation: str, gun_tag: str) -> ET.Element:
    """Build per-vehicle <shots> matching the exact shell tags in <nation>/components/guns.xml <shared>."""
    from .. import dvpl

    guns_root = ET.fromstring(dvpl.read(Path(client_dir) / f'Data/XML/item_defs/vehicles/{nation}/components/guns.xml.dvpl'))
    shared_shots = guns_root.find(f'shared/{gun_tag}/shots')
    shots_el = ET.Element('shots')
    if shared_shots is None:
        return shots_el
    for idx, sh in enumerate(shared_shots):
        s_el = _sub(shots_el, sh.tag)
        shell_el = _sub(s_el, 'shell', 'shared')
        price_el = _sub(shell_el, 'price', '6' if idx == 1 else '0')
        if idx == 1:
            _sub(price_el, 'gold')
    return shots_el


def build_vehicle_xml(
    client_dir: Path,
    *,
    nation: str,
    tag: str,
    base_path: str,
    pc_xml: ET.Element | None,
    speed_fwd: int,
    speed_bwd: int,
    hull_weight: str | int | float,
    hull_hp: int,
    armor_mm: int,
    turret_world: tuple[float, float, float],
    chassis_list: list[dict],
    turret_list: list[dict],
    engine_list: list[dict],
    opt_device_preset: str = 'defaultPreset',
    premium: bool = False,
    turretless: bool = False,
    effects_class: str = 'medium',
    fuel_tank: str = 'Large',
    radio: str = 'SCR_528',
    emblem_default: str = 'french_rose',
) -> ET.Element:
    """Build a complete, donor-free Blitz 11.21 <vehicle>.xml tree from scratch.

    Matches the verified Blitz 11.21 schema (all required root/hull/chassis/turret/gun/engine tags)
    and auto-matches each gun's <shots> against <nation>/components/guns.xml <shared>.
    """
    import copy

    root = ET.Element('root')

    # Crew (copy roles from pc_xml if present, else standard 3-man LT/MT crew)
    pc_crew = pc_xml.find('crew') if pc_xml is not None else None
    if pc_crew is not None and len(pc_crew):
        root.append(copy.deepcopy(pc_crew))
    else:
        crew = _sub(root, 'crew')
        _sub(crew, 'commander', 'radioman\n\t\tloader')
        _sub(crew, 'gunner', 'loader')
        _sub(crew, 'driver')

    spd = _sub(root, 'speedLimits')
    _sub(spd, 'forward', str(speed_fwd))
    _sub(spd, 'backward', str(speed_bwd))

    # Invisibility (copy from pc_xml, stripping WoT PC-only camouflageBonus)
    inv = _sub(root, 'invisibility')
    pc_inv = pc_xml.find('invisibility') if pc_xml is not None else None
    _sub(inv, 'moving', (pc_inv.findtext('moving') if pc_inv is not None else None) or '0.31')
    _sub(inv, 'still', (pc_inv.findtext('still') if pc_inv is not None else None) or '0.31')
    _sub(inv, 'firePenalty', (pc_inv.findtext('firePenalty') if pc_inv is not None else None) or '0.5')

    _sub(root, 'repairCost', '0')
    _sub(root, 'crewXpFactor', '1.5' if premium else '1.0')
    _sub(root, 'consumableSlots', '3')
    _sub(root, 'provisionSlots', '3')
    has_clip = any(
        g.get('clip') is not None and g['clip'][0] > 1
        for t in turret_list
        for g in t.get('guns', ())
    )
    resolved_preset = 'drumGunVehiclePreset' if has_clip else opt_device_preset
    _sub(root, 'optDevicePreset', resolved_preset)
    _sub(root, 'enrichmentBoost', '0.0' if premium else '1.8000')
    _sub(root, 'turretBlowEnabled', 'false' if turretless else 'true')

    eff = _sub(root, 'effects')
    _sub(eff, 'destruction', f'{effects_class}Destruction')
    _sub(eff, 'explosion', f'{effects_class}Explosion')
    _sub(eff, 'flaming', f'{effects_class}Flaming')
    _sub(eff, 'collision')

    camo = _sub(root, 'camouflage')
    _sub(camo, 'priceFactor', '2.0')
    _sub(camo, 'tiling', '1 1 0 0')
    _sub(camo, 'exclusionMask', f'{base_path}/{tag}_CM.dds')

    emb = _sub(root, 'emblems')
    _sub(emb, 'default', emblem_default)
    _sub(emb, 'lodDist', 'MEDIUM')
    _sub(emb, 'alpha', '0.86')

    horns = _sub(root, 'horns')
    _sub(horns, 'priceFactor', '1')
    _sub(horns, 'distanceFactor', '1')
    _sub(horns, 'volumeFactor', '1')

    # --- Hull ---
    hull = _sub(root, 'hull')
    _add_models(hull, f'{base_path}/normal/lod0/Hull.model')
    sw = _sub(hull, 'swinging')
    _sub(sw, 'lodDist', 'FAR')
    _sub(sw, 'pitchParams', '0.26 36.00 0.42 1.00 0.05 0.32')
    _sub(sw, 'rollParams', '1.00 0.26 36.00 0.42 1.00 0.05 0.32')
    _sub(sw, 'sensitivityToImpulse', '0.5')
    exh = _sub(hull, 'exhaust')
    _sub(exh, 'pixie', 'particles/Tank/engine_exit_gass.xml')
    _sub(exh, 'nodes')
    _sub(exh, 'rates', '5.0 10.0 25.0')
    tpos = _sub(hull, 'turretPositions')
    _sub(tpos, 'turret', f'{turret_world[0]:.6f} {turret_world[1]:.6f} {turret_world[2]:.6f}')
    if turretless:
        ft = _sub(hull, 'fakeTurrets')
        _sub(ft, 'lobby', '0')
        _sub(ft, 'battle', '0')
    ht = _sub(hull, 'hitTester')
    _sub(ht, 'collisionModel', f'{base_path}/collision/Hull.model')
    pc_hull = pc_xml.find('hull') if pc_xml is not None else None
    hull_pa = _add_armor_block(hull, armor_mm, pc_part=pc_hull)
    _sub(hull, 'primaryArmor', hull_pa)
    _sub(hull, 'weight', str(hull_weight))
    _sub(hull, 'maxHealth', str(hull_hp))
    ab = _sub(hull, 'ammoBayHealth')
    _sub(ab, 'maxHealth', '240')
    _sub(ab, 'maxRegenHealth', '160')
    _sub(ab, 'repairCost', '0')
    _sub(hull, 'emblemSlots')

    # --- Chassis ---
    chassis_parent = _sub(root, 'chassis')
    for ch in chassis_list:
        ce = _sub(chassis_parent, ch['tag'])
        _sub(ce, 'userString', ch['user_name'])
        _sub(ce, 'description', ch.get('description', ch['user_name']))
        _sub(ce, 'tags')
        _sub(ce, 'level', str(ch['level']))
        _sub(ce, 'price', str(ch.get('price', 0)))
        if ch.get('unlock'):
            u_tag, u_cost = ch['unlock']
            u = _sub(ce, 'unlocks')
            uc = _sub(u, 'chassis', u_tag)
            _sub(uc, 'cost', str(u_cost))
        _add_models(ce, f'{base_path}/normal/lod0/Chassis.model')
        tr = _sub(ce, 'traces')
        _sub(tr, 'lodDist', 'FAR')
        _sub(tr, 'bufferPrefs', 'mediumTank')
        _sub(tr, 'textureSet', 'ussr_02')
        _sub(tr, 'size', '0.48 0.7')
        tk = _sub(ce, 'tracks')
        _sub(tk, 'lodDist', 'MEDIUM')
        _sub(tk, 'leftMaterial', 'track_mat_L_skinned')
        _sub(tk, 'rightMaterial', 'track_mat_R_skinned')
        wh = _sub(ce, 'wheels')
        _sub(wh, 'lodDist', 'MEDIUM')
        for is_left, pref in (('false', 'R'), ('true', 'L')):
            w0 = _sub(wh, 'wheel')
            _sub(w0, 'isLeft', is_left)
            _sub(w0, 'name', f'WD_{pref}0')
            _sub(w0, 'radius', '0.45')
            w1 = _sub(wh, 'wheel')
            _sub(w1, 'isLeft', is_left)
            _sub(w1, 'name', f'WD_{pref}1')
            _sub(w1, 'radius', '0.45')
        _sub(ce, 'drivingWheels', 'WD_L0 WD_L1')
        cef = _sub(ce, 'effects')
        _sub(cef, 'lodDist', 'MEDIUM')
        _sub(cef, 'dust', 'mediumTankDust')
        _sub(cef, 'mud', 'mediumTankMud')
        _sub(ce, 'sound', '/vehicles/tanks/treads/treads_2')
        _sub(ce, 'hullPosition', '0.000000 0.000000 0.000000')
        cht = _sub(ce, 'hitTester')
        _sub(cht, 'collisionModel', f'{base_path}/collision/Chassis.model')
        ca = _sub(ce, 'armor')
        _sub(ca, 'leftTrack', str(ch.get('track_armor', 15)))
        _sub(ca, 'rightTrack', str(ch.get('track_armor', 15)))
        _sub(ce, 'topRightCarryingPoint', ch.get('carrying_point', '1.26626 1.72671'))
        _sub(ce, 'maxClimbAngle', '25')
        _sub(ce, 'navmeshGirth', '6.0')
        _sub(ce, 'weight', str(ch['weight']))
        _sub(ce, 'maxLoad', str(ch.get('max_load', 20000)))
        _sub(ce, 'terrainResistance', ch.get('terrain_resistance', '0.9 1 1.1'))
        _sub(ce, 'brakeForce', str(ch.get('brake_force', 35500)))
        _sub(ce, 'rotationIsAroundCenter', 'true')
        _sub(ce, 'rotationSpeed', str(ch.get('rotation_speed', 55)))
        sdf = _sub(ce, 'shotDispersionFactors')
        _sub(sdf, 'vehicleMovement', str(ch.get('disp_move', 0.1)))
        _sub(sdf, 'vehicleRotation', str(ch.get('disp_rot', 0.1)))
        _sub(ce, 'bulkHealthFactor', '3.0')
        _sub(ce, 'maxHealth', str(ch.get('max_health', 250)))
        _sub(ce, 'maxRegenHealth', str(ch.get('regen_health', 190)))
        _sub(ce, 'hysteresisHealth', '60')
        _sub(ce, 'repairCost', '0')
        _sub(ce, 'healthRegenPerSec', '13.125')

    # --- Turrets & Guns ---
    turrets_parent = _sub(root, 'turrets0')
    pc_turrets = list(pc_xml.find('turrets0') or ()) if pc_xml is not None else []
    single_turret = len(turret_list) == 1
    for t_idx, tu in enumerate(turret_list):
        te = _sub(turrets_parent, tu['tag'])
        _sub(te, 'userString', tu['user_name'])
        _sub(te, 'shortUserString', tu['user_name'])
        _sub(te, 'description', tu.get('description', tu['user_name']))
        _sub(te, 'tags')
        _sub(te, 'level', str(tu['level']))
        _sub(te, 'price', str(tu.get('price', 0)))
        if single_turret or turretless:
            _sub(te, 'notInShop', 'true')
        if tu.get('unlock'):
            ul = tu['unlock']
            u_kind, u_tag, u_cost = ul if len(ul) == 3 else ('turret', ul[0], ul[1])
            u = _sub(te, 'unlocks')
            ut = _sub(u, u_kind, u_tag)
            _sub(ut, 'cost', str(u_cost))
        t_model = tu.get('model', 'Turret_01.model')
        _add_models(te, f'{base_path}/normal/lod0/{t_model}')
        tht = _sub(te, 'hitTester')
        _sub(tht, 'collisionModel', f'{base_path}/collision/{t_model}')
        gp = tu['gun_pos']
        _sub(te, 'gunPosition', f'{gp[0]:.6f} {gp[1]:.6f} {gp[2]:.6f}')
        pc_tu = pc_turrets[min(t_idx, len(pc_turrets) - 1)] if pc_turrets else None
        if single_turret and pc_turrets:
            pc_tu = pc_turrets[-1]
        tur_pa = _add_armor_block(te, tu.get('armor_mm', armor_mm), pc_part=pc_tu)
        _sub(te, 'primaryArmor', tur_pa)
        _sub(te, 'weight', str(tu['weight']))
        _sub(te, 'maxHealth', str(tu['max_health']))
        _sub(te, 'rotationSpeed', str(tu.get('rotation_speed', 66)))
        trh = _sub(te, 'turretRotatorHealth')
        _sub(trh, 'maxHealth', '160')
        _sub(trh, 'maxRegenHealth', '80')
        _sub(trh, 'repairCost', '0')
        _sub(te, 'circularVisionRadius', str(tu.get('vision_m', 250)))
        sdh = _sub(te, 'surveyingDeviceHealth')
        _sub(sdh, 'maxHealth', '120')
        _sub(sdh, 'maxRegenHealth', '60')
        _sub(sdh, 'repairCost', '0')
        _sub(te, 'yawLimits', tu.get('yaw_limits', '-180 180'))

        pc_guns = list(pc_tu.find('guns') or ()) if pc_tu is not None else []
        guns_parent = _sub(te, 'guns')
        for g_idx, gu in enumerate(tu['guns']):
            ge = _sub(guns_parent, gu['tag'], 'shared')
            _sub(ge, 'maxAmmo', str(gu.get('max_ammo', 36)))
            _sub(ge, 'pitchLimits', gu.get('pitch_limits', '-15 7'))
            if gu.get('unlock'):
                u_kind, u_tag, u_cost = gu['unlock']
                u = _sub(ge, 'unlocks')
                ue = _sub(u, u_kind, u_tag)
                _sub(ue, 'cost', str(u_cost))
            g_model = gu.get('model', 'Gun_05.model')
            _add_models(ge, f'{base_path}/normal/lod0/{g_model}')
            ght = _sub(ge, 'hitTester')
            _sub(ght, 'collisionModel', f'{base_path}/collision/{g_model}')
            pc_g = pc_guns[min(g_idx, len(pc_guns) - 1)] if pc_guns else None
            if len(tu['guns']) == 1 and pc_guns:
                pc_g = pc_guns[-1]
            mantlet_mm = gu.get('armor_mm', 35)
            if pc_g is not None:
                a1 = (pc_g.findtext('armor/armor_1') or '').strip()
                try:
                    if a1 and float(a1) > mantlet_mm:
                        mantlet_mm = int(round(float(a1)))
                except ValueError:
                    pass
            _add_armor_block(ge, mantlet_mm, pc_part=pc_g, include_gun=max(35, mantlet_mm))
            _sub(ge, 'shotDispersionRadius', str(gu['disp']))
            _sub(ge, 'reloadTime', str(gu['reload_s']))
            if gu.get('pump_reloads'):
                _sub(ge, 'pumpGunMode', 'true')
                _sub(ge, 'pumpGunReloadTimes', ' '.join(str(x) for x in gu['pump_reloads']))
            if gu.get('clip'):
                cl = _sub(ge, 'clip')
                _sub(cl, 'count', str(gu['clip'][0]))
                _sub(cl, 'rate', str(gu['clip'][1]))
            if gu.get('burst'):
                burst = _sub(ge, 'burst')
                _sub(burst, 'count', str(gu['burst'][0]))
                _sub(burst, 'rate', str(gu['burst'][1]))
            gsdf = _sub(ge, 'shotDispersionFactors')
            _sub(gsdf, 'turretRotation', '0.12')
            _sub(gsdf, 'afterShot', '3.5')
            _sub(gsdf, 'whileGunDamaged', '2.0')
            _sub(ge, 'invisibilityFactorAtShot', '0.198')
            _sub(ge, 'aimingTime', str(gu['aim_s']))
            _sub(ge, 'effects', gu.get('effects', 'wpn_shot_main'))
            ge.append(_build_shared_shots(client_dir, nation, gu['tag']))

        _sub(te, 'emblemSlots')
        _sub(te, 'showEmblemsOnGun', 'true')
        _sub(te, 'physicsShape', '1.000 0.000 1.000 0.000 1.000 0.000 0.500 0.100 0.500 0.500 0.500 0.500 0.600 0.100 0.500')

    # --- Engines, FuelTanks, Radios ---
    eng_parent = _sub(root, 'engines')
    for eng in engine_list:
        ee = _sub(eng_parent, eng['tag'], 'shared')
        if eng.get('unlock'):
            u_tag, u_cost = eng['unlock']
            u = _sub(ee, 'unlocks')
            ue = _sub(u, 'engine', u_tag)
            _sub(ue, 'cost', str(u_cost))

    ft_parent = _sub(root, 'fuelTanks')
    _sub(ft_parent, fuel_tank, 'shared')

    rad_parent = _sub(root, 'radios')
    _sub(rad_parent, radio, 'shared')

    ET.indent(root, space='\t')
    return root

