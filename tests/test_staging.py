import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from solbreaker.staging import temporary_build
from solbreaker.build_info import STEAM_DEPOT, STEAM_MANIFEST


class InterruptedBuildTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.target = self.root/'new-client'

    def interrupt(self, kind, filename):
        # An orderly exception triggers TemporaryDirectory cleanup. Abrupt
        # process death must release the OS lock but leave the data behind.
        builder = """
import os, sys
from solbreaker.staging import temporary_build
with temporary_build(sys.argv[1], sys.argv[2]) as stage:
    file = stage/sys.argv[3]
    file.parent.mkdir(parents=True)
    file.write_bytes(b'partial')
    print(stage, flush=True)
    os._exit(51)
"""
        result = subprocess.run([sys.executable, '-c', builder, str(self.target), kind, filename],
                                cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
        self.assertEqual(result.returncode, 51, result.stderr)
        return Path(result.stdout.strip())

    def test_only_abandoned_build_for_this_destination_is_removed(self):
        for kind, file in (('installation', 'client/wotblitz.exe'),
                           ('resources', 'wotblitz.exe'), ('update', 'download.zip'),
                           ('delta', 'download/wotblitz.exe')):
            with self.subTest(kind=kind):
                old = self.interrupt(kind, file)
                with temporary_build(self.root/'other', kind):
                    self.assertTrue(old.exists())
                with temporary_build(self.target, kind) as active:
                    self.assertFalse(old.parent.exists())
                    (active/file).parent.mkdir(parents=True)
                    (active/file).touch()
                    with temporary_build(self.target, kind):
                        self.assertTrue((active/file).is_file())
                    active.rename(self.target)
                self.assertTrue((self.target/file).is_file())
                self.target.rename(self.root/kind)

    def test_interrupted_delta_recognizes_downloader_metadata_and_partial_chunks(self):
        prefix = 'download/.DepotDownloader/'
        filename = f'{prefix}{STEAM_DEPOT}_{STEAM_MANIFEST}.manifest'
        old = self.interrupt('delta', filename)
        (old/(filename+'.sha')).write_bytes(b'checksum')
        (old/prefix/'depot.config').write_bytes(b'metadata')
        (old/prefix/'staging').mkdir()
        (old/prefix/'staging/wotblitz.exe').write_bytes(b'partial')
        foreign = self.interrupt('delta', prefix+'staging/player.json')
        with temporary_build(self.target, 'delta'):
            self.assertFalse(old.exists())
            self.assertTrue((foreign/prefix/'staging/player.json').exists())

    def test_unmarked_moved_and_contaminated_stages_survive(self):
        unknown = self.root/'.solbreaker-client-00000000'
        unknown.mkdir()
        moved = self.interrupt('installation', 'client/wotblitz.exe')
        (moved.parent/'solbreaker-stage.json').replace(unknown/'solbreaker-stage.json')
        contaminated = self.interrupt('installation', 'client/wotblitz.exe')
        profile = contaminated/'private/profile.json'
        profile.parent.mkdir()
        profile.write_bytes(b'profile')
        with temporary_build(self.target, 'installation'):
            self.assertTrue(unknown.exists())
            self.assertTrue(moved.exists())
            self.assertEqual(profile.read_bytes(), b'profile')

    @unittest.skipIf(os.name == 'nt', 'requires unprivileged symlinks')
    def test_symlinks_are_not_followed(self):
        old = self.interrupt('resources', 'wotblitz.exe')
        stored = self.root/'resources'
        old.rename(stored)
        old.symlink_to(stored, target_is_directory=True)
        with temporary_build(self.target, 'resources'):
            self.assertTrue(old.is_symlink())
            self.assertEqual((stored/'wotblitz.exe').read_bytes(), b'partial')
