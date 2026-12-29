"""Small, portable authoring document. No paths, derived IDs, image data or client files."""
from __future__ import annotations

import json
import math
import re
import unicodedata

from ..vehicle_data import MAX_VEHICLE_TIER
from .custom_mesh import CUSTOM_ID, is_custom

PARTS = ('chassis', 'hull', 'turret', 'gun')
NATIONS = ('ussr', 'germany', 'usa', 'china', 'france', 'uk', 'japan', 'european', 'other')
VEHICLE_CLASSES = ('lightTank', 'mediumTank', 'heavyTank', 'AT-SPG')
SHELL_KINDS = ('ARMOR_PIERCING', 'ARMOR_PIERCING_CR', 'HOLLOW_CHARGE', 'HIGH_EXPLOSIVE', 'ATGM')
TANK = re.compile(r'(?:' + '|'.join(NATIONS) + r')/[a-zA-Z_][a-zA-Z0-9_-]{0,95}')
# (minimum, maximum, integer-only). Exposed to the editor as well.
STATS = {
    'hp': (50, 30000, True), 'armorScale': (.1, 10, False), 'viewRange': (50, 600, True),
    'tier': (1, MAX_VEHICLE_TIER, True),
    'damage': (1, 20000, True), 'moduleDamage': (1, 5000, True),
    'penetration': (1, 2000, True), 'caliber': (10, 500, True),
    'explosionRadius': (0, 50, False),
    'reload': (.2, 180, False), 'clipCount': (1, 20, True), 'clipInterval': (.1, 30, False),
    'burstCount': (1, 10, True), 'burstInterval': (.05, 2.0, False),
    'autoreloader': (0, 1, True),
    'ammo': (1, 500, True),
    'depression': (-89, 60, False), 'elevation': (0, 89, False), 'yawLimit': (0, 180, False),
    'aim': (.0001, 60, False), 'dispersion': (.0001, 3, False),
    'shellSpeed': (10, 5000, True),
    'moveDispersion': (0, 1, False), 'turretDispersion': (0, 1, False),
    'maxSpeedFwd': (1, 200, False), 'maxSpeedRev': (1, 150, False),
    'turretSpeed': (.1, 180, False), 'hullSpeed': (1, 180, False),
    'enginePower': (1, 10000, True), 'mass': (1, 500, False), 'terrainScale': (.2, 3, False),
}
for _idx in (1, 2):
    for _k in ('damage', 'moduleDamage', 'penetration', 'caliber', 'shellSpeed', 'explosionRadius'):
        STATS[f's{_idx}_{_k}'] = STATS[_k]
TRANSFORMS = {
    'dx': (-8, 8), 'dy': (-6, 6), 'dz': (-10, 10),
    'yaw': (-180, 180), 'pitch': (-90, 90), 'roll': (-180, 180),
    'scale': (.25, 3), 'sx': (.25, 4), 'sy': (.25, 4), 'sz': (.25, 4),
    'hue': (-180, 180), 'sat': (0, 2), 'val': (.2, 2),
}
MAX_RECIPE = 64 * 1024
MAX_EXTRAS = 24


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field')
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError('Non-finite number')


def parse_json(raw):
    try:
        if isinstance(raw, bytes):
            raw = raw.decode('utf-8')
        return json.loads(raw, object_pairs_hook=_object, parse_constant=_invalid_constant)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError('Invalid UTF-8 JSON') from exc


def fields(obj, allowed, where):
    if not isinstance(obj, dict) or set(obj).difference(allowed):
        raise ValueError(f'Unexpected field or type in {where}')
    return obj


def _number(value, key, low, high, integer=False):
    if (type(value) not in (int, float) or not low <= value <= high
            or not math.isfinite(value) or integer and value != int(value)):
        raise ValueError(f'{key} must be {low} … {high}' + (' (integer)' if integer else ''))
    return int(value) if integer else float(value)


