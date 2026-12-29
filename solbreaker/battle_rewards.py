"""Local approximate battle reward policy.

Not the exact official formula. Structure follows game support articles
(credits: tier base, victory x3, damage; XP: victory x1.5; free XP: 5%);
all numeric coefficients are our own. Only already-accounted real enemy
damage counts. Kills add XP but no separate credits. No premium, boosters,
spotting, capture, costs or AFK penalties.
"""

from dataclasses import dataclass

INT32_MAX = 2**31 - 1
POLICY = 'solbreaker-rewards-v2'

CREDITS_PER_TIER = 1_000
CREDITS_PER_DAMAGE = 20
VICTORY_CREDITS_MULTIPLIER = 3
XP_PER_TIER = 20
XP_PER_KILL = 70
XP_SURVIVED = 35
DAMAGE_XP_NUMERATOR = 5
DAMAGE_XP_TIER_OFFSET = 4
FREE_XP_DIVISOR = 12
MIN_TIER = 1
MAX_TIER = 10


@dataclass(frozen=True)
class BattleReward:
    credits: int
    vehicle_xp: int
    free_xp: int
    damage_xp: int
    other_xp: int
    policy: str = POLICY
    # UI-only decomposition before/after the existing victory multiplier.
    base_xp: int = 0
    damage_base_xp: int = 0
    other_base_xp: int = 0
    victory_xp: int = 0


def _int_field(name, value, minimum):
    if type(value) is not int:
        raise TypeError(f'{name} must be int, got {type(value).__name__}')
    if value < minimum:
        raise ValueError(f'{name} must be >= {minimum}')
    return value


def _bool_field(name, value):
    if type(value) is not bool:
        raise TypeError(f'{name} must be bool, got {type(value).__name__}')
    return value


