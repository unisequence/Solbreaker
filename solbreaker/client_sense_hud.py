"""Battle HUD controls for Sense Leakage, Big Boss supply, and auto-recovery."""
from copy import deepcopy
from pathlib import Path
import re

import yaml

from . import dvpl
from .client_battle_settings import _walk
from .client_practice_picker import QUICK_MINIMAP_ANCHOR

RECOVERY_KEY = '#solbreaker:Battle/AutoRecovery'
SUPPLIER_KEY = '#solbreaker:Battle/Supplier'
SUPPLY_HP_ANCHOR = 'SolbreakerSupplyHealth'
SUPPLY_STATS_ANCHOR = 'SolbreakerSupplyStats'


def _range_ability_hud(*, passive=False):
    from .sense_leakage.abilities import CATALOG, DEMO_ABILITY
    icon_root = '~res:/Gfx/Shared/tank-supply/consumables'
    icons = (
        '2021_Lunar/normal/consumable_jump_s',
        '2020_Mad-games/normal/consumable_dash_s',
        '2020_Mad-games/normal/consumable_forsage_s',
    )

    def label(name, position, size, font, *, text=''):
        return {'class': 'UIStaticText', 'name': name, 'input': False,
                'position': position, 'size': size, 'components': {'UITextComponent': {
                    'text': text, 'fontPath': '~res:/Fonts/WarHeliosCondCBold.ttf', 'fontSize': font,
                    'color': [1., 1., 1., 1.], 'colorInheritType': 'COLOR_IGNORE_PARENT',
                    'align': ['HCENTER', 'VCENTER'], 'shadowColor': [0., 0., 0., .9],
                    'shadowOffset': [1., 1.]}}}

    side = 42. if passive else 80.
    inset = 5. if passive else 6.
    extent = side - 2 * inset

    def equipment_frame(name, frame, *, visible=True):
        return {'class': 'UIControl', 'name': name, 'input': False, 'visible': visible,
                'size': [side, side], 'components': {'Background': {
                    'drawType': 'DRAW_SCALE_PROPORTIONAL_ONE',
                    'sprite': '~res:/Gfx/UI/BattleScreenHUD/EquipmentKeys', 'frame': frame}}}

    def ability_icon(name, sprite):
        return {'class': 'UIControl', 'name': name, 'input': False,
                'position': [inset, inset], 'size': [extent, extent], 'components': {'Background': {
                    'drawType': 'DRAW_SCALE_PROPORTIONAL_ONE', 'sprite': sprite}}}

    rows = []
    for i, icon in enumerate(icons):
        children = [
            equipment_frame('ReadyFrame', 2),
            equipment_frame('BusyFrame', 1, visible=False),
            ability_icon('Icon', f'{icon_root}/{icon}'),
        ]
        for ability in reversed((*CATALOG, DEMO_ABILITY)):
            if ability.passive != passive:
                continue
            variant = ability_icon(f'Ability{ability.spec.ident}', ability.icon)
            variant['visible'] = False
            caption = label('Name', [-inset, side + 9.], [side, 32.], 13., text=ability.name_key)
            caption['components']['UITextComponent'].update(multiline='MULTILINE_ENABLED',
                                                           fitting='FITTING_REDUCE')
            if not passive:
                variant['children'] = [caption]
            children.append(variant)
        children.extend((
            {'class': 'UIControl', 'name': 'Dim', 'input': False, 'visible': False,
             'position': [inset + 2., inset + 2.], 'size': [extent - 4., extent - 4.], 'components': {
                 'Background': {'drawType': 'DRAW_FILL', 'color': [0., 0., 0., .35]},
                 'UIRoundedCornersComponent': {'radius': '5'}}},
            label('Time', [0., 0.], [side, side], 18. if passive else 28.),
        ))
        if not passive:
            children.append(label('Key', [0., side - 2.], [side, 18.], 17., text=str(7 + i)))
        rows.append({'class': 'UIControl', 'name': f'Slot{i}', 'input': False, 'visible': False,
                     'size': [side, side], 'children': children})
    if passive:
        return {'class': 'UIControl', 'name': 'SolSensePassives', 'input': False,
                'size': [0., side],
                'components': {
                    'Anchor': {'hCenterAnchorEnabled': True,
                               'bottomAnchorEnabled': True, 'bottomAnchor': 93.},
                    'LinearLayout': {'spacing': 2., 'skipInvisible': True},
                    'SizePolicy': {'horizontalPolicy': 'PercentOfChildrenSum',
                                   'verticalPolicy': 'FixedSize', 'verticalValue': side}},
                'children': rows}
    rows.append(_supply_bonus_icon())
    height = side + 47.
    return {'class': 'UIControl', 'name': 'SolRangeAbilities', 'input': False, 'size': [0., height],
            'components': {
                'Anchor': {'rightAnchorEnabled': True, 'rightAnchor': 15.,
                           'bottomAnchorEnabled': True, 'bottomAnchor': 100.},
                'LinearLayout': {'skipInvisible': True},
                'SizePolicy': {'horizontalPolicy': 'PercentOfChildrenSum',
                               'verticalPolicy': 'FixedSize', 'verticalValue': height}},
            'children': rows}


