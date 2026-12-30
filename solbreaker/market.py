"""Local WebMarket (GGM API) for Solbreaker shop, Null's-style packs and containers."""
from datetime import datetime, timezone
from hashlib import sha256
from itertools import count
import json
import re
import time

from .build_info import SERVER_NAME, LEGACY_SERVER_NAME
from .containers import (BLACK_BOXES, CHARMS, CHARM_TRACKS, CHESTS, ITEM_TITLES, MYSTERY_ITEMS, REWARD_ART,
                         TANK_CERTIFICATES, XP_CERTIFICATES)
from .daily_chests import DAILY_CHESTS, DAILY_IDS
from .garage import InsufficientGold
from .mystery import MYSTERY_DRAWS, MYSTIC_CERTIFICATES, MYSTIC_XP_COUNT, prize_chances

_ART_ROOT = "/market/art/v5"
_ART_PATH = re.compile(rf"{_ART_ROOT}/(100[123]|200[123]|210[123]|300[1-9])(-detail|-icon(?:-[0-9a-f]{{16}})?)?\.png")
_CHARM_PATH = re.compile(rf"{_ART_ROOT}/charm-([0-9]{{1,5}})\.png")
_REWARD_PATH = re.compile(rf"{_ART_ROOT}/reward-([0-9]{{1,5}})\.png")
_OVERRIDE_IDS = {item.id for item in (*TANK_CERTIFICATES.values(), *CHARMS.values())} | REWARD_ART
_DAILY_PATH = re.compile(rf"{_ART_ROOT}/daily/(8[012])(-card|-detail)?\.png")
_EARNED_BOX_IDS = {item.id for kind, item in BLACK_BOXES.items() if kind not in CHESTS}
_EARNED_BOX_PATH = re.compile(rf"{_ART_ROOT}/box/([0-9]{{1,5}})\.png")
_OVERRIDE_IDS.update(_EARNED_BOX_IDS)
_OVERRIDE_IDS.update(DAILY_IDS)
_OVERRIDE_IDS.update(9000 + ident for ident in DAILY_IDS)
_SUPPLEMENT_IDS = '|'.join(map(str, sorted(_OVERRIDE_IDS)))
_SUPPLEMENT_PATH = re.compile(rf"{_ART_ROOT}/({_SUPPLEMENT_IDS})-icon-([0-9a-f]{{16}})\.png")
_ORDER_IDS = count(time.time_ns() // 1_000_000)
_PURCHASE_STATUS_RE = re.compile(r'^/market/api/v1/purchases/([0-9]{1,19})/?$')


def configure_market(config, origin):
    """Route every GGM prerequisite to this server, including existing labs."""
    names = set(config['Regions'])
    if names not in ({SERVER_NAME}, {LEGACY_SERVER_NAME}):
        raise ValueError('Expected the isolated Solbreaker region')
    region = config['Regions'][next(iter(names))]
    ggm = region.setdefault("ggmCredits", {})
    for key in ("tokenUrl", "payUrl", "frontierUrl", "notificationCenterUrl"):
        ggm[key] = origin + "/market/"
    ggm.update(client_id="solbreaker-local", client_secret="local-only")


def _currencies(**amounts):
    return {name: dict(type='currency', name=name, amount=amount, attributes={})
            for name, amount in amounts.items()}


_TOP_UP = dict(gold=100_000, credits=50_000_000, free_xp=5_000_000)
_STARTER = dict(gold=500, credits=50_000)
_STARTER_PREMIUM_SECONDS = 86_400
_DEFINITIONS = (
    # Section 1001: Null's Brawl-style Quick Start
    {
        "id": 2001,
        "section": 1001,
        "action": "unlock_all",
        "price_gold": 1,
        "color": "#6354bd",
        "sprite": "~res:/Gfx/UI/BigTankIcons/ussr-IS-7",
        "ru": ("Открыть все танки", "Добавляет в ангар все недостающие танки. Если вся техника уже есть, золото вернётся."),
        "en": ("Unlock All Tanks", "Adds all missing vehicles to your garage. If you already own them all, the gold is refunded."),
        "add_preview": {},
    },
    {
        "id": 2002,
        "section": 1001,
        "action": "grant_resources",
        "price_gold": 1,
        "color": "#cb811f",
        "sprite": "~res:/Gfx/Lobby/currency/currency_gold_xl",
        "ru": ("Пополнить ресурсы", "Выдаёт +100 000 золота, +50 000 000 кредитов и +5 000 000 свободного опыта."),
        "en": ("Top Up Resources", "Grants +100,000 gold, +50,000,000 credits and +5,000,000 free XP."),
        "add_preview": _TOP_UP,
    },
    {
        "id": 2003,
        "section": 1001,
        "action": "reset_account",
        "price_gold": 1,
        "color": "#af354e",
        "sprite": "~res:/Gfx/UI/BigTankIcons/ussr-T-26",
        "ru": ("Полный сброс аккаунта · удалит технику и ресурсы", "Режим «нулёвка»: сбросит технику, исследования, опыт, контейнеры, сертификаты, талисманы и прогресс задач за день и неделю. Останутся 3 стартовых танка I уровня (Т-26, Pz. II, M2 Light), 500 золота, 50 000 кредитов и 1 день премиум-аккаунта. Отменить сброс нельзя."),
        "en": ("Full Account Reset · Wipes All Tanks & Resources", "Zero-Start mode: resets vehicles, research, XP, containers, certificates, charms and daily and weekly mission progress. You keep 3 Tier I starter tanks (T-26, Pz. II, M2 Light), 500 gold, 50,000 credits and 1 day of Premium Account. This cannot be undone."),
        "short_description": {
            "ru": "Удалит всю технику, ресурсы и прогресс без возможности отмены. Останутся 3 танка I уровня, 500 золота и 50 000 кредитов.",
            "en": "Permanently wipes all vehicles, resources and progress. Leaves 3 Tier I tanks, 500 gold and 50,000 credits.",
        },
        "add_preview": _STARTER,
    },
    # Section 1003: Premium Account (+50% battle XP & credits)
    {
        "id": 2101,
        "section": 1003,
        "action": "premium:1",
        "price_gold": 250,
        "color": "#c9962b",
        "sprite": "~res:/Gfx/UI/BuyPremiumBanner/Banner+50",
        "ru": ("Премиум аккаунт · 1 день", "Даёт +50% к опыту и кредитам за каждый бой в течение 24 часов. Суммируется с уже активным временем."),
        "en": ("Premium Account · 1 Day", "Grants +50% XP and credits per battle for 24 hours. Stacks with active time."),
        "add_preview": {},
    },
    {
        "id": 2102,
        "section": 1003,
        "action": "premium:7",
        "price_gold": 1250,
        "color": "#d69e2e",
        "sprite": "~res:/Gfx/UI/BuyPremiumBanner/Banner+50",
        "ru": ("Премиум аккаунт · 7 дней", "Даёт +50% к опыту и кредитам за каждый бой на 7 дней. Суммируется с уже активным временем."),
        "en": ("Premium Account · 7 Days", "Grants +50% XP and credits per battle for 7 days. Stacks with active time."),
        "add_preview": {},
    },
    {
        "id": 2103,
        "section": 1003,
        "action": "premium:30",
        "price_gold": 2500,
        "color": "#e0a82e",
        "sprite": "~res:/Gfx/UI/BuyPremiumBanner/Banner+50",
        "ru": ("Премиум аккаунт · 30 дней", "Даёт +50% к опыту и кредитам за каждый бой на 30 дней. Суммируется с уже активным временем."),
        "en": ("Premium Account · 30 Days", "Grants +50% XP and credits per battle for 30 days. Stacks with active time."),
        "add_preview": {},
    },
    # Section 1002: Containers (order is shared with the native grid).
    {
        "id": 3001,
        "section": 1002,
        "action": "container:mystic_1",
        "price_gold": 500,
        "color": "#2278b9",
        "ru": ("Мистический контейнер I", "Каждое открытие даёт 1 талисман. За 15 получишь Мистический II в Хранилище."),
        "en": ("Mystery Box I", "Each opening grants 1 charm. Collect 15 to receive Mystery Box II in Storage."),
        "add_preview": {},
    },
    {
        "id": 3008,
        "section": 1002,
        "action": "container:mystic_2",
        "color": "#098967",
        "ru": ("Мистический контейнер II",
               "Каждое открытие даёт 1 талисман Мистического III. За 10 получишь Мистический III в Хранилище."),
        "en": ("Mystery Box II",
               "Each box gives 1 Mystery Box III charm. Collect 10 to receive Mystery Box III in Storage."),
        "add_preview": {},
    },
    {
        "id": 3002,
        "section": 1002,
        "action": "container:mystic_3",
        "color": "#9a4aba",
        "ru": ("Мистический контейнер III",
               "Каждое открытие даёт 1 талисман Грандиозного. За 10 получишь Грандиозный мистический контейнер в Хранилище."),
        "en": ("Mystery Box III",
               "Each box gives 1 Grand charm. Collect 10 to receive a Grand Mystery Box in Storage."),
        "add_preview": {},
    },
    {
        "id": 3009,
        "section": 1002,
        "action": "container:mystic_grand",
        "color": "#bd8126",
        "ru": ("Грандиозный мистический контейнер",
               "Гарантированы Projekt 07P(E) с легендарным камуфляжем и Грандиозный мистический сертификат. "
               "Открой сертификат отдельно в Хранилище, чтобы получить один из 37 танков VII–X. Все равновероятны."),
        "en": ("Grand Mystery Box",
               "Guaranteed Projekt 07P(E) with Legendary camouflage and a Grand Mystery Certificate. "
               "Open the certificate separately in Storage for one of 37 equally likely Tier VII–X tanks."),
        "add_preview": {},
    },
    {
        "id": 3003,
        "section": 1002,
        "action": "container:collect_all",
        "price_gold": 1500,
        "color": "#087b85",
        "ru": ("Собери их все!",
               "5% — премиумный или коллекционный танк V–X.\nПрямого дропа золота нет.\n"
               "При промахе (95%) выпадают 1 талисман, кредиты и 20, 50 или 100 тыс. свободного опыта "
               "с равными шансами. За 10 талисманов гарантирован танк V–X."),
        "en": ("Collect 'Em All Container",
               "5% for a Tier V–X Premium or Collector tank. No direct gold drops.\n"
               "On a miss (95%), get 1 charm, credits and an equal chance of 20,000, 50,000 or 100,000 free XP. "
               "10 charms guarantee a Tier V–X tank."),
        "add_preview": {},
    },
    {
        "id": 3004,
        "section": 1002,
        "action": "container:mega",
        "price_gold": 3000,
        "color": "#bc5038",
        "ru": ("Мегаконтейнер",
               "5% — премиумный или коллекционный танк V–X. При промахе (95%) даются золото и 1 талисман. "
               "За 10 талисманов гарантирован танк V–X."),
        "en": ("Mega Container",
               "5% for a Tier V–X Premium or Collector tank. A miss (95%) grants gold and 1 charm. "
               "10 charms guarantee a Tier V–X tank."),
        "add_preview": {},
    },
    {
        "id": 3006,
        "section": 1002,
        "action": "container:black_box",
        # Fully opening I–X averages 402.73 raw gold per I, plus boosters
        # and a share of the certificate. Keep all pack sizes at this rate.
        "price_gold": 500,
        "color": "#aa6929",
        "ru": ("Чёрный ящик I",
               "Золото — 100 (50%), 200 (20%), 300 (15%), 400 (10%) или 500 (5%).\n"
               "Также получишь 755–1 000 свободного опыта и 2 или 3 бустера золота.\n"
               "На I–VIII шанс получить ящик на один уровень выше — 20%, на два — 5%. С IX на X — 25%. "
               "Новый ящик остаётся в Хранилище. Открой его отдельно.\n"
               "Ящики III–IX дают по талисману. За 33 получишь сертификат на танк.\n"
               "В X — 250 000 золота, 500 000 свободного опыта, фон, аватар и сертификат. "
               "В сертификате 10 машин VIII–X с равными шансами. За повтор — 1 500 000 кредитов "
               "или от 3 750 до 7 500 золота."),
        "en": ("Black Box I",
               "Gold — 100 (50%), 200 (20%), 300 (15%), 400 (10%) or 500 (5%).\n"
               "Also grants 755–1,000 Free XP and 2 or 3 Gold boosters.\n"
               "I–VIII have a 20% chance to award a box one level higher and 5% for two levels higher. "
               "IX has a 25% chance for X. Open each new box separately in Storage.\n"
               "III–IX each grant a charm. Collect 33 for a vehicle certificate.\n"
               "X grants 250,000 gold, 500,000 Free XP, a background, an avatar and a certificate. "
               "The certificate contains 10 equally likely Tier VIII–X vehicles. Duplicate compensation "
               "is 1,500,000 credits or 3,750 to 7,500 gold."),
        "add_preview": {},
    },
    {
        "id": 3007,
        "section": 1002,
        "action": "container:snow_globe",
        "price_gold": 25_000,
        "color": "#367acc",
        "ru": ("Снежный шар",
               "100% — премиумный или коллекционный танк.\n"
               "VII — 25%, VIII — 45%, IX — 18%, X — 12%."),
        "en": ("Snow Globe",
               "100% chance of a Premium or Collector tank.\n"
               "VII 25%, VIII 45%, IX 18%, X 12%."),
        "add_preview": {},
    },
    {
        "id": 3005,
        "section": 1002,
        "action": "container:old_school",
        "price_gold": 1000,
        "color": "#97834a",
        "ru": ("Контейнер «Old School»",
               "35% — редкий премиумный или коллекционный танк I–IV. За повтор — золото или кредиты в зависимости от танка. "
               "В остальных случаях (65%) выпадают кредиты или свободный опыт."),
        "en": ("Old School Container",
               "35% for a rare Tier I–IV Premium or Collector tank. Duplicates pay gold or credits depending on the tank. "
               "Otherwise (65%) receive credits or free XP."),
        "add_preview": {},
    },
)

NATIVE_SHOP_SPRITES = tuple(p['sprite'] for p in _DEFINITIONS if 'sprite' in p)
# Keep earned boxes in the inventory catalogue and art routes, never in the
# purchase lookup. Each slider choice is one order for a fixed pack.
_PRODUCTS_BY_ACTION = {p["action"]: p for p in _DEFINITIONS}
_ART_BY_ID = {p["id"]: p for p in _DEFINITIONS}
MYSTERY_OFFERS = ((3001, 2, 500), (3105, 5, 1500), (3110, 10, 3500),
                  (3120, 20, 7500), (3125, 25, 10000), (3135, 35, 17500))
CONTAINER_PACK_SIZES = (1, 2, 5, 10, 20, 25, 35)


def _container_offers(base):
    """Keep the original single SKU. Additional SKUs encode the family and quantity."""
    if base['id'] == 3001:
        return MYSTERY_OFFERS
    # E.g. 3006 is one Black Box, 3605 is five. Never decode a user-supplied
    # number into a sale. Only the exact entries in _PRODUCTS_BY_ID are valid.
    prefix = 3000 + (base['id'] - 3000) * 100
    return tuple((base['id'] if n == 1 else prefix + n, n, base['price_gold'] * n)
                 for n in CONTAINER_PACK_SIZES)


_SHOP_BASES = tuple(p for p in _DEFINITIONS if 'price_gold' in p)
CONTAINER_OFFERS = {p['id']: _container_offers(p) for p in _SHOP_BASES if p['section'] == 1002}
_SLIDERS = {1100 + base_id - 3000: base_id for base_id in CONTAINER_OFFERS}
_CATALOG_PRODUCTS = (
    *(p for p in _SHOP_BASES if p['section'] in (1001, 1003)),
    *(dict(_ART_BY_ID[art_id], id=sku, quantity=n, price_gold=price, art_id=art_id)
      for art_id, offers in CONTAINER_OFFERS.items() for sku, n, price in offers),
)
_PRODUCTS_BY_ID = {item["id"]: item for item in _CATALOG_PRODUCTS}


def _lang_key(query):
    raw = ''
    if isinstance(query, dict):
        vals = query.get('lang')
        if vals:
            raw = str(vals[0] if isinstance(vals, list) else vals).lower()
    return 'ru' if raw.startswith(('ru', 'uk', 'be')) or not raw else 'en'


def _override_url(item_id, origin, game):
    from .market_art import override_icon
    custom = override_icon(game, item_id)
    if custom:
        # The client caches by URL across restarts. Installing, replacing and
        # removing a pack must all select the correct image at the next sync.
        revision = sha256(custom).hexdigest()[:16]
        return f'{origin}{_ART_ROOT}/{item_id}-icon-{revision}.png'
    return None


def daily_card_urls(origin, game):
    return {'Local/Shop/Daily/' + chest.name: (
                _override_url(9000 + chest.id, origin, game)
                or f'{origin}{_ART_ROOT}/daily/{chest.id}-card.png')
            for chest in DAILY_CHESTS.values()}


def _content_url(product, origin, game):
    sku = product.get('art_id', product['id'])
    return (_override_url(sku, origin, game) or product.get('sprite')
            or f'{origin}{_ART_ROOT}/{sku}-icon.png')


def _percent(probability, ru):
    # Display the per-opening probability, retaining the small jackpot odds.
    value = probability * 100
    places = 4 if value < .1 else 3 if value < 1 else 2
    text = f'{value:.{places}f}'.rstrip('0').rstrip('.')
    return (text.replace('.', ',') if ru else text) + '%'


def _payout_description(label, chance, table, ru):
    total = sum(weight for _, weight in table)
    payouts = []
    for amount, weight in table:
        number = f'{amount:,}'.replace(',', ' ') if ru else f'{amount:,}'
        payouts.append(f'{number} ({_percent(chance * weight / total, ru)})')
    return f"{label} {_percent(chance, ru)} — {', '.join(payouts)}."


def _localization(product, lang, charms):
    from .progression import (CONTAINER_CREDITS, CONTAINER_FREE_XP, CONTAINER_GOLD,
                              MEGA_BONUSES, MEGA_SLOTS, MEGA_XP_CERTIFICATES, MISS_CHANCE, PREMIUM_DAYS)
    name, description = product[lang]
    kind = product['action'].removeprefix('container:')
    ru = lang == 'ru'
    lines = []
    if kind in CHARM_TRACKS:
        track, limit = CHARM_TRACKS[kind]
        amount = (charms or {}).get(track, 0)
        label = 'Талисманы' if ru else 'Charms'
        lines.append(f'{label} {amount}/{limit}')
    if kind == 'mystic_1':
        lines.append('Первый контейнер откроется сразу, остальные попадут в Хранилище → Разное.' if ru else
                     'The first box opens immediately. Find the rest under Other in Storage.')
    elif kind in CHESTS:
        lines.append('Открой в разделе «Разное» в Хранилище.' if ru else
                     'Open it under Other in Storage.')
    if kind in MYSTIC_CERTIFICATES:
        value = XP_CERTIFICATES['common'].xp
        lines.append(f'Всегда — {MYSTIC_XP_COUNT} сертификата по {value} ед. свободного опыта.' if ru else
                     f'Guaranteed — {MYSTIC_XP_COUNT} certificates for {value} Free XP each.')
    lines.append(description)
    if kind in MYSTERY_DRAWS:
        odds = _percent(next(p for key, _, p in prize_chances(kind) if key == 'projekt'), ru)
        if kind in MYSTIC_CERTIFICATES:
            lines.append('Ещё одна награда из списка ниже.' if ru else 'One more reward from the list below.')
            chance = _percent(MYSTIC_CERTIFICATES[kind], ru)
            lines.append(f'{chance} — Мистический сертификат. Открой его отдельно в Хранилище, чтобы получить '
                         'один из 214 танков V–X. Все равновероятны.' if ru else
                         f'{chance} for a Mystery Certificate. Open it separately in Storage '
                         'for one of 214 equally likely Tier V–X tanks.')
        lines.append(f'{odds} — Projekt 07P(E) IX уровня с легендарным камуфляжем и 9 открытыми слотами '
                     'оборудования. За повтор — 5 000 золота.' if ru else
                     f'{odds} for the Tier IX Projekt 07P(E) with Legendary camouflage and 9 unlocked '
                     'equipment slots. Duplicates pay 5,000 gold.')
        if kind == 'mystic_grand':
            lines.append('Плюс одна награда из списка ниже.' if ru else 'Plus one reward from the list below.')
    if kind == 'mega':
        total = sum(weight for _, weight in MEGA_XP_CERTIFICATES)
        offers = []
        for (grade, quantity), weight in MEGA_XP_CERTIFICATES:
            xp = f'{XP_CERTIFICATES[grade].xp:,}'
            odds = _percent(MISS_CHANCE * weight / total, ru)
            offers.append(f"{quantity} × {xp.replace(',', ' ') if ru else xp} ({odds})")
        lines.append(('Сертификаты свободного опыта при промахе — ' if ru else
                      'Free XP certificates on a miss — ') + ', '.join(offers) + '.')
        lines.append('Бонусные контейнеры поступают в Хранилище закрытыми. '
                     'Шансы за открытие на 1 / 2 / 3 шт. (в скобках — общий шанс).' if ru else
                     'Bonus containers go to Storage unopened. '
                     'Odds per opening for 1 / 2 / 3 boxes (total in brackets).')
        for child, weights in MEGA_BONUSES.items():
            title = _PRODUCTS_BY_ACTION['container:' + child][lang][0]
            if child == 'black_box':
                title = 'Чёрный ящик I' if ru else 'Black Box I'
            odds = [_percent(MISS_CHANCE * weight / MEGA_SLOTS, ru) for weight in (*weights, sum(weights))]
            lines.append(f"{title} — {' / '.join(odds[:-1])} ({odds[-1]}).")
    for groups, label in ((CONTAINER_GOLD, 'Золото' if ru else 'Gold'),
                          (CONTAINER_FREE_XP, 'Свободный опыт' if ru else 'Free XP'),
                          (CONTAINER_CREDITS, 'Кредиты' if ru else 'Credits'),
                          (PREMIUM_DAYS, 'Премиум аккаунт, дни' if ru else 'Premium Account, days')):
        if kind in groups:
            lines.append(_payout_description(label, *groups[kind], ru))
    if kind in MYSTERY_DRAWS:
        for key in MYSTERY_ITEMS:
            awards = [(n, p) for item, n, p in prize_chances(kind) if item == key]
            if awards:
                title = ITEM_TITLES[key][0 if ru else 1]
                values = ', '.join(f'×{n} ({_percent(p, ru)})' if n > 1 else _percent(p, ru)
                                   for n, p in awards)
                lines.append(f'{title} — {values}.')
        if kind == 'mystic_grand':
            lines.append('По сертификату за повтор премиумного танка — 1 000 000 или 1 500 000 кредитов, '
                         'коллекционного — от 2 500 до 7 500 золота.' if ru else
                         'Certificate duplicates pay 1,000,000 or 1,500,000 credits for Premium tanks '
                         'and 2,500 to 7,500 gold for Collectors.')
        else:
            lines.append('По сертификату за повтор премиумного танка — от 500 000 до 2 000 000 кредитов, '
                         'коллекционного — от 1 250 до 7 500 золота.' if ru else
                         'Certificate duplicates pay 500,000 to 2,000,000 credits for Premium tanks '
                         'and 1,250 to 7,500 gold for Collectors.')
    elif kind in ('collect_all', 'mega', 'snow_globe'):
        full = kind in ('collect_all', 'mega')
        if ru:
            credits, gold = ('500 000', '1 250') if full else ('1 000 000', '2 500')
            lines.append(f'За повтор премиумного танка — от {credits} до 2 000 000 кредитов, '
                         f'коллекционного — от {gold} до 7 500 золота.')
        else:
            credits, gold = ('500,000', '1,250') if full else ('1,000,000', '2,500')
            lines.append(f'Duplicates pay {credits} to 2,000,000 credits for Premium tanks '
                         f'and {gold} to 7,500 gold for Collectors.')
    description = '\n'.join(lines)
    if ru and product['section'] == 1002:
        # Keep thousands together when the native UI wraps the text.
        description = re.sub(r'(?<=\d) (?=\d{3}\b)', '\u00a0', description)
    result = {'name': name, 'full_description': description}
    short = product.get('short_description', {}).get(lang)
    if short:
        result['short_description'] = short
    return result


def build_batch_payload(lang='ru', origin='', *, game=None, charms=None, starter_mode=False):
    lang = 'ru' if str(lang).lower().startswith(('ru', 'uk', 'be')) else 'en'
    hidden_ids = {2002} if starter_mode else set()
    sections = (
        (1001, 'Solbreaker · Быстрый старт' if lang == 'ru' else 'Solbreaker · Quick Start'),
        (1003, 'Премиум аккаунт' if lang == 'ru' else 'Premium Account'),
        (1002, 'Контейнеры' if lang == 'ru' else 'Containers'),
    )
    categories = []
    for sec_id, sec_name in sections:
        if sec_id in (1001, 1003):
            children = [dict(type='product', id=p['id']) for p in _SHOP_BASES
                        if p['section'] == sec_id and p['id'] not in hidden_ids]
        else:
            children = [dict(type='category', id=slider_id) for slider_id in _SLIDERS]
        categories.append({
            "id": sec_id,
            "type": "section",
            "name": sec_name,
            "localizations": {lang: {"name": sec_name}},
            "assets": {"icon": f"{origin}{_ART_ROOT}/{sec_id}.png", "background": ""},
            "rules": {},
            "attributes": {},
            "children": children,
        })
    for slider_id, base_id in _SLIDERS.items():
        offers = CONTAINER_OFFERS[base_id]
        title = _ART_BY_ID[base_id][lang][0]
        categories.append({
            "id": slider_id, "type": "slider", "name": title,
            "localizations": {lang: {"name": title}},
            "assets": {"icon": "", "background": ""}, "rules": {}, "attributes": {},
            "children": [dict(type='product', id=sku) for sku, _, _ in offers],
        })
    # All quantities share the same odds and image. Resolve pack overrides
    # once per family per request so a later catalog refresh can pick up changes.
    details = {
        p['id']: (_localization(p, 'ru', charms), _localization(p, 'en', charms),
                  '' if p['id'] == 3001 else _content_url(p, origin, game))
        for p in _SHOP_BASES
    }
    products = []
    for p in _CATALOG_PRODUCTS:
        if p['id'] in hidden_ids:
            continue
        art_id = p.get('art_id', p['id'])
        quantity = p.get('quantity', 1)
        ru_loc, en_loc, content = details[art_id]
        if art_id != 3001 and quantity > 1:
            ru_loc = dict(ru_loc, name=f"{ru_loc['name']} ×{quantity}")
            en_loc = dict(en_loc, name=f"{en_loc['name']} ×{quantity}")
        attributes = {"background_color": p["color"]}
        regular = quantity * _ART_BY_ID[art_id]['price_gold']
        if art_id == 3001:
            attributes['no_art'] = 'true'
        if quantity > 1 and p['price_gold'] < regular:
            attributes['sale'] = f"{(regular - p['price_gold']) / regular:g}"
        additions = _currencies(**p['add_preview'])
        if p['action'].startswith('container:'):
            name = CHESTS[p['action'].split(':', 1)[1]].name
            additions = {name: dict(type='stuff', name=name, amount=quantity, attributes={})}
        products.append({
            "id": p["id"],
            "product_id": p["id"],
            "sale_type": "internal",
            "is_giftable": False,
            "assets": {
                "Card 1x": f"{origin}{_ART_ROOT}/{art_id}.png",
                "background": f"{origin}{_ART_ROOT}/{art_id}-detail.png",
                "content": content,
            },
            "localizations": {
                "ru": ru_loc,
                "en": en_loc,
                "ru-ru": ru_loc,
                "en-us": en_loc,
                "uk": ru_loc,
                "be": ru_loc,
            },
            "attributes": attributes,
            "rules": {},
            "compensations": {"credits": 0, "gold": 0},
            "stuff": {
                "deduct": _currencies(gold=p["price_gold"]),
                "add": additions,
            },
        })
    return {"data": {"gifts": [], "products": products, "categories": categories, "notifications": []}}


def _purchase(progression, account_id, product, lang):
    """Apply price and reward atomically. Return the native shipment and reset delta."""
    action = product['action']
    price = product['price_gold']
    name = product[lang][0]
    removed = ()
    full = False
    if action == 'unlock_all':
        catalog = progression._catalog_with_meta()
        featured = next((e['type_cd'] for e in catalog if e['key'] == 'ussr/IS-7'), None)
        snapshot = progression.unlock_all_vehicles(account_id, price_gold=price)
        if progression.garage.is_starter_mode(account_id):
            progression.garage.set_starter_mode(account_id, False)
        added = snapshot['granted_types']
        full = bool(added)
        if added:
            # The order log counts all grants. The native receipt shows the first.
            ordered = sorted(added, key=lambda cd: (cd != featured, cd))
            reward = dict(vehicles={cd: cd for cd in ordered})
            summary = ('Все танки каталога Solbreaker открыты!' if lang == 'ru'
                       else 'All Solbreaker catalog vehicles unlocked!')
        else:
            reward = dict(gold=price)
            summary = ('Все танки уже в ангаре. Золото возвращено.' if lang == 'ru'
                       else 'All tanks already in the garage. Gold refunded.')
    elif action == 'grant_resources':
        if progression.garage.is_starter_mode(account_id):
            raise ValueError('Resource top-up is disabled in Zero-Start mode')
        progression.grant_resources(account_id, price_gold=price, **_TOP_UP)
        reward = dict(_TOP_UP)
        reward['freeXP'] = reward.pop('free_xp')
        summary = product[lang][1]
    elif action == 'reset_account':
        before = progression.garage.snapshot(account_id)
        snapshot = progression.reset_account(
            account_id, price_gold=price, premium_seconds=_STARTER_PREMIUM_SECONDS, **_STARTER)
        starters = snapshot['vehicles']
        kept_ids = {v['id'] for v in starters}
        removed = tuple(v for v in before['vehicles'] if v['id'] not in kept_ids)
        full = True
        reward = dict(_STARTER, premium=1,
                      vehicles={v['type_cd']: v['type_cd'] for v in starters})
        summary = ('Аккаунт сброшен. В ангаре 3 танка I уровня (Т-26, Pz. II, M2 Light), 500 золота, 50 000 кредитов и 1 день премиума.'
                   if lang == 'ru' else 'Reset to 3 Tier I tanks (T-26, Pz. II, M2 Light), 500 gold, 50,000 credits and 1 day of Premium.')
    elif action.startswith('premium:'):
        days = int(action.split(':', 1)[1])
        progression.buy_premium(account_id, days=days, price_gold=price)
        reward = dict(premium=days)
        summary = (f'Премиум аккаунт продлён на {days} дн. (+50% к опыту и кредитам).'
                   if lang == 'ru' else f'Premium Account extended by {days} day(s) (+50% XP and credits).')
    elif action.startswith('container:'):
        kind = action.split(':', 1)[1]
        item = CHESTS[kind]
        quantity = product.get('quantity', 1)
        snapshot = progression.buy_container(account_id, kind, price_gold=price, quantity=quantity)
        count = snapshot['containers'][kind]
        reward = dict(stuff={item.name: quantity})
        summary = (f'{name} ×{quantity}. Хранилище → Разное · {count} шт.' if lang == 'ru' else
                   f'{name} ×{quantity}. Storage → Other · {count} in stock.')
    else:
        raise ValueError('Unknown market action')
    return summary, reward, full, removed


def _execute_purchase(accounts, account_id, product, base, lang):
    progression = getattr(base, 'progression', None)
    if progression is None:
        return 503, {"error": "progression_unavailable"}
    try:
        summary, reward, full, removed = _purchase(progression, account_id, product, lang)
    except InsufficientGold as exc:
        return 400, {"error_code": "NOT_ENOUGH_MONEY", "error": str(exc)}
    except (ValueError, KeyError) as exc:
        base.server.event('market_rejected', account_id=account_id, product_id=product['id'],
                          reason=str(exc))
        return 400, {"error": "reward_unavailable"}

    # Internal products still use 202 and a numeric order_id. The client
    # correlates it with the separate Account notification, even if the
    # local transaction has already committed.
    order_id = next(_ORDER_IDS)
    created = datetime.now(timezone.utc).isoformat()
    order = dict(id=order_id, order_id=order_id, market_product_id=product['id'],
                 status='COMPLETED', created_at=created, summary=summary)
    orders = accounts.market_orders.setdefault(account_id, {})
    orders[order_id] = order
    if len(orders) > 128:
        del orders[next(iter(orders))]
    notes = accounts.market_notifications.setdefault(account_id, [])
    notes.append(dict(id=order_id, name=product[lang][0], status='NEW', created_at=created,
                      attributes=dict(summary=summary, order_id=str(order_id))))
    del notes[:-32]

    base.server.event('market_purchase', account_id=account_id, product_id=product['id'],
                      action=product['action'], order_id=order_id, status=order['status'],
                      price_gold=product['price_gold'], quantity=product.get('quantity', 1),
                      gold=reward.get('gold', 0),
                      credits=reward.get('credits', 0), free_xp=reward.get('freeXP', 0),
                      vehicles=len(reward.get('vehicles', ())), summary=summary)
    base.push_market_update(account_id, full=full, order_id=order_id, reward=reward,
                            removed=tuple(v['id'] for v in removed),
                            removed_types=tuple(v['type_cd'] for v in removed))
    return 202, {"data": order}


def _request_body(body):
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _numeric_id(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and re.fullmatch('[0-9]{1,19}', value):
        return int(value)
    return None


def market_response(accounts, method, path, body, headers, *, query=None, base=None):
    if not path.startswith("/market/"):
        return None
    progression = getattr(base, 'progression', None)
    game = getattr(base, 'game', None) or getattr(progression, 'game', None)
    if method in ("GET", "HEAD") and (match := _EARNED_BOX_PATH.fullmatch(path)):
        from .market_art import container_icon
        if int(match[1]) in _EARNED_BOX_IDS:
            return 200, container_icon(int(match[1]))
        return 404, {"error": "art_not_found"}
    if method in ("GET", "HEAD") and (match := _DAILY_PATH.fullmatch(path)):
        from .market_art import container_icon, daily_card, market_art
        chest = DAILY_CHESTS[DAILY_IDS[int(match[1])]]
        if match[2] == '-card':
            return 200, daily_card(chest.id, chest.color)
        if match[2] == '-detail':
            return 200, market_art(chest.id, chest.color, True)
        return 200, container_icon(chest.id)
    if method in ("GET", "HEAD") and (match := _CHARM_PATH.fullmatch(path)):
        from .market_art import charm_icon
        ident = int(match[1])
        if ident in {item.id for item in CHARMS.values()}:
            return 200, charm_icon(ident)
        return 404, {"error": "art_not_found"}
    if method in ("GET", "HEAD") and (match := _REWARD_PATH.fullmatch(path)):
        from .market_art import reward_icon
        ident = int(match[1])
        if ident in REWARD_ART:
            return 200, reward_icon(ident)
        return 404, {"error": "art_not_found"}
    if method in ("GET", "HEAD") and (match := _SUPPLEMENT_PATH.fullmatch(path)):
        from .market_art import override_icon
        data = override_icon(game, int(match[1]))
        if data and sha256(data).hexdigest()[:16] == match[2]:
            return 200, data
        return 404, {"error": "art_not_found"}
    if method in ("GET", "HEAD") and (match := _ART_PATH.fullmatch(path)):
        item_id = int(match[1])
        product = _ART_BY_ID.get(item_id)
        if not product and (match[2] or item_id not in (1001, 1002, 1003)):
            return 404, {"error": "art_not_found"}
        from .market_art import container_icon, market_art, override_icon
        if match[2] and match[2].startswith("-icon"):
            if custom := override_icon(game, item_id):
                return 200, custom
            if product["section"] != 1002:
                return 404, {"error": "art_not_found"}
            return 200, container_icon(item_id)
        return 200, market_art(item_id, product["color"] if product else None, bool(match[2]))
    if method in ("GET", "HEAD") and path.startswith(_ART_ROOT + "/"):
        return 404, {"error": "art_not_found"}
    if method == "POST" and path == "/market/api/v1/oauth/token/":
        request = _request_body(body)
        if request is None:
            return 400, {"error": "invalid_request"}
        # A password login already has an account access token. Token2
        # reconnects obtain a fresh SPA token through Account base method 2.
        if not accounts.valid(accounts.access, request.get("token")):
            return 401, {"error": "invalid_token"}
        token = accounts.issue(accounts.market, accounts.access[request["token"]].account_id)
        if token is None:
            return 429, {"error": "local_token_capacity"}
        return 200, {"token_type": "Bearer", "id_token": token,
                     "expires_in": 3600}
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not accounts.valid(accounts.market, token):
        return 401, {"error": "invalid_token"}
    account_id = accounts.market[token].account_id
    lang = _lang_key(query)

    notes = accounts.market_notifications.get(account_id, [])
    if method == "GET" and path == "/market/api/v1/batch/":
        charms = progression.garage.container_charms(account_id) if progression else {}
        starter_mode = bool(progression and progression.garage.is_starter_mode(account_id))
        payload = build_batch_payload(lang, accounts.origin, game=game, charms=charms,
                                      starter_mode=starter_mode)
        payload["data"]["notifications"] = list(notes)
        return 200, payload
    if method == "GET" and path == "/market/api/v1/notifications/":
        return 200, {"data": {"notifications": list(notes)}}
    if method == "POST" and path in ("/market/api/v1/notifications/confirm/", "/market/api/v1/notifications/complete/"):
        request = _request_body(body)
        ids = request.get('notification_ids') if request else None
        if not isinstance(ids, list) or not all(_numeric_id(i) for i in ids):
            return 400, {"error": "invalid_notification_ids"}
        confirmed = {_numeric_id(i) for i in ids}
        notes[:] = [n for n in notes if n['id'] not in confirmed]
        return 200, {"data": {"ok": True}}
    if method == "POST" and path == "/market/api/v1/purchases/":
        request = _request_body(body)
        if request is None:
            return 400, {"error": "invalid_request"}
        pid = _numeric_id(next((request[k] for k in ('market_product_id', 'product_id', 'offer_id')
                                if k in request), None))
        if not pid:
            return 400, {"error": "invalid_product_id"}
        product = _PRODUCTS_BY_ID.get(pid)
        if product is None:
            return 404, {"error": "product_not_found"}
        return _execute_purchase(accounts, account_id, product, base, lang)
    if method == "GET" and (match := _PURCHASE_STATUS_RE.fullmatch(path)):
        order = accounts.market_orders.get(account_id, {}).get(int(match[1]))
        if order is None:
            return 404, {"error": "order_not_found"}
        return 200, {"data": order}
    return 501, {"error": "Local market operation is not implemented"}
