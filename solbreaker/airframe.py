"""Local A-10 geometry shared by damage, moving armor rays and Rapier contacts."""
import numpy as np

from .orientation import matrix

A10 = 'USA_A_10A_Late'
MAVERICK = '_30mm_GAU_8A_ATGM'
HYDRA = '_30mm_GAU_8A_HE'
PER_WING = {MAVERICK: 3, HYDRA: 18}
WING_ROOT = .95
TAIL_ROOT = 2.35

# Ground contact centres and half widths measured from L13/R13/R14 of
# the M103 pack, in BigWorld lateral / longitudinal coordinates (metres).
GEAR = ((-2.6202, -.3371, .154), (2.6202, -.3371, .154), (.2886, 4.8539, .0975))


def missing_stores(vehicle):
    """Bits 0/1 mark wings detached or repaired without resupply."""
    return (getattr(vehicle, '_a10_damage', 0) | getattr(vehicle, '_a10_empty_wings', 0)) & 3


def clip_capacity(vehicle):
    weapon = vehicle.definition.weapon
    if getattr(vehicle.definition, 'name', '') == A10:
        tag = next((s.tag for s in weapon.shells if s.compact_id == vehicle.shell_id), '')
        if tag in PER_WING:
            lost = missing_stores(vehicle).bit_count()
            return (2 - lost) * PER_WING[tag]
    return weapon.clip


def section(x, z, *, impact=False):
    """Bit of the removable surface at a local point, 0 for fixed structure.

    The wing root carries glancing hits. Once a panel is lost its entire
    exposed span (including that root) must drop out of collision queries.
    """
    if z < -5.5 and abs(x) >= TAIL_ROOT:
        return 4 if x < 0. else 8
    if -1.86 <= z <= 1.06 and abs(x) > (2.4 if impact else WING_ROOT):
        return 1 if x < 0. else 2
    return 0


def surviving_hits(hits, mask, pose, rotation):
    if rotation is None:
        rotation = matrix(pose.yaw, pose.pitch, pose.roll)
    result = []
    for hit in hits:
        x, y, z = (np.asarray(hit.point) - pose.position) @ rotation
        part = section(x, z)
        # The TF34 intakes overlap the trailing edge in plan view.
        if part & 3 and not (2.16 <= y <= 2.76):
            part = 0
        if not (part & mask):
            result.append(hit)
    return result


def hull_boxes(shapes, damage):
    """Read the seven closed boxes in the M103 pack, not a single convex prism.

    The unsupported space between the nose, engines, wings and tail must
    remain empty. Earlier packs with a triangulated hull use their own proxy.
    """
    hull = next((v for name, v in shapes if name == 'hull'), None)
    if hull is None or np.shape(hull) != (56, 3):
        return ()
    boxes = []
    for vertices in np.asarray(hull).reshape(7, 8, 3):
        lo, hi = vertices.min(axis=0), vertices.max(axis=0)
        if np.any(hi <= lo) or not np.all((vertices == lo) | (vertices == hi)):
            return ()
        if hi[0] - lo[0] > 10.:  # both wings
            if damage & 1:
                lo[0] = -WING_ROOT
            if damage & 2:
                hi[0] = WING_ROOT
        elif hi[2] < -5.5:
            if damage & 4:
                lo[0] = max(lo[0], -TAIL_ROOT)
            if damage & 8:
                hi[0] = min(hi[0], TAIL_ROOT)
            if hi[0] <= lo[0]:  # fin
                continue
        boxes.append((lo, hi))
    return boxes
