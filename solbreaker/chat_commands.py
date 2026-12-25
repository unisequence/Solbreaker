"""Battle chat slash commands and hashed secret codes for sandbox/editor sessions."""
from __future__ import annotations

import hashlib
import logging
import re

from . import sandbox

LOG = logging.getLogger(__name__)

MAX_COMMAND_BYTES = 500

# Russian ЙЦУКЕН -> English QWERTY layout normalization for secret codes.
_RU_TO_EN = str.maketrans(
    "йцукенгшщзхъфывапролджэячсмитьбюё",
    "qwertyuiop[]asdfghjkl;'zxcvbnm,.`",
)
_WHITESPACE = re.compile(r'\s+')
_SAFE_TOKEN = re.compile(r'^[A-Za-z0-9_.\-]+$')

HELP_TEXT = (
    'Команды: /help, /god [on|off], /heal, /tank <name>, '
    '/ai <off|easy|normal|hard|unicum> [all], /border, /timestop, '
    '/stats <name> <0..100> | /stats reset'
)


def normalize_secret(text: str) -> str:
    """Normalize case, whitespace, and RU/EN keyboard layout before hashing."""
    collapsed = _WHITESPACE.sub(' ', text.strip().lower())
    return collapsed.translate(_RU_TO_EN)


def secret_hash(text: str) -> str:
    return hashlib.sha256(normalize_secret(text).encode('utf-8')).hexdigest()


def _secret_full_restore(arena, account_id: int) -> None:
    vehicle = arena.vehicle_for(account_id)
    if vehicle is None or not vehicle.alive:
        return
    arena._stop_fire(vehicle, arena.simulation_time, 'extinguished')
    arena._repair_tracks(vehicle, arena.simulation_time)
    arena._heal_crew(vehicle, arena.simulation_time)
    if vehicle.health < vehicle.max_health:
        vehicle.health = vehicle.max_health
        arena.emit('sandbox_restore_hp', vehicle.entity_id, health=vehicle.health)


def _secret_turbo(arena, account_id: int) -> None:
    vehicle = arena.vehicle_for(account_id)
    if vehicle is None or not vehicle.alive or not arena.sandbox_enabled:
        return
    arena._set_sandbox_stat(vehicle, sandbox.STAT_BOOST, 100)
    arena._set_sandbox_stat(vehicle, sandbox.STAT_RELOAD, 100)


def _secret_god(arena, account_id: int) -> None:
    vehicle = arena.vehicle_for(account_id)
    if vehicle is None or not vehicle.alive or not arena.sandbox_enabled:
        return
    vehicle.sandbox_god_mode = not vehicle.sandbox_god_mode
    if vehicle.sandbox_god_mode:
        _secret_full_restore(arena, account_id)


# Only SHA-256 digests of normalized phrases are stored in code.
SECRET_HANDLERS = {
    '19f27dc23274e54f258a0826b71d68b7c08e59d193f7cc64d02960d0b2d43a6d': _secret_full_restore,
    '2b9b24e0706f554aa2b453e97126e4147a078177d96f9d292856bc13f22b3f16': _secret_turbo,
    '8d9c0f38a02770016797791b7c951990f45e162e49711124f205753d21750853': _secret_god,
}


def is_secret_code(text: str) -> bool:
    if not text or text.lstrip().startswith('/'):
        return False
    return secret_hash(text) in SECRET_HANDLERS


def is_command_or_secret(text: str) -> bool:
    stripped = text.strip()
    return stripped.startswith('/') or is_secret_code(stripped)


def _cmd_help(arena, account_id: int, args: list[str]) -> str:
    return HELP_TEXT


def _cmd_god(arena, account_id: int, args: list[str]) -> str:
    if not arena.sandbox_enabled:
        return 'Песочница отключена.'
    vehicle = arena.vehicle_for(account_id)
    if vehicle is None or not vehicle.alive:
        return 'Танк недоступен.'
    if not args:
        enabled = not vehicle.sandbox_god_mode
    elif len(args) == 1 and args[0].lower() in ('on', 'off', '1', '0'):
        enabled = args[0].lower() in ('on', '1')
    else:
        return 'Использование: /god [on|off]'
    vehicle.sandbox_god_mode = enabled
    if enabled:
        _secret_full_restore(arena, account_id)
    return 'Бессмертие включено.' if enabled else 'Бессмертие выключено.'


def _cmd_heal(arena, account_id: int, args: list[str]) -> str:
    if not arena.sandbox_enabled:
        return 'Песочница отключена.'
    vehicle = arena.vehicle_for(account_id)
    if vehicle is None or not vehicle.alive:
        return 'Танк недоступен.'
    _secret_full_restore(arena, account_id)
    return 'Прочность и модули восстановлены.'


