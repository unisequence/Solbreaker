"""Release selection, package validation and rollback for the launcher updater."""
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from solbreaker import updates


def checksums(files):
    return ''.join(f'{hashlib.sha256(content).hexdigest()}  {name}\n'
                   for name, content in files.items()).encode()


def zip_package(path, files, *, extra=None):
    with ZipFile(path, 'w') as archive:
        entries = {**files, updates.CHECKSUMS: checksums(files), **(extra or {})}
        for name, content in entries.items():
            entry = ZipInfo('Solbreaker/'+name)
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, content)


def release(tag, *, kind='source', draft=False, prerelease=False):
    filename = f'Solbreaker-{tag[1:]}-{kind}.zip'
    url = f'https://github.com/{updates.REPOSITORY}/releases/download/{tag}/{filename}'
    return dict(tag_name=tag, draft=draft, prerelease=prerelease, assets=[
        dict(name=filename, state='uploaded', size=42, digest='sha256:'+'a'*64,
             browser_download_url=url)])


class UpdateTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.stage = self.root/updates.STAGING
        self.current = {'pyproject.toml': b'old', 'solbreaker/__init__.py': b'old',
                        'tools/obsolete.py': b'old', 'launch-gui.sh': b'old'}
        self.next = {'pyproject.toml': b'new', 'solbreaker/__init__.py': b'new',
                     'tools/install_dependencies.py': b'new', 'launch-gui.sh': b'new'}
        for name, content in {**self.current, 'runtime/manager.json': b'user preferences',
                              'data/private/accounts.db': b'user data'}.items():
            target = self.root/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        (self.root/updates.CHECKSUMS).write_bytes(checksums(self.current))

    def test_stable_ignores_prereleases_and_alpha_gets_latest_compatible_asset(self):
        releases = [release('v0.2.0-alpha.2', prerelease=True), release('v0.1.2', draft=True),
                    release('v0.1.0'), release('v0.2.0-alpha.10', prerelease=True),
                    release('v0.3.0', kind='windows-x64')]
        for current, expected in (('0.1.0a1', '0.2.0a10'), ('0.1.0', None), ('0.0.9', '0.1.0')):
            with patch.object(updates, 'request', return_value=io.BytesIO(json.dumps(releases).encode())):
                candidate = updates.check_release(current, 'source')
            self.assertEqual(candidate.version if candidate else None, expected)

    def test_linux_launcher_prefers_the_platform_name_even_if_the_alias_comes_first(self):
        tag = 'v0.2.0'
        payload = release(tag)
        payload['assets'].extend(release(tag, kind='linux-x86_64')['assets'])
        with patch.object(updates, 'request', return_value=io.BytesIO(json.dumps([payload]).encode())):
            candidate = updates.check_release('0.1.0', 'source')
        self.assertTrue(candidate.url.endswith('-linux-x86_64.zip'))

    def test_explicit_channel_overrides_release_type_and_never_downgrades(self):
        releases = [release('v0.3.0-rc.2', prerelease=True), release('v0.2.1')]
        for current, channel, expected in (
                ('0.2.1', 'preview', '0.3.0rc2'),
                ('0.2.1', 'stable', None),
                ('0.3.0rc1', 'stable', None),
                ('0.3.0rc1', 'preview', '0.3.0rc2'),
                ('0.3.0rc2', 'preview', None)):
            with self.subTest(current=current, channel=channel), patch.object(
                    updates, 'request', return_value=io.BytesIO(json.dumps(releases).encode())):
                result = updates.check_release(current, 'source', channel=channel)
                self.assertEqual(result.version if result else None, expected)

    def test_channel_choice_is_saved_per_launcher_config(self):
        config = self.root / 'custom.json'
        config.write_text('{}')
        self.assertEqual(updates.load_channel(config, '0.3.0rc2'), 'preview')
        updates.save_channel(config, 'stable')
        self.assertEqual(updates.load_channel(config, '0.3.0rc2'), 'stable')
        self.assertEqual(updates.load_channel(self.root / 'other.json', '0.3.0rc2'), 'preview')
        self.assertEqual(config.read_text(), '{}')

    def test_bad_download_does_not_touch_the_installation_and_can_be_retried(self):
        candidate = updates.Release('0.1.1', 'https://example.test', 3, 'a'*64)
        with patch.object(updates, 'check_release', return_value=candidate), \
             patch.object(updates, 'request', return_value=io.BytesIO(b'bad')):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                updates.prepare(self.root, '0.1.0', 'source')
        self.assertFalse(self.stage.exists())
        self.assertEqual((self.root/'pyproject.toml').read_bytes(), b'old')

    def test_incomplete_download_never_occupies_the_update_stage(self):
        files = {**self.next, 'pyproject.toml': b'[project]\nversion="0.1.1"\n'}
        archive = self.root/'release.zip'
        zip_package(archive, files)
        data = archive.read_bytes()
        candidate = updates.Release('0.1.1', 'https://example.test', len(data), hashlib.sha256(data).hexdigest())

        def finish_download(release, destination, *, progress):
            destination.write_bytes(data)
            self.assertFalse(self.stage.exists())

        with patch.object(updates, 'check_release', return_value=candidate), \
                patch.object(updates, 'build_native'), \
                patch.object(updates, 'download', side_effect=finish_download):
            updates.prepare(self.root, '0.1.0', 'source')

        self.assertTrue((self.stage/'apply.py').is_file())
        self.assertTrue((self.stage/'payload/solbreaker/__init__.py').is_file())

    def test_reports_download_and_verified_extraction_in_bytes(self):
        files = {**self.next, 'pyproject.toml': b'[project]\nversion="0.1.1"\n'}
        archive = self.root/'release.zip'
        zip_package(archive, files)
        data = archive.read_bytes()
        candidate = updates.Release('0.1.1', 'https://example.test', len(data), hashlib.sha256(data).hexdigest())
        events = []
        with patch.object(updates, 'check_release', return_value=candidate), \
             patch.object(updates, 'request', return_value=io.BytesIO(data)):
            self.assertEqual(updates.prepare(self.root, '0.1.0', 'source', progress=lambda *args: events.append(args)),
                             candidate)
        self.assertEqual(events[0][1:], (0, len(data)))
        self.assertEqual(events[1][1:3], (len(data), len(data)))
        self.assertGreater(events[1][3], 0)
        self.assertNotEqual(events[0][0], events[-1][0])
        self.assertEqual(events[-1][1], events[-1][2])

    def test_rejects_paths_outside_the_package_before_extracting(self):
        archive = self.root/'update.zip'
        zip_package(archive, self.next, extra={'solbreaker/../data/private/accounts.db': b'bad'})
        with self.assertRaisesRegex(ValueError, 'Invalid update path'):
            updates.unpack(archive, self.stage, 'source')
        self.assertFalse(self.stage.exists())

    def test_incomplete_zip_or_inconsistent_index_is_rejected_before_extraction(self):
        archive = self.root/'update.zip'
        zip_package(archive, self.next)
        body = archive.read_bytes()
        for bad in (body[:-3], body[:-12] + bytes(2) + body[-10:]):
            archive.write_bytes(bad)
            with self.assertRaises(ValueError):
                updates.unpack(archive, self.stage, 'source')
            self.assertFalse(self.stage.exists())

    @unittest.skipIf(os.name == 'nt', 'Linux executable permissions')
    def test_unpack_makes_bundled_depot_downloader_executable(self):
        archive = self.root/'update.zip'
        binary = 'tools/depotdownloader/DepotDownloader'
        zip_package(archive, {**self.next, binary: b'bundled executable'})
        updates.unpack(archive, self.stage, 'source')
        self.assertTrue((self.stage/binary).stat().st_mode & stat.S_IXUSR)

    def stage_update(self):
        archive = self.root/'update.zip'
        zip_package(archive, self.next)
        self.stage.mkdir()
        updates.unpack(archive, self.stage/'payload', 'source')

    def test_rejects_case_collisions_reserved_names_and_size_limits_before_writing(self):
        archive = self.root/'update.zip'
        for name in ('solbreaker/__INIT__.py', 'tools/aux.txt', 'tools/trailing. ', 'tools/a:b'):
            zip_package(archive, {**self.next, name: b'x'})
            with self.subTest(name=name), self.assertRaises(ValueError):
                updates.unpack(archive, self.stage, 'source')
            self.assertFalse(self.stage.exists())
        zip_package(archive, self.next)
        for limit in ('MAX_DOWNLOAD', 'MAX_ENTRIES', 'MAX_UNPACKED'):
            with self.subTest(limit=limit), patch.object(updates, limit, 2), self.assertRaises(ValueError):
                updates.unpack(archive, self.stage, 'source')
            self.assertFalse(self.stage.exists())

    def test_unexpected_staged_content_is_refused_before_any_file_moves(self):
        self.stage_update()
        extra = self.stage/'payload/tools/unlisted.py'
        extra.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            updates.replace_release(self.root, self.stage, portable=False)
        extra.unlink()
        (self.stage/'payload/tools/install_dependencies.py').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            updates.replace_release(self.root, self.stage, portable=False)
        self.assertEqual((self.root/'pyproject.toml').read_bytes(), b'old')
        self.assertFalse((self.stage/'previous').exists())

    @unittest.skipIf(os.name == 'nt', 'requires unprivileged symlinks')
    def test_rejects_redirected_payload_and_target_directories(self):
        self.stage_update()
        for parent in (self.stage/'payload', self.root):
            target = parent/'tools'
            target.rename(parent/'tools-real')
            target.symlink_to(parent/'tools-real', target_is_directory=True)
            with self.subTest(parent=parent), self.assertRaises(ValueError):
                updates.replace_release(self.root, self.stage, portable=False)
            target.unlink()
            (parent/'tools-real').rename(target)
            self.assertEqual((self.root/'tools/obsolete.py').read_bytes(), b'old')
            self.assertFalse((self.stage/'previous').exists())

    def test_shared_stage_file_rejected_even_with_matching_digest(self):
        self.stage_update()
        outside = self.root/'outside'
        os.link(self.stage/'payload/pyproject.toml', outside)
        with self.assertRaises(ValueError):
            updates.replace_release(self.root, self.stage, portable=False)
        self.assertEqual(outside.read_bytes(), b'new')
        self.assertEqual((self.root/'pyproject.toml').read_bytes(), b'old')

    def test_replaces_managed_files_and_keeps_user_data(self):
        self.stage_update()
        with patch.object(updates.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)):
            updates.replace_release(self.root, self.stage, portable=False)
        self.assertEqual((self.root/'solbreaker/__init__.py').read_bytes(), b'new')
        self.assertFalse((self.root/'tools/obsolete.py').exists())
        if os.name != 'nt':
            self.assertTrue((self.root/'launch-gui.sh').stat().st_mode & stat.S_IXUSR)
        self.assertEqual((self.root/'runtime/manager.json').read_bytes(), b'user preferences')
        self.assertEqual((self.root/'data/private/accounts.db').read_bytes(), b'user data')

    def test_consumed_portable_update_is_retired_only_with_intact_backup_and_no_transaction(self):
        # Reproduce the layout left by the 0.7.3 Windows launcher, which
        # starts the next GUI without first removing the consumed update.
        runtime = 'runtime/python/python.exe'
        updater = 'solbreaker/updates.py'
        for root, files, version in ((self.root, self.current, b'old'),
                                     (self.stage/'payload', self.next, b'new')):
            files.update({runtime: version, updater: version})
            for name, content in files.items():
                (root/name).parent.mkdir(exist_ok=True, parents=True)
                (root/name).write_bytes(content)
            (root/updates.CHECKSUMS).write_bytes(checksums(files))
        (self.stage/'apply.py').write_bytes(b'old')
        self.assertFalse(updates.retire_applied_update(self.root))
        updates.replace_release(self.root, self.stage, portable=True)
        transaction = self.stage/'transaction'
        transaction.touch()
        self.assertFalse(updates.retire_applied_update(self.root))
        transaction.unlink()
        foreign = self.stage/'previous/user.sbpack'
        foreign.touch()
        self.assertFalse(updates.retire_applied_update(self.root))
        foreign.unlink()
        backup = self.stage/'previous'/updater
        backup.write_bytes(b'edited')
        self.assertFalse(updates.retire_applied_update(self.root))
        backup.write_bytes(b'old')
        installed = self.root/'solbreaker/__init__.py'
        installed.unlink()
        self.assertFalse(updates.retire_applied_update(self.root))
        installed.write_bytes(b'damaged')
        self.assertFalse(updates.retire_applied_update(self.root))
        self.assertEqual(backup.read_bytes(), b'old')
        installed.write_bytes(self.next['solbreaker/__init__.py'])
        self.assertTrue(updates.retire_applied_update(self.root))
        self.assertFalse(self.stage.exists())
        self.assertEqual((self.root/runtime).read_bytes(), b'new')
        self.assertEqual((self.root/'runtime/manager.json').read_bytes(), b'user preferences')
        self.assertEqual((self.root/'data/private/accounts.db').read_bytes(), b'user data')

    def test_adopts_an_identical_unmanaged_file_and_protects_a_different_one(self):
        self.stage_update()
        path = self.root/'tools/install_dependencies.py'
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b'own')
        with patch.object(updates.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
            with self.assertRaisesRegex(ValueError, 'Update conflicts with a local file'):
                updates.replace_release(self.root, self.stage, portable=False)
            run.assert_not_called()
            self.assertEqual(path.read_bytes(), b'own')
            path.write_bytes(self.next['tools/install_dependencies.py'])
            updates.replace_release(self.root, self.stage, portable=False)
        self.assertEqual(path.read_bytes(), self.next['tools/install_dependencies.py'])
        self.assertIn('tools/install_dependencies.py', updates.manifest((self.root/updates.CHECKSUMS).read_text()))

    def test_failed_dependency_install_restores_the_previous_release(self):
        self.stage_update()
        with patch.object(updates.subprocess, 'run', side_effect=[
                subprocess.CompletedProcess([], 1), subprocess.CalledProcessError(1, [])]):
            with self.assertRaises(subprocess.CalledProcessError):
                updates.replace_release(self.root, self.stage, portable=False)
        self.assertFalse((self.stage/'transaction').exists())
        self.assertFalse((self.root/'tools/install_dependencies.py').exists())
        self.assertEqual((self.root/updates.CHECKSUMS).read_bytes(), checksums(self.current))
        for name, content in self.current.items():
            self.assertEqual((self.root/name).read_bytes(), content)

    def test_checkout_installs_release_beside_working_files(self):
        (self.root/'.git').mkdir()
        self.stage_update()
        with patch.object(updates.subprocess, 'run') as run:
            updates.install_from_checkout(self.root, self.stage)
        installed = self.root/updates.CHECKOUT_RELEASE
        self.assertEqual((installed/'pyproject.toml').read_bytes(), b'new')
        self.assertEqual((self.root/'pyproject.toml').read_bytes(), b'old')
        self.assertEqual((self.root/'runtime/manager.json').read_bytes(), b'user preferences')
        self.assertEqual(run.call_count, 2)

    def test_failed_first_install_can_be_retried_from_checkout(self):
        (self.root/'.git').mkdir()
        self.stage_update()
        with patch.object(updates.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, [])):
            with self.assertRaises(subprocess.CalledProcessError):
                updates.install_from_checkout(self.root, self.stage)
        self.assertFalse((self.root/updates.CHECKOUT_RELEASE).exists())
        self.assertFalse((self.stage/'transaction').exists())
        self.assertEqual((self.root/'pyproject.toml').read_bytes(), b'old')

    def test_prepare_from_archive_stages_offline_bundle(self):
        archive = self.root/'Solbreaker-0.6.0-rc.7-source.zip'
        files = {
            'launch-gui.sh': b'#!/bin/sh\n',
            'pyproject.toml': b'[project]\nversion = "0.6.0rc7"\n',
            'solbreaker/__init__.py': b'__version__ = "0.6.0rc7"\n',
        }
        zip_package(archive, files)
        release = updates.prepare_from_archive(self.root, '0.6.0rc6', 'source', archive)
        self.assertEqual(release.version, '0.6.0rc7')
        self.assertTrue((self.stage/'apply.py').is_file())
        self.assertEqual((self.stage/'payload/pyproject.toml').read_bytes(), files['pyproject.toml'])

    def test_prepare_from_archive_rejects_mismatched_platform_bundle(self):
        archive = self.root/'Solbreaker-0.6.0-rc.7-source.zip'
        files = {
            'launch-gui.sh': b'#!/bin/sh\n',
            'pyproject.toml': b'[project]\nversion = "0.6.0rc7"\n',
            'solbreaker/__init__.py': b'__version__ = "0.6.0rc7"\n',
        }
        zip_package(archive, files)
        with self.assertRaisesRegex(ValueError, 'Incomplete update package'):
            updates.prepare_from_archive(self.root, '0.6.0rc6', 'windows-x64', archive)
        self.assertFalse(self.stage.exists())

    def test_build_native_skips_rebuild_when_prebuilt_so_in_checksums(self):
        # Regression for #32: linux-x86_64 bundles ship prebuilt .so files
        # listed in SHA256SUMS; running build_native over them breaks apply.
        (self.root/'solbreaker').mkdir(parents=True, exist_ok=True)
        (self.root/'solbreaker/_contact_queries.abi3.so').write_bytes(b'old-so')
        archive = self.root/'Solbreaker-0.8.0-alpha.3-linux-x86_64.zip'
        files = {
            'launch-gui.sh': b'#!/bin/sh\n',
            'pyproject.toml': b'[project]\nversion = "0.8.0a3"\n',
            'solbreaker/__init__.py': b'__version__ = "0.8.0a3"\n',
            'solbreaker/native/contact_queries.c': b'/* changed source */\n',
            'solbreaker/_contact_queries.abi3.so': b'prebuilt-ci-so',
        }
        zip_package(archive, files)
        with patch.object(updates.subprocess, 'run') as run:
            updates.prepare_from_archive(self.root, '0.8.0a2', 'source', archive)
        run.assert_not_called()
        from types import SimpleNamespace
        with patch.object(updates.subprocess, 'run', return_value=SimpleNamespace(returncode=0)):
            updates.replace_release(self.root, self.stage, portable=False)
        self.assertEqual((self.root/'solbreaker/_contact_queries.abi3.so').read_bytes(), b'prebuilt-ci-so')

    def test_reset_windows_acls_resets_top_dirs_and_root_files(self):
        (self.root/'solbreaker').mkdir(parents=True, exist_ok=True)
        (self.root/'runtime').mkdir(parents=True, exist_ok=True)
        (self.root/'Solbreaker.exe').write_bytes(b'exe')
        (self.root/'lab-client').mkdir(parents=True, exist_ok=True)
        calls = []
        with patch.object(updates.sys, 'platform', 'win32'), \
                patch.object(updates.subprocess, 'run', side_effect=lambda cmd, **kw: calls.append(cmd)):
            updates._reset_windows_acls(self.root, [
                'solbreaker/updates.py',
                'solbreaker/base.py',
                'runtime/python',
                'Solbreaker.exe',
            ])
        self.assertEqual(calls, [
            ['icacls', str(self.root/'runtime'), '/reset', '/T', '/C', '/Q'],
            ['icacls', str(self.root/'solbreaker'), '/reset', '/T', '/C', '/Q'],
            ['icacls', str(self.root/'Solbreaker.exe'), '/reset', '/C', '/Q'],
        ])
