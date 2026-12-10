"""Backwards-compatible re-export shim for French EBR specs and wheeled exporter."""
from .branches.france_ebr import EBR_BRANCH_SPECS, install_ebr_105, install_ebr_branch
from .pipeline import (
    StockSpec,
    ensure_unlock_vehicle as _ensure_unlock_vehicle,
    find_tex_prefix as _find_tex_prefix,
    model_stem as _model_stem,
    read_part_primitives as _read_part_primitives,
)
from .wheeled import WheeledSpec, _auto_wheel_z_bands, install_wheeled_vehicle

__all__ = [
    'EBR_BRANCH_SPECS',
    'StockSpec',
    'WheeledSpec',
    'install_ebr_105',
    'install_ebr_branch',
    'install_wheeled_vehicle',
]
