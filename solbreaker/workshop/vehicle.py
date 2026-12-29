"""Assemble a single native configuration, without replacing any donor definition."""
from __future__ import annotations

from copy import deepcopy
import math
import xml.etree.ElementTree as ET

import numpy as np
import yaml

from .. import dvpl, vehicle_data
from . import extractor as ex
from .geometry import BW, GL
from .icons import DIRECTORIES


def _set(parent, key, value):
    matches = parent.findall(key)
    element = matches[0] if matches else ET.SubElement(parent, key)
    # Native overlays take the last value when a donor repeats a scalar (e.g. yawLimits).
    for duplicate in matches[1:]:
        parent.remove(duplicate)
    element.text = str(value)
    return element


def _remove(node, *tags):
    for tag in tags:
        for el in node.findall(tag):
            node.remove(el)


def _vector(values):
    return ' '.join(f'{v:.7f}' for v in values)


def _replace(parent, key, node):
    group = parent.find(key)
    group[:] = [node]


def _strip_unlocks(node):
    for child in list(node.iter()):
        _remove(child, 'unlocks')


def _component(game, nation, kind, local):
    if (local.text or '').strip() != 'shared':
        return deepcopy(local)
    catalog = ex.xml(game, f'{nation}/components/{kind}')
    shared = catalog.find('shared/' + local.tag)
    if shared is None:
        raise ValueError(f'Unknown {kind} donor module')
    return (vehicle_data.resolve_gun if kind == 'guns' else vehicle_data.overlay)(shared, local)


def _models(node, tag, role):
    name = {'hull': 'Hull', 'chassis': 'Chassis', 'turret': 'Turret_01', 'gun': 'Gun_01'}[role]
    base = f'vehicles/workshop/{tag}'
    # Native readers select the variant by model stem, even though the geometry comes from SC2.
    for model in node.findall('models/*'):
        model.text = f'{base}/normal/lod0/{name}.model'
    _set(node.find('hitTester'), 'collisionModel', f'{base}/collision/{name}.model')


def _plate(vehicle, ident):
    triangles = []
    for frame, stream in ex.armor_surfaces(vehicle, 'hull'):
        mask = stream.armor_ids() == ident
        if mask.any():
            triangles.append(frame.apply(stream.pos)[stream.faces[mask]])
    return np.concatenate(triangles) if triangles else np.empty((0, 3, 3))


def _ensure_armor(game, part, element):
    """Reject unresolved plate IDs before writing a pack, including on alternate guns."""
    used = set()
    for _, stream in ex.armor_surfaces(part.vehicle, part.role):
        used.update(map(int, np.unique(stream.armor_ids())))
    used.discard(-1)
    for ident in sorted(used):
        path = f'armor/armor_{ident}'
        if element.find(path) is not None:
            continue
        # Some cosmetic BP variants omit an XML material. Inherit it only from
        # their own base model if every triangle for that ID matches to 1 micron.
        if part.role == 'hull' and part.key.endswith('_BP') and element.find('armor') is not None:
            base = part.key.removesuffix('_BP')
            if (game / ex.VEHICLES / (base + '.xml.dvpl')).is_file():
                material = ex.xml(game, base).find('hull/' + path)
                a, b = _plate(part.vehicle, ident), _plate(ex.choose(game, base, 'hull'), ident)
                if material is not None and a.shape == b.shape and np.allclose(a, b, atol=1e-6, rtol=0):
                    element.find('armor').append(deepcopy(material))
                    continue
        raise ValueError(f'Missing armor material {ident} on {part.role} of {part.key}. '
                         'Choose another donor or variant.')


def _effect_for(game, *, atgm=False, high_explosive=False):
    effects = vehicle_data._shot_effects(game)
    if atgm:
        for tag, tracer in effects:
            if tracer == 'atgm':
                return tag
    wanted = 'highExplosive' if high_explosive else 'armorPiercing'
    for tag, tracer in effects:
        if tracer in (None, 'shell') and wanted.lower() in tag.lower():
            return tag
    for tag, tracer in effects:
        if tracer in (None, 'shell'):
            return tag
    return 'mainArmorPiercing'


