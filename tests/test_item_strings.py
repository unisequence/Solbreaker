"""Localization of stock and modded item catalogs and battle results."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from solbreaker import client_ui, dvpl
from solbreaker.item_strings import ITEM_STRINGS, fill_item_strings
from tools.audit_item_strings import audit, missing, sense_references

CLIENT = Path(__file__).resolve().parents[1]/'runtime/sense/pilot/client'


class ItemStringTests(unittest.TestCase):
    def test_patch_repairs_missing_literal_and_blank_values_without_overriding_mods(self):
        for locale, tungsten, cheese in (('ru', 'Вольфрамовые сердечники', 'Головка сыра'),
                                        ('en', 'Tungsten Rounds', 'Wheel of Cheese')):
            relative = f'Strings/{locale}.yaml.dvpl'
            values = dict(client_ui.CONSUMABLE_STRINGS[relative])
            values.update({'#artefacts:tungstentip/name': 'artefacts:tungstentip/name',
                           '#artefacts:tungstentip/descr': ' ',
                           'provisions/headOfCheese/Name': 'provisions/headOfCheese/Name',
                           '#artefacts:railgunCharger/name': 'Custom title',
                           'provisions/fortuneMedium/Name': 'Pack translation'})
            with self.subTest(locale=locale), TemporaryDirectory() as temporary:
                path = Path(temporary)/'source.yaml.dvpl'
                path.write_bytes(dvpl.encode(yaml.safe_dump(values).encode()))
                output = client_ui.patched_strings(path, relative)
                result = yaml.load(dvpl.decode(output), Loader=client_ui._StringsLoader)
                self.assertEqual(result['#artefacts:tungstentip/name'], tungsten)
                self.assertEqual(result['provisions/headOfCheese/Name'], cheese)
                self.assertIn('очков победы' if locale == 'ru' else 'victory points',
                              result['#battle_results:Reason_BiggerScore_Tie'])
                self.assertIn('105', result['#artefacts:tungstentip/descr'])
                self.assertIn('10%', result['provisions/headOfCheese/Description'])
                self.assertIn('30%', result['#artefacts:railgunCharger/descr'])
                self.assertEqual(result['#artefacts:railgunCharger/name'], 'Custom title')
                self.assertEqual(result['provisions/fortuneMedium/Name'], 'Pack translation')
                self.assertFalse(missing(result, ITEM_STRINGS))
                self.assertFalse(missing(result, (k for k in sense_references()
                                                   if k.startswith(('#solbreaker:', 'Local/')))))
                self.assertFalse(fill_item_strings(result, locale))

    def test_launch_repairs_old_pack_backup_even_after_bindings_upgrade(self):
        from solbreaker import client_motion_blur as hud
        from solbreaker.packs import build_pack, install_pack, uninstall_pack

        lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        data = lab/'client/Data'
        (data/'Strings').mkdir(parents=True)
        for language in ('ru', 'en'):
            (data/f'Strings/{language}.yaml.dvpl').write_bytes(dvpl.encode(b'"other": "keep"\n'))
        # Isolate the Strings phase from the unrelated shader and HUD assets.
        for name, file in (('motion_blur_shader', hud.SHADER), ('battle_framebuffer', hud.BATTLE),
                           ('graphics_slider', hud.GRAPHICS), ('supply_consumables', hud.CONSUMABLES),
                           ('battle_hud_anchors', hud.HUD_LAYER)):
            (data/file).parent.mkdir(exist_ok=True, parents=True)
            (data/file).touch()
            self.enterContext(patch.object(hud, name, side_effect=lambda content: content))
        self.enterContext(patch.object(hud, '_install_recovery_art'))
        self.enterContext(patch('solbreaker.client_boss_supply.install'))
        key = '#artefacts:tungstentip/name'
        path = data/client_ui.STRINGS_RU
        original = path.read_bytes()
        pack = build_pack(lab/'custom.sbpack', pack_id='custom', name='Custom', version='1.0',
                          scope='client', strings={'Data/'+client_ui.STRINGS_RU: {key: 'Мой перевод'}})
        install_pack(lab, pack)
        manifest = {'game': str(lab/'client'), 'sandbox_bindings_version': client_ui.SANDBOX_BINDINGS_VERSION}
        hud.install_motion_blur(lab, manifest, copied=True)
        self.assertEqual(yaml.safe_load(dvpl.read(path))[key], 'Мой перевод')
        uninstall_pack(lab, 'custom')
        self.assertEqual(path.read_bytes(), original)
        hud.install_motion_blur(lab, json.loads((lab/'manifest.json').read_text()), copied=True)
        repaired = yaml.safe_load(dvpl.read(path))
        self.assertEqual(repaired[key], 'Вольфрамовые сердечники')
        self.assertEqual(repaired['other'], 'keep')
        self.assertFalse(missing(repaired, ITEM_STRINGS))

    @unittest.skipUnless(CLIENT.is_dir(), 'pilot client not present')
    def test_all_installed_xml_item_and_mode_keys_resolve_after_patch(self):
        report = audit(CLIENT)
        self.assertGreaterEqual(report['xml_references'], 471)
        self.assertGreaterEqual(report['xml_keys'], 297)
        for locale, row in report['locales'].items():
            with self.subTest(locale=locale):
                self.assertEqual(row['patched_missing'], [])
