"""SPG (artillery) branch importer module (WoT PC -> Blitz 11.21).

Kept separate from the French wheeled (EBR) module so artillery-specific
ballistics, high-arc camera/reticle, and SPG balance stay isolated from light tanks.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SpgSpec:
    nation: str
    tag: str
    user_name: str
    tier: int
    vehicle_id: int


# Tier X SPGs already present in the WoT PC level-10 depot
SPG_TIER10_SPECS: dict[str, SpgSpec] = {
    'A38_T92': SpgSpec('usa', 'A38_T92', 'T92 HMC', 10, 250),
    'F38_Bat_Chatillon155_58': SpgSpec('france', 'F38_Bat_Chatillon155_58', 'Bat.-Chatillon 155 58', 10, 253),
    'G61_G_E': SpgSpec('germany', 'G61_G_E', 'G.W. E 100', 10, 250),
    'GB31_Conqueror_Gun': SpgSpec('uk', 'GB31_Conqueror_Gun', 'Conqueror Gun Carriage', 10, 250),
    'R52_Object_261': SpgSpec('ussr', 'R52_Object_261', 'Object 261', 10, 250),
}
