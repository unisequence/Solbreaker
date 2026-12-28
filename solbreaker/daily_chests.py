"""Blitz 11.22's three daily slots, paid and free openings share one loot table.

Use the Tier X table for the whole sandbox. It keeps both the preview and the
roll independent of the selected vehicle, starter mode and client-side caches.
"""
import time
from typing import NamedTuple


class DailyChest(NamedTuple):
    id: int
    name: str
    grade: str
    currency: str
    price: int
    minutes: int
    color: str
    ru: str
    en: str


DAILY_CHESTS = {
    'daily_small': DailyChest(80, 'dailyBonusChestLeft', 'common', 'credits', 65_000, 7,
                              '#899099', 'Малый контейнер', 'Small Container'),
    'daily_big': DailyChest(81, 'dailyBonusChestCenter', 'rare', 'gold', 300, 3600,
                            '#265ead', 'Большой контейнер', 'Big Container'),
    'daily_huge': DailyChest(82, 'dailyBonusChestRight', 'unique', 'gold', 600, 9360,
                             '#773595', 'Огромный контейнер', 'Huge Container'),
}
DAILY_IDS = {row.id: kind for kind, row in DAILY_CHESTS.items()}

# Weights in the main draw, before adding the vehicle share. For SB the
# extra slot (huge) becomes 5 x 200 Free XP. The two order chances form
# a separate bonus roll below, NOT additional weights in the main draw.
_PRIZES = {
    'daily_small': {
        'gold': ((35, 40), (110, 20)),
        'credits': ((70_000, 360), (120_000, 120), (550_000, 20)),
        'gold_booster': ((1, 100),),
        'common_credit_booster': ((5, 540), (7, 420), (14, 200), (60, 60)),
        'common_free_xp_booster': ((7, 1500),),
        'common_xp_booster': ((7, 1840),),
        'common_recharge_booster': ((7, 3180), (12, 400)),
        'common_crew_booster': ((7, 1200),),
    },
    'daily_big': {
        'gold': ((170, 60), (320, 40), (520, 20)),
        'credits': ((60_000, 300), (145_000, 160), (550_000, 40)),
        'gold_booster': ((3, 100),),
        'rare_free_xp_booster': ((12, 1300), (22, 300), (27, 100)),
        'rare_recharge_booster': ((7, 3060), (12, 400)),
        'rare_credit_booster': ((5, 460), (13, 140), (35, 60)),
        'rare_crew_booster': ((12, 1200), (22, 200)),
        'rare_xp_booster': ((7, 1760), (12, 300)),
    },
    'daily_huge': {
        'gold': ((270, 60), (620, 40), (920, 20)),
        'freeXP': ((6000, 1400), (11_000, 200)),
        'credits': ((120_000, 460), (145_000, 280), (1_200_000, 60)),
        'free_xp_booster': ((12, 1400), (22, 300), (27, 100)),
        'credit_booster': ((6, 480), (12, 260), (35, 160)),
        'unique_recharge_booster': ((7, 2120), (12, 400)),
        'xp_booster': ((7, 1760), (12, 300)),
        'gold_booster': ((5, 100),),
        'common': ((5, 100),),
    },
}
# Total tier weight, duplicate credits and (compact vehicle ID, relative weight).
_TIERS = {
    'daily_big': ((20, 500_000, ((54545, 5), (51713, 2))),),
    'daily_huge': (
        (10, 1_500_000, ((54289, 4), (13345, 3), (9217, 2))),
        (15, 1_000_000, ((52513, 2), (11809, 5), (55297, 4))),
        (45, 700_000, ((64337, 3), (53841, 4))),
    ),
}


def daily_tables(kind, vehicles):
    """Use the same weights in the drop window and on command 134.

    A partial mod catalogue may omit vehicles. Restore only available entries
    and normalize over the remaining rewards, never substitute a tech tree tank.
    """
    main = [((key, amount), weight) for key, entries in _PRIZES[kind].items()
            for amount, weight in entries]
    for share, credits, tanks in _TIERS.get(kind, ()):
        total = sum(weight for _, weight in tanks)
        for cd, weight in tanks:
            if cd in vehicles:
                main.append(((cd, credits), share * weight / total))
    size = sum(weight for _, weight in main)
    bonus = (('common', 300), ('rare', 100), (None, size-400))
    return main, bonus


def daily_state(progress, now=None):
    """Keep the next free count on cooldown so an open shop can count down."""
    now = int(time.time()) if now is None else now
    saved = progress.get('daily_chests', {})
    count = saved.get('count', 0) if saved.get('day') == now // 86400 else 0
    return dict(freeExecutionsLeft=[3-count if count < 3 else 3, -1, -1],
                paidExecutionsLeft=[-1, -1, -1], minorExecutionsLeft=[0, 0, 0],
                timeouts=[max(0, saved.get(kind, 0)) for kind in DAILY_CHESTS])


def charge_daily(ctx, kind, free):
    """Called under the same BEGIN IMMEDIATE as the grant. Never change tender."""
    if kind not in DAILY_CHESTS or type(free) is not bool:
        raise ValueError('Unknown daily opening')
    chest = DAILY_CHESTS[kind]
    now = int(time.time())
    saved = ctx.progress.setdefault('daily_chests', {})
    available = saved.get(kind, 0) <= now
    if free != available:
        raise ValueError('Daily container availability changed')
    if free:
        until = now + chest.minutes * 60
        if kind == 'daily_small':
            day = now // 86400
            count = saved['count'] + 1 if saved.get('day') == day else 1
            saved.update(day=day, count=count)
            midnight = (day + 1) * 86400
            until = midnight if count == 3 else min(midnight, until)
        saved[kind] = until
        ctx.changed = True
    elif chest.currency == 'credits':
        ctx.charge(chest.price)
    else:
        ctx.charge_gold(chest.price)
