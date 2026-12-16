"""Install the opt-in camera blur shader in an idle prepared client."""
import hashlib
import json
import math
from pathlib import Path

import yaml

from . import dvpl
from .client_battle_settings import STRINGS, _walk, patch_boss_screen
from .client_sense_hud import (
    RECOVERY_ART,
    RECOVERY_ATLAS,
    RECOVERY_KEY,
    SUPPLIER_KEY,
    SUPPLY_HP_ANCHOR,
    SUPPLY_STATS_ANCHOR,
    _install_recovery_art,
    _lobby_vote_hud,
    _range_ability_hud,
    _recovery_warning_hud,
    _sense_draw_hud,
    _supplier_badge,
    _supplier_team_hud,
    _supply_bonus_icon,
    _supply_pulse_hud,
    supply_consumables,
    battle_hud_anchors,
)

SHADER = Path('Materials/Shaders/2d/scene-blit-fp.sl.dvpl')
SHADER_SHA256 = '42f1c765ab13bf23d1ba8ab598dc70cd6916e5b08acb99943cc89a25d0a8d5e8'
GRAPHICS = Path('UI/Screens/Options/GraphicsOptions/GraphicsOptionsPage.yaml.dvpl')
BATTLE = Path('UI/Screens3/Battle/BattleScreen.yaml.dvpl')
HUD_LAYER = Path('UI/Screens/Battle/HUDLayer.yaml.dvpl')
CONSUMABLES = Path('UI/Screens/Battle/ConsumablesPanel.yaml.dvpl')
RECEIPT = 'motion_blur_shader_sha256'
LABEL_KEY = '#solbreaker:MotionBlur'


