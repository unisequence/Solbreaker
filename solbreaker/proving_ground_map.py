"""Install a separate arena on the private game client or dedicated server."""
import base64
from dataclasses import dataclass
import gzip
import hashlib
import json
import math
from pathlib import Path
import struct
import time

import numpy as np
import yaml

from . import dvpl
from .connection import atomic_write, manifest_client_path
from .dava_proving_scene import compile_scene

KEY = 'solbreaker_proving_ground'
MAP_ID = 107
PARENT = Path('3d/Maps/06_rudniki_rd')
DESCRIPTOR = 'private/proving-ground.json'
BUNDLE = Path(__file__).with_name('assets')/'proving-ground.json.gz'
TEAM_SPAWNS = [[[x,z] for x in range(-30,31,10)] for z in (-14,14)]
COMPILER_VERSION = 22
SOURCE_HASHES = {'sc2': '9426da20cdd7d6cb6b589c3840c98ca49aa1cc138a88978ebfad043be7b38f5a',
                 'scg': 'd340e5b0598e52ff055ca9bfd8de7fda27994e72eb09ff003459643a9df4d0d2'}


@dataclass(frozen=True)
class AuthoredMap:
    key: str
    map_id: int
    descriptor: str
    team_spawns: tuple
    public: bool = True
    bounds: tuple = (-504, -504, 504, 504)
    landscape_bbox: tuple = (-512, -512, 0, 512, 512, 100)
    texture_prefix: str = 'solbreaker_range'
    compact: bool = False
    compiler_version: int = COMPILER_VERSION


_PROVING_GROUND = AuthoredMap(KEY, MAP_ID, DESCRIPTOR, tuple(TEAM_SPAWNS))


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _current_resource(client, relative, digest):
    path = client/relative
    return (path.is_file() and path.resolve(strict=True) == path and not path.is_symlink()
            and _digest(path.read_bytes()) == digest)


def _marked_catalog(catalog, original, authored=_PROVING_GROUND):
    rows = yaml.safe_load(dvpl.read(catalog if catalog.exists() else original))
    maps = rows['maps']
    if any(row.get('id') == authored.map_id for name,row in maps.items() if name != authored.key):
        raise ValueError(f'Map ID {authored.map_id} is already in use')
    row = dict(maps['rudniki'],id=authored.map_id,localName=f'{PARENT.name}/{authored.key}.sc2',
               avaliableInTrainingRoom=authored.public, availableModes=[0],
               assaultRespawnPoints={side:[dict(respawnNumber=1,points=pts)]
                                    for side,pts in zip(('allies','enemies'),authored.team_spawns)})
    row.pop('tags',None)
    if maps.get(authored.key) == row:
        return None
    maps[authored.key] = row
    return dvpl.encode(yaml.safe_dump(rows,sort_keys=False,allow_unicode=True).encode())


def _sound_registration(target, source, key=KEY):
    document = yaml.safe_load(dvpl.read(target if target.exists() else source))
    changed = False
    for section in ('ambient','music_play'):
        values = document[section]
        if values.get(key) != values['rudniki']:
            values[key] = values['rudniki']
            changed = True
    if changed:
        return dvpl.encode(yaml.safe_dump(document,sort_keys=False,allow_unicode=True).encode())
    return None


def _height_samples(raw):
    size, tile = struct.unpack_from('<II', raw)
    if (size, tile) != (1024, 16) or len(raw) != 8 + size*size*2:
        raise ValueError('Unexpected proving ground heightfield')
    return np.frombuffer(raw, dtype='<u2', offset=8).reshape(
        size//tile, size//tile, tile, tile).transpose(0, 2, 1, 3).reshape(size, size)


def _height_lookup(heights):
    size = len(heights)
    def height(x,z):
        i,j = max(0,min(size-1,x+512)), max(0,min(size-1,z+512))
        ix,iz = math.floor(i),math.floor(j)
        dx,dz = i-ix,j-iz
        line0 = heights[iz,ix]*(1-dx) + heights[iz,min(ix+1,size-1)]*dx
        line1 = heights[min(iz+1,size-1),ix]*(1-dx) + heights[min(iz+1,size-1),min(ix+1,size-1)]*dx
        return float((line0*(1-dz) + line1*dz) * (100 / 65535))
    return height


def install(lab, manifest, *, bundle=BUNDLE, authored=_PROVING_GROUND):
    """Install atomically, publishing the descriptor after every companion exists."""
    from .platform_io import PrivateFileBusy, private_lock
    lab = Path(lab).resolve(strict=True)
    deadline = time.monotonic() + 60
    while True:
        try:
            with private_lock(lab/'private', 'proving-ground.lock'):
                return _install(lab, manifest, bundle, authored)
        except PrivateFileBusy:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.15)


def _source_has_pinned_version(source):
    from .build_info import VERSION

    version_file = Path(source)/'Data/version.txt.dvpl'
    if not version_file.is_file():
        return False
    try:
        return dvpl.read(version_file).decode().strip() == VERSION
    except (OSError, ValueError, UnicodeDecodeError):
        return False