def _cmd_tank(arena, account_id: int, args: list[str]) -> str:
    if not args:
        return 'Использование: /tank <имя>'
    query = ' '.join(args).strip()
    if not query or '/' in query or '\\' in query or '..' in query:
        return 'Некорректное имя танка.'
    if arena.practice_game is None or arena.world is None:
        return 'Выбор мишени недоступен.'
    from .practice_catalog import load_catalog
    catalog = load_catalog(arena.practice_game)
    needle = query.casefold()
    match = None
    for entry in catalog:
        if entry.name.casefold() == needle or entry.title.casefold() == needle:
            match = entry
            break
    if match is None:
        return f'Танк не найден: {query!r}'
    arena._pick_practice_target(arena.vehicle_for(account_id), match.ident)
    return f'Выбрана мишень: {match.title}'


def _cmd_ai(arena, account_id: int, args: list[str]) -> str:
    if not (1 <= len(args) <= 2):
        return 'Использование: /ai <off|easy|normal|hard|unicum> [all]'
    level_key = args[0].lower()
    difficulty = None if level_key == 'off' else level_key
    if (False, difficulty) not in sandbox.AI_SELECTIONS:
        return 'Уровень AI: off, easy, normal, hard или unicum.'
    apply_all = False
    if len(args) == 2:
        if args[1].lower() != 'all':
            return 'Второй аргумент может быть только all.'
        apply_all = True
    if not sandbox.target_ai_available(arena, account_id) or arena.world is None:
        return 'Управление AI недоступно.'
    encoded = sandbox.AI_SELECTIONS.index((apply_all, difficulty))
    arena._set_enemy_ai(arena.vehicle_for(account_id), encoded)
    scope = 'для всех целей' if apply_all else 'для цели'
    return f'AI {scope}: {level_key}.'


def _cmd_border(arena, account_id: int, args: list[str]) -> str:
    if not arena.sandbox_enabled or arena.world is None:
        return 'Границы карты недоступны.'
    vehicle = arena.vehicle_for(account_id)
    arena._toggle_map_border(vehicle)
    opened = vehicle.entity_id in arena.world.open_map_borders
    return 'Граница карты открыта.' if opened else 'Граница карты закрыта.'


def _cmd_timestop(arena, account_id: int, args: list[str]) -> str:
    timeline = getattr(arena, 'time_stop', None)
    if timeline is None or not getattr(arena, 'time_stop_enabled', False):
        return 'Остановка времени недоступна.'
    timeline.toggle(account_id)
    return 'Остановка времени переключена.'


def _cmd_stats(arena, account_id: int, args: list[str]) -> str:
    if not arena.sandbox_enabled:
        return 'Песочница отключена.'
    vehicle = arena.vehicle_for(account_id)
    if vehicle is None or not vehicle.alive:
        return 'Танк недоступен.'
    if len(args) == 1 and args[0].lower() == 'reset':
        for index in range(len(sandbox.TANK_STAT_NAMES)):
            arena._set_sandbox_stat(vehicle, index, 0)
        return 'Модификаторы танка сброшены.'
    if len(args) != 2 or not _SAFE_TOKEN.match(args[0]):
        return 'Использование: /stats <name> <0..100> | /stats reset'
    stat_map = {name.lower(): idx for idx, name in enumerate(sandbox.TANK_STAT_NAMES)}
    key = args[0].lower()
    if key not in stat_map:
        return 'Параметры: ' + ', '.join(n.lower() for n in sandbox.TANK_STAT_NAMES)
    try:
        percent = int(args[1])
    except ValueError:
        return 'Значение должно быть целым от 0 до 100.'
    if not 0 <= percent <= 100:
        return 'Значение должно быть от 0 до 100.'
    arena._set_sandbox_stat(vehicle, stat_map[key], percent)
    return f'{sandbox.TANK_STAT_NAMES[stat_map[key]]}: {percent}%.'


SLASH_HANDLERS = {
    'help': _cmd_help,
    'god': _cmd_god,
    'heal': _cmd_heal,
    'tank': _cmd_tank,
    'ai': _cmd_ai,
    'border': _cmd_border,
    'timestop': _cmd_timestop,
    'stats': _cmd_stats,
}


def execute(arena, account_id: int, text: str) -> str | None:
    """Execute a slash command or secret code for account_id.

    Returns a system reply for the author, or None when silent (e.g. PvP rooms
    where scenario_editor_allowed is False).
    """
    stripped = text.strip()
    if not stripped or len(stripped.encode('utf-8')) > MAX_COMMAND_BYTES:
        return None
    if not arena.scenario_editor_allowed(account_id):
        LOG.debug('Ignored chat command without permission: account=%d text=%r', account_id, stripped)
        return None
    if stripped.startswith('/'):
        parts = stripped[1:].split()
        if not parts:
            return None
        name = parts[0].lower()
        handler = SLASH_HANDLERS.get(name)
        LOG.info('Battle chat command: account=%d command=%r', account_id, stripped)
        if handler is None:
            return f'Неизвестная команда: /{name}. Напиши /help.'
        return handler(arena, account_id, parts[1:])
    digest = secret_hash(stripped)
    handler = SECRET_HANDLERS.get(digest)
    if handler is not None:
        LOG.info('Secret code activated: account=%d hash=%r', account_id, digest[:12])
        handler(arena, account_id)
        return 'Чит активирован'
    return None