def battle_framebuffer(source):
    from .client_practice_picker import patch_quick_hud
    from .client_time_stop import patch_hud

    document = yaml.safe_load(dvpl.decode(source))
    root, = document['Prototypes']
    names = {node.get('name') for node in root['children']}
    heat_hud = _autocannon_hud()
    old_heat = next((node for node in root['children'] if node.get('name') == heat_hud['name']), None)
    if old_heat != heat_hud:
        if old_heat is not None:
            root['children'].remove(old_heat)
        root['children'].insert(-1, heat_hud)
    magazine = _magazine_hud()
    old_magazine = next((node for node in root['children'] if node.get('name') == magazine['name']), None)
    if old_magazine != magazine:
        if old_magazine is not None:
            root['children'].remove(old_magazine)
        root['children'].insert(-1, magazine)
    vote_hud = _lobby_vote_hud()
    old_vote = next((node for node in root['children'] if node.get('name') == 'SolSenseVote'), None)
    if old_vote != vote_hud:
        if old_vote is not None:
            root['children'].remove(old_vote)
        root['children'].insert(-1, vote_hud)
    draw_hud = _sense_draw_hud()
    old_draw = next((node for node in root['children'] if node.get('name') == 'SolSenseDraw'), None)
    if old_draw != draw_hud:
        if old_draw is not None:
            root['children'].remove(old_draw)
        root['children'].insert(-1, draw_hud)
    passive_hud = _range_ability_hud(passive=True)
    old_passives = next((node for node in root['children'] if node.get('name') == 'SolSensePassives'), None)
    if old_passives != passive_hud:
        if old_passives is not None:
            root['children'].remove(old_passives)
        root['children'].insert(-1, passive_hud)
    hydro_hud = _hydro_hud()
    old_hydro = next((node for node in root['children'] if node.get('name') == 'SolHydroHUD'), None)
    if old_hydro != hydro_hud:
        if old_hydro is not None:
            root['children'].remove(old_hydro)
        root['children'].insert(-1, hydro_hud)
    if 'SolAimTime' in names:
        picker = next((node for node in root['children'] if node.get('name') == 'SolBossPicker'), {})
        supplier = next((node for node in _walk(picker) if node.get('name') == 'Role6'), None)
        badge = next((node for node in root['children'] if node.get('name') == 'SolSupplierBadge'), None)
        badge_current = badge == _supplier_badge()
        ability_hud = next((node for node in root['children'] if node.get('name') == 'SolRangeAbilities'), None)
        bonus_current = ability_hud == _range_ability_hud()
        salvo_hud = next((node for node in root['children'] if node.get('name') == 'SolSalvoArc'), None)
        salvo_current = salvo_hud == _salvo_arc_hud()
        if supplier is not None:
            quick_changed = patch_quick_hud(document, root)
            artwork, = (node['components']['Background'] for node in supplier['children']
                        if node.get('path', '').endswith('/icon'))
            artwork_current = artwork['sprite'] == '~res:/SolbreakerSupply/role'
            if (not quick_changed and artwork_current and badge_current and bonus_current and salvo_current
                    and old_passives == passive_hud
                    and old_vote == vote_hud and old_draw == draw_hud and old_heat == heat_hud
                    and old_magazine == magazine and old_hydro == hydro_hud
                    and {'SolAutoRecovery', 'SolSupplyPulses', 'SolSupplierTeam', 'SolSalvoArc'} <= names):
                return source
            artwork['sprite'] = '~res:/SolbreakerSupply/role'
            if ability_hud is None:
                root['children'].insert(-1, _range_ability_hud())
            elif not bonus_current:
                ability_hud.update(_range_ability_hud())
        else:
            root['children'][:] = [node for node in root['children']
                                   if node.get('name') not in ('SolBossPicker', 'SolRangeAbilities')]
            patch_boss_screen(document)
            patch_quick_hud(document, root)
            root['children'].insert(-1, _range_ability_hud())
        if 'SolAutoRecovery' not in names:
            root['children'].insert(-1, _recovery_warning_hud())
        if not badge_current:
            root['children'][:] = [node for node in root['children'] if node.get('name') != 'SolSupplierBadge']
            root['children'].insert(-1, _supplier_badge())
        if 'SolSupplyPulses' not in names:
            root['children'].insert(-1, _supply_pulse_hud())
        if 'SolSupplierTeam' not in names:
            root['children'].insert(-1, _supplier_team_hud())
        if not salvo_current:
            root['children'][:] = [node for node in root['children'] if node.get('name') != 'SolSalvoArc']
            root['children'].insert(-1, _salvo_arc_hud())
        return dvpl.encode(yaml.safe_dump(document, sort_keys=False).encode())
    patch_boss_screen(document)
    patch_quick_hud(document, root)
    patch_hud(root)
    root['children'].insert(-1, _range_ability_hud())
    root['children'].insert(-1, _recovery_warning_hud())
    root['children'].insert(-1, _supplier_badge())
    root['children'].insert(-1, _supply_pulse_hud())
    root['children'].insert(-1, _supplier_team_hud())
    root['children'].insert(-1, _salvo_arc_hud())
    root['children'].insert(-1, {
        'class': 'UIStaticText', 'name': 'SolAimTime', 'input': False, 'visible': False,
        'size': [64., 26.],
        'components': {
            'Anchor': {'hCenterAnchorEnabled': True, 'vCenterAnchorEnabled': True, 'vCenterAnchor': -104.},
            'UITextComponent': {
                'text': '0.0', 'fontPath': '~res:/Fonts/WarHeliosCondCBold.ttf', 'fontSize': 16.,
                'align': ['HCENTER', 'VCENTER'], 'color': [.12, .12, .12, .94],
                'shadowColor': [1., 1., 1., .6], 'shadowOffset': [0., -1.],
            },
        },
    })
    scene, = (node for node in _walk(root) if node.get('class') == 'UI3DView' and node.get('name') == 'Scene')
    scene['components'].setdefault('SceneComponent', {})['drawToFramebuffer'] = True
    return dvpl.encode(yaml.safe_dump(document, sort_keys=False).encode())


def _autocannon_hud():
    size = 240.
    radius = 111.
    step = 76. / 40
    length = 2 * radius * math.sin(math.radians(step / 2)) + .15

    def segment(index, thickness, color):
        angle = 6. - (index + .5) * step
        radians = math.radians(angle)
        return {
            'class': 'UIControl', 'name': f'Segment{index:02d}', 'input': False,
            'position': [round(size / 2 + radius * math.cos(radians) - .5 * length * math.sin(radians), 3),
                         round(size / 2 + radius * math.sin(radians) + .5 * length * math.cos(radians), 3)],
            'size': [round(length, 3), thickness], 'pivot': [1., .5], 'angle': angle + 90.,
            'components': {'Background': {'drawType': 'DRAW_FILL', 'color': list(color)}},
        }

    def fill(name, color):
        return {'class': 'UIControl', 'name': name, 'input': False, 'visible': False,
                'children': [dict(segment(i, 4., color), visible=False) for i in range(40)]}

    return {
        'class': 'UIControl', 'name': 'SolAutocannonHeat', 'input': False, 'visible': False,
        'size': [size, size],
        'components': {'Anchor': {'hCenterAnchorEnabled': True, 'vCenterAnchorEnabled': True}},
        'children': [
            {'class': 'UIControl', 'name': 'Background', 'input': False,
             'children': [segment(i, 6., [.13, .14, .16, .88]) for i in range(40)]},
            fill('Warm', [1., .63, .22, 1.]),
            fill('Locked', [1., .25, .17, 1.]),
        ],
    }