def _install(lab, manifest, bundle, authored):
    from .client_ui import local_directory
    from .dev_map import _relative_path
    from .resource_source import is_prepared_copy

    lab = Path(lab).resolve(strict=True)
    client = lab/'client'
    data = client/'Data'
    private = lab/'private'
    source = Path(manifest.get('source_game',manifest['game']))
    if is_prepared_copy(manifest) and not _source_has_pinned_version(source):
        source = client
        if not private.is_dir() or not (source/'Data'/PARENT/f'{PARENT.name}.sc2.dvpl').is_file():
            return
    source = source.resolve(strict=True)
    allow_self_source = is_prepared_copy(manifest) and source == client
    if (manifest_client_path(manifest['client']) != client or client.resolve(strict=True) != client
            or data.resolve(strict=True) != data or private.resolve(strict=True) != private
            or lab.is_relative_to(source) or (source.is_relative_to(lab) and not allow_self_source)):
        raise ValueError('Proving ground requires a private Solbreaker installation')
    bundle_bytes = bundle.read_bytes()
    revision = f'{authored.compiler_version}-' + _digest(bundle_bytes)
    key = authored.key
    descriptor = lab/authored.descriptor
    catalog = data/'maps.yaml.dvpl'
    source_catalog = source/'Data/maps.yaml.dvpl'
    if not catalog.is_file() and not source_catalog.is_file():
        # A minimal client-only repair layout can launch without map assets.
        return
    catalog_bytes = _marked_catalog(catalog, source_catalog, authored)
    sound = data/'sounds.yaml.dvpl'
    sound_bytes = (_sound_registration(sound,source/'Data'/sound.name, key)
                   if (client/'wotblitz.exe').is_file() else None)
    if descriptor.is_file() and not descriptor.is_symlink():
        try:
            record = json.loads(descriptor.read_text(encoding='utf-8'))
        except (ValueError,UnicodeError):
            record = {}
        if (isinstance(record,dict) and record.get('revision') == revision
                and record.get('files') and all(
                    _current_resource(client, _relative_path(name), digest)
                    for name,digest in record['files'].items())):
            if catalog_bytes is not None:
                atomic_write(catalog,catalog_bytes,replace_symlink=True)
            if sound_bytes is not None:
                atomic_write(sound,sound_bytes,replace_symlink=True)
            return
    layout = json.loads(gzip.decompress(bundle_bytes))
    if layout['format'] != 'solbreaker-proving-ground/v1':
        raise ValueError('Unsupported authored proving ground')
    files = {str(_relative_path(name).as_posix()):base64.b64decode(payload,validate=True)
             for name,payload in layout['resources'].items()}
    heightmap = files[(PARENT/'landscape'/f'{key}.heightmap').as_posix()]
    donor = source/'Data'/PARENT/PARENT.name
    original = {}
    for ext, expected in SOURCE_HASHES.items():
        raw = donor.with_suffix('.'+ext+'.dvpl').read_bytes()
        if _digest(raw) != expected:
            # Prepared copies (and dedicated servers sourcing from a prepared lab
            # client via resource_client) may have map lighting overlays (e.g.
            # evening/fog presets) patched into 06_rudniki_rd.sc2.dvpl. Accept any
            # valid SFV2 scene so lighting overlays or missing depots never break builds.
            if not (ext == 'sc2' and dvpl.decode(raw).startswith(b'SFV2')):
                raise ValueError(f'Proving ground requires the pinned {ext.upper()} map resources')
        original[ext] = dvpl.decode(raw)
    codes = files[(PARENT/'blitz'/f'{key}.mkm').as_posix()][24:]
    def surface(x,z):
        i = max(0,min(1023,int(x+512))) + 1024*max(0,min(1023,int(z+512)))
        return (codes[i//4] >> (2*(i%4))) & 3
    heights = None if authored.compact else _height_samples(heightmap)
    height = None if heights is None else _height_lookup(heights)
    scene, meshes, index = compile_scene(
        original['sc2'], original['scg'], layout['objects'], height, surface,
        key=key, bounds=authored.bounds, landscape_bbox=authored.landscape_bbox,
        texture_prefix=authored.texture_prefix, compact=authored.compact,
        aim_heights=heights, atmosphere=layout.get('atmosphere'),
        extra_props=layout.get('props'))
    files.update({(PARENT/(key+'.sc2')).as_posix():scene,
                  (PARENT/(key+'.scg')).as_posix():meshes,
                  (PARENT/'blitz'/(key+'.lka')).as_posix():index})
    hashes = {}
    for relative, content in files.items():
        path = data/(relative+'.dvpl')
        parent = data
        for part in path.parent.relative_to(data).parts:
            parent /= part
            if not parent.is_symlink():
                parent.mkdir(exist_ok=True)
            local_directory(parent,source)
            if parent.resolve(strict=True) != parent:
                raise ValueError('Proving ground resources require private directories')
        encoded = dvpl.encode(content)
        hashes[path.relative_to(client).as_posix()] = _digest(encoded)
        atomic_write(path,encoded,replace_symlink=True)
    if catalog_bytes is not None:
        atomic_write(catalog,catalog_bytes,replace_symlink=True)
    if sound_bytes is not None:
        atomic_write(sound,sound_bytes,replace_symlink=True)
    doc = dict(format='solbreaker-dev-map/v1',name=key,base_key=key,wire_id=authored.map_id,
               revision=revision,team_spawns=authored.team_spawns,files=hashes)
    atomic_write(descriptor,(json.dumps(doc,indent=2)+'\n').encode())
    from .map_catalog import _load_map_spec
    _load_map_spec.cache_clear()
