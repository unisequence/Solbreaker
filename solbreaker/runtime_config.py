"""Centralized typed runtime configuration for SOLBREAKER_* environment flags."""
from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Mapping


def env_flag(name: str, default: bool = False, *, env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    raw = source.get(name)
    if raw is None:
        return default
    return raw == '1'


def env_str(name: str, default: str = '', *, env: Mapping[str, str] | None = None) -> str:
    source = os.environ if env is None else env
    return source.get(name, default)


@dataclass(frozen=True)
class RuntimeConfig:
    """Typed snapshot of active SOLBREAKER_* runtime flags."""
    # Physics & simulation
    drive_trace: bool = False
    experimental_ground_impacts: bool = True
    disable_aim_hull_compensation: bool = False
    sim_backend: str = 'auto'
    sim_impacts: str = 'auto'
    # Server & arena ownership
    arena_owners: str = 'auto'
    max_arenas: str = ''
    owner_ipc: str = ''
    owner_input_batch: str = ''
    developer_mode: bool = False
    diagnostic_dir: str = ''
    map_cache_mib: str = ''
    map_prewarm: str = ''
    # Modes & gameplay
    time_stop: bool = False
    time_stop_rules: str = ''
    training_bot: str = ''
    recon_enabled: str = ''
    recon_server_test: bool = False
    sense_bots: str = ''
    sense_debug_perks: bool = False
    sense_item_demo: bool = False
    sense_media_demo: bool = False
    fish_always_finish: bool = False
    # Client / launcher
    dx11_shaders: bool = False
    no_dx11_hook: bool = False
    mines_lighting: str = 'day'
    create_account: str = ''
    x11_repeat_filter: str = ''

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> RuntimeConfig:
        source = os.environ if env is None else env
        return cls(
            drive_trace=env_flag('SOLBREAKER_DRIVE_TRACE', False, env=source),
            experimental_ground_impacts=env_flag('SOLBREAKER_EXPERIMENTAL_GROUND_IMPACTS', True, env=source),
            disable_aim_hull_compensation=env_flag('SOLBREAKER_DISABLE_AIM_HULL_COMPENSATION', False, env=source),
            sim_backend=env_str('SOLBREAKER_SIM_BACKEND', 'auto', env=source),
            sim_impacts=env_str('SOLBREAKER_SIM_IMPACTS', 'auto', env=source),
            arena_owners=env_str('SOLBREAKER_ARENA_OWNERS', 'auto', env=source),
            max_arenas=env_str('SOLBREAKER_MAX_ARENAS', '', env=source),
            owner_ipc=env_str('SOLBREAKER_OWNER_IPC', '', env=source),
            owner_input_batch=env_str('SOLBREAKER_OWNER_INPUT_BATCH', '', env=source),
            developer_mode=env_flag('SOLBREAKER_DEVELOPER_MODE', False, env=source),
            diagnostic_dir=env_str('SOLBREAKER_DIAGNOSTIC_DIR', '', env=source),
            map_cache_mib=env_str('SOLBREAKER_MAP_CACHE_MIB', '', env=source),
            map_prewarm=env_str('SOLBREAKER_MAP_PREWARM', '', env=source),
            time_stop=env_flag('SOLBREAKER_TIME_STOP', False, env=source),
            time_stop_rules=env_str('SOLBREAKER_TIME_STOP_RULES', '', env=source),
            training_bot=env_str('SOLBREAKER_TRAINING_BOT', '', env=source),
            recon_enabled=env_str('SOLBREAKER_RECON_ENABLED', '', env=source),
            recon_server_test=env_flag('SOLBREAKER_RECON_SERVER_TEST', False, env=source),
            sense_bots=env_str('SOLBREAKER_SENSE_BOTS', '', env=source),
            sense_debug_perks=env_flag('SOLBREAKER_SENSE_DEBUG_PERKS', False, env=source),
            sense_item_demo=env_flag('SOLBREAKER_SENSE_ITEM_DEMO', False, env=source),
            sense_media_demo=env_flag('SOLBREAKER_SENSE_MEDIA_DEMO', False, env=source),
            fish_always_finish=env_flag('SOLBREAKER_FISH_ALWAYS_FINISH', False, env=source),
            dx11_shaders=env_flag('SOLBREAKER_DX11_SHADERS', False, env=source),
            no_dx11_hook=env_flag('SOLBREAKER_NO_DX11_HOOK', False, env=source),
            mines_lighting=env_str('SOLBREAKER_MINES_LIGHTING', 'day', env=source),
            create_account=env_str('SOLBREAKER_CREATE_ACCOUNT', '', env=source),
            x11_repeat_filter=env_str('SOLBREAKER_X11_REPEAT_FILTER', '', env=source),
        )
