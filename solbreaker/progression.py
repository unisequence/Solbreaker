"""Applied progression rules between the persistent garage and the research catalog.

Maps real XML research data onto GarageStore transactions: grants, purchases,
module research, module installation and the sandbox XP rule. No native wire
fields; callers decide who may mutate and when.
"""
from dataclasses import asdict, replace
from functools import lru_cache
import asyncio
import json
from pathlib import Path
import random
import struct
import time
import xml.etree.ElementTree as ET

from . import black_boxes as black
from .containers import (BLACK_BOXES, CERTIFICATE_TITLES, CHARMS, CHARM_REWARDS, CHARM_TRACKS,
                         CHESTS, STORAGE_CHESTS,
                         ITEM_TITLES, MYSTERY_ITEMS, PROJEKT_SKIN, TANK_CERTIFICATES, XP_CERTIFICATES)
from .daily_chests import DAILY_CHESTS, daily_tables
from .dvpl import read
from .garage import GarageReward, GarageStore
from .quests import QuestService
from .mystery import (DAY, MYSTERY_DRAWS, MYSTIC_CERTIFICATES, MYSTIC_XP_COUNT, PROJEKT_CAMO,
                      PROJEKT_CD, certificate_pools, prize_chances, prize_table)
from .tech_tree import (_price, _resolve, load_ammo_layout, load_inventory_catalog, load_inventory_vehicle,
                        load_tech_tree, lookup_vehicle)
from .vehicle_data import VehicleConfiguration, load_ammunition, load_vehicle, overlay

KINDS = dict(vehicle=1, chassis=2, turret=3, gun=4, engine=5, fuel_tank=6, radio=7)
SHELL_KIND = 10
_MODULE_SLOTS = ('chassis', 'turret', 'gun', 'engine', 'fuel_tank', 'radio')
_CATALOGS = dict(chassis='chassis', turret='turrets', gun='guns', engine='engines',
                 fuel_tank='fuelTanks', radio='radios')
_LOADABLE_KINDS = ('ARMOR_PIERCING', 'ARMOR_PIERCING_CR', 'HOLLOW_CHARGE', 'HIGH_EXPLOSIVE')
_DESCRIPTOR = struct.Struct('<2B6HB')


def item_cd(kind, ident, nation_id):
    """Typed compact descriptor: (id<<8)|(nation_id<<4)|kind; kind is a name or number."""
    number = KINDS[kind] if isinstance(kind, str) and kind in KINDS else kind
    if type(number) is not int or number not in KINDS.values():
        raise ValueError('Unknown item kind')
    if type(ident) is not int or not 0 <= ident < 1 << 16:
        raise ValueError('Invalid item id')
    if type(nation_id) is not int or not 0 <= nation_id < 16:
        raise ValueError('Invalid nation id')
    return (ident << 8) | (nation_id << 4) | number


def _root(game):
    return Path(game) / 'Data/XML/item_defs/vehicles'


@lru_cache(maxsize=4)
def _nations(game):
    root = ET.fromstring(read(_root(game) / 'common/nations.xml.dvpl'))
    return {int(n.findtext('id')): n.tag for n in root if (n.findtext('id') or '').isdigit()}


@lru_cache(maxsize=16)
def _shells(game, nation):
    return ET.fromstring(read(_root(game) / nation / 'components/shells.xml.dvpl'))


@lru_cache(maxsize=1)
def _engine_changes():
    # 11.22 split shared engines into vehicle-specific variants. IDs are local
    # to the nation and one old ID can have several different successors.
    path = Path(__file__).with_name('assets') / 'engine-ids-11.22.json'
    table = json.loads(path.read_text(encoding='utf-8'))
    changes = {(int(cd), int(old)): new for cd, items in table.items()
               for old, new in items.items()}
    unlocks = tuple((item_cd('engine', old, (cd >> 4) & 15),
                     item_cd('engine', new, (cd >> 4) & 15))
                    for (cd, old), new in changes.items())
    return changes, unlocks


@lru_cache(maxsize=1)
def _shell_changes():
    # A shared 11.21 shell can become a different variant in each gun.
    # Keys and values include the nation and item kind, including import IDs.
    path = Path(__file__).with_name('assets') / 'shell-ids-11.22.json'
    table = json.loads(path.read_text(encoding='utf-8'))
    return {int(gun): {int(old): new for old, new in pairs.items()}
            for gun, pairs in table.items()}


def _installed_cds(definition):
    nation = definition.nation_id
    return sorted({item_cd('vehicle', definition.ident, nation)} | {
        item_cd(slot, getattr(definition, slot if slot != 'fuel_tank' else 'fuel').ident, nation)
        for slot in _MODULE_SLOTS})


def descriptor_configuration(game, descriptor):
    """(research, shell-less configuration, raw) from a stored descriptor's module IDs only.

    Unlike ProgressionService._configuration it needs no store and ignores the
    shell vector, so read-only tools can decode rows whose shell IDs are stale.
    """
    game = Path(game)
    if not isinstance(descriptor, str):
        raise ValueError('Invalid vehicle descriptor')
    try:
        raw = bytes.fromhex(descriptor)
    except ValueError:
        raise ValueError('Invalid vehicle descriptor') from None
    if len(raw) != _DESCRIPTOR.size or raw[0] & 0xF != KINDS['vehicle'] or raw[-1] != 0:
        raise ValueError('Invalid vehicle descriptor')
    head, ident, chassis, engine, fuel, radio, turret, gun, _ = _DESCRIPTOR.unpack(raw)
    nation = _nations(game).get(head >> 4)
    if nation is None:
        raise ValueError('Unknown nation')
    type_cd = (ident << 8) | head
    research = next((v for v in load_tech_tree(game, nation) if v.type_cd == type_cd), None)
    if research is None:
        raise ValueError('Unknown vehicle')
    ids = dict(chassis=chassis, turret=turret, gun=gun, engine=engine, fuel_tank=fuel, radio=radio)
    tags = {}
    for slot, value in ids.items():
        tag = next((m.tag for m in research.modules if m.slot == slot and m.ident == value), None)
        if tag is None:
            raise ValueError(f'Descriptor module is not part of the vehicle: {slot}/{value}')
        tags[slot] = tag
    return research, VehicleConfiguration(**tags), raw


@lru_cache(maxsize=4096)
def _ap_shells(game, nation, name, turret, gun):
    """Loadable shot tags of one gun in declared order, resolved as the loader does."""
    root = _root(game)
    shells = _shells(game, nation)
    vehicle = ET.fromstring(read(root / nation / (name + '.xml.dvpl')))
    local_turret = vehicle.find('turrets0/' + turret)
    if local_turret is None:
        raise ValueError(f'Incompatible vehicle component: turret/{turret}')
    node = _resolve(Path(game), nation, 'turrets', local_turret)
    local_gun = node.find('guns/' + gun)
    if local_gun is None:
        return ()
    resolved = _resolve(Path(game), nation, 'guns', local_gun)
    shots = resolved.find('shots')
    found = []
    for shot in (shots if shots is not None else ()):
        source = shells.find(shot.tag)
        if source is None:
            continue
        if shot.find('shell') is not None:
            source = overlay(source, shot.find('shell'))
        if source.findtext('kind') in _LOADABLE_KINDS:
            found.append(shot.tag)
    return tuple(found)


@lru_cache(maxsize=4096)
def _ammo_rules(game, descriptor):
    research, configuration, raw = descriptor_configuration(game, descriptor)
    ids, capacity = load_ammo_layout(game, research.nation, research.name, configuration)
    valid_tags = _ap_shells(game, research.nation, research.name, configuration.turret, configuration.gun)
    _, _, _, _, _, _, turret, gun, _ = _DESCRIPTOR.unpack(raw)
    layout_key = (item_cd('turret', turret, research.nation_id),
                  item_cd('gun', gun, research.nation_id))
    return research, ids, capacity, valid_tags, layout_key


@lru_cache(maxsize=2048)
def _shell_refund_credits(game, compact_id):
    """Full credit value of one shell compact descriptor, or 0 if removed from shells.xml."""
    if type(compact_id) is not int or compact_id < 0 or compact_id & 0xF != SHELL_KIND:
        return 0
    nation = _nations(game).get((compact_id >> 4) & 0xF)
    if nation is None:
        return 0
    ident = str(compact_id >> 8)
    for shell in _shells(game, nation):
        if (shell.findtext('id') or '').strip() == ident:
            from .catalog import AMMO_EXCHANGE_RATE
            credits, gold = _price(shell)
            if gold:
                return gold * AMMO_EXCHANGE_RATE
            return credits or 0
    return 0


# WG Europe, chest.dropContents.general.vehicles[*].compensation. The same
# schedule covers Collect 'Em All v4, Mega v3, Grand 2025, the final Black
# Box certificate and Snow Globe v2. Extend it to the wider sandbox pools.
_COLLECTOR_GOLD = {5: 1_250, 6: 1_750, 7: 2_500, 8: 3_750, 9: 5_000, 10: 7_500}
_PREMIUM_CREDITS = {5: 500_000, 6: 700_000, 7: 1_000_000, 8: 1_500_000, 9: 2_000_000}
_SNOW_WEIGHTS = ((7, 25), (8, 45), (9, 18), (10, 12))
MEGA_XP_CERTIFICATES = ((('common', 11), 100), (('rare', 5), 10), (('unique', 3), 1))
TANK_CHANCE = .05  # Collect 'Em All and Mega
MISS_CHANCE = 1 - TANK_CHANCE


