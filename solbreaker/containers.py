"""Blitz 11.22 storage. GGM product IDs, server kinds and stuff IDs are distinct."""
import time
from typing import NamedTuple

from . import black_boxes as black
from .daily_chests import DAILY_CHESTS


class Stuff(NamedTuple):
    id: int
    name: str


class XPCertificate(NamedTuple):
    id: int
    name: str
    xp: int
    upgrade: str | None


XP_CERTIFICATES = {
    'common': XPCertificate(358, 'commonCertificateForFreeXP', 200, 'rare'),
    'rare': XPCertificate(359, 'rareCertificateForFreeXP', 2300, 'unique'),
    'unique': XPCertificate(360, 'uniqueCertificateForFreeXP', 28_000, 'legendary'),
    'legendary': XPCertificate(361, 'legendaryCertificateForFreeXP', 350_000, None),
}
FUSION_COUNT = 10


BLACK_BOXES = {
    black.KINDS[n]: Stuff(ident, f'Chest_boss_{n:02d}_{2025 if n <= 2 else 2023}')
    for n, ident in enumerate(black.STUFF_IDS, 1)
}
CHESTS = {
    'mystic_1': Stuff(10288, 'mystery_box_lvl1_2025'),
    'mystic_2': Stuff(10380, 'mystery_Box_lvl2_2025'),
    'mystic_3': Stuff(8556, 'mystery_Box_lvl3_2024'),
    'mystic_grand': Stuff(8555, 'Mystery_Box_grand_2024'),
    'collect_all': Stuff(10303, 'All_prem_tanks_chest_v4'),
    'mega': Stuff(10289, 'all_stuff_chest_v3'),
    'black_box': BLACK_BOXES['black_box'],
    'snow_globe': Stuff(11844, 'chest_2027_snowglobe_SuperGame_v2'),
    'old_school': Stuff(33005, 'solbreaker_old_school'),
}
# Despite their names these are manually opened stuff_chest items in Other.
# They are neither shop products nor fusible Free XP certificates.
TANK_CERTIFICATES = {
    'mystery_certificate': Stuff(10342, 'Mystery_Box_token_V5'),
    'grand_certificate': Stuff(10341, 'Mystery_Box_token_Grand_2025'),
    black.CERTIFICATE: Stuff(6644, 'chest_boss_certificate'),
}
CERTIFICATE_TITLES = {
    'mystery_certificate': ('Мистический сертификат', 'Mystery Certificate'),
    'grand_certificate': ('Грандиозный мистический сертификат', 'Grand Mystery Certificate'),
    black.CERTIFICATE: ('Сертификат Чёрного ящика', 'Black Box Certificate'),
}
STORAGE_CHESTS = CHESTS | BLACK_BOXES | TANK_CERTIFICATES
CHEST_KINDS = {item.name: kind for kind, item in STORAGE_CHESTS.items()}
CHARMS = {
    'prx_mystery_box_lvl2': Stuff(6614, 'prx_mystery_box_lvl2'),
    'prx_mystery_box_lvl3': Stuff(6615, 'prx_mystery_box_lvl3'),
    'prx_mystery_box_grand': Stuff(8516, 'prx_mystery_box_grand'),
    'collect_all': Stuff(10300, 'proxy_progress_all_prem_tanks_chest_v4'),
    'mega': Stuff(2364, 'prx_chest_transformer'),
    black.TRACK: Stuff(6643, black.TRACK),
}
# Old shared progress stays on the III track. Grand starts on its own track.
CHARM_TRACKS = {
    'mystic_1': ('prx_mystery_box_lvl2', 15),
    'mystic_2': ('prx_mystery_box_lvl3', 10),
    'mystic_3': ('prx_mystery_box_grand', 10),
    'collect_all': ('collect_all', 10),
    'mega': ('mega', 10),
    **{black.KINDS[n]: (black.TRACK, black.LIMIT) for n in range(3, 10)},
}
CHARM_REWARDS = {'prx_mystery_box_lvl2': 'mystic_2', 'prx_mystery_box_lvl3': 'mystic_3',
                 'prx_mystery_box_grand': 'mystic_grand', black.TRACK: black.CERTIFICATE}
