"""Declarative WoT PC vehicle branch specs."""
from .france_ebr import EBR_BRANCH_SPECS, install_ebr_105, install_ebr_branch
from .uk_wheeled import UK_WHEELED_BRANCH_SPECS, install_uk_wheeled_branch
from .ussr_430u import USSR_430U_BRANCH_SPECS, install_ussr_430u_branch
from .ussr_705a import USSR_705A_BRANCH_SPECS, install_ussr_705a_branch

__all__ = [
    'EBR_BRANCH_SPECS',
    'UK_WHEELED_BRANCH_SPECS',
    'USSR_430U_BRANCH_SPECS',
    'USSR_705A_BRANCH_SPECS',
    'install_ebr_105',
    'install_ebr_branch',
    'install_uk_wheeled_branch',
    'install_ussr_430u_branch',
    'install_ussr_705a_branch',
]
