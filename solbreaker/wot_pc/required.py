"""Install and check the client assets required by the WoT PC vehicle roster."""
from functools import lru_cache
from pathlib import Path
import shutil
from xml.etree import ElementTree

from lz4.block import LZ4BlockError

from .. import dvpl
from ..client_lock import client_configuration_access
from ..connection import ensure_lab
from ..platform_runtime import require_executable_idle

REQUIRED_MESSAGE = 'Для запуска игры установи танки World of Tanks.'
REQUIRED_CACHE_BYTES = 22 * 1024 ** 3
CACHE_POINTER = 'private/wot-pc-cache-dir.txt'
CUSTOM_CACHE_SUBDIR = 'solbreaker-wot-pc-cache'
CUSTOM_CACHE_MARKER = '.solbreaker-wot-cache'


@lru_cache(maxsize=1)
def branches():
    from .branches.czech_lt import CZECH_LT_BRANCH_SPECS, install_czech_lt_branch
    from .branches.france_ebr import EBR_BRANCH_SPECS, install_ebr_branch
    from .branches.sweden_td import SWEDEN_TD_BRANCH_SPECS, install_sweden_td_branch
    from .branches.uk_wheeled import UK_WHEELED_BRANCH_SPECS, install_uk_wheeled_branch
    from .branches.ussr_705a import USSR_705A_BRANCH_SPECS, install_ussr_705a_branch
    from .branches.ussr_double import USSR_DOUBLE_BRANCH_SPECS, install_ussr_double_branch

    return {
        'ebr': (EBR_BRANCH_SPECS, install_ebr_branch),
        'uk-wheeled': (UK_WHEELED_BRANCH_SPECS, install_uk_wheeled_branch),
        'ussr-705a': (USSR_705A_BRANCH_SPECS, install_ussr_705a_branch),
        'ussr-double': (USSR_DOUBLE_BRANCH_SPECS, install_ussr_double_branch),
        'czech-lt': (CZECH_LT_BRANCH_SPECS, install_czech_lt_branch),
        'sweden-td': (SWEDEN_TD_BRANCH_SPECS, install_sweden_td_branch),
    }


def _vehicle_files(spec):
    nation, tag = spec.nation, spec.tag
    model = f'3d/Tanks/{spec.nation_dir}/{tag}'
    collision = f'3d/Tanks/CollisionMeshes/{nation}-{tag}'
    icon = f'{nation}-{tag}.packed.webp.dvpl'
    return (
        f'XML/item_defs/vehicles/{nation}/{tag}.xml.dvpl',
        f'3d/Tanks/Parameters/{nation}/{tag}.yaml.dvpl',
        f'{model}.sc2.dvpl', f'{model}.scg.dvpl',
        f'{collision}.sc2.dvpl', f'{collision}.scg.dvpl',
        f'Gfx/UI/BigTankIcons/{icon}', f'Gfx/UI/BattleScreenHUD/SmallTankIcons/{icon}',
    )


def _missing_vehicles(data, specs):
    roster = {}
    for nation in {spec.nation for spec in specs}:
        try:
            listing = ElementTree.fromstring(dvpl.read(data/f'XML/item_defs/vehicles/{nation}/list.xml.dvpl'))
            roster[nation] = {entry.tag: entry.findtext('id', '').strip() for entry in listing}
        except (OSError, ValueError, ElementTree.ParseError, LZ4BlockError):
            roster[nation] = {}
    missing = set()
    for spec in specs:
        try:
            installed = (roster[spec.nation].get(spec.tag) == str(spec.vehicle_id)
                         and all((data/name).stat().st_size > dvpl.FOOTER.size
                                 and (data/name).is_file() for name in _vehicle_files(spec)))
            if installed and (subnation := getattr(spec, 'subnation', None)):
                vehicle = ElementTree.fromstring(dvpl.read(data / _vehicle_files(spec)[0]))
                installed = vehicle.findtext('subnation') == subnation
        except (OSError, ValueError, ElementTree.ParseError, LZ4BlockError):
            installed = False
        if not installed:
            missing.add(spec.tag)
    return missing


def assets_ready(lab):
    """Recognize existing complete installs and catch absent or truncated assets."""
    specs = [spec for specs, _ in branches().values() for spec in specs.values()]
    return not _missing_vehicles(Path(lab)/'client/Data', specs)


def _reject_symlink_ancestors(path):
    probe = Path(path).expanduser()
    for part in (probe, *probe.parents):
        if part.is_symlink():
            raise ValueError('Папка кеша WoT не может содержать символические ссылки.')


def _resolve_custom_cache(path):
    raw = Path(path).expanduser()
    _reject_symlink_ancestors(raw)
    if not raw.is_absolute():
        raise ValueError('Укажи полный путь к папке загрузки WoT.')
    resolved = raw.resolve()
    if resolved.name not in (CUSTOM_CACHE_SUBDIR, 'wot-pc-cache'):
        resolved = resolved / CUSTOM_CACHE_SUBDIR
        if resolved.is_symlink():
            raise ValueError('Папка кеша WoT не может содержать символические ссылки.')
    return resolved


def disk_free_bytes(path):
    """Return free bytes on the filesystem containing path (or its nearest existing parent)."""
    probe = Path(path).expanduser()
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return None


def _dir_size(path):
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob('*'):
        if item.is_symlink() or not item.is_file():
            continue
        try:
            total += item.stat().st_size
        except OSError:
            pass
    return total