def _weights(amounts, weights):
    return tuple(zip(amounts, weights, strict=True))


# Unconditional group probability, then relative weights. Keep the integer
# ratios from the EU drop tables, not rounded percentages from the shop.
CONTAINER_GOLD = {
    **prize_table('gold'),
    'mega': (MISS_CHANCE, _weights((250, 500, 750, 1000, 1500, 2500, 5000, 10_000, 25_000, 50_000, 100_000),
                                   (3000, 1500, 750, 250, 50, 35, 25, 10, 5, 3, 1))),
}
CONTAINER_FREE_XP = prize_table('freeXP')
PREMIUM_DAYS = prize_table('premium_days')
CONTAINER_CREDITS = {
    **prize_table('credits'),
    'collect_all': (MISS_CHANCE, ((62_000, 990), (100_000, 9), (250_000, 1))),
}

# One bonus slot on the 95% path. Each count has absolute probability
# 0.95 * weight / 780. Remaining slots give no additional supported box.
MEGA_BONUSES = {'mystic_1': (50, 5, 1), 'collect_all': (50, 5, 1), 'black_box': (25, 4, 2)}
MEGA_SLOTS = 780
_MEGA_ROLLS = tuple(((kind, n), weight) for kind, weights in MEGA_BONUSES.items()
                    for n, weight in enumerate(weights, 1))
_MEGA_ROLLS += ((None, MEGA_SLOTS - sum(weight for _, weight in _MEGA_ROLLS)),)


def _weighted(rng, table):
    """Select by relative weight, including when a partial catalog lacks tiers."""
    if not table:
        raise ValueError('No eligible vehicle tiers')
    draw = rng.random() * sum(weight for _, weight in table)
    for value, weight in table:
        if draw < weight:
            return value
        draw -= weight
    return table[-1][0]


def vehicle_compensation(kind, tank):
    """Return one independent currency map for both the preview and the grant."""
    cd, tier = tank['type_cd'], tank['tier']
    # Most Collectors also have a gold price. Check their tag first.
    if tank.get('collectible'):
        if tier in _COLLECTOR_GOLD:
            return {'gold': _COLLECTOR_GOLD[tier]}
        # Old School is local. For the low tiers sandbox_certificate (7718)
        # uses each Collector's individual gold value and pays credits for T6E1.
        if tank.get('sell_gold'):
            return {'gold': tank['sell_gold']}
    elif cd == 12321:
        return {'credits': 700_000}
    elif tier in _PREMIUM_CREDITS:
        return {'credits': _PREMIUM_CREDITS[tier]}
    # No corresponding WG reward for two rare low-tier Premiums or a
    # modded Tier X Premium. Preserve the configured Solbreaker fallback.
    return {'gold': 1_500 if tier < 5 else 7_500}


def _container_pools(catalog):
    # Missing metadata must never admit a regular tech-tree vehicle.
    eligible = [e for e in catalog if e.get('premium') or e.get('collectible')]
    return {
        'by_cd': {e['type_cd']: e for e in eligible},
        'prem_coll_5_10': [e for e in eligible if 5 <= e['tier'] <= 10],
        'prem_coll_7_10': {tier: [e for e in eligible if e['tier'] == tier] for tier in range(7, 11)},
        'projekt': [e for e in eligible if e['type_cd'] == PROJEKT_CD and e['tier'] == 9
                    and e.get('collectible')],
        **certificate_pools(eligible),
        black.CERTIFICATE: [(e, 1) for e in eligible
                            if 8 <= e['tier'] <= 10 and e['type_cd'] in black.VEHICLES],
        'old_school_1_4': [e for e in eligible if 1 <= e['tier'] <= 4],
    }


def container_previews(catalog):
    """Direct rewards displayed under 'May contain'. Bonuses use their own rolls."""
    pools = _container_pools(catalog)
    previews = {kind: dict(vehicles={}, premium={}, stuff={}) for kind in (*STORAGE_CHESTS, *DAILY_CHESTS)}
    for kind in DAILY_CHESTS:
        preview = previews[kind]
        main, bonus = daily_tables(kind, pools['by_cd'])
        size = sum(w for _, w in main)
        for (key, amount), weight in main:
            if isinstance(key, int):
                preview['vehicles'][key] = [dict(chance=weight/size, compensation=dict(credits=amount))]
            else:
                item = XP_CERTIFICATES.get(key) or MYSTERY_ITEMS.get(key)
                preview['stuff'].setdefault(item.name if item else key, {})[amount] = weight/size
        for grade, weight in bonus:
            if grade:
                preview['stuff'].setdefault(XP_CERTIFICATES[grade].name, {})[1] = weight/size

    def vehicle(kind, tank, chance):
        previews[kind]['vehicles'][tank['type_cd']] = [
            dict(chance=chance, compensation=vehicle_compensation(kind, tank))]

    def tanks(kind, pool, probability):
        for tank in pool:
            vehicle(kind, tank, probability / len(pool))

    def amounts(kind, name, probability, table):
        total = sum(weight for _, weight in table)
        previews[kind]['stuff'][name] = {n: probability * weight / total for n, weight in table}

    for kind in ('collect_all', 'mega'):
        tanks(kind, pools['prem_coll_5_10'], TANK_CHANCE)
        track, _ = CHARM_TRACKS[kind]
        previews[kind]['stuff'][CHARMS[track].name] = {1: MISS_CHANCE}
    for kind in MYSTERY_DRAWS:
        stuff = previews[kind]['stuff']
        if kind in MYSTIC_CERTIFICATES:
            track, _ = CHARM_TRACKS[kind]
            stuff[CHARMS[track].name] = {1: 1.0}
            stuff[XP_CERTIFICATES['common'].name] = {MYSTIC_XP_COUNT: 1.0}
        for key, amount, chance in prize_chances(kind):
            if key == 'projekt':
                if pools['projekt']:
                    vehicle(kind, pools['projekt'][0], chance)
                    stuff[PROJEKT_SKIN.name] = {1: chance}
            elif key == 'premium_days':
                previews[kind]['premium'][amount * DAY] = chance
            else:
                item = TANK_CERTIFICATES.get(key) or MYSTERY_ITEMS.get(key)
                stuff.setdefault(item.name if item else key, {})[amount] = chance
    for kind in TANK_CERTIFICATES:
        total = sum(weight for _, weight in pools[kind])
        for tank, weight in pools[kind]:
            vehicle(kind, tank, weight / total)
    for child, weights in MEGA_BONUSES.items():
        previews['mega']['stuff'][CHESTS[child].name] = {
            n: MISS_CHANCE * weight / MEGA_SLOTS for n, weight in enumerate(weights, 1)}
    total = sum(weight for _, weight in MEGA_XP_CERTIFICATES)
    for (grade, count), weight in MEGA_XP_CERTIFICATES:
        previews['mega']['stuff'][XP_CERTIFICATES[grade].name] = {count: MISS_CHANCE * weight / total}
    snow = pools['prem_coll_7_10']
    weight_sum = sum(weight for tier, weight in _SNOW_WEIGHTS if snow[tier])
    for tier, weight in _SNOW_WEIGHTS:
        if snow[tier]:
            tanks('snow_globe', snow[tier], weight / weight_sum)
    tanks('old_school', pools['old_school_1_4'], .35)
    amounts('mega', 'gold', *CONTAINER_GOLD['mega'])
    amounts('collect_all', 'credits', *CONTAINER_CREDITS['collect_all'])
    for kind, level in black.LEVELS.items():
        stuff = previews[kind]['stuff']
        amounts(kind, 'gold', 1., black.GOLD[level])
        stuff['freeXP'] = black.xp_preview(level)
        if level == 10:
            stuff[TANK_CERTIFICATES[black.CERTIFICATE].name] = {1: 1.}
        else:
            amounts(kind, MYSTERY_ITEMS['gold_booster'].name, 1., black.BOOSTERS[level])
            for child, chance in black.UPGRADES[level]:
                stuff[BLACK_BOXES[child].name] = {1: chance}
        if kind in CHARM_TRACKS:
            stuff[CHARMS[black.TRACK].name] = {1: 1.}
        for item, chances in black.EXTRAS.items():
            if level in chances:
                stuff[MYSTERY_ITEMS[item].name] = {1: chances[level]}
    amounts('collect_all', 'freeXP', MISS_CHANCE, [(n, 1) for n in (20_000, 50_000, 100_000)])
    amounts('old_school', 'credits', .65 / 2, [(n, 1) for n in (300_000, 500_000, 1_000_000)])
    amounts('old_school', 'freeXP', .65 / 2, [(n, 1) for n in (20_000, 50_000, 100_000)])
    return previews


