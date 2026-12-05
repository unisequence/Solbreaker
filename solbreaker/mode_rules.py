"""Explicit game-mode rule interface for Arena lifecycle hooks.

Replaces Arena inheritance mixins incrementally: each mode implements a rule
object registered on Arena.mode_rules rather than injecting methods directly
onto the Arena class hierarchy.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class ModeRules(Protocol):
    """Lifecycle hooks invoked by Arena for active game-mode rules."""

    def on_spawn(self, arena, vehicle, *, now: float) -> None: ...

    def on_step(self, arena, dt: float, now: float) -> None: ...

    def on_damage(self, arena, target, amount: int, source, now: float, *, shell_hit: bool = True) -> None: ...


class BaseModeRules:
    """Default no-op ModeRules implementation for modes that override a subset of hooks."""

    def on_spawn(self, arena, vehicle, *, now: float) -> None:
        return None

    def on_step(self, arena, dt: float, now: float) -> None:
        return None

    def on_damage(self, arena, target, amount: int, source, now: float, *, shell_hit: bool = True) -> None:
        return None
