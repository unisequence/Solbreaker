"""Download the package families used by the importer from Steam's regional WoT depot."""
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from zipfile import is_zipfile

from ..steam_depot import bundled_downloader

APP = 1407200
PACKAGE_PATH = Path('ru/res/packages')
PACKAGE_SUBPATH = Path('res/packages')
PACKAGE_PREFIX_RE = r'(?:[a-z0-9_-]+/)?res/packages'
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


def _package_candidates(cache):
    candidates = []
    direct = cache / PACKAGE_SUBPATH
    if direct.exists() or direct.is_symlink():
        candidates.append(direct)
    if cache.is_dir():
        for entry in sorted(cache.iterdir()):
            if entry.name.startswith('.'):
                continue
            if entry.is_symlink():
                raise ValueError(f'Linked path in the WoT cache: {entry}')
            if entry.is_dir():
                sub = entry / PACKAGE_SUBPATH
                if sub.exists() or sub.is_symlink():
                    candidates.append(sub)
    return candidates


def _check_unlinked_packages(cache, packages):
    if packages.is_symlink() or packages.resolve() != packages:
        raise ValueError('The WoT cache may not use linked package directories')
    if packages.parent != cache and (packages.parent.is_symlink() or packages.parent.resolve() != packages.parent):
        raise ValueError('The WoT cache may not use linked package directories')
    if packages.is_dir():
        for path in packages.iterdir():
            if any(pattern.fullmatch(path.name) for pattern in PACKAGE_GROUPS.values()):
                if path.resolve() != path or (path.is_file() and path.stat().st_nlink != 1):
                    raise ValueError(f'Linked path in the WoT cache: {path}')


def download_packages(cache, *, downloader=None, run_command=None):
    """Let Steam select the account's regional depot and validate cached chunks."""
    cache = Path(cache).expanduser().resolve()
    executable = downloader or bundled_downloader()
    if not executable:
        raise ValueError('DepotDownloader not found. Use a launcher package that includes it.')

    # Validation can overwrite existing files in the download cache.
    meta = cache / '.DepotDownloader'
    if meta.resolve() != meta or (meta.is_file() and meta.stat().st_nlink != 1):
        raise ValueError(f'Linked path in the WoT cache: {meta}')
    for candidate in _package_candidates(cache):
        _check_unlinked_packages(cache, candidate)

    cache.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='solbreaker-wot-pc-') as temporary:
        filelist = Path(temporary) / 'files.txt'
        filelist.write_text(''.join(f'regex:^{PACKAGE_PREFIX_RE}/{pattern.pattern}$\n'
                                    for pattern in PACKAGE_GROUPS.values()), encoding='ascii')
        argv = [str(executable), '-app', str(APP),
                '-filelist', str(filelist), '-dir', str(cache), '-os', 'windows', '-qr', '-validate']
        code = (run_command(argv) if run_command is not None
                else subprocess.run(argv, cwd=temporary, check=False).returncode)
    if code:
        raise ValueError(f'DepotDownloader exited with code {code}')

    candidates = _package_candidates(cache)
    best_missing = list(PACKAGE_GROUPS)
    for candidate in candidates:
        _check_unlinked_packages(cache, candidate)
        invalid = _groups_with_missing_packages(candidate)
        if not invalid:
            return candidate
        if len(invalid) < len(best_missing):
            best_missing = invalid
    raise ValueError('Missing or damaged WoT package families: ' + ', '.join(best_missing))
