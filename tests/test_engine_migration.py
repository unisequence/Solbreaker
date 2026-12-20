"""11.22 split shared engines and shells without changing vehicle identities."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from solbreaker.garage import GarageStore
from solbreaker.progression import (ProgressionService, _DESCRIPTOR, _engine_changes,
                                     _shell_changes, item_cd)
from solbreaker.storage import AccountStore, PRE_1122_BACKUP
from solbreaker.vehicle_data import VehicleConfiguration

CLIENT = Path(__file__).resolve().parents[1]/'runtime/sense/pilot/client'
T34 = '010000000000cb0003000000000000'
SU85 = '010102000000cb0003000200070000'


class DatabaseUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.private = Path(self.enterContext(TemporaryDirectory()))
        self.backup = self.private/PRE_1122_BACKUP
        self.old = self.enterContext(closing(AccountStore(self.private)))
        garage = GarageStore(self.old)
        self.old.save_inventory(1, dict(descriptor=T34, shells=[8714, 33, 7434, 5]))
        garage.ensure(1)
        self.assertFalse(self.backup.exists())
        # A 0.7.4 garage has no migration table. Keep the WAL open.
        with self.old.db:
            self.old.db.execute('DROP TABLE garage_migrations')
        garage.grant_xp(1, 2026, inventory_id=1)

    def test_backup_captures_wal_before_any_remap_and_is_not_rewritten(self):
        with closing(AccountStore(self.private)) as store:
            service = ProgressionService(store, CLIENT)
            self.assertTrue(self.backup.is_file())
            if os.name == 'posix':
                self.assertEqual(self.backup.stat().st_mode & 0o777, 0o600)
            with closing(sqlite3.connect(self.backup.as_uri()+'?mode=ro&immutable=1', uri=True)) as snapshot:
                self.assertEqual(snapshot.execute('PRAGMA integrity_check').fetchone(), ('ok',))
                row = snapshot.execute('SELECT descriptor,shells,xp FROM garage_vehicles').fetchone()
                self.assertEqual((row[0], json.loads(row[1]), row[2]), (T34, [8714, 33, 7434, 5], 2026))
                self.assertFalse(snapshot.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='garage_migrations'").fetchone())
            saved = self.backup.read_bytes()
            service.garage.grant_xp(1, 100, inventory_id=1)
        with closing(AccountStore(self.private)) as reopened:
            self.assertEqual(GarageStore(reopened).snapshot(1)['vehicles'][0]['xp'], 2126)
        self.assertEqual(self.backup.read_bytes(), saved)
        self.assertEqual(list(self.private.glob('accounts-before-*')), [self.backup])

    def test_failed_backup_leaves_legacy_database_usable_and_retryable(self):
        with closing(AccountStore(self.private)) as store:
            with patch('solbreaker.resource_copy.activate_no_replace', side_effect=OSError('full')):
                with self.assertRaisesRegex(OSError, 'full'):
                    GarageStore(store)
            self.assertFalse(self.backup.exists())
            self.assertFalse(list(self.private.glob('.garage-upgrade-*')))
            self.assertFalse(store.db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='garage_migrations'").fetchone())
            self.assertEqual(GarageStore(store).snapshot(1)['vehicles'][0]['descriptor'], T34)
            self.assertTrue(self.backup.is_file())

    def test_interrupted_schema_upgrade_recognizes_only_its_own_snapshot(self):
        with closing(AccountStore(self.private)) as store:
            store.backup_before_catalog_upgrade()
        original = self.backup.read_bytes()
        with closing(AccountStore(self.private)) as store:
            store.backup_before_catalog_upgrade()
        self.assertEqual(self.backup.read_bytes(), original)
        with closing(sqlite3.connect(self.backup)) as db:
            db.execute("UPDATE accounts SET username='another@test.invalid'")
            db.commit()
        other = self.backup.read_bytes()
        with closing(AccountStore(self.private)) as store:
            with self.assertRaisesRegex(ValueError, 'pre-upgrade'):
                GarageStore(store)
        self.assertEqual(self.backup.read_bytes(), other)


class EngineMigrationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = AccountStore(Path(temp.name))
        self.addCleanup(self.store.close)
        self.store.save_inventory(1, dict(descriptor=T34, shells=[10, 12]))
        self.garage = GarageStore(self.store)
        self.service = ProgressionService(self.store, CLIENT)

    def migrate(self):
        self.garage.migrate_catalog(1, self.service._upgrade_descriptor, _engine_changes()[1],
                                    _shell_changes())

    def populate(self):
        self.garage.ensure(1, researched=[item_cd('engine', 0, 0), item_cd('engine', 1, 0)])
        self.garage.grant_vehicle(1, 257, dict(descriptor=SU85, shells=[266, 42]),
                                  configuration={'engine': 'V-2', 'shell': 'test'})
        self.garage.select_vehicle(1, 2)
        self.garage.grant_xp(1, 2017, inventory_id=2)
        self.garage.set_camouflage(1, 2, 123, slot=2)

    @staticmethod
    def decode(game, descriptor):
        engine = _DESCRIPTOR.unpack(bytes.fromhex(descriptor))[3]
        return None, VehicleConfiguration(engine={342: 'V-2_3', 329: 'V-2_2'}[engine]), None

    def test_selected_projection_shared_research_and_all_other_fields(self):
        self.populate()
        before = self.garage.snapshot(1)
        with patch('solbreaker.progression.descriptor_configuration', self.decode):
            self.migrate()
        after = self.garage.snapshot(1)
        self.assertEqual(after['selected_id'], 2)
        for old, new, tag in zip(before['vehicles'], after['vehicles'], ('V-2_3', 'V-2_2'), strict=True):
            self.assertEqual(new, dict(old, configuration=dict(old['configuration'], engine=tag),
                                       descriptor=new['descriptor']))
            self.assertEqual(old['descriptor'][:8]+old['descriptor'][12:],
                             new['descriptor'][:8]+new['descriptor'][12:])
        self.assertEqual(self.store.get(1).inventory['descriptor'], after['vehicles'][1]['descriptor'])
        self.assertTrue(set(before['researched']) <= set(after['researched']))
        for ident in (342, 343, 329, 330):
            self.assertIn(item_cd('engine', ident, 0), after['researched'])
        self.assertNotIn(item_cd('engine', 342, 1), after['researched'])
        revision = self.store.get(1).progress['revision']
        self.migrate()
        self.assertEqual(self.store.get(1).progress['revision'], revision)
        self.assertEqual(self.garage.snapshot(1), after)

    def test_legacy_inventory_without_garage(self):
        with patch('solbreaker.progression.descriptor_configuration', self.decode):
            self.migrate()
        self.assertEqual(self.store.get(1).inventory,
                         dict(descriptor=T34[:8]+'5601'+T34[12:], shells=[10, 12]))

    def test_invalid_definition_rolls_back_rows_and_marker(self):
        self.populate()
        original = self.garage.snapshot(1)
        with patch('solbreaker.progression.descriptor_configuration',
                   side_effect=[self.decode(None, T34[:8]+'5601'+T34[12:]), ValueError('bad module')]):
            with self.assertRaisesRegex(ValueError, 'bad module'):
                self.migrate()
        self.assertEqual(self.garage.snapshot(1), original)
        self.assertEqual(self.store.get(1).inventory['descriptor'], SU85)
        with patch('solbreaker.progression.descriptor_configuration', self.decode):
            self.migrate()
        self.assertNotEqual(self.garage.snapshot(1), original)

    def test_only_exact_known_pairs_are_rewritten(self):
        self.assertIsNone(self.service._upgrade_descriptor(T34[:8]+'ffff'+T34[12:])[1])
        self.assertIsNone(self.service._upgrade_descriptor(T34[:8]+'5601'+T34[12:])[1])

    def test_shell_variants_follow_gun_including_signed_inactive_layouts(self):
        self.store.save_inventory(1, dict(descriptor=T34, shells=[8714, 50, 7434, 7]))
        self.garage.ensure(1)
        self.garage._save_prefs(1, 1, dict(settings=1, free={8714: 2, 7434: 4}, layouts=[
            dict(turret_cd=3, gun_cd=4, shells=[8714, 60, -7434, 9]),
            dict(turret_cd=3, gun_cd=19204, shells=[8714, 20, -7434, 5])]))
        self.garage.db.commit()
        before = self.store.get(1).progress
        with patch('solbreaker.progression.descriptor_configuration', self.decode):
            self.migrate()
        vehicle = self.garage.snapshot(1)['vehicles'][0]
        self.assertEqual(vehicle['shells'], [586250, 50, 582410, 7])
        self.assertEqual(vehicle['shells'], self.store.get(1).inventory['shells'])
        self.assertEqual(vehicle['ammo_free'], [582410, 4, 586250, 2])
        self.assertEqual([layout['shells'] for layout in vehicle['ammo_layouts']],
                         [[586250, 60, -582410, 9], [585738, 20, -581898, 5]])
        for key in ('gold', 'credits'):
            self.assertEqual(self.store.get(1).progress[key], before[key])
        self.migrate()
        self.assertEqual(self.garage.snapshot(1)['vehicles'][0], vehicle)

    def test_legacy_import_uses_exact_gun_and_never_renumbers_stock_rounds_globally(self):
        changes = _shell_changes()
        self.assertEqual((len(changes), sum(map(len, changes.values()))), (266, 704))
        for gun, pairs in changes.items():
            self.assertFalse(set(pairs) & set(pairs.values()))
            for old, new in pairs.items():
                self.assertEqual(old & 255, new & 255)
                self.assertEqual(old & 255, (gun & 240) | 10)
        descriptor = _DESCRIPTOR.pack(65, 244, 216, 1, 1, 1, 216, 216, 0).hex()
        self.store.save_inventory(1, dict(descriptor=descriptor, shells=[77898, 31, 78154, 0, 78410, 5]))
        self.migrate()
        self.assertEqual(self.store.get(1).inventory['shells'], [154698, 31, 154954, 0, 155210, 5])
        self.assertNotIn(77898, changes.get(item_cd('gun', 1, 4), {}))

    @unittest.skipUnless(CLIENT.is_dir(), 'pilot client not present')
    def test_1122_preserves_selected_variant_and_reads_fresh_he_weight_from_shell(self):
        from solbreaker.tech_tree import load_inventory_vehicle

        self.garage.ensure(1)
        self.garage.db.execute(
            """UPDATE garage_vehicles SET configuration='{"shell":"_76mm_BP-354"}',
               shells='[8714,51,7434,6]' WHERE account_id=1""")
        self.garage.db.commit()
        vehicle = self.service.prepare(1)['vehicles'][0]
        self.assertEqual(vehicle['configuration']['shell'], '_76mm_BP-354_v9')
        self.assertEqual(vehicle['shells'], [586250, 51, 582410, 6])
        su85 = self.service.resolve_type(257)
        initial = load_inventory_vehicle(CLIENT, su85, su85.stock)
        self.assertEqual(initial.inventory['shells'][1::2], [41, 0, 7])

    @unittest.skipUnless(CLIENT.is_dir(), 'pilot client not present')
    def test_every_engine_transition_exists_in_the_current_vehicle_tree(self):
        changes, unlocks = _engine_changes()
        self.assertEqual((len({cd for cd, _ in changes}), len(unlocks)), (148, 237))
        for (cd, old), new in changes.items():
            engines = {m.ident for m in self.service.resolve_type(cd).modules if m.slot == 'engine'}
            self.assertNotIn(old, engines)
            self.assertIn(new, engines)
        self.populate()
        self.migrate()
        self.assertEqual(self.garage.snapshot(1)['vehicles'][1]['configuration']['engine'], 'V-2_2')
