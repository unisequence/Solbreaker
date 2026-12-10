"""Backwards-compatible re-export shim for British wheeled medium tank specs."""
from .branches.uk_wheeled import UK_WHEELED_BRANCH_SPECS, install_uk_wheeled_branch

__all__ = [
    'UK_WHEELED_BRANCH_SPECS',
    'install_uk_wheeled_branch',
]
