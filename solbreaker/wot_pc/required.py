"""Install and check the client assets required by the WoT PC vehicle roster."""
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree

from lz4.block import LZ4BlockError

from .. import dvpl
from ..client_lock import client_configuration_access
from ..connection import ensure_lab
from ..platform_runtime import require_executable_idle

REQUIRED_MESSAGE = 'Для запуска игры установи танки из ББ.'


@lru_cache(maxsize=1)
def branches():
    from .branches.france_ebr import EBR_BRANCH_SPECS, install_ebr_branch
    from .branches.uk_wheeled import UK_WHEELED_BRANCH_SPECS, install_uk_wheeled_branch
    from .branches.ussr_705a import USSR_705A_BRANCH_SPECS, install_ussr_705a_branch
    from .branches.ussr_double import USSR_DOUBLE_BRANCH_SPECS, install_ussr_double_branch

    return {
        'ebr': (EBR_BRANCH_SPECS, install_ebr_branch),
        'uk-wheeled': (UK_WHEELED_BRANCH_SPECS, install_uk_wheeled_branch),
        'ussr-705a': (USSR_705A_BRANCH_SPECS, install_ussr_705a_branch),
        'ussr-double': (USSR_DOUBLE_BRANCH_SPECS, install_ussr_double_branch),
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


def assets_ready(lab):
    """Recognize existing complete installs and catch absent or truncated assets."""
    data = Path(lab)/'client/Data'
    specs = [spec for specs, _ in branches().values() for spec in specs.values()]
    try:
        roster = {
            nation: {entry.tag: entry.findtext('id', '').strip() for entry in ElementTree.fromstring(
                dvpl.read(data/f'XML/item_defs/vehicles/{nation}/list.xml.dvpl'))}
            for nation in {spec.nation for spec in specs}
        }
        return all(
            roster[spec.nation].get(spec.tag) == str(spec.vehicle_id)
            and all((data/name).is_file() and (data/name).stat().st_size > dvpl.FOOTER.size
                    for name in _vehicle_files(spec))
            for spec in specs
        )
    except (OSError, ValueError, ElementTree.ParseError, LZ4BlockError):
        return False


def install_required(lab, *, packages=None, run_download=None, report=print, cancelled=lambda: False):
    """Finish the shared asset prerequisite before handing control back to Play."""
    lab = Path(lab).expanduser().resolve(strict=True)
    with client_configuration_access(lab):
        lab, _ = ensure_lab(lab)
        client = lab/'client'
        require_executable_idle(client/'wotblitz.exe')
        if assets_ready(lab):
            return
        if packages is None:
            from .depot import download_packages

            cache = lab/'runtime/wot-pc-cache'
            if cache.resolve() != cache:
                raise ValueError('Кеш пакетов ББ должен находиться внутри папки клиента.')
            report('Проверяем кеш пакетов ББ…')
            packages = download_packages(cache, run_command=run_download)
        else:
            packages = Path(packages).expanduser().resolve()
            if not packages.is_dir():
                raise ValueError('Укажи существующую папку ru/res/packages из установки ББ.')
        for key, (specs, installer) in branches().items():
            if cancelled():
                raise InterruptedError('Установка остановлена.')
            report(f'Устанавливаем танки ББ — {key}…')
            installed = installer(packages, client)
            if {item['tag'] for item in installed} != set(specs):
                raise ValueError(f'В пакетах ББ отсутствуют танки ветки {key}.')
        if not assets_ready(lab):
            raise ValueError('Установка танков ББ не завершена. Повтори попытку.')