def _hydro_hud():
    """Translucent siege/hydropneumatic brackets & pitch degree readouts flanking the reticle."""
    w, h = 320., 160.

    def _brackets(name, color):
        # Left & right translucent vertical arcs with top/bottom/center ticks
        items = []
        for side, bx in (('L', 18.), ('R', w - 20.)):
            # Main vertical bar
            items.append({
                'class': 'UIControl', 'name': f'{side}Bar', 'input': False,
                'position': [bx, 24.], 'size': [2., h - 48.],
                'components': {'Background': {'drawType': 'DRAW_FILL', 'color': list(color)}},
            })
            # Top, center (0 deg), and bottom horizontal ticks pointing inward
            tick_x = bx if side == 'L' else bx - 8.
            center_x = bx if side == 'L' else bx - 5.
            for tname, ty, tx, tw in (
                ('Top', 24., tick_x, 10.),
                ('Mid', h / 2. - 1., center_x, 7.),
                ('Bot', h - 26., tick_x, 10.),
            ):
                items.append({
                    'class': 'UIControl', 'name': f'{side}{tname}', 'input': False,
                    'position': [tx, ty], 'size': [tw, 2.],
                    'components': {'Background': {'drawType': 'DRAW_FILL', 'color': list(color)}},
                })
        return {'class': 'UIControl', 'name': name, 'input': False, 'visible': False, 'children': items}

    def _deg_label(name, x, align):
        return {
            'class': 'UIStaticText', 'name': name, 'input': False,
            'position': [x, h / 2. - 28.], 'size': [46., 22.],
            'components': {'UITextComponent': {
                'text': '0°', 'fontPath': '~res:/Fonts/WarHeliosCondCBold.ttf', 'fontSize': 14.,
                'align': [align, 'VCENTER'], 'color': [.84, .98, .92, .88],
                'shadowColor': [.06, .08, .10, .82], 'shadowOffset': [0., 1.],
            }},
        }

    return {
        'class': 'UIControl', 'name': 'SolHydroHUD', 'input': False, 'visible': False,
        'size': [w, h],
        'components': {'Anchor': {'hCenterAnchorEnabled': True, 'vCenterAnchorEnabled': True}},
        'children': [
            _brackets('Active', [.36, .92, .68, .58]),
            _brackets('Idle', [.76, .80, .84, .24]),
            _deg_label('LeftDeg', -34., 'RIGHT'),
            _deg_label('RightDeg', w - 12., 'LEFT'),
        ],
    }


def _magazine_hud():
    return {
        'class': 'UIControl', 'name': 'SolMagazine', 'input': False, 'visible': False,
        'size': [56., 22.],
        'components': {'Anchor': {'hCenterAnchorEnabled': True, 'hCenterAnchor': -92.,
                                  'vCenterAnchorEnabled': True, 'vCenterAnchor': 76.}},
        'children': [
            {'class': 'UIControl', 'name': 'Track', 'input': False,
             'position': [0., 17.], 'size': [56., 5.],
             'components': {'Background': {'drawType': 'DRAW_FILL', 'color': [.13, .14, .16, .86]}},
             'children': [
                 {'class': 'UIControl', 'name': 'Fill', 'input': False,
                  'position': [1., 1.], 'size': [54., 3.],
                  'components': {'Background': {'drawType': 'DRAW_FILL', 'color': [.73, .90, .43, 1.]}}},
             ]},
            {'class': 'UIStaticText', 'name': 'Count', 'input': False, 'size': [56., 16.],
             'components': {'UITextComponent': {
                 'text': '0', 'fontPath': '~res:/Fonts/WarHeliosCondCBold.ttf', 'fontSize': 15.,
                 'align': ['HCENTER', 'VCENTER'], 'color': [.95, .96, .91, 1.],
                 'shadowColor': [.10, .11, .13, 1.], 'shadowOffset': [0., 1.],
             }}},
        ],
    }