def _shots(registry, gun, donor, stats, shell_kinds=()):
    """Clone every round. Apply editable ballistics, shell kinds, ATGM and splash."""
    table = ex.xml(registry.game, f'{donor.nation}/components/shells')
    for index, shot in enumerate(gun.find('shots')):
        origin = table.find(shot.tag)
        if origin is None:
            raise ValueError('Missing shell definition')
        shell = (vehicle_data.overlay(origin, shot.find('shell')) if shot.find('shell') is not None
                 else deepcopy(origin))
        _remove(shot, 'shell')
        shell.tag = shot.tag = f'{registry.tag}_S{index}'
        _set(shell, 'id', registry.allocate('shells', shell.tag))
        if index < 3 and index < len(donor.weapon.shells):
            pfx = '' if index == 0 else f's{index}_'
            donor_shell = donor.weapon.shells[index]
            want_kind = shell_kinds[index] if index < len(shell_kinds) else ''
            is_atgm = want_kind == 'ATGM' or (not want_kind and donor_shell.missile is not None)
            if want_kind:
                actual_kind = 'HOLLOW_CHARGE' if want_kind == 'ATGM' else want_kind
                _set(shell, 'kind', actual_kind)
                if want_kind == 'ATGM':
                    _set(shell, 'isATGM', 'true')
                    speed_now = float(stats.get(pfx + 'shellSpeed', donor_shell.speed))
                    max_spd = max(280.0, speed_now)
                    _set(shell, 'maxSpeed', round(max_spd, 1))
                    _set(shell, 'acceleration', 140.0)
                    _set(shell, 'turnSpeed', 2.2)
                    _set(shell, 'rotationalDeceleration', 0.35)
                    _set(shell, 'effects', _effect_for(registry.game, atgm=True))
                else:
                    _remove(shell, 'isATGM', 'maxSpeed', 'acceleration', 'turnSpeed', 'rotationalDeceleration')
                    _remove(shot, 'isATGM', 'maxSpeed', 'acceleration', 'turnSpeed', 'rotationalDeceleration')
                    if donor_shell.missile is not None:
                        _set(shell, 'effects', _effect_for(registry.game, high_explosive=(actual_kind == 'HIGH_EXPLOSIVE')))
                if actual_kind in ('ARMOR_PIERCING', 'ARMOR_PIERCING_CR'):
                    if shell.find('normalizationAngle') is None:
                        _set(shell, 'normalizationAngle', 5 if actual_kind == 'ARMOR_PIERCING' else 2)
                    if shell.find('ricochetAngle') is None:
                        _set(shell, 'ricochetAngle', 70)
                elif actual_kind == 'HOLLOW_CHARGE':
                    if shell.find('piercingPowerLossFactorByDistance') is None:
                        _set(shell, 'piercingPowerLossFactorByDistance', 0.05)
                    if shell.find('ricochetAngle') is None:
                        _set(shell, 'ricochetAngle', 85)
                elif actual_kind == 'HIGH_EXPLOSIVE':
                    if shell.find('explosionRadius') is None or float(shell.findtext('explosionRadius') or 0) <= 0:
                        _set(shell, 'explosionRadius', 3.0)
            if pfx + 'explosionRadius' in stats:
                radius = float(stats[pfx + 'explosionRadius'])
                if radius > 0:
                    _set(shell, 'explosionRadius', radius)
                elif shell.findtext('kind') == 'HIGH_EXPLOSIVE':
                    _set(shell, 'explosionRadius', 0.5)
            if pfx + 'damage' in stats:
                _set(shell.find('damage'), 'armor', stats[pfx + 'damage'])
            if pfx + 'moduleDamage' in stats:
                _set(shell.find('damage'), 'devices', stats[pfx + 'moduleDamage'])
            if pfx + 'caliber' in stats:
                _set(shell, 'caliber', stats[pfx + 'caliber'])
            if pfx + 'penetration' in stats:
                a, b = donor_shell.penetration
                pen = stats[pfx + 'penetration']
                second = max(1, round(pen * b / a)) if a else pen
                _remove(shot, 'piercingPower')
                _set(shell, 'piercingPower', f'{pen} {second}')
            if pfx + 'shellSpeed' in stats:
                spd = stats[pfx + 'shellSpeed']
                if is_atgm:
                    cur_max = float(shell.findtext('maxSpeed') or (donor_shell.missile.max_speed if donor_shell.missile else 280.0))
                    if spd > cur_max:
                        _set(shell, 'maxSpeed', round(float(spd), 1))
                _remove(shot, 'speed')
                _set(shell, 'speed', spd)
        registry.add('shells', shell)