MYSTERY_ITEMS = {
    'gold_booster': Stuff(1349, 'rareStaticBoosterForGold'),
    'common_xp_booster': Stuff(25, 'commonBoosterForXp'),
    'rare_xp_booster': Stuff(26, 'rareBoosterForXp'),
    'common_free_xp_booster': Stuff(30, 'commonBoosterForFreeXp'),
    'rare_free_xp_booster': Stuff(31, 'rareBoosterForFreeXp'),
    'common_crew_booster': Stuff(35, 'commonBoosterForCrewXp'),
    'rare_crew_booster': Stuff(36, 'rareBoosterForCrewXp'),
    'common_recharge_booster': Stuff(47, 'commonBoosterRecharge'),
    'rare_recharge_booster': Stuff(48, 'rareBoosterRecharge'),
    'unique_recharge_booster': Stuff(49, 'uniqueBoosterRecharge'),
    'common_credit_booster': Stuff(207, 'commonStaticBoosterForCredits'),
    'rare_credit_booster': Stuff(208, 'rareStaticBoosterForCredits'),
    'xp_booster': Stuff(27, 'uniqueBoosterForXp'),
    'free_xp_booster': Stuff(32, 'uniqueBoosterForFreeXp'),
    'credit_booster': Stuff(209, 'uniqueStaticBoosterForCredits'),
    'avatar_unique': Stuff(2111, 'avatar_catcher_unique'),
    'avatar_legendary': Stuff(2110, 'avatar_catcher_legendary'),
    'avatar_animated': Stuff(6617, 'avatar_catcher_legendary_anim'),
    'profile_background': Stuff(6616, 'profile_skin_Mystery_Box'),
    'black_avatar': Stuff(6662, 'avatar_chest_boss_legendary_anim'),
    'black_background': Stuff(6661, 'profile_skin_chest_boss'),
}
PROJEKT_SKIN = Stuff(8517, 'skin_token_g162_project_kpz_07p_e')
ITEM_TITLES = {
    'gold_booster': ('Бустер золота', 'Gold Booster'),
    'crew_booster': ('Бустер опыта экипажа', 'Crew XP Booster'),
    'recharge_booster': ('Бустер перезарядки снаряжения', 'Consumable Cooldown Booster'),
    'xp_booster': ('Бустер боевого опыта', 'Combat XP Booster'),
    'free_xp_booster': ('Бустер свободного опыта', 'Free XP Booster'),
    'credit_booster': ('Бустер кредитов', 'Credit Booster'),
    'avatar_unique': ('Уникальный аватар', 'Epic avatar'),
    'avatar_legendary': ('Легендарный аватар', 'Legendary avatar'),
    'avatar_animated': ('Анимированный аватар', 'Animated avatar'),
    'profile_background': ('Мистический фон профиля', 'Mystery profile background'),
    'black_avatar': ('Аватар «Чёрный ящик»', 'Black Box avatar'),
    'black_background': ('Фон профиля «Чёрный ящик»', 'Black Box profile background'),
}
_BOOSTERS = {
    'gold_booster': ('staticBoosterForGold', 'gold', '4', {'goldBoostMin': 10, 'goldBoostMax': 20}),
    'xp_booster': ('boosterForXp', 'battle-xp', '0', {'economicBooster.xpBoostFactor': '1.9'}),
    'free_xp_booster': ('boosterForFreeXp', 'free-xp', '1', {'economicBooster.xpFreeBoostFactor': '6'}),
    'credit_booster': ('staticBoosterForCredits', 'credit', '3', {'creditsBoostMin': 10000, 'creditsBoostMax': 50000}),
}
for _grade, _xp, _free, _crew, _lo, _hi in (('common', '1.25', '2.5', '1.6', 3000, 14000),
                                            ('rare', '1.6', '4.5', '2.5', 7500, 35000)):
    _BOOSTERS[_grade + '_xp_booster'] = (
        'boosterForXp', 'battle-xp', '0', {'economicBooster.xpBoostFactor': _xp})
    _BOOSTERS[_grade + '_free_xp_booster'] = (
        'boosterForFreeXp', 'free-xp', '1', {'economicBooster.xpFreeBoostFactor': _free})
    _BOOSTERS[_grade + '_crew_booster'] = (
        'boosterForCrewXp', 'crew-xp', '2', {'economicBooster.xpAvBoostFactor': _crew})
    _BOOSTERS[_grade + '_credit_booster'] = (
        'staticBoosterForCredits', 'credit', '3', {'creditsBoostMin': _lo, 'creditsBoostMax': _hi})
