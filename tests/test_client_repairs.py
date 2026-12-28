"""Regressions for migrating prepared clients without running the native game."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from solbreaker import client_atmosphere, client_t49_textures as t49, dvpl
from solbreaker.client_patch import BUILD_SHA256
from solbreaker.management_tasks import launch_client


def digest(data):
    return hashlib.sha256(data).hexdigest()


class ClientRepairs(unittest.TestCase):
    def test_zero_rank_results_use_an_existing_icon_without_changing_earned_marks(self):
        from solbreaker import client_ui

        source = self.root/'GunMarkLobby.yaml.dvpl'
        large = ('when gunMarkSize == eGunMarkSize.Large -> '
                 '"~res:/Gfx/UI/BattleResultsScreen/GunMarks/gunMarker_" + str(index), ""')
        small = '"~res:/Gfx/UI/CommonUIElements/icon_mark_S_" + str(index), '
        binding = ['string', 'iconPath', 'when gunMarkSize == eGunMarkSize.Small -> ' + small + large]
        components = {'UIDataLocalBindingsComponent': {'data': [binding]},
                      'UIIdentifierComponent': {'id': 'gun_mark_icon'}}
        document = {'Prototypes': [{'name': 'GunMark', 'components': components}]}
        source.write_bytes(dvpl.encode(yaml.safe_dump(document).encode()))
        patched = client_ui.patched_resource(source, client_ui.GUN_MARK)
        binding[2] = 'when gunMarkSize == eGunMarkSize.Small or index == 0 -> ' + small + large
        self.assertEqual(yaml.safe_load(dvpl.decode(patched)), document)
        source.write_bytes(patched)
        self.assertEqual(client_ui.patched_resource(source, client_ui.GUN_MARK), patched)

    def test_branding_patches_v48_and_v49_scene_tables_only(self):
        from solbreaker.client_branding import scene_patch

        source = self.root/'scene.sc2.dvpl'
        for version in (48, 49):
            header = b'SFV2' + struct.pack('<I', version)
            source.write_bytes(dvpl.encode(header + b'\x03\0abc'))
            self.assertEqual(dvpl.decode(scene_patch(source, {'abc': 'abcde'})),
                             header + b'\x05\0abcde')
        for header in (b'SFV2', b'SFV2' + struct.pack('<I', 50)):
            source.write_bytes(dvpl.encode(header))
            with self.assertRaisesRegex(ValueError, 'Unsupported SC2 scene version'):
                scene_patch(source, {'abc': 'abcde'})

    def test_standalone_battle_settings_header_routes_back_to_the_lobby(self):
        from solbreaker import client_battle_settings

        source = self.root/'Training.yaml.dvpl'
        template = {'Controls': [{'name': 'Screen', 'children': [{'path': 'Content'}]}]}
        source.write_bytes(dvpl.encode(yaml.safe_dump(template).encode()))
        standalone = yaml.safe_load(dvpl.decode(client_battle_settings.standalone_screen(source)))
        self.assertEqual(standalone['Controls'][0]['children'], [
            {'path': 'Content'},
            {'path': 'Header/menuButton', 'input': True,
             'components': {'UIInputEventComponent': {'onTouchUpInside': 'BACK_EVENT'}}},
        ])
        self.assertEqual(yaml.safe_load(dvpl.read(source)), template)

    def test_camo_upgrade_repairs_battle_aliases_and_beacon_without_overwriting_names(self):
        from solbreaker.client_ui import _fill_missing_camo_strings, STRINGS_RU, STRINGS_EN

        data = self.game/'Data'
        xml = data/'XML/item_defs/vehicles/common/camouflages.xml.dvpl'
        xml.parent.mkdir(parents=True)
        xml.write_bytes(dvpl.encode(b"""<root><camouflages>
            <skin2_is_4><userString>title</userString></skin2_is_4>
            <set_flashlights><userString>beacon</userString><description>desc</description></set_flashlights>
        </camouflages></root>"""))
        aliases = {'skin2_is_4': {'userString': '#full', 'shortUserString': '#short'}}
        (data/'camouflages.yaml.dvpl').write_bytes(dvpl.encode(yaml.safe_dump(aliases).encode()))
        for locale, old, expected in ((STRINGS_RU, 'Spark (Скин)', 'Проблесковый маячок'),
                                      (STRINGS_EN, 'Spark (Skin)', 'Flashing Beacon')):
            strings = {'title': 'IS-4', '#full': 'Original', 'beacon': old, 'desc': 'skin',
                       '#vehicle_customization:Camouflage/Universal/Skin/Descr': 'skin'}
            _fill_missing_camo_strings(self.game, strings, locale)
            self.assertEqual(strings['#short'], 'IS-4')
            self.assertEqual(strings['#full'], 'Original')
            self.assertEqual(strings['beacon'], expected)
            self.assertNotEqual(strings['desc'], 'skin')
            strings['beacon'] = 'Custom'
            _fill_missing_camo_strings(self.game, strings, locale)
            self.assertEqual(strings['beacon'], 'Custom')

    def test_chat_filter_is_disabled_only_in_the_prepared_client(self):
        from solbreaker.client_ui import install_chat_filter

        source = self.game/'Data/MessageFilters'
        (source/'V2').mkdir(parents=True)
        legacy = {'BadWords':['bad'], 'Spacious':['spaced'], 'Domains':['example.test']}
        modern = {'badwords':['bad'], 'domains':['example.test']}
        legacy_path = source/'en_messenger_oldictionary.yaml.dvpl'
        modern_path = source/'V2/en.badwords.yaml.dvpl'
        legacy_path.write_bytes(dvpl.encode(yaml.safe_dump(legacy).encode()))
        modern_path.write_bytes(dvpl.encode(yaml.safe_dump(modern).encode()))
        (self.client/'Data').rmdir()
        (self.client/'Data').symlink_to(self.game/'Data', target_is_directory=True)
        self.write_manifest(ui_overrides={'unrelated':'digest'})

        manifest = install_chat_filter(self.lab, json.loads(self.manifest.read_text()))

        self.assertEqual(manifest['chat_filter_version'], 2)
        self.assertEqual(manifest['ui_overrides']['unrelated'], 'digest')
        self.assertEqual(yaml.safe_load(dvpl.read(legacy_path)), legacy)
        self.assertEqual(yaml.safe_load(dvpl.read(modern_path)), modern)
        prepared_legacy = yaml.safe_load(dvpl.read(self.client/'Data/MessageFilters'/legacy_path.name))
        prepared_modern = yaml.safe_load(dvpl.read(self.client/'Data/MessageFilters/V2'/modern_path.name))
        self.assertEqual(prepared_legacy, {'BadWords':[], 'Spacious':[], 'Domains':['example.test']})
        self.assertEqual(prepared_modern, {'badwords':[], 'domains':['example.test']})
        self.assertIs(install_chat_filter(self.lab, manifest), manifest)

    def test_reticle_upgrade_restores_stock_sights_and_keeps_the_continuous_ring(self):
        from solbreaker import client_reticle

        legacy_overrides = {'unrelated.yaml.dvpl': 'unrelated-hash'}
        for relative in client_reticle._STOCK_RESOURCES:
            source = self.game/'Data'/relative
            prepared = self.client/'Data'/relative
            source.parent.mkdir(parents=True, exist_ok=True)
            prepared.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(dvpl.encode(relative.encode()))
            prepared.write_bytes(dvpl.encode(b'old overlay'))
            legacy_overrides[relative] = digest(prepared.read_bytes())
        self.write_manifest(reticle_ui_version=21, ui_overrides=legacy_overrides)
        result = client_reticle.install(self.lab, json.loads(self.manifest.read_text()))
        self.assertEqual(result['reticle_ui_version'], 22)
        self.assertEqual(result['ui_overrides']['unrelated.yaml.dvpl'], 'unrelated-hash')
        for relative in client_reticle._STOCK_RESOURCES:
            self.assertNotIn(relative, result['ui_overrides'])
            self.assertEqual(dvpl.read(self.client/'Data'/relative), relative.encode())
        for suffix in ('', '@2x'):
            relative = f'Gfx/Battle/HUD/aim/GunSpread{suffix}.packed.webp.dvpl'
            sprite = self.client/'Data'/relative
            expected = Path(client_reticle.__file__).with_name('assets')/f'solbreaker-spread{suffix}.packed.webp'
            self.assertEqual(dvpl.read(sprite), expected.read_bytes())
            self.assertEqual(result['ui_overrides'][relative], digest(sprite.read_bytes()))
        self.assertIs(client_reticle.install(self.lab, result), result)

    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.lab = self.root/'lab'
        self.client = self.lab/'client'
        (self.client/'Data').mkdir(parents=True)
        self.game = self.root/'game'
        self.game.mkdir()
        self.manifest = self.lab/'manifest.json'

    def write_manifest(self, **fields):
        self.manifest.write_text(json.dumps(dict(game=str(self.game), client=str(self.client),
                                                  exe_sha256=BUILD_SHA256, **fields)))

    @unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'Linux Proton wrapper')
    def test_proton_migrates_generated_launcher_and_ignores_steam_prefix(self):
        from solbreaker.client_setup import proton_script, upgrade_proton_script

        proton = self.root/'Fake Proton'
        proton.write_text("""#!/bin/bash