def _salvo_arc_hud():
    """Right-of-reticle twin-barrel salvo charge arc using native Tungsten Rounds sprites."""
    steps = []
    for idx in range(55):
        # 55 clipped 2px bands stacked bottom-to-top covering the 110px lower-right arc smoothly.
        band_y = (54 - idx) * 2.0
        steps.append({
            'class': 'UIControl',
            'name': f'Step{idx}',
            'position': [110.0, 110.0 + band_y],
            'size': [110.0, 2.0],
            'visible': False,
            'input': False,
            'components': {'ClipContent': {}},
            'children': [{
                'class': 'UIControl',
                'name': 'Line',
                'position': [0.0, -band_y],
                'size': [110.0, 110.0],
                'input': False,
                'components': {
                    'Background': {
                        'drawType': 'DRAW_SCALE_TO_RECT',
                        'sprite': '~res:/Gfx/Battle/HUD/aim/polish-consumable/bg_progress-line',
                        'color': [1.0, 0.45, 0.12, 0.95],
                    },
                },
            }],
        })
    return {
        'class': 'UIControl',
        'name': 'SolSalvoArc',
        'size': [220.0, 220.0],
        'visible': False,
        'input': False,
        'components': {
            'Anchor': {'hCenterAnchorEnabled': True, 'vCenterAnchorEnabled': True},
        },
        'children': [
            {
                'class': 'UIControl',
                'name': 'Bg',
                'position': [110.0, 110.0],
                'size': [110.0, 110.0],
                'input': False,
                'components': {
                    'Background': {
                        'drawType': 'DRAW_SCALE_TO_RECT',
                        'sprite': '~res:/Gfx/Battle/HUD/aim/polish-consumable/bg_default',
                        'color': [1.0, 1.0, 1.0, 0.75],
                    },
                },
            },
            *steps,
        ],
    }


def motion_blur_shader(source):
    shader = dvpl.decode(source)
    if hashlib.sha256(shader).hexdigest() != SHADER_SHA256:
        raise ValueError('Motion blur requires the pinned scene compositing shader')
    # The shader source ships as a small insertion. The stock shader and all
    # includes are read from the player's installation.
    shader = shader.replace(b'\r\n', b'\n')
    shader = shader.replace(b'uniform sampler2D tex;', b'''uniform sampler2D tex;
[material][a] property float4 solbreakerCameraBlur = float4(0.0, 0.0, 0.0, 0.0);
[material][a] property float4 solbreakerTemporalGlitch = float4(0.0, 0.0, 0.0, 0.0);''')
    shader = shader.replace(b'#if COLOR_GRADING\n    half3 graded', b'''    float2 travel = solbreakerCameraBlur.xy;
    if (dot(travel, travel) > 0.00000000125)
    {
        float2 uv = input.uv;
        float4 trail =
            tex2D(tex, clamp(uv + travel * 0.25, 0.0, 1.0)) +
            tex2D(tex, clamp(uv + travel * 0.50, 0.0, 1.0)) +
            tex2D(tex, clamp(uv + travel * 0.75, 0.0, 1.0)) +
            tex2D(tex, clamp(uv + travel, 0.0, 1.0));
        output.color.rgb = output.color.rgb * 0.28 + trail.rgb * 0.18;
    }
    float temporal = solbreakerCameraBlur.z;
    if (temporal > 0.0001)
    {
        float brightness = dot(output.color.rgb, float3(0.2126, 0.7152, 0.0722));
        float3 stillFrame = brightness * float3(0.77, 0.98, 1.12);
        float2 centered = input.uv * 2.0 - float2(1.0, 1.0);
        float rim = smoothstep(0.32, 1.42, dot(centered, centered));
        output.color.rgb = lerp(output.color.rgb, stillFrame, temporal)
                         + float3(0.10, 0.35, 0.44) * rim * solbreakerCameraBlur.w;
    }

    float radius = solbreakerTemporalGlitch.z;
    if (radius > 0.0001)
    {
        float phase = abs(solbreakerTemporalGlitch.w);
        float attack = smoothstep(0.0, 0.18, phase);
        float decay = 1.0 - smoothstep(0.18, 1.0, phase);
        float envelope = solbreakerTemporalGlitch.w < 0.0 ? decay * decay : attack * decay;
        float2 local = (input.uv - solbreakerTemporalGlitch.xy) / radius;
        local.y *= 1.65;
        float mask = 1.0 - smoothstep(0.15, 1.0, dot(local, local));
        if (mask > 0.0)
        {
            float row = local.y * 5.0 + floor(phase * 6.0) * 0.67;
            float stripe = step(0.54, row - floor(row));
            float split = min(0.009, radius * 0.11) * envelope * (0.4 + 0.6 * stripe);
            float2 shift = float2(split * (2.0 * stripe - 1.0), 0.0);
            float3 left = tex2D(tex, clamp(input.uv - shift, 0.0, 1.0)).rgb;
            float3 right = tex2D(tex, clamp(input.uv + shift, 0.0, 1.0)).rgb;
            float3 channels = float3(left.r, right.g, right.b);
            float3 color = lerp(float3(0.31, 0.04, 0.18), float3(0.02, 0.21, 0.31), stripe);
            output.color.rgb = lerp(output.color.rgb, channels + color, mask * envelope * 0.64);
        }
    }

#if COLOR_GRADING
    half3 graded''')
    return dvpl.encode(shader)