for _grade, _factor in (('common', '0.1'), ('rare', '0.2'), ('unique', '0.3')):
    _BOOSTERS[_grade + '_recharge_booster'] = (
        'boosterRecharge', 'equipment', '0', {'battleBooster.reloadEqFactor': _factor})
for _key in _BOOSTERS:
    if _key not in ITEM_TITLES:
        ITEM_TITLES[_key] = ITEM_TITLES[_key.split('_', 1)[1]]

BOOSTER_BY_NAME = {MYSTERY_ITEMS[key].name: key for key in _BOOSTERS}
BOOSTER_RECHARGE_FACTOR = {
    'common_recharge_booster': 0.10,
    'rare_recharge_booster': 0.20,
    'unique_recharge_booster': 0.30,
}


def booster_slot_key(kind):
    if kind not in _BOOSTERS:
        raise ValueError(f'Unknown booster: {kind}')
    group = 'battle' if kind in BOOSTER_RECHARGE_FACTOR else 'econ'
    return f'{group}:{_BOOSTERS[kind][2]}'


_BOOSTER_SLOT_LAYOUT = {
    'economic': ('0', '1', '2', '3', '4'),
    'battle': ('0',),
}


def installed_boosters_sync(garage, *, delta=False):
    """Build native BoosterSlotData payload: {group: {slot_str: name_or_None}}."""
    active = garage.get('active_boosters') or {}
    groups = {'economic': {}, 'battle': {}}
    if delta:
        for group, slots in _BOOSTER_SLOT_LAYOUT.items():
            for slot in slots:
                groups[group][slot] = None
    for slot_key, kind in sorted(active.items()):
        item = MYSTERY_ITEMS.get(kind)
        if item is None:
            continue
        group_raw, _, slot = slot_key.partition(':')
        group = 'battle' if group_raw == 'battle' else 'economic'
        if slot:
            groups[group][slot] = item.name
    return {group: slots for group, slots in groups.items() if slots}

# The skin is applied to a newly granted tank. It only appears as a token in the preview.
REWARD_ART = {PROJEKT_SKIN.id, *(item.id for key, item in MYSTERY_ITEMS.items() if key not in _BOOSTERS)}

# Hidden progress counters shared by the two views of the personal journal.
JOURNAL_POINTS = {
    'daily': Stuff(4, 'solbreaker_daily_points'),
    'weekly': Stuff(5, 'solbreaker_weekly_points'),
}
# Command 126 has no subtitle. The stock reward panel can read the current
# Account's artefact counters. These hidden values last for one opening only,
# never enter the garage database, and are not part of the prize.
RECEIPT = {
    'compensation': Stuff(6, 'solbreaker_duplicate_gold'),
    'compensation_credits': Stuff(9, 'solbreaker_duplicate_credits'),
}


BULK_OPEN_MAX = 10
BULK_OPEN_COOLDOWN = 0.75


class ContainerOpenGuard:
    """Short per-account/per-chest cooldown after a bulk open to block rapid double-click drains."""

    def __init__(self, cooldown=BULK_OPEN_COOLDOWN, *, clock=time.monotonic):
        self.cooldown = float(cooldown)
        self._clock = clock
        self._recent = {}

    def check(self, account_id, kind):
        if self.cooldown <= 0:
            return
        now = self._clock()
        last = self._recent.get((account_id, kind))
        if last is not None and now - last < self.cooldown:
            raise ValueError('Container opening is already in progress')

    def record(self, account_id, kind):
        if self.cooldown <= 0:
            return
        now = self._clock()
        self._recent[(account_id, kind)] = now
        if len(self._recent) > 256:
            cutoff = now - self.cooldown
            self._recent = {k: ts for k, ts in self._recent.items() if ts > cutoff}