class _ContainerRoll:
    """One opening. Earned boxes are committed with the rest of the rewards."""

    def __init__(self, kind, pools, rng):
        self.kind = kind
        self.pools = pools
        self.rng = rng
        self.reward = GarageReward()
        self.notes = []
        self.charms = {}

    def vehicle(self, entry):
        self.reward.vehicles.append((entry, vehicle_compensation(self.kind, entry)))

    def tank(self, pool):
        if not pool:
            raise ValueError('No eligible premium or collectible vehicle')
        self.vehicle(self.rng.choice(pool))

    def tank_certificate(self, kind):
        if not self.pools[kind]:
            raise ValueError('No eligible premium or collectible vehicle')
        items = self.reward.tank_certificates
        items[kind] = items.get(kind, 0) + 1

    def certificates(self, grade, count):
        items = self.reward.xp_certificates
        items[grade] = items.get(grade, 0) + count

    def charm(self, kind, advance_charm, ru, en):
        track, target = CHARM_TRACKS[kind]
        count = advance_charm(track, target)
        self.charms[track] = self.charms.get(track, 0) + 1
        progress = f'{count or target}/{target}'
        self.notes.append((f'{ru} {progress}', f'{en} {progress}'))
        return count == 0

    def projekt(self):
        if not self.pools['projekt']:
            raise ValueError('Missing Projekt 07P(E) in vehicle catalog')
        self.vehicle(self.pools['projekt'][0])
        self.reward.vehicle_paints[PROJEKT_CD] = PROJEKT_CAMO

    def mystic_prize(self, kind):
        if kind == 'mystic_grand':
            self.projekt()
            self.tank_certificate('grand_certificate')
        # Exactly one random group, in addition to the guaranteed rewards.
        group = _weighted(self.rng, [(g, g.points) for g in MYSTERY_DRAWS[kind]])
        key, amount = (group.choices[0][0] if len(group.choices) == 1
                       else _weighted(self.rng, group.choices))
        self.prize(key, amount)

    def prize(self, key, amount):
        if key == 'projekt':
            self.projekt()
        elif key in XP_CERTIFICATES:
            self.certificates(key, amount)
        elif key in TANK_CERTIFICATES:
            self.tank_certificate(key)
        elif key == 'premium_days':
            self.reward.premium_seconds += amount * DAY
        elif key in MYSTERY_ITEMS:
            items = self.reward.mystery_items
            items[key] = items.get(key, 0) + amount
        elif key == 'gold':
            self.reward.gold += amount
        elif key == 'credits':
            self.reward.credits += amount
        elif key == 'freeXP':
            self.reward.free_xp += amount
        else:
            raise ValueError(f'Unsupported container prize: {key}')

    def daily_prize(self, _advance_charm):
        vehicles = self.pools['by_cd']
        main, bonus = daily_tables(self.kind, vehicles)
        key, amount = _weighted(self.rng, main)
        if isinstance(key, int):
            self.reward.vehicles.append((vehicles[key], {'credits': amount}))
        else:
            self.prize(key, amount)
        if grade := _weighted(self.rng, bonus):
            self.certificates(grade, 1)
        return self.reward

    def award_box(self, kind, quantity=1):
        self.reward.boxes[kind] = self.reward.boxes.get(kind, 0) + quantity

    def mystic(self, kind, advance_charm):
        self.certificates('common', MYSTIC_XP_COUNT)
        self.mystic_prize(kind)
        track, _ = CHARM_TRACKS[kind]
        if self.charm(kind, advance_charm, 'Талисманы', 'Charms'):
            self.award_box(CHARM_REWARDS[track])

    def black_box(self, kind, advance_charm):
        level = black.LEVELS[kind]
        if level == 10:
            self.reward.gold += black.GOLD[level][0][0]
            self.reward.free_xp += black.XP[level][0][0]
            self.tank_certificate(black.CERTIFICATE)
        else:
            self.reward.gold += _weighted(self.rng, black.GOLD[level])
            self.reward.free_xp += sum(self.rng.choice(r) for r in black.XP[level])
            self.prize('gold_booster', _weighted(self.rng, black.BOOSTERS[level]))
            draw = self.rng.random()
            cutoff = 0.
            for child, chance in black.UPGRADES[level]:
                cutoff += chance
                if draw < cutoff:
                    self.award_box(child)
                    break
            if kind in CHARM_TRACKS and self.charm(kind, advance_charm, 'Талисманы', 'Charms'):
                self.tank_certificate(CHARM_REWARDS[black.TRACK])
        for item, chances in black.EXTRAS.items():
            chance = chances.get(level, 0.)
            if chance and (chance == 1. or self.rng.random() < chance):
                self.prize(item, 1)

    def collect_or_mega(self, kind, advance_charm):
        pool = self.pools['prem_coll_5_10']
        if self.rng.random() < TANK_CHANCE:
            self.tank(pool)
            return
        if kind == 'collect_all':
            self.reward.credits += _weighted(self.rng, CONTAINER_CREDITS[kind][1])
            # The source contains boosters rather than a numeric free XP drop.
            # Solbreaker pays its existing free XP amounts on every miss.
            self.reward.free_xp += self.rng.choice((20_000, 50_000, 100_000))
            names = ('Талисманы «Собери их все!»', "Collect 'Em All charms")
        else:
            self.reward.gold += _weighted(self.rng, CONTAINER_GOLD[kind][1])
            names = ('Талисманы Мегаконтейнера', 'Mega charms')
        if self.charm(kind, advance_charm, *names):
            self.tank(pool)
            self.notes.append(('Танк за талисманы', 'Tank for charms'))
        if kind == 'mega':
            bonus = _weighted(self.rng, _MEGA_ROLLS)
            if bonus:
                self.award_box(*bonus)
            self.certificates(*_weighted(self.rng, MEGA_XP_CERTIFICATES))

    def build(self, advance_charm):
        if self.kind in MYSTIC_CERTIFICATES:
            self.mystic(self.kind, advance_charm)
        elif self.kind == 'mystic_grand':
            self.mystic_prize(self.kind)
        elif self.kind in TANK_CERTIFICATES:
            # Ownership is checked inside grant_bundle at redemption, not
            # when the box awarded this (possibly stacked) certificate.
            self.vehicle(_weighted(self.rng, self.pools[self.kind]))
        elif self.kind in BLACK_BOXES:
            self.black_box(self.kind, advance_charm)
        elif self.kind in ('collect_all', 'mega'):
            self.collect_or_mega(self.kind, advance_charm)
        elif self.kind == 'snow_globe':
            pools = self.pools['prem_coll_7_10']
            tier = _weighted(self.rng, [(t, weight) for t, weight in _SNOW_WEIGHTS if pools[t]])
            self.tank(pools[tier])
        elif self.kind == 'old_school':
            if self.rng.random() < .35:
                self.tank(self.pools['old_school_1_4'])
            elif self.rng.choice(('credits', 'free_xp')) == 'credits':
                self.reward.credits += self.rng.choice((300_000, 500_000, 1_000_000))
            else:
                self.reward.free_xp += self.rng.choice((20_000, 50_000, 100_000))
        else:
            raise ValueError(f'Unknown container kind: {self.kind}')
        return self.reward

    def result(self, snapshot, added):
        reward = self.reward
        gold, credits, duplicates = reward.settled_amounts(added)
        new_ids = []
        names = []
        for (entry, compensation), new in zip(reward.vehicles, added, strict=True):
            name = entry['key'].split('/', 1)[-1]
            names.append(name)
            if new:
                new_ids.append(entry['type_cd'])
                self.notes.append((f'танк {name}', f'tank {name}'))
            else:
                currency, amount = next(iter(compensation.items()))
                unit = 'золота' if currency == 'gold' else 'кредитов'
                self.notes.append((f'компенсация за {name} (+{amount:,} {unit})'.replace(',', ' '),
                                   f'compensation for {name} (+{amount:,} {currency})'))
        for amount, ru, en in ((reward.gold, 'золота', 'gold'), (reward.credits, 'кредитов', 'credits'),
                               (reward.free_xp, 'свободного опыта', 'free XP')):
            if amount:
                self.notes.append((f'+{amount:,} {ru}'.replace(',', ' '), f'+{amount:,} {en}'))
        if reward.premium_seconds:
            days = reward.premium_seconds // DAY
            self.notes.append((f'премиум аккаунт на {days} дн.', f'{days} days of Premium Account'))
        for key, count in reward.mystery_items.items():
            ru, en = ITEM_TITLES[key]
            self.notes.append((f'{ru} ×{count}', f'{en} ×{count}'))
        for kind, count in reward.boxes.items():
            if kind in BLACK_BOXES:
                rank = black.ROMAN[black.LEVELS[kind]]
                ru, en = f'Чёрный ящик {rank}', f'Black Box {rank}'
            else:
                from .market import _PRODUCTS_BY_ACTION
                product = _PRODUCTS_BY_ACTION['container:' + kind]
                ru, en = product['ru'][0], product['en'][0]
            self.notes.append((f'{ru} ×{count} в Хранилище', f'{en} ×{count} in Storage'))
        for kind, count in reward.tank_certificates.items():
            ru, en = CERTIFICATE_TITLES[kind]
            self.notes.append((f'{ru} ×{count}', f'{en} ×{count}'))
        for grade, count in reward.xp_certificates.items():
            amount = XP_CERTIFICATES[grade].xp
            self.notes.append((f'сертификат на {amount} ед. свободного опыта ×{count}',
                               f'{amount} Free XP certificate ×{count}'))
        return {
            'kind': self.kind,
            'snapshot': snapshot,
            'boxes': reward.boxes,
            'duplicates': duplicates,
            'charms': self.charms,
            'mystery_items': reward.mystery_items,
            'premium_seconds': reward.premium_seconds,
            'xp_certificates': reward.xp_certificates,
            'tank_certificates': reward.tank_certificates,
            'vehicle_name': ', '.join(names),
            'added_vehicle': bool(new_ids),
            'vehicle_cd': new_ids[0] if new_ids else None,
            'vehicle_cds': tuple(new_ids),
            'gold': gold,
            'credits': credits,
            'free_xp': reward.free_xp,
            'reward_text_ru': ', '.join(ru for ru, _ in self.notes),
            'reward_text_en': ', '.join(en for _, en in self.notes),
        }


