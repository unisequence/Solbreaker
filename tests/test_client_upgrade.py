"""Rehearse the launcher migration with two tiny, local depot inventories."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from solbreaker import client_upgrade, managed_depot, packs, steam_depot
from solbreaker.build_info import BUILD_SHA256, STEAM_MANIFEST, VERSION
from solbreaker.management import Settings
from solbreaker.platform_io import directory_identity


def digest(content):
    return hashlib.sha256(content).hexdigest()


def progress(*args):
    pass


class DeltaTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root/'Steam'
        self.lab = self.root/'prepared'
        self.receipt = self.root/managed_depot.RECEIPT
        self.game = self.lab/'client'
        self.resources = self.root/'.solbreaker-resources'
        self.old = {'wotblitz.exe': b'old', 'Data/same': b'yes', 'Data/old': b'unchanged',
                    'Data/gone': b'obsolete', 'Data/scene': b'1234abcd', 'Data/skin': b'stock'}
        self.new = {'wotblitz.exe': b'new', 'Data/same': b'yes', 'Data/renamed': b'unchanged',
                    'Data/scene': b'abcd5678', 'Data/skin': b'now', 'Data/added': b'added'}
        for name, body in self.old.items():
            path = self.source/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        self.catalog = self.root/'files.json.gz'
        self.catalog.write_bytes(gzip.compress(json.dumps([
            (name, len(body), digest(body)) for name, body in self.new.items()]).encode()))
        index = self.root/'transition.json'
        index.write_text(json.dumps(dict(
            changed={name: digest(b) for name, b in self.old.items()
                     if name in self.new and b != self.new[name]},
            removed={name: digest(b) for name, b in self.old.items() if name not in self.new},
            reuse={'Data/renamed': 'Data/old'}, relocated={'Data/scene': [['Data/scene', 4, 0, 4]]},
            generated={'Data/generated': digest(b'old scene')})))
        for module in (steam_depot, managed_depot):
            self.enterContext(patch.object(module, 'CATALOG', self.catalog))
        self.enterContext(patch.object(steam_depot, 'UPGRADE_INDEX', index))
        self.enterContext(patch.object(steam_depot, 'inspect_game', side_effect=lambda game:
            dict(game=str(game), version=VERSION, exe_sha256=BUILD_SHA256)))
        self.settings = Settings(client=str(self.lab), game=str(self.source), state='')

    def fetch(self, folder, filelist):
        names = set(filelist.read_text().splitlines())
        self.assertEqual(names, {'wotblitz.exe', 'Data/scene', 'Data/skin', 'Data/added'})
        self.assertFalse((folder/'Data/same').exists())
        self.assertFalse((folder/'Data/renamed').exists())
        self.assertEqual((folder/'Data/scene').read_bytes()[:4], b'abcd')
        self.assertFalse(os.path.samefile(folder/'Data/scene', self.source/'Data/scene'))
        for name in names:
            (folder/name).write_bytes(self.new[name])
        (folder/'.DepotDownloader').mkdir()
        (folder/'.DepotDownloader/depot.config').write_bytes(b'local metadata')

    def upgrade(self, fetch=None, **kw):
        return client_upgrade.upgrade(self.settings, self.receipt, fetch or self.fetch,
                                      progress=progress, **kw)

    def own_depot(self):
        target = self.root/f'Solbreaker-depot-{steam_depot.PREVIOUS_MANIFEST}'
        self.source.rename(target)
        self.source = target
        self.settings.game = str(target)
        self.receipt.write_text(json.dumps(dict(source=str(target), fingerprint='a'*64,
                                                directory=directory_identity(target))))

    def test_manual_game_is_not_adopted(self):
        with self.assertRaises(ValueError):
            self.upgrade()
        self.assertFalse(self.resources.exists())
        self.assertEqual((self.source/'Data/scene').read_bytes(), self.old['Data/scene'])

    def test_partial_local_update_preserves_mod_and_requests_only_missing_stock(self):
        self.own_depot()
        local = self.root/'Steam'
        (local/'Data').mkdir(parents=True)
        (local/'wotblitz.exe').write_bytes(self.new['wotblitz.exe'])
        (local/'Data/scene').write_bytes(b'personal')
        (local/'Data/skin').write_bytes(self.new['Data/skin'])

        def partial(folder, filelist):
            missing = steam_depot.local_delta(local, folder, filelist, progress=progress,
                                              cancelled=lambda: False)
            self.assertEqual(set(missing), {'Data/added', 'Data/scene'})
            self.assertEqual((folder/'Data/scene').read_bytes()[:4], b'abcd')
            self.assertEqual((folder/'Data/skin').read_bytes(), self.new['Data/skin'])
            for name in missing:
                (folder/name).write_bytes(self.new[name])

        result = self.upgrade(partial)
        self.assertEqual((Path(result['game'])/'Data/scene').read_bytes(), self.new['Data/scene'])
        self.assertEqual((local/'Data/scene').read_bytes(), b'personal')
        self.assertFalse((local/'Data/added').exists())

    def test_depot_only_reuses_content_and_does_not_repeat_the_wizard(self):
        self.own_depot()
        result = self.upgrade()
        new = Path(result['game'])
        self.assertTrue(managed_depot.is_managed_source(new))
        self.assertFalse(result['upgraded'])
        self.assertEqual((result['reused'], result['requested']), (2, 4))
        self.assertEqual((new/'Data/renamed').read_bytes(), b'unchanged')
        self.assertFalse((new/'Data/gone').exists())
        self.assertFalse((new/'.DepotDownloader').exists())
        self.assertTrue(os.path.samefile(self.source/'Data/same', new/'Data/same'))
        self.assertIsNone(managed_depot.previous_installation(self.lab, new, self.receipt))
        self.assertEqual(list(self.resources.iterdir()), [new])

    def test_wrong_output_and_cancellation_leave_no_staging(self):
        self.own_depot()
        def incorrect(folder, filelist):
            self.fetch(folder, filelist)
            (folder/'wotblitz.exe').write_bytes(b'bad')
        with self.assertRaises(ValueError):
            self.upgrade(incorrect)
        with self.assertRaises(InterruptedError):
            self.upgrade(cancelled=lambda: True)
        self.assertEqual(list(self.resources.iterdir()), [])
        self.assertEqual((self.source/'wotblitz.exe').read_bytes(), b'old')

    def test_downloader_must_return_only_requested_independent_files(self):
        self.own_depot()
        def linked(folder, filelist):
            self.fetch(folder, filelist)
            (folder/'Data/scene').unlink()
            os.link(self.source/'Data/scene', folder/'Data/scene')
        def extra(folder, filelist):
            self.fetch(folder, filelist)
            (folder/'extra').write_bytes(b'x')
        for fetch in (linked, extra):
            with self.assertRaises(ValueError):
                self.upgrade(fetch)
        self.assertEqual(list(self.resources.iterdir()), [])

    def test_downloader_contract(self):
        args = steam_depot.delta_command('DepotDownloader', self.root, self.root/'delta.txt')
        self.assertIn('-validate', args)
        self.assertIn('-qr', args)
        self.assertEqual(args[args.index('-filelist') + 1], str(self.root/'delta.txt'))
        self.assertEqual(args[args.index('-manifest') + 1], str(STEAM_MANIFEST))

    def prepared(self):
        shutil.copytree(self.source, self.game)
        manifest = dict(client=str(self.game), game=str(self.source), client_only=True,
                        resource_policy='copy', version=steam_depot.PREVIOUS_VERSION,
                        exe_sha256=steam_depot.PREVIOUS_SHA256,
                        client_exe_sha256=steam_depot.PREVIOUS_SHA256)
        (self.lab/'manifest.json').write_text(json.dumps(manifest))
        (self.lab/'private').mkdir()
        (self.lab/'documents').mkdir()
        (self.lab/'documents/preferences').write_bytes(b'options')
        (self.lab/'private/profile').write_bytes(b'player')
        (self.lab/'regions.yaml').write_bytes(b'previous regions')
        (self.game/'notes.txt').write_bytes(b'player file')
        (self.game/'Data/generated').write_bytes(b'old scene')
        (self.game/'Data/custom').write_bytes(b'personal')
        (self.game/'d3d11.dll').write_bytes(b'old dll')
        archive = packs.build_pack(self.root/'qa.sbpack', pack_id='qa', name='Test',
                                   files={'Data/skin': b'modded', 'Data/extra': b'pack'})
        packs.install_pack(self.lab, archive)
        self.enterContext(patch('solbreaker.client_setup.prepare_replacement',
                                side_effect=self.prepare_replacement))
        self.enterContext(patch('solbreaker.resource_source.prepared_server_resources'))
        self.enterContext(patch('solbreaker.client_upgrade._restore_imports', return_value=0))
        self.enterContext(patch('solbreaker.client_upgrade.require_executable_idle'))

    def prepare_replacement(self, lab, manifest, game, folder, settings):
        incoming = folder/'incoming'
        shutil.copytree(game, incoming/'client')
        (incoming/'private').mkdir()
        (incoming/'regions.yaml').write_bytes(b'new regions')
        (incoming/'client/d3d11.dll').write_bytes(b'new dll')
        (incoming/'client/Data/generated').write_bytes(b'new scene')
        (incoming/'manifest.json').write_text(json.dumps(dict(manifest,
            client=str(incoming/'client'), game=str(game), version=VERSION,
            exe_sha256=BUILD_SHA256, client_exe_sha256=BUILD_SHA256)))
        return incoming

    def test_existing_copy_replays_mod_and_keeps_profile_and_custom_files(self):
        self.prepared()
        original = {p: p.read_bytes() for p in self.source.rglob('*') if p.is_file()}
        result = self.upgrade()
        self.assertTrue(result['upgraded'])
        self.assertEqual(result['packs'], 1)
        self.assertEqual(result['preserved'], 0)
        self.assertEqual((self.game/'d3d11.dll').read_bytes(), b'new dll')
        self.assertEqual((self.game/'Data/generated').read_bytes(), b'new scene')
        self.assertEqual((self.game/'Data/custom').read_bytes(), b'personal')
        self.assertEqual((self.game/'notes.txt').read_bytes(), b'player file')
        self.assertFalse((self.game/'Data/gone').exists())
        self.assertEqual((self.lab/'private/profile').read_bytes(), b'player')
        self.assertEqual((self.lab/'documents/preferences').read_bytes(), b'options')
        self.assertEqual(packs.list_packs(self.lab)[0]['id'], 'qa')
        self.assertEqual((self.game/'Data/skin').read_bytes(), b'modded')
        self.assertEqual((self.game/'Data/extra').read_bytes(), b'pack')
        packs.uninstall_pack(self.lab, 'qa')
        self.assertEqual((self.game/'Data/skin').read_bytes(), b'now')
        self.assertFalse((self.game/'Data/extra').exists())
        self.assertEqual(original, {p: p.read_bytes() for p in self.source.rglob('*') if p.is_file()})
        self.assertIsNone(managed_depot.previous_installation(self.lab))

    def test_upgrade_rejects_reparse_directories_before_copying_their_contents(self):
        self.prepared()
        link = self.game/'Data/custom-link'
        link.mkdir()
        (link/'prefs').write_bytes(b'local')
        original = Path.lstat

        def reparse(path):
            info = original(path)
            if path == link:
                return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400)
            return info

        with patch.object(Path, 'lstat', reparse):
            with self.assertRaisesRegex(ValueError, 'Data/custom-link'):
                self.upgrade()
        self.assertEqual((link/'prefs').read_bytes(), b'local')
        self.assertEqual((self.game/'wotblitz.exe').read_bytes(), b'old')
        self.assertFalse((self.lab/'private/upgrade-11.22').exists())

    def make_link(self, path, target):
        try:
            path.symlink_to(target, target_is_directory=target.is_dir())
        except OSError as exc:
            self.skipTest(str(exc))
        if not os.path.lexists(path):
            self.skipTest('Host reported symlink creation without creating a directory entry')
        self.assertTrue(path.is_symlink())

    def test_upgrade_refuses_to_drop_personal_links_in_a_copy_or_linked_client(self):
        self.prepared()
        notes = self.root/'custom'
        notes.mkdir()
        (notes/'prefs').write_bytes(b'local')
        link = self.game/'Data/custom-link'
        self.make_link(link, notes)
        for policy in ('copy', 'links'):
            manifest = self.lab/'manifest.json'
            manifest.write_text(json.dumps(dict(json.loads(manifest.read_text()), resource_policy=policy)))
            with self.assertRaisesRegex(ValueError, 'Data/custom-link'):
                self.upgrade()
            self.assertTrue(link.is_symlink())
            self.assertEqual((link/'prefs').read_bytes(), b'local')
            self.assertEqual((self.game/'wotblitz.exe').read_bytes(), b'old')
            self.assertFalse((self.lab/'private/upgrade-11.22').exists())

    def test_linux_game_links_are_replaced_without_following_them(self):
        self.prepared()
        manifest = self.lab/'manifest.json'
        manifest.write_text(json.dumps(dict(json.loads(manifest.read_text()), resource_policy='links')))
        link = self.game/'Data/same'
        link.unlink()
        self.make_link(link, self.source/'Data/same')
        self.assertTrue(self.upgrade()['upgraded'])
        self.assertEqual(link.read_bytes(), b'yes')
        self.assertEqual((self.source/'Data/same').read_bytes(), b'yes')

    def test_client_without_depot_preserves_unknown_overrides_separately(self):
        self.prepared()
        self.source.rename(self.root/'unavailable')
        self.source = self.game
        (self.game/'Data/gone').write_bytes(b'customized')
        (self.game/'Data/generated').write_bytes(b'custom map')
        result = self.upgrade()
        self.assertEqual(result['preserved'], 2)
        saved = self.lab/'private/overrides-11.21/Data'
        self.assertEqual((saved/'gone').read_bytes(), b'customized')
        self.assertEqual((saved/'generated').read_bytes(), b'custom map')
        self.assertFalse((self.game/'Data/gone').exists())

    def test_after_swap_failure_restores_all_live_files_and_mods(self):
        self.prepared()
        def contents():
            return {p.relative_to(self.lab): p.read_bytes() for p in self.lab.rglob('*')
                    if p.is_file() and not p.name.endswith('.lock')}
        before = contents()
        check = client_upgrade.ensure_lab
        def fail_on_published_lab(lab):
            if lab == self.lab and (self.game/'d3d11.dll').read_bytes() == b'new dll':
                raise OSError('final check')
            return check(lab)
        with patch.object(client_upgrade, 'ensure_lab', side_effect=fail_on_published_lab):
            with self.assertRaisesRegex(OSError, 'final check'):
                self.upgrade()
        self.assertEqual(contents(), before)
        self.assertEqual(list(self.resources.iterdir()), [])
        self.assertEqual(packs.list_packs(self.lab)[0]['id'], 'qa')
        self.assertTrue(self.upgrade()['upgraded'])

    def test_damaged_mod_blocks_upgrade_before_transfer(self):
        self.prepared()
        (self.lab/'private/packs/archives/qa.sbpack').write_bytes(b'not the installed archive')
        with self.assertRaises(ValueError):
            self.upgrade(lambda *_: self.fail('unexpected transfer'))
        self.assertEqual((self.game/'Data/skin').read_bytes(), b'modded')
        self.assertFalse(self.resources.exists())

    def server(self):
        state = self.root/'state'
        (state/'client/Data').mkdir(parents=True)
        (state/'private').mkdir()
        (state/'private/accounts.sqlite3').write_bytes(b'local profile')
        (state/'manifest.json').write_text(json.dumps(dict(client=str(state/'client'),
            version=steam_depot.PREVIOUS_VERSION, exe_sha256=steam_depot.PREVIOUS_SHA256,
            game=str(self.source))))
        profile = dict(server_id='local-id', game_version=steam_depot.PREVIOUS_VERSION)
        (state/'connection.json').write_text(json.dumps(profile))
        self.settings.state = str(state)
        self.settings.play_mode = 'local'
        self.enterContext(patch.object(client_upgrade, 'profile_from_installation',
                                      side_effect=lambda *args: dict(profile)))
        return state

    def test_depot_only_rebinds_its_server_and_restores_it_on_failure(self):
        self.own_depot()
        state = self.server()
        before = [(state/p).read_bytes() for p in ('manifest.json', 'connection.json')]
        with patch.object(client_upgrade, 'ensure_lab', side_effect=OSError('interrupted')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                self.upgrade()
        self.assertEqual([(state/p).read_bytes() for p in ('manifest.json', 'connection.json')], before)
        self.assertFalse((state/'private/upgrade-11.22').exists())
        self.assertEqual(list(self.resources.iterdir()), [])
        result = self.upgrade()
        self.assertFalse(result['upgraded'])
        self.assertFalse(self.lab.exists())
        server = json.loads((state/'manifest.json').read_text())
        self.assertEqual(server['game'], result['game'])
        self.assertEqual(server['version'], VERSION)
        self.assertNotIn('resource_client', server)
        profile = json.loads((state/'connection.json').read_text())
        self.assertEqual((profile['server_id'], profile['game_version']), ('local-id', VERSION))
        self.assertEqual((state/'private/accounts.sqlite3').read_bytes(), b'local profile')

    def test_retry_after_interrupted_rollback_keeps_the_live_source_until_recovered(self):
        self.prepared()
        state = self.server()
        check = client_upgrade.ensure_lab
        def verify(path):
            if path == self.lab:
                raise OSError('final check')
            return check(path)
        with patch.object(client_upgrade, 'ensure_lab', side_effect=verify), \
                patch.object(client_upgrade, '_rollback', side_effect=OSError('busy')):
            with self.assertRaisesRegex(OSError, 'busy'):
                self.upgrade()
        work = self.lab/'private/upgrade-11.22'
        self.assertTrue((work/'previous/client').is_dir())
        self.assertEqual(json.loads((work/'transaction.json').read_text())['phase'], 'swap')
        new = Path(json.loads((self.lab/'manifest.json').read_text())['game'])
        self.assertTrue((new/'Data/added').exists())
        with self.assertRaises(InterruptedError):
            self.upgrade(cancelled=lambda: True)
        self.assertFalse(new.exists())
        self.assertFalse(work.exists())
        self.assertEqual((self.game/'d3d11.dll').read_bytes(), b'old dll')
        self.assertEqual(json.loads((state/'manifest.json').read_text())['version'],
                         steam_depot.PREVIOUS_VERSION)
        self.assertTrue(self.upgrade()['upgraded'])
        self.assertEqual(json.loads((state/'manifest.json').read_text())['resource_client'], str(self.lab))

    def test_unrelated_server_not_retargeted_by_depot_upgrade(self):
        self.own_depot()
        self.assert_unrelated_server_preserved()

    def test_existing_client_cannot_retarget_an_unrelated_local_server(self):
        self.prepared()
        self.assert_unrelated_server_preserved()

    def assert_unrelated_server_preserved(self):
        prepared = self.lab.exists()
        state = self.server()
        manifest = state/'manifest.json'
        manifest.write_text(json.dumps(dict(json.loads(manifest.read_text()), game=str(self.root/'manual'))))
        before = manifest.read_bytes()
        with self.assertRaises(ValueError):
            self.upgrade(lambda *_: self.fail('unexpected transfer'))
        self.settings.play_mode = 'remote'
        self.assertEqual(self.upgrade()['upgraded'], prepared)
        self.assertEqual(manifest.read_bytes(), before)
