"""Server-owned daily missions and the Blitz 11.22 personal Task Journal."""
from dataclasses import asdict, dataclass, replace
import json
import random
import time
from typing import NamedTuple

from .containers import CHESTS, JOURNAL_POINTS, MYSTERY_ITEMS
from .garage import GarageReward
from .mercury import packed_blob
from .vehicle_data import MAX_VEHICLE_TIER


# The claim button sends only a slot path and a server-issued quest ID.
# 11.22 wotblitz.exe 0x1b30cd0, 0x1b30dfe and Account base method 14.
CLAIM_COMMAND = 11151
BASE_KINDS = (
    'damage', 'kills', 'wins', 'survive', 'single_damage',
    'single_kills', 'xp_total', 'xp_battle', 'win_streak', 'bonus_x2', 'play_battles',
)
CLASS_KIND_FOR = {
    'lightTank': 'win_light',
    'mediumTank': 'win_medium',
    'heavyTank': 'win_heavy',
    'AT-SPG': 'win_td',
}
CLASS_KINDS = tuple(CLASS_KIND_FOR.values())
KINDS = (*BASE_KINDS, *CLASS_KINDS)
# UI resources, text parameters and icon variants from the 11.22 client.
_TITLES = {
    'damage': ('battlePass/causeDamageTotal', 'progress', 1),
    'kills': ('missionsList/destroyVehicles', 'kills', 3),
    'wins': ('missionsList/winBattles', 'wins', 2),
    'survive': ('missionsList/winAndSurvive', 'wins', 2),
    'single_damage': ('missionsList/causeDamageInBattle', 'damageDealt', 3),
    'single_kills': ('missionsList/destroyVehiclesInBattle', 'kills', 3),
    'xp_total': ('battlePass/getXP', 'progress', 2),
    'xp_battle': ('missionsList/getXPInBattle', 'xp', 2),
    'win_streak': ('missionsList/winInSeries', 'wins', 2),
    'bonus_x2': ('battlePass/bonusXP', 'progress', 2),
    'play_battles': ('battlePass/playBattles_2_4', 'progress', 1),
    'win_light': ('missionsList/winInLightTank', 'wins', 2),
    'win_medium': ('missionsList/winInMediumTank', 'wins', 2),
    'win_heavy': ('missionsList/winInHeavyTank', 'wins', 2),
    'win_td': ('missionsList/winInTankDestroyer', 'wins', 2),
}


# Journal progress uses hidden artefacts. A milestone and the unopened
# Storage container awarded for it are two different catalog entries.
class JournalChest(NamedTuple):
    id: int
    kind: str
    target: int


NEWBIE_DAILY_CHEST = JournalChest(33008, 'daily_small', 3)
JOURNAL_CHESTS = {
    'daily': JournalChest(33006, 'collect_all', 3),
    'weekly': JournalChest(33007, 'mystic_1', 12),
}


def journal_catalog(storage):
    """Hidden milestone offers for the journal, separate from ordinary Storage."""
    entries = {}
    for period, milestone in JOURNAL_CHESTS.items():
        prize = CHESTS[milestone.kind]
        item, art = storage[prize.id]
        price = {JOURNAL_POINTS[period].name: float(milestone.target)}
        info = dict(item, id=milestone.id, name='sb_quest_' + period, prototype='chest',
                    code={'default': 'stuff_chest'}, visibleInStorage=False, visibleInShop=False,
                    buyPrices=price)
        entries[milestone.id] = info, {
            'chest.isAutoOpen': 'false', 'chest.requiredKeys': price,
            'chest.background.gfx': art['chest.background.gfx'],
            'chest.background.gfx2': art['chest.background.gfx2'],
            'chest.dropContents': art['chest.dropContents'],
        }
    # Separate newbie 3/3 chest (33005) so Tier I–IV previews match the actual starter drop.
    small_base = storage.get(80) or next(iter(storage.values()))
    small_item, small_art = small_base
    newbie_price = {JOURNAL_POINTS['daily'].name: float(NEWBIE_DAILY_CHEST.target)}
    newbie_info = dict(small_item, id=NEWBIE_DAILY_CHEST.id, name='sb_quest_daily_newbie',
                       prototype='chest', code={'default': 'stuff_chest'},
                       visibleInStorage=False, visibleInShop=False, buyPrices=newbie_price)
    newbie_info.pop('dailyBonusChestSlot', None)
    newbie_drop = dict(vehicles={}, premium={}, stuff={
        'credits': {20_000: 0.25, 25_000: 0.25, 30_000: 0.25, 35_000: 0.25},
        'freeXP': {350: 0.25, 500: 0.25, 650: 0.25, 800: 0.25},
        'gold': {50: 1.0},
        MYSTERY_ITEMS['common_xp_booster'].name: {3: 1.0},
        MYSTERY_ITEMS['common_credit_booster'].name: {3: 1.0},
    })
    entries[NEWBIE_DAILY_CHEST.id] = newbie_info, {
        'chest.isAutoOpen': 'false', 'chest.requiredKeys': newbie_price,
        'chest.background.gfx': small_art['chest.background.gfx'],
        'chest.background.gfx2': small_art['chest.background.gfx2'],
        'chest.dropContents': {'general': newbie_drop, 'gameEvents': {}},
    }
    return entries


