"""Optional maps from the user's Blitz 7.8 depot, shared by client and server."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import logging
from pathlib import Path, PurePosixPath

from . import dvpl
from .platform_io import read_regular_file


DEPOT_MANIFEST = '1186116999894887093'
DEPOT_DIRECTORY = 'classic-maps-7.8'
FIRST_FRAME = 36  # The 11.22 picker has frames 0..35.
MAPS = {
    'asia': (17, '10_asia_as'),
    'ordeal': (22, '15_ordeal_ord'),
    'lake': (24, '20_lake_lk'),
}


@dataclass(frozen=True)
class Resource:
    key: str | None
    size: int
    digest: str
    fallback: str | None = None

    def read(self, root, name):
        data = read_regular_file(root/name, self.size)
        # Shared textures missing from the original three local folders have
        # only the file digest published by Steam's 7.8 content manifest.
        digest = (hashlib.sha1(data, usedforsecurity=False) if self.fallback
                  else hashlib.sha256(data))
        if len(data) != self.size or digest.hexdigest() != self.digest:
            raise ValueError(f'Blitz 7.8 depot {DEPOT_MANIFEST}: checksum mismatch for {name}')
        return data


def _safe_path(name):
    path = PurePosixPath(name)
    return (name.startswith('Data/') and name.endswith('.dvpl') and '..' not in path.parts
            and name.isprintable() and '\\' not in name and ':' not in name and name == str(path))


@lru_cache(maxsize=1)
def inventory():
    """Only paths, byte counts and hashes are distributed with Solbreaker."""
    resource = Path(__file__).with_name('assets')/'classic-7.8-files.json'
    contents = json.loads(resource.read_text(encoding='ascii'))
    result = {}
    shared = {'Data/maps.yaml.dvpl', 'Data/Strings/en.yaml.dvpl', 'Data/Strings/ru.yaml.dvpl'}
    for name, size, digest in contents['files']:
        key = next((key for key, (_, stem) in MAPS.items()
                    if f'/{stem}/' in name or f'/{key}/' in name), None)
        if not _safe_path(name) or name in result or (key is None and name not in shared):
            raise ValueError(f'Invalid classic map inventory path: {name}')
        result[name] = Resource(key, size, digest)
    for key, name, size, digest, fallback in contents['textures']:
        if (key not in MAPS or name in result or not name.startswith('Data/3d/Maps/00_global_content/')
                or not _safe_path(name) or not _safe_path(fallback)):
            raise ValueError(f'Invalid classic map texture path: {name}')
        result[name] = Resource(key, size, digest, fallback)
    return result


def matches(row, key):
    ident, stem = MAPS[key]
    return (isinstance(row, dict) and row.get('id') == ident
            and row.get('localName') == f'{stem}/{stem}.sc2'
            and (row.get('tags') or '') == ('ordeal' if key == 'ordeal' else ''))


def frame_index(key):
    return FIRST_FRAME + tuple(MAPS).index(key)


def sprite_path(name):
    """The SD and HD 7.8 folders share a single 11.22 destination."""
    suffix = '@2x' if name.startswith('Data/Gfx2/') else ''
    base = name.removesuffix('.txt.dvpl').replace('Data/Gfx2/', 'Data/Gfx/')
    return base + suffix + '.packed.webp.dvpl'


def archive_present(path):
    # Check for interrupted writes without decompressing the whole scene.
    try:
        if not path.is_file():
            return False
        with path.open('rb') as stream:
            length = stream.seek(-dvpl.FOOTER.size, 2)
            footer = stream.read(dvpl.FOOTER.size)
    except OSError:
        return False
    if len(footer) != dvpl.FOOTER.size:
        return False
    raw, size, _, kind, magic = dvpl.FOOTER.unpack(footer)
    return (magic == b'DVPL' and length == size > 0 and kind in (0, 1, 2)
            and 0 < raw <= dvpl.MAX_RESOURCE_SIZE)


def present(root, key, *, converted=False):
    """Check a server's 7.8 map folder or a converted client's playable files."""
    prefix = f'Data/3d/Maps/{MAPS[key][1]}/'
    if not (root/prefix).is_dir():
        return False
    try:
        for name, item in inventory().items():
            if item.key != key or not (converted or name.startswith(prefix)):
                continue
            if name.startswith('Data/3d/'):
                path = root/name
                if converted and (item.fallback or name.endswith('.sc2.dvpl')):
                    if not archive_present(path):
                        return False
                elif not path.is_file() or path.stat().st_size != item.size:
                    return False
            elif name.endswith('.txt.dvpl') and not archive_present(root/sprite_path(name)):
                return False
        return True
    except OSError:
        return False


def depot_roots(lab, manifest):
    """Look beside the lab and the original download, even after depot adoption."""
    from .managed_depot import original_download

    parents = []
    for key in ('source_game', 'game'):
        if manifest.get(key):
            game = Path(manifest[key])
            parents.append(game.parent)
            if game.parent.name == '.solbreaker-resources' and (source := original_download(game)):
                parents.append(source.parent)
    for parent in dict.fromkeys([*parents, Path(lab).parent]):
        root = parent/DEPOT_DIRECTORY
        if root.is_dir() and not root.is_symlink():
            yield root


def server_specs(lab, manifest, catalog):
    """Support a standalone server with a sibling depot and no writable client."""
    from .map_catalog import load_map_spec

    specs = {}
    for root in depot_roots(lab, manifest):
        files = inventory()
        try:
            files['Data/maps.yaml.dvpl'].read(root, 'Data/maps.yaml.dvpl')
        except (OSError, ValueError):
            continue
        for key, (ident, stem) in MAPS.items():
            if ident in catalog or ident in specs or not present(root, key):
                continue
            try:
                for name, item in files.items():
                    if name.startswith(f'Data/3d/Maps/{stem}/'):
                        item.read(root, name)
                specs[ident] = load_map_spec(root, key)
            except (OSError, ValueError) as error:
                logging.getLogger(__name__).warning('Skipping classic map %s: %s', key, error)
    return tuple(specs.values())