def _supply_bonus_icon():
    return {'class': 'UIControl', 'name': 'Slot3', 'input': False, 'visible': False,
            'size': [20., 20.], 'components': {
                'IgnoreLayout': {},
                'Background': {'drawType': 'DRAW_SCALE_PROPORTIONAL_ONE',
                               'sprite': '~res:/SolbreakerSupply/ammo'},
                'UIAttachLayoutSlaveComponent': {
                    'attachId': SUPPLY_HP_ANCHOR, 'masterAlign': 'RightCenter',
                    'slaveAlign': 'LeftCenter', 'additionalOffset': [8., 0.],
                },
            }}


def battle_hud_anchors(source):
    document = yaml.safe_load(dvpl.decode(source))
    nodes = [node for root in document['Prototypes'] for node in _walk(root)]
    changed = False
    hud, = (node for node in document['Prototypes'] if node.get('name') == 'HUDLayer')
    for node in hud['children']:
        if node.get('name') in ('Ammo', 'ConsumablesPanel'):
            components = node.setdefault('components', {})
            if 'UIOpacityComponent' not in components:
                components['UIOpacityComponent'] = {}
                changed = True
    for control, attach_id in (('HealthBarContainer', SUPPLY_HP_ANCHOR),
                               ('DamageStatisticsContainer', SUPPLY_STATS_ANCHOR),
                               ('Minimap', QUICK_MINIMAP_ANCHOR)):
        target, = (node for node in nodes if node.get('name') == control)
        components = target.setdefault('components', {})
        attach = {'attachId': attach_id}
        if components.get('UIAttachLayoutMasterComponent') != attach:
            components['UIAttachLayoutMasterComponent'] = attach
            changed = True
    return dvpl.encode(yaml.safe_dump(document, sort_keys=False).encode()) if changed else source


RECOVERY_ATLAS = 'auto-recovery.packed.webp'
RECOVERY_ART = 'SolbreakerRecovery'


def _recovery_warning_hud():
    def label(name, text, y, height, font, color):
        return {
            'class': 'UIStaticText', 'name': name, 'input': False,
            'position': [0., y], 'size': [152., height],
            'components': {'UITextComponent': {
                'text': text, 'fontPath': '~res:/Fonts/WarHeliosCondCBold.ttf',
                'fontSize': font, 'align': ['HCENTER', 'VCENTER'], 'color': color,
                'colorInheritType': 'COLOR_IGNORE_PARENT',
                'shadowColor': [0., 0., 0., .9], 'shadowOffset': [0., 1.],
            }},
        }

    rings = [
        {'class': 'UIControl', 'name': f'Ring{seconds}', 'input': False, 'visible': False,
         'size': [112., 112.], 'position': [20., 0.], 'components': {'Background': {
             'drawType': 'DRAW_SCALE_TO_RECT', 'sprite': f'~res:/{RECOVERY_ART}/ring{seconds}',
         }}}
        for seconds in range(1, 4)
    ]
    return {
        'class': 'UIControl', 'name': 'SolAutoRecovery', 'input': False,
        'visible': False, 'size': [152., 131.],
        'components': {'Anchor': {'hCenterAnchorEnabled': True,
                                  'vCenterAnchorEnabled': True, 'vCenterAnchor': 150.}},
        'children': [
            *rings,
            label('Time', '3', 60., 34., 33., [1., .97, 1., 1.]),
            label('Recovery', RECOVERY_KEY, 111., 19., 16., [.91, .84, 1., 1.]),
        ],
    }


