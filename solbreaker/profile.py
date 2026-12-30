"""Minimal local account state for the pinned native client."""
from functools import lru_cache
from pathlib import Path

from .garage import SINGLE_CAMO_MODE
from .training_config import BATTLE_MODES, FOOTBALL_QUEUE, PROVING_GROUND_MODE, SENSE_QUEUE
from .vehicle_data import MAX_VEHICLE_TIER
from .vehicles import stock_m2, stock_ammo

TRAINING_RETURN = 'Local/BattleSettings/ReturnToBattle'
# The abilities registry uses lunar, while the game-mode filter uses Lunar.
ARCADE_ABILITIES = {'uprising': 'hellgames', 'mad_games': 'arcade', 'gravity': 'lunar',
                    'gravitizing': 'gravitizing'}
BOTS_TITLE = 'Local/BotsTitle'
PROVING_GROUND_TITLE = 'Local/ProvingGround/Title'
PROVING_GROUND_DESCRIPTION = 'Local/ProvingGround/Description'
SENSE_TITLE = 'Local/Sense/Title'
SENSE_DESCRIPTION = 'Local/Sense/Description'
FOOTBALL_TITLE = 'Local/Football/Title'
FOOTBALL_DESCRIPTION = 'Local/Football/Description'
BOT_QUEUE_TITLES = {mode: f'Local/BotQueue/{mode}' for mode in BATTLE_MODES}


def game_mode_descriptions(training_return, rules=None):
    abilities = ARCADE_ABILITIES.get(rules, '')
    return {
        1: {'description': TRAINING_RETURN if training_return else 'Local/TargetDescription',
            'arcadeAbilities': abilities if training_return else ''},
        7: {'titleString': BOTS_TITLE if training_return else BOT_QUEUE_TITLES.get(rules, BOTS_TITLE),
            'description': TRAINING_RETURN if training_return else 'Local/BotsDescription',
            'arcadeAbilities': abilities},
    }


@lru_cache(maxsize=2)
def vehicle_descriptor(game):
    return stock_m2(Path(game))


def _camouflage_slots(vehicle):
    # The hangar reads slot 4 in single-camo mode, while battle maps still
    # select the matching seasonal paint. Slot 3 is always the attachment.
    seasons = vehicle.get('camouflage_slots', [vehicle.get('camouflage', 0)] * 3)
    shared = seasons[1] if vehicle.get('ammo_settings', 0) & SINGLE_CAMO_MODE else 0
    return [*seasons, vehicle.get('attachment', 0), shared, 0]


