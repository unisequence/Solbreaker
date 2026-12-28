from pathlib import Path
import errno
import hashlib
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

from solbreaker import client_dll


def _pe32_exports_and_imports(raw: bytes) -> tuple[list[str], list[str]]:
    pe = struct.unpack_from('<I', raw, 0x3C)[0]
    assert raw[pe:pe + 4] == b'PE\0\0'
    machine = struct.unpack_from('<H', raw, pe + 4)[0]
    assert machine == 0x14C  # IMAGE_FILE_MACHINE_I386
    nsec = struct.unpack_from('<H', raw, pe + 6)[0]
    opt = struct.unpack_from('<H', raw, pe + 20)[0]
    exp_rva, _ = struct.unpack_from('<II', raw, pe + 24 + 96)
    imp_rva, _ = struct.unpack_from('<II', raw, pe + 24 + 96 + 8)
    secs = []
    off = pe + 24 + opt
    for i in range(nsec):
        vsize, vrva, rsz, rptr = struct.unpack_from('<IIII', raw, off + i * 40 + 8)
        secs.append((vrva, max(vsize, rsz), rptr))

    def rva2off(rva: int) -> int:
        for vrva, sz, rptr in secs:
            if vrva <= rva < vrva + sz:
                return rptr + (rva - vrva)
        raise AssertionError(f'Unmapped RVA 0x{rva:x}')

    exports = []
    if exp_rva:
        eo = rva2off(exp_rva)
        num_names = struct.unpack_from('<I', raw, eo + 24)[0]
        names_rva = struct.unpack_from('<I', raw, eo + 32)[0]
        no = rva2off(names_rva)
        for i in range(num_names):
            str_rva = struct.unpack_from('<I', raw, no + i * 4)[0]
            so = rva2off(str_rva)
            exports.append(raw[so:raw.index(b'\0', so)].decode('ascii'))

    imports = []
    if imp_rva:
        pos = rva2off(imp_rva)
        while True:
            _, _, _, name_rva, _ = struct.unpack_from('<IIIII', raw, pos)
            if not name_rva:
                break
            so = rva2off(name_rva)
            imports.append(raw[so:raw.index(b'\0', so)].decode('ascii').lower())
            pos += 20
    return exports, imports