def _install_recovery_art(data):
    from .connection import atomic_write

    directory = data / RECOVERY_ART
    directory.mkdir(exist_ok=True)
    if directory.resolve(strict=True) != directory:
        raise ValueError('Auto-recovery art requires a private resource directory')
    atlas = Path(__file__).with_name('assets') / RECOVERY_ATLAS
    files = {RECOVERY_ATLAS: atlas.read_bytes()}
    for seconds in range(1, 4):
        x = (seconds - 1) * 256 + 16
        files[f'ring{seconds}.txt'] = (
            f'1\n{RECOVERY_ATLAS}\n224 224\n1\n{x} 16 224 224 0 0 0 frame0\n'.encode())
    for name, payload in files.items():
        target = directory / f'{name}.dvpl'
        encoded = dvpl.encode(payload)
        if target.is_symlink() or not target.is_file() or target.read_bytes() != encoded:
            atomic_write(target, encoded, replace_symlink=True)


def _supplier_badge():
    def label(name, text, position, size, *, centered=False):
        return {'class': 'UIStaticText', 'name': name, 'input': False,
                'position': position, 'size': size,
                'components': {'UITextComponent': {
                    'text': text, 'fontPath': '~res:/Fonts/WarHeliosCondCBold.ttf', 'fontSize': 16.,
                    'fitting': 'FITTING_REDUCE', 'colorInheritType': 'COLOR_IGNORE_PARENT',
                    'align': ['HCENTER' if centered else 'LEFT', 'VCENTER'],
                    'color': [.96, .96, .96, 1.],
                    'shadowColor': [0., 0., 0., .9], 'shadowOffset': [1., 1.],
                }}}

    return {'class': 'UIControl', 'name': 'SolSupplierBadge', 'input': False, 'visible': False,
            'position': [26., 248.], 'size': [172., 62.],
            'components': {'UIAttachLayoutSlaveComponent': {
                'attachId': SUPPLY_STATS_ANCHOR, 'masterAlign': 'TopLeft',
                'slaveAlign': 'BottomLeft', 'additionalOffset': [16., -8.],
            }},
            'children': [
                {'class': 'UIControl', 'name': 'Caption', 'input': False,
                 'position': [32., 25.], 'size': [144., 26.],
                 'components': {'Background': {'drawType': 'DRAW_SCALE_TO_RECT',
                                               'sprite': '~res:/SolbreakerSupply/role-caption'}}},
                {'class': 'UIControl', 'name': 'Emblem', 'input': False,
                 'position': [-1., -3.], 'size': [64., 64.], 'components': {'Background': {
                     'drawType': 'DRAW_SCALE_PROPORTIONAL_ONE', 'sprite': '~res:/SolbreakerSupply/role'}}},
                label('Role', SUPPLIER_KEY, [68., 25.], [95., 26.]),
                label('Level', '', [23., 46.], [18., 18.], centered=True),
            ]}


def _supply_pulse_hud():
    return {'class': 'UIControl', 'name': 'SolSupplyPulses', 'input': False,
            'children': [
                {'class': 'UIControl', 'name': f'Pulse{index:02}', 'input': False, 'visible': False,
                 'pivot': [.5, .5], 'size': [30., 30.], 'components': {
                     'UIOpacityComponent': {},
                     'Background': {'drawType': 'DRAW_SCALE_PROPORTIONAL_ONE',
                                    'sprite': '~res:/SolbreakerSupply/ammo'}}}
                for index in range(30)
            ]}


def _supplier_team_hud():
    from .client_boss_supply import MARKER_SPRITE

    return {'class': 'UIControl', 'name': 'SolSupplierTeam', 'input': False,
            'children': [
                {'class': 'UIControl', 'name': f'Supplier{index:02}', 'input': False,
                 'visible': False, 'pivot': [.5, .5], 'size': [24., 22.],
                 'components': {'Background': {'drawType': 'DRAW_SCALE_PROPORTIONAL_ONE',
                                               'sprite': f'~res:/SolbreakerSupply/{MARKER_SPRITE}'}}}
                for index in range(30)
            ]}


def supply_consumables(source):
    document = yaml.safe_load(dvpl.decode(source))
    slot, = (node for node in _walk(document['Prototypes'][0]) if node.get('name') == 'equipment3')
    overrides = slot.setdefault('children', [])
    if any(node.get('path') == 'iconContainer' for node in overrides):
        return source
    overrides.append({'path': 'iconContainer', 'children': [
        {'class': 'UIControl', 'name': 'SolSupplyIcon', 'input': False, 'visible': False,
         'components': {'Background': {
             'drawType': 'DRAW_SCALE_PROPORTIONAL_ONE', 'sprite': '~res:/SolbreakerSupply/ability'},
             'Anchor': {f'{edge}Anchor{suffix}': value for edge in ('left', 'right', 'top', 'bottom')
                        for suffix, value in (('Enabled', True), ('', 8.))}}}
    ]})
    return dvpl.encode(yaml.safe_dump(document, sort_keys=False).encode())


