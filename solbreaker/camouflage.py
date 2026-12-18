"""Seasonal and all-season paint from the player's pinned game resources."""
from functools import lru_cache
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from .dvpl import read
from .garage import CAMOUFLAGE_SLOTS, GarageStore
from .loadouts import vehicle_key
from .storage import AccountStore, account_access

SEASONS = ('winter', 'summer', 'desert')
ATTACHMENT_SLOT = 3
ALL_MAPS_SLOT = 4
CUSTOMIZATION_KIND = 'customization'
_ALL_SEASONS = frozenset(SEASONS)

_VEHICLE_FIELDS = {'name', 'tags', 'minLevel', 'maxLevel'}


def _known_filter(block):
    if block.tag not in ('include', 'exclude'):
        return False
    for child in block:
        if child.tag == 'nations' and not len(child):
            continue
        if child.tag != 'vehicle' or not len(child):
            return False
        if any(len(field) or field.tag not in _VEHICLE_FIELDS for field in child):
            return False
    return bool(len(block))


def _matches(block, nation, name, tags, level):
    def field_matches(field):
        values = (field.text or '').split()
        if field.tag == 'name':
            return f'{nation}:{name}' in values
        if field.tag == 'tags':
            return bool(tags.intersection(values))
        if field.tag == 'minLevel':
            return level >= int(field.text)
        if field.tag == 'maxLevel':
            return level <= int(field.text)
        return False

    return all(
        nation in (child.text or '').split() if child.tag == 'nations'
        else all(field_matches(field) for field in child)
        for child in block
    )


@lru_cache(maxsize=4)
def _paint_catalog(game):
    root = ET.fromstring(read(game / 'Data/XML/item_defs/vehicles/common/camouflages.xml.dvpl'))
    paints = []
    for paint in root.find('camouflages'):
        seasons = frozenset(paint.findtext('kind', '').split())
        is_attachment = seasons == {CUSTOMIZATION_KIND}
        if (paint.findtext('script', '').strip() != 'Camouflage'
                or not seasons or not (is_attachment or seasons <= _ALL_SEASONS)):
            continue
        restrictions = paint.findall('vehicleFilter/*')
        if any(not _known_filter(block) for block in restrictions):
            continue
        includes = tuple(block for block in restrictions if block.tag == 'include')
        shop_hidden = paint.findtext('notInShop', '').strip()
        if shop_hidden != 'false' and not is_attachment:
            # Event, battle-pass, clan and rare skins are owned via fullUnlocks
            # even when notInShop=true. Hidden legendary paints still require an
            # explicit tank restriction so unattached placeholders stay hidden.
            group = paint.findtext('group', '').strip()
            if shop_hidden != 'true':
                continue
            if group == 'legendary':
                if not includes or not all(
                        (block.findtext('vehicle/name') or '').strip() for block in includes):
                    continue
            elif group not in ('improved', 'special', 'standard'):
                continue
        # ItemCompactDescr: kind 8 (camouflage), common nation 15.
        compact_id = (int(paint.findtext('id')) << 8) | 0xf8
        excludes = tuple(block for block in restrictions if block.tag == 'exclude')
        paints.append((paint.tag, compact_id, seasons, includes, excludes))
    return tuple(sorted(paints, key=lambda paint: paint[0]))


def unlocked_paints(game):
    return [compact_id for _, compact_id, _, _, _ in _paint_catalog(game)]


@lru_cache(maxsize=64)
def _vehicle_tags_and_tier(game, nation, name):
    vehicles = Path(game) / 'Data/XML/item_defs/vehicles'
    tank = ET.fromstring(read(vehicles / nation / 'list.xml.dvpl')).find(name)
    return frozenset(tank.findtext('tags', '').split()), int(tank.findtext('level'))


def compatible_paints(game, type_cd, *, slot=None):
    if slot is not None and slot != ATTACHMENT_SLOT and slot not in CAMOUFLAGE_SLOTS:
        raise ValueError('Unsupported camouflage slot')
    want_attachment = slot == ATTACHMENT_SLOT
    nation, name = vehicle_key(game, type_cd)
    tags, tier = _vehicle_tags_and_tier(game, nation, name)
    paints = {}
    for tag, compact_id, seasons, includes, excludes in _paint_catalog(game):
        if want_attachment:
            if seasons != {CUSTOMIZATION_KIND}:
                continue
        else:
            # Blitz 11.21 allows equipping any seasonal camouflage in any map slot
            # as well as in the "one camo for all maps" (ALL_MAPS_SLOT) mode.
            if not seasons <= _ALL_SEASONS:
                continue
        if includes and not any(_matches(block, nation, name, tags, tier) for block in includes):
            continue
        if any(_matches(block, nation, name, tags, tier) for block in excludes):
            continue
        paints[tag] = compact_id
    return paints


def battle_paint(vehicle, map_id):
    from .map_catalog import map_camouflage_slot

    slots = vehicle.get('camouflage_slots')
    return vehicle.get('camouflage', 0) if slots is None else slots[map_camouflage_slot(map_id)]


def configure(state, account_id, inventory_id, *, paint=None, clear=False, vehicles=False):
    manifest = json.loads((state / 'manifest.json').read_text(encoding='utf-8'))
    private = state / 'private'
    with account_access(private):
        store = AccountStore(private)
        try:
            garage = GarageStore(store)
            if account_id is None:
                ids = [row[0] for row in store.db.execute(
                    'SELECT account_id FROM garage_profiles ORDER BY account_id')]
                if len(ids) != 1:
                    choices = ', '.join(map(str, ids)) or 'none'
                    raise ValueError(f'Specify --account-id. Initialized garages: {choices}')
                account_id = ids[0]
            snapshot = garage.snapshot(account_id)
            game = Path(manifest['game'])
            if vehicles:
                result = []
                for v in snapshot['vehicles']:
                    try:
                        name = '/'.join(vehicle_key(game, v['type_cd']))
                    except (KeyError, ValueError):
                        name = None
                    result.append({'vehicle': v['id'], 'name': name, 'type_cd': v['type_cd']})
                return result
            if inventory_id is None:
                inventory_id = snapshot['selected_id']
            vehicle = next((v for v in snapshot['vehicles'] if v['id'] == inventory_id), None)
            if vehicle is None:
                raise ValueError('Vehicle is not in the garage')
            paints = compatible_paints(game, vehicle['type_cd'])
            if paint is not None and paint not in paints:
                raise ValueError('Unknown or incompatible paint. Run the command without --set to list choices')
            cd = vehicle.get('camouflage', 0)
            if paint is not None or clear:
                cd = 0 if clear else paints[paint]
                garage.set_camouflage(account_id, inventory_id, cd)
            return {'account_id': account_id, 'vehicle': inventory_id,
                    'name': '/'.join(vehicle_key(game, vehicle['type_cd'])),
                    'camouflage': next((tag for tag, ident in paints.items() if ident == cd), None),
                    'available': list(paints)}
        finally:
            store.close()
