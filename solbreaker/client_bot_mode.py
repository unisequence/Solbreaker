"""Local bot-mode presentation without changing owned vehicle modules.

TFS uses the pinned client's mode7 queue slot for bots. The native hangar
otherwise applies its Rating-only top-module and crew predicates to that slot.
All other BattleButton prerequisites stay in the original prototype.
"""
from copy import deepcopy

from .profile import (BOTS_TITLE, FOOTBALL_DESCRIPTION, TRAINING_RETURN,
                      PROVING_GROUND_DESCRIPTION, SENSE_DESCRIPTION)

BOT_MODE = 'eGameMode.Rating'
BOT_DESCRIPTION = 'Local/BotsDescription'
POLYGON_DESCRIPTION = 'Local/TargetDescription'


def _mode_description(prefix, key):
    description = prefix+'.gameModeOptions.description'
    return f'({description} == "{key}" or {description} == localize("{key}"))'


def _bot_mode(prefix):
    return (f'{prefix}.gameMode == {BOT_MODE} and '
            f'({_mode_description(prefix, BOT_DESCRIPTION)} or '
            f'{_mode_description(prefix, TRAINING_RETURN)})')


CARD_BOT_MODE = _bot_mode('mode')
CARD_PROVING_GROUND = ('mode.gameMode == eGameMode.Arcade and '
                       + _mode_description('mode', PROVING_GROUND_DESCRIPTION))
CARD_SENSE = ('mode.gameMode == eGameMode.HellGames and '
              + _mode_description('mode', SENSE_DESCRIPTION))
CARD_FOOTBALL = ('mode.gameMode == eGameMode.Gravitizing and '
                 + _mode_description('mode', FOOTBALL_DESCRIPTION))
SENSE_COVER = '~res:/Gfx/UI/Hangar/GameTypes/battle-type_sense_leakage'
FOOTBALL_COVER = '~res:/Gfx/UI/Hangar/GameTypes/battle-type_solbreaker_football'
PROVING_GROUND_COVER = '~res:/Gfx/UI/Hangar/GameTypes/battle-type_solbreaker_proving_ground'
SELECTED_BOT_MODE = _bot_mode('session.gameModesAccountModel.mode')
SELECTED_PROVING_GROUND_MODE = (
    'session.gameModesAccountModel.mode.gameMode == eGameMode.Arcade and '
    + _mode_description('session.gameModesAccountModel.mode', PROVING_GROUND_DESCRIPTION))
SELECTED_SENSE_MODE = (
    'session.gameModesAccountModel.mode.gameMode == eGameMode.HellGames and '
    + _mode_description('session.gameModesAccountModel.mode', SENSE_DESCRIPTION))
SELECTED_FOOTBALL_MODE = (
    'session.gameModesAccountModel.mode.gameMode == eGameMode.Gravitizing and '
    + _mode_description('session.gameModesAccountModel.mode', FOOTBALL_DESCRIPTION))
SELECTED_LOCAL_VEHICLE_MODE = (
    f'({SELECTED_BOT_MODE}) or ({SELECTED_FOOTBALL_MODE}) or '
    f'({SELECTED_PROVING_GROUND_MODE}) or ({SELECTED_SENSE_MODE})')
SELECTED_POLYGON_MODE = ('session.gameModesAccountModel.mode.gameMode == eGameMode.Regular and '
                         + _mode_description('session.gameModesAccountModel.mode', POLYGON_DESCRIPTION))
ORIGINAL_VEHICLE_GATE = ('not isNull(selectedTank) and selectedTank.allowedForGameMode '
                         'and not selectedTank.needsTopMastery and not selectedTank.needsTopModules')
LOCAL_VEHICLE_GATE = ('not isNull(selectedTank) and (('+SELECTED_LOCAL_VEHICLE_MODE+') or '
                      '(selectedTank.allowedForGameMode and not selectedTank.needsTopMastery '
                      'and not selectedTank.needsTopModules))')
TRAINING_RETURN_ACTIVE = _mode_description('session.gameModesAccountModel.mode', TRAINING_RETURN)
BADGE_NAME = 'LocalBotsModeBadge'
MODE_ICON = '~res:/Gfx/Shared/icons/icon_game-mode_realistic_colored'
ORIGINAL_CELL_BLOCKED = ('showStatus and (broken or locked or (soloOrSquad and '
    '(not tank.allowedForGameMode or tank.needsTopMastery or tank.needsTopModules)))')
CALIBRATION_GATE = ('if(session.gameModesAccountModel.mode.battleType == "7" and isNoRatingBattles '
    'and isBattleTypeChanged and notRatingSeasonMismatch and '
    'session.gameModesAccountModel.mode.availabilityStatus == eGameModeAvailability.AVAILABLE '
    'and prebattleIsAvailableForCalibration and not isHasRating)')


def patch_hangar_actions(text):
    if text.count(CALIBRATION_GATE) != 1:
        raise ValueError('Unsupported local bot calibration action')
    return text.replace(CALIBRATION_GATE, 'if(not ('+SELECTED_BOT_MODE+') and ('+
                        CALIBRATION_GATE[3:-1]+'))')