def storage_commands():
    """Canonical command 126 arguments. Never take amounts or track choices from the client."""
    import struct
    from .mercury import packed_blob
    result = {}
    bulk_one = b'\x01' + struct.pack('<q', BULK_OPEN_MAX)
    bulk_two = b'\x02' + struct.pack('<qq', BULK_OPEN_MAX, 0)
    for kind, item in STORAGE_CHESTS.items():
        name = packed_blob(item.name.encode('ascii'))
        # Plain chests and clients with a cached pre-progress catalog.
        result[b'\x00\x01' + name] = ('open', kind)
        result[bulk_one + b'\x01' + name] = ('open_bulk', kind)
        if kind in CHARM_TRACKS:
            track, _ = CHARM_TRACKS[kind]
            charm = packed_blob(CHARMS[track].name.encode('ascii'))
            # back_to_school_chest sends two zero int64s and three strings.
            tail = b'\x03' + name + packed_blob(b'default') + charm
            result[b'\x02' + bytes(16) + tail] = ('open', kind)
            result[bulk_two + tail] = ('open_bulk', kind)
    for grade, item in XP_CERTIFICATES.items():
        prefix = b'\x00\x02' + packed_blob(item.name.encode('ascii'))
        result[prefix + packed_blob(b'use')] = ('use', grade)
        if item.upgrade:
            result[prefix + packed_blob(b'combine')] = ('combine', grade)
    return result


def quantities(garage, *, delta):
    # InventoryData::SynchronizeData builds (id << 8) | 0xfe itself. Zero
    # quantities are deletions in the cache delta, including after a reset.
    result = {}
    for field, mapping in (('containers', STORAGE_CHESTS), ('container_charms', CHARMS),
                           ('xp_certificates', XP_CERTIFICATES), ('mystery_items', MYSTERY_ITEMS)):
        amounts = garage.get(field, {})
        for key, item in mapping.items():
            amount = amounts.get(key, 0)
            if amount or delta:
                result[item.id] = amount or None
    if delta:
        receipt = garage.get('opening', {})
        for key, item in RECEIPT.items():
            result[item.id] = receipt.get(key) or None
    return result


def opening_reward(drop):
    """Commands 126 and 134 consume flat reward dictionaries."""
    data = {key: value for key, value in (('gold', drop['gold']), ('credits', drop['credits']),
                                          ('freeXP', drop['free_xp'])) if value}
    if drop.get('premium_seconds'):
        data['premium'] = drop['premium_seconds']
    if drop['vehicle_cds']:
        data['vehicles'] = {cd: cd for cd in drop['vehicle_cds']}
    stuff = {XP_CERTIFICATES[grade].name: n for grade, n in drop['xp_certificates'].items()}
    stuff.update({TANK_CERTIFICATES[kind].name: n for kind, n in drop['tank_certificates'].items()})
    stuff.update({STORAGE_CHESTS[kind].name: n for kind, n in drop['boxes'].items()})
    stuff.update({MYSTERY_ITEMS[key].name: n for key, n in drop.get('mystery_items', {}).items()})
    # 11.22 consumes the active chest's requiredStuff as progress. The box
    # earned on the final step is a separate, visible reward in this receipt.
    if drop['kind'] in CHARM_TRACKS:
        track, target = CHARM_TRACKS[drop['kind']]
        earned = drop['charms'].get(track, 0)
        if earned:
            snapshot = drop.get('snapshot')
            if isinstance(snapshot, dict):
                after = snapshot.get('container_charms', {}).get(track, 0)
                before = (after - earned) % target
                if before + earned > target:
                    earned = target - before
            if earned > 0:
                stuff[CHARMS[track].name] = earned
    if stuff:
        data['stuff'] = stuff
    if drop['duplicates']:
        # 11.22 uses this map for vehicle cards. The currency totals above
        # already include compensation.
        data['compensations'] = {'vehicles': drop['duplicates']}
    return data


def opening_details(drop):
    return {
        'compensation': sum(p.get('gold', 0) for p in drop['duplicates'].values()),
        'compensation_credits': sum(p.get('credits', 0) for p in drop['duplicates'].values()),
    }


