"""Pinned Steam selection, incomplete downloads and background verification."""
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import sys
import time
import unittest
from unittest.mock import Mock, patch

from solbreaker.steam_depot import DOWNLOAD_COMMAND, bundled_downloader, find_depots, verify_depot


class SteamDepotTests(unittest.TestCase):
    def test_published_catalog_is_the_stock_manifest_and_transition_matches_it(self):
        from solbreaker import steam_depot
        from solbreaker.build_info import BUILD_SHA256

        files = json.loads(gzip.decompress(steam_depot.CATALOG.read_bytes()))
        catalog = {name: digest for name, _, digest in files}
        self.assertEqual(len(files), len(catalog))
        self.assertEqual((len(files), sum(size for _, size, _ in files)), (46794, 22172375140))
        self.assertEqual(catalog['wotblitz.exe'], BUILD_SHA256)
        # A local Steam overlay once leaked into the generated catalog and
        # displaced a locale and the stock Russian crew audio.
        self.assertTrue({'version.dll', 'subtitles.json', 'subtitles_font.ttf',
                         'subtitles_overlay.log'}.isdisjoint(catalog))
        self.assertEqual(catalog['locales/en-US.pak'],
                         'bffb4fdfbfd56706f704682acce9ac7c8a86e334000a00e1c9ca7c24b4b4b9f0')
        self.assertEqual(catalog['Data/WwiseSound/ru/voiceover_crew.bnk.dvpl'],
                         '2c084c60843a3fddf8acf5324e3f4e68fad48e7dbf5c0868493fe32680c4679a')
        delta = json.loads(steam_depot.UPGRADE_INDEX.read_bytes())
        self.assertEqual(delta['changed']['wotblitz.exe'], steam_depot.PREVIOUS_SHA256)
        self.assertTrue(catalog.keys().isdisjoint(delta['removed']))
        self.assertTrue(all(catalog[name] != old for name, old in delta['changed'].items()))
        self.assertEqual(len(delta['removed']), 59)
        self.assertEqual(len(delta['reuse']), 22)
        previous = {**catalog, **delta['changed'], **delta['removed']}
        for new, old in delta['reuse'].items():
            self.assertEqual(catalog[new], previous[old])
        self.assertEqual(sum(map(len, delta['relocated'].values())), 5)

    def test_command_requests_the_pinned_manifest(self):
        self.assertEqual(DOWNLOAD_COMMAND, 'download_depot 444200 444202 7030987145872185581')

    @unittest.skipUnless(sys.platform == 'linux', 'Linux executable permissions')
    def test_bundled_downloader_repairs_permissions_from_old_updater(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root/'tools/depotdownloader/DepotDownloader'
            self.assertIsNone(bundled_downloader(root))
            path.parent.mkdir(parents=True)
            path.write_bytes(b'bundled executable')
            path.chmod(0o644)
            self.assertEqual(bundled_downloader(root), str(path))
            self.assertTrue(path.stat().st_mode & 0o100)

    def test_discovery_keeps_the_exact_depot_folder(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            depot = root/'steamapps/content/app_444200/depot_444202'
            depot.mkdir(parents=True)
            with patch('solbreaker.steam_depot.steam_roots', return_value=[root]):
                self.assertEqual(find_depots(), [depot])

    def test_existing_or_replaced_download_directory_is_left_alone(self):
        from solbreaker import managed_depot

        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            resume = root/managed_depot.RESUME
            source = root/managed_depot.DEPOT_FOLDER
            source.mkdir()
            marker = source/'keep.txt'
            marker.write_bytes(b'owner file')
            with self.assertRaisesRegex(ValueError, 'уже существует'):
                managed_depot.download_directory(root, resume)
            self.assertFalse(resume.exists())
            self.assertEqual(marker.read_bytes(), b'owner file')
            source.rename(root/'previous')

            managed_depot.download_directory(root, resume)
            owner = managed_depot.directory_identity(source)
            record = {'source': str(source), 'directory': owner, 'fingerprint': 'a'*64}
            retired = source.with_name('.solbreaker-delete-'+'a'*16)
            source.rename(root/'started-download')
            retired.mkdir()
            (retired/'keep.txt').write_bytes(b'unrelated directory')
            with self.assertRaisesRegex(ValueError, 'была заменена'):
                managed_depot._retire_download(record, source)
            self.assertEqual((retired/'keep.txt').read_bytes(), b'unrelated directory')
            source.mkdir()
            with self.assertRaisesRegex(ValueError, 'была заменена'):
                managed_depot._retire_download(record, source)

            with self.assertRaisesRegex(ValueError, 'отдельно'):
                managed_depot.stage(record, source/'child')

    def test_download_rejects_an_aliased_parent(self):
        from solbreaker import managed_depot

        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            actual = root/'existing'
            actual.mkdir()
            alias = root/'alias'
            if sys.platform == 'win32':
                subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(alias), str(actual)],
                               check=True, stdout=subprocess.DEVNULL)
            else:
                alias.symlink_to(actual, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'без ссылок'):
                managed_depot.download_directory(alias, root/managed_depot.RESUME)
            self.assertFalse((actual/managed_depot.DEPOT_FOLDER).exists())

    def test_verified_download_survives_failed_setup_and_is_removed_after_setup(self):
        from solbreaker import managed_depot
        from solbreaker.resource_copy import resource_tree_facts

        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            downloads = root/'Downloads'
            downloads.mkdir()
            managed_depot.download_directory(downloads, root/managed_depot.RESUME)
            original = downloads/managed_depot.DEPOT_FOLDER
            metadata = original/managed_depot.METADATA
            metadata.mkdir()
            (metadata/'depot.config').write_bytes(b'downloader data')
            binary = original/'wotblitz.exe'
            binary.write_bytes(b'game binary')
            catalog = root/'catalog.gz'
            catalog.write_bytes(gzip.compress(json.dumps([['wotblitz.exe', 11, 'digest']]).encode()))
            receipt = root/managed_depot.RECEIPT
            facts = resource_tree_facts(original, include_change_time=False)
            managed_depot.record_download(dict(game=str(original), tree_fingerprint=facts['fingerprint']), receipt)
            record = managed_depot.read_record(receipt)
            self.assertEqual(record['directory'], managed_depot.directory_identity(original))
            client = root/'Install/client'
            client.mkdir(parents=True)
            managed = managed_depot.location(record, client)
            check_game = lambda path: {'game': str(path)}
            with patch.object(managed_depot, 'CATALOG', catalog), \
                 patch.object(managed_depot, 'inspect_game', side_effect=check_game), \
                 patch.object(managed_depot, 'prepared_server_resources',
                              return_value=(client/'client', str(managed))), \
                 patch.object(managed_depot, 'ensure_lab', return_value=(client, {'game': str(original)})) as lab:
                managed_depot.stage(record, managed)
                self.assertTrue(binary.samefile(managed/'wotblitz.exe'))
                self.assertFalse((managed/managed_depot.METADATA).exists())
                retry = managed_depot.pending_retirement
                self.assertIsNone(retry(receipt, client, {'game': str(original)}))
                self.assertEqual(retry(receipt, client, {'game': str(managed)}), (original, managed))
                with self.assertRaisesRegex(ValueError, 'ещё использует'):
                    managed_depot.cleanup(record, managed, client)
                self.assertTrue(original.is_dir())
                lab.return_value = client, {'game': str(managed)}
                retired = original.with_name(f'.solbreaker-delete-{record["fingerprint"][:16]}')
                retired.mkdir()
                unrelated = retired/'other.txt'
                unrelated.write_bytes(b'leave in place')
                self.assertIsNone(retry(receipt, client, {'game': str(managed)}))
                with self.assertRaises(FileExistsError):
                    managed_depot.cleanup(record, managed, client)
                self.assertEqual(unrelated.read_bytes(), b'leave in place')
                unrelated.unlink()
                retired.rmdir()
                if sys.platform == 'linux':
                    remove = managed_depot.shutil.rmtree

                    def refuse_retired_directory(path, *args, **kwargs):
                        if path == retired:
                            raise PermissionError('locked file')
                        return remove(path, *args, **kwargs)

                    with patch.object(managed_depot.shutil, 'rmtree', side_effect=refuse_retired_directory):
                        with self.assertRaises(PermissionError):
                            managed_depot.cleanup(record, managed, client)
                    self.assertFalse(original.exists())
                    self.assertEqual(managed_depot.directory_identity(retired), record['directory'])
                    self.assertEqual(retry(receipt, client, {'game': str(managed)}), (original, managed))
                    managed_depot.stage(record, managed)
                managed_depot.cleanup(record, managed, client)
                self.assertIsNone(retry(receipt, client, {'game': str(managed)}))
                self.assertFalse(original.exists())
                self.assertFalse(retired.exists())
                self.assertEqual((managed/'wotblitz.exe').read_bytes(), b'game binary')

    @unittest.skipUnless(sys.platform == 'linux', 'Proton resource links')
    def test_manual_steam_download_is_preserved_after_relinking_existing_installation(self):
        from solbreaker import managed_depot
        from solbreaker.build_info import BUILD_SHA256, VERSION
        from solbreaker.connection import ensure_lab
        from solbreaker.resource_copy import resource_tree_facts

        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root/'Steam/steamapps/content/app_444200/depot_444202'
            (source/'Data/Subdir').mkdir(parents=True)
            resources = {'wotblitz.exe': b'game binary', 'Data/Subdir/resource': b'stock'}
            for path, content in resources.items():
                (source/path).write_bytes(content)
            catalog = root/'catalog.gz'
            catalog.write_bytes(gzip.compress(json.dumps([
                [path, len(content), hashlib.sha256(content).hexdigest()]
                for path, content in resources.items()
            ]).encode()))

            def game_facts(path):
                return dict(game=str(path.resolve(strict=True)), version=VERSION, exe_sha256=BUILD_SHA256)

            receipt = root/managed_depot.RECEIPT
            fingerprint = resource_tree_facts(source, include_change_time=False)['fingerprint']
            managed_depot.record_download(dict(game_facts(source), tree_fingerprint=fingerprint), receipt)
            record = managed_depot.read_record(receipt)
            self.assertEqual(record, {'source': str(source), 'fingerprint': fingerprint})
            managed_depot.record_download(dict(game_facts(root), tree_fingerprint=fingerprint), receipt)
            self.assertEqual(managed_depot.read_record(receipt), record)

            lab, state = root/'Install', root/'Server'
            for path in (lab, state):
                (path/'client/Data').mkdir(parents=True)
                (path/'private').mkdir()
            (lab/'client/wotblitz.exe').write_bytes(b'game binary')
            linked = lab/'client/Data/Subdir'
            linked.symlink_to(source/'Data/Subdir', target_is_directory=True)
            override = lab/'client/Data/custom'
            override.write_bytes(b'player files')
            (lab/'manifest.json').write_text(json.dumps(dict(
                game_facts(source), client=str(lab/'client'), client_exe_sha256=BUILD_SHA256,
                client_only=True, resource_policy='links', runtime='linux-proton',
            )))
            (state/'manifest.json').write_text(json.dumps(dict(
                game_facts(source), client=str(state/'client'), training_bot=False,
            )))
            accounts = state/'private/accounts.sqlite3'
            accounts.write_bytes(b'accounts')
            network = state/'network.toml'
            network.write_bytes(b'network')
            staged = managed_depot.location(record, lab)
            self.assertEqual(staged.parent, lab.parent/'.solbreaker-resources')
            with patch.object(managed_depot, 'CATALOG', catalog), \
                 patch.object(managed_depot, 'inspect_game', side_effect=game_facts), \
                 patch('solbreaker.resource_source.inspect_game', side_effect=game_facts):
                managed_depot.stage(record, staged)
                managed_depot.cleanup(record, staged, lab, state)

            self.assertEqual((source/'Data/Subdir/resource').read_bytes(), b'stock')
            self.assertEqual(linked.resolve(), staged/'Data/Subdir')
            self.assertEqual((linked/'resource').read_bytes(), b'stock')
            self.assertEqual(override.read_bytes(), b'player files')
            self.assertEqual(ensure_lab(lab)[1]['game'], str(staged))
            server = ensure_lab(state)[1]
            self.assertEqual(server['resource_client'], str(lab))
            self.assertEqual(server['game'], str(staged))
            self.assertFalse(server['training_bot'])
            self.assertEqual(accounts.read_bytes(), b'accounts')
            self.assertEqual(network.read_bytes(), b'network')

    def test_verification_rejects_same_size_corruption_and_missing_files(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            game = root/'game'
            game.mkdir()
            original = b'expected-content'
            file = game/'resource'
            file.write_bytes(original)
            catalog = root/'files.gz'
            catalog.write_bytes(gzip.compress(json.dumps([
                ['resource', len(original), hashlib.sha256(original).hexdigest()]
            ]).encode()))
            with patch('solbreaker.steam_depot.inspect_game', return_value={'game': str(game)}):
                self.assertEqual(verify_depot(game, catalog=catalog)['files'], 1)
                self.assertEqual(file.read_bytes(), original)
                file.write_bytes(b'x'*len(original))
                with self.assertRaisesRegex(ValueError, 'Хеш'):
                    verify_depot(game, catalog=catalog)
                file.unlink()
                with self.assertRaisesRegex(ValueError, 'Загрузка'):
                    verify_depot(game, catalog=catalog)

    def test_closing_verification_keeps_the_event_loop_responsive(self):
        from PySide6.QtWidgets import QApplication
        from solbreaker.desktop_depot import DepotDialog
        app = QApplication.instance() or QApplication([])
        called = []

        def verify(game, *, progress, cancelled):
            called.append(True)
            while not cancelled():
                time.sleep(.01)
            raise InterruptedError('Проверка остановлена')

        with patch('solbreaker.desktop_depot.find_depots', return_value=[]), \
                patch('solbreaker.desktop_depot.verify_depot', side_effect=verify):
            dialog = DepotDialog(None)
            dialog.show()
            dialog.folder.setText('owned depot')
            dialog.verify()
            deadline = time.monotonic()+3
            while not called and time.monotonic()<deadline:
                app.processEvents()
                time.sleep(.01)
            self.assertTrue(called)
            dialog.reject()
            while dialog.worker.isRunning() and time.monotonic()<deadline:
                app.processEvents()
                time.sleep(.01)
            app.processEvents()
            self.assertFalse(dialog.worker.isRunning())
            self.assertFalse(dialog.isVisible())
            self.assertFalse(dialog.selected_game)

    def test_depot_output_handles_split_lines_and_out_of_order_percentages(self):
        from PySide6.QtWidgets import QApplication
        from solbreaker.desktop_depot import DepotDialog
        app = QApplication.instance() or QApplication([])
        with patch('solbreaker.desktop_depot.find_depots', return_value=[]):
            dialog = DepotDialog(None)
        process = Mock()
        process.readAllStandardOutput.side_effect = [b' 61,', b'25% Data/file\r\n 43.50% Data/other\n']
        dialog.downloader = process
        dialog.read_download()
        self.assertEqual(dialog.download_percent, -1.)
        dialog.read_download()
        self.assertEqual(dialog.download_percent, 61.25)
        self.assertEqual(dialog.progress.value(), 612)
        dialog.downloader = None
        dialog.deleteLater()
        app.processEvents()

    def test_depot_shows_qr_in_utf8_and_windows_console_encoding(self):
        from PySide6.QtWidgets import QApplication
        from solbreaker.desktop_depot import DepotDialog
        app = QApplication.instance() or QApplication([])
        size = 29
        rows = ['  '*size]*4 + ['  '*4+'██'*(size-8)+'  '*4]*(size-8) + ['  '*size]*4
        for encoding in ('utf-8', 'cp437'):
            with self.subTest(encoding=encoding), patch('solbreaker.desktop_depot.find_depots', return_value=[]):
                dialog = DepotDialog(None)
                process = Mock()
                process.readAllStandardOutput.return_value = (
                    b'Use the Steam Mobile App to sign in with this QR code:\r\n'
                    + ('\r\n'.join(rows)+'\r\n').encode(encoding))
                dialog.downloader = process
                dialog.read_download()
                self.assertFalse(dialog.qr.isHidden())
                self.assertFalse(dialog.qr.pixmap().isNull())
                dialog.downloader = None
                dialog.deleteLater()
                app.processEvents()

    def test_resume_remembers_the_depot_folder_and_reuses_it(self):
        from PySide6.QtWidgets import QApplication
        from solbreaker.desktop_depot import DEPOT_FOLDER, DepotDialog
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            depot = root/'downloads'/DEPOT_FOLDER
            depot.parent.mkdir()
            receipt = root/'runtime/depot-download.json'
            tool = root/'DepotDownloader.exe'
            tool.touch()
            with patch('solbreaker.desktop_depot.find_depots', return_value=[]), \
                 patch('solbreaker.desktop_depot.bundled_downloader', return_value=str(tool)), \
                 patch('solbreaker.desktop_depot.QProcess') as child:
                first = DepotDialog(None, resume_file=receipt)
                first.download_to(depot)
                first.download_lock.unlock()
                first.downloader_session.cleanup()
                first.downloader = None
                first.deleteLater()

                reopened = DepotDialog(None, resume_file=receipt)
                with patch('solbreaker.desktop_depot.QFileDialog.getExistingDirectory') as choose:
                    reopened.start_download()
                    choose.assert_not_called()
                args = child.return_value.start.call_args.args[1]
                self.assertEqual(args[args.index('-dir')+1], str(depot))
                self.assertIn('-validate', args)
                self.assertEqual(args[args.index('-max-downloads')+1], '4')
                reopened.download_lock.unlock()
                reopened.downloader_session.cleanup()
                reopened.downloader = None
                metadata = depot/'.DepotDownloader'
                metadata.mkdir()
                (metadata/'depot.config').touch()
                reopened.worker = Mock(result={'game': str(depot), 'files': 1, 'tree_fingerprint': 'a'*64})
                reopened.verified()
                self.assertTrue(receipt.exists())
                reopened.accept()
                self.assertFalse(receipt.exists())
                from solbreaker import managed_depot
                verified = managed_depot.read_record(receipt.with_name(managed_depot.RECEIPT))
                self.assertEqual(verified['directory'], managed_depot.directory_identity(depot))
                reopened.deleteLater()
                app.processEvents()

    def test_download_finished_surfaces_raw_error_or_exit_code(self):
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        from solbreaker.desktop_depot import DepotDialog
        app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            dialog = DepotDialog(None)
            dialog.download_lock = Mock()
            dialog.downloader_session = TemporaryDirectory(dir=root)
            dialog.downloader = Mock()
            dialog.downloader.readAllStandardOutput.return_value = b'Unexpected Steam CDN status 503\n'
            dialog.download_stage = 'blitz'
            dialog.download_finished(1, QProcess.NormalExit)
            self.assertIn('Unexpected Steam CDN status 503', dialog.status.text())

            dialog.download_lock = Mock()
            dialog.downloader_session = TemporaryDirectory(dir=root)
            dialog.downloader = Mock()
            dialog.downloader.readAllStandardOutput.return_value = b''
            dialog.download_error = ''
            dialog.log_panel.clear()
            dialog.download_stage = 'blitz'
            dialog.download_finished(137, QProcess.CrashExit)
            self.assertIn('137', dialog.status.text())
            dialog.deleteLater()
            app.processEvents()