def _walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _prototype(document, name):
    roots = document.get('Prototypes', [])
    if len(roots) != 1 or roots[0].get('name') != name:
        raise ValueError('Unsupported local bot-mode prototype: '+name)
    return roots[0]


def _native_label(condition, *, card=False):
    # The native sprite, original Icon geometry, HSV material and input remain
    # in their existing slots. Only a small shadowed caption distinguishes AI.
    return {'class': 'UIControl', 'name': BADGE_NAME, 'input': False,
        'components': {
            'UITextComponent': {'text': 'AI', 'fontPath': ('~res:/Fonts/WarHeliosCondCBold.ttf'
                if card else '~res:/Fonts/HelveticaNeueWorld-75Bold.ttf'),
                'fontSize': 14. if card else 12., 'color': [1., 1., 1., 1.],
                'colorInheritType': 'COLOR_MULTIPLY_ALPHA_ONLY',
                'shadowColor': [0., 0., 0., .95], 'shadowOffset': [0., 1.],
                'align': ['HCENTER', 'VCENTER']},
            'Anchor': {'hCenterAnchorEnabled': True, 'bottomAnchorEnabled': True,
                       'bottomAnchor': -1. if card else 0.},
            'SizePolicy': {'horizontalPolicy': 'FixedSize', 'horizontalValue': 32.,
                           'verticalPolicy': 'FixedSize', 'verticalValue': 18. if card else 16.}},
        'bindings': [['visible', condition]]}


def patch_battle_button(document):
    root = _prototype(document, 'BattleButton')
    _mode_param(root)
    wrappers = [node for node in _walk(root) if node.get('name') == 'BattleTypeWrapper']
    if len(wrappers) != 1:
        raise ValueError('Unsupported local bot mode button')
    icons = [node for node in _walk(wrappers[0]) if node.get('name') == 'Icon']
    if len(icons) != 1 or icons[0].get('bindings') != [['UITextureComponent.spritePath', 'battleTypeSprite']]:
        raise ValueError('Unsupported local bot mode button icon')
    icons[0]['bindings'][0][1] = 'when localBotsMode -> "'+MODE_ICON+'", battleTypeSprite'
    icons[0].setdefault('children', []).append(_native_label('localBotsMode'))
    components = root['components']
    components['UIDataParamsComponent']['params'].append(
        ['bool', 'localTrainingReturn', 'false', 'false'])
    label, = [row for row in components['UIDataLocalBindingsComponent']['data']
              if row[1] == 'buttonText']
    repair, normal = label[2].rsplit(', ', 1)
    label[2] = f'{repair}, localTrainingReturn -> localize("{TRAINING_RETURN}"), {normal}'
    battle, = [node for node in _walk(root) if node.get('name') == 'BattleWrapper']
    content, = [node for node in battle['children'] if node.get('name') == 'Content']
    layers = content['children']
    active, = [node for node in layers if node.get('name') == 'ActiveBg']
    disabled, = [node for node in layers if node.get('name') == 'DisabledBg']
    blue = deepcopy(disabled)
    blue['name'] = 'TrainingReturnBg'
    blue.pop('classes')
    blue['components']['Background']['gradient'] = '~res:/Gfx/UI/CommonUIElements/Button/blue_gradient'
    blue['bindings'] = [['visible', 'isEnabled and localTrainingReturn']]
    active['bindings'] = [['visible', 'isEnabled and not localTrainingReturn']]
    layers.insert(layers.index(disabled), blue)
    return True


def patch_hangar(document):
    root = _prototype(document, 'Hangar')
    calls = [item for item in _walk(root) if item.get('prototypePath') ==
             '~res:/UI/Screens3/Lobby/Hangar/BattleButton.yaml']
    if len(calls) != 1 or calls[0].get('args', {}).get('isVehicleFitsForGameMode') != ORIGINAL_VEHICLE_GATE:
        raise ValueError('Unsupported local bot vehicle eligibility binding')
    calls[0]['args']['isVehicleFitsForGameMode'] = LOCAL_VEHICLE_GATE
    panels = [item for item in _walk(root) if item.get('prototypePath') ==
              '~res:/UI/Screens3/Lobby/Hangar/TanksPanel/TanksPanel.yaml']
    if len(panels) != 1 or 'localBotsMode' in panels[0].get('args', {}):
        raise ValueError('Unsupported local bot carousel attachment')
    panels[0]['args']['localBotsMode'] = SELECTED_LOCAL_VEHICLE_MODE
    if any(item.get('name') == BADGE_NAME for item in _walk(root)):
        raise ValueError('Duplicate local bot-mode badge')
    calls[0]['args']['localBotsMode'] = SELECTED_BOT_MODE
    calls[0]['args']['localTrainingReturn'] = TRAINING_RETURN_ACTIVE


def _mode_param(root):
    values = root['components']['UIDataParamsComponent']['params']
    if any(row[1] == 'localBotsMode' for row in values):
        raise ValueError('Duplicate local bot mode parameter')
    values.append(['bool', 'localBotsMode', 'false', 'false'])