set -eu
test -z "${SteamAppId-}${SteamGameId-}${STEAM_COMPAT_APP_ID-}${WINEPREFIX-}"
printf '%s\\n' "$STEAM_COMPAT_DATA_PATH" "$STEAM_COMPAT_CLIENT_INSTALL_PATH" "$@" >> "$log"
""")
        proton.chmod(0o755)
        script = self.lab/'start-client.sh'
        original = """#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
export STEAM_COMPAT_DATA_PATH="$PWD/runtime/proton"
export STEAM_COMPAT_CLIENT_INSTALL_PATH=/opt/Steam
export SteamAppId=444200 SteamGameId=444200
export WINEDLLOVERRIDES="d3d11=n,b${WINEDLLOVERRIDES:+;$WINEDLLOVERRIDES}"
mkdir -p "$STEAM_COMPAT_DATA_PATH"
cd client
exec '""" + str(proton) + """' run "$PWD/wotblitz.exe"
"""
        custom = original.replace('cd client', 'cd custom')
        script.write_text(custom)
        upgrade_proton_script(script, proton)
        self.assertEqual(script.read_text(), custom)
        for suffix in ('', ' "$@"'):
            script.write_text(original.rstrip() + suffix + '\n')
            upgrade_proton_script(script, proton)
            self.assertEqual(script.read_text(), proton_script(proton))
        log = self.root/'log'
        env = dict(os.environ, SteamAppId='444200', SteamGameId='444200', STEAM_COMPAT_APP_ID='444200',
                   WINEPREFIX='/steam/pfx', STEAM_COMPAT_DATA_PATH='/steam/compatdata/444200',
                   STEAM_COMPAT_CLIENT_INSTALL_PATH='/steam', log=str(log))
        subprocess.run([script, 'my replay.wotbreplay'], check=True, env=env)
        paths = [str(self.lab/'runtime/proton'), str(self.lab/'runtime/steam')]
        self.assertEqual(log.read_text().splitlines(), [
            *paths, 'getcompatpath', str(self.client),
            *paths, 'runinprefix', str(self.client/'wotblitz.exe'), 'my replay.wotbreplay'])
        (self.lab/'runtime/proton/pfx').symlink_to(self.game, target_is_directory=True)
        self.assertNotEqual(subprocess.run([script], env=env, capture_output=True).returncode, 0)

    def test_copied_client_launches_without_the_original(self):
        from solbreaker.build_info import VERSION

        image = b'private executable'
        executable = self.client/'wotblitz.exe'
        executable.write_bytes(image)
        self.write_manifest(resource_policy='copy', version=VERSION, client_exe_sha256=digest(image))
        self.game.rmdir()
        data = self.client/'Data'
        (data/'version.txt.dvpl').write_bytes(dvpl.encode(VERSION.encode()))
        (data/'maps.yaml.dvpl').write_bytes(dvpl.encode(b'maps: {}'))
        catalog = data/'XML/item_defs/vehicles'
        (catalog/'common').mkdir(parents=True)
        (catalog/'usa').mkdir()
        (catalog/'common/nations.xml.dvpl').write_bytes(dvpl.encode(b'<nations><usa/></nations>'))
        (catalog/'usa/list.xml.dvpl').write_bytes(dvpl.encode(b'<list><tank/></list>'))
        (catalog/'usa/tank.xml.dvpl').write_bytes(dvpl.encode(b'<tank/>'))
        with (patch('solbreaker.client_patch.BUILD_SHA256', digest(image)),
              patch('solbreaker.wot_pc.required.assets_ready', return_value=True),
              patch('solbreaker.management_tasks.require_executable_idle'),
              patch('solbreaker.client_motion_blur.install_motion_blur'),
              patch('solbreaker.client_ui.install_server_name'),
              patch('solbreaker.client_tls.configure_environment'),
              patch('solbreaker.management_tasks.subprocess.call', return_value=0) as launch):
            self.assertEqual(launch_client(self.lab), 0)
            self.assertEqual(launch.call_args.kwargs['cwd'], self.lab)
            (data/'alias').symlink_to(data, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'refuses links'):
                launch_client(self.lab)

    def test_polygon_menu_serializes_without_yaml_aliases(self):
        from solbreaker.client_practice_picker import patch_menu

        root = {'components': {'UIDataLocalVarsComponent': {'data': []}}, 'children': []}
        document = {'ImportedPackages': [], 'Prototypes': [root]}
        patch_menu(document, root, [])
        events = yaml.parse(yaml.safe_dump(document))
        self.assertFalse(any(isinstance(event, yaml.AliasEvent) for event in events))

    def test_weather_maps_have_separate_client_rows_and_use_pinned_scenes(self):
        from solbreaker.map_catalog import training_map_catalog

        data = self.game/'Data'
        mines = client_atmosphere.MINES
        scene = client_atmosphere.scene_path(mines)
        row = {'id': 6, 'localName': f'{mines}/{mines}.sc2', 'avaliableInTrainingRoom': True}
        original = dvpl.encode(bytes(1024))
        resources = {
            Path('maps.yaml.dvpl'): dvpl.encode(yaml.safe_dump({'maps': {'rudniki': row}}).encode()),
            scene: original,
            scene.with_name(mines+'.scg.dvpl'): b'geometry',
            Path('Gfx/UI/BattleLoadingScreen/rudniki/BackgroundLoading.packed.webp.dvpl'): b'loading',
            Path('Gfx/UI/BattleScreenHUD/minimap/rudniki/MiniMapSmall.packed.webp.dvpl'): b'minimap',
            Path('Gfx/UI/BattleScreenHUD/minimap/rudniki/MiniMapSmall@2x.packed.webp.dvpl'): b'minimap2x',
        }
        for relative, content in resources.items():
            target = data/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        prepared = self.client/'Data'
        prepared.rmdir()
        prepared.symlink_to(data, target_is_directory=True)
        self.write_manifest()
        layout = (digest(original), 32, 150, 200, 320, 8.)
        with patch.dict(client_atmosphere.SCENES, {mines: layout}):
            manifest = client_atmosphere.install_weather_maps(self.lab, json.loads(self.manifest.read_text()))
        self.assertEqual(manifest['weather_maps_version'], 1)
        self.assertEqual(training_map_catalog(self.game), {6: 'rudniki', 101: 'rudniki_evening', 102: 'rudniki_fog'})
        maps = yaml.safe_load(dvpl.read(prepared/'maps.yaml.dvpl'))['maps']
        self.assertEqual(maps['rudniki'], row)
        self.assertEqual(maps['rudniki_evening'], dict(row, id=101, localName=f'{mines}/rudniki_evening.sc2'))
        self.assertNotEqual((prepared/scene.with_name('rudniki_evening.sc2.dvpl')).read_bytes(), original)
        self.assertEqual((prepared/scene.with_name('rudniki_fog.scg.dvpl')).read_bytes(), b'geometry')
        self.assertEqual((data/'maps.yaml.dvpl').read_bytes(), resources[Path('maps.yaml.dvpl')])
        self.assertFalse((data/scene.with_name('rudniki_evening.sc2.dvpl')).exists())

    def test_lighting_restores_originals_after_interrupted_preset_switch(self):
        maps = (client_atmosphere.MINES, '05_amigosville_am')
        original = dvpl.encode(bytes(1024))
        legacy = dvpl.encode(bytes(1023)+b'\x01')
        layout = (digest(original), 32, 150, 200, 320, 8.0)
        self.write_manifest(mines_evening_overlay=True)
        with (patch.object(client_atmosphere, 'SCENES', dict.fromkeys(maps, layout)),
              patch.object(client_atmosphere, 'SUMMER_SCENES', frozenset(maps)),
              patch.object(client_atmosphere, 'LEGACY_MINES_EVENING_SHA256',
                           digest(legacy))):
            for name in maps:
                relative = Path('Data')/client_atmosphere.scene_path(name)
                for root in (self.game, self.client):
                    (root/relative).parent.mkdir(parents=True, exist_ok=True)
                (self.game/relative).write_bytes(original)
                (self.client/relative).write_bytes(legacy if name == client_atmosphere.MINES else original)

            from solbreaker.connection import atomic_write

            def fail_after_one_scene(path, data, **kwargs):
                if path.suffix == '.dvpl' and path.stem == '05_amigosville_am.sc2':
                    raise OSError('interrupted')
                return atomic_write(path, data, **kwargs)

            with patch('solbreaker.connection.atomic_write', side_effect=fail_after_one_scene):
                with self.assertRaises(OSError):
                    client_atmosphere.apply_preset(self.lab, json.loads(self.manifest.read_text()), 'fog')
            self.assertEqual(
                (self.client/'Data'/client_atmosphere.scene_path(client_atmosphere.MINES)).read_bytes(),
                client_atmosphere.scene_preset(original, client_atmosphere.MINES, 'fog'))
            client_atmosphere.apply_preset(self.lab, json.loads(self.manifest.read_text()), 'original')
            for name in maps:
                relative = Path('Data')/client_atmosphere.scene_path(name)
                self.assertEqual((self.client/relative).read_bytes(), original)
                self.assertEqual((self.game/relative).read_bytes(), original)
            self.assertNotIn('map_lighting_overlays', json.loads(self.manifest.read_text()))
            self.assertNotIn('mines_evening_overlay', json.loads(self.manifest.read_text()))

    def test_sunset_replaces_old_overlay_and_restores_excluded_maps(self):
        mines, canyon = client_atmosphere.MINES, '25_canyon_ca'
        scene = bytearray(1024)
        struct.pack_into('<f', scene, 32, 1.)
        original = dvpl.encode(scene)
        layout = (digest(original), 32, 150, 200, 320, 8.)
        with (patch.object(client_atmosphere, 'SCENES', dict.fromkeys((mines, canyon), layout)),
              patch.object(client_atmosphere, 'SUMMER_SCENES', frozenset({mines}))):
            old = dvpl.encode(bytes(1024))
            self.write_manifest(map_lighting_overlays={name: [digest(old)] for name in (mines, canyon)})
            for name in (mines, canyon):
                relative = Path('Data')/client_atmosphere.scene_path(name)
                for root, content in ((self.game, original), (self.client, old)):
                    target = root/relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)

            client_atmosphere.apply_preset(
                self.lab, json.loads(self.manifest.read_text()), 'evening')
            mines_path = self.client/'Data'/client_atmosphere.scene_path(mines)
            canyon_path = self.client/'Data'/client_atmosphere.scene_path(canyon)
            self.assertAlmostEqual(struct.unpack_from('<f', dvpl.read(mines_path), 32)[0], .79)
            self.assertEqual(canyon_path.read_bytes(), original)
            client_atmosphere.apply_preset(
                self.lab, json.loads(self.manifest.read_text()), 'original')
            self.assertEqual(mines_path.read_bytes(), original)

    def test_bad_depot_leaves_client_untouched_and_correct_import_is_repeatable(self):
        self.write_manifest()
        source = self.root/'depot'
        source.mkdir()
        originals = {}
        raw = b'SFV2'+struct.pack('<I', 41)
        for relative in t49.TEXTURES:
            name = relative.split('.dx11.', 1)[0].encode()+b'.tex'
            raw += struct.pack('<H', len(name))+name
            original = source/Path(relative).name
            original.write_bytes(name)
            originals[relative] = digest(name)
            (self.client/t49.USA/relative).parent.mkdir(parents=True, exist_ok=True)
            (self.client/t49.USA/relative).write_bytes(b'modern atlas')
        scene = self.client/t49.SCENE
        (self.game/t49.SCENE).parent.mkdir(parents=True)
        for file in (scene, self.game/t49.SCENE):
            file.write_bytes(dvpl.encode(raw))
        original.write_bytes(b'corrupt')

        with (patch.object(t49, 'TEXTURES', originals), patch.object(t49, 'SCENE_SHA256', digest(raw)),
              patch.object(t49, 'require_executable_idle')):
            with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
                t49.restore(self.lab, source)
            self.assertEqual(dvpl.read(scene), raw)
            self.assertFalse(list(self.client.rglob('T49P_OLD*')))

            original.write_bytes(name)
            self.assertTrue(t49.restore(self.lab, source)['changed'])
            self.assertFalse(t49.restore(self.lab, source)['changed'])
            self.assertIn(b'images/T49P_OLD.tex', dvpl.read(scene))
            self.assertEqual(dvpl.read(self.game/t49.SCENE), raw)
            for relative in originals:
                self.assertEqual((self.client/t49.USA/relative).read_bytes(), b'modern atlas')
                alias = self.client/t49.USA/relative.replace('A100_T49', 'T49P_OLD')
                self.assertEqual(digest(alias.read_bytes()), originals[relative])

    def test_standalone_source_check_and_idempotent_card_patch(self):
        from solbreaker import client_bot_mode, client_ui
        from solbreaker.build_info import VERSION
        from solbreaker.management_tasks import _has_compatible_source
        import yaml

        (self.game/'Data').mkdir(parents=True, exist_ok=True)
        (self.game/'Data/version.txt.dvpl').write_bytes(dvpl.encode(VERSION.encode()))
        self.assertTrue(_has_compatible_source({'game': str(self.game)}))
        (self.game/'Data/version.txt.dvpl').write_bytes(dvpl.encode(b'11.22.0.999 release/11.22.0 WOTB_Win7'))
        self.assertFalse(_has_compatible_source({'game': str(self.game)}))

        card = {
            'Prototypes': [{
                'name': 'GameType',
                'components': {
                    'UIDataLocalBindingsComponent': {
                        'data': [
                            ['string', 'sprite', 'when mode.gameMode == eGameMode.Rating -> "~res:/Gfx/UI/Hangar/GameTypes/battle-type_rating", "~res:/Gfx/UI/Hangar/GameTypes/battle-type_regular"'],
                            ['string', 'gameModeSprite', 'when mode.gameMode == eGameMode.Rating -> "~res:/Gfx/Shared/icons/icon_game-mode_rating_colored", ""'],
                        ]
                    }
                },
                'children': [{
                    'name': 'GameTypeContent',
                    'children': [
                        {'name': 'Title', 'components': {'SizePolicy': {}, 'UITextComponent': {}},
                         'bindings': [['UITextComponent.text', 'mode.gameModeOptions.title']]},
                        {'name': 'Icon', 'children': []},
                    ],
                }],
            }]
        }
        card_path = self.root/'GameTypeSelector.yaml.dvpl'
        card_path.write_bytes(dvpl.encode(yaml.safe_dump(card, sort_keys=False).encode()))
        first = client_ui.patched_resource(card_path, client_ui.GAME_TYPE_CARD)
        card_path.write_bytes(first)
        second = client_ui.patched_resource(card_path, client_ui.GAME_TYPE_CARD)
        doc = yaml.safe_load(dvpl.decode(second))
        root = doc['Prototypes'][0]
        visible = [b for b in root['bindings'] if b[0] == 'visible']
        self.assertEqual(len(visible), 1)
        self.assertIn(client_bot_mode.CARD_SENSE, visible[0][1])
        icon = [c for c in root['children'][0]['children'] if c['name'] == 'Icon'][0]
        badges = [c for c in icon['children'] if c.get('name') == client_bot_mode.BADGE_NAME]
        self.assertEqual(len(badges), 1)