def _weapon(registry, part, doc, stats, mass_ratio=1.0, recipe=None):
    v = part.vehicle
    mount = _component(registry.game, v.nation, 'turrets', doc.find('turrets0/' + v.turret.name))
    local = mount.find('guns/' + v.gun.name)
    gun = _component(registry.game, v.nation, 'guns', local)
    _ensure_armor(registry.game, part, gun)
    gun.tag = registry.component('guns', 'Gun_' + registry.tag)
    _strip_unlocks(gun)
    _models(gun, registry.tag, 'gun')
    if mass_ratio != 1.0:
        _set(gun, 'weight', round(max(10.0, v.gun.mass * mass_ratio), 1))
    if recipe and recipe.get('soundGun'):
        sg_v = ex.choose(registry.game, recipe['soundGun'], 'gun')
        sg_doc = ex.xml(registry.game, recipe['soundGun'])
        sg_mount = _component(registry.game, sg_v.nation, 'turrets', sg_doc.find('turrets0/' + sg_v.turret.name))
        sg_gun = _component(registry.game, sg_v.nation, 'guns', sg_mount.find('guns/' + sg_v.gun.name))
        eff = sg_gun.findtext('effects')
        if eff:
            _set(gun, 'effects', eff.strip())
    for key, name in (('reload', 'reloadTime'), ('aim', 'aimingTime'), ('dispersion', 'shotDispersionRadius'),
                      ('ammo', 'maxAmmo')):
        if key in stats:
            _set(gun, name, stats[key])
    burst_count = int(stats.get('burstCount', v.weapon.burst_count))
    burst_interval = float(stats.get('burstInterval', v.weapon.burst_interval if v.weapon.burst_count > 1 else 0.2))
    want_auto = bool(stats.get('autoreloader', 1 if v.weapon.pump_reload_times else 0))
    if 'clipCount' in stats or 'clipInterval' in stats or 'burstCount' in stats or 'autoreloader' in stats:
        clip_count = int(stats.get('clipCount', v.weapon.clip))
        if burst_count > 1 and clip_count < burst_count:
            clip_count = burst_count
        clip_interval = float(stats.get('clipInterval', v.weapon.interval if v.weapon.clip > 1 else 2.0))
        if clip_count <= 1:
            _remove(gun, 'clip', 'pumpGunMode', 'pumpGunReloadTimes')
        else:
            clip_el = gun.find('clip')
            if clip_el is None:
                clip_el = ET.SubElement(gun, 'clip')
            _set(clip_el, 'count', clip_count)
            _set(clip_el, 'rate', round(60.0 / max(.1, clip_interval), 3))
            if want_auto and burst_count <= 1:
                base_r = float(stats.get('reload', v.weapon.reload))
                # Decreasing per-shell autoreloader times (classic Blitz pump curve).
                times = [round(max(0.5, base_r * (1.15 - 0.15 * i / max(1, clip_count - 1))), 3)
                         for i in range(clip_count)]
                _set(gun, 'pumpGunMode', 'true')
                _set(gun, 'pumpGunReloadTimes', _vector(times))
            else:
                _remove(gun, 'pumpGunMode', 'pumpGunReloadTimes')
    if 'burstCount' in stats or 'burstInterval' in stats:
        if burst_count <= 1:
            _remove(gun, 'burst')
        else:
            _remove(gun, 'burst', 'pumpGunMode', 'pumpGunReloadTimes')
            b_el = ET.SubElement(gun, 'burst')
            _set(b_el, 'count', burst_count)
            _set(b_el, 'rate', round(60.0 / max(.05, burst_interval), 3))
    if 'turretDispersion' in stats:
        factors = gun.find('shotDispersionFactors')
        if factors is None:
            factors = ET.SubElement(gun, 'shotDispersionFactors')
        _set(factors, 'turretRotation', stats['turretDispersion'])
    if 'reload' in stats and 'autoreloader' not in stats and gun.find('pumpGunReloadTimes') is not None:
        ratio = stats['reload'] / v.weapon.reload
        _set(gun, 'pumpGunReloadTimes', _vector(float(x) * ratio for x in gun.findtext('pumpGunReloadTimes').split()))
    if 'depression' in stats or 'elevation' in stats:
        low, high = map(math.degrees, v.aiming.pitch_limits)
        lo = -stats.get('elevation', -low)
        hi = stats.get('depression', high)
        if lo > hi:
            lo = hi
        _set(gun, 'pitchLimits', _vector((lo, hi)))
        _remove(gun, 'extraPitchLimits')
    _shots(registry, gun, v, stats, tuple((recipe or {}).get('shellKinds', ())))
    # The client resolves a shared gun before applying the vehicle's hit tester and local limits.
    installed = ET.Element(gun.tag)
    installed.text = 'shared'
    for field in ('models', 'hitTester', 'armor', 'primaryArmor', 'extraPitchLimits', 'emblemSlots'):
        for node in gun.findall(field):
            gun.remove(node)
            installed.append(node)
    local_shots = ET.SubElement(installed, 'shots')
    for shot in gun.find('shots'):
        ET.SubElement(local_shots, shot.tag)
    registry.add('guns', gun, 'shared')
    return installed