def patch_tanks_panel(document):
    root = _prototype(document, 'TanksPanel')
    _mode_param(root)
    repeats = [row for row in _walk(root) if row.get('control') ==
               '~res:/UI/Screens3/Lobby/Hangar/TanksPanel/OwnedTankCell.yaml']
    if len(repeats) != 1 or 'localBotsMode' in repeats[0].get('args', {}):
        raise ValueError('Unsupported local bot carousel repeat')
    repeats[0]['args']['localBotsMode'] = 'localBotsMode'
    # Disable the native Buy Slots button: the in-game shop is disabled in local
    # mode, and clicking it crashes the client on a missing shop bundle.
    for node in _walk(root):
        if node.get('name') == 'BuySlotsButtonHolder':
            comp = node.get('components', {})
            child = comp.get('UIChildComponent0')
            if isinstance(child, dict) and 'condition' in child:
                child['condition'] = 'false'
            if isinstance(node.get('bindings'), list):
                node['bindings'] = [
                    [b[0], 'false'] if isinstance(b, list) and len(b) >= 2 and b[0] == 'visible' else b
                    for b in node['bindings']
                ]


def patch_owned_cell(document):
    root = _prototype(document, 'OwnedTankCell')
    _mode_param(root)
    values = root['components']['UIDataLocalBindingsComponent']['data']
    blocked = [row for row in values if row[:2] == ['bool', 'blocked']]
    hint = [row for row in values if row[:2] == ['string', 'blockHint']]
    if len(blocked) != 1 or blocked[0][2] != ORIGINAL_CELL_BLOCKED or len(hint) != 1:
        raise ValueError('Unsupported local bot carousel eligibility')
    blocked[0][2] = ORIGINAL_CELL_BLOCKED.replace('soloOrSquad and ',
                                                'soloOrSquad and not localBotsMode and ')
    for predicate in ('not tank.allowedForGameMode', 'tank.needsTopMastery', 'tank.needsTopModules'):
        before = predicate+' -> '
        if hint[0][2].count(before) != 1:
            raise ValueError('Unsupported local bot carousel block hint')
        hint[0][2] = hint[0][2].replace(before, 'not localBotsMode and '+before)


def patch_card(document):
    root = _prototype(document, 'GameType')
    values = root['components']['UIDataLocalBindingsComponent']['data']
    for key, before, after in (
            ('sprite', '~res:/Gfx/UI/Hangar/GameTypes/battle-type_rating',
             '~res:/Gfx/UI/Hangar/GameTypes/battle-type_regular'),
            ('gameModeSprite', '~res:/Gfx/Shared/icons/icon_game-mode_rating_colored', MODE_ICON)):
        matches = [row for row in values if row[:2] == ['string', key]]
        if (len(matches) != 1 or matches[0][2].count(before) != 1
                or not matches[0][2].startswith('when ')):
            raise ValueError('Unsupported local bot card graphic: '+key)
        # The raw description key is the server's existing local-mode marker.
        # A genuine Rating mode7 from another server keeps its original icon.
        if CARD_BOT_MODE not in matches[0][2]:
            matches[0][2] = ('when '+CARD_BOT_MODE+' -> "'+after+'", '+matches[0][2][5:])
    sprite, = [row for row in values if row[:2] == ['string', 'sprite']]
    if CARD_PROVING_GROUND not in sprite[2]:
        sprite[2] = 'when '+CARD_PROVING_GROUND+' -> "'+PROVING_GROUND_COVER+'", '+sprite[2][5:]
    if CARD_SENSE not in sprite[2]:
        sprite[2] = 'when '+CARD_SENSE+' -> "'+SENSE_COVER+'", '+sprite[2][5:]
    if CARD_FOOTBALL not in sprite[2]:
        sprite[2] = 'when '+CARD_FOOTBALL+' -> "'+FOOTBALL_COVER+'", '+sprite[2][5:]
    # Keep the picker label short. The queue reads the rules-specific title.
    patched_title = f'when {CARD_BOT_MODE} -> localize("{BOTS_TITLE}"), mode.gameModeOptions.title'
    title_node, = [node for node in _walk(root)
                   if any(binding == ['UITextComponent.text', 'mode.gameModeOptions.title']
                          or binding == ['UITextComponent.text', patched_title]
                          for binding in node.get('bindings', ()))]
    title_node['components']['SizePolicy']['horizontalPolicy'] = 'PercentOfParent'
    title_node['components']['UITextComponent']['fitting'] = 'FITTING_REDUCE'
    title, = title_node['bindings']
    title[1] = patched_title
    content, = [child for child in root['children'] if child.get('name') == 'GameTypeContent']
    icon, = [child for child in content['children'] if child.get('name') == 'Icon']
    if any(row[0] == 'visible' for row in icon.get('bindings', [])):
        raise ValueError('Unsupported local bot card icon visibility')
    children = icon.setdefault('children', [])
    if not any(child.get('name') == BADGE_NAME for child in children):
        children.append(_native_label(CARD_BOT_MODE, card=True))
