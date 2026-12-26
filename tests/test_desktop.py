"""First-run guidance and explicit local/remote GUI choices."""
import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Install the GUI extra to exercise Qt')
class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        if os.name == 'nt':
            os.environ.setdefault('QT_QPA_FONTDIR', str(Path(os.environ['WINDIR'])/'Fonts'))
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from solbreaker.management import Settings
        from solbreaker.desktop import Window
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root/'preferences.json'
        Settings(state=str(self.root/'state'), client=str(self.root/'client'),
                 connection=str(self.root/'state/connection.json'), gui_theme='light').save(self.config)
        self.window = Window(self.config)
        self.window.show()
        self.app.processEvents()
        def cleanup_window():
            self.window.close()
            self.window.deleteLater()
            self.app.processEvents()
        self.addCleanup(cleanup_window)

    def test_previous_client_offers_upgrade_before_play_or_setup(self):
        import json
        from unittest.mock import patch
        from solbreaker import steam_depot
        from solbreaker.desktop_i18n import tr

        lab = Path(self.window.manager.settings.client)
        (lab/'client').mkdir(parents=True)
        (lab/'client/wotblitz.exe').touch()
        (lab/'manifest.json').write_text(json.dumps(dict(
            client_only=True, resource_policy='copy', client=str(lab/'client'),
            game=str(self.root/'former-game'), version=steam_depot.PREVIOUS_VERSION,
            exe_sha256=steam_depot.PREVIOUS_SHA256)))
        self.window.refresh_status()
        self.assertFalse(self.window.launch_requirements()[1])
        self.assertEqual(self.window.play_button.text(), tr('Обновить до 11.22'))
        with (patch.object(self.window, 'upgrade_client') as upgrade,
              patch.object(self.window, 'enter_onboarding') as onboarding):
            self.window.maybe_start_first_run_wizard()
            self.window.play_button.click()
            upgrade.assert_called_once()
            onboarding.assert_not_called()

    def test_upgrade_worker_propagates_cancel_and_retryable_errors(self):
        from unittest.mock import patch
        from solbreaker.desktop_depot import UpgradeWorker

        for error in (InterruptedError(), ValueError('bad catalog')):
            worker = UpgradeWorker(self.window, self.window.manager.settings, self.root/'receipt')
            with patch('solbreaker.client_upgrade.upgrade', side_effect=error):
                worker.run()
            self.assertIsNone(worker.result)
            self.assertEqual(worker.cancelled, isinstance(error, InterruptedError))
            self.assertEqual(worker.error, str(error))

    def test_local_upgrade_only_contacts_steam_after_opt_in_and_only_for_missing_files(self):
        from unittest.mock import patch
        from solbreaker.desktop_depot import UpgradeWorker

        filelist = self.root/'delta.txt'
        for missing, accept in (([], False), (['Data/voice'], False), (['Data/voice'], True)):
            filelist.write_text('Data/stock\nData/voice\n')
            worker = UpgradeWorker(self.window, self.window.manager.settings,
                                   self.root/'receipt', self.root/'local')
            prompts = []
            def choose(count, name):
                prompts.append((count, name))
                if accept:
                    worker.allow_steam.set()
            worker.local_incomplete.connect(choose)
            with (patch('solbreaker.steam_depot.local_delta', return_value=missing),
                  patch.object(worker, 'fetch_steam') as download,
                  patch.object(worker, 'isInterruptionRequested', return_value=not accept)):
                if missing and not accept:
                    with self.assertRaises(InterruptedError):
                        worker.fetch(self.root, filelist)
                else:
                    worker.fetch(self.root, filelist)
                self.assertEqual(prompts, [(1, 'Data/voice')] if missing else [])
                if accept:
                    download.assert_called_once_with(self.root, filelist)
                    self.assertEqual(filelist.read_text().splitlines(), missing)
                else:
                    download.assert_not_called()

    def test_benchmark_settings_reach_the_managed_command(self):
        from dataclasses import replace
        from unittest.mock import patch
        from solbreaker.desktop import BenchmarkDialog, QFileDialog
        from solbreaker.management import command

        game = self.root / 'game files'
        game.mkdir()
        (game / 'wotblitz.exe').touch()
        self.window.manager.settings = replace(self.window.manager.settings, game=str(game))
        self.window.sync_fields()
        self.window.refresh_status()
        self.assertTrue(self.window.benchmark_button.isEnabled())

        dialog = BenchmarkDialog(self.window)
        dialog.scenarios.setCurrentIndex(dialog.scenarios.findData('players'))
        dialog.tanks.setCurrentIndex(dialog.tanks.findData('30'))
        dialog.seconds.setValue(20)
        dialog.arenas.setValue(3)
        dialog.maps.setText('rudniki, canal')
        dialog.accept()
        self.window.benchmark_dialog = dialog
        target = self.root / 'my report'
        with (patch.object(dialog, 'exec', return_value=dialog.result()),
              patch.object(QFileDialog, 'getSaveFileName', return_value=(str(target), 'JSON')),
              patch.object(self.window.manager, 'run') as run):
            self.window.benchmark_button.click()
        self.assertEqual(self.window.stack.currentIndex(), 3)
        action, = run.call_args.args
        argv = command(action, self.window.manager.settings, **run.call_args.kwargs)
        for name, value in (('output', str(target.with_suffix('.json'))), ('game', str(game)),
                            ('scenarios', 'players'), ('arenas', '3'), ('tanks', '30'),
                            ('seconds', '20'), ('maps', 'rudniki,canal')):
            self.assertEqual(argv[argv.index(f'--{name}')+1], value)

    def test_benchmark_report_opens_once_after_completion(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from solbreaker.desktop import QDesktopServices

        report = self.root / 'benchmark report.html'
        self.window.manager.benchmark_report = report
        self.window.select(3)
        with patch.object(QDesktopServices, 'openUrl', return_value=True) as opened:
            job = SimpleNamespace(action='benchmark', returncode=None, running=True, stopping=False,
                                  progress={'remaining_seconds': 3723, 'rss_bytes': 3 << 30, 'cpu_percent': 142},
                                  resource_error='', failure_notice='')
            self.window.manager.job = job
            self.window.poll()
            opened.assert_not_called()
            self.assertTrue(self.window.benchmark_stop_button.isVisible())
            self.assertIn('01:02:03', self.window.benchmark_metrics.text())
            self.assertIn('3.00', self.window.benchmark_metrics.text())
            self.assertIn('142%', self.window.benchmark_metrics.text())

            report.write_text('<title>Benchmark</title>')
            job.running = False
            job.returncode = 1  # A failed case can also produce a diagnostic HTML report.
            self.window.poll()
            self.window.poll()
            opened.assert_called_once()
            self.assertEqual(Path(opened.call_args.args[0].toLocalFile()), report)

            self.window.benchmark_report_button.click()
            self.assertEqual(opened.call_count, 2)
            self.window.manager.benchmark_report = self.root / 'missing.html'
            self.window.manager.job = job
            self.window.poll()
            self.assertEqual(opened.call_count, 2)
            self.window.manager.benchmark_report = report
            self.window.manager.job = job
            job.returncode = 130
            self.window.poll()
            self.assertEqual(opened.call_count, 2)
            self.assertFalse(self.window.benchmark_stop_button.isVisible())
            self.assertTrue(self.window.benchmark_report_button.isVisible())

    def test_first_run_has_one_setup_action_and_explains_missing_client(self):
        self.assertEqual(self.window.play_button.text(), 'Настроить игру')
        self.assertTrue(self.window.play_button.isEnabled())
        self.assertIn('Нужно установить', self.window.checks[1][1].text())
        self.window.primary_action()
        self.app.processEvents()
        wizard = self.window.wizard
        self.assertIsNotNone(wizard)
        self.assertEqual(wizard.pages.currentIndex(), 0)
        wizard.advance()
        self.assertEqual(wizard.pages.currentIndex(), 0)
        self.assertTrue(wizard.error_label.isVisible())
        self.assertFalse(wizard.back.isEnabled())
        wizard.previous()
        self.assertEqual(wizard.pages.currentIndex(), 0)
        wizard.reject()

    def test_exact_build_compatibility_caption_in_both_languages(self):
        from PySide6.QtWidgets import QLabel
        from solbreaker.build_info import COMPATIBILITY
        self.assertEqual(COMPATIBILITY, 'Compatible with build 11.22.0.1379_7407169')
        for language in (0, 1):
            self.window.language_picker.setCurrentIndex(language)
            self.app.processEvents()
            captions = [item for item in self.window.findChildren(QLabel)
                        if item.text() == '11.22.0.1379' or item.text() == COMPATIBILITY]
            self.assertGreaterEqual(len(captions), 1)
    def test_preparation_stage_updates_activity(self):
        import json
        self.window.start_wizard()
        wizard = self.window.wizard
        wizard.update_job([json.dumps(dict(event='setup_progress', message='Копируем ресурсы…'))])
        self.assertEqual(wizard.activity.text(), 'Копируем ресурсы…')
        self.assertIn('Копируем ресурсы…', wizard.details.toPlainText())
        wizard.update_job([json.dumps(dict(event='setup_progress', message='Копируем',
                                          completed=10 << 30, total=20 << 30))])
        self.assertEqual(wizard.progress.value(), 500)
        wizard.update_job([json.dumps(dict(event='setup_progress', message='Настраиваем клиент'))])
        self.assertEqual(wizard.progress.maximum(), 0)
        wizard.reject()

    def test_setup_surfaces_the_vehicle_catalog_path_in_the_selected_language(self):
        import sys
        from solbreaker.management import Job

        self.window.language_picker.setCurrentIndex(1)
        self.window.start_wizard()
        wizard = self.window.wizard
        missing = 'Data/XML/item_defs/vehicles/other/Oth99_Relic.xml.dvpl'
        worker = ('from pathlib import Path; from solbreaker.resource_source import VehicleCatalogError; '
                  'from solbreaker.setup_progress import report_catalog_error; '
                  f'report_catalog_error(VehicleCatalogError(Path({missing!r}))); raise SystemExit(1)')
        job = Job('prepare-client', [sys.executable, '-c', worker], self.window.manager.output)
        job.thread.join(5)
        self.assertEqual(job.returncode, 1)
        self.window.manager.job = wizard.job = job
        wizard.update_job(self.window.manager.drain())

        expected = 'The selected game build is missing this vehicle catalog file: ' + missing
        self.assertEqual(wizard.error_label.text(), expected)
        self.assertTrue(wizard.next.isEnabled())
        wizard.reject()

    def test_remote_choice_shows_address_or_file_and_persists_explicit_mode(self):
        self.window.remote.setChecked(True)
        self.window.start_wizard()
        self.app.processEvents()
        wizard = self.window.wizard
        self.assertFalse(wizard.local)
        wizard.by_url.setChecked(True)
        wizard.url.setText('https://example.test')
        settings = wizard.settings()
        self.assertEqual(settings.play_mode, 'remote')
        self.assertFalse(settings.local_connection)
        self.assertEqual(settings.server_url, 'https://example.test')
        wizard.reject()

    def install_client_fixture(self):
        import json
        from dataclasses import replace

        game = self.root/'game'
        game.mkdir()
        (game/'wotblitz.exe').touch()
        client = self.root/'client'
        (client/'client').mkdir(parents=True)
        (client/'client/wotblitz.exe').touch()
        (client/'manifest.json').write_text(json.dumps({'game': str(game), 'server_id': 'remote'}))
        self.window.manager.update_settings(replace(self.window.manager.settings, game=str(game)))
        self.window.sync_fields()

    def test_switching_between_saved_servers_plays_without_opening_setup(self):
        from dataclasses import replace
        from unittest.mock import patch
        from solbreaker.management import Settings

        self.install_client_fixture()
        settings = self.window.manager.settings
        remote = self.root/'friend.json'
        remote.write_text('{"server_id":"remote"}')
        settings.local_profile_path.parent.mkdir()
        settings.local_profile_path.with_name('manifest.json').write_text('{"game":"example"}')
        settings.local_profile_path.write_text('{"server_id":"local"}')
        self.window.manager.update_settings(replace(settings, play_mode='remote', connection=str(remote)))
        self.window.remote.setChecked(True)

        with (patch.object(self.window.manager, 'run') as run,
              patch('solbreaker.wot_pc.required.assets_ready', return_value=True)):
            for mode, radio in (('local', self.window.own), ('remote', self.window.remote)):
                radio.setChecked(True)
                self.assertEqual(self.window.play_button.text(), 'Играть')
                self.window.play_button.click()
                self.assertIsNone(self.window.wizard)
                run.assert_called_once_with('play')
                run.reset_mock()
                saved = Settings.load(self.config)
                self.assertEqual(saved.play_mode, mode)
                self.assertEqual(saved.connection, str(remote))

    def test_local_bot_mode_uses_the_hangar_recipe_and_obeys_the_server_lock(self):
        from contextlib import closing
        from dataclasses import replace
        from unittest.mock import patch
        from solbreaker.battle_setup import BattleSetup
        from solbreaker.desktop import BotBattleDialog
        from solbreaker.desktop_i18n import bot_difficulty_names, bot_mode_names
        from solbreaker.storage import AccountStore, account_access
        from solbreaker.training_config import TrainingConfig

        lab = self.root / 'state'
        private = lab / 'private'
        private.mkdir(parents=True)
        (lab / 'manifest.json').write_text('{"game":"example"}')
        (lab / 'connection.json').write_text('{"server_id":"local"}')
        existing = TrainingConfig(mode='bots', battle_mode='gravity', allies=6, enemies=7,
                                  difficulty='hard', minutes=3, map='mines')
        setup = BattleSetup(custom=True)
        with closing(AccountStore(private)) as store:
            user = store.complete_registration('pilot@example.com', 'Pilot', bytes(16), bytes(32))
            store.save_training_config(user.id, existing, setup=setup)
        self.window.own.setChecked(True)
        self.window.refresh_status()
        button = self.window.bot_mode_button
        self.assertFalse(button.isHidden())
        self.assertTrue(button.isEnabled())
        self.assertEqual(bot_mode_names()['gravitizing'], 'Гравитайзинг')
        def choose(dialog):
            self.assertEqual(dialog.mode.currentText(), 'Гравитация')
            self.assertEqual(dialog.difficulty.currentText(), 'Сложная')
            dialog.mode.setCurrentText('Гравитайзинг')
            dialog.difficulty.setCurrentText('Уникум')
            return BotBattleDialog.DialogCode.Accepted

        with patch('solbreaker.desktop.QInputDialog.getItem', return_value=('Pilot', True)), \
                patch.object(BotBattleDialog, 'exec', choose):
            button.click()
        with closing(AccountStore(private)) as store:
            self.assertEqual(store.training_config(user.id), replace(existing, battle_mode='gravitizing',
                                                                     difficulty='unicum'))
            self.assertEqual(store.battle_setup(user.id), setup)
            self.assertIsNone(store.training_config(1))
        with account_access(private):
            self.window.refresh_status()
            self.assertFalse(button.isEnabled())
        self.window.language_picker.setCurrentIndex(1)
        self.app.processEvents()
        self.assertEqual(bot_mode_names()['gravitizing'], 'Gravitizing')
        self.assertEqual(bot_difficulty_names()['unicum'], 'Unicum')
        self.assertEqual(self.window.bot_mode_button.text(), 'Bot battle…')
        self.window.remote.setChecked(True)
        self.window.refresh_status()
        self.assertTrue(self.window.bot_mode_button.isHidden())

    def test_home_server_picker_switches_mode_and_opens_the_matching_setup(self):
        from solbreaker.management import Settings

        local = self.window.server_choice.findData('local')
        remote = self.window.server_choice.findData('remote')
        self.assertGreaterEqual(local, 0)
        self.assertGreaterEqual(remote, 0)
        self.assertIn('Solbreaker', self.window.server_choice.itemText(local))
        self.window.server_choice.setCurrentIndex(remote)
        self.app.processEvents()
        self.assertTrue(self.window.remote.isChecked())
        self.assertEqual(Settings.load(self.config).play_mode, 'remote')
        self.window.server_setup_button.click()
        self.app.processEvents()
        self.assertFalse(self.window.wizard.local)
        self.window.wizard.reject()

    def test_replay_actions_use_the_prepared_client_and_native_folder_opener(self):
        from unittest.mock import patch

        self.install_client_fixture()
        replays = self.root/'client/documents/DAVAProject/replays'
        replay = self.root/'Чужой бой.wotbreplay'
        replay.touch()
        self.window.refresh_status()
        with (patch('solbreaker.desktop.QFileDialog.getOpenFileName', return_value=(str(replay), '')),
              patch.object(self.window.manager, 'run') as run,
              patch('solbreaker.wot_pc.required.assets_ready', return_value=True),
              patch('solbreaker.desktop.QDesktopServices.openUrl', return_value=True) as open_url):
            self.window.open_replay_button.click()
            self.window.replay_folder_button.click()
        run.assert_called_once_with('play', replay=str(replay))
        self.assertTrue(replays.is_dir())
        self.assertEqual(Path(open_url.call_args.args[0].toLocalFile()), replays)

    def test_play_runs_without_wot_pc_and_optional_dialog_installs_on_demand(self):
        from unittest.mock import patch
        from solbreaker.desktop_wot_pc import RequiredAssetsDialog

        self.install_client_fixture()
        with (patch.object(self.window.manager, 'run') as run,
              patch.object(RequiredAssetsDialog, 'exec', return_value=RequiredAssetsDialog.Accepted) as dialog):
            self.window.play()
            dialog.assert_not_called()
            run.assert_called_once_with('play')
            self.assertTrue(self.window.install_wot_pc_assets())
            dialog.assert_called_once()

    def test_wot_download_keeps_qr_whitespace_through_the_worker_pipe(self):
        import sys
        from solbreaker.desktop_wot_pc import AssetInstall, RequiredAssetsDialog

        size = 29
        border = 4
        rows = (['  '*size]*border
                + ['  '*border+'██'*(size-2*border)+'  '*border]*(size-2*border)
                + ['  '*size]*border)
        header = 'Use the Steam Mobile App to sign in with this QR code:'
        for encoding in ('utf-8', 'cp437'):
            with self.subTest(encoding=encoding):
                dialog = RequiredAssetsDialog(self.window, self.root/'client')
                self.addCleanup(dialog.deleteLater)
                worker = AssetInstall(dialog.lab, None, dialog)
                frames = []

                def handle_line(line):
                    dialog.show_steam_line(line)
                    if not dialog.qr.isHidden():
                        frames.append(dialog.qr.pixmap().toImage())

                worker.steam_line.connect(handle_line)
                output = '\r\n'.join([header, *rows, 'Downloading depot 1407580', ' 12,34% package', ''])
                program = f'import sys; sys.stdout.buffer.write({output.encode(encoding)!r})'
                self.assertEqual(worker.steam([sys.executable, '-c', program]), 0)
                self.assertEqual(len(frames), 1)
                self.assertEqual(frames[0].pixelColor(0, 0).name(), '#ffffff')
                middle = frames[0].width()//2
                self.assertEqual(frames[0].pixelColor(middle, middle).name(), '#000000')
                self.assertTrue(dialog.qr.isHidden())
                self.assertEqual(dialog.progress.value(), 123)
                self.assertIn('12.3%', dialog.status.text())

    def test_wot_dialog_tracks_prealloc_friendly_errors_and_log_panel(self):
        from solbreaker.desktop_depot import friendly_depot_error
        from solbreaker.desktop_wot_pc import RequiredAssetsDialog

        self.assertIn('места на диске', friendly_depot_error('Error: There is not enough space on the disk.'))
        self.assertIn('библиотеку', friendly_depot_error('Failed: AccessDenied (no license)'))
        self.assertIn('таймаут', friendly_depot_error('Connection timed out'))

        dialog = RequiredAssetsDialog(self.window, self.root / 'client')
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.log_panel.view.isHidden())
        dialog.show_steam_line(b'Got session token for user\n')
        self.assertIn('Вход в Steam', dialog.status.text())
        dialog.show_steam_line(b'Pre-allocating D:\\wot-cache\\ru\\res\\packages\\scripts.pkg\n')
        dialog.show_steam_line(b'Pre-allocating D:\\wot-cache\\ru\\res\\packages\\audioww-part1.pkg\n')
        self.assertIn('(2 файлов)', dialog.status.text())
        dialog.show_steam_line(b'Error: There is not enough space on the disk.\n')
        self.assertIn('not enough space', dialog.steam_error.lower())
        self.assertIn('Pre-allocating', dialog.log_panel.text())
        self.assertTrue(dialog.log_panel.copy_btn.isEnabled())

    def test_installed_client_opens_setup_at_the_missing_server_step(self):
        from unittest.mock import patch
        from solbreaker.desktop import SetupWizard

        self.install_client_fixture()
        with patch.object(SetupWizard, 'search_discovery'):
            for radio, action in ((self.window.remote, 'Выбрать сервер'),
                                  (self.window.own, 'Настроить сервер')):
                radio.setChecked(True)
                self.window.refresh_status()
                self.assertEqual(self.window.play_button.text(), action)
                self.window.play_button.click()
                wizard = self.window.wizard
                self.assertEqual(wizard.pages.currentIndex(), 1)
                self.assertFalse(wizard.back.isVisible())
                wizard.previous()
                self.assertEqual(wizard.pages.currentIndex(), 1)
                wizard.reject()

    def test_selecting_a_discovered_server_uses_the_existing_profile_workflow(self):
        from concurrent.futures import Future
        from solbreaker.discovery import DiscoveredServer

        self.window.remote.setChecked(True)
        self.window.start_wizard()
        wizard = self.window.wizard
        server = DiscoveredServer('Nearby server', '192.168.1.10', 18080, 'test-id', b'{}')
        wizard.lan_scan = Future()
        wizard.lan_scan.set_result([server])
        wizard.show_discovered()
        self.assertIn('Nearby server', wizard.lan_results.itemText(0))
        wizard.choose_discovered(0)
        settings = wizard.settings()
        self.assertTrue(wizard.by_file.isChecked())
        self.assertEqual(settings.server_url, '')
        self.assertEqual(Path(settings.connection).read_bytes(), server.profile)
        wizard.reject()

    def test_theme_switch_is_saved_without_changing_connection(self):
        from solbreaker.management import Settings
        before = self.window.manager.settings.connection
        self.window.theme_picker.setCurrentIndex(1)
        self.app.processEvents()
        saved = Settings.load(self.config)
        self.assertEqual(saved.gui_theme, 'dark')
        self.assertEqual(saved.connection, before)

    def test_home_fits_without_scrolling_and_uses_one_primary_action(self):
        from PySide6.QtWidgets import QScrollArea, QPushButton
        from solbreaker.desktop import LauncherBanner
        for width, height in ((920, 640), (1120, 700), (1280, 740)):
            self.window.resize(width, height)
            self.app.processEvents()
            self.assertEqual(self.window.height(), height)
            home = self.window.stack.widget(0)
            banner = home.findChild(LauncherBanner)
            dock = self.window.play_button.parentWidget()
            self.assertFalse(home.findChildren(QScrollArea))
            visible_buttons = [item for item in home.findChildren(QPushButton) if item.isVisible()]
            self.assertIn(self.window.play_button, visible_buttons)
            self.assertEqual(banner.geometry().left(), dock.geometry().left())
            self.assertLessEqual(banner.geometry().right(), dock.geometry().right())
            self.assertTrue(home.rect().contains(dock.geometry()),
                            (width, height, home.rect(), dock.geometry()))
            self.assertLess(banner.geometry().bottom(), dock.geometry().top())

    def test_preparation_action_is_secondary_and_local(self):
        from unittest.mock import patch

        state = self.root/'state'
        state.mkdir()
        (state/'manifest.json').write_text('{}')
        with patch.dict(os.environ, {'SOLBREAKER_MAP_PREWARM': '1', 'SOLBREAKER_MAP_CACHE_MIB': '1024'}):
            with patch.object(self.window.manager, 'server_status', return_value='Сервер остановлен'):
                self.window.own.setChecked(True)
                self.window.refresh_status()
                self.assertFalse(self.window.prepare_maps_button.isHidden())
                self.assertTrue(self.window.prepare_maps_button.isEnabled())
                self.assertTrue(self.window.play_button.isEnabled())
                self.window.resize(920, 640)
                self.app.processEvents()
                dock = self.window.play_button.parentWidget()
                self.assertTrue(self.window.stack.widget(0).rect().contains(dock.geometry()))
                with patch.object(self.window, 'execute') as execute:
                    self.window.prepare_maps_button.click()
                    execute.assert_called_once_with('prepare-maps')
                self.window.remote.setChecked(True)
                self.assertTrue(self.window.prepare_maps_button.isHidden())

    def test_home_banner_clears_connection_row_with_launch_status_visible(self):
        from solbreaker.desktop import LauncherBanner

        self.window.status_timer.stop()
        self.window.timer.stop()
        for item in (self.window.prepare_maps_button, self.window.open_replay_button,
                     self.window.replay_folder_button, self.window.progress, self.window.notice):
            item.show()
        self.window.notice.setText('После запуска сервера откроется игра')
        home = self.window.stack.widget(0)
        banner = home.findChild(LauncherBanner)
        for width, height in ((920, 640), (1120, 700)):
            with self.subTest(width=width, height=height):
                self.window.resize(width, height)
                self.app.processEvents()
                banner_rect = banner.geometry()
                choice_top_left = self.window.server_choice.mapTo(home, self.window.server_choice.rect().topLeft())
                self.assertTrue(banner_rect.contains(choice_top_left))
                self.assertTrue(home.rect().contains(self.window.play_button.parentWidget().geometry()))
                self.assertTrue(banner.version.isVisible())

    def test_small_window_icon_has_a_contrasting_background(self):
        from solbreaker.desktop import application_icon
        image = application_icon().pixmap(16, 16).toImage()
        colors = {image.pixelColor(x, y).rgba() for x in range(16) for y in range(16)}
        self.assertGreater(len(colors), 4)
        background = image.pixelColor(3, 3)
        self.assertGreater(background.alpha(), 200)
        self.assertLess(background.lightness(), 100)

    def test_automatic_login_checkbox_is_saved_immediately(self):
        from solbreaker.management import Settings
        self.window.remember_login.setChecked(False)
        self.app.processEvents()
        self.assertFalse(Settings.load(self.config).remember_login)
        self.window.remember_login.setChecked(True)
        self.assertTrue(Settings.load(self.config).remember_login)

    def test_english_switch_preserves_processes_edits_and_selected_page(self):
        from unittest.mock import Mock
        from solbreaker.management import Settings
        manager = self.window.manager
        self.addCleanup(setattr, manager, 'server', None)
        server = Mock(running=True, started=True)
        manager.server = server
        self.window.fields['server_name'].setText('My test server')
        lighting = self.window.fields['map_lighting']
        lighting.setCurrentIndex(lighting.findData('evening'))
        self.window.log.setPlainText('raw diagnostic log')
        self.window.select(1)
        self.window.resize(1000, 680)
        self.window.language_picker.setCurrentIndex(1)
        self.app.processEvents()
        self.assertIs(self.window.manager, manager)
        self.assertIs(manager.server, server)
        server.stop.assert_not_called()
        self.assertEqual(self.window.stack.currentIndex(), 1)
        self.assertEqual(self.window.heading.text(), 'Multiplayer')
        self.assertEqual(self.window.log.toPlainText(), 'raw diagnostic log')
        self.assertEqual(self.window.fields['server_name'].text(), 'My test server')
        self.assertEqual(self.window.fields['map_lighting'].currentText(), 'Sunset')
        self.assertEqual(self.window.server_label.text(), 'Server running')
        self.assertEqual(self.window.size().width(), 1000)
        saved = Settings.load(self.config)
        self.assertEqual(saved.gui_language, 'en')
        self.assertEqual(saved.server_name, 'My test server')
        self.assertEqual(saved.map_lighting, 'evening')
        manager.server = None
        self.window.language_picker.setCurrentIndex(0)
        self.app.processEvents()
        self.assertEqual(self.window.heading.text(), 'С друзьями')
        self.assertEqual(Settings.load(self.config).gui_language, 'ru')

    def test_classic_depot_reuses_active_session_after_optional_t49_failure(self):
        from unittest.mock import Mock, patch
        from PySide6.QtCore import QProcess
        from solbreaker import classic_maps, client_t49_textures
        from solbreaker.desktop_depot import DepotDialog

        dialog = DepotDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.download_lock = Mock()
        dialog.download_executable = 'not-executed'
        dialog.download_target = self.root/'11.22'
        session = dialog.downloader_session = TemporaryDirectory(dir=self.root)
        self.addCleanup(session.cleanup)
        dialog.downloader = Mock()
        dialog.downloader.readAllStandardOutput.return_value = b"Logging 'test_account' into Steam...\n"
        requests = []

        def capture(arguments):
            self.assertNotIn('-qr', arguments)
            self.assertIn('-remember-password', arguments)
            self.assertNotIn('-password', arguments)
            def value(flag):
                return arguments[arguments.index(flag)+1]
            self.assertEqual(value('-username'), 'test_account')
            self.assertEqual((value('-app'), value('-depot')), ('444200', '444202'))
            path = Path(value('-filelist'))
            self.assertEqual(path.parent, Path(session.name))
            requests.append((value('-manifest'), Path(value('-dir')), path.read_text().splitlines()))
            dialog.downloader = Mock()
            dialog.downloader.readAllStandardOutput.return_value = b''

        with patch.object(dialog, '_start_downloader', capture), patch.object(dialog, 'verify') as verify:
            dialog.download_finished(0, QProcess.NormalExit)
            self.assertEqual(requests[0][0], client_t49_textures.DEPOT_MANIFEST)
            self.assertEqual(len(requests[0][2]), 3)
            dialog.download_finished(1, QProcess.NormalExit)
            self.assertEqual(requests[1], ('1186116999894887093', self.root/'classic-maps-7.8',
                                           sorted(classic_maps.inventory())))
            verify.assert_not_called()
            self.assertTrue(Path(session.name).exists())
            dialog.download_finished(0, QProcess.NormalExit)
            verify.assert_called_once_with()
            self.assertEqual(Path(dialog.folder.text()), self.root/'11.22')
            self.assertFalse(Path(session.name).exists())

    def test_no_second_sign_in_or_extras_after_cancel(self):
        from unittest.mock import Mock, patch
        from PySide6.QtCore import QProcess
        from solbreaker.desktop_depot import DepotDialog

        for cancelled in (True, False):
            dialog = DepotDialog(self.window)
            self.addCleanup(dialog.deleteLater)
            dialog.download_cancelled = cancelled
            dialog.download_username = 'test_account' if cancelled else ''
            dialog.download_target = self.root/'11.22'
            dialog.download_executable = 'not-executed'
            dialog.download_lock = Mock()
            dialog.downloader_session = Mock()
            dialog.downloader = Mock()
            dialog.downloader.readAllStandardOutput.return_value = b''
            with patch.object(dialog, '_start_downloader') as launch, patch.object(dialog, 'verify') as verify:
                dialog.download_finished(0, QProcess.NormalExit)
                launch.assert_not_called()
                self.assertEqual(verify.called, not cancelled)

    def test_download_cleanup_failure_releases_the_lock_and_restores_controls(self):
        from unittest.mock import Mock
        from PySide6.QtCore import QProcess
        from solbreaker.desktop_depot import DepotDialog

        dialog = DepotDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.downloader = Mock()
        dialog.downloader.readAllStandardOutput.return_value = b''
        dialog.downloader_session = Mock()
        dialog.downloader_session.cleanup.side_effect = PermissionError('still busy')
        lock = dialog.download_lock = Mock()
        dialog.set_working(True)
        dialog.download_finished(0, QProcess.NormalExit)
        lock.unlock.assert_called_once()
        self.assertIsNone(dialog.downloader)
        self.assertIsNone(dialog.downloader_session)
        self.assertTrue(dialog.browse.isEnabled())
        self.assertIn('DepotDownloader', dialog.status.text())
        self.assertEqual(dialog.status.toolTip(), 'still busy')

    def test_english_first_run_wizard_and_download_dialog(self):
        import json
        from PySide6.QtWidgets import QLabel, QPushButton
        from solbreaker.desktop_depot import DepotDialog
        self.window.language_picker.setCurrentIndex(1)
        self.app.processEvents()
        self.assertEqual(self.window.play_button.text(), 'Set up game')
        self.assertEqual([item.text().strip() for item in self.window.nav], ['Play', 'Multiplayer', 'Settings', 'Logs'])
        self.window.remote.setChecked(True)
        self.window.start_wizard()
        wizard = self.window.wizard
        self.assertEqual(wizard.windowTitle(), 'Game setup — Solbreaker')
        self.assertEqual(wizard.next.text(), 'Next')
        wizard.advance()
        self.assertEqual(wizard.error_label.text(), 'Choose the game folder containing wotblitz.exe and Data.')
        wizard.show_step(1)
        self.assertEqual(wizard.step_label.text(), 'Step 2 of 3 — server')
        self.assertEqual(wizard.by_url.text(), 'I have a server address')
        wizard.update_job([json.dumps(dict(event='setup_progress', message='Копируем ресурсы игры — 10 из 20 МиБ'))])
        self.assertEqual(wizard.activity.text(), 'Copying game resources — 10 of 20 MiB')
        dialog = DepotDialog(wizard)
        self.assertEqual(dialog.check.text(), 'Verify files')
        dialog.update_progress(500, 123)
        self.assertEqual(dialog.status.text(), 'Verifying downloaded files — 50%')
        for container in (self.window, wizard, dialog):
            texts = [widget.text() for widget in container.findChildren(QLabel)]
            texts += [widget.text() for widget in container.findChildren(QPushButton)]
            self.assertFalse(any(any('а' <= char.lower() <= 'я' or char.lower() == 'ё' for char in text)
                                 for text in texts), texts)
        dialog.reject()
        wizard.reject()

    def test_english_home_fits_supported_window_sizes(self):
        self.window.language_picker.setCurrentIndex(1)
        self.app.processEvents()
        self.test_home_fits_without_scrolling_and_uses_one_primary_action()

    def test_cleanup_retry_respects_the_downloader_lock_until_the_job_finishes(self):
        from unittest.mock import patch
        from PySide6.QtCore import QLockFile
        from solbreaker import managed_depot

        source = self.root/managed_depot.DEPOT_FOLDER
        resources = self.root/'managed'
        other = QLockFile(str(source.with_suffix('.lock')))
        with patch.object(managed_depot, 'pending_retirement', return_value=(source, resources)), \
                patch.object(self.window.manager, 'run') as run:
            self.assertTrue(other.tryLock(0))
            self.window.retry_depot_cleanup()
            run.assert_not_called()
            other.unlock()
            self.window.retry_depot_cleanup()
            run.assert_called_once_with('cleanup-depot', depot=(self.root/managed_depot.RECEIPT, resources))
            self.assertFalse(other.tryLock(0))
            self.window.poll()
            self.assertTrue(other.tryLock(0))
            other.unlock()

    def test_setup_verifies_manually_selected_steam_download_before_preparation(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from solbreaker.desktop import SetupWizard
        from solbreaker.managed_depot import RECEIPT, location, read_record, record_download
        from solbreaker.management import command

        source = self.root.resolve()/'Steam/steamapps/content/app_444200/depot_444202'
        source.mkdir(parents=True)
        wizard = SetupWizard(self.window, local=True)
        self.addCleanup(wizard.deleteLater)
        wizard.fields['game'].setText(str(source))
        receipt = self.config.with_name(RECEIPT)
        with patch.object(wizard, 'start_next'):
            wizard.prepare()
            self.assertEqual(wizard.pending, ['verify-depot'])
            args = command(wizard.pending[0], wizard.setup_settings, depot=wizard.depot_job)
            self.assertEqual(args[-5:], ['verify', '--receipt', str(receipt), '--source', str(source)])

            record_download(dict(game=str(source), tree_fingerprint='a'*64), receipt)
            wizard.job = SimpleNamespace(action='verify-depot', returncode=0, resource_error='', failure_notice='')
            try:
                wizard.update_job([])
                self.assertEqual(wizard.pending, ['stage-depot', 'prepare-server', 'prepare-client', 'cleanup-depot'])
                _, resources = wizard.depot_job
                self.assertEqual(resources, location(read_record(receipt), self.root/'client'))
                self.assertEqual(wizard.setup_settings.game, str(resources))
            finally:
                wizard.unlock_depot()

    def test_english_selection_survives_reopening_and_old_config_defaults_to_russian(self):
        from solbreaker.desktop import Window
        from solbreaker.management import Settings
        self.assertEqual(Settings().gui_language, 'ru')
        with self.assertRaises(ValueError):
            Settings(gui_language='de')
        self.window.language_picker.setCurrentIndex(1)
        self.window.close()
        reopened = Window(self.config)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.play_button.text(), 'Set up game')
        self.assertEqual(reopened.language_picker.currentData(), 'en')

    def test_catalog_covers_gui_source_strings_and_formats_dynamic_messages(self):
        import ast
        import re
        from solbreaker.desktop_i18n import ENGLISH, tr
        from solbreaker import desktop
        source = Path(desktop.__file__).parent
        for filename in ('desktop.py', 'desktop_depot.py', 'desktop_hangars.py'):
            tree = ast.parse((source/filename).read_text(encoding='utf-8'))
            strings = {node.value for node in ast.walk(tree)
                       if isinstance(node, ast.Constant) and isinstance(node.value, str)
                       and re.search('[А-Яа-яЁё]', node.value)}
            self.assertEqual(strings-set(ENGLISH)-{'Русский'}, set(), filename)
        self.window.language_picker.setCurrentIndex(1)
        self.assertEqual(tr('Сервер завершился с ошибкой 17. Открой журнал'),
                         'Server exited with code 17. Open the log for details')
        self.assertEqual(tr('Укажи папку клиента'), 'Choose a client folder')
        self.assertEqual(tr('Порт должен быть целым числом от 1024 до 65535'),
                         'The port must be an integer from 1024 to 65535')

    def test_all_recognized_failures_have_english_launcher_text(self):
        from solbreaker.desktop_i18n import ENGLISH
        from solbreaker.management import DIAGNOSTIC_MESSAGES
        self.assertFalse({message for _, message in DIAGNOSTIC_MESSAGES} - ENGLISH.keys())

    def test_language_switch_preserves_pending_name_when_server_manifest_has_old_name(self):
        import json
        state = self.root/'state'
        state.mkdir()
        manifest = state/'manifest.json'
        manifest.write_text(json.dumps({'server_name': 'Applied server name'}))
        self.window.fields['server_name'].setText('Pending server name')
        self.window.language_picker.setCurrentIndex(1)
        self.app.processEvents()
        self.assertEqual(self.window.fields['server_name'].text(), 'Pending server name')
        self.assertEqual(json.loads(manifest.read_text())['server_name'], 'Applied server name')
        self.window.language_picker.setCurrentIndex(0)
        self.app.processEvents()
        self.assertEqual(self.window.fields['server_name'].text(), 'Pending server name')

    def test_open_wizard_blocks_language_switch_without_losing_its_inputs(self):
        self.window.start_wizard()
        self.app.processEvents()
        wizard = self.window.wizard
        wizard.fields['game'].setText('/pending/game')
        self.assertFalse(self.window.language_picker.isEnabled())
        self.window.refresh_status()
        self.assertFalse(self.window.language_picker.isEnabled())
        self.window.language_picker.setCurrentIndex(1)
        self.app.processEvents()
        self.assertIs(self.window.wizard, wizard)
        self.assertEqual(self.window.language_picker.currentData(), 'ru')
        self.assertEqual(self.window.manager.settings.gui_language, 'ru')
        self.assertEqual(wizard.fields['game'].text(), '/pending/game')
        self.assertEqual(wizard.next.text(), 'Далее')
        self.assertTrue(wizard.isVisible())
        wizard.reject()
        self.app.processEvents()
        self.assertTrue(self.window.language_picker.isEnabled())
        self.window.language_picker.setCurrentIndex(1)
        self.assertEqual(self.window.manager.settings.gui_language, 'en')

    def test_custom_env_parsing_and_settings_validation(self):
        from solbreaker.management import Settings, parse_custom_env
        parsed = parse_custom_env('# comment\nSOLBREAKER_NO_DX11_HOOK = 1\n\nDXVK_HUD=fps\n')
        self.assertEqual(parsed, {'SOLBREAKER_NO_DX11_HOOK': '1', 'DXVK_HUD': 'fps'})
        s = Settings(custom_env='SOLBREAKER_NO_DX11_HOOK=1')
        self.assertEqual(s.custom_env, 'SOLBREAKER_NO_DX11_HOOK=1')
        with self.assertRaises(ValueError):
            parse_custom_env('BROKEN_LINE_WITHOUT_EQUALS')
        with self.assertRaises(ValueError):
            Settings(custom_env='1BAD=1')

    def test_bugreport_entries_include_dx11_log_mods_timings_and_redact_secrets(self):
        import json
        from solbreaker.desktop import _bugreport_entries
        from solbreaker.management import Settings

        client_dir = self.root/'client'
        state_dir = self.root/'state'
        (client_dir/'client').mkdir(parents=True)
        state_dir.mkdir(parents=True)
        (client_dir/'manifest.json').write_text(json.dumps({
            'version': '11.22.0.1379',
            'secret_token': 'should-not-leak',
        }), encoding='utf-8')
        (state_dir/'manifest.json').write_text(json.dumps({
            'server_name': 'TestLab',
            'api_key': 'hidden',
        }), encoding='utf-8')
        (client_dir/'client'/'solbreaker-dx11.log').write_text(
            '[fps_unlock] installed=1\n[fps_unlock] selected target FPS=144\n', encoding='utf-8')
        (state_dir/'server.log').write_text('\n'.join((
            json.dumps({'time': '2026-12-26T14:50:48.000000+00:00', 'event': 'shared_requested', 'map_key': 'rudniki'}),
            json.dumps({'time': '2026-12-26T14:50:51.250000+00:00', 'event': 'battle_load_timing',
                        'map_key': 'rudniki', 'battle_mode': 'encounter', 'client_load_ms': 3250.0}),
        )) + '\n', encoding='utf-8')

        settings = Settings(
            client=str(client_dir),
            state=str(state_dir),
            custom_env='SOLBREAKER_NO_DX11_HOOK=1\nMY_SECRET_TOKEN=topsecret',
        )
        entries = _bugreport_entries(settings, {'launcher': ('0.8.0b2', 'ok')}, ['session line 1'])
        self.assertIn('diagnostics.txt', entries)
        self.assertIn('mods.json', entries)
        self.assertIn('logs/solbreaker-dx11.log', entries)
        self.assertIn('logs/server.log', entries)
        self.assertIn('logs/launcher-session.log', entries)
        self.assertIn('manifests/client-manifest.json', entries)
        self.assertIn('manifests/server-manifest.json', entries)

        diag = entries['diagnostics.txt']
        self.assertIn('[System]', diag)
        self.assertIn('[Storage]', diag)
        self.assertIn('[Environment]', diag)
        self.assertIn('SOLBREAKER_NO_DX11_HOOK=1', diag)
        self.assertIn('MY_SECRET_TOKEN=<redacted>', diag)
        self.assertNotIn('topsecret', diag)
        self.assertIn('[Recent Battle Loads]', diag)
        self.assertIn('3.25s  map=rudniki mode=encounter', diag)

        self.assertIn('selected target FPS=144', entries['logs/solbreaker-dx11.log'])
        self.assertNotIn('should-not-leak', entries['manifests/client-manifest.json'])
        self.assertNotIn('hidden', entries['manifests/server-manifest.json'])
        mods = json.loads(entries['mods.json'])
        self.assertEqual(mods['count'], 0)