def _lobby_vote_hud():
    from .client_ui import PROVING_GROUND_MAP_NAME
    from .sense_leakage.session import ROTATION_MAPS
    from .training_config import PROVING_GROUND_ID
    table = (Path(__file__).with_name('native')/'battle_settings_maps.inc').read_text()
    names = {int(ident): key for ident, key in re.findall(r'map_key_(\d+): \.asciz "(#maps:[^"]+)"', table)}
    names.update({
        70: '#maps:moon:40_moon_mn/40_moon_mn.sc2',
        71: '#maps:holmeisk:26_holmeisk_hk/26_holmeisk_hk.sc2',
        72: '#maps:iceworld:41_iceworld_ic/41_iceworld_ic.sc2',
        PROVING_GROUND_ID: PROVING_GROUND_MAP_NAME,
    })

    def control(name, pos, size, **kwargs):
        return dict({'class': 'UIControl', 'name': name, 'position': pos, 'size': size, 'input': False}, **kwargs)

    def fill(name, pos, size, color):
        return control(name, pos, size, components={'Background': {'drawType': 'DRAW_FILL', 'color': color}})

    def label(name, pos, size, font, *, key=None, align='LEFT'):
        item = control(name, pos, size)
        item.update({'class': 'UIStaticText', 'components': {'UITextComponent': {
            'fontPath': '~res:/Fonts/WarHeliosCondCBold.ttf', 'fontSize': font,
            'color': [1., 1., 1., 1.], 'colorInheritType': 'COLOR_IGNORE_PARENT', 'align': [align, 'VCENTER']}}})
        if key:
            item['bindings'] = [['UITextComponent.text', f'localize("{key}")']]
        return item

    variants = []
    for ident in ROTATION_MAPS:
        key = names[ident]
        map_key = key.split(':')[1]
        variants.append(control(f'Map{ident}', [0., 0.], [156., 83.], visible=False, children=[
            control('MiniMap', [7., 27.], [50., 50.], components={'Background': {
                'drawType': 'DRAW_SCALE_PROPORTIONAL_ONE',
                'sprite': f'~res:/Gfx/UI/BattleScreenHUD/minimap/{map_key}/MiniMapSmall'}}),
            label('Title', [8., 2.], [140., 24.], 16., key=key, align='HCENTER'),
        ]))
    colors = ([.17, .85, .67, 1.], [.29, .67, .99, 1.], [.74, .52, .98, 1.])
    header = control('Instruction', [0., 0.], [350., 33.], components={
        'Anchor': {'hCenterAnchorEnabled': True, 'topAnchorEnabled': True, 'topAnchor': 60.}},
        children=[fill('Backdrop', [0., 0.], [350., 33.], [.06, .08, .10, .91]),
                  label('Prompt', [8., 1.], [274., 31.], 15., key='Local/Sense/VotePrompt', align='HCENTER'),
                  label('Timer', [280., 1.], [62., 31.], 20., align='HCENTER')])
    children = [header]
    for index, color in enumerate(colors):
        # A map may appear in any of the three pads. Each stock sprite uses
        # the same resource path across instances and shares its texture.
        children.append(control(f'Pad{index}', [0., 0.], [156., 83.], visible=False, pivot=[.5, 1.],
            children=[fill('Backdrop', [0., 0.], [156., 83.], [.06, .08, .10, .95]),
                      fill('Accent', [0., 79.], [156., 4.], color), *deepcopy(variants),
                      label('Caption', [61., 27.], [87., 18.], 12., key='Local/Sense/Votes', align='HCENTER'),
                      dict(label('Winner', [61., 27.], [87., 18.], 13.,
                                 key='Local/Sense/VoteWinner', align='HCENTER'), visible=False),
                      label('Count', [61., 43.], [87., 33.], 24., align='HCENTER')]))
    return control('SolSenseVote', [0., 0.], [960., 640.], visible=False, components={
        'SizePolicy': {'horizontalPolicy': 'PercentOfParent', 'verticalPolicy': 'PercentOfParent'}}, children=children)


