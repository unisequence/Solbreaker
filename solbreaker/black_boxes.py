"""Black Box I–X. Each level is a separate, manually opened storage item."""

ROMAN = ('', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X')
# Keep the original kind for existing purchases and saves. Only I has a SKU.
KINDS = {n: 'black_box' if n == 1 else f'black_box_{n}' for n in range(1, 11)}
LEVELS = {kind: n for n, kind in KINDS.items()}
STUFF_IDS = (10292, 10403, 6670, 6669, 6668, 6667, 6666, 6665, 6664, 6663)
TRACK = 'proxy_chest_boss_certificate'
LIMIT = 33
CERTIFICATE = 'black_certificate'
VEHICLES = frozenset((12161, 2945, 27425, 25857, 21841, 18513, 25089, 9777, 23313, 26113))

# Each tuple is (amount, relative weight). Level IX has two entries for 19.
GOLD = {1: ((100, 50), (200, 20), (300, 15), (400, 10), (500, 5)), 10: ((250_000, 1),)}
for _level, _values in enumerate((
        range(200, 601, 100), range(300, 901, 100), range(500, 1501, 100),
        range(1000, 2001, 100), range(1200, 2501, 100), range(1500, 3501, 500),
        range(2000, 5001, 500), range(3000, 10_001, 1000)), 2):
    GOLD[_level] = tuple((n, 1) for n in _values)
BOOSTERS = {level: tuple((n, 2 if level == 9 and n == 19 else 1) for n in range(lo, hi+1))
            for level, (lo, hi) in enumerate(((2, 3), (2, 4), (3, 5), (4, 8), (5, 10), (6, 12),
                                               (7, 14), (8, 20), (10, 30)), 1)}
EXTRAS = {
    'black_avatar': {5: .01, 6: .02, 7: .03, 8: .05, 9: .15, 10: 1.},
    'black_background': {7: .01, 8: .02, 9: .05, 10: 1.},
}
# The two possible upgrades share a single draw. A draw at or above .25
# grants no box. Do not spend the new box or touch its progress yet.
UPGRADES = {n: ((KINDS[n+1], .20), (KINDS[n+2], .05)) for n in range(1, 9)}
UPGRADES[9] = ((KINDS[10], .25),)

# The 11.22 data for III–IX describes sums of independent decimal digits.
# E.g. three units plus three draws of each digit (0..9, tens, hundreds)
# has the same distribution as three independent 1..1000 rolls.
XP = {
    1: (range(755, 1001, 35),), 2: (range(555, 2001, 85),),
    3: (range(1, 1001),) * 3, 4: (range(1, 1001),) * 4,
    5: (range(1, 1001),) * 5, 6: (range(1, 1001),) * 7,
    7: (range(1, 10_001),),
    8: (range(1, 10_001),) + (range(1, 1001),) * 5,
    9: (range(1, 10_001),) * 2 + (range(1, 1001),) * 5,
    10: (range(500_000, 500_001),),
}


def xp_preview(level):
    """Keep 11.22's compact per-digit display and zero-weight range markers."""
    rolls = XP[level]
    if level in (1, 2, 10):
        return {n: 1 / len(rolls[0]) for n in rolls[0]}
    parts = {1: len(rolls)}
    for roll in rolls:
        for place in (1, 10, 100, 1000):
            if place < roll[-1]:
                for digit in range(1, 10):
                    amount = digit * place
                    parts[amount] = parts.get(amount, 0) + .1
    parts[max(r[-1] for r in rolls)] = 0.
    if level != 3:
        parts[sum(r[-1] for r in rolls)] = 0.
    return parts