def utc_day():
    return int(time.time() // 86400)


def _week(day):
    # Day zero was a Thursday. The journal's week starts on Monday UTC.
    return (day + 3) // 7


def targets(tier):
    """Three columns in order of difficulty. Scale damage/XP with owned tanks."""
    damage = (100, 150, 200, 300, 400, 500, 600, 700, 800, 900, 1000)[tier - 1]
    base_xp = (250, 350, 450, 550, 650, 750, 850, 950, 1050, 1150, 1250)[tier - 1]
    return {
        'damage': (2 * damage, 5 * damage, 9 * damage),
        'kills': (1, 2 + tier // 5, 3 + tier // 3),
        'wins': (1, 2, 3 + tier // 8),
        'survive': (1, 2, 3),
        'single_damage': (damage, damage * 3 // 2, damage * 5 // 2),
        'single_kills': (1, 2, 3 + (tier >= 6)),
        'xp_total': (base_xp * 2, base_xp * 4, base_xp * 7),
        'xp_battle': (base_xp, base_xp * 4 // 3, base_xp * 5 // 3),
        'win_streak': (2, 3, 4),
        'bonus_x2': (1, 2, 3),
        'play_battles': (2, 3, 5),
        'win_light': (1, 2, 3),
        'win_medium': (1, 2, 3),
        'win_heavy': (1, 2, 3),
        'win_td': (1, 2, 3),
    }


def reward_for(slot, tier):
    if slot == 1:
        return GarageReward(credits=5000 + 2500 * tier)
    if slot == 2:
        return GarageReward(free_xp=100 + 50 * tier, mystery_items={'xp_booster': 2})
    if slot == 3:
        return GarageReward(gold=25 * (1 + tier // 3), mystery_items={'credit_booster': 2})
    raise ValueError('Unknown quest slot')


def newbie_daily_reward(tier):
    """Balanced 3/3 milestone drop for Tier I–IV (avoids 20k Free XP jumps)."""
    return GarageReward(
        credits=15_000 + 5_000 * tier,
        free_xp=200 + 150 * tier,
        gold=50,
        mystery_items={'common_xp_booster': 3, 'common_credit_booster': 3},
    )


@dataclass(frozen=True)
class Quest:
    kind: str
    target: int
    progress: int = 0
    claimed: bool = False

    @property
    def complete(self):
        return self.progress >= self.target

    def advance(self, values):
        if self.complete:
            return self
        value = values.get(self.kind, 0)
        if self.kind in ('single_damage', 'single_kills', 'xp_battle'):
            total = max(self.progress, value)
        elif self.kind == 'win_streak':
            total = self.progress + 1 if value else 0
        else:
            total = self.progress + value
        return replace(self, progress=min(self.target, total))

    def declaration(self, ident, reward):
        name, param, icon = _TITLES[self.kind]
        if self.target == 1 and self.kind in ('wins', 'survive'):
            name, param = 'battlePass/' + name.split('/')[1] + '_end_1', 'progress'
        elif self.kind == 'bonus_x2' and self.target == 1:
            name, param = 'battlePass/bonusXP_end_1', 'progress'
        elif self.kind == 'play_battles':
            if self.target == 1:
                name = 'battlePass/playBattles_end_1'
            elif self.target >= 5:
                name = 'battlePass/playBattles_5_10'
            else:
                name = 'battlePass/playBattles_2_4'
        title = 'missionJournal/' + name
        # QuestsParser::UnpackQuestDecl (0x1b590c0, 0x1b5e050) takes a
        # flat reward map. Stuff names are keys, unlike command 134's receipt.
        bonus = {k: v for k, v in (('credits', reward.credits), ('freeXP', reward.free_xp),
                                    ('gold', reward.gold)) if v}
        bonus.update({MYSTERY_ITEMS[k].name: n for k, n in reward.mystery_items.items()})
        return dict(id=ident, tag='journal', imageType=icon, name_key=title,
                    description_key=title, requirements={param: self.target},
                    bonus=[dict(id='main', type='main', bonus=bonus)])


@dataclass(frozen=True)
class Journal:
    day: int
    generation: int
    tier: int
    highest_tier: int
    tasks: tuple[Quest, ...]
    daily_claimed: bool = False
    weekly_points: int = 0
    weekly_claimed: bool = False

    @property
    def expired(self):
        return self.day != utc_day()

    @property
    def level(self):
        # The 11.22 NewbieTaskJournalFinishedDialog names the first tier V purchase.
        return 2 if self.highest_tier >= 5 else 1

    @property
    def completed(self):
        return sum(t.complete for t in self.tasks)

    def advance(self, saved, report, *, vehicle_class=None, daily_x2=False):
        # The report also includes bots and both teams. Only the player's
        # entity contributes kills or a survived victory.
        own = next((v for v in report.get('vehicles', ())
                    if v['entity_id'] == report.get('vehicle_id')), {})
        damage = max(0, saved['damage'])
        kills = max(0, own.get('kills', 0))
        won = int(bool(saved['won']))
        economy = own.get('economy') or {}
        base_xp = max(0, int(economy.get('base_xp', own.get('xp', 0)) or 0))
        values = dict(
            damage=damage, single_damage=damage,
            kills=kills, single_kills=kills,
            wins=won, survive=int(bool(won and own.get('health', 0) > 0)),
            xp_total=base_xp, xp_battle=base_xp,
            win_streak=won, bonus_x2=int(bool(daily_x2 and won)),
            play_battles=1,
            win_light=int(bool(won and vehicle_class == 'lightTank')),
            win_medium=int(bool(won and vehicle_class == 'mediumTank')),
            win_heavy=int(bool(won and vehicle_class == 'heavyTank')),
            win_td=int(bool(won and vehicle_class == 'AT-SPG')),
        )
        tasks = tuple(t.advance(values) for t in self.tasks)
        newly_done = sum(t.complete for t in tasks) - self.completed
        points = min(JOURNAL_CHESTS['weekly'].target, self.weekly_points + newly_done)
        return replace(self, tasks=tasks, weekly_points=points)

    def ident(self, slot):
        # A same-day reset must invalidate buttons still in flight.
        return f'sb_{self.day}_{self.generation}_{slot}'

    def claim_args(self, slot):
        path = f'regular/journal/slots/{slot}/{self.ident(slot)}'
        return b'\x00\x01' + packed_blob(path.encode('ascii'))

    def claim_task(self, args):
        for slot, task in enumerate(self.tasks, 1):
            if args != self.claim_args(slot):
                continue
            if not task.complete or task.claimed:
                raise ValueError('Quest reward is not available')
            tasks = list(self.tasks)
            tasks[slot - 1] = replace(task, claimed=True)
            return replace(self, tasks=tuple(tasks)), reward_for(slot, self.tier)
        raise ValueError('Unknown or expired quest')

    def claim_milestone(self, period):
        if period == 'daily':
            eligible = self.completed == len(self.tasks) and not self.daily_claimed
        elif period == 'weekly':
            eligible = (self.level > 1 and self.weekly_points >= JOURNAL_CHESTS[period].target
                        and not self.weekly_claimed)
        else:
            raise ValueError('Unknown journal reward')
        if not eligible:
            raise ValueError('Journal reward is not available')
        changed = replace(self, **{period + '_claimed': True})
        if period == 'daily' and self.level == 1:
            return changed, newbie_daily_reward(self.tier), None
        return changed, None, JOURNAL_CHESTS[period].kind

    def claim_chest(self, period):
        changed, direct, kind = self.claim_milestone(period)
        if direct is not None:
            return changed, direct
        return changed, GarageReward(boxes={kind: 1})

    def add_to(self, data, previous=None):
        """Merge into a full Account sync or add only changed slots to a delta."""
        if previous == self:
            return
        if previous is not None and (previous.day, previous.generation) != (self.day, self.generation):
            previous = None
        decls, slots = {}, {}
        for slot, task in enumerate(self.tasks, 1):
            # Repeating a still-pending bonus increments the red badge again.
            if previous is not None and previous.tasks[slot - 1] == task:
                continue
            ident = self.ident(slot)
            if previous is None:
                decls[ident] = task.declaration(ident, reward_for(slot, self.tier))
            # 0x1b4b6d0, 0x1b5d240 and 0x1b4a2c0. An empty list clears
            # the pending bonus. Omitting it leaves the old claim button.
            pending = [dict(questId=ident, type='main')] if task.complete and not task.claimed else []
            slots[str(slot)] = dict(questId=ident, isActive=True,
                                    questProgress={'progress': {2: task.progress}},
                                    questBonuses=pending)
        if decls:
            data.setdefault('cache', {})['questsDeclarations'] = decls
        if previous is None or self.highest_tier != previous.highest_tier:
            data['questSystem'] = dict(journalLevel=dict(current=self.level, maxVehLevel=self.highest_tier))
        if slots:
            data.setdefault('questSystem', {})['subSystem'] = {'regular': {'journal': {'slots': slots}}}
        # Index 0 is the first chest. Its price belongs to the stuff catalog,
        # not to the key in dailyChests (0x1b478a0, 0x20ab140, 0x150a4d0).
        if (previous is not None and self.level == previous.level and self.completed == previous.completed
                and self.weekly_points == previous.weekly_points and self.daily_claimed == previous.daily_claimed
                and self.weekly_claimed == previous.weekly_claimed):
            return
        bonus = data.setdefault('dailyBonus', {})
        inventory = data.setdefault('inventory', {}).setdefault(14, {})
        for period, points, taken in (('daily', self.completed, self.daily_claimed),
                                      ('weekly', self.weekly_points, self.weekly_claimed)):
            chest = (NEWBIE_DAILY_CHEST if period == 'daily' and self.level == 1
                     else JOURNAL_CHESTS[period])
            enabled = period == 'daily' or self.level > 1
            bonus[period + 'Chests'] = {0: ((chest.id << 8) | 0xfe, taken)} if enabled else {}
            inventory[JOURNAL_POINTS[period].id] = (points or None) if enabled else None


def _load(db, account_id):
    row = db.execute('SELECT * FROM garage_quests WHERE account_id=?', (account_id,)).fetchone()
    if row is None:
        return None
    return Journal(row['day'], row['generation'], row['tier'], row['highest_tier'],
                   tuple(Quest(**task) for task in json.loads(row['tasks'])),
                   bool(row['daily_claimed']), row['weekly_points'], bool(row['weekly_claimed']))


def _save(db, account_id, board):
    tasks = json.dumps([asdict(t) for t in board.tasks], separators=(',', ':'))
    db.execute('''INSERT INTO garage_quests
        (account_id, day, generation, tier, highest_tier, tasks, daily_claimed, weekly_points, weekly_claimed)
        VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET
        day=excluded.day, generation=excluded.generation, tier=excluded.tier, highest_tier=excluded.highest_tier,
        tasks=excluded.tasks, daily_claimed=excluded.daily_claimed,
        weekly_points=excluded.weekly_points, weekly_claimed=excluded.weekly_claimed''',
        (account_id, board.day, board.generation, board.tier, board.highest_tier, tasks,
         board.daily_claimed, board.weekly_points, board.weekly_claimed))


def _generate(account_id, day, tier, previous, *, reset=False, owned_classes=()):
    generation = previous.generation + 1 if previous else 1
    rng = random.Random(f'{account_id}/{day}/{generation}')
    levels = targets(tier)
    prev_kinds = {t.kind for t in previous.tasks} if previous and not reset else set()
    class_pool = [CLASS_KIND_FOR[c] for c in sorted(set(owned_classes)) if c in CLASS_KIND_FOR]
    # Avoid repeating yesterday's kinds whenever enough fresh kinds exist.
    fresh_base = [k for k in BASE_KINDS if k not in prev_kinds]
    base_pool = fresh_base if len(fresh_base) >= 3 else list(BASE_KINDS)
    fresh_class = [k for k in class_pool if k not in prev_kinds]
    chosen = []
    # Include at most one class-specific mission when the player owns at least two classes.
    if len(class_pool) >= 2 and fresh_class and rng.random() < 0.45:
        chosen.append(rng.choice(fresh_class))
    rng.shuffle(base_pool)
    for kind in base_pool:
        if len(chosen) >= 3:
            break
        if kind not in chosen:
            chosen.append(kind)
    rng.shuffle(chosen)
    tasks = tuple(Quest(kind, levels[kind][i]) for i, kind in enumerate(chosen))
    same_week = not reset and previous and _week(day) == _week(previous.day)
    highest = max(tier, previous.highest_tier) if previous and not reset else tier
    return Journal(day, generation, tier, highest, tasks,
                   weekly_points=previous.weekly_points if same_week else 0,
                   weekly_claimed=previous.weekly_claimed if same_week else False)


def reset_to_starter(db, account_id):
    """Part of the garage reset transaction, including clearing both bonuses."""
    board = _generate(account_id, utc_day(), 1, _load(db, account_id), reset=True)
    _save(db, account_id, board)


class QuestService:
    def __init__(self, garage, catalog):
        self.garage = garage
        self.catalog = catalog

    def _tier(self, account_id):
        owned = {r[0] for r in self.garage.db.execute(
            'SELECT type_cd FROM garage_vehicles WHERE account_id=?', (account_id,))}
        tier = max((e['tier'] for e in self.catalog() if e['type_cd'] in owned), default=1)
        return min(MAX_VEHICLE_TIER, max(1, tier))

    def _owned_classes(self, account_id):
        owned = {r[0] for r in self.garage.db.execute(
            'SELECT type_cd FROM garage_vehicles WHERE account_id=?', (account_id,))}
        return tuple(sorted({
            e['vehicle_class'] for e in self.catalog()
            if e['type_cd'] in owned and e.get('vehicle_class') in CLASS_KIND_FOR
        }))

    def _vehicle_class(self, type_cd):
        for entry in self.catalog():
            if entry['type_cd'] == type_cd:
                return entry.get('vehicle_class')
        return None

    def _current(self, account_id, day, check_level):
        board = _load(self.garage.db, account_id)
        if board is None or board.day != day:
            return _generate(account_id, day, self._tier(account_id), board,
                             owned_classes=self._owned_classes(account_id))
        if check_level:
            # Buying tier V unlocks the standard tab without rerolling today's
            # objectives or changing the rewards already shown to the player.
            return replace(board, highest_tier=max(board.highest_tier, self._tier(account_id)))
        return board

    def current(self, account_id, *, check_level=True):
        day = utc_day()
        previous = _load(self.garage.db, account_id)
        if (previous and previous.day == day
                and (not check_level or self._tier(account_id) <= previous.highest_tier)):
            return previous

        def ensure(ctx):
            self.garage._require(ctx)
            board = self._current(account_id, day, check_level)
            _save(ctx.db, account_id, board)
            ctx.changed = True

        self.garage._run(account_id, None, dict(op='daily_quests'), ensure)
        return _load(self.garage.db, account_id)

    def record_battle(self, account_id, saved, report, *, daily_x2=False):
        # The result insert owns the transaction and its revision. No separate
        # commit: a failed insert or a retry can never award quest progress.
        db = self.garage.db
        if not db.in_transaction:
            raise RuntimeError('Quest progress requires the battle transaction')
        own = next((v for v in report.get('vehicles', ())
                    if v['entity_id'] == report.get('vehicle_id')), {})
        vclass = self._vehicle_class(own.get('vehicle_type')) if own.get('vehicle_type') else None
        board = self._current(account_id, utc_day(), False)
        _save(db, account_id, board.advance(saved, report, vehicle_class=vclass, daily_x2=daily_x2))

    def claim(self, account_id, *, args=None, period=None):
        """Eligibility, the receipt and every item/balance share BEGIN IMMEDIATE."""
        def build(_advance):
            db = self.garage.db
            board = _load(db, account_id)
            if board is None or board.expired:
                raise ValueError('The daily missions have refreshed')
            changed, reward = board.claim_task(args) if period is None else board.claim_chest(period)
            _save(db, account_id, changed)
            return reward

        state, _ = self.garage.grant_bundle(account_id, build)
        return state
