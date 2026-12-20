"""Automatic migration and credit refund for obsolete vehicle shells."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

from solbreaker.catalog import AMMO_EXCHANGE_RATE
from solbreaker.dvpl import read as read_dvpl
from solbreaker.garage import AMMO_AUTO_RESUPPLY, GarageStore
from solbreaker.progression import ProgressionService, SHELL_KIND
from solbreaker.storage import AccountStore
from solbreaker.tech_tree import _price

PILOT_CLIENT = Path(__file__).resolve().parent.parent / 'runtime/sense/pilot/client'


class GarageReconcileAmmoTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = AccountStore(Path(temporary.name))
        self.addCleanup(self.store.close)
        self.descriptor = (b'\x01\x01' + bytes(13)).hex()
        self.old_shells = [10, 10, 266, 4, 522, 2]
        with self.store.db:
            self.store.db.execute('UPDATE accounts SET inventory=? WHERE id=1', (
                json.dumps(dict(descriptor=self.descriptor, shells=self.old_shells)),))
        self.garage = GarageStore(self.store)
        self.garage.ensure(1)
        with self.store.db:
            self.store.db.execute(
                'UPDATE garage_vehicles SET configuration=? WHERE account_id=1 AND inventory_id=1',
                (json.dumps(dict(shell='old_shell_tag')),))
            self.store.db.execute(
                'INSERT OR REPLACE INTO garage_ammo_prefs VALUES (?,?,?,?,?)',
                (1, 1, AMMO_AUTO_RESUPPLY,
                 json.dumps([dict(turret_cd=3, gun_cd=4, shells=[10, 10, -266, 4, 522, 2])]),
                 json.dumps([10, 5, 266, 2])))

    def test_reconcile_strips_obsolete_refunds_and_is_idempotent(self):
        before = self.store.get(1).progress['credits']
        # 522 stays compatible; 10 (10x 100cr) and 266 (4x 4000cr) are obsolete.
        snap = self.garage.reconcile_ammunition(
            1, 1,
            allowed_shells=[778, 1034, 522],
            capacity=20,
            default_shell_tag='new_ap',
            valid_shell_tags=('new_ap', 'new_gold', 'kept_he'),
            refund_prices={10: 100, 266: 4000, 522: 50, 778: 120, 1034: 4800},
            layout_key=(3, 4),
        )
        v = snap['vehicles'][0]
        self.assertEqual(v['shells'], [778, 0, 1034, 0, 522, 2])
        self.assertEqual(v['configuration']['shell'], 'new_ap')
        self.assertEqual(v['ammo_layouts'], [])
        self.assertEqual(v['ammo_free'], [])
        self.assertEqual(self.store.get(1).progress['credits'], before + 10 * 100 + 4 * 4000)
        # Selected vehicle projection updated too
        inv = json.loads(self.store.db.execute('SELECT inventory FROM accounts WHERE id=1').fetchone()[0])
        self.assertEqual(inv['shells'], [778, 0, 1034, 0, 522, 2])

        # Second call must be a no-op with zero extra refund
        after = self.store.get(1).progress['credits']
        self.garage.reconcile_ammunition(
            1, 1,
            allowed_shells=[778, 1034, 522],
            capacity=20,
            default_shell_tag='new_ap',
            valid_shell_tags=('new_ap', 'new_gold', 'kept_he'),
            refund_prices={10: 100, 266: 4000, 522: 50, 778: 120, 1034: 4800},
            layout_key=(3, 4),
        )
        self.assertEqual(self.store.get(1).progress['credits'], after)

    def test_reconcile_trims_capacity_overflow_with_refund(self):
        before = self.store.get(1).progress['credits']
        # All 3 shells remain compatible, but capacity dropped from 16 to 12.
        # Kept: 10 of cd=10, 2 of cd=266; trimmed: 2 of cd=266 + 2 of cd=522.
        snap = self.garage.reconcile_ammunition(
            1, 1,
            allowed_shells=[10, 266, 522],
            capacity=12,
            default_shell_tag='ap',
            valid_shell_tags=('ap',),
            refund_prices={10: 100, 266: 4000, 522: 50},
            layout_key=(3, 4),
        )
        self.assertEqual(snap['vehicles'][0]['shells'], [10, 10, 266, 2, 522, 0])
        self.assertEqual(self.store.get(1).progress['credits'], before + 2 * 4000 + 2 * 50)


@unittest.skipUnless(PILOT_CLIENT.is_dir(), 'pilot client not present')
class ProgressionShellMigrationTests(unittest.TestCase):
    def test_prepare_migrates_stale_and_deleted_shells_with_refund(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        store = AccountStore(Path(temporary.name))
        self.addCleanup(store.close)
        progression = ProgressionService(store, PILOT_CLIENT)
        snap = progression.prepare(1)
        vehicle = snap['vehicles'][0]
        inv_id = vehicle['id']
        valid_cds = set(vehicle['shells'][::2])

        # Find one zero-credit shell and one gold shell in ussr/shells.xml that are NOT on this gun
        shells_xml = ET.fromstring(read_dvpl(
            PILOT_CLIENT / 'Data/XML/item_defs/vehicles/ussr/components/shells.xml.dvpl'))
        free_cd = gold_cd = gold_price = None
        for node in shells_xml:
            ident_txt = (node.findtext('id') or '').strip()
            if not ident_txt.isdigit():
                continue
            cd = (int(ident_txt) << 8) | (0 << 4) | SHELL_KIND
            if cd in valid_cds:
                continue
            cr, go = _price(node)
            if cr == 0 and not go and free_cd is None:
                free_cd = cd
            elif go and not cr and gold_cd is None:
                gold_cd, gold_price = cd, go
            if free_cd is not None and gold_cd is not None:
                break
        self.assertIsNotNone(free_cd)
        self.assertIsNotNone(gold_cd)

        deleted_cd = (65000 << 8) | (0 << 4) | SHELL_KIND  # not in shells.xml
        stale_shells = [free_cd, 10, gold_cd, 5, deleted_cd, 3]
        stale_cfg = dict(vehicle['configuration'], shell='obsolete_shell_tag_xyz')
        with store.db:
            store.db.execute(
                'UPDATE garage_vehicles SET shells=?, configuration=? WHERE account_id=1 AND inventory_id=?',
                (json.dumps(stale_shells), json.dumps(stale_cfg), inv_id))

        before = store.get(1).progress['credits']
        expected_refund = 5 * (gold_price * AMMO_EXCHANGE_RATE)

        # Fresh ProgressionService simulates server restart after balance patch
        restarted = ProgressionService(store, PILOT_CLIENT)
        migrated = restarted.prepare(1)
        migrated_v = next(v for v in migrated['vehicles'] if v['id'] == inv_id)

        self.assertEqual(set(migrated_v['shells'][::2]), valid_cds)
        self.assertEqual(sum(migrated_v['shells'][1::2]), 0)
        self.assertNotEqual(migrated_v['configuration']['shell'], 'obsolete_shell_tag_xyz')
        self.assertEqual(store.get(1).progress['credits'], before + expected_refund)

        # Another restart + prepare must not double-refund
        restarted2 = ProgressionService(store, PILOT_CLIENT)
        restarted2.prepare(1)
        self.assertEqual(store.get(1).progress['credits'], before + expected_refund)

    def test_prepare_migrates_obsolete_equipment_device_for_preset(self):
        from solbreaker.loadouts import load_catalog, native_inventory
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        store = AccountStore(Path(temporary.name))
        self.addCleanup(store.close)
        progression = ProgressionService(store, PILOT_CLIENT)
        # Stock 11.22 Jezevec has the same no-rammer preset as the optional
        # EBR 75. A grant error for an installed vehicle must fail the test.
        key = 'france/F106_Panhard_EBR_75_Mle1954'
        if not (PILOT_CLIENT/'Data/XML/item_defs/vehicles'/(key+'.xml.dvpl')).is_file():
            key = 'usa/A201_Jezevec'
        self.assertEqual(load_catalog(PILOT_CLIENT).vehicle_preset(*key.split('/')),
                         'drumGunVehiclePreset')
        vehicle = progression.grant(1, key)['vehicles'][-1]
        stale_devices = ['rammer'] + [None] * 8
        with store.db:
            store.db.execute(
                'INSERT OR REPLACE INTO garage_loadouts VALUES (?,?,?,?,?,?)',
                (1, vehicle['id'], json.dumps(stale_devices), 1,
                 json.dumps([None, None, None]), json.dumps([None, None, None])))

        restarted = ProgressionService(store, PILOT_CLIENT)
        migrated = restarted.prepare(1)
        updated = next(v for v in migrated['vehicles'] if v['id'] == vehicle['id'])
        self.assertNotEqual(updated['loadout']['devices'][0], 'rammer')
        self.assertIsNotNone(updated['loadout']['devices'][0])
        # native_inventory must serialize cleanly without tuple.index ValueError
        _, states = native_inventory(PILOT_CLIENT, migrated['vehicles'])
        self.assertIn(vehicle['type_cd'], states)
        self.assertEqual(states[vehicle['type_cd']][0][0], 0)


if __name__ == '__main__':
    unittest.main()
