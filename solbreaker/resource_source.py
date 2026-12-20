"""Validate the resource build used by this headless server."""
import hashlib
from pathlib import Path
import re
import stat
import sys
from xml.etree import ElementTree as ET

from .build_info import BUILD_SHA256, VERSION

BASE_HEADER = 'UI/Screens3/Lobby/Common/Headers/BaseHeader.yaml.dvpl'
CLIENT_DEPOT_REQUIRED = 'Для подготовки клиента выбери папку полной сборки игры с файлами интерфейса.'

_VEHICLES = Path('Data/XML/item_defs/vehicles')
_NAME = re.compile(r'[A-Za-z0-9_-]+')


class VehicleCatalogError(ValueError):
    def __init__(self, path, *, unreadable=False):
        message = ('Не удалось прочитать каталог техники. Файл ' if unreadable
                   else 'В выбранной сборке отсутствует файл каталога техники ')
        super().__init__(message + path.as_posix())


def validate_vehicle_catalog(game):
    """Check every listed vehicle definition before copying or starting a server."""
    from lz4.block import LZ4BlockError
    from . import dvpl

    def listing(path):
        try:
            entries = ET.fromstring(dvpl.read(game / path))
        except FileNotFoundError as error:
            raise VehicleCatalogError(path) from error
        except (OSError, ValueError, ET.ParseError, LZ4BlockError) as error:
            raise VehicleCatalogError(path, unreadable=True) from error
        if not len(entries) or any(not _NAME.fullmatch(entry.tag) for entry in entries):
            raise VehicleCatalogError(path, unreadable=True)
        return entries

    for nation in listing(_VEHICLES / 'common/nations.xml.dvpl'):
        country = _VEHICLES / nation.tag
        for vehicle in listing(country / 'list.xml.dvpl'):
            path = country / (vehicle.tag + '.xml.dvpl')
            try:
                info = (game / path).stat()
            except FileNotFoundError as error:
                raise VehicleCatalogError(path) from error
            except OSError as error:
                raise VehicleCatalogError(path, unreadable=True) from error
            if not stat.S_ISREG(info.st_mode) or info.st_size < dvpl.FOOTER.size:
                raise VehicleCatalogError(path, unreadable=True)


def lacks_client_resources(game):
    if not game:
        return False
    try:
        game = Path(game).expanduser()
        return (game/'wotblitz.exe').is_file() and not (game/'Data'/BASE_HEADER).is_file()
    except (OSError, RuntimeError):
        return False


def inspect_game(game):
    from . import dvpl

    game = Path(game).expanduser().resolve(strict=True)
    with (game / 'wotblitz.exe').open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    version = dvpl.read(game / 'Data/version.txt.dvpl').decode().strip()
    if digest != BUILD_SHA256 or version != VERSION:
        raise ValueError(f'Solbreaker requires compatible resource build {VERSION.split()[0]}')
    validate_vehicle_catalog(game)
    return dict(game=str(game), version=version, exe_sha256=digest)


def validate_snapshot(manifest):
    facts = inspect_game(manifest['game'])
    if (manifest['version'], manifest['exe_sha256']) != (facts['version'], facts['exe_sha256']):
        raise ValueError('Server resource build differs from its manifest')


def is_prepared_copy(manifest):
    return (manifest.get('resource_policy') == 'copy'
            and manifest.get('version') == VERSION and manifest.get('exe_sha256') == BUILD_SHA256
            and bool(manifest.get('client_exe_sha256')))


def is_prepared_linked_client(manifest):
    return (manifest.get('resource_policy') == 'links'
            and manifest.get('runtime') == 'linux-proton'
            and manifest.get('version') == VERSION and manifest.get('exe_sha256') == BUILD_SHA256
            and manifest.get('client_exe_sha256') == BUILD_SHA256)


def prepared_server_resources(lab, manifest):
    """Return the playable resource tree and the pristine source for map patches."""
    if sys.platform.startswith('linux') and is_prepared_linked_client(manifest):
        game = Path(inspect_game(lab/'client')['game'])
        return game, manifest.get('source_game', manifest['game'])
    game = copied_game(lab, manifest)
    return game, str(game)


def copied_game(lab, manifest, *, digest=None):
    """Verify the prepared copy before using it without the original game."""
    from . import dvpl
    from .resource_copy import resource_tree_facts

    if not is_prepared_copy(manifest):
        raise ValueError('Expected a full prepared copy of the compatible game')
    game = lab / 'client'
    executable = game / 'wotblitz.exe'
    resource_tree_facts(game)
    if digest is None:
        with executable.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    from .client_dll import has_dll
    if (executable.stat().st_nlink != 1 or (digest == BUILD_SHA256 and not has_dll(lab))
            or digest != manifest['client_exe_sha256']
            or dvpl.read(game / 'Data/version.txt.dvpl').decode().strip() != VERSION):
        raise ValueError('Клиент отличается от подготовленной копии')
    validate_vehicle_catalog(game)
    if not (game / 'Data/maps.yaml.dvpl').is_file():
        raise ValueError('The prepared client is missing its map catalog')
    return game