def _sense_draw_hud():
    from .sense_leakage.abilities import CATALOG, DEMO_ABILITY
    from .client_ui import SENSE_DRAW_DESCRIPTIONS

    active = [(ability.spec.ident, ability.icon, ability.name_key)
              for ability in (*CATALOG, DEMO_ABILITY) if not ability.passive]
    passive = [(ability.spec.ident, ability.icon, ability.name_key)
               for ability in CATALOG if ability.passive]

    def control(name, pos, size, **kwargs):
        return dict({'class': 'UIControl', 'name': name, 'position': pos,
                     'size': size, 'input': False}, **kwargs)

    def fill(name, pos, size, color, *, radius=0):
        components = {'Background': {'drawType': 'DRAW_FILL', 'color': color}}
        if radius:
            components['UIRoundedCornersComponent'] = {'radius': str(radius)}
        return control(name, pos, size, components=components)

    def text(name, key, pos, size, font, *, align='LEFT', color=(1., 1., 1., 1.), multiline=False):
        component = {'fontPath': '~res:/Fonts/WarHeliosCondCBold.ttf', 'fontSize': font,
                     'align': [align, 'VCENTER'], 'color': list(color)}
        if multiline:
            component.update(multiline='MULTILINE_ENABLED', fitting='FITTING_REDUCE')
        label = control(name, pos, size, components={'UITextComponent': component})
        label['class'] = 'UIStaticText'
        if key:
            label['bindings'] = [['UITextComponent.text', f'localize("{key}")']]
        return label

    def icon(ident, sprite, pos, side):
        return control(f'Ability{ident}', pos, [side, side], visible=False, components={
            'Background': {'drawType': 'DRAW_SCALE_PROPORTIONAL_ONE', 'sprite': sprite}})

    def active_card(index):
        color = [.93, .64, .29, 1.]
        reel = control('Reel', [0., 18.], [200., 88.], components={'ClipContent': {}},
                       children=[icon(ident, sprite, [69., 12.], 62.)
                                 for ident, sprite, _ in active])
        facts = []
        for ident, _, key in active:
            children = [text('Name', key, [8., 2.], [184., 35.], 17., align='HCENTER', multiline=True)]
            if ident in SENSE_DRAW_DESCRIPTIONS:
                children.append(text('Description', f'Local/Sense/Draw/Description/{ident}',
                                     [15., 36.], [170., 42.], 14., align='HCENTER',
                                     color=(.78, .83, .87, 1.), multiline=True))
            facts.append(control(f'Fact{ident}', [0., 92.], [200., 82.], visible=False,
                                 children=children))
        return control(f'Card{index}', [212. * index, 52.], [200., 174.],
                       components={'UIOpacityComponent': {}},
                       children=[fill('Frame', [0., 0.], [200., 174.], [.08, .10, .12, .98], radius=6),
                                 fill('Accent', [9., 7.], [182., 2.], color), reel, *facts])

    def passive_card(index):
        variants = [control(f'Ability{ident}', [0., 0.], [200., 59.], visible=False, children=[
            dict(icon(ident, sprite, [10., 9.], 40.), visible=True),
            text('Name', key, [61., 3.], [132., 53.], 15., multiline=True),
        ]) for ident, sprite, key in passive]
        return control(f'Card{index}', [106. + 212. * (index - 3), 267.], [200., 59.],
                       visible=False, components={'UIOpacityComponent': {}},
                       children=[fill('Frame', [0., 0.], [200., 59.], [.08, .10, .12, .97], radius=6),
                                 fill('Accent', [0., 7.], [2., 45.], [.45, .73, .85, 1.]), *variants])

    neutral = (.70, .77, .83, 1.)
    header = text('Title', 'Local/Sense/Draw/Title', [0., 1.], [410., 36.], 28.)
    count = control('Count', [440., 4.], [184., 31.], children=[
        text('Prompt', 'Local/Sense/Draw/Respawn', [0., 0.], [137., 31.], 13.,
             align='RIGHT', color=neutral),
        text('Timer', None, [140., 0.], [44., 31.], 25., align='RIGHT'),
    ])
    passive_title = text('Passives', 'Local/Sense/Draw/Passive', [106., 234.], [412., 30.],
                         13., align='HCENTER', color=neutral)
    body = control('Body', [0., 0.], [624., 326.], components={
        'Anchor': {'hCenterAnchorEnabled': True, 'vCenterAnchorEnabled': True},
    }, children=[header, count, *(active_card(i) for i in range(3)), passive_title,
                 *(passive_card(i) for i in range(3, 5))])
    shade = fill('Shade', [0., 0.], [960., 640.], [0., 0., 0., .72])
    shade['components']['Anchor'] = {edge + 'AnchorEnabled': True
                                     for edge in ('left', 'right', 'top', 'bottom')}
    return control('SolSenseDraw', [0., 0.], [960., 640.], visible=False, components={
        'Anchor': {edge + 'AnchorEnabled': True for edge in ('left', 'right', 'top', 'bottom')},
        'UIOpacityComponent': {'opacity': 0.0},
    }, children=[shade, body])