def _black_description(level, ru):
    if level == 10:
        return ('250 000 золота, 500 000 свободного опыта, аватар, фон профиля и сертификат на танк. '
                'Открой сертификат в Хранилище.' if ru else
                '250,000 gold, 500,000 Free XP, an avatar, a profile background and a vehicle certificate. '
                'Open the certificate in Storage.')
    targets = ', '.join(f'{black.ROMAN[black.LEVELS[child]]} ({chance:.0%})'
                        for child, chance in black.UPGRADES[level])
    low = sum(r[0] for r in black.XP[level])
    high = sum(r[-1] for r in black.XP[level])
    text = (f'Золото, бустеры золота и {low}–{high} свободного опыта. '
            f'В Хранилище может выпасть ящик {targets}.' if ru else
            f'Gold, Gold boosters and {low}–{high} Free XP. '
            f'You may also receive Black Box {targets} in Storage.')
    if level >= 3:
        text += (' Ящики III–IX дают по талисману. За 33 получишь сертификат на танк.' if ru else
                 ' Boxes III–IX each grant a charm. Collect 33 for a vehicle certificate.')
    return text


def storage_labels(lang):
    from .market import CONTAINER_OFFERS, _PRODUCTS_BY_ACTION, _localization
    from .mystery import MYSTIC_CERTIFICATES
    ru = lang == 'ru'
    labels = {}
    limits = dict(CHARM_TRACKS.values())
    labels['Story/Step/Repeats/Left'] = 'Осталось %(value)' if ru else '%(value) left'
    for kind, chest in DAILY_CHESTS.items():
        key = f'Local/Storage/{chest.id}'
        labels[key + '/Title'] = chest.ru if ru else chest.en
        labels[key + '/Description'] = (
            'Одна основная награда и отдельный шанс на сертификат свободного опыта.' if ru else
            'One main reward and a separate chance of a Free XP certificate.')
        labels[key + '/Source'] = {
            'daily_small': ('Бесплатно трижды в сутки, с интервалом 7 минут. Обновление в 00:00 UTC.',
                            'Free three times a day, 7 minutes apart. Resets at 00:00 UTC.'),
            'daily_big': ('Бесплатно каждые 60 часов.', 'Free every 60 hours.'),
            'daily_huge': ('Бесплатно каждые 6 дней 12 часов.', 'Free every 6 days and 12 hours.'),
        }[kind][0 if ru else 1]
    labels['Local/Storage/Duplicate'] = 'Компенсация за технику' if ru else 'Duplicate compensation'
    labels['Local/Storage/Gold'] = 'золота' if ru else 'gold'
    labels['Local/Storage/Credits'] = 'кредитов' if ru else 'credits'
    labels['Local/Storage/Guaranteed'] = 'Гарантированная награда получена!' if ru else 'Guaranteed reward received!'
    for kind, item in CHESTS.items():
        product = _PRODUCTS_BY_ACTION['container:' + kind]
        name, description = product[lang]
        # The closed-box slider has no native stuff.quantity. Resolve the
        # title and count by server SKU, even if the client reorders offers.
        for sku, amount, _ in CONTAINER_OFFERS.get(product['id'], ()):
            labels[f'Local/Shop/Name/{sku}'] = name
            labels[f'Local/Shop/Quantity/{sku}'] = f'×{amount}'
        if kind in CHARM_TRACKS:
            track, _ = CHARM_TRACKS[kind]
            # Use the same localized odds as GGM, with a live count from AccountData.
            template = _localization(product, lang, {track: '%(count)'})
            labels[f"Local/Shop/Progress/{product['id']}"] = template['full_description']
        if kind == 'black_box':
            continue
        if kind == 'mystic_1':
            description += (' При покупке набора первый контейнер откроется сразу. Бонусные контейнеры открывай вручную.' if ru
                            else ' When buying a bundle, the first box opens immediately. Open bonus boxes manually.')
        if kind in MYSTIC_CERTIFICATES:
            odds = round(100 * MYSTIC_CERTIFICATES[kind])
            description = (f'{odds}% — Мистический сертификат на танк V–X. Открой его отдельно. ' if ru else
                           f'{odds}% for a Mystery Certificate. Open it separately for a Tier V–X tank. ') + description
        labels[f'Local/Storage/{item.id}/Title'] = name
        labels[f'Local/Storage/{item.id}/Description'] = description
    for kind, item in BLACK_BOXES.items():
        level = black.LEVELS[kind]
        labels[f'Local/Storage/{item.id}/Title'] = ('Чёрный ящик ' if ru else 'Black Box ') + black.ROMAN[level]
        labels[f'Local/Storage/{item.id}/Description'] = _black_description(level, ru)
    for kind, item in TANK_CERTIFICATES.items():
        if kind == black.CERTIFICATE:
            labels[f'Local/Storage/{item.id}/Title'] = CERTIFICATE_TITLES[kind][0 if ru else 1]
            labels[f'Local/Storage/{item.id}/Description'] = (
                'Открой, чтобы получить один случайный танк VIII–X уровня. Все машины равновероятны.' if ru else
                'Open for one random Tier VIII–X vehicle. All vehicles have equal odds.')
            continue
        grand = kind == 'grand_certificate'
        tiers = 'VII–X' if grand else 'V–X'
        labels[f'Local/Storage/{item.id}/Title'] = CERTIFICATE_TITLES[kind][0 if ru else 1]
        labels[f'Local/Storage/{item.id}/Description'] = (
            f'Открой, чтобы получить один случайный премиумный или коллекционный танк {tiers} уровня. '
            'За повтор премиумного танка ты получишь кредиты, за коллекционный — золото.' if ru else
            f'Open for one random Tier {tiers} Premium or Collector tank. '
            'Duplicates pay credits for Premium tanks and gold for Collector tanks.')
    for track, item in CHARMS.items():
        target = CHARM_REWARDS.get(track)
        name = (labels[f'Local/Storage/{STORAGE_CHESTS[target].id}/Title'] if target
                else _PRODUCTS_BY_ACTION['container:' + track][lang][0])
        count = limits[track]
        if target:
            noun = 'талисмана' if track == black.TRACK else 'талисманов'
            description = (f'Собери {count} {noun}. Открой награду в Хранилище.' if ru
                           else f'Collect {count} charms to receive a reward. Open it separately in Storage.')
        else:
            description = (f'За {count} талисманов ты получишь премиумный или коллекционный танк V–X.' if ru else
                           f'Collect {count} charms for a Tier V–X Premium or Collector tank.')
        labels[f'Local/Storage/{item.id}/Title'] = ('Талисман • ' if ru else 'Charm • ') + name
        labels[f'Local/Storage/{item.id}/Description'] = description
    for item in XP_CERTIFICATES.values():
        amount = f'{item.xp:,}'.replace(',', '\u00a0') if ru else f'{item.xp:,}'
        labels[f'Local/Storage/{item.id}/Title'] = (
            f'Сертификат на {amount} ед. свободного опыта' if ru else f'{amount} Free XP Certificate')
        labels[f'Local/Storage/{item.id}/Description'] = (
            f'Используй, чтобы получить {amount} ед. свободного опыта.' if ru else
            f'Use this certificate to receive {amount} Free XP.')
    for key, item in MYSTERY_ITEMS.items():
        labels[f'Local/Storage/{item.id}/Title'] = ITEM_TITLES[key][0 if ru else 1]
        labels[f'Local/Storage/{item.id}/Description'] = (
            'Награда из контейнера.' if ru else 'A container reward.')
    labels[f'Local/Storage/{PROJEKT_SKIN.id}/Title'] = (
        'Легендарный камуфляж Projekt 07P(E)' if ru else 'Projekt 07P(E) Legendary camouflage')
    labels[f'Local/Storage/{PROJEKT_SKIN.id}/Description'] = (
        'Устанавливается вместе с новым танком.' if ru else 'Applied when the new tank is delivered.')
    return labels