def calculate_rewards(*, won, damage, tier=1, kills=0, survived=False, premium=False, daily_x2=False):
    won = _bool_field('won', won)
    survived = _bool_field('survived', survived)
    premium = _bool_field('premium', premium)
    daily_x2 = _bool_field('daily_x2', daily_x2)
    tier = _int_field('tier', tier, MIN_TIER)
    if tier > MAX_TIER:
        raise ValueError(f'tier must be <= {MAX_TIER}')
    damage = _int_field('damage', damage, 0)
    kills = _int_field('kills', kills, 0)

    credits = CREDITS_PER_TIER * tier * (VICTORY_CREDITS_MULTIPLIER if won else 1)
    credits += CREDITS_PER_DAMAGE * damage

    damage_base = damage * DAMAGE_XP_NUMERATOR // (tier + DAMAGE_XP_TIER_OFFSET)
    other_base = XP_PER_TIER * tier + XP_PER_KILL * kills
    if survived:
        other_base += XP_SURVIVED
    total_base = damage_base + other_base

    if won:
        xp = total_base * 3 // 2
        damage_xp = damage_base * 3 // 2
    else:
        xp = total_base
        damage_xp = damage_base

    if premium:
        credits = min(INT32_MAX, credits * 3 // 2)
        xp = min(INT32_MAX, xp * 3 // 2)
        damage_xp = min(xp, damage_xp * 3 // 2)

    if daily_x2 and won:
        xp = min(INT32_MAX, xp * 2)
        damage_xp = min(xp, damage_xp * 2)

    xp = min(xp, INT32_MAX)
    damage_xp = min(damage_xp, xp)
    other_xp = xp - damage_xp
    return BattleReward(
        credits=min(credits, INT32_MAX),
        vehicle_xp=xp,
        free_xp=xp // FREE_XP_DIVISOR,
        damage_xp=damage_xp,
        other_xp=other_xp,
        base_xp=min(total_base, xp),
        damage_base_xp=min(damage_base, total_base, xp),
        other_base_xp=min(total_base, xp)-min(damage_base, total_base, xp),
        victory_xp=xp-min(total_base, xp),
    )


def apply_daily_x2(reward):
    """Apply x2 daily first-victory XP multiplier while keeping XP invariants."""
    xp = min(INT32_MAX, reward.vehicle_xp * 2)
    damage_xp = min(xp, reward.damage_xp * 2)
    base = min(xp, reward.base_xp)
    damage_base = min(base, reward.damage_base_xp)
    return BattleReward(
        credits=reward.credits,
        vehicle_xp=xp,
        free_xp=xp // FREE_XP_DIVISOR,
        damage_xp=damage_xp,
        other_xp=xp - damage_xp,
        policy=reward.policy,
        base_xp=base,
        damage_base_xp=damage_base,
        other_base_xp=base - damage_base,
        victory_xp=xp - base,
    )


def apply_premium(reward):
    """Apply +50% Premium Account bonus to a BattleReward while keeping XP invariants."""
    credits = min(INT32_MAX, reward.credits * 3 // 2)
    xp = min(INT32_MAX, reward.vehicle_xp * 3 // 2)
    damage_xp = min(xp, reward.damage_xp * 3 // 2)
    base = min(xp, reward.base_xp)
    damage_base = min(base, reward.damage_base_xp)
    return BattleReward(
        credits=credits,
        vehicle_xp=xp,
        free_xp=xp // FREE_XP_DIVISOR,
        damage_xp=damage_xp,
        other_xp=xp - damage_xp,
        policy=reward.policy,
        base_xp=base,
        damage_base_xp=damage_base,
        other_base_xp=base - damage_base,
        victory_xp=xp - base,
    )


def battle_gold(*, won, damage, tier=1, kills=0):
    """Skill-based gold reward per battle so Zero-Start players earn gold organically."""
    won = _bool_field('won', won)
    tier = _int_field('tier', tier, MIN_TIER)
    if tier > MAX_TIER:
        raise ValueError(f'tier must be <= {MAX_TIER}')
    damage = _int_field('damage', damage, 0)
    kills = _int_field('kills', kills, 0)
    if damage <= 0:
        return 0
    gold = 10 if won else 0
    if kills >= 6:
        gold += 60
    elif kills >= 4:
        gold += 35
    elif kills >= 3:
        gold += 15
    if damage >= tier * 350:
        gold += 25
    return gold


_XP_BOOSTER_NUMERATORS = {
    'common_xp_booster': (5, 4),      # x1.25
    'rare_xp_booster': (8, 5),        # x1.60
    'xp_booster': (19, 10),           # x1.90
}
_FREE_XP_BOOSTER_NUMERATORS = {
    'common_free_xp_booster': (5, 2),  # x2.5
    'rare_free_xp_booster': (9, 2),    # x4.5
    'free_xp_booster': (6, 1),         # x6.0
}
_CREDIT_BOOSTER_BONUS = {
    'common_credit_booster': (3_000, 14_000),
    'rare_credit_booster': (7_500, 35_000),
    'credit_booster': (10_000, 50_000),
}
_GOLD_BOOSTER_BONUS = {
    'gold_booster': (10, 20),
}


def booster_gold(boosters, *, won):
    total = 0
    for key in boosters:
        bounds = _GOLD_BOOSTER_BONUS.get(key)
        if bounds is not None:
            total += bounds[1] if won else bounds[0]
    return total


def apply_boosters(reward, boosters, *, won):
    """Apply active economic boosters to a BattleReward while keeping XP invariants."""
    if not boosters:
        return reward
    credits = reward.credits
    xp = reward.vehicle_xp
    base = reward.base_xp
    damage_base = reward.damage_base_xp
    damage_xp = reward.damage_xp
    free_xp = reward.free_xp

    for key in boosters:
        if key in _XP_BOOSTER_NUMERATORS:
            num, den = _XP_BOOSTER_NUMERATORS[key]
            xp = min(INT32_MAX, xp * num // den)
            base = min(xp, base * num // den)
            damage_base = min(base, damage_base * num // den)
            damage_xp = min(xp, damage_xp * num // den)
        elif key in _FREE_XP_BOOSTER_NUMERATORS:
            num, den = _FREE_XP_BOOSTER_NUMERATORS[key]
            free_xp = min(INT32_MAX, max(free_xp, xp // FREE_XP_DIVISOR) * num // den)
        elif key in _CREDIT_BOOSTER_BONUS:
            lo, hi = _CREDIT_BOOSTER_BONUS[key]
            credits = min(INT32_MAX, credits + (hi if won else lo))

    other_base = base - damage_base
    victory_xp = xp - base
    other_xp = xp - damage_xp
    return BattleReward(
        credits=credits,
        vehicle_xp=xp,
        free_xp=free_xp,
        damage_xp=damage_xp,
        other_xp=other_xp,
        policy=reward.policy,
        base_xp=base,
        damage_base_xp=damage_base,
        other_base_xp=other_base,
        victory_xp=victory_xp,
    )