class ProgressionService:
    def __init__(self, store, game, default_definition=None, *, grant_all=False):
        self.store = store
        self.game = Path(game)
        self.default_definition = default_definition
        self.grant_all = grant_all
        self._catalog_entries = None
        self._catalog_meta = None
        self._reconciled_accounts = set()
        self._provisioned_accounts = set()
        self.garage = GarageStore(store)
        self.quests = QuestService(self.garage, self._catalog_with_meta)

    # -- catalog helpers -----------------------------------------------
    def nation_name(self, nation_id):
        try:
            return _nations(self.game)[nation_id]
        except KeyError:
            raise ValueError('Unknown nation') from None

    def resolve_type(self, type_cd):
        if type(type_cd) is not int or type_cd < 0 or type_cd & 0xF != KINDS['vehicle']:
            raise ValueError('Not a vehicle type_cd')
        nation = self.nation_name((type_cd >> 4) & 0xF)
        for vehicle in load_tech_tree(self.game, nation):
            if vehicle.type_cd == type_cd:
                return vehicle
        raise ValueError('Unknown vehicle')

    def _research_of(self, vehicle_key):
        parts = vehicle_key.split('/') if isinstance(vehicle_key, str) else ()
        if len(parts) != 2:
            raise ValueError('vehicle_key must be nation/name')
        return lookup_vehicle(self.game, *parts)

    def _shell_tag(self, nation, nation_id, compact_id):
        if type(compact_id) is not int or compact_id & 0xF != SHELL_KIND \
                or (compact_id >> 4) & 0xF != nation_id:
            raise ValueError('Shell does not belong to the vehicle nation')
        ident = str(compact_id >> 8)
        for shell in _shells(self.game, nation):
            if shell.findtext('id') == ident:
                return shell.tag
        raise ValueError('Unknown shell')

    def _configuration(self, descriptor, shells):
        """Decode installed IDs without loading collision or ballistic geometry."""
        research, base, raw = descriptor_configuration(self.game, descriptor)
        if not shells:
            raise ValueError('Vehicle has no shell')
        nation_id = raw[0] >> 4
        nation = self.nation_name(nation_id)
        configuration = VehicleConfiguration(
            shell=self._shell_tag(nation, nation_id, shells[0]),
            **{slot: getattr(base, slot) for slot in
               ('chassis', 'turret', 'gun', 'engine', 'fuel_tank', 'radio')})
        return research, configuration, raw

    def _decode(self, descriptor, shells):
        """Definition for a stored descriptor and supported shell; reproduce the descriptor."""
        from .armor import load_battle_vehicle
        return self._decode_with_loader(descriptor, shells, load_battle_vehicle)

    @staticmethod
    def _require_battle_ready(definition):
        """Return the battle-ready vehicle definition (including health-triggered movable armor)."""
        return definition

    def _decode_with_loader(self, descriptor, shells, loader):
        """Shared descriptor reproduction with an explicit definition loader."""
        research, configuration, raw = self._configuration(descriptor,shells)
        # Garage slots follow XML order, which can put HE before kinetic shells.
        # The battle loader's default shell is independent of that wire ordering.
        fallback = None
        for cd in shells[::2]:
            tag = self._shell_tag(research.nation,research.nation_id,cd)
            kind = _shells(self.game,research.nation).findtext(tag+'/kind')
            if kind=='HIGH_EXPLOSIVE':
                fallback = fallback or tag
            elif kind in _LOADABLE_KINDS:
                configuration = replace(configuration,shell=tag)
                break
        else:
            if fallback:configuration = replace(configuration,shell=fallback)
        definition = loader(self.game, research.nation, research.name, configuration)
        if definition.descriptor != raw:
            raise ValueError('Stored vehicle does not match its resources')
        return definition

    def battle_definition(self, descriptor, shells):
        """Battle-only definition for a stored garage row.

        Garage, catalog and editor flows intentionally continue through
        :meth:`_decode`.  This route is used only while constructing an arena,
        where the collision geometry guard in ``load_battle_vehicle`` applies.
        """
        from .armor import load_battle_vehicle
        return self._require_battle_ready(
            self._decode_with_loader(descriptor, shells, load_battle_vehicle))

    def definition_for(self, type_cd, configuration=None):
        research = self.resolve_type(type_cd)
        if configuration is None:
            configuration = research.stock
        elif isinstance(configuration, dict):
            configuration = VehicleConfiguration.parse(configuration)
        elif not isinstance(configuration, VehicleConfiguration):
            raise ValueError('Expected VehicleConfiguration')
        if configuration.shell is None:
            if configuration.gun not in (None, research.stock.gun):
                raise ValueError('Explicit configuration needs a supported shell for a non-stock gun')
            configuration = replace(configuration, shell=research.stock.shell)
        if configuration.shell is None:
            raise ValueError('Vehicle has no supported shell')
        from .armor import load_battle_vehicle
        return load_battle_vehicle(self.game, research.nation, research.name, configuration)

    def selected_definition(self, account_id):
        return self._vehicle_definition(self.garage.snapshot(account_id), None)[1]

    def selected_inventory(self, account_id):
        """Stored native garage record; selection/room UI needs no battle loader."""
        snapshot = self.prepare(account_id)
        return self._owned_vehicle(snapshot, snapshot['selected_id'])

    @staticmethod
    def _owned_vehicle(snapshot, inventory_id):
        if type(inventory_id) is not int or inventory_id <= 0:
            raise ValueError('inventory_id must be a positive integer')
        vehicle = next((v for v in snapshot['vehicles'] if v['id'] == inventory_id), None)
        if vehicle is None:
            raise ValueError('Vehicle is not in the garage')
        return vehicle

    def _vehicle_definition(self, snapshot, inventory_id):
        wanted = snapshot['selected_id'] if inventory_id is None else inventory_id
        vehicle = next((v for v in snapshot['vehicles'] if v['id'] == wanted), None)
        if vehicle is None:
            raise ValueError('Vehicle is not in the garage')
        return vehicle, self._decode(vehicle['descriptor'], vehicle['shells'])

    # -- state ---------------------------------------------------------
    def _load_catalog(self):
        if self._catalog_entries is None:
            self._catalog_entries = tuple(dict(type_cd=v.type_cd, key=v.key, inventory=v.inventory,
                configuration=asdict(v.configuration), researched=v.researched)
                for v in load_inventory_catalog(self.game))
        return self._catalog_entries

    def _catalog_with_meta(self):
        if self._catalog_meta is None:
            types = {}
            for nation_id, nation in _nations(self.game).items():
                listing = ET.fromstring(read(_root(self.game) / nation / 'list.xml.dvpl'))
                for tank in listing:
                    cd = item_cd('vehicle', int(tank.findtext('id')), nation_id)
                    tags = (tank.findtext('tags') or '').split()
                    # Blitz puts the numeric price before an empty <gold/> marker.
                    # Neither a zero credit price nor a name is a premium flag.
                    _, gold = _price(tank)
                    sell = (tank.findtext('sellPrice') or '').strip()
                    sell_gold = int(sell) if sell.isdigit() and tank.find('sellPrice/gold') is not None else None
                    vclass = next((t for t in tags if t in ('lightTank', 'mediumTank', 'heavyTank', 'AT-SPG')), None)
                    types[cd] = dict(tier=int(tank.findtext('level')), key=f'{nation}/{tank.tag}',
                                     vehicle_class=vclass,
                                     premium=gold is not None, collectible='collectible' in tags,
                                     secret='secret' in tags, sell_gold=sell_gold)
            self._catalog_meta = tuple(dict(entry, **types[entry['type_cd']]) for entry in self._load_catalog())
        return self._catalog_meta

    _STARTER_KEYS = ('ussr/T-26', 'germany/PzII', 'usa/M2_lt')

    def _playable_catalog(self):
        """Exclude tutorial bot clones (*_tutorial_bot / *_tutorial_bot2) from player garage grants."""
        return tuple(e for e in self._load_catalog() if 'tutorial_bot' not in str(e.get('key', '')).lower())

    def _starter_vehicles(self):
        """Current 11.22 major-nation Tier I starters (T-26, Pz. II, M2 Light), with test-client fallback."""
        meta = [e for e in self._catalog_with_meta()
                if e['tier'] == 1 and 'tutorial_bot' not in e['key'].lower()
                and not e.get('premium') and not e.get('collectible')]
        by_key = {e['key']: e for e in meta}
        major = [by_key[k] for k in self._STARTER_KEYS if k in by_key]
        if major:
            return major
        active = [e for e in meta if not e.get('secret')]
        if active:
            return [active[0]]
        all_t1 = [e for e in self._catalog_with_meta()
                  if e['tier'] == 1 and 'tutorial_bot' not in e['key'].lower()]
        return [all_t1[0]] if all_t1 else []

    def _starter_tier1_researched(self):
        active_t1 = [e for e in self._catalog_with_meta()
                     if (e['tier'] == 1 or (e['key'] == 'other/Oth61_Pz_VM_Set' and e.get('price', 0) == 0))
                     and 'tutorial_bot' not in e['key'].lower()
                     and not e.get('secret') and not e.get('premium') and not e.get('collectible')]
        if not active_t1:
            active_t1 = self._starter_vehicles()
        return tuple(sorted({
            cd for e in active_t1 for cd in (e['type_cd'], *e.get('researched', ()))
        }))

    def unlock_all_vehicles(self, account_id, *, price_gold=0):
        """Restore the installed catalog, including tanks sold before this purchase."""
        snapshot = self.garage.provision_catalog(account_id, self._playable_catalog(),
                                                 restore=True, price_gold=price_gold)
        self._provisioned_accounts.add(account_id)
        return snapshot

    def grant_resources(self, account_id, *, gold=0, credits=0, free_xp=0, price_gold=0):
        return self.garage.grant_resources(account_id, gold=gold, credits=credits, free_xp=free_xp,
                                           price_gold=price_gold)

    def active_boosters(self, account_id):
        return tuple(self.garage.active_boosters(account_id).values())

    def set_booster(self, account_id, booster_name, *, install):
        from .containers import BOOSTER_BY_NAME, booster_slot_key
        key = BOOSTER_BY_NAME.get(booster_name)
        if key is None:
            raise ValueError(f'Unknown booster: {booster_name}')
        slot = booster_slot_key(key)
        self.garage.set_active_booster(account_id, slot, key, install=install)
        return slot, key

    def consume_battle_boosters(self, account_id, booster_keys):
        return self.garage.consume_boosters(account_id, booster_keys)

    def reset_account(self, account_id, *, gold=100_000, credits=10_000_000, free_xp=0,
                      price_gold=0, premium_seconds=0):
        """Start with the 3 current major-nation Tier I tanks (T-26, Pz. II, M2 Light)."""
        starters = self._starter_vehicles()
        if not starters:
            raise ValueError('No Tier I starter in the vehicle catalog')
        starter, *extra_vehicles = starters
        extra_researched = self._starter_tier1_researched()
        snapshot = self.garage.reset_to_starter(
            account_id, starter, gold=gold, credits=credits, free_xp=free_xp,
            price_gold=price_gold, extra_researched=extra_researched,
            extra_vehicles=extra_vehicles, premium_seconds=premium_seconds)
        self._provisioned_accounts.discard(account_id)
        return snapshot

    def buy_premium(self, account_id, *, days, price_gold):
        """Extend Premium Account (+50% battle XP and credits) for gold."""
        if type(days) is not int or days < 1 or days > 365:
            raise ValueError('Invalid premium duration')
        from .garage import GarageReward
        seconds = days * 86400
        snapshot, _ = self.garage.grant_bundle(
            account_id, lambda _advance: GarageReward(premium_seconds=seconds), price_gold=price_gold)
        return snapshot, seconds

    def buy_container(self, account_id, container_kind, *, price_gold, quantity=1):
        """Reject unavailable prizes before taking payment, without drawing a reward."""
        if container_kind not in CHESTS:
            raise ValueError('Unknown container')
        if container_kind in MYSTERY_DRAWS and container_kind != 'mystic_1':
            raise ValueError('Container not available for purchase')
        pools = _container_pools(self._catalog_with_meta())
        if container_kind in MYSTERY_DRAWS or container_kind == 'mega':
            # Check the earned items too, so no certificate can become unusable.
            eligible = pools['projekt'] and pools['grand_certificate'] and pools['mystery_certificate']
            if container_kind == 'mega':
                eligible = eligible and pools[black.CERTIFICATE]
        elif container_kind == 'black_box':
            eligible = pools[black.CERTIFICATE]
        elif container_kind == 'snow_globe':
            eligible = any(pools['prem_coll_7_10'].values())
        elif container_kind == 'old_school':
            eligible = pools['old_school_1_4']
        else:
            eligible = pools['prem_coll_5_10']
        if not eligible:
            raise ValueError('No eligible premium or collectible vehicle')
        return self.garage.store_container(account_id, container_kind, price_gold=price_gold, quantity=quantity)

    def open_daily(self, account_id, kind, *, free, rng=None):
        if kind not in DAILY_CHESTS:
            raise ValueError('Unknown daily container')
        pools = _container_pools(self._catalog_with_meta())
        roll = _ContainerRoll(kind, pools, rng if rng is not None else random.SystemRandom())
        snapshot, added = self.garage.grant_bundle(account_id, roll.daily_prize, daily=(kind, free))
        return roll.result(snapshot, added)

    def claim_journal_chest(self, account_id, period, *, rng=None):
        """Open a daily/weekly TaskJournal milestone directly (single 3D opening, no nested box)."""
        from .quests import _load as _load_journal, _save as _save_journal
        pools = _container_pools(self._catalog_with_meta())
        source = rng if rng is not None else random.SystemRandom()
        holder = {}

        def build(advance_charm):
            db = self.garage.db
            board = _load_journal(db, account_id)
            if board is None or board.expired:
                raise ValueError('The daily missions have refreshed')
            changed, direct, chest_kind = board.claim_milestone(period)
            _save_journal(db, account_id, changed)
            if direct is not None:
                roll = _ContainerRoll('daily_small', pools, source)
                roll.reward = direct
                holder['roll'] = roll
                return direct
            roll = _ContainerRoll(chest_kind, pools, source)
            holder['roll'] = roll
            return roll.build(advance_charm)

        snapshot, added = self.garage.grant_bundle(account_id, build)
        return holder['roll'].result(snapshot, added)

    def roll_container(self, account_id, container_kind, *, rng=None):
        """Consume one stored item. Commit unopened boxes without rolling their contents."""
        pools = _container_pools(self._catalog_with_meta())
        roll = _ContainerRoll(container_kind, pools, rng if rng is not None else random.SystemRandom())
        snapshot, added = self.garage.grant_bundle(account_id, roll.build, consume=container_kind)
        return roll.result(snapshot, added)

    def roll_containers_bulk(self, account_id, container_kind, *, max_count=10, rng=None):
        """Open up to ``max_count`` stored containers of one kind and merge their rewards."""
        limit = max(1, min(10, int(max_count)))
        have = self.garage.snapshot(account_id).get('containers', {}).get(container_kind, 0)
        count = min(have, limit)
        if count <= 1:
            return self.roll_container(account_id, container_kind, rng=rng)
        source = rng if rng is not None else random.SystemRandom()
        drops = [self.roll_container(account_id, container_kind, rng=source) for _ in range(count)]
        boxes, charms, mystery_items, xp_certs, tank_certs = {}, {}, {}, {}, {}
        duplicates = {}
        new_ids = []
        seen_ids = set()
        vehicle_names = []
        for drop in drops:
            for dst, src in (
                (boxes, drop['boxes']),
                (charms, drop['charms']),
                (mystery_items, drop['mystery_items']),
                (xp_certs, drop['xp_certificates']),
                (tank_certs, drop['tank_certificates']),
            ):
                for key, value in src.items():
                    dst[key] = dst.get(key, 0) + value
            for cd in drop['vehicle_cds']:
                if cd not in seen_ids:
                    seen_ids.add(cd)
                    new_ids.append(cd)
            if drop['vehicle_name']:
                vehicle_names.append(drop['vehicle_name'])
            for cd, comp in drop['duplicates'].items():
                entry = duplicates.setdefault(cd, {})
                for currency, amount in comp.items():
                    entry[currency] = entry.get(currency, 0) + amount
        gold = sum(d['gold'] for d in drops)
        credits = sum(d['credits'] for d in drops)
        free_xp = sum(d['free_xp'] for d in drops)
        premium = sum(d['premium_seconds'] for d in drops)
        ru_parts = [f'×{count}']
        en_parts = [f'×{count}']
        if gold:
            ru_parts.append(f'+{gold:,} золота'.replace(',', ' '))
            en_parts.append(f'+{gold:,} gold')
        if credits:
            ru_parts.append(f'+{credits:,} кредитов'.replace(',', ' '))
            en_parts.append(f'+{credits:,} credits')
        if free_xp:
            ru_parts.append(f'+{free_xp:,} свободного опыта'.replace(',', ' '))
            en_parts.append(f'+{free_xp:,} free XP')
        if boxes:
            ru_parts.append(f'ящиков: {sum(boxes.values())}')
            en_parts.append(f'boxes: {sum(boxes.values())}')
        return {
            'kind': container_kind,
            'opened_count': count,
            'snapshot': drops[-1]['snapshot'],
            'boxes': boxes,
            'duplicates': duplicates,
            'charms': charms,
            'mystery_items': mystery_items,
            'premium_seconds': premium,
            'xp_certificates': xp_certs,
            'tank_certificates': tank_certs,
            'vehicle_name': ', '.join(vehicle_names),
            'added_vehicle': bool(new_ids),
            'vehicle_cd': new_ids[0] if new_ids else None,
            'vehicle_cds': tuple(new_ids),
            'gold': gold,
            'credits': credits,
            'free_xp': free_xp,
            'reward_text_ru': ', '.join(ru_parts),
            'reward_text_en': ', '.join(en_parts),
        }

    def warm_catalog(self):
        if self.grant_all:
            for entry in self._load_catalog():
                _ammo_rules(self.game, entry['inventory']['descriptor'])

    def needs_reconciliation(self, account_id):
        return account_id not in self._reconciled_accounts

    def _upgrade_descriptor(self, descriptor):
        raw = bytes.fromhex(descriptor)
        if len(raw) != _DESCRIPTOR.size:
            raise ValueError('Invalid vehicle descriptor')
        fields = list(_DESCRIPTOR.unpack(raw))
        new = _engine_changes()[0].get((fields[0] | fields[1] << 8, fields[3]))
        gun = item_cd('gun', fields[7], fields[0] >> 4)
        if new is None:
            return descriptor, None, gun
        fields[3] = new
        updated = _DESCRIPTOR.pack(*fields).hex()
        _, configuration, _ = descriptor_configuration(self.game, updated)
        return updated, configuration.engine, gun

    def _prepare_steps(self, account_id):
        self.store.inventory(account_id, self.game, self.default_definition)
        if self.needs_reconciliation(account_id):
            self.garage.migrate_catalog(account_id, self._upgrade_descriptor, _engine_changes()[1],
                                        _shell_changes())
        if not self.garage._initialized(account_id):
            inventory = self.store.get(account_id).inventory
            definition = self._decode(inventory['descriptor'], inventory['shells'])
            self.garage.ensure(account_id, researched=_installed_cds(definition))
            if not self.grant_all:
                starters = self._starter_vehicles()
                if starters:
                    primary, *others = starters
                    self.garage.reset_to_starter(
                        account_id, primary,
                        gold=500,
                        credits=50_000,
                        free_xp=0,
                        extra_researched=self._starter_tier1_researched(),
                        extra_vehicles=others,
                        premium_seconds=86400)
        if (self.grant_all and not self.garage.is_starter_mode(account_id)
                and account_id not in self._provisioned_accounts):
            snapshot = self.garage.provision_catalog(account_id, self._playable_catalog())
            self._provisioned_accounts.add(account_id)
        else:
            snapshot = self.garage.snapshot(account_id)
        if self.needs_reconciliation(account_id):
            for vehicle in list(snapshot['vehicles']):
                if not self.needs_reconciliation(account_id):
                    # Another garage request finished the migration while login yielded.
                    snapshot = self.garage.snapshot(account_id)
                    break
                try:
                    updated = self._reconcile_vehicle_ammunition(account_id, vehicle)
                    if updated is not None:
                        snapshot = updated
                        vehicle = self._owned_vehicle(snapshot, vehicle['id'])
                    updated = self._reconcile_vehicle_equipment(account_id, vehicle)
                    if updated is not None:
                        snapshot = updated
                except (KeyError, ValueError):
                    # Vehicle from an uninstalled .sbpack or optional vehicle set:
                    # keep its DB row intact and skip reconciliation until reinstalled.
                    continue
                # Every garage write has committed before we let the loop run.
                yield None
            self._reconciled_accounts.add(account_id)
        selected = self._owned_vehicle(snapshot, snapshot['selected_id'])
        try:
            yield self._normalize_ammunition(account_id, selected)
        except (KeyError, ValueError):
            for candidate in snapshot['vehicles']:
                if candidate['id'] == selected['id']:
                    continue
                try:
                    snapshot = self._normalize_ammunition(account_id, candidate)
                    snapshot = self.garage.select_vehicle(account_id, candidate['id'])
                    yield snapshot
                    return
                except (KeyError, ValueError):
                    continue
            yield snapshot

    def prepare(self, account_id):
        for snapshot in self._prepare_steps(account_id):
            pass
        return snapshot

    async def prepare_login(self, account_id):
        deadline = time.monotonic() + .004
        for snapshot in self._prepare_steps(account_id):
            if snapshot is None and time.monotonic() >= deadline:
                await asyncio.sleep(0)
                deadline = time.monotonic() + .004
        return snapshot

    snapshot = prepare

    # -- actions -------------------------------------------------------
    def grant(self, account_id, vehicle_key, configuration=None, operation_id=None):
        self.prepare(account_id)
        research = self._research_of(vehicle_key)
        definition = self.definition_for(research.type_cd, configuration)
        return self.garage.grant_vehicle(
            account_id, research.type_cd, definition.inventory,
            configuration=asdict(definition.configuration),
            researched=_installed_cds(definition), operation_id=operation_id)

    def grant_xp(self, account_id, amount, inventory_id=None, operation_id=None):
        self.prepare(account_id)
        return self.garage.grant_xp(account_id, amount, inventory_id=inventory_id,
                                    operation_id=operation_id)

    def select(self, account_id, inventory_id, operation_id=None):
        vehicle = self._owned_vehicle(self.prepare(account_id), inventory_id)
        self._normalize_ammunition(account_id, vehicle)
        return self.garage.select_vehicle(account_id, inventory_id, operation_id=operation_id)

    def _reconcile_vehicle_ammunition(self, account_id, vehicle):
        """Migrate stale/overflow shells for one vehicle and refund their credit cost."""
        research, ids, capacity, valid_tags, key = _ammo_rules(self.game, vehicle['descriptor'])
        default_tag = valid_tags[0] if valid_tags else self._shell_tag(
            research.nation, research.nation_id, ids[0])
        allowed = set(ids)
        shells = vehicle.get('shells')
        bad_shells = (
            not isinstance(shells, list) or not shells or len(shells) % 2
            or any(type(v) is not int or v < 0 for v in shells)
            or len(set(shells[::2])) * 2 != len(shells)
            or any(cd not in allowed for cd in shells[::2])
            or sum(shells[1::2]) > capacity
        )
        saved_tag = (vehicle.get('configuration') or {}).get('shell')
        tag_set = set(valid_tags) if valid_tags else {default_tag}
        bad_config = bool(default_tag and saved_tag not in tag_set)
        if bad_config and isinstance(saved_tag, str):
            # Preserve a selected HE/premium round when the stock tag split.
            variants = [tag for tag in tag_set if tag.rpartition('_v')[0] == saved_tag
                        and tag.rpartition('_v')[2].isdigit()]
            if len(variants) == 1:
                default_tag = variants[0]
        bad_layout = False
        for entry in vehicle.get('ammo_layouts') or ():
            if (entry.get('turret_cd'), entry.get('gun_cd')) == key:
                eshells = entry.get('shells')
                if (not isinstance(eshells, list) or len(eshells) % 2
                        or any(type(v) is not int for v in eshells)
                        or any(abs(cd) not in allowed for cd in eshells[::2])
                        or any(n < 0 for n in eshells[1::2])
                        or sum(eshells[1::2]) > capacity):
                    bad_layout = True
                    break
        if not (bad_shells or bad_config or bad_layout):
            return None
        shell_cds = set(ids)
        if isinstance(shells, list):
            for cd in shells[::2]:
                if type(cd) is int and cd >= 0:
                    shell_cds.add(cd)
        refund_prices = {cd: _shell_refund_credits(self.game, cd) for cd in shell_cds}
        return self.garage.reconcile_ammunition(
            account_id, vehicle['id'],
            allowed_shells=ids, capacity=capacity,
            default_shell_tag=default_tag,
            valid_shell_tags=tag_set,
            refund_prices=refund_prices,
            layout_key=key)

    def _reconcile_vehicle_equipment(self, account_id, vehicle):
        """Migrate obsolete device tags if a vehicle's optDevicePreset changed across updates."""
        loadout = vehicle.get('loadout')
        if not loadout or not loadout.get('devices'):
            return None
        from .loadouts import OPTIONAL_DEVICE, load_catalog
        catalog = load_catalog(self.game)
        research = self.resolve_type(vehicle['type_cd'])
        preset = catalog.equipment_slots(catalog.vehicle_preset(research.nation, research.name))
        by_tag = {item.tag: item.ident for item in catalog.optional_devices}
        by_id = {item.ident: item.tag for item in catalog.optional_devices}
        devices = list(loadout['devices'])
        unlocked = int(loadout.get('unlocked', 0))
        changed = False
        for slot in range(9):
            tag = devices[slot]
            if tag is None:
                continue
            ident = by_tag.get(tag)
            if ident is None or ident not in preset[slot]:
                replacement = None
                if (unlocked >> slot) & 1:
                    default_id = next((d for d in preset[slot] if d is not None), None)
                    replacement = by_id.get(default_id) if default_id is not None else None
                devices[slot] = replacement
                changed = True
        if not changed:
            return None
        return self.garage.reconcile_equipment(account_id, vehicle['id'], devices)

    def _normalize_ammunition(self, account_id, vehicle):
        # The native three-row editor requires explicit zero-count entries.
        # Resolve only this vehicle's installed gun; never build battle assets.
        reconciled = self._reconcile_vehicle_ammunition(account_id, vehicle)
        if reconciled is not None:
            return reconciled
        from .tech_tree import load_ammo_layout
        research, configuration, _ = self._configuration(vehicle['descriptor'], vehicle['shells'])
        ids, capacity = load_ammo_layout(self.game, research.nation, research.name, configuration)
        return self.garage.set_ammo_loadout(account_id, vehicle['id'], vehicle['shells'],
                                            allowed_shells=ids, capacity=capacity)

    def set_ammo(self, account_id, inventory_id, shell_cd, count, operation_id=None):
        """Set the owned vehicle's AP loadout quantity, bounded by its gun capacity."""
        snapshot = self.prepare(account_id)
        _, definition = self._vehicle_definition(snapshot, inventory_id)
        return self.garage.set_ammo(account_id, inventory_id, shell_cd, count,
                                    capacity=definition.weapon.ammo, operation_id=operation_id)

    def set_ammo_loadout(self, account_id, inventory_id, pairs, operation_id=None):
        """Store compatible quantities of implemented shell kinds."""
        snapshot = self.prepare(account_id)
        vehicle, definition = self._vehicle_definition(snapshot, inventory_id)
        research = self.resolve_type(vehicle['type_cd'])
        specs = load_ammunition(self.game, research.nation, research.name, definition.configuration)
        flat = self.garage._shell_ids(pairs, 'pairs', 64, distinct=False)
        kinds = {spec.compact_id: spec.kind for spec in specs}
        for cd, count in zip(flat[::2], flat[1::2]):
            if count and kinds.get(cd) not in _LOADABLE_KINDS:
                raise ValueError('Unsupported ammunition kind' if cd in kinds
                                 else 'Shell is not compatible with the vehicle')
        ordered = [spec.compact_id for spec in specs]
        return self.garage.set_ammo_loadout(
            account_id, inventory_id, flat, allowed_shells=ordered,
            capacity=definition.weapon.ammo, operation_id=operation_id)

    def exchange_ammo_loadout(self, account_id, inventory_id, signed_pairs, operation_id=None):
        """Native cmd109 ammunition exchange at the installed gun's XML price.

        Positive CDs pay a premium shell in gold, negative CDs pay gold * AMMO_EXCHANGE_RATE
        credits; credit and zero-priced shells ignore the sign. Unloading refunds the shell's
        sale value in credits (premium: gold * rate, then SELL_PRICE_FACTOR).
        """
        vehicle = self._owned_vehicle(self.prepare(account_id), inventory_id)
        terms, kinds = self._ammo_terms(vehicle['descriptor'], vehicle['shells'])
        pairs = self.garage._signed_pairs(signed_pairs)
        for signed, count in pairs:
            if count and kinds.get(abs(signed)) not in _LOADABLE_KINDS:
                raise ValueError('Unsupported ammunition kind' if abs(signed) in kinds
                                 else 'Shell is not compatible with the vehicle')
        return self.garage.exchange_ammo_loadout(
            account_id, vehicle['id'], [v for pair in pairs for v in pair],
            operation_id=operation_id, **terms)

    def _ammo_terms(self, descriptor, shells):
        """One ammo-only source of authoritative layout, prices and typed module keys."""
        from .catalog import AMMO_EXCHANGE_RATE, sale_credits
        from .tech_tree import load_ammo_layout
        research, configuration, raw = self._configuration(descriptor, shells)
        configuration = replace(configuration, shell=None)
        ids, capacity = load_ammo_layout(self.game, research.nation, research.name, configuration)
        specs = load_ammunition(self.game, research.nation, research.name, configuration)
        if tuple(spec.compact_id for spec in specs) != tuple(ids):
            raise ValueError('Ammunition resources disagree on the gun shells')
        rate = AMMO_EXCHANGE_RATE
        if type(rate) is not int or rate <= 0:
            raise ValueError('Invalid ammunition exchange rate')
        prices = {}
        for spec in specs:
            # The native ammo editor reads baseMoney from the installed gun's
            # shell descriptor; cmd300 supplies priceInfo/discount metadata.
            credits, gold = spec.price_credits, spec.price_gold
            if type(credits) is not int or type(gold) is not int or credits < 0 or gold < 0 or credits and gold:
                raise ValueError('Invalid shell price')
            if gold:
                prices[spec.compact_id] = ((0, gold), (gold * rate, 0), sale_credits(gold * rate))
            else:
                prices[spec.compact_id] = ((credits, 0), (credits, 0), sale_credits(credits))
        _, _, _, _, _, _, turret, gun, _ = _DESCRIPTOR.unpack(raw)
        key = (item_cd('turret', turret, research.nation_id), item_cd('gun', gun, research.nation_id))
        return (dict(allowed_shells=list(ids), capacity=capacity, prices=prices,
                     layout_key=key, expected_descriptor=descriptor),
                {spec.compact_id: spec.kind for spec in specs})

    def battle_ammunition(self, vehicle):
        """Prepare settlement from immutable entry counts and actual live remaining rounds."""
        if vehicle.loadout_shells is None:
            raise ValueError('Battle vehicle has no persistent ammunition snapshot')
        initial = list(vehicle.loadout_shells)
        terms, _ = self._ammo_terms(vehicle.descriptor.hex(), initial)
        remaining = dict(vehicle.ammo_by_shell)
        remaining[vehicle.shell_id] = vehicle.ammo
        return dict(terms, initial=initial, remaining=remaining)

    def set_ammo_setting(self, account_id, inventory_id, setting, enabled, operation_id=None):
        """Native per-vehicle settings flag, e.g. garage.AMMO_AUTO_RESUPPLY; other flags kept."""
        vehicle = self._owned_vehicle(self.prepare(account_id), inventory_id)
        seed = {}
        if enabled and setting == 4:
            terms, _ = self._ammo_terms(vehicle['descriptor'], vehicle['shells'])
            seed = {k:terms[k] for k in ('layout_key', 'allowed_shells', 'expected_descriptor')}
        return self.garage.set_ammo_setting(account_id, inventory_id, setting, enabled,
                                            operation_id=operation_id, **seed)

    def _target_cd(self, research, slot, tag):
        if slot == 'vehicle':
            return lookup_vehicle(self.game, research.nation, tag).type_cd
        module = next((m for m in research.modules if m.slot == slot and m.tag == tag), None)
        if module is None:
            raise ValueError(f'Unlock target is not a module of the vehicle: {slot}/{tag}')
        return item_cd(slot, module.ident, research.nation_id)

    def research(self, account_id, inventory_id, target_cd, allow_free_xp=True, operation_id=None):
        snapshot = self.prepare(account_id)
        vehicle = next((v for v in snapshot['vehicles'] if v['id'] == inventory_id), None)
        if vehicle is None:
            raise ValueError('Vehicle is not in the garage')
        research = self.resolve_type(vehicle['type_cd'])
        cost, parent = self._research_edge(research, set(snapshot['researched']), target_cd)
        return self.garage.research_item(
            account_id, target_cd, cost, inventory_id=inventory_id, prerequisites=(parent,),
            allow_free_xp=allow_free_xp, operation_id=operation_id)

    def research_index(self, account_id, source_type_cd, index, operation_id=None):
        """Native UnlockItemRequest selects an edge by index, not by target CD."""
        if type(index) is not int or index < 0:
            raise ValueError('Invalid research index')
        research = self.resolve_type(source_type_cd)
        if index >= len(research.native_unlocks):
            raise ValueError('Research index is unavailable for this vehicle')
        edge = research.native_unlocks[index]
        if edge is None:
            raise ValueError('Unlock requires a non-XP currency that is not supported')
        snapshot = self.prepare(account_id)
        vehicle = next((v for v in snapshot['vehicles'] if v['type_cd'] == source_type_cd), None)
        if vehicle is None:
            raise ValueError('The research source vehicle must be in your garage')
        target = self._target_cd(research, *edge.target)
        parent = (research.type_cd if edge.source is None
                  else self._target_cd(research, *edge.source))
        return self.garage.research_item(
            account_id, target, edge.xp, inventory_id=vehicle['id'],
            prerequisites=(parent,), operation_id=operation_id)

    def _research_edge(self, research, owned, target_cd):
        """Cheapest unlock edge of `target_cd` whose source is researched: (xp, parent)."""
        candidates = []
        for edge in research.unlocks:
            try:
                if self._target_cd(research, *edge.target) != target_cd:
                    continue
                parent = (research.type_cd if edge.source is None
                          else self._target_cd(research, *edge.source))
            except ValueError:
                continue
            candidates.append((edge.xp, parent))
        if not candidates:
            if any(self._unsupported_matches(research, entry, target_cd)
                   for entry in research.unsupported_unlocks):
                raise ValueError('Unlock requires a non-XP currency that is not supported')
            raise ValueError('Target is not unlocked by this vehicle')
        open_edges = [c for c in candidates if c[1] in owned]
        if not open_edges:
            raise ValueError('Prerequisites are not researched')
        return min(open_edges)

    def _unsupported_matches(self, research, entry, target_cd):
        kind, tag, _ = entry.split(':', 2)
        slot = {'fuelTank': 'fuel_tank'}.get(kind, kind)
        try:
            return self._target_cd(research, slot, tag) == target_cd
        except ValueError:
            return False

    def buy(self, account_id, vehicle_key, operation_id=None):
        self.prepare(account_id)
        research = self._research_of(vehicle_key)
        if research.credits is None or research.gold is not None:
            raise ValueError('Vehicle is not purchasable for credits')
        definition = self.definition_for(research.type_cd)
        return self.garage.buy_vehicle(
            account_id, research.type_cd, definition.inventory, research.credits,
            configuration=asdict(definition.configuration),
            researched=_installed_cds(definition), operation_id=operation_id,
            require_researched=(research.tier != 1))

    def sell(self, account_id, inventory_id, operation_id=None):
        snapshot = self.prepare(account_id)
        vehicle = self._owned_vehicle(snapshot, inventory_id)
        research = self.resolve_type(vehicle['type_cd'])
        if research.credits is None or research.gold is not None:
            raise ValueError('Only ordinary credit vehicles can be sold in this sandbox')
        from .catalog import vehicle_sale_credits
        ammo_refund = 0
        prefs = self.garage._prefs(account_id, inventory_id)
        if prefs is not None:
            free = prefs.get('free', {})
            shells = vehicle.get('shells', ())
            for cd, count in zip(shells[::2], shells[1::2]):
                paid = max(0, int(count) - int(free.get(cd, 0)))
                if paid > 0:
                    try:
                        ammo_refund += _shell_refund_credits(self.game, cd) * paid
                    except (KeyError, ValueError):
                        pass
        return self.garage.sell_vehicle(
            account_id, inventory_id, vehicle_sale_credits(research.credits) + ammo_refund,
            expected_descriptor=vehicle['descriptor'], operation_id=operation_id)

    def _module_steps(self, research, modules, researched):
        # Fixed mounts can be listed as turrets with no unlock or price of
        # their own. Their compatible gun grants the mount as part of the pair.
        mount_prerequisites = {}
        if len(modules) == 2:
            turret = next(m for m in modules if m.slot == 'turret')
            gun = next(m for m in modules if m.slot == 'gun')
            target = ('turret', turret.tag)
            if (turret.credits == 0 and all(edge.target != target for edge in research.unlocks)
                    and not any(entry.startswith(f'turret:{turret.tag}:')
                                for entry in research.unsupported_unlocks)):
                mount_prerequisites[turret] = item_cd('gun', gun.ident, research.nation_id)

        def steps(order):
            owned = set(researched)
            result = []
            for module in order:
                cd = item_cd(module.slot, module.ident, research.nation_id)
                if cd in owned:
                    result.append((cd, 0, ()))
                    continue
                if module in mount_prerequisites:
                    cost, parent = 0, mount_prerequisites[module]
                    if parent not in owned:
                        raise ValueError('The compatible gun must be researched first')
                else:
                    cost, parent = self._research_edge(research, owned, cd)
                result.append((cd, cost, (parent,)))
                owned.add(cd)
            return result

        try:
            return steps(modules)
        except ValueError:
            if len(modules) == 1:
                raise
            return steps(modules[::-1])

    def _plan_install(self, snapshot, inventory_id, slot, tag, *, paired_cd=0, research_modules=False):
        if slot not in _MODULE_SLOTS:
            raise ValueError('Unknown module slot')
        if inventory_id is not None and type(inventory_id) is not int:
            raise ValueError('inventory_id must be an integer')
        wanted = snapshot['selected_id'] if inventory_id is None else inventory_id
        vehicle = self._owned_vehicle(snapshot, wanted)
        research, current, _ = self._configuration(vehicle['descriptor'], vehicle['shells'])
        module = next((m for m in research.modules if m.slot == slot and m.tag == tag), None)
        if module is None:
            raise ValueError('Module does not belong to the vehicle')
        if module.credits is None:
            raise ValueError('Module is not purchasable for credits')

        def shells(configuration):
            return _ap_shells(self.game, research.nation, research.name,
                              configuration.turret, configuration.gun)

        configuration = replace(current, **{slot: tag})
        modules = (module,)
        request = dict(op='install_module', inventory_id=vehicle['id'], slot=slot, tag=tag)
        opposite = {'gun': 'turret', 'turret': 'gun'}.get(slot)
        if paired_cd:
            paired = next((m for m in research.modules if m.slot == opposite
                           and item_cd(m.slot, m.ident, research.nation_id) == paired_cd), None)
            if paired is None or paired.credits is None:
                raise ValueError('Paired module must be a gun or turret of this vehicle')
            configuration = replace(configuration, **{paired.slot: paired.tag})
            modules = (paired, module)
            request['paired_cd'] = paired_cd
        elif slot in ('gun', 'turret') and not shells(configuration):
            candidates = []
            owned = set(snapshot['researched'])
            for companion in research.modules:
                if companion.slot != opposite or companion.credits is None:
                    continue
                candidate = replace(configuration, **{opposite: companion.tag})
                if not shells(candidate):
                    continue
                comp_cd = item_cd(companion.slot, companion.ident, research.nation_id)
                if not research_modules:
                    if comp_cd not in owned:
                        continue
                    candidates.append((0, companion.credits, companion.ident, candidate, (companion, module)))
                    continue
                pair = (companion, module)
                try:
                    steps = self._module_steps(research, pair, owned)
                except ValueError:
                    continue
                candidates.append((sum(step[1] for step in steps), companion.credits,
                                   companion.ident, candidate, pair))
            if not candidates:
                raise ValueError(f'Research the required {opposite} prerequisites first')
            _, _, _, configuration, modules = min(candidates, key=lambda row: row[:3])

        if slot in ('gun', 'turret'):
            options = shells(configuration)
            if not options:
                raise ValueError('Gun is incompatible with the turret or has no supported shell')
            if configuration.shell not in options:
                configuration = replace(configuration, shell=options[0])

        definition = load_inventory_vehicle(self.game, research, configuration)
        return dict(
            vehicle=vehicle, definition=definition,
            target_cd=item_cd(slot, module.ident, research.nation_id),
            steps=self._module_steps(research, modules, snapshot['researched']) if research_modules else (),
            credits_cost=sum(m.credits for m in modules if m.tag != getattr(current, m.slot)),
            operation_request=request)

    def _gun_change_ammo_refund(self, account_id, vehicle, new_inventory):
        if vehicle['descriptor'][24:28] == new_inventory['descriptor'][24:28]:
            return 0
        prefs = self.garage._prefs(account_id, vehicle['id'])
        if prefs is None:
            return 0
        free = prefs.get('free', {})
        shells = vehicle.get('shells', ())
        refund = 0
        for cd, count in zip(shells[::2], shells[1::2]):
            paid = max(0, int(count) - int(free.get(cd, 0)))
            if paid > 0:
                try:
                    refund += _shell_refund_credits(self.game, cd) * paid
                except (KeyError, ValueError):
                    pass
        return refund

    def install(self, account_id, inventory_id, slot, tag, operation_id=None):
        plan = self._plan_install(self.prepare(account_id), inventory_id, slot, tag)
        vehicle, definition = plan['vehicle'], plan['definition']
        refund = self._gun_change_ammo_refund(account_id, vehicle, definition.inventory)
        return self.garage.install_configuration(
            account_id, vehicle['id'], definition.inventory,
            configuration=asdict(definition.configuration),
            required_research=(plan['target_cd'],),
            credits_cost=plan['credits_cost'], credits_refund=refund, operation_id=operation_id,
            expected_descriptor=vehicle['descriptor'], operation_request=plan['operation_request'])

    def research_and_install(self, account_id, inventory_id, slot, tag, operation_id=None, *, paired_cd=0):
        """Research missing parts and install the compatible configuration atomically."""
        plan = self._plan_install(self.prepare(account_id), inventory_id, slot, tag,
                                  paired_cd=paired_cd, research_modules=True)
        vehicle, definition = plan['vehicle'], plan['definition']
        refund = self._gun_change_ammo_refund(account_id, vehicle, definition.inventory)
        *prior, (target, cost, parents) = plan['steps']
        return self.garage.research_and_install(
            account_id, vehicle['id'], definition.inventory,
            configuration=asdict(definition.configuration), item_cd=target, xp_cost=cost,
            prerequisites=parents, prior_research=prior, credits_cost=plan['credits_cost'],
            credits_refund=refund, operation_id=operation_id,
            expected_descriptor=vehicle['descriptor'],
            operation_request=dict(plan['operation_request'], op='research_and_install'))