def _charm_bonus(track, preview):
    bonus = dict(vehicles={}, premium={}, stuff={})
    if track in CHARM_REWARDS:
        bonus['stuff'][STORAGE_CHESTS[CHARM_REWARDS[track]].name] = {1: 1.0}
    else:
        # Local Collect and Mega guarantees use the same V–X pool and
        # duplicate compensation as a direct hit, with no miss branch.
        pool = preview['vehicles']
        bonus['vehicles'] = {cd: [dict(entries[0], chance=1 / len(pool))]
                             for cd, entries in pool.items()}
    return {'general': bonus, 'gameEvents': {}}


def storage_catalog(origin, game, vehicles):
    """Build the same descriptions for initial command 312 and the 300 shop diff."""
    from .market import _ART_ROOT, _PRODUCTS_BY_ACTION, _content_url, _override_url
    from .progression import container_previews

    def fields(item, icon=None):
        info = dict(id=item.id, name=item.name, purePrototype=False, grade='legendary',
                    tabId='chests', visibleInStorage=True, visibleInShop=True,
                    titleString=f'Local/Storage/{item.id}/Title',
                    descriptionString=f'Local/Storage/{item.id}/Description')
        if icon:
            info.update(iconUrl=icon, iconUrlGfx2=icon)
        return info

    previews = container_previews(vehicles)
    entries = {}
    for slot, (kind, chest) in enumerate(DAILY_CHESTS.items()):
        icon = _override_url(chest.id, origin, game) or f'{origin}{_ART_ROOT}/daily/{chest.id}.png'
        info = fields(chest, icon)
        info.update(type='chest', prototype='dailyBonusChest', grade=chest.grade,
                    dailyBonusChestSlot=slot, cooldown=chest.minutes, buyPrices={chest.currency: float(chest.price)},
                    openable='#common:DialogButton/Open', code={'default': 'stuff_chest'},
                    obtainingMethods=f'Local/Storage/{chest.id}/Source')
        if kind == 'daily_small':
            info['freeExecutionsLimit'] = 3
        bg = f'{origin}{_ART_ROOT}/daily/{chest.id}-detail.png'
        entries[chest.id] = info, {
            'chest.requiredKeys': {}, 'chest.background.gfx': bg, 'chest.background.gfx2': bg,
            'chest.dropContents': {'general': previews[kind], 'gameEvents': {}},
        }
    for kind, item in STORAGE_CHESTS.items():
        if kind in TANK_CERTIFICATES:
            # Use the stock vehicle certificate sprite in an unmodified client.
            background = 3006 if kind == black.CERTIFICATE else 3009 if kind == 'grand_certificate' else 3002
            icon = _override_url(item.id, origin, game)
            info = fields(item, icon)
            if not icon:
                info['icon'] = 'TankCertificate_1'
        elif kind in BLACK_BOXES and kind != 'black_box':
            background = 3006
            icon = _override_url(item.id, origin, game) or f'{origin}{_ART_ROOT}/box/{item.id}.png'
            info = fields(item, icon)
        else:
            product = _PRODUCTS_BY_ACTION['container:' + kind]
            background = product['id']
            info = fields(item, _content_url(product, origin, game))
        info.update(type='chest', prototype='chest', code={'default': 'stuff_chest'},
                    openable='#common:DialogButton/Open')
        # 11.22 opens the first visible chest right after a GGM purchase.
        # Keep singles in Storage. Only the Mystery bundle opens its first box.
        info['visibleInShop'] = kind.startswith('mystic_') or kind not in CHESTS
        bg = f'{origin}{_ART_ROOT}/{background}-detail.png'
        props = {
            'chest.isAutoOpen': 'false',
            'chest.requiredKeys': {},
            'chest.background.gfx': bg,
            'chest.background.gfx2': bg,
            'chest.dropContents': {'general': previews[kind], 'gameEvents': {}},
        }
        if kind in CHARM_TRACKS:
            track, limit = CHARM_TRACKS[kind]
            info.update(prototype='backToSchoolChest', code={'default': 'back_to_school_chest'})
            props.update({
                'backToSchoolChest.requiredKeys': {},
                'backToSchoolChest.requiredStuff': {CHARMS[track].name: float(limit)},
                'backToSchoolChest.bonusDropContents': _charm_bonus(track, previews[kind]),
            })
        # The 11.22 client selects its normal scene and material when both
        # overrides are absent. Only the Snow Globe specifies its own scene.
        if kind == 'snow_globe':
            props['chest.overrides.scene'] = '~res:/3d/Maps/chestball/chestball.sc2'
        entries[item.id] = info, props
    for track, limit in dict(CHARM_TRACKS.values()).items():
        item = CHARMS[track]
        info = fields(item, _override_url(item.id, origin, game) or f'{origin}{_ART_ROOT}/charm-{item.id}.png')
        info.update(type='resource', prototype='proxy_currency')
        entries[item.id] = info, {'proxy_currency.amount': str(limit), 'proxy_currency.required': str(limit)}
    for key, item in MYSTERY_ITEMS.items():
        info = fields(item)
        info['tabId'] = 'other'
        if key in _BOOSTERS:
            prototype, sprite, slot, parameters = _BOOSTERS[key]
            grade = next(g for g in ('common', 'rare', 'unique') if item.name.startswith(g))
            info.update(type='booster', prototype=prototype, icon='boosters/booster_' + sprite, grade=grade)
            group = 'battle' if prototype == 'boosterRecharge' else 'economic'
            props = {'booster.boosterSlot': slot, 'booster.boosterGroup': group, **parameters}
        else:
            icon = _override_url(item.id, origin, game) or f'{origin}{_ART_ROOT}/reward-{item.id}.png'
            info.update(iconUrl=icon, iconUrlGfx2=icon)
            if key in ('profile_background', 'black_background'):
                info.update(type='profile_background', prototype='profile_background', tabId='certificates')
                props = {'decoration.purpose': 'profile', 'decoration.slotNames.slotName': 'background',
                         'decoration.slotName': 'background'}
                for suffix in ('gfx', 'gfx2'):
                    props['profile_background.background.' + suffix] = icon
                    props['profile_background.backgroundFullScreen.' + suffix] = icon
            else:
                info.update(type='player_avatar', prototype='player_avatar', tabId='avatars',
                            grade='unique' if key == 'avatar_unique' else 'legendary')
                props = {'player_avatar.avatarCategory': 'premium', 'player_avatar.avatarPriority': str(item.id),
                         'player_avatar.image.gfx': icon, 'player_avatar.image.gfx2': icon}
        entries[item.id] = info, props
    skin = PROJEKT_SKIN
    info = fields(skin, _override_url(skin.id, origin, game) or f'{origin}{_ART_ROOT}/reward-{skin.id}.png')
    info.update(type='camo_unlock', prototype='certificate', tabId='certificates', visibleInStorage=False)
    entries[skin.id] = info, {'certificate.camoUnlock': 'skin_g162_project_kpz_07p_e',
                              'certificate.requiredVehicle': 'germany:G162_Project_Kpz_07P_E',
                              'certificate.slots': '0', 'certificate.premium': '0',
                              'certificate.gold': '0', 'certificate.credits': '0'}
    for grade, item in XP_CERTIFICATES.items():
        info = dict(id=item.id, name=item.name, purePrototype=False, grade=grade,
                    type='certificate_freeXP', prototype='certificate', tabId='certificates',
                    visibleInStorage=True, visibleInShop=True, icon='CertificateFreeExp',
                    titleString=f'Local/Storage/{item.id}/Title',
                    descriptionString=f'Local/Storage/{item.id}/Description',
                    useable='#common:DialogButton/Use', code={'default': 'certificate_bonus'})
        props = {'certificate.' + key: '0' for key in ('gold', 'premium', 'credits', 'slots')}
        props['certificate.freeXP'] = str(item.xp)
        if item.upgrade:
            info.update(combineable='#common:DialogButton/Combine',
                        code=dict(default='stuff_fusion', use='certificate_bonus', combine='stuff_fusion'))
            props['part_for_fusion.required'] = str(FUSION_COUNT)
            props['part_for_fusion.reward'] = XP_CERTIFICATES[item.upgrade].name
        entries[item.id] = info, props
    for item in (*JOURNAL_POINTS.values(), *RECEIPT.values()):
        entries[item.id] = dict(id=item.id, name=item.name, type='resource', prototype='proxy_currency',
                                grade='common', tabId='other', visibleInStorage=False, visibleInShop=False), {}
    return entries
