"""Read the player's 11.22 XML catalogue and DAVA scenes without unpacking a depot."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import io
import json
import math
from pathlib import Path, PurePosixPath
import posixpath
import re
import struct
import xml.etree.ElementTree as ET

import numpy as np
import yaml
from PIL import Image

from .. import dava_scene, dvpl, vehicle_data
from ..crew import crew_role_factor
from ..dava_proving_scene import _TypedReader
from .geometry import BW, GL, Frame, Stream, number, read_groups
from .recipe import NATIONS, PARTS, TANK, tank_id

VEHICLES = 'Data/XML/item_defs/vehicles'
TANKS = 'Data/3d/Tanks'
CLASSES = ('lightTank', 'mediumTank', 'heavyTank', 'AT-SPG', 'SPG')
_DXGI_SRGB_TO_UNORM = {72: 71, 75: 74, 78: 77, 99: 98}
_TEXTURE_SUFFIXES = ('.dx11.dds', '.dds', '.dx11.pvr', '.pvr')
_TEXTURE_RE = re.compile(r'Data/3d/Tanks/(?:[\w .-]+/)+[\w .-]+\.(?:dds|pvr)(?:\.dvpl)?', re.ASCII)


def game_root(path):
    game = Path(path).expanduser().resolve(strict=True)
    if (game / 'client' / VEHICLES).is_dir():
        game /= 'client'
    if not (game / VEHICLES).is_dir() or not (game / TANKS).is_dir():
        raise ValueError('Select a full Blitz 11.22 client with Data/3d/Tanks')
    return game


@lru_cache(maxsize=4)
def _roots(game):
    """Linked labs may point at exactly the recorded installation, never an arbitrary symlink."""
    roots = [game.resolve()]
    manifest = game.parent / 'manifest.json'
    if game.name == 'client' and manifest.is_file():
        from ..resource_source import is_prepared_linked_client
        data = json.loads(manifest.read_text(encoding='utf-8'))
        if is_prepared_linked_client(data) and data.get('game'):
            roots.append(Path(data['game']).resolve())
    return tuple(roots)


def resource(game, rel):
    """Reject absolute, non-canonical and escaping paths, including symlinks inside Data."""
    if (not isinstance(rel, str) or not rel.startswith('Data/') or '\\' in rel or ':' in rel
            or any(p in ('', '.', '..') for p in rel.split('/')) or '\0' in rel):
        raise ValueError('Invalid resource path')
    path = (game / rel).resolve(strict=True)
    if not any(path == root / rel for root in _roots(game)):
        raise ValueError('Resource outside client')
    return path


def xml(game, rel):
    return ET.fromstring(dvpl.read(resource(game, f'{VEHICLES}/{rel}.xml.dvpl')))


def _language(game, lang):
    try:
        text = dvpl.read(resource(game, f'Data/Strings/{lang}.yaml.dvpl')).decode('utf-8')
    except FileNotFoundError:
        return {}
    result = {}
    # Stock strings use double quotes. The local pack installer rewrites YAML with single quotes.
    pattern = r"""^['"](#[A-Za-z0-9_]+_vehicles:[\w-]+)['"]:[ \t]*([^\n]*)$"""
    for key, value in re.findall(pattern, text, re.M):
        value = value.strip()
        if value.startswith('"'):
            try:
                value = json.loads(value)
            except ValueError:
                continue
        elif value.startswith("'"):
            value = value[1:-1].replace("''", "'")
        if isinstance(value, str) and value:
            result[key] = value
    return result


@lru_cache(maxsize=4)
def list_tanks(game):
    game = game_root(game)
    locales = {lang: _language(game, lang) for lang in ('ru', 'en')}
    tanks = []
    for nation in NATIONS:
        try:
            listing = xml(game, f'{nation}/list')
        except FileNotFoundError:
            continue
        for item in listing:
            key = nation + '/' + item.tag
            tags = item.findtext('tags', '').split()
            kind = next((name for name in CLASSES if name in tags), None)
            if (not TANK.fullmatch(key) or not kind or 'observer' in item.tag.lower()
                    or not (game / TANKS / 'Parameters' / (key + '.yaml.dvpl')).is_file()):
                continue
            doc = xml(game, key)
            if (doc.find('.//armorsStatesController') is not None or doc.find('flightSpec') is not None
                    or doc.find('turrets0') is None or any(len(node) for node in doc.findall('turrets1'))):
                continue
            label = item.findtext('userString', '').strip()
            names = {lang: entries.get(label) or item.tag.replace('_', ' ') for lang, entries in locales.items()}
            tanks.append({'id': key, 'nation': nation, 'tag': item.tag, 'names': names, 'name': names['en'],
                          'tier': int(item.findtext('level')), 'class': kind})
    return sorted(tanks, key=lambda x: (-x['tier'], x['name']))


@lru_cache(maxsize=32)
def _choices(game, key):
    doc = xml(game, tank_id(key))
    turrets = doc.find('turrets0')
    if turrets is None or not len(turrets):
        raise ValueError('Vehicle has no gun mount')
    guns = []
    for turret in turrets:
        for gun in turret.findall('guns/*'):
            guns.append(vehicle_data.VehicleConfiguration(turret=turret.tag, gun=gun.tag))
    return {'hull': [None], 'chassis': [None],
            'turret': [vehicle_data.VehicleConfiguration(turret=t.tag) for t in turrets], 'gun': guns}


def choose(game, key, role, variant=0):
    if role not in PARTS or type(variant) is not int:
        raise ValueError('Invalid part')
    options = _choices(game, tank_id(key))[role]
    if not 0 <= variant < len(options):
        raise ValueError(f'No {role} variant {variant} for {key}')
    nation, tag = key.split('/')
    return vehicle_data.load_vehicle(game, nation, tag, options[variant])


def pivot(vehicle, role):
    p = vehicle.aiming.turret_position
    if role == 'chassis':
        return np.zeros(3)
    if role == 'hull':
        return BW @ vehicle.hull_position
    if role == 'gun':
        p = np.add(p, vehicle.aiming.gun_position)
    return BW @ p


@lru_cache(maxsize=256)
def _profile(base):
    """Height of the track belt and clearance of the intact hull in the donor's root frame."""
    src = source(base)
    top, bottom = 0., math.inf
    for name, comps in src.nodes:
        if ('RenderComponent' not in comps or 'crash' in name.lower()
                or name != 'hull' and not name.startswith(('chassis_track_L', 'chassis_track_R'))):
            continue
        frame = Frame.node(_plain((8, comps.get('TransformComponent', {}))))
        render = comps['RenderComponent']['rc.renderObj'][1]
        for key, (_, batch) in render.get('ro.batches', (8, {}))[1].items():
            if number(render.get(f'rb{int(key)}.switchIndex', (2, b'\0'))) not in (-1, 0):
                continue
            stream = Stream(src.groups[number(batch['rb.datasource'])])
            z = frame.apply(stream.pos)[:, 2]
            if name == 'hull':
                bottom = min(bottom, float(z.min()))
            else:
                top = max(top, float(z.max()))
    if not top or not math.isfinite(bottom):
        raise ValueError('Missing intact hull or track belt')
    return top, max(0., bottom)


def hull_lift(chassis, hull):
    """Transfer the original hull-to-belt offset without pushing the floor under ground."""
    top, clearance = _profile(hull.visual_asset)
    return max(-clearance, _profile(chassis.visual_asset)[0] - top)


def joints(v):
    top, clearance = _profile(v.visual_asset)
    return {'trackTop': top, 'clearance': clearance, 'hull': pivot(v, 'hull').tolist(),
            'turret': (pivot(v, 'turret') - pivot(v, 'hull')).tolist(),
            'gun': (BW @ v.aiming.gun_position).tolist()}


def loader_factor(document):
    """Match the 100% crew from the hull donor. Only edit a newly parsed / cloned XML tree."""
    crew = document.find('crew')
    if crew is None or not len(crew) or (crew.text or '').strip() or crew.attrib:
        raise ValueError('Missing or unsupported hull crew')
    members = []
    for member in crew:
        tail = (member.tail or '').strip()
        # A stock Italian heavy places a secondary role just outside the closing
        # driver tag. Preserve the role in the new XML without changing the source.
        if member.tag == 'driver' and tail == 'radioman' and not (member.text or '').strip():
            member.text, member.tail = tail, None
        elif tail or member.attrib or len(member):
            raise ValueError('Unsupported hull crew member')
        members.append((member.tag, (member.tag, *(member.text or '').split())))
    return crew_role_factor(tuple(members), 'loader')


def _vision_radius(game, v):
    try:
        doc = xml(game, f'{v.nation}/{v.name}')
        t = doc.find('turrets0/' + v.turret.name)
        text = t.findtext('circularVisionRadius') if t is not None else None
        if not text and t is not None and (t.text or '').strip() == 'shared':
            shared = xml(game, f'{v.nation}/components/turrets').find('shared/' + v.turret.name)
            text = shared.findtext('circularVisionRadius') if shared is not None else None
        if text:
            return round(float(text))
    except Exception:
        pass
    return 250


def _stats(v, game=None):
    shell = v.weapon.shells[0]
    total_mass = (v.hull.mass + v.chassis.mass + v.turret.mass + v.gun.mass
                  + v.engine.mass + v.radio.mass + v.fuel.mass)
    yaw_lim = round(max(abs(a) for a in map(np.degrees, v.aiming.yaw_limits)), 1)
    return dict(hp=v.health, hullHp=v.hull.health, turretHp=v.turret.health,
                armorScale=1, viewRange=_vision_radius(game, v) if game is not None else 250,
                tier=int(getattr(v, 'tier', 10)),
                damage=round(shell.damage), moduleDamage=round(shell.damage_devices),
                penetration=round(shell.penetration[0]), caliber=round(shell.caliber),
                explosionRadius=round(shell.explosion_radius or 0.0, 2),
                reload=round(v.weapon.reload, 4),
                clipCount=int(v.weapon.clip), clipInterval=round(v.weapon.interval, 3) if v.weapon.clip > 1 else 2.0,
                burstCount=int(v.weapon.burst_count),
                burstInterval=round(v.weapon.burst_interval, 3) if v.weapon.burst_count > 1 else 0.2,
                autoreloader=1 if v.weapon.pump_reload_times else 0,
                ammo=int(v.weapon.ammo),
                shellSpeed=round(shell.speed),
                maxSpeedFwd=round(v.drive.forward * 3.6, 2), maxSpeedRev=round(v.drive.reverse * 3.6, 2),
                aim=round(v.aiming.aiming_time, 4), dispersion=round(v.aiming.dispersion_radius, 4),
                moveDispersion=round(v.aiming.movement_dispersion, 3),
                turretDispersion=round(v.aiming.turret_rotation_dispersion, 3),
                hullSpeed=round(np.degrees(v.drive.rotation), 3), enginePower=round(v.drive.engine_power_hp),
                turretSpeed=round(np.degrees(v.aiming.yaw_rate), 3),
                mass=round(total_mass / 1000.0, 2), terrainScale=1,
                depression=round(np.degrees(v.aiming.pitch_limits[1]), 3),
                elevation=round(-np.degrees(v.aiming.pitch_limits[0]), 3),
                yawLimit=min(180.0, yaw_lim),
                shells=[dict(kind=('ATGM' if s.missile is not None else s.kind),
                             damage=round(s.damage), moduleDamage=round(s.damage_devices),
                             penetration=round(s.penetration[0]), caliber=round(s.caliber),
                             explosionRadius=round(s.explosion_radius or 0.0, 2),
                             shellSpeed=round(s.speed),
                             maxSpeed=round(s.missile.max_speed) if s.missile is not None else None)
                        for s in v.weapon.shells[:3]])


def get_tank_stats(game, nation, tag):
    v = choose(game, f'{nation}/{tag}', 'hull')
    return {'id': f'{nation}/{tag}', 'hardpoints': joints(v), 'stats': _stats(v, game),
            'hasTurret': not casemate(v)}


@dataclass
class Source:
    nodes: list
    materials: dict
    groups: dict


def _plain(value):
    kind, raw = value
    if kind == 8:
        return {k: _plain(v) for k, v in raw.items()}
    if kind == 27:
        return [_plain(item) for item in raw]
    if kind in (1, 2, 7, 9, 10, 22, 23, 24, 25):
        return number(value)
    if kind in (12, 13, 14, 17):
        return struct.unpack('<3f' if kind == 12 else '<4f', raw)
    return raw


def _nodes(entries):
    for kind, node in entries:
        comps = {item['comp.typename'][1]: item for k, item in node['components'][1].values() if k == 8}
        labels = _plain(comps['LabelComponent']['lc.labels']) if 'LabelComponent' in comps else []
        if labels and 'rd0' not in labels:
            continue
        yield node['name'][1], comps
        children = node.get('#hierarchy', (27, []))[1]
        if 'StateSwitcherComponent' in comps:
            hidden, shown = dava_scene.state_names(_plain((8, comps['StateSwitcherComponent'])))
            children = [(k, ch) for k, ch in children
                        if ch['name'][1] not in hidden or ch['name'][1] == shown]
        yield from _nodes(children)


@lru_cache(maxsize=10)
def source(base):
    reader = _TypedReader(dvpl.read(Path(str(base) + '.sc2.dvpl')))
    if reader.take(4) != b'SFV2':
        raise ValueError('Invalid tank scene')
    reader.take(8)
    reader.load()
    reader.take(reader.number('I'))
    top = reader.load()
    materials = {number(row['#id']): row for _, row in top['#dataNodes'][1]
                 if row.get('##name', (4, ''))[1] == 'NMaterial'}
    return Source(list(_nodes(top['#hierarchy'][1])), materials, read_groups(base))


def casemate(vehicle):
    if max(map(abs, vehicle.aiming.yaw_limits)) >= np.pi:
        return False
    # Match CollisionScene. Some fixed mounts use a tiny pivot triangle instead of
    # an empty turret node. A limited-traverse, armoured rotating turret is still a turret.
    pieces = [frame.apply(s.pos) for frame, s in armor_surfaces(vehicle, 'turret')]
    if not pieces:
        return True
    if sum(map(len, pieces)) < 4 and np.linalg.norm(np.concatenate(pieces), axis=1).max() <= .35:
        return True
    return not any(n == vehicle.turret.geometry and 'RenderComponent' in c
                   for n, c in source(vehicle.visual_asset).nodes)


def node_role(vehicle, role, name):
    """Return a canonical name, remapping the selected XML variant to slot 01."""
    low = name.lower()
    if '_skin' in low or 'shadow' in low:
        return None
    if role == 'chassis':
        if low.startswith(('chassis_', 'hp_track')) and 'exhaus' not in low:
            return name
    elif role == 'hull':
        if low == 'hull' or low.startswith(('hull_hide_elements', 'hp_track_exhaus', 'hp_fire', 'hp_exhaus')):
            return name
    else:
        stem = getattr(vehicle, role).geometry
        if stem and (low == stem or low.startswith(stem + '_')):
            return role + '_01' + name[len(stem):]
        if role == 'gun' and stem and low == 'hp_gunfire_' + stem.split('_')[-1]:
            return 'HP_gunFire_01'
    return None


def render_objects(vehicle, role, *, collision=False):
    src = source(vehicle.collision_asset if collision else vehicle.visual_asset)
    for name, comps in src.nodes:
        new_name = node_role(vehicle, role, name)
        if not new_name:
            continue
        if collision and new_name not in ('hull', 'turret_01', 'gun_01'):
            continue
        if 'RenderComponent' not in comps:
            continue
        frame = Frame.node(_plain((8, comps.get('TransformComponent', {}))))
        yield new_name, frame, comps


def armor_surfaces(vehicle, role):
    src = source(vehicle.collision_asset)
    for _, frame, comps in render_objects(vehicle, role, collision=True):
        render = comps['RenderComponent']['rc.renderObj'][1]
        for _, batch in render.get('ro.batches', (8, {}))[1].values():
            yield frame, Stream(src.groups[number(batch['rb.datasource'])])


def has_gun_armor(vehicle):
    return any(np.any(s.armor_ids() != -1) for _, s in armor_surfaces(vehicle, 'gun'))


def texture_stem(game, directory, ref):
    """Turn a material reference into a lexical client-relative stem before resolving symlinks."""
    if not ref.endswith('.tex') or '\\' in ref or '\0' in ref:
        raise ValueError('Invalid tank texture')
    if ref.startswith('~res:/'):
        path = 'Data/' + ref[6:]
    else:
        path = posixpath.join(directory.relative_to(game).as_posix(), ref)
    stem = posixpath.normpath(path)[:-4]
    if not stem.startswith(TANKS + '/') or ':' in stem:
        raise ValueError('Texture outside tank resources')
    return stem


@lru_cache(maxsize=1024)
def texture_files(game, stem):
    result = []
    for ext in (*_TEXTURE_SUFFIXES, '.tex'):
        for packed in ('.dvpl', ''):
            key = stem + ext + packed
            try:
                resource(game, key)
            except FileNotFoundError:
                continue
            result.append(key)
            break
    return tuple(result)


def textures_for(game, directory, source, mid):
    keys = {}
    seen = set()
    while mid in source.materials and mid not in seen:
        seen.add(mid)
        node = source.materials[mid]
        config = node.get('configArchive_0', (8, node))[1]
        if 'shadowvolume' in config.get('fxName', (4, ''))[1].lower():
            return None
        for key, (_, ref) in config.get('textures', (8, {}))[1].items():
            keys.setdefault(key, ref)
        if 'parentMaterialKey' not in node:
            break
        mid = number(node['parentMaterialKey'])
    result = {}
    for name, options in (('texture', ('baseColorMap', 'albedo')), ('normalMap', ('baseNormalMap', 'normalmap')),
                          ('roughMap', ('baseRMMap',))):
        for opt in options:
            if opt in keys:
                files = texture_files(game, texture_stem(game, directory, keys[opt]))
                data_file = next((path for path in files if _TEXTURE_RE.fullmatch(path)), None)
                if data_file:
                    result[name] = data_file
                    break
    return result


def _packed(data, dtype):
    import base64

    return base64.b64encode(np.ascontiguousarray(data, dtype=dtype).tobytes()).decode('ascii')


def part_mesh(game, key, role, variant=0):
    """Highest intact LOD in pivot-local GL space. The native compiler uses the original streams."""
    v = choose(game, key, role, variant)
    src = source(v.visual_asset)
    center = pivot(v, role)
    chunks = []
    for name, node, comps in render_objects(v, role):
        if name.lower().startswith('hp_') or '_crash' in name.lower():
            continue
        ro = _plain(comps['RenderComponent']['rc.renderObj'])
        candidates = []
        for i, batch in ro['ro.batches'].items():
            if (batch.get('rb.classname') == 'ShadowVolume'
                    or ro.get(f'rb{int(i)}.switchIndex', -1) not in (-1, 0)):
                continue
            maps = textures_for(game, v.visual_asset.parent, src, batch.get('rb.nmatname'))
            if maps is not None:
                candidates.append((ro.get(f'rb{int(i)}.lodIndex', -1), batch['rb.datasource'], maps))
        if not candidates:
            continue
        best = min(lod for lod, _, _ in candidates)
        for lod, ident, maps in candidates:
            if lod != best:
                continue
            s = Stream(src.groups[ident])
            p, n, t, b = s.transformed(Frame(GL @ node.linear, GL @ node.position - center), preview=True)
            uv = s.uv if s.uv is not None else np.zeros((len(p), 2))
            hand = np.sign((np.cross(n, t) * b).sum(axis=1, keepdims=True))
            # DirectX UVs, uploaded without UNPACK_FLIP_Y_WEBGL. One interleaved buffer per batch.
            chunks.append(dict(name=name, vertices=_packed(np.hstack((p, n, uv, t, hand)), '<f4'),
                               indices=_packed(s.faces, '<u4'), **maps))
    if not chunks and role != 'turret':
        raise ValueError(f'No renderable {role} on {key}')
    options = _choices(game, key)[role]
    labels = [getattr(cfg, role) if cfg else key.split('/')[1] for cfg in options]
    return dict(id=key, part=role, variant=variant, variants=labels, hasTurret=not casemate(v),
                gunArmor=role != 'gun' or has_gun_armor(v),
                maxShellSpeed=getattr(v.weapon.shells[0].missile, 'max_speed', None),
                loaderFactor=loader_factor(xml(game, key)) if role == 'hull' else None,
                hardpoints=joints(v), stats=_stats(v, game), submeshes=chunks)


def _decode_pvr_v3(raw):
    magic, _, fmt, _, _, h, w, _, _, _, _, metadata = struct.unpack_from('<IIQ9I', raw)
    if magic != 0x03525650 or not (1 <= w <= 8192 and 1 <= h <= 8192):
        raise ValueError('Invalid PVR texture')
    data = raw[52 + metadata:]
    if fmt in (0x0808080861626772, 0x0008080800626772):
        return Image.frombytes('RGBA' if fmt == 0x0808080861626772 else 'RGB', (w, h), data)
    if fmt == 0x0404040461626772:
        pixels = np.frombuffer(data, '<u2', w * h).reshape(h, w)
        return Image.fromarray(np.stack([((pixels >> shift) & 15) * 17
                                         for shift in (12, 8, 4, 0)], axis=-1).astype(np.uint8))
    if fmt == 0x0005060500626772:
        return Image.frombytes('RGB', (w, h), data, 'raw', 'BGR;16')
    raise ValueError('Unsupported PVR texture format')


def decode_texture_webp(game, rel):
    if not isinstance(rel, str) or not _TEXTURE_RE.fullmatch(rel):
        raise ValueError('Invalid tank texture')
    path = resource(game, rel)
    return _decode(path, path.stat().st_mtime_ns)


@lru_cache(maxsize=48)
def _decode(path, mtime):
    raw = bytearray(dvpl.read(path) if path.suffix == '.dvpl' else path.read_bytes())
    if raw[:4] == b'PVR\x03':
        im = _decode_pvr_v3(raw)
    else:
        if len(raw) >= 132 and raw[84:88] == b'DX10':
            fmt = struct.unpack_from('<I', raw, 128)[0]
            struct.pack_into('<I', raw, 128, _DXGI_SRGB_TO_UNORM.get(fmt, fmt))
        im = Image.open(io.BytesIO(raw), formats=('DDS',))
    if max(im.size) > 8192:
        raise ValueError('Texture exceeds size limit')
    # 11.22 stores DXT5nm and roughness/metallic in AG. Older normal maps use RGB.
    packed = re.search(r'_(NM|RM)(?:[_.]|$)', path.name, re.I)
    if packed and im.mode == 'RGBA' and im.getchannel('R').getextrema()[0] > 245:
        im = Image.merge('RGB', (im.getchannel('A'), im.getchannel('G'), im.getchannel('B')))
    elif '_bc.' not in path.name.lower() or 'A' not in im.getbands():
        im = im.convert('RGB')
    im.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format='WEBP', quality=92, method=2, lossless=bool(packed))
    return buf.getvalue()


def icon_resource(game, ref, suffix):
    rel = 'Data/' + ref[6:]
    try:
        return resource(game, rel + suffix)
    except FileNotFoundError:
        # Non-CN 11.22 still references a regional variant for one hull.
        if not rel.endswith('.china'):
            raise
        return resource(game, rel.removesuffix('.china') + suffix)


@lru_cache(maxsize=256)
def portrait(game, key):
    """Return a tightly cropped preview for the picker, sourced only from the selected client."""
    params = yaml.safe_load(dvpl.read(resource(game, f'{TANKS}/Parameters/{tank_id(key)}.yaml.dvpl')))
    path = params['resourcesPath']['bigIconPath']
    if not path.startswith('~res:/Gfx/UI/BigTankIcons/'):
        raise ValueError('Invalid portrait path')
    raw = dvpl.read(icon_resource(game, path, '.packed.webp.dvpl'))
    with Image.open(io.BytesIO(raw), formats=('WEBP',)) as image:
        if max(image.size) > 1024:
            raise ValueError('Invalid portrait size')
        result = image.crop(image.getbbox())
        buf = io.BytesIO()
        result.save(buf, format='WEBP', quality=90, method=1)
        return buf.getvalue()
