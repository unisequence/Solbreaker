"""Solbreaker's local Mystery boxes, based on the 11.22 winter shop.

One weighted prize per box. The two XP certificates and charm are additional
guarantees. A Projekt and its camouflage are always delivered together.
"""
from typing import NamedTuple

PROJEKT_CD = 27409  # germany/G162_Project_Kpz_07P_E
PROJEKT_CAMO = (895 << 8) | 0xf8  # skin_g162_project_kpz_07p_e, 11.22
MYSTIC_XP_COUNT = 2
DAY = 86400


class PrizeGroup(NamedTuple):
    # Basis points in the outer draw, integer relative weights within the group.
    points: int
    choices: tuple[tuple[tuple[str, int], int], ...]

    def chances(self):
        total = sum(weight for _, weight in self.choices)
        for (key, amount), weight in self.choices:
            yield key, amount, self.points * weight / (10_000 * total)


def _one(points, key):
    return PrizeGroup(points, (((key, 1), 1),))


def _amounts(points, key, amounts, weights):
    return PrizeGroup(points, tuple(((key, n), w) for n, w in zip(amounts, weights, strict=True)))


_BOX_XP = (500, 250, 100, 50, 17, 5, 1)
_BOX_CREDITS = (100, 50, 33, 20, 10, 1)
MYSTERY_DRAWS = {
    'mystic_1': (
        _one(500, 'mystery_certificate'),
        _one(5, 'projekt'),
        _amounts(2000, 'gold', (100, 200, 500, 1500, 3000, 5000, 100_000), (3000, 500, 200, 67, 34, 10, 2)),
        _amounts(1500, 'freeXP', (250, 1000, 5000, 10_000, 30_000, 100_000, 500_000), (2900, 250, 100, 50, 17, 5, 2)),
        _amounts(3595, 'credits', (50_000, 75_000, 100_000, 200_000, 500_000, 1_000_000), (900, 50, 33, 20, 10, 1)),
        _amounts(500, 'gold_booster', (7, 8, 9, 10, 11), (700, 90, 60, 26, 13)),
        PrizeGroup(1600, ((('free_xp_booster', 5), 10), (('xp_booster', 3), 2), (('credit_booster', 2), 1))),
        PrizeGroup(300, ((('avatar_unique', 1), 4), (('avatar_legendary', 1), 1))),
    ),
    'mystic_2': (
        _one(1000, 'mystery_certificate'),
        _one(50, 'projekt'),
        _amounts(2500, 'gold', (100, 200, 500, 1500, 3000, 5000, 150_000), (800, 500, 200, 67, 34, 10, 1)),
        _amounts(2500, 'freeXP', (2000, 4000, 7000, 10_000, 30_000, 100_000, 750_000), _BOX_XP),
        _amounts(2450, 'credits', (50_000, 75_000, 100_000, 200_000, 500_000, 2_000_000), _BOX_CREDITS),
        _amounts(1000, 'premium_days', (1, 2, 3, 7, 14, 30, 270), (180, 90, 60, 26, 13, 6, 1)),
        PrizeGroup(500, ((('avatar_unique', 1), 9), (('avatar_legendary', 1), 4), (('avatar_animated', 1), 1))),
    ),
    'mystic_3': (
        _one(1500, 'mystery_certificate'),
        _one(500, 'projekt'),
        _amounts(3000, 'gold', (1000, 2000, 3500, 5000, 10_000, 50_000, 300_000), (800, 500, 200, 67, 34, 15, 1)),
        _amounts(2000, 'freeXP', (10_000, 15_000, 20_000, 50_000, 100_000, 250_000, 1_000_000), _BOX_XP),
        _amounts(1200, 'credits', (150_000, 200_000, 300_000, 350_000, 500_000, 5_000_000), _BOX_CREDITS),
        _amounts(1500, 'premium_days', (7, 14, 30, 60, 90, 180, 360), (26, 13, 6, 5, 4, 2, 1)),
        _one(200, 'avatar_animated'),
        _one(100, 'profile_background'),
    ),
    # The Grand certificate and Projekt are guaranteed alongside this draw.
    'mystic_grand': (
        _amounts(3000, 'gold', (10_000, 50_000, 300_000), (1601, 15, 1)),
        _amounts(3000, 'freeXP', (100_000, 250_000, 1_000_000), (917, 5, 1)),
        _amounts(3000, 'premium_days', (30, 180, 360), (54, 2, 1)),
        _one(500, 'avatar_animated'),
        _one(500, 'profile_background'),
    ),
}


