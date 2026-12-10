"""Download the pinned WoT PC package subset through Steam."""
import hashlib
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..steam_depot import bundled_downloader

APP = 1407200
DEPOT = 1407580
MANIFEST = 4034971242129270641
PACKAGE_PATH = Path("ru/res/packages")
PACKAGES = {
    'audioww-part1.pkg': (1696152516, 'ac1d2057af83dbbfa95e9cfb0bf59006e9bb53bc'),
    'audioww-part2.pkg': (1056147918, '8dbe8f6433ddc029f9b57d5dcdfe44d37338a297'),
    'audioww-part3.pkg': (1248717362, 'd6946730d988c6802ff203f7ec94ed065c33fb94'),
    'scripts.pkg': (164551035, '8077dff1a03b038a97be1051a74f66861b012ee8'),
    'vehicles_level_06-part1.pkg': (874751690, '1c2bd663ff785cb0e8f90ecbcda54fb38d20b333'),
    'vehicles_level_06-part2.pkg': (823286561, 'bb376b96e51c7436a5ca0e8f453b62b9f6f444dd'),
    'vehicles_level_07-part1.pkg': (811939140, 'a201f6791c0769d0337cc372528501df22b304a5'),
    'vehicles_level_07-part2.pkg': (786284504, '671c0bdab98aa3d11a96d8c0ce27bd56ab9d8434'),
    'vehicles_level_08-part1.pkg': (1233865576, '81850bcc89e3f115ce6bb56f74aaef14de1edced'),
    'vehicles_level_08-part2.pkg': (1319057823, '3a94410a84be529c0dad2f42bd9f7639bec8dd16'),
    'vehicles_level_08-part3.pkg': (1323569215, 'd2ebfb4de8ee74849bdbf32fb2de9d2534ec3dea'),
    'vehicles_level_08-part4.pkg': (1253822866, 'ebff97545fcbfb03df477b240f1674f4ae1e8708'),
    'vehicles_level_09-part1.pkg': (1340143716, 'a2c261000482102cfee7588f213ec82963aace4e'),
    'vehicles_level_09-part2.pkg': (1307314982, '36fdc5edb75ce48f714c660bad9095d534794528'),
    'vehicles_level_09-part3.pkg': (1321127511, '5d4e508987587448fc72daf297a2fda0dd9e3eed'),
    'vehicles_level_10-part1.pkg': (1784663840, '908f0092bd4bcb03053a26081f3985b718d8b57f'),
    'vehicles_level_10-part2.pkg': (1715536597, '1dd5d904e5e1adc6c9ca644e5f2847a9536cdbfd'),
    'vehicles_level_10-part3.pkg': (1759980935, '9859de9144d6a2ee426be540a723c9647949219b'),
}


def _matches(path, expected):
    size, sha1 = expected
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
        return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha1').hexdigest() == sha1


def download_packages(cache, *, downloader=None):
    """Reuse verified packages and let DepotDownloader fetch the rest via QR."""
    cache = Path(cache).expanduser().resolve()
    packages = cache / PACKAGE_PATH
    if packages.resolve() != packages:
        raise ValueError('The WoT PC cache may not use linked package directories')
    missing = [name for name, expected in PACKAGES.items()
               if not _matches(packages / name, expected)]
    if not missing:
        return packages

    executable = downloader or bundled_downloader()
    if not executable:
        raise ValueError('DepotDownloader not found. Use the bundled Windows launcher package.')
    # Never let the downloader write through a link in its cache.
    for name in (*missing, '.DepotDownloader'):
        for target in (packages / name, cache / name):
            if target.resolve() != target:
                raise ValueError(f'Linked path in the WoT PC cache: {target}')
    cache.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='solbreaker-wot-pc-') as temporary:
        filelist = Path(temporary) / 'files.txt'
        filelist.write_text(''.join(f'{PACKAGE_PATH.as_posix()}/{name}\n' for name in missing),
                            encoding='ascii')
        result = subprocess.run(
            [str(executable), '-app', str(APP), '-depot', str(DEPOT),
             '-manifest', str(MANIFEST), '-filelist', str(filelist),
             '-dir', str(cache), '-qr'], check=False,
        )
    if result.returncode:
        raise ValueError(f'DepotDownloader exited with code {result.returncode}')
    invalid = [name for name in missing if not _matches(packages / name, PACKAGES[name])]
    if invalid:
        raise ValueError('Steam packages missing or different from the pinned manifest: '
                         + ', '.join(invalid))
    return packages