def account_snapshot(previous_revision, game, progress, inventory=None, *, garage=None,
                     training_return=False, bot_rules=None, proving_ground=False,
                     vehicle_locks=(), cleared_vehicle_locks=()):
    """Full bootstrap when previous_revision is None; otherwise a cache delta."""
    if garage is not None:
        inventory = next((v for v in garage['vehicles'] if v['id'] == garage['selected_id']), None)
        if inventory is None:
            raise ValueError('Selected vehicle is not in the garage')
    # StatsData::Update reads cache.gameModes; its observer creates the
    # GameMode objects before the inventory/hangar asks for mode 1 (regular).
    # The installed eGameMode registry defines 1=regular, 2=training, 6=tutorial.
    slots = [(1, "regular"), (2, "training"), (6, "tutorial"), (7, "rating")]
    if proving_ground:
        slots.append((PROVING_GROUND_MODE, "arcade"))
        slots.append((SENSE_QUEUE, "hellgames"))
        slots.append((FOOTBALL_QUEUE, "gravitizing"))
    modes = {mode: {"name": name, "allowLevels": list(range(1, MAX_VEHICLE_TIER + 1)),
                    "allowSquads": False, "squadCapacity": 1,
                    "activeStartTime": 0, "activeFinishTime": 4102444800,
                    "visibleStartTime": 0, "visibleFinishTime": 4102444800}
             for mode, name in slots}
    if proving_ground:
        modes[PROVING_GROUND_MODE].update(titleString=PROVING_GROUND_TITLE,
                                          description=PROVING_GROUND_DESCRIPTION)
        modes[SENSE_QUEUE].update(titleString=SENSE_TITLE, description=SENSE_DESCRIPTION)
        modes[FOOTBALL_QUEUE].update(titleString=FOOTBALL_TITLE, description=FOOTBALL_DESCRIPTION)
    modes[1]['titleString'] = 'Local/TargetTitle'
    for mode, fields in game_mode_descriptions(training_return, bot_rules).items():
        modes[mode].update(fields)
    snapshot = {"prevRev": previous_revision, "rev": progress["revision"],
            "stats": {"credits": progress["credits"], "gold": progress.get("gold", 0), "freeXP": 0, "slots": 5,
                      "diary": bytes.fromhex(progress.get('diary', ''))},
            "cache": {"gameModes": modes,
                      # Blitz stores a pair (reason, timestamp) for each locked
                      # inventory vehicle. ON_ARENA=1 is the stock in-battle
                      # lock that drives the hangar card and its padlock icon.
                      "vehsLock": {**{vehicle_id: (1, 0) for vehicle_id in vehicle_locks},
                                   **{vehicle_id: None for vehicle_id in cleared_vehicle_locks}}},
            "garageTutorial": {"tutorialsCompleted": (1 << 63) - 1, "lastStep": 0, "completeStatus": 1},
            "inventory": {1: {"serialized": {1: bytes.fromhex(inventory['descriptor']) if inventory else vehicle_descriptor(game)},
                               "shells": {1: inventory['shells'] if inventory else stock_ammo(Path(game))}}}}
    if 'premium_expiry' in progress:
        # 11.22 reads this absolute timestamp from account, not stats.
        snapshot['account'] = {'premiumExpiryTime': progress['premium_expiry']}
    if previous_revision is None:
        # Native AccountData treats the presence of an integer prevRev as a
        # delta, even at revision zero. Full initialization restores selection.
        snapshot.pop('prevRev')
    if garage is not None:
        vehicles = garage['vehicles']
        from .loadouts import native_inventory, vehicle_key
        if (Path(game) / 'Data/XML/item_defs/vehicles/common/nations.xml.dvpl').is_file():
            known_vehicles = []
            for v in vehicles:
                try:
                    vehicle_key(game, v['type_cd'])
                except (KeyError, ValueError):
                    continue
                known_vehicles.append(v)
            vehicles = known_vehicles
        snapshot['inventory'][1] = {
            'serialized': {v['id']: bytes.fromhex(v['descriptor']) for v in vehicles},
            'shells': {v['id']: v['shells'] for v in vehicles},
            'settings': {v['id']: v['ammo_settings'] for v in vehicles if 'ammo_settings' in v},
            'camos': {v['id']: _camouflage_slots(v)
                      for v in vehicles if 'camouflage_slots' in v or 'camouflage' in v or 'attachment' in v},
            # Native layout keys are typed compact turret/gun descriptors;
            # signed shell CDs retain the per-shell currency choice, even at0.
            'shellsLayout': {v['id']: {
                (entry['turret_cd'], entry['gun_cd']): list(entry['shells'])
                for entry in v['ammo_layouts']} for v in vehicles if 'ammo_layouts' in v}}
        snapshot['stats']['slots'] = max(5, len(vehicles) + 1)
        snapshot['stats']['freeXP'] = garage['free_xp']
        snapshot['stats']['vehTypeXP'] = {v['type_cd']: v['xp']
            for v in garage.get('type_xp', vehicles)}
        snapshot['stats']['multipliedXPVehs'] = {
            ('daily', '_r'): list(garage.get('daily_x2_used', ())),
        }
        snapshot['stats']['unlocks'] = list(garage['researched'])
        # Local sandbox has no daily sale quota. The native default (missing
        # StatsData+0x158) is zero and prevents opening the sale dialog at all.
        snapshot['stats']['vehicleSellsLeft'] = (1 << 31)-1
        loadouts, slots = native_inventory(game, vehicles)
        snapshot['inventory'][1].update(loadouts)
        snapshot['stats']['optDeviceSlots'] = slots
        if any(key in garage for key in ('containers', 'container_charms', 'xp_certificates', 'mystery_items')):
            from .daily_chests import daily_state
            snapshot['dailyBonus'] = daily_state(progress)
            from .containers import JOURNAL_POINTS, installed_boosters_sync, quantities
            snapshot[('taskJournalData', '_r')] = {
                'currencies': {period: item.name for period, item in JOURNAL_POINTS.items()}}
            if stuff := quantities(garage, delta=previous_revision is not None):
                snapshot['inventory'][14] = stuff
            if 'active_boosters' in garage:
                snapshot['boosters'] = installed_boosters_sync(garage, delta=previous_revision is not None)
    return snapshot