def graphics_slider(source):
    document = yaml.safe_load(dvpl.decode(source))
    root, = document['Prototypes']
    rows, = (node for node in _walk(root) if node.get('name') == 'scrollContainerControl')
    if any(row.get('name') == 'SolbreakerMotionBlur' for row in rows['children']):
        return source
    document['ImportedPackages'].append('~res:/UI/Screens/Common/Slider.yaml')
    rows['children'].insert(1, {
        'prototype': 'OptionEditor/EditorRow', 'name': 'SolbreakerMotionBlur',
        'children': [
            {'path': 'Background/NameAndDescription/Name', 'components': {'UITextComponent': {
                'text': LABEL_KEY}}},
            {'path': 'Background/Editor', 'children': [
                {'prototype': 'Slider/Slider', 'name': 'SolbreakerBlurSlider', 'size': [400., 64.],
                 'input': True, 'components': {'Anchor': {'vCenterAnchorEnabled': True}},
                 'children': [
                     {'class': 'UIStaticText', 'name': 'SolbreakerBlurPercent', 'input': False,
                      'size': [70., 64.], 'classes': 'header4 text-color-white',
                      'components': {
                          'Anchor': {'rightAnchorEnabled': True, 'rightAnchor': -90., 'vCenterAnchorEnabled': True},
                          'UITextComponent': {'text': '0%', 'align': ['RIGHT', 'VCENTER']},
                          'StyleSheet': {'styles': '~res:/UI/Screens/Fonts.yaml'}}},
                 ]},
            ], 'components': {'SizePolicy': {'horizontalPolicy': 'FixedSize', 'horizontalValue': 490.}}},
        ],
    })
    return dvpl.encode(yaml.safe_dump(document, sort_keys=False, allow_unicode=True).encode())


