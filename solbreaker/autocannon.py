"""Cadence and barrel heat for the imported Czech automatic guns."""
from dataclasses import dataclass
import math


ROUND_INTERVAL = .1
AVENGER_GUN = '_30mm_GAU_8A'
AVENGER_INTERVAL = .045
TRIGGER_LEASE = .85
COOLING_PER_SECOND = .50
LOCKED_COOLING_PER_SECOND = .375
UNLOCK_HEAT = .25

HEAT_PER_ROUND = {
    '_30_mm_protiletadlovy_dvojkanon_vz_53': .044,
    '_37_mm_automaticky_dvojkanon': .048,
    '_50_mm_protiletadlovy_dvojkanon_ZK_500': .049,
    '_57_mm_automaticky_dvojkanon_535S': .051,
    '_57_mm_automaticky_dvojkanon_535T': .053,
    '_50_mm_protiletadlovy_dvojkanon_ZK_500S': .049,
    '_20mm_Oerlikon_KAD': .046,
    '_30mm_2A42': .045,
    '_30mm_2A38M': .045,
    AVENGER_GUN: .015,
}


@dataclass
class Barrel:
    per_round: float
    heat: float = 0.
    locked: bool = False
    held_until: float = 0.
    last_round: float | None = None
    published: int = 0

    def fired(self, now):
        self.last_round = now
        self.heat = min(1., self.heat + self.per_round)
        self.locked = self.heat == 1.

    def cool(self, dt):
        rate = LOCKED_COOLING_PER_SECOND if self.locked else COOLING_PER_SECOND
        self.heat = max(0., self.heat - rate * dt)
        if self.heat <= UNLOCK_HEAT + 1e-8:
            self.locked = False

    @property
    def dispersion(self):
        return 1. + 2. * max(0., self.heat - .45)

    @property
    def indicator(self):
        return max(0, math.ceil(self.heat * 10 - 1e-8)) | (0x100 if self.locked else 0)