def prize_chances(kind):
    if kind == 'mystic_grand':
        yield 'projekt', 1, 1.0
        yield 'grand_certificate', 1, 1.0
    for group in MYSTERY_DRAWS[kind]:
        yield from group.chances()


def prize_table(key):
    """Reuse the actual draw for per-amount odds in the shop description."""
    return {kind: (group.points / 10_000, tuple((n, w) for (_, n), w in group.choices))
            for kind, groups in MYSTERY_DRAWS.items() for group in groups
            if all(name == key for (name, _), _weight in group.choices)}


MYSTIC_CERTIFICATES = {kind: p for kind in MYSTERY_DRAWS
                       for key, _, p in prize_chances(kind) if key == 'mystery_certificate'}

# Mystery_Box_token_V5 (214 vehicles, uniform within this certificate).
_MYSTERY = frozenset({
    # Tier 5
    33, 7537, 8049, 19473, 23041, 23569, 51457, 51473, 51713, 51745, 52257, 53585, 53761, 54353, 54545,
    64593, 65377,
    # Tier 6
    625, 1361, 2609, 5249, 9809, 15137, 17985, 19713, 19729, 22097, 23297, 27681, 53841, 54785, 55889,
    57105, 57361, 64257, 64337,
    # Tier 7
    1649, 2161, 5233, 6257, 7281, 7793, 8305, 8753, 9345, 9601, 9857, 10353, 11633, 11809, 15953, 16241,
    16449, 17521, 21505, 23057, 23825, 23841, 25601, 28449, 52513, 54097, 55297, 56609, 57617, 59137,
    59649, 62993, 63601, 64017, 64529, 65329,
    # Tier 8
    49, 817, 2849, 2945, 4737, 6961, 7009, 7217, 7521, 7777, 8001, 8289, 8577, 9073, 9089, 9217, 9521,
    12065, 12417, 12657, 13345, 14721, 15441, 15729, 16193, 16513, 16769, 17473, 17777, 18241, 18513,
    18753, 18769, 18945, 19025, 19233, 19489, 19745, 19777, 19841, 19985, 20305, 20481, 20513, 20561,
    20737, 20769, 21009, 21329, 21761, 21841, 22081, 22337, 22385, 22529, 22561, 22609, 22865, 23377,
    24337, 24593, 24913, 25345, 25377, 25617, 25633, 25873, 26369, 26641, 26657, 26881, 26897, 27137,
    27393, 53025, 53249, 54289, 55313, 59905, 60161, 60417, 62737, 62977, 63553, 64065, 64273, 64561,
    64801,
    # Tier 9
    3953, 5441, 5937, 6193, 6785, 9777, 11569, 12545, 12673, 13105, 17729, 19569, 20033, 20801, 20849,
    20993, 21265, 21521, 22545, 23121, 24401, 25089, 26113, 27425, 27921, 28193, 29201, 29217, 29473,
    29713,
    # Tier 10
    4417, 5681, 8497, 8513, 10113, 11057, 11281, 12161, 12849, 15617, 15697, 15905, 17745, 18049, 18977,
    19281, 19969, 21777, 22273, 23313, 24577, 24609, 25857, 28705,
})

# Mystery_Box_token_Grand_2025 (37 vehicles, uniform within this certificate).
_GRAND = frozenset({
    # Tier 7
    1649, 5233, 7793, 10353, 11633, 16241, 17521, 63601,
    # Tier 8
    2945, 4737, 6961, 17265, 18241, 18513, 19985, 20513, 21617, 25377,
    # Tier 9
    11569, 12545, 20033, 20801, 20849, 23121, 25089,
    # Tier 10
    10113, 11057, 12849, 15617, 15697, 18049, 19281, 21777, 23313, 24577, 25857, 28705,
})


def certificate_pools(eligible):
    """Keep the original relative odds if the installation lacks some vehicles."""
    return {
        'mystery_certificate': [(tank, 1) for tank in eligible
                                if 5 <= tank['tier'] <= 10 and tank['type_cd'] in _MYSTERY],
        'grand_certificate': [(tank, 1) for tank in eligible
                              if 7 <= tank['tier'] <= 10 and tank['type_cd'] in _GRAND],
    }
