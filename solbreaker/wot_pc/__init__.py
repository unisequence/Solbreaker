"""Modular WoT PC -> Blitz vehicle importer package."""
from .core import (
    BIN_SECTION_MAGIC,
    PACKED_XML_MAGIC,
    PackagePool,
    PrimitiveMesh,
    _build_sc2_scg,
    _build_tank_sc2_from_template,
    _bw_to_dava_norm,
    _bw_to_dava_pos,
    load_primitives_from_bytes,
    parse_bin_sections,
    parse_packed_xml,
    parse_primitive_pair,
    register_component,
    register_tech_tree_entries,
    render_tank_icons,
)
from .branches.france_ebr import EBR_BRANCH_SPECS, install_ebr_105, install_ebr_branch
from .branches.uk_wheeled import UK_WHEELED_BRANCH_SPECS, install_uk_wheeled_branch
from .branches.ussr_430u import USSR_430U_BRANCH_SPECS, install_ussr_430u_branch
from .branches.ussr_705a import USSR_705A_BRANCH_SPECS, install_ussr_705a_branch
from .manifest import InstallManifest
from .spg import SPG_TIER10_SPECS, SpgSpec
from .tracked import TrackedSpec, install_tracked_vehicle
from .validator import ValidationIssue, validate_branch, validate_installed_vehicle
from .wheeled import WheeledSpec, install_wheeled_vehicle

__all__ = [
    'BIN_SECTION_MAGIC',
    'PACKED_XML_MAGIC',
    'PackagePool',
    'PrimitiveMesh',
    'EBR_BRANCH_SPECS',
    'UK_WHEELED_BRANCH_SPECS',
    'USSR_430U_BRANCH_SPECS',
    'USSR_705A_BRANCH_SPECS',
    'TrackedSpec',
    'WheeledSpec',
    'SPG_TIER10_SPECS',
    'SpgSpec',
    'install_ebr_105',
    'install_ebr_branch',
    'install_tracked_vehicle',
    'install_uk_wheeled_branch',
    'install_ussr_430u_branch',
    'install_ussr_705a_branch',
    'install_wheeled_vehicle',
    'load_primitives_from_bytes',
    'parse_bin_sections',
    'parse_packed_xml',
    'parse_primitive_pair',
    'register_component',
    'register_tech_tree_entries',
    'render_tank_icons',
]