def _text(value, label, limit, required=True):
    if (not isinstance(value, str) or len(value) > limit or required and not value.strip()
            or any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs', 'Zl', 'Zp') for c in value)):
        raise ValueError(f'Invalid {label} (max {limit})')
    return unicodedata.normalize('NFC', value.strip())


def tank_id(value):
    if not isinstance(value, str) or not TANK.fullmatch(value):
        raise ValueError('Invalid tank identifier')
    return value


def _part(obj, role, *, extra=False):
    allowed = {'tank', 'variant', *TRANSFORMS}
    if extra:
        allowed.update(('parent', 'part'))
    elif role == 'turret':
        allowed.add('none')
    fields(obj, allowed, role)
    raw_tank = obj.get('tank')
    if extra and is_custom(raw_tank):
        if not CUSTOM_ID.fullmatch(raw_tank):
            raise ValueError('Invalid custom model identifier')
        tank_val = raw_tank
    else:
        tank_val = tank_id(raw_tank)
    result = {'tank': tank_val,
              'variant': _number(obj.get('variant', 0), 'variant', 0, 63, True)}
    if extra:
        if obj.get('part') not in PARTS or obj.get('parent') not in PARTS:
            raise ValueError('Invalid attachment or parent')
        result.update(part=obj['part'], parent=obj['parent'])
    elif role == 'turret':
        if type(obj.get('none', False)) is not bool:
            raise ValueError('turret.none must be boolean')
        result['none'] = obj.get('none', False)
    for k, bounds in TRANSFORMS.items():
        default = 1 if k in ('scale', 'sx', 'sy', 'sz', 'sat', 'val') else 0
        if k in ('sx', 'sy', 'sz', 'hue', 'sat', 'val') and k not in obj:
            continue
        result[k] = _number(obj.get(k, default), f'{role}.{k}', *bounds)
    # Ground contact is the vehicle frame. Translation/rotation belong on the hull.
    if role == 'chassis' and any(result.get(k, 0) for k in ('dx', 'dy', 'dz', 'yaw', 'pitch', 'roll')):
        raise ValueError('Chassis must stay on the ground plane')
    if role in ('chassis', 'hull') and result['variant']:
        raise ValueError(f'{role}.variant must be 0')
    return result


def normalize(recipe):
    """Validate every field before accessing a donor, decoding a PNG or reserving IDs."""
    fields(recipe, {*PARTS, 'version', 'target', 'title', 'titleEn', 'description',
                    'descriptionEn', 'stats', 'extras', 'nation', 'vehicleClass',
                    'soundGun', 'soundEngine', 'shellKinds'}, 'recipe')
    if type(recipe.get('version', 1)) is not int or recipe.get('version', 1) != 1:
        raise ValueError('Unsupported recipe version')
    if 'target' in recipe:
        tank_id(recipe['target'])  # Prototype import only. Never replace a target vehicle.
    title = _text(recipe.get('title'), 'title', 48)
    description = _text(recipe.get('description', ''), 'description', 320, False)
    result = {
        'version': 1, 'title': title,
        'titleEn': _text(recipe.get('titleEn', title), 'titleEn', 48),
        'description': description,
        'descriptionEn': _text(recipe.get('descriptionEn', description), 'descriptionEn', 320, False),
    }
    if recipe.get('nation'):
        if recipe['nation'] not in NATIONS:
            raise ValueError('Invalid nation')
        result['nation'] = recipe['nation']
    if recipe.get('vehicleClass'):
        if recipe['vehicleClass'] not in VEHICLE_CLASSES:
            raise ValueError('Invalid vehicleClass')
        result['vehicleClass'] = recipe['vehicleClass']
    for skey in ('soundGun', 'soundEngine'):
        if recipe.get(skey):
            result[skey] = tank_id(recipe[skey])
    if 'shellKinds' in recipe and recipe['shellKinds']:
        kinds = recipe['shellKinds']
        if not isinstance(kinds, list) or len(kinds) > 3:
            raise ValueError('shellKinds must be a list of up to 3 shell kinds')
        cleaned = []
        for item in kinds:
            if item != '' and item not in SHELL_KINDS:
                raise ValueError(f'Invalid shell kind: {item}')
            cleaned.append(item)
        if any(cleaned):
            result['shellKinds'] = cleaned
    for role in ('hull', 'turret', 'gun'):
        result[role] = _part(recipe.get(role), role)
    result['chassis'] = _part(recipe.get('chassis', {'tank': result['hull']['tank']}), 'chassis')
    if result['turret']['none']:
        # A casemate uses the anchor and limited traverse from its own hull.
        result['turret'].update(tank=result['hull']['tank'], variant=0)
    stats = fields(recipe.get('stats', {}), STATS, 'stats')
    result['stats'] = {k: _number(v, k, *STATS[k]) for k, v in stats.items()}
    extras = recipe.get('extras', [])
    if not isinstance(extras, list) or len(extras) > MAX_EXTRAS:
        raise ValueError(f'At most {MAX_EXTRAS} attachments')
    result['extras'] = [_part(spec, 'extra', extra=True) for spec in extras]
    return result


def export_recipe(recipe):
    return json.dumps(normalize(recipe), sort_keys=True, ensure_ascii=False,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


def import_recipe(raw):
    if not isinstance(raw, (bytes, str)) or len(raw) > MAX_RECIPE:
        raise ValueError('Invalid recipe size')
    if isinstance(raw, str) and len(raw.encode('utf-8')) > MAX_RECIPE:
        raise ValueError('Invalid recipe size')
    return normalize(parse_json(raw))