def current_cache_dir(lab):
    """Return the active WoT PC package cache path (custom if configured, else default)."""
    lab_path = Path(lab).expanduser().resolve()
    pointer = lab_path / CACHE_POINTER
    if pointer.is_file() and not pointer.is_symlink():
        try:
            raw = pointer.read_text(encoding='utf-8').strip()
            if raw:
                return _resolve_custom_cache(raw)
        except (OSError, ValueError):
            pass
    return lab_path / 'runtime' / 'wot-pc-cache'


def install_required(lab, *, packages=None, cache_dir=None, run_download=None,
                     report=print, cancelled=lambda: False, check_disk_space=True):
    """Finish the shared asset prerequisite before handing control back to Play."""
    lab = Path(lab).expanduser().resolve(strict=True)
    with client_configuration_access(lab):
        lab, _ = ensure_lab(lab)
        client = lab/'client'
        require_executable_idle(client/'wotblitz.exe')
        registry = branches()
        missing = _missing_vehicles(client/'Data', [spec for specs, _ in registry.values()
                                                     for spec in specs.values()])
        if not missing:
            return
        if packages is None:
            from .depot import download_packages, find_cached_packages

            default_cache = lab/'runtime/wot-pc-cache'
            pointer = lab / CACHE_POINTER
            if cache_dir is not None:
                cache = _resolve_custom_cache(cache_dir)
                if cache == default_cache:
                    if default_cache.resolve() != default_cache:
                        raise ValueError('Кеш пакетов WoT должен находиться внутри папки клиента.')
                    pointer.unlink(missing_ok=True)
                else:
                    cache.mkdir(parents=True, exist_ok=True)
                    (cache / CUSTOM_CACHE_MARKER).write_text('solbreaker-wot-pc-cache\n', encoding='ascii')
                    pointer.parent.mkdir(parents=True, exist_ok=True)
                    pointer.write_text(str(cache) + '\n', encoding='utf-8')
            else:
                cache = current_cache_dir(lab)
                if cache == default_cache and cache.resolve() != cache:
                    raise ValueError('Кеш пакетов WoT должен находиться внутри папки клиента.')
            cached_packages = find_cached_packages(cache)
            if cached_packages is not None:
                report('Используем готовый кеш пакетов WoT…')
                packages = cached_packages
            else:
                if check_disk_space:
                    free = disk_free_bytes(cache)
                    existing = _dir_size(cache)
                    needed = max(0, REQUIRED_CACHE_BYTES - existing)
                    if free is not None and free < needed:
                        free_gib = free / (1024 ** 3)
                        need_gib = needed / (1024 ** 3)
                        raise ValueError(
                            f'Недостаточно места на диске ({free_gib:.1f} ГиБ свободно, нужно ~{need_gib:.1f} ГиБ). '
                            'Выбери другую папку загрузки.'
                        )
                report('Проверяем кеш пакетов WoT…')
                packages = download_packages(cache, run_command=run_download)
        else:
            from .depot import resolve_packages_dir

            packages = resolve_packages_dir(packages)
            if not packages.is_dir():
                raise ValueError('Укажи существующую папку res/packages из установки World of Tanks.')
        for key, (specs, installer) in registry.items():
            selected = [tag for tag in specs if tag in missing]
            if not selected:
                continue
            if cancelled():
                raise InterruptedError('Установка остановлена.')
            report(f'Устанавливаем танки WoT — {key}…')
            installed = installer(packages, client, tanks=selected)
            if {item['tag'] for item in installed} != set(selected):
                raise ValueError(f'В пакетах WoT отсутствуют танки ветки {key}.')
        if not assets_ready(lab):
            raise ValueError('Установка танков World of Tanks не завершена. Повтори попытку.')


def _validated_package_cache(lab):
    lab = Path(lab).expanduser().resolve(strict=True)
    runtime = lab / 'runtime'
    cache = runtime / 'wot-pc-cache'
    if runtime.is_symlink() or cache.is_symlink():
        raise ValueError('Кеш пакетов WoT должен находиться внутри папки клиента.')
    if cache.exists() and cache.resolve() != cache:
        raise ValueError('Кеш пакетов WoT должен находиться внутри папки клиента.')
    return lab, cache


def _custom_package_cache(lab):
    pointer = lab / CACHE_POINTER
    if not pointer.is_file() or pointer.is_symlink():
        return None
    raw = pointer.read_text(encoding='utf-8').strip()
    if not raw:
        return None
    cache = _resolve_custom_cache(raw)
    if cache == lab / 'runtime' / 'wot-pc-cache':
        return None
    if not cache.exists() or not (cache / CUSTOM_CACHE_MARKER).is_file():
        return None
    return cache


def package_cache_size(lab):
    """Return total size in bytes of the downloaded WoT PC package cache."""
    lab, default_cache = _validated_package_cache(lab)
    total = _dir_size(default_cache)
    custom = _custom_package_cache(lab)
    if custom is not None:
        total += _dir_size(custom)
    return total


def clear_package_cache(lab):
    """Remove WoT PC package cache safely (default and custom) and return freed bytes."""
    lab, default_cache = _validated_package_cache(lab)
    with client_configuration_access(lab):
        require_executable_idle(lab / 'client' / 'wotblitz.exe')
        freed = 0
        if default_cache.exists():
            if default_cache.is_symlink() or default_cache.resolve() != default_cache:
                raise ValueError('Кеш пакетов WoT должен находиться внутри папки клиента.')
            freed += _dir_size(default_cache)
            shutil.rmtree(default_cache)
        custom = _custom_package_cache(lab)
        if custom is not None and custom.exists():
            freed += _dir_size(custom)
            shutil.rmtree(custom)
        (lab / CACHE_POINTER).unlink(missing_ok=True)
        return freed
