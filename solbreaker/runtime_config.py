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


def pop_update_result() -> str:
    """Consume the one-shot updater handoff status passed to the relaunched GUI."""
    return os.environ.pop('SOLBREAKER_UPDATE_RESULT', '')


@dataclass(frozen=True)
class RuntimeConfig:
    """Typed snapshot of active SOLBREAKER_* runtime flags."""
    # Physics & simulation
    physics_core: str = 'unified'
    drive_trace: bool = False
    experimental_ground_impacts: bool = True
    sim_backend: str = 'auto'
    sim_impacts: str = 'python'
    sim_workers: str = 'auto'
    # Server & arena ownership
    arena_owners: str = '0'
    max_arenas: str = '0'
    owner_ipc: str = 'queue'
    owner_input_batch: str = '1'
    developer_mode: bool = False
    diagnostic_dir: str = ''
    map_cache_mib: str = '1024'
    map_prewarm: str = '1'
    # Modes & gameplay
    time_stop: bool = False
    time_stop_rules: str = ''
    training_bot: str = ''
    recon_enabled: str = ''
    recon_server_test: bool = False
    sense_bots: str = '1'
    sense_debug_perks: str = ''
    sense_item_demo: bool = False
    sense_media_demo: bool = False
    fish_always_finish: bool = False
    # Client / launcher / tooling
    dx11_shaders: bool = False
    no_dx11_hook: bool = False
    mines_lighting: str = 'day'
    benchmark_api_url: str = ''
    release_launcher: str = ''
    x11_repeat_filter: str = '1'

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> RuntimeConfig:
        source = os.environ if env is None else env
        return cls(
            physics_core=env_str('SOLBREAKER_PHYSICS_CORE', 'unified', env=source),
            drive_trace=env_flag('SOLBREAKER_DRIVE_TRACE', False, env=source),
            experimental_ground_impacts=env_flag('SOLBREAKER_EXPERIMENTAL_GROUND_IMPACTS', True, env=source),
            sim_backend=env_str('SOLBREAKER_SIM_BACKEND', 'auto', env=source),
            sim_impacts=env_str('SOLBREAKER_SIM_IMPACTS', 'python', env=source),
            sim_workers=env_str('SOLBREAKER_SIM_WORKERS', 'auto', env=source),
            arena_owners=env_str('SOLBREAKER_ARENA_OWNERS', '0', env=source),
            max_arenas=env_str('SOLBREAKER_MAX_ARENAS', '0', env=source),
            owner_ipc=env_str('SOLBREAKER_OWNER_IPC', 'queue', env=source),
            owner_input_batch=env_str('SOLBREAKER_OWNER_INPUT_BATCH', '1', env=source),
            developer_mode=env_flag('SOLBREAKER_DEVELOPER_MODE', False, env=source),
            diagnostic_dir=env_str('SOLBREAKER_DIAGNOSTIC_DIR', '', env=source),
            map_cache_mib=env_str('SOLBREAKER_MAP_CACHE_MIB', '1024', env=source),
            map_prewarm=env_str('SOLBREAKER_MAP_PREWARM', '1', env=source),
            time_stop=env_flag('SOLBREAKER_TIME_STOP', False, env=source),
            time_stop_rules=env_str('SOLBREAKER_TIME_STOP_RULES', '', env=source),
            training_bot=env_str('SOLBREAKER_TRAINING_BOT', '', env=source),
            recon_enabled=env_str('SOLBREAKER_RECON_ENABLED', '', env=source),
            recon_server_test=env_flag('SOLBREAKER_RECON_SERVER_TEST', False, env=source),
            sense_bots=env_str('SOLBREAKER_SENSE_BOTS', '1', env=source),
            sense_debug_perks=env_str('SOLBREAKER_SENSE_DEBUG_PERKS', '', env=source),
            sense_item_demo=env_flag('SOLBREAKER_SENSE_ITEM_DEMO', False, env=source),
            sense_media_demo=env_flag('SOLBREAKER_SENSE_MEDIA_DEMO', False, env=source),
            fish_always_finish=env_flag('SOLBREAKER_FISH_ALWAYS_FINISH', False, env=source),
            dx11_shaders=env_flag('SOLBREAKER_DX11_SHADERS', False, env=source),
            no_dx11_hook=env_flag('SOLBREAKER_NO_DX11_HOOK', False, env=source),
            mines_lighting=env_str('SOLBREAKER_MINES_LIGHTING', 'day', env=source),
            benchmark_api_url=env_str('SOLBREAKER_BENCHMARK_API_URL', '', env=source),
            release_launcher=env_str('SOLBREAKER_RELEASE_LAUNCHER', '', env=source),
            x11_repeat_filter=env_str('SOLBREAKER_X11_REPEAT_FILTER', '1', env=source),
        )
