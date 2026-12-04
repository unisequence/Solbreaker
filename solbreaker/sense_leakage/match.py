"""Free-for-all match rules and map-specific independent deployment."""
import math
import random


MODE = 'sense_leakage'
LOBBY_MODE = 'sense_lobby'
CAPACITY = 12
DURATION = 600
RESPAWN_DELAY = 5.
INTRO_SECONDS = 2.8

# Authored driving surfaces across the main loop, airfield, suspension
# circuit, quarry access and bridge approaches. Extras are reserved for
# blocked footprints and later arrivals.
PADS = ((-218, 0), (-217, 121), (-178, 228), (-100, 302), (22, 308),
        (139, 273), (178, 181), (180, 0), (192, -127), (159, -196),
        (66, -231), (-47, -239), (-135, -216), (-204, -149), (-227, -74),
        (-159, 0), (28, 397), (224, 0), (150, -237), (-254, 0),
        (-216, 208), (-169, -210), (-370, 420), (-225, 420),
        (-90, 420), (92, 420), (230, 420), (372, 420),
        (-337, 134), (-405, 175), (-309, 264), (-292, 0),
        (-439, -275), (-318, -223), (-207, -390), (-326, -406),
        (-405, -394), (-89, -341), (83, -337), (204, -295),
        (227, 207), (255, 0))


class Match:
    def __init__(self, seed, map_spec=None):
        from ..training_config import PROVING_GROUND_KEY
        from .spawn_pads import pads_for_map
        pads = list(PADS)
        cx = cz = 0.
        curated = map_spec is not None and map_spec.key == PROVING_GROUND_KEY
        if map_spec is not None and not curated:
            bounds = getattr(map_spec, 'bounds', None)
            if bounds is not None:
                x0, z0, x1, z1 = bounds
                cx, cz = (x0 + x1) / 2., (z0 + z1) / 2.
            verified = pads_for_map(getattr(map_spec, 'map_id', None))
            if verified:
                pads = list(verified)
                curated = True
            elif getattr(map_spec, 'team_spawns', None) and bounds is not None:
                # Fallback for uncatalogued/synthetic maps without pre-audited pads.
                pads = [(x0 + (x1-x0)*x/8., z0 + (z1-z0)*z/8.)
                        for x in range(1, 8) for z in range(1, 8)]
                pads.extend(p for side in map_spec.team_spawns for p in side)
        random.Random(seed + ':ffa-spawns').shuffle(pads)
        if curated:
            ordered = [pads.pop()]
            while pads:
                # Keep the first starts spread even for a partial roster.
                index = max(range(len(pads)), key=lambda i: min(
                    (pads[i][0] - x)**2 + (pads[i][1] - z)**2 for x, z in ordered))
                ordered.append(pads.pop(index))
            pads = ordered
        self.pads = tuple((x, z, math.atan2(cx-x, cz-z)) for x, z in pads)

    def respawns(self, vehicle, vehicles):
        live = [other.pose.position for other in vehicles.values()
                if other.alive and other is not vehicle]
        # Farthest from an active opponent first. CollisionWorld checks
        # blockers, wrecks, placement and the actual footprint of this tank.
        return sorted(self.pads, key=lambda pad: min(
            ((pad[0]-x)**2 + (pad[1]-z)**2 for x, _, z in live), default=0.),
            reverse=True)

    @staticmethod
    def standings(vehicles):
        return tuple(sorted(vehicles.values(), key=lambda v: (-v.kills, v.entity_id)))

    def winner(self, vehicles):
        rows = self.standings(vehicles)
        if not rows or len(rows) > 1 and rows[0].kills == rows[1].kills:
            return 0
        return rows[0].team
