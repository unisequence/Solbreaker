import logging
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from solbreaker import cli, housekeeping
from solbreaker.staging import ProcessDirectory


class ProcessDirectoryTests(unittest.TestCase):
    def test_only_transient_windows_sharing_violations_are_retried(self):
        busy = PermissionError('child process is exiting')
        busy.winerror = 32
        denied = PermissionError('access denied')
        denied.winerror = 5
        with ProcessDirectory() as name:
            session = ProcessDirectory(dir=name)
            self.addCleanup(session.cleanup)
            with (patch('solbreaker.staging.time.sleep') as wait,
                  patch.object(TemporaryDirectory, 'cleanup', side_effect=[busy, busy, None])):
                session.cleanup()
                self.assertEqual(wait.call_count, 2)
            for error, attempts in ((denied, 1), (busy, 5)):
                with (patch('solbreaker.staging.time.sleep'),
                      patch.object(TemporaryDirectory, 'cleanup', side_effect=error) as cleanup):
                    with self.assertRaises(PermissionError):
                        session.cleanup()
                    self.assertEqual(cleanup.call_count, attempts)


class LogRetentionTests(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()

    def test_launcher_resets_oversized_logs_at_next_start_and_reports_correct_offset(self):
        path = self.lab/'launcher-client.log'
        path.write_text('old')
        with path.open('a') as log:
            self.assertEqual(housekeeping.start_log_session(log), 3)
            log.truncate(8 << 20)
            self.assertEqual(housekeeping.start_log_session(log), 0)
            log.write('new')
        self.assertEqual(path.read_text(), 'new')

    def test_server_rotates_default_log_only(self):
        for name in ('server.log', 'custom.log'):
            with self.subTest(name=name), patch('solbreaker.server.serve_cli'), \
                    patch('logging.basicConfig') as config:
                path = self.lab/name
                cli.main(['serve', '--state', str(self.lab), '--log-file', str(path)])
                handler = config.call_args.kwargs['handlers'][-1]
                try:
                    if name == 'server.log':
                        self.assertEqual(handler.maxBytes, 16 << 20)
                        self.assertEqual(handler.backupCount, 3)
                        handler.maxBytes = 20
                    for index in range(10):
                        handler.emit(logging.makeLogRecord({'msg': f'Log message {index}'}))
                finally:
                    handler.close()
                self.assertIn('Log message 9', path.read_text())
                self.assertEqual(len(list(self.lab.glob(name+'.*'))), 3 if name == 'server.log' else 0)

    def test_only_old_generated_client_logs_inside_the_lab_are_removed(self):
        folder = self.lab/'documents/DAVAProject'
        folder.mkdir(parents=True)
        paths = [folder/f'blitz-logs_202602281200{i:02}.txt' for i in range(15)]
        for index, file in enumerate(paths):
            file.write_text('12:00:00 [info] Blitz')
            os.utime(file, (index, index))
        keep = [folder/'player.yaml', folder/'session.wotbreplay', folder/'mod.sbpack',
                folder/'blitz-logs_notes.txt', folder/'blitz-logs_20260228130000.txt']
        for path in keep:
            path.write_bytes(b'keep')
        os.link(keep[0], paths[0].with_name('blitz-logs_20000101000000.txt'))
        housekeeping.prune_client_logs(self.lab)
        self.assertEqual([p for p in paths if p.exists()], paths[-10:])
        self.assertEqual(keep[0].stat().st_nlink, 2)
        for path in keep:
            self.assertEqual(path.read_bytes(), b'keep')

    def test_windows_creation_and_change_times_can_differ_for_the_same_log(self):
        folder = self.lab/'documents/DAVAProject'
        folder.mkdir(parents=True)
        path = folder/'blitz-logs_20260228120000.txt'
        path.write_text('12:00:00 [info] Blitz')
        info = path.stat()
        opened = SimpleNamespace(st_dev=info.st_dev, st_ino=info.st_ino,
                                 st_size=info.st_size, st_mtime_ns=info.st_mtime_ns,
                                 st_ctime_ns=info.st_ctime_ns - 1)
        with patch.object(housekeeping.os, 'fstat', return_value=opened):
            housekeeping._prune(folder, housekeeping._CLIENT_LOG, 0, 0,
                                signature=re.compile(b'12:00:00'))
        self.assertFalse(path.exists())

    def test_diagnostics_limit_covers_multiple_processes_and_preserves_active_files(self):
        folder = self.lab/'private/diagnostics'
        folder.mkdir(parents=True)
        old = folder/'process-100-11111111.jsonl.3'
        newest = folder/'process-200-22222222.peaks.jsonl'
        other = folder/'trace.jsonl'
        active = folder/'process-300-33333333.jsonl'
        for index, path in enumerate((old, active, newest, other)):
            path.write_bytes(b'{}')
            os.utime(path, (index, index))
        with patch('solbreaker.diagnostics.get_recorder') as get_recorder:
            get_recorder.return_value.file = active
            with patch.object(housekeeping, '_prune', wraps=housekeeping._prune) as prune:
                housekeeping.prune_diagnostics(self.lab)
                self.assertIn(active, prune.call_args.kwargs['active'])
            housekeeping._prune(folder, housekeeping._DIAGNOSTIC, 64, 3, active=(active,))
        self.assertFalse(old.exists())
        self.assertTrue(all(path.exists() for path in (active, newest, other)))

    @unittest.skipIf(os.name == 'nt', 'requires unprivileged symlinks')
    def test_linked_directory_is_never_pruned(self):
        real = self.lab/'outside'
        real.mkdir()
        (self.lab/'documents').symlink_to(real, target_is_directory=True)
        logs = real/'DAVAProject'
        logs.mkdir()
        for i in range(12):
            (logs/f'blitz-logs_{i:014}.txt').write_text('12:00:00 [info] Blitz')
        housekeeping.prune_client_logs(self.lab)
        self.assertEqual(len(list(logs.iterdir())), 12)
