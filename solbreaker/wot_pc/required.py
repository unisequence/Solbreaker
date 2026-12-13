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


@lru_cache(maxsize=1)
def branches():
    from .branches.czech_lt import CZECH_LT_BRANCH_SPECS, install_czech_lt_branch
    from .branches.france_ebr import EBR_BRANCH_SPECS, install_ebr_branch
    from .branches.uk_wheeled import UK_WHEELED_BRANCH_SPECS, install_uk_wheeled_branch
    from .branches.ussr_705a import USSR_705A_BRANCH_SPECS, install_ussr_705a_branch
    from .branches.ussr_double import USSR_DOUBLE_BRANCH_SPECS, install_ussr_double_branch

    return {
        'ebr': (EBR_BRANCH_SPECS, install_ebr_branch),
        'uk-wheeled': (UK_WHEELED_BRANCH_SPECS, install_uk_wheeled_branch),
        'ussr-705a': (USSR_705A_BRANCH_SPECS, install_ussr_705a_branch),
        'ussr-double': (USSR_DOUBLE_BRANCH_SPECS, install_ussr_double_branch),
        'czech-lt': (CZECH_LT_BRANCH_SPECS, install_czech_lt_branch),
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


def install_required(lab, *, packages=None, run_download=None, report=print, cancelled=lambda: False):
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
            from .depot import download_packages

            cache = lab/'runtime/wot-pc-cache'
            if cache.resolve() != cache:
                raise ValueError('Кеш пакетов WoT должен находиться внутри папки клиента.')
            report('Проверяем кеш пакетов WoT…')
            packages = download_packages(cache, run_command=run_download)
        else:
            packages = Path(packages).expanduser().resolve()
            if not packages.is_dir():
                raise ValueError('Укажи существующую папку ru/res/packages из установки World of Tanks.')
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


def package_cache_size(lab):
    """Return total size in bytes of the downloaded WoT PC package cache."""
    _, cache = _validated_package_cache(lab)
    if not cache.exists():
        return 0
    total = 0
    for path in cache.rglob('*'):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            total += path.stat().st_size
        except OSError:
            pass
    return total


def clear_package_cache(lab):
    """Remove <lab>/runtime/wot-pc-cache safely and return freed bytes."""
    lab, cache = _validated_package_cache(lab)
    with client_configuration_access(lab):
        require_executable_idle(lab / 'client' / 'wotblitz.exe')
        if not cache.exists():
            return 0
        if cache.is_symlink() or cache.resolve() != cache:
            raise ValueError('Кеш пакетов WoT должен находиться внутри папки клиента.')
        freed = package_cache_size(lab)
        shutil.rmtree(cache)
        return freed