def _listing(registry, donor, recipe, fixed):
    name = registry.tag
    item = deepcopy(ex.xml(registry.game, donor.nation + '/list').find(donor.name))
    item.tag = name
    _set(item, 'id', registry.allocate('list', name))
    nation_list = ex.xml(registry.game, registry.nation + '/list')
    first_us = next((el.findtext('userString') for el in nation_list if el.findtext('userString')), None)
    namespace = first_us.split(':', 1)[0] if first_us else item.findtext('userString').split(':', 1)[0]
    key = f'{namespace}:{name}'
    _set(item, 'userString', key)
    _set(item, 'shortUserString', key + '_short')
    _set(item, 'description', key + '_descr')
    _remove(item, 'price', 'enrichmentPermanentCost', 'notInShop', 'isSecret', 'isHidden', 'unlockPrice')
    _set(item, 'price', 0)
    if 'tier' in recipe['stats']:
        _set(item, 'level', recipe['stats']['tier'])
    tags = item.findtext('tags').split()
    want_class = recipe.get('vehicleClass') or ('AT-SPG' if fixed else '')
    if want_class:
        tags = [want_class if t in ex.CLASSES else t for t in tags]
    _set(item, 'tags', ' '.join(t for t in tags if t not in ('secret', 'tutorial', 'event', 'disabled')))
    registry.add('list', item)
    return {f'Data/Strings/{lang}.yaml.dvpl': {
        key: recipe['title' + suffix], key + '_short': recipe['title' + suffix],
        key + '_descr': recipe['description' + suffix] or recipe['title' + suffix]}
        for lang, suffix in (('ru', ''), ('en', 'En'))}


