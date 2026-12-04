"""Adapter contract shared by the server, bots, HUD and temporal branches."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING, Callable

from ..consumables import ConsumableSpec, ConsumableState

if TYPE_CHECKING:
    from ..arena import Arena
    from ..entities import Vehicle
    from ..time_stop import TimelineSimulation
    from .items import Item


@dataclass(frozen=True)
class Ability:
    spec: ConsumableSpec
    icon: str
    name_key: str
    invoke: Callable[[Activation], bool] | None = None
    bot_wants: Callable[[Activation], bool] | None = None
    in_branch: Callable[[TimelineSimulation], bool] | None = None
    passive: bool = False
    on_spawn: Callable[[Activation], None] | None = None
    on_remove: Callable[[Activation], None] | None = None
    item: Item | None = None


@dataclass(frozen=True)
class Activation:
    arena: Arena | None
    vehicle: Vehicle
    state: ConsumableState
    now: float
    target: Vehicle | None = None
    aim_ray: tuple | None = None

    def distance(self):
        return math.dist(self.vehicle.pose.position, self.target.pose.position)