def install_motion_blur(lab, manifest, *, copied=False):
    from .client_boss_supply import install as install_supply
    from .client_practice_picker import STRINGS as PICKER_STRINGS
    from .client_ui import STRINGS_EN, STRINGS_RU, _StringsLoader, _local_labels, local_directory
    from .connection import atomic_write

    previous = manifest.get(RECEIPT)
    source = lab/'client' if copied else Path(manifest.get('source_game', manifest['game'])).resolve(strict=True)
    data = lab/'client/Data'
    local_directory(data, source)
    changes = {}
    overrides = dict(manifest.get('ui_overrides', {}))
    for relative, patch in ((SHADER, motion_blur_shader), (BATTLE, battle_framebuffer),
                            (GRAPHICS, graphics_slider), (CONSUMABLES, supply_consumables),
                            (HUD_LAYER, battle_hud_anchors)):
        original = (source/'Data'/relative).read_bytes()
        recorded = previous if isinstance(previous, str) and relative == SHADER else (
            previous.get(relative.as_posix()) if isinstance(previous, dict) else None)
        modified = (original if copied and relative == SHADER
                    and hashlib.sha256(original).hexdigest() == recorded else patch(original))
        parent = data
        for name in relative.parts[:-1]:
            parent /= name
            local_directory(parent, source)
            if parent.resolve(strict=True) != parent:
                raise ValueError('Motion blur requires private client directories')
        target = lab/'client/Data'/relative
        current = target.read_bytes()
        if current not in (original, modified) and hashlib.sha256(current).hexdigest() not in (recorded, overrides.get(relative.as_posix())):
            raise ValueError('A motion blur resource already has a different local modification')
        changes[relative] = (target, current, modified)
    _install_recovery_art(data)
    install_supply(data, source)
    manifest_path = lab/'manifest.json'
    manifest = dict(manifest)
    receipts = {key.as_posix(): hashlib.sha256(row[2]).hexdigest()
                for key, row in changes.items()}
    if BATTLE.as_posix() in overrides:
        overrides[BATTLE.as_posix()] = receipts[BATTLE.as_posix()]
    for relative, locale, labels in (
        (STRINGS_EN, 'en', {SUPPLIER_KEY: 'Quartermaster', LABEL_KEY: 'MOTION BLUR', RECOVERY_KEY: 'Auto-righting'}),
        (STRINGS_RU, 'ru', {SUPPLIER_KEY: 'Снабженец', LABEL_KEY: 'РАЗМЫТИЕ В ДВИЖЕНИИ', RECOVERY_KEY: 'Автопереворот'}),
    ):
        # Standalone upgrades refresh these strings without rebuilding the battle settings UI.
        labels['#solbreaker:TimeStop/Name'] = 'Остановка времени' if locale == 'ru' else 'Time Stop'
        for name, english, russian in (
            ('HealingAura', 'Restoration Zone', 'Зона восстановления'),
            ('SupplyAura', 'Inspiration', 'Воодушевление'),
            ('BossBoost', 'Boss Tech Amplifier', 'Усилитель босса'),
            ('BomberBoost', 'Bomber Tech Amplifier', 'Усилитель бомбардира'),
            ('CatalystBoost', 'Catalyst Tech Amplifier', 'Усилитель катализатора'),
        ):
            labels[f'#solbreaker:Sense/{name}'] = russian if locale == 'ru' else english
        labels.update({f'Local/BattleSettings/{key}': value for key, value in STRINGS[locale].items()
                       if key.startswith('BossRole6Value2L')})
        labels.update({
            'Local/Sense/VotePrompt': 'Заедь в зону выбранной карты' if locale == 'ru' else 'Drive into a zone to vote for its map',
            'Local/Sense/Votes': 'Голоса' if locale == 'ru' else 'Votes',
            'Local/Sense/VoteWinner': 'Выбрана' if locale == 'ru' else 'Selected',
            '#artefacts:respawn_moonwalk/name': 'Маскировка при возрождении' if locale == 'ru' else 'Respawn Cloak',
            'provisions/fortuneMedium/Name': 'Удача I' if locale == 'ru' else 'Fortune I',
            'provisions/fortuneStrong/Name': 'Удача II' if locale == 'ru' else 'Fortune II',
        })
        local_labels = _local_labels(relative)
        for key in (*PICKER_STRINGS, 'Spawn', 'Full', 'Picked', 'NoTank'):
            labels[f'Local/Sb{key}'] = local_labels[f'Local/Sb{key}']
        for key in (
            'Local/Sense/PortableProblems/Name', 'Local/Sense/Draw/Description/248',
            'Local/Sense/Fish/Name', 'Local/Sense/Draw/Description/247',
            'Local/Sense/Banhammer/Name', 'Local/Sense/Draw/Description/246',
            'Local/Sense/Plunger/Name', 'Local/Sense/Draw/Description/245',
            'Local/Sense/Banana/Name', 'Local/Sense/Draw/Description/251',
            'Local/Sense/Megaphone/Name', 'Local/Sense/Draw/Description/252',
            'Local/Sense/Swapper/Name', 'Local/Sense/Draw/Description/253',
        ):
            labels[key] = local_labels[key]
        target = data/relative
        document = yaml.load(dvpl.read(target), Loader=_StringsLoader)
        if any(document.get(key) != value for key, value in labels.items()):
            local_directory(target.parent, source)
            if target.parent.resolve(strict=True) != target.parent:
                raise ValueError('Motion blur requires private client directories')
            document.update(labels)
            content = dvpl.encode(yaml.safe_dump(
                document, sort_keys=False, allow_unicode=True, width=1 << 30).encode())
            atomic_write(target, content, replace_symlink=True)
        overrides[relative] = hashlib.sha256(target.read_bytes()).hexdigest()
    for target, current, content in changes.values():
        if current != content:
            atomic_write(target, content, replace_symlink=True)
    if receipts != previous or overrides != manifest.get('ui_overrides'):
        manifest.update({RECEIPT: receipts, 'ui_overrides': overrides})
        atomic_write(manifest_path, (json.dumps(manifest, indent=2)+'\n').encode())
