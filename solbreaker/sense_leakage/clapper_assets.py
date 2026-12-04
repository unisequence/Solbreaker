"""Install Portable Problems resources alongside the pinned native client."""
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile

from .. import dvpl
from ..connection import atomic_write, ensure_lab
from ..platform_io import private_lock
from . import attachment_assets, custom_audio, vfx_assets
from .clapper import BANK, DUST, FLASH, MODEL, RING, SPARK, STAR

_ASSETS = Path(__file__).resolve().parents[1] / 'assets'
_ICON_ATLAS = 'clapper-icon.packed.webp'
_ICON_DESCRIPTOR = f'1\n{_ICON_ATLAS}\n96 96\n1\n0 0 96 96 0 0 0 frame0\n'


@lru_cache(maxsize=1)
def _resources():
    models = {}
    with ZipFile(_ASSETS/'sense-clapper.zip') as archive:
        for ident in (MODEL, SPARK, FLASH, RING, DUST, STAR):
            models[ident] = tuple(dvpl.decode(archive.read(
                f'Data/{attachment_assets.DIRECTORY}/{ident}.{suffix}.dvpl'))
                for suffix in ('sc2', 'scg'))
        bank = custom_audio.read_bank(archive.read(f'Data/{custom_audio.DIRECTORY}/{BANK}.bnk'))
    icons = {
        f'{_ICON_ATLAS}.dvpl': dvpl.encode((_ASSETS/_ICON_ATLAS).read_bytes()),
        'icon.txt.dvpl': dvpl.encode(_ICON_DESCRIPTOR.encode()),
    }
    return models, bank, icons


def install(lab):
    lab, _ = ensure_lab(lab)
    models, bank, icons = _resources()
    vfx_assets.install(lab, models)
    custom_audio.install_banks(lab, (bank,))
    directory = lab/'client'/'Data'/'SolbreakerClapper'
    with private_lock(lab/'private', 'proving-ground.lock'):
        directory.mkdir(exist_ok=True)
        if directory.resolve(strict=True) != directory:
            raise ValueError('Portable Problems requires a private icon directory')
        for name, payload in icons.items():
            path = directory/name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != payload:
                atomic_write(path, payload)