def account_vehicle_delta(previous_revision, game, progress, garage, *,
                          vehicle_ids=(), removed=(), removed_types=(),
                          include_unlocks=False, inventory=True, include_storage=False):
    """Build a minimal AccountData delta for one or a few mutated hangar vehicles.

    Avoids re-serializing and re-sending 500+ garage vehicles on every camo,
    attachment, ammo, loadout or module click (eliminating 1-2s UI freezes).
    """
    vehicles = garage['vehicles']
    stats = {
        'credits': progress['credits'],
        'gold': progress['gold'],
        'freeXP': garage['free_xp'],
        'slots': max(5, len(vehicles) + 1),
    }
    if include_unlocks or not inventory:
        stats['unlocks'] = list(garage['researched'])
        stats['vehTypeXP'] = {v['type_cd']: v['xp'] for v in garage.get('type_xp', vehicles)}
        stats['multipliedXPVehs'] = {
            ('daily', '_r'): list(garage.get('daily_x2_used', ())),
        }
    update = {'prevRev': previous_revision, 'rev': progress['revision'], 'stats': stats}
    if include_storage:
        if 'premium_expiry' in progress:
            update['account'] = {'premiumExpiryTime': progress['premium_expiry']}
        from .daily_chests import daily_state
        update['dailyBonus'] = daily_state(progress)
        from .containers import installed_boosters_sync, quantities
        update['inventory'] = {14: quantities(garage, delta=True)}
        if 'active_boosters' in garage:
            update['boosters'] = installed_boosters_sync(garage, delta=True)
    if not inventory:
        return update

    target_ids = set(vehicle_ids)
    subset = [v for v in vehicles if v['id'] in target_ids]
    inv1 = {}
    if subset:
        inv1['serialized'] = {v['id']: bytes.fromhex(v['descriptor']) for v in subset}
        inv1['shells'] = {v['id']: v['shells'] for v in subset}
        settings = {v['id']: v['ammo_settings'] for v in subset if 'ammo_settings' in v}
        if settings:
            inv1['settings'] = settings
        camos = {v['id']: _camouflage_slots(v)
                 for v in subset if 'camouflage_slots' in v or 'camouflage' in v or 'attachment' in v}
        if camos:
            inv1['camos'] = camos
        layouts = {v['id']: {
            (entry['turret_cd'], entry['gun_cd']): list(entry['shells'])
            for entry in v['ammo_layouts']} for v in subset if 'ammo_layouts' in v}
        if layouts:
            inv1['shellsLayout'] = layouts
        from .loadouts import native_inventory
        loadouts, slots = native_inventory(game, subset)
        for key, mapping in loadouts.items():
            if mapping:
                inv1[key] = mapping
        if slots:
            stats['optDeviceSlots'] = slots

    if removed:
        for key in ('serialized', 'shells', 'eqs', 'prov', 'settings', 'shellsLayout', 'camos'):
            bucket = inv1.setdefault(key, {})
            for inventory_id in removed:
                bucket[inventory_id] = None
    if removed_types:
        opt_slots = stats.setdefault('optDeviceSlots', {})
        for type_cd in removed_types:
            # StatsData in 11.22 iterates each row map, even for sold tanks.
            # Only the inventory maps accept None as a deletion marker.
            opt_slots.setdefault(type_cd, {})
            if include_unlocks:
                stats['vehTypeXP'].setdefault(type_cd, 0)
    if inv1:
        update.setdefault('inventory', {})[1] = inv1
    return update


def account_profile_parts(snapshot, *, ammo_only=True, defer_extras=False):
    """Separate a bootstrap from complete per-vehicle inventory deltas.

    Prefer deferring just ammunition layouts: the established bootstrap
    still creates the entire garage before its observers receive the deltas.
    When large garages with full camouflage unlocks exceed one message,
    ``defer_extras=True`` keeps every serialized vehicle, its camos and its
    vehicle settings (including ``SINGLE_CAMO_MODE``) in the bootstrap so the
    client restores the saved hangar tank and its paint immediately while
    deferring shells, loadouts and stats tables.
    The final fallback defers all inventory records. A vehicle's shellsLayout
    map (including every installed turret/gun key and its flat list) is
    indivisible. This copies the map layers it changes and never mutates the
    snapshot.
    """
    baseline = dict(snapshot)
    deltas = []
    if defer_extras:
        stats = baseline.get('stats')
        if isinstance(stats, dict):
            kept_stats = dict(stats)
            for stat_key in ('optDeviceSlots', 'vehTypeXP', 'unlocks'):
                if stat_key in kept_stats:
                    deltas.append({'stats': {stat_key: kept_stats.pop(stat_key)}})
            baseline['stats'] = kept_stats
    source = snapshot.get('inventory')
    if not isinstance(source, dict):
        return baseline, tuple(deltas)
    inventory = dict(source)
    baseline['inventory'] = inventory
    extra_fields = ('shells', 'shellsLayout', 'eqs', 'prov')
    for kind, fields in source.items():
        if not isinstance(fields, dict):
            continue
        kept = dict(fields)
        inventory[kind] = kept
        grouped = {}
        for field, records in fields.items():
            if defer_extras and field not in extra_fields:
                continue
            if not defer_extras and ammo_only and field != 'shellsLayout':
                continue
            if not isinstance(records, dict) or not records:
                continue
            del kept[field]
            for vehicle_id, record in records.items():
                grouped.setdefault(vehicle_id, {})[field] = {vehicle_id: record}
        deltas.extend({'inventory': {kind: record}} for record in grouped.values())
    return baseline, tuple(deltas)