def compile_xml(registry, parts, fixed, recipe):
    game, tag, stats = registry.game, registry.tag, recipe['stats']
    c, h, t, g = (parts[name] for name in ('chassis', 'hull', 'turret', 'gun'))
    docs = {p.key: ex.xml(game, p.key) for p in parts.values()}
    tank = deepcopy(docs[h.key])
    ex.loader_factor(tank)
    hull = tank.find('hull')
    ch = _component(game, c.vehicle.nation, 'chassis', docs[c.key].find('chassis/' + c.vehicle.chassis.name))
    turret = _component(game, t.vehicle.nation, 'turrets', docs[t.key].find('turrets0/' + t.vehicle.turret.name))
    engine = _component(game, h.vehicle.nation, 'engines', tank.find('engines')[0])
    if recipe.get('soundEngine'):
        se_v = ex.choose(game, recipe['soundEngine'], 'hull')
        se_doc = ex.xml(game, recipe['soundEngine'])
        se_eng = _component(game, se_v.nation, 'engines', se_doc.find('engines')[0])
        snd = se_eng.findtext('sound')
        if snd:
            _set(engine, 'sound', snd.strip())
    _ensure_armor(game, h, hull)
    if not fixed:
        _ensure_armor(game, t, turret)
    ch.tag = registry.component('chassis', 'Chassis_' + tag)
    turret.tag = registry.component('turrets', 'Turret_1_' + tag)
    engine.tag = registry.component('engines', 'Engine_' + tag)
    _strip_unlocks(engine)
    base_weight = (h.vehicle.hull.mass + c.vehicle.chassis.mass + t.vehicle.turret.mass + g.vehicle.gun.mass
                   + h.vehicle.engine.mass + h.vehicle.radio.mass + h.vehicle.fuel.mass)
    mass_ratio = (float(stats['mass']) * 1000.0 / base_weight) if ('mass' in stats and base_weight > 0) else 1.0
    if 'enginePower' in stats:
        _set(engine, 'power', stats['enginePower'])
    if mass_ratio != 1.0:
        _set(engine, 'weight', round(max(10.0, h.vehicle.engine.mass * mass_ratio), 1))
    registry.add('engines', engine, 'shared')
    engine_ref = ET.Element(engine.tag)
    engine_ref.text = 'shared'
    _replace(tank, 'engines', engine_ref)
    for section, prefix in (('radios', 'Radio_'), ('fuelTanks', 'Fuel_')):
        local = tank.find(section)[0]
        if registry.nation != h.vehicle.nation:
            comp = _component(registry.game, h.vehicle.nation, section, local)
            comp.tag = registry.component(section, prefix + tag)
            _strip_unlocks(comp)
            registry.add(section, comp, 'shared')
            ref = ET.Element(comp.tag)
            ref.text = 'shared'
            _replace(tank, section, ref)
        else:
            _replace(tank, section, local)
    _replace(tank, 'chassis', ch)
    _replace(tank, 'turrets0', turret)
    _replace(turret, 'guns', _weapon(registry, g, docs[g.key], stats, mass_ratio, recipe))
    _strip_unlocks(tank)
    for role, element in (('chassis', ch), ('hull', hull), ('turret', turret)):
        _models(element, tag, role)
    _set(ch, 'hullPosition', _vector(BW @ h.frame.position))
    _set(hull.find('turretPositions'), 'turret', _vector(BW @ (t.frame.position - h.frame.position)))
    _set(turret, 'gunPosition', _vector(BW @ (g.frame.position - t.frame.position)))
    if fixed:
        _set(tank, 'turretBlowEnabled', 'false')
        if max(map(abs, t.vehicle.aiming.yaw_limits)) >= math.pi:
            _set(turret, 'yawLimits', '-10 10')
    if 'yawLimit' in stats:
        lim = float(stats['yawLimit'])
        if lim >= 180 and not fixed:
            _remove(turret, 'yawLimits')
        else:
            _set(turret, 'yawLimits', f'{-lim:g} {lim:g}')
    if 'viewRange' in stats:
        _set(turret, 'circularVisionRadius', stats['viewRange'])
    if 'armorScale' in stats:
        mult = float(stats['armorScale'])
        for node in (hull, turret):
            armor_el = node.find('armor')
            if armor_el is not None:
                for plate in armor_el:
                    raw = (plate.text or '').strip()
                    if raw:
                        try:
                            val = float(raw)
                            if val > 0:
                                plate.text = f'{max(1.0, val * mult):.2f}'
                        except ValueError:
                            pass
            pa = node.find('primaryArmor')
            if pa is not None and (pa.text or '').strip():
                tokens = pa.text.split()
                scaled = []
                for tok in tokens:
                    try:
                        scaled.append(f'{max(1.0, float(tok) * mult):.0f}')
                    except ValueError:
                        scaled.append(tok)
                pa.text = ' '.join(scaled)
    if 'moveDispersion' in stats:
        factors = ch.find('shotDispersionFactors')
        if factors is None:
            factors = ET.SubElement(ch, 'shotDispersionFactors')
        _set(factors, 'vehicleMovement', stats['moveDispersion'])
        _set(factors, 'vehicleRotation', stats['moveDispersion'])
    if 'terrainScale' in stats and ch.find('terrainResistance') is not None:
        tr_vals = ch.findtext('terrainResistance', '').split()
        if tr_vals:
            mult = float(stats['terrainScale'])
            _set(ch, 'terrainResistance', ' '.join(f'{max(.1, float(x) * mult):.3f}' for x in tr_vals))
    if 'hp' in stats:
        hp = stats['hp']
        superstructure = max(1, min(hp - 1, round(hp * t.vehicle.turret.health / t.vehicle.health)))
        _set(hull, 'maxHealth', hp - superstructure)
        _set(turret, 'maxHealth', superstructure)
    for key, node, field in (('turretSpeed', turret, 'rotationSpeed'), ('hullSpeed', ch, 'rotationSpeed'),
                             ('maxSpeedFwd', tank.find('speedLimits'), 'forward'),
                             ('maxSpeedRev', tank.find('speedLimits'), 'backward')):
        if key in stats:
            _set(node, field, stats[key])
    scale = recipe['chassis']['scale']
    _set(ch, 'topRightCarryingPoint', _vector(np.array(c.vehicle.drive.support) * scale))
    for node in ch.findall('wheels/*/radius'):
        node.text = str(float(node.text) * scale)
    weight = base_weight
    if mass_ratio != 1.0:
        for node, base_mass in ((hull, h.vehicle.hull.mass), (ch, c.vehicle.chassis.mass),
                                (turret, t.vehicle.turret.mass)):
            _set(node, 'weight', round(max(10.0, base_mass * mass_ratio), 1))
        for sec, base_mass in (('radios', h.vehicle.radio.mass), ('fuelTanks', h.vehicle.fuel.mass)):
            el = tank.find(sec)
            if el is not None and len(el):
                _set(el[0], 'weight', round(max(10.0, base_mass * mass_ratio), 1))
        weight = float(stats['mass']) * 1000.0
    _set(ch, 'maxLoad', max(math.ceil(weight * 1.05), int(float(ch.findtext('maxLoad', '0')))))
    strings = _listing(registry, h.vehicle, recipe, fixed)
    return dvpl.encode(ET.tostring(tank, encoding='utf-8')), strings


