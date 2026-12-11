"""Download the package families used by the importer from Steam's public depot."""
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from zipfile import is_zipfile

from ..steam_depot import bundled_downloader

APP = 1407200
DEPOT = 1407580
PACKAGE_PATH = Path('ru/res/packages')
PACKAGE_GROUPS = {
    'scripts': re.compile(r'scripts\.pkg', re.IGNORECASE),
    'audioww': re.compile(r'audioww(?:-part\d+)?\.pkg', re.IGNORECASE),
    **{f'vehicles_level_{level:02d}': re.compile(
        rf'vehicles_level_{level:02d}(?:-part\d+)?\.pkg', re.IGNORECASE)
       for level in range(6, 11)},
}


def _groups_with_missing_packages(packages):
    files = list(packages.iterdir()) if packages.is_dir() else []
    invalid = []
    for group, pattern in PACKAGE_GROUPS.items():
        matches = [path for path in files if pattern.fullmatch(path.name)]
        if not matches or not all(path.is_file() and is_zipfile(path) for path in matches):
            invalid.append(group)
    return invalid


def download_packages(cache, *, downloader=None, run_command=None):
    """Let Steam select the current manifest and validate cached chunks."""
    cache = Path(cache).expanduser().resolve()
    packages = cache / PACKAGE_PATH
    if packages.resolve() != packages:
        raise ValueError('The WoT PC cache may not use linked package directories')
    executable = downloader or bundled_downloader()
    if not executable:
        raise ValueError('DepotDownloader not found. Use a launcher package that includes it.')

    # Validation can overwrite existing files in the download cache.
    paths = [cache/'.DepotDownloader']
    if packages.is_dir():
        paths.extend(path for path in packages.iterdir()
                     if any(pattern.fullmatch(path.name) for pattern in PACKAGE_GROUPS.values()))
    for path in paths:
        if path.resolve() != path or (path.is_file() and path.stat().st_nlink != 1):
            raise ValueError(f'Linked path in the WoT PC cache: {path}')
    cache.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='solbreaker-wot-pc-') as temporary:
        filelist = Path(temporary) / 'files.txt'
        filelist.write_text(''.join(f'regex:^{PACKAGE_PATH.as_posix()}/{pattern.pattern}$\n'
                                    for pattern in PACKAGE_GROUPS.values()), encoding='ascii')
        argv = [str(executable), '-app', str(APP), '-depot', str(DEPOT),
                '-filelist', str(filelist), '-dir', str(cache), '-os', 'windows', '-qr', '-validate']
        code = (run_command(argv) if run_command is not None
                else subprocess.run(argv, cwd=temporary, check=False).returncode)
    if code:
        raise ValueError(f'DepotDownloader exited with code {code}')
    invalid = _groups_with_missing_packages(packages)
    if invalid:
        raise ValueError('Missing or damaged WoT PC package families: ' + ', '.join(invalid))
    return packages