class ClientDllTests(TestCase):
    def test_source_edit_refreshes_lab_even_with_an_equal_stale_prebuilt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            native = root/'solbreaker/native/client_dll'
            native.mkdir(parents=True)
            (root/'.git').touch()  # A linked worktree has a file here.
            lab = root/'lab'
            (lab/'client').mkdir(parents=True)
            prebuilt, installed = native/'d3d11.dll', lab/'client/d3d11.dll'
            source = native/'fps_unlock.c'
            prebuilt.write_bytes(b'old')
            installed.write_bytes(b'old')
            source.write_bytes(b'new')
            os.utime(source, (900, 900))
            with (patch.object(client_dll, 'NATIVE_DIR', native),
                  patch.object(client_dll, 'PREBUILT_DLL', prebuilt),
                  patch.object(client_dll, '_source_paths', return_value=(source,)),
                  patch.object(client_dll, '_build_cached') as build):
                build.return_value = b'new', hashlib.sha256(b'new').hexdigest()
                client_dll.ensure_installed(lab)
                self.assertEqual(installed.read_bytes(), b'new')
                build.reset_mock()
                client_dll.ensure_installed(lab)
                build.assert_not_called()
                # The source stamp must not mask a replaced DLL.
                installed.write_bytes(b'old')
                client_dll.ensure_installed(lab)
                self.assertEqual(installed.read_bytes(), b'new')
                source.write_bytes(b'changed')
                os.utime(source, (900, 900))
                build.return_value = b'changed', hashlib.sha256(b'changed').hexdigest()
                client_dll.ensure_installed(lab)
                self.assertEqual(installed.read_bytes(), b'changed')
                source.write_bytes(b'next')
                build.side_effect = client_dll._ToolUnavailable('clang')
                client_dll.ensure_installed(lab)
                self.assertEqual(installed.read_bytes(), b'old')
                build.side_effect = None
                client_dll.ensure_installed(lab)
                self.assertEqual(installed.read_bytes(), b'changed')

    def test_prebuilt_is_only_a_fallback_for_missing_toolchains(self):
        with tempfile.TemporaryDirectory() as tmp:
            dll = Path(tmp)/'d3d11.dll'
            dll.write_bytes(b'old')
            with (patch.object(client_dll, 'PREBUILT_DLL', dll),
                  patch.object(client_dll, 'source_digest', return_value='digest'),
                  patch.object(client_dll, '_build_cached') as build):
                build.side_effect = client_dll._ToolUnavailable('clang')
                self.assertEqual(client_dll.build_dll()[0], b'old')
                build.side_effect = RuntimeError('compilation failed')
                with self.assertRaisesRegex(RuntimeError, 'compilation failed'):
                    client_dll.build_dll()

    def test_fps_unlock_i386_install_rollback_and_pacing(self):
        self._run_i386_harness('fps_unlock')

    def test_market_startup_wait_checks_context_and_delay(self):
        self._run_i386_harness('market_startup')

    def _run_i386_harness(self, name):
        if sys.platform != 'linux' or platform.machine() not in ('x86_64', 'i386', 'i686'):
            self.skipTest('The freestanding i386 runner requires Linux x86')
        clang = shutil.which('clang') or shutil.which('clang-19')
        if not clang:
            self.skipTest('Clang is required for the native i386 tests')
        with tempfile.TemporaryDirectory() as tmp:
            runner = Path(tmp) / name
            subprocess.run([clang, '-m32', '-O2', '-ffreestanding', '-fno-stack-protector',
                            '-fno-pie', '-nostdlib', '-static', '-fdeclspec', '-Wno-ignored-attributes',
                            '-ffunction-sections', '-Wl,--gc-sections',
                            '-I', str(client_dll.NATIVE_DIR), str(Path(__file__).with_name(f'{name}_harness.c')),
                            '-o', str(runner)], check=True)
            try:
                result = subprocess.run([str(runner)], timeout=5)
            except OSError as exc:
                if exc.errno == errno.ENOEXEC:
                    self.skipTest('The kernel does not execute i386 binaries')
                raise
            self.assertEqual(result.returncode, 0, f'{name} check failed at C line {result.returncode}')

    def test_build_is_reproducible_pe32_with_exact_d3d11_exports(self):
        raw1, sha1 = client_dll.build_dll()
        client_dll._build_cached.cache_clear()
        raw2, sha2 = client_dll.build_dll()
        self.assertEqual(sha1, sha2)
        self.assertEqual(raw1, raw2)
        exports, imports = _pe32_exports_and_imports(raw1)
        for name in client_dll.EXPECTED_EXPORTS:
            self.assertIn(name, exports)
        self.assertEqual(set(imports), {'kernel32.dll', 'user32.dll'})

    def test_install_uninstall_and_wine_override_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab = Path(tmp)
            (lab / 'client').mkdir()
            env = {'WINEDLLOVERRIDES': 'mscoree=d'}
            client_dll.configure_wine_environment(env, lab)
            self.assertEqual(env['WINEDLLOVERRIDES'], 'mscoree=d')

            info = client_dll.install(lab)
            self.assertTrue((lab / 'client' / 'd3d11.dll').is_file())
            self.assertTrue((lab / 'client' / 'shaders' / 'overrides').is_dir())
            for name in client_dll.SHADER_FILES:
                self.assertTrue((lab / 'client' / 'shaders' / name).is_file())
            self.assertGreater(info['size'], 4096)

            # User edits to shaders/ are preserved unless overwrite_shaders=True.
            custom = lab / 'client' / 'shaders' / 'composite.hlsl'
            custom.write_text('// custom tweak\n', encoding='utf-8')
            client_dll.install(lab, overwrite_shaders=False)
            self.assertEqual(custom.read_text(encoding='utf-8'), '// custom tweak\n')

            client_dll.configure_wine_environment(env, lab)
            self.assertEqual(env['WINEDLLOVERRIDES'], 'mscoree=d;d3d11=n,b')
            # Idempotent on repeated calls.
            client_dll.configure_wine_environment(env, lab)
            self.assertEqual(env['WINEDLLOVERRIDES'], 'mscoree=d;d3d11=n,b')

            self.assertTrue(client_dll.uninstall(lab))
            self.assertFalse((lab / 'client' / 'd3d11.dll').exists())
            self.assertFalse(client_dll.uninstall(lab))

    def test_restore_stock_executable_migrates_patched_lab(self):
        import hashlib
        import json
        from unittest import mock
        from solbreaker import client_patch

        stock_bytes = b'STOCK-WOTBLITZ-EXE-PAYLOAD'
        stock_sha = hashlib.sha256(stock_bytes).hexdigest()
        patched_bytes = b'OLD-040-PATCHED-EXE-PAYLOAD'
        patched_sha = hashlib.sha256(patched_bytes).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game = root / 'game'
            lab = root / 'lab'
            game.mkdir()
            (lab / 'client').mkdir(parents=True)
            (game / 'wotblitz.exe').write_bytes(stock_bytes)
            (lab / 'client' / 'wotblitz.exe').write_bytes(patched_bytes)
            manifest = {
                'game': str(game),
                'exe_sha256': stock_sha,
                'client_exe_sha256': patched_sha,
            }
            (lab / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')

            with mock.patch.object(client_patch, 'BUILD_SHA256', stock_sha):
                updated = client_dll.restore_stock_executable(lab, manifest)
                self.assertEqual(updated['client_exe_sha256'], stock_sha)
                self.assertEqual((lab / 'client' / 'wotblitz.exe').read_bytes(), stock_bytes)
                saved = json.loads((lab / 'manifest.json').read_text(encoding='utf-8'))
                self.assertEqual(saved['client_exe_sha256'], stock_sha)

                # Idempotent when already stock.
                again = client_dll.restore_stock_executable(lab, updated)
                self.assertEqual(again['client_exe_sha256'], stock_sha)

            # Standalone lab without game dir reverts in-place via stock_unpatch.bin.
            import struct
            standalone_manifest = {'client_exe_sha256': patched_sha}
            (lab / 'client' / 'wotblitz.exe').write_bytes(patched_bytes + b'EXTRA-SECTION')
            unpatch_table = root / 'unpatch.bin'
            unpatch_table.write_bytes(
                struct.pack('<4sIII', b'SBUP', 1, len(stock_bytes), 1)
                + struct.pack('<II', 0, len(stock_bytes))
                + stock_bytes
            )
            with (mock.patch.object(client_patch, 'BUILD_SHA256', stock_sha),
                  mock.patch.object(client_dll, 'STOCK_UNPATCH_TABLE', unpatch_table)):
                reverted = client_dll.restore_stock_executable(lab, standalone_manifest)
                self.assertEqual(reverted['client_exe_sha256'], stock_sha)
                self.assertEqual((lab / 'client' / 'wotblitz.exe').read_bytes(), stock_bytes)

            # Unrecognized executable raises StockExecutableRestoreError with ~74 MB QR hint.
            (lab / 'client' / 'wotblitz.exe').write_bytes(b'CORRUPT')
            with (mock.patch.object(client_patch, 'BUILD_SHA256', stock_sha),
                  mock.patch.object(client_dll, 'STOCK_UNPATCH_TABLE', unpatch_table)):
                with self.assertRaises(client_dll.StockExecutableRestoreError) as ctx:
                    client_dll.restore_stock_executable(lab, standalone_manifest)
                self.assertIn('74 МБ', str(ctx.exception))
                self.assertIn('QR', str(ctx.exception))

    def test_single_exe_depot_fallback_downloads_verifies_and_forbids_remember_password(self):
        import hashlib
        import json
        from unittest import mock
        from solbreaker import client_patch, steam_depot

        stock_bytes = b'STOCK-WOTBLITZ-11.22-EXE'
        stock_sha = hashlib.sha256(stock_bytes).hexdigest()

        with tempfile.TemporaryDirectory() as tmp:
            lab = Path(tmp) / 'lab'
            (lab / 'client').mkdir(parents=True)
            (lab / 'client' / 'wotblitz.exe').write_bytes(b'BROKEN')
            manifest = {'client_exe_sha256': 'deadbeef'}
            (lab / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')

            captured_cmd = []

            def fake_run(cmd):
                captured_cmd.extend(cmd)
                self.assertIn('-manifest', cmd)
                self.assertIn('-filelist', cmd)
                self.assertIn('-qr', cmd)
                self.assertNotIn('-remember-password', cmd)
                filelist = Path(cmd[cmd.index('-filelist') + 1])
                self.assertEqual(filelist.read_text(encoding='utf-8').strip(), 'wotblitz.exe')
                out_dir = Path(cmd[cmd.index('-dir') + 1])
                (out_dir / 'wotblitz.exe').write_bytes(stock_bytes)
                return 0

            with mock.patch.object(client_patch, 'BUILD_SHA256', stock_sha):
                updated = steam_depot.restore_stock_exe_from_depot(
                    lab, manifest, downloader='DepotDownloader', run_command=fake_run)
                self.assertEqual(updated['client_exe_sha256'], stock_sha)
                self.assertEqual((lab / 'client' / 'wotblitz.exe').read_bytes(), stock_bytes)

            # Hash mismatch leaves existing executable untouched.
            (lab / 'client' / 'wotblitz.exe').write_bytes(b'KEEP-ME')

            def bad_hash_run(cmd):
                out_dir = Path(cmd[cmd.index('-dir') + 1])
                (out_dir / 'wotblitz.exe').write_bytes(b'WRONG-EXE')
                return 0

            with mock.patch.object(client_patch, 'BUILD_SHA256', stock_sha):
                with self.assertRaises(ValueError):
                    steam_depot.restore_stock_exe_from_depot(
                        lab, manifest, downloader='DepotDownloader', run_command=bad_hash_run)
                self.assertEqual((lab / 'client' / 'wotblitz.exe').read_bytes(), b'KEEP-ME')