def parameters(game, key):
    return yaml.safe_load(dvpl.read(ex.resource(game, f'{ex.TANKS}/Parameters/{key}.yaml.dvpl')))


def compile_parameters(textures, parts, fixed, visual, armor, *, nation=None, sound_engine=None):
    """Use the track donor's suspension and encode re-centering offsets for the assembled model."""
    game, tag = textures.game, textures.tag
    data = {role: parameters(game, part.key) for role, part in parts.items()}
    icon_stem = f'{nation or parts["hull"].vehicle.nation}-{tag}'
    res = data['hull']['resourcesPath']
    paths = {k: v for k, v in res.items() if k.startswith(('engineSound', 'smokeEffect', 'fireEffect'))}
    if sound_engine:
        eng_res = parameters(game, sound_engine).get('resourcesPath', {})
        for k, v in eng_res.items():
            if k.startswith('engineSound'):
                paths[k] = v
    for key in ('chassisSoundPC', 'chassisSoundNPC'):
        if key in data['chassis']['resourcesPath']:
            paths[key] = data['chassis']['resourcesPath'][key]
    paths.update(blitzModelPath=f'Tanks/{tag}/{tag}.sc2', collisionMesh=f'CollisionMeshes/{icon_stem}.sc2')
    paths.update({key: f'~res:/{folder}/{icon_stem}' for key, folder in DIRECTORIES.items()})
    out = {'resourcesPath': paths, 'hitMarks': {}, 'collision': {}}
    for key in ('chassis', 'treadParameters', 'suspension', 'shadowDecal'):
        if key not in data['chassis']:
            continue
        block = out[key] = data['chassis'][key]
        if 'texturePath' in block:
            block['texturePath'] = textures.copy(parts['chassis'].vehicle.visual_asset.parent,
                                                  block['texturePath'], absolute=True)
    for side in ('leftTrackChains', 'rightTrackChains'):
        suspension = out.get('suspension', {})
        if side in suspension:
            suspension[side] = {str(k).zfill(2): v for k, v in suspension[side].items()}
    scale = float(parts['chassis'].frame.linear[0, 0])
    if scale != 1:
        # Encoded wheel chains are in unscaled model space. Use the actual baked rigid belts.
        out.pop('suspension', None)
        for key in ('scale', 'offset'):
            if key in out.get('shadowDecal', {}):
                out['shadowDecal'][key] = [v * scale for v in out['shadowDecal'][key]]
    for role, name in (('chassis', 'chassis'), ('hull', 'hull'), ('turret', 'turret_01'), ('gun', 'gun_01')):
        p = parts[role]
        center = GL.T @ p.frame.position
        old = getattr(p.vehicle, role).geometry
        lower, upper = visual.bounds.get(name, (center, center))
        low, high = lower - center, upper - center
        if name in armor.bounds:
            low = np.minimum(low, armor.bounds[name][0])
            high = np.maximum(high, armor.bounds[name][1])
        entry = {'points': (-center).tolist(), 'bbox': {'min': low.tolist(), 'max': high.tolist()}}
        out['collision'][name] = entry
        for section in ('textureTransform', 'gunRecoil', 'armorScale', 'gunMarks'):
            for suffix in (('', '_mask') if role == 'gun' else ('',)):
                value = data[role].get(section, {}).get((old or name) + suffix)
                if value:
                    out.setdefault(section, {})[name + suffix] = value
        if role == 'hull':
            physical = [m.thickness for m in p.vehicle.hull.armor if m.damage_factor > 0]
            if physical:
                entry['averageThickness'] = {'turret_01': float(np.mean(physical))}
    height = max(bounds[1][2] for bounds in visual.bounds.values())
    out['markerPosition'] = {'markerHeight': float(height) + .25}
    if not fixed and 'detachedTurret' in data['turret']:
        detached = data['turret']['detachedTurret']
        meta = {k: v for k, v in detached.items() if not k.startswith('turret_')}
        old = parts['turret'].vehicle.turret.geometry
        if old in detached:
            meta['turret_01'] = dict(detached[old], clippingPlaneZPos=float(parts['turret'].frame.position[1]))
        out['detachedTurret'] = meta
    return dvpl.encode(yaml.safe_dump(out, sort_keys=False, default_flow_style=None, width=4096,
                                      allow_unicode=True).encode()), res
