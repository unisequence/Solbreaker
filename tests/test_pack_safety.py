"""Use only small private fixtures for pack path, size and rollback tests."""
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from solbreaker import dvpl, packs


class PackSafetyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.lab = self.root/'lab'
        self.data = self.lab/'client/Data'
        self.data.mkdir(parents=True)
        self.archive = self.root/'pack.sbpack'
        self.storage = self.lab/'private/packs'

    def build(self, **kw):
        return packs.build_pack(self.archive, pack_id='safe', name='Test', **kw)

    def test_rejects_bad_names_even_when_not_declared(self):
        for name in ('../outside', '/abs', 'Data//a', 'Data/AUX.cfg', 'Data/a:stream',
                     'Data/one./file', 'Data/a\\b', 'Data/Test', 'Data/test/child'):
            self.build(files={'Data/test': b'ok'})
            with ZipFile(self.archive, 'a') as bundle:
                member = ZipInfo(name)
                # Windows normalizes backslashes in ZipInfo.__init__. Keep the
                # exact on-disk fixture identical on both platforms.
                member.filename = name
                bundle.writestr(member, b'x')
            with self.subTest(name=name), self.assertRaises(packs.PackError):
                packs.install_pack(self.lab, self.archive)
            self.assertEqual(list(self.data.iterdir()), [])
        with self.assertRaises(packs.PackError):
            packs.build_pack(self.archive, pack_id='nul', name='Test')

    def test_rejects_special_files_and_reparse_attributes(self):
        for mode, flags in ((stat.S_IFLNK, 0), (stat.S_IFIFO, 0), (stat.S_IFREG, 0x400)):
            self.build()
            with ZipFile(self.archive, 'a') as bundle:
                member = ZipInfo('Data/extra')
                member.external_attr = (mode << 16) | flags
                bundle.writestr(member, b'x')
            with self.assertRaises(packs.PackError):
                packs.inspect_pack(self.archive)

    def test_limits_apply_to_manifest_and_undeclared_content(self):
        self.build(extra_entries={'extra': bytes(300)})
        for limit in ('MAX_ARCHIVE', 'MAX_ENTRIES', 'MAX_MANIFEST', 'MAX_UNPACKED', 'MAX_MEMBER'):
            with self.subTest(limit=limit), patch.object(packs, limit, 1), self.assertRaises(packs.PackError):
                packs.install_pack(self.lab, self.archive)
            self.assertFalse((self.storage/'installed.json').exists())

    def test_directory_entry_budget_precedes_zipinfo_allocation(self):
        self.build(extra_entries={'extra': b'a'})
        with (patch.object(packs, 'MAX_ENTRIES', 1),
              patch.object(ZipFile, '__init__', side_effect=AssertionError('opened early')),
              self.assertRaises(packs.PackError)):
            packs.inspect_pack(self.archive)

    def test_pack_with_comment_and_streamed_entry_remains_readable(self):
        self.build()
        with ZipFile(self.archive, 'a') as bundle:
            bundle.comment = b'QA pack'
            with bundle.open('auxiliary.txt', 'w', force_zip64=True) as entry:
                entry.write(b'ok')
        self.assertEqual(packs.inspect_pack(self.archive)['id'], 'safe')

    @unittest.skipIf(os.name == 'nt', 'requires unprivileged symlinks')
    def test_rejects_external_targets_and_storage(self):
        self.build(files={'Data/other/keep': b'changed'})
        private = self.root/'private-data'
        private.mkdir()
        (private/'keep').write_bytes(b'old')
        for link in (self.storage/'archives', self.storage/'backups', self.data/'other'):
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(private, target_is_directory=True)
            with self.subTest(link=link), self.assertRaises(packs.PackError):
                packs.install_pack(self.lab, self.archive)
            link.unlink()
            self.assertEqual([x.name for x in private.iterdir()], ['keep'])
            self.assertEqual((private/'keep').read_bytes(), b'old')

    @unittest.skipIf(os.name == 'nt', 'requires unprivileged symlinks')
    def test_prepared_mapping_is_broken_locally_and_original_is_unchanged(self):
        source = self.root/'game'
        folder = source/'Data/Strings'
        folder.mkdir(parents=True)
        stock = folder/'ru.yaml.dvpl'
        stock.write_bytes(dvpl.encode(b'"old": "text"\n'))
        (self.data/'Strings').symlink_to(folder, target_is_directory=True)
        (self.lab/'manifest.json').write_text(json.dumps(dict(
            game=str(source), client=str(self.lab/'client'), resource_policy='links')))
        path = 'Data/Strings/ru.yaml.dvpl'
        self.build(strings={path: {'line': 'quoted "value"\nnext line'}})
        packs.install_pack(self.lab, self.archive)
        self.assertIn(b'\\nnext line', dvpl.read(self.lab/'client'/path))
        self.assertEqual(dvpl.read(stock), b'"old": "text"\n')
        packs.uninstall_pack(self.lab, 'safe')
        self.assertEqual((self.lab/'client'/path).read_bytes(), stock.read_bytes())

    def test_bad_installed_record_cannot_redirect_uninstall(self):
        self.build(files={'Data/one': b'one'})
        packs.install_pack(self.lab, self.archive)
        path = self.storage/'installed.json'
        state = json.loads(path.read_text())
        state['packs'][0]['created_files'].append('../outside')
        path.write_text(json.dumps(state))
        with self.assertRaises(packs.PackError):
            packs.uninstall_pack(self.lab, 'safe')
        self.assertEqual((self.data/'one').read_bytes(), b'one')
        path.write_bytes(b'{')
        with self.assertRaises(packs.PackError):
            packs.list_packs(self.lab)

    def test_bad_xml_rolls_back_previous_writes(self):
        (self.data/'list.xml').write_bytes(b'<root/>')
        self.build(files={'Data/one': b'changed'},
                   xml_patches=[dict(target='Data/list.xml', tag='bad', xml='<broken>')])
        with self.assertRaises(packs.PackError):
            packs.install_pack(self.lab, self.archive)
        self.assertFalse((self.data/'one').exists())
        self.assertEqual((self.data/'list.xml').read_bytes(), b'<root/>')
        self.assertEqual(packs.list_packs(self.lab), [])

    def test_failed_upgrade_leaves_original_pack_and_install_order_intact(self):
        (self.data/'one').write_bytes(b'stock')
        (self.data/'list.xml').write_bytes(b'<root/>')
        self.build(files={'Data/one': b'v1', 'Data/two': b'new'})
        packs.install_pack(self.lab, self.archive)
        overlay = packs.build_pack(self.root/'cover.sbpack', pack_id='cover', name='Cover',
                                   files={'Data/one': b'overlaid', 'Data/two': b'other'})
        packs.install_pack(self.lab, overlay)
        def contents():
            return {p.relative_to(self.lab): p.read_bytes() for p in self.lab.rglob('*') if p.is_file()}
        before = contents()
        self.build(files={'Data/one': b'v2'}, xml_patches=[dict(
            target='Data/list.xml', parent='absent', tag='bad', xml='<bad/>')])
        with self.assertRaises(packs.PackError):
            packs.install_pack(self.lab, self.archive)
        self.assertEqual(contents(), before)
        self.build(files={'Data/one': b'v2'})
        with patch.object(packs, '_save_state', side_effect=OSError('out of space')):
            with self.assertRaises(OSError):
                packs.install_pack(self.lab, self.archive)
        self.assertEqual(contents(), before)
        packs.install_pack(self.lab, self.archive)
        self.assertEqual([p['id'] for p in packs.list_packs(self.lab)], ['safe', 'cover'])
        self.assertEqual((self.data/'one').read_bytes(), b'overlaid')
        packs.uninstall_pack(self.lab, 'cover')
        self.assertEqual((self.data/'one').read_bytes(), b'v2')
        self.assertFalse((self.data/'two').exists())
        packs.uninstall_pack(self.lab, 'safe')
        self.assertEqual((self.data/'one').read_bytes(), b'stock')

    def test_shared_added_file_is_gone_after_last_overlay_is_removed(self):
        self.build(files={'Data/extra': b'primary'})
        packs.install_pack(self.lab, self.archive)
        overlay = packs.build_pack(self.root/'cover.sbpack', pack_id='cover', name='Cover',
                                   files={'Data/extra': b'other'})
        packs.install_pack(self.lab, overlay)
        packs.uninstall_pack(self.lab, 'safe')
        self.assertEqual((self.data/'extra').read_bytes(), b'other')
        packs.uninstall_pack(self.lab, 'cover')
        self.assertFalse((self.data/'extra').exists())
