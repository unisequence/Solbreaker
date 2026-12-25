"""Battle controls hosted by the pinned native CreateRoom controller."""
from pathlib import Path
import struct

from . import big_boss, client_battle_setup, client_practice_picker, dvpl
from .battle_settings_wire import DIFFICULTY_KEYS, PREFIX, RULES_SHIFT
from .roster import LARGE_TEAM_SIZE, TEAM_SIZE
from .training_config import MAX_ROOM_MINUTES

FORM = 'UI/Screens/Lobby/Training/CreateRoom.yaml.dvpl'
TRAINING_SCREEN = 'UI/Screens/Lobby/Training/Training.yaml.dvpl'
SOLO_SCREEN = 'UI/Screens/Lobby/Training/SolbreakerBattleSettings.yaml.dvpl'
ROOM = 'UI/Screens/Lobby/Training/Room.yaml.dvpl'
ACTIONS = 'UI/Screens/Lobby/Training/LocalBattleSettings.actions.dvpl'
BATTLE_MENU = 'UI/Screens/Battle/GameMenuDialog.yaml.dvpl'
BOSS_ACTIONS = 'UI/Screens/Battle/SolbreakerBoss.actions.dvpl'

def _percent(value):
    return f'{value:.0%}'


# Picker values come from the same rules as combat.
BOSS_CARDS = (
    ('boss', 'Boss', 'Босс', 'Wave · Megashot', 'Волна · Мегавыстрел', (
        ('Max HP', 'Прочность', f'×{big_boss.HEALTH_MULTIPLIER}'),
        ('Reload speed', 'Перезарядка', f'×{big_boss.RELOAD_RATE:g}'),
        ('Blast radius', 'Радиус волны', f'{big_boss.BLAST_RADIUS:g}', 'm', 'м'),
    )),
    ('graviton', 'Graviton', 'Гравитон', 'Gravity Trap', 'Гравиловушка', (
        ('Pull radius', 'Радиус поля', tuple(f'{value:g}' for value in big_boss.TRAP_RADIUS), 'm', 'м'),
        ('Duration', 'Действие', f'{big_boss.TRAP_DURATION:g}', 's', 'с'),
        ('Absorption', 'Поглощение', tuple(map(_percent, big_boss.TRAP_SHIELD))),
    )),
    ('kamikaze', 'Bomber', 'Бомбардир', 'Blast', 'Взрыв', (
        ('Blast radius', 'Радиус взрыва', f'{big_boss.BOMB_RADIUS:g}', 'm', 'м'),
        ('Damage (% HP)', 'Урон от HP', tuple(map(_percent, big_boss.BOMB_DAMAGE))),
        ('Mobility', 'Мобильность', tuple('+' + _percent(value - 1) for value in big_boss.BOMB_MOBILITY)),
    )),
    ('healer', 'Regenerator', 'Регенератор', 'Healing Aura · Shield', 'Аура лечения · Щит', (
        ('Heal radius', 'Радиус лечения', f'{big_boss.HEAL_RADIUS:g}', 'm', 'м'),
        ('Ally / enemy HP', 'HP своим / врагам',
         '+' + _percent(big_boss.HEAL_FRACTION) + ' / −' + _percent(big_boss.HEAL_ENEMY_FRACTION)),
        ('Shield duration', 'Действие щита', tuple(f'{value:g}' for value in big_boss.SHIELD_DURATION), 's', 'с'),
    )),
    ('killer', 'Catalyst', 'Катализатор', 'Poisoned Shells', 'Ядовитые снаряды', (
        ('Damage bonus', 'Бонус урона', tuple('+' + _percent(value - 1) for value in big_boss.CATALYST_DAMAGE)),
        ('Poison per tick', 'Урон яда за тик', tuple(map(_percent, big_boss.POISON_DAMAGE))),
        ('Poison ticks', 'Импульсы яда', str(big_boss.POISON_TICKS)),
    )),
    ('supply', 'Quartermaster', 'Снабженец', 'Inspiration', 'Воодушевление', (
        ('Aura radius', 'Радиус ауры', f'{big_boss.SUPPLY_RADIUS:g}', 'm', 'м'),
        ('Reload time', 'Перезарядка', tuple('−' + _percent(1 - value) for value in big_boss.SUPPLY_RELOAD)),
        ('Duration', 'Действие', f'{big_boss.SUPPLY_DURATION:g}', 's', 'с'),
    )),
)


TITLE = 'SolbreakerBotSetup'
SAVED_RESULT = 127
LOADED_RESULT = 128


def _walk(node):
    yield node
    for child in node.get('children', []):
        yield from _walk(child)


def _button(name, label, event, width=64):
    return dict(prototype='StyledButton/StyledButton', name=name,
        size=[float(width), 56.], classes='button button-color-gray',
        components={'SizePolicy': {'horizontalPolicy': 'FixedSize', 'horizontalValue': float(width),
                                  'verticalPolicy': 'FixedSize', 'verticalValue': 56.},
                    'UIInputEventComponent': {'onTouchUpInside': event}},
        children=[{'path': 'Caption', 'bindings': [['UITextComponent.text', label]],
                   'components': {'UITextComponent': {'fitting': 'FITTING_REDUCE'}}}])


def _row(name, caption, buttons, *, conditional=True):
    row = dict(prototype='SettingItem', name=name, children=[
        {'path': 'Container/Caption', 'components': {'UITextComponent': {'text': caption}}},
        {'path': 'Container', 'children': [{
            'class': 'UIControl', 'name': 'LocalControls', 'input': False,
            'components': {'Anchor': {'rightAnchorEnabled': True, 'rightAnchor': 20.,
                                      'vCenterAnchorEnabled': True},
                           'LinearLayout': {'spacing': 8.},
                           'SizePolicy': {'horizontalPolicy': 'PercentOfChildrenSum',
                                          'verticalPolicy': 'PercentOfMaxChild'}},
            'children': buttons}]}])
    if conditional:
        row['bindings'] = [['visible', 'localBotSetup']]
    return row


def _counter_row(name, caption, value, less_event, more_event, *, conditional=True):
    """Use one visual control for bot counts in solo and room battles."""
    return _row(name, caption, [
        _button('Less', '"-"', less_event),
        _button('Value', f'str({value})', 'LocalNoop', 176),
        _button('More', '"+"', more_event),
    ], conditional=conditional)


def _difficulty_caption(value):
    return (f'when {value} == 0 -> localize("Local/BattleSettings/Easy"), '
            f'{value} == 2 -> localize("Local/BattleSettings/Hard"), '
            f'{value} == 3 -> localize("Local/BattleSettings/Unicum"), '
            'localize("Local/BattleSettings/Normal")')


def _difficulty_row(name, value, event, *, conditional=True):
    return _row(name, 'Local/BattleSettings/Difficulty', [
        _button('Choice', _difficulty_caption(value), event, 360)
    ], conditional=conditional)


RULES_CAPTION = ('when localRules == 7 -> localize("Local/BattleSettings/Gravitizing"), '
                 'localRules == 6 -> localize("Local/BattleSettings/Uprising"), '
                 'localRules == 5 -> localize("Local/BattleSettings/MadGames"), '
                 'localRules == 4 -> localize("Local/BattleSettings/BigBoss"), '
                 'localRules == 3 -> localize("Local/BattleSettings/Gravity"), '
                 'localRules == 2 -> localize("Local/BattleSettings/Supremacy"), '
                 'localRules == 1 -> localize("Local/BattleSettings/Capture"), '
                 'localize("Local/BattleSettings/Elimination")')

ROOM_MODE_VALUE = '(when roomModeOverride >= 0 -> roomModeOverride, (when roomInitialMode >= 0 -> roomInitialMode, 1))'
ROOM_LIVES_VALUE = '(when roomLivesOverride >= 0 -> roomLivesOverride, roomInitialLives)'
ROOM_AMMO_VALUE = '(when roomAmmoOverride >= 0 -> roomAmmoOverride, roomInitialAmmo)'
ROOM_TEAM_VALUE = '(when roomTeamOverride >= 0 -> roomTeamOverride, roomInitialLargeTeams)'
TEAM_VALUE = f'(when localBotSetup -> localLargeTeams, {ROOM_TEAM_VALUE})'
ROOM_DIFFICULTY_VALUE = '(when roomDifficultyOverride >= 0 -> roomDifficultyOverride, roomInitialDifficulty)'
ROOM_BOT_LIMIT = f'(when {ROOM_MODE_VALUE} >= 8 -> 9, {ROOM_TEAM_VALUE} == 1 -> 29, {TEAM_SIZE})'
ROOM_MINUTES_VALUE = '(when roomMinutesOverride >= -1 -> roomMinutesOverride, roomInitialMinutes)'
ROOM_BOT_VALUES = {
    team: f'min({ROOM_BOT_LIMIT}, (when roomBots{team}Override >= 0 -> roomBots{team}Override, roomInitialBots{team}))'
    for team in (1, 2)
}
ROOM_RULES_CAPTION = (f'when {ROOM_MODE_VALUE} >= 8 -> localize("Local/Sense/Title"), '
                      + RULES_CAPTION[5:].replace('localRules', ROOM_MODE_VALUE)
                      .replace('/Capture"', '/Encounter"'))
ROOM_SAVE_CAPTION = (
    'when localBotSetup or roomInitialMode >= 0 -> localize("Local/BattleSettings/Save"), '
    'localize("Local/BattleSettings/Create")')
DESCRIPTION_FIELD = 'Container/TextFieldContainer/VerticalBox/Background/TextField'


def _room_rules(root):
    container, = [n for n in _walk(root) if n.get('name') == 'scrollContainerControl']
    fields = {n['name']: n for n in container['children']}
    if 'LocalRoomRules' in fields:
        return False
    rules = _row('LocalRoomRules', 'Local/BattleSettings/Rules', [
        _button('Choice', ROOM_RULES_CAPTION, 'LocalOpenModePicker', 360)], conditional=False)
    rules['bindings'] = [['visible', 'not localBotSetup']]
    mode = fields['Mode']
    # The native controller looks up Mode/Container/Select and Name on open.
    mode['bindings'] = [['visible', 'false']]
    container['children'].insert(container['children'].index(mode)+1, rules)
    return True


ROOM_TIME_CAPTION = (
    'when localRoomMinutes < 0 -> localize("Local/BattleSettings/ModeDefault"), '
    'localRoomMinutes == 0 -> localize("Local/BattleSettings/NoTimer"), '
    'str(localRoomMinutes) + " " + localize("Local/BattleSettings/Minutes")'
).replace("localRoomMinutes", ROOM_MINUTES_VALUE)


def _room_duration_settings(root):
    container, = [n for n in _walk(root) if n.get('name') == 'scrollContainerControl']
    rows = container['children']
    rows[:] = [row for row in rows if row.get('name') not in
               ('LocalRoomLives', 'LocalRoomAmmo', 'LocalRoomDuration', 'LocalRoomOptions',
                'LocalRoomBots1', 'LocalRoomBots2', 'LocalRoomTeams', 'LocalRoomDifficulty',
                'LocalSoloBotHeading', 'LocalSensePilot')]
    room_rules, = [row for row in rows if row.get('name') == 'LocalRoomRules']
    components = root['components']
    local_vars = components['UIDataLocalVarsComponent']['data']
    local_vars[:] = [row for row in local_vars if not row[1].startswith('localRoom') and row[1] not in
                     ('roomModeOverride', 'roomLivesOverride', 'roomAmmoOverride', 'roomMinutesOverride',
                      'roomBots1Override', 'roomBots2Override', 'roomTeamOverride',
                      'roomDifficultyOverride')]
    room_params = (('roomInitialMode', -1), ('roomInitialLives', 0), ('roomInitialMinutes', -1),
                   # A newly created training room starts from the same bot
                   # roster shown by the regular bot-battle form.
                   ('roomInitialBots1', 6), ('roomInitialBots2', 7), ('roomInitialAmmo', 0),
                   ('roomInitialLargeTeams', 0), ('roomInitialDifficulty', 3))
    params = components['UIDataParamsComponent']['params']
    params[:] = [row for row in params if row[1] not in {name for name, _ in room_params}]
    params.extend([['int', name, str(value), str(value)] for name, value in room_params])
    for index in range(2, 5):
        components.pop(f'UIEventOnDataComponent{index}', None)
    # Each field inherits its saved value until the player changes that field.
    for name in ('localFlags', 'localValue'):
        if not any(row[1] == name for row in local_vars):
            local_vars.append(['int', name, '0'])
    # Upgrades start from an existing form, not patch_form(). Declare the
    # new solo state there too or the action script cannot resolve it.
    if not any(row[1] == 'localLargeTeams' for row in local_vars):
        local_vars.append(['int', 'localLargeTeams', '0'])
    local_vars.extend([
        ['int', 'roomModeOverride', '-1'],
        ['int', 'roomTeamOverride', '-1'],
        ['int', 'roomLivesOverride', '-1'],
        ['int', 'roomAmmoOverride', '-1'],
        ['int', 'roomDifficultyOverride', '-1'],
        ['int', 'roomMinutesOverride', '-2'],
        ['int', 'roomBots1Override', '-1'], ['int', 'roomBots2Override', '-1'],
    ])
    footer, = [node for node in _walk(root) if node.get('name') == 'CreateRoomButton']
    caption, = [node for node in footer['children'] if node.get('path') == 'Caption']
    caption['bindings'] = [['UITextComponent.text', ROOM_SAVE_CAPTION]]
    bindings = footer.setdefault('bindings', [])
    bindings[:] = [binding for binding in bindings if binding[0] != 'Sound.touchUpInside']
    bindings.append(['Sound.touchUpInside', 'when localBotSetup -> "", "GUI/buttons/open"'])
    description, = [row for row in rows if row.get('name') == 'Description']
    for node in description['children']:
        if node.get('path') == DESCRIPTION_FIELD:
            node.get('components', {}).pop('UIInputEventComponent', None)

    def label(key):
        return f'localize("Local/BattleSettings/{key}")'

    lives = _row('LocalRoomLives', 'Local/BattleSettings/Lives', [
        _button('Single', label('SingleLife'), 'LocalRoomSingleLife', 162),
        _button('Unlimited', label('Endless'), 'LocalRoomUnlimitedLives', 190)], conditional=False)
    mode_value = f'(when localBotSetup -> localRules, {ROOM_MODE_VALUE})'
    lives['bindings'] = [['visible', f'{mode_value} != 4 and {mode_value} < 6']]
    for button, value in zip(lives['children'][1]['children'][0]['children'], (0, 1)):
        button['bindings'] = [['classes', f'when {ROOM_LIVES_VALUE} == {value} -> '
                                '"button button-color-orange", "button button-color-gray"']]
    ammo = _row('LocalRoomAmmo', 'Local/BattleSettings/UnlimitedAmmo', [
        _button('Toggle', f'when {ROOM_AMMO_VALUE} == 1 -> {label("AmmoOn")}, {label("AmmoOff")}',
                'LocalRoomToggleAmmo', 190)], conditional=False)
    ammo['children'][1]['children'][0]['children'][0]['bindings'] = [['classes',
        f'when {ROOM_AMMO_VALUE} == 1 -> "button button-color-orange", "button button-color-gray"']]
    duration = _row('LocalRoomDuration', 'Local/BattleSettings/Duration', [
        _button('Less', '"-"', 'LocalRoomTimeLess', 54),
        _button('Value', ROOM_TIME_CAPTION, 'LocalRoomTimeDefault', 144),
        _button('More', '"+"', 'LocalRoomTimeMore', 54),
        _button('Endless', '"∞"', 'LocalRoomTimeEndless', 84)], conditional=False)
    teams = _row('LocalRoomTeams', 'Local/BattleSettings/TeamSize', [
        _button('Toggle', f'when {TEAM_VALUE} == 1 -> {label("ThirtyTanks")}, {label("StandardTeams")}',
                'LocalRoomToggleTeams', 190)], conditional=False)
    for row in (teams, duration, ammo):
        row['bindings'] = [['visible', f'{mode_value} < 8']]
    pilot = _row('LocalSensePilot', 'Local/Sense/Watch', [
        _button('Toggle', f'when {ROOM_MODE_VALUE} == 9 -> {label("AmmoOn")}, {label("AmmoOff")}',
                'LocalSenseTogglePilot', 190)], conditional=False)
    pilot['bindings'] = [['visible', f'not localBotSetup and {ROOM_MODE_VALUE} >= 8']]
    bots = [_counter_row(f'LocalRoomBots{team}',
                         f'Local/BattleSettings/{"Allies" if team == 1 else "Enemies"}', value,
                         f'LocalRoomBots{team}Less', f'LocalRoomBots{team}More', conditional=False)
            for team, value in ROOM_BOT_VALUES.items()]
    for row in bots:
        row['bindings'] = [['visible', 'not localBotSetup']]
    difficulty = _difficulty_row('LocalRoomDifficulty', ROOM_DIFFICULTY_VALUE,
                                 'LocalRoomDifficultyNext', conditional=False)
    difficulty['bindings'] = [['visible', 'not localBotSetup']]
    duration_buttons = duration['children'][1]['children'][0]['children']
    duration_buttons[-1]['bindings'] = [['classes',
        f'when {ROOM_MINUTES_VALUE} == 0 -> "button button-color-orange", "button button-color-gray"']]
    for button in duration_buttons:
        if button['name'] in ('Less', 'More'):
            event = button['components']['UIInputEventComponent']['onTouchUpInside']
            button['components']['UILongTapComponent'] = {
                'pressTimeout': .35, 'repeatDelay': .12, 'longTapEvent': event}
    # The native save callback reads this field separately from the notes.
    mode_tag = ('(when localRoomRules == 9 -> "[mode sense_watch] ", '
                'localRoomRules == 8 -> "[mode sense_leakage] ", '
                'localRoomRules == 7 -> "[mode gravitizing] ", '
                'localRoomRules == 6 -> "[mode uprising] ", '
                'localRoomRules == 5 -> "[mode mad_games] ", '
                'localRoomRules == 4 -> "[mode big_boss] ", '
                'localRoomRules == 3 -> "[mode gravity] ", '
                'localRoomRules == 2 -> "[mode supremacy] ", '
                'localRoomRules == 0 -> "[mode elimination] ", "[mode encounter] ")')
    lives_tag = '(when localRoomLives == 1 -> "[lives unlimited] ", "[lives single] ")'
    ammo_tag = (f'(when {ROOM_AMMO_VALUE} == 1 -> "[ammo unlimited] ", '
                'roomInitialAmmo == 1 -> "[ammo limited] ", "")')
    time_tag = ('(when localRoomMinutes < 0 -> "[time default] ", '
                'localRoomMinutes == 0 -> "[time endless] ", "[time " + str(localRoomMinutes) + "] ")')
    bots_tag = (f'"[bots " + str({ROOM_BOT_VALUES[1]}) + ":" + str({ROOM_BOT_VALUES[2]})'
                ' + "] [notes] "')
    teams_tag = f'(when {ROOM_TEAM_VALUE} == 1 -> "[teams 15] ", "")'
    difficulty_tag = (f'(when {ROOM_DIFFICULTY_VALUE} == 0 -> "[difficulty easy] ", '
                      f'{ROOM_DIFFICULTY_VALUE} == 2 -> "[difficulty hard] ", '
                      f'{ROOM_DIFFICULTY_VALUE} == 3 -> "[difficulty unicum] ", '
                      '"[difficulty normal] ")')
    tags = (' + '.join((mode_tag, lives_tag, ammo_tag, time_tag, teams_tag,
                        difficulty_tag, bots_tag)).replace('localRoomRules', ROOM_MODE_VALUE)
            .replace('localRoomLives', ROOM_LIVES_VALUE).replace('localRoomMinutes', ROOM_MINUTES_VALUE))
    options = dict(name='LocalRoomOptions', visible=False, input=False, bindings=[['text', tags]])
    options['class'] = 'UITextField'
    bot_names = ('LocalAllies', 'LocalEnemies', 'LocalDifficulty', 'LocalRules')
    bot_controls = [row for row in rows if row.get('name') in bot_names]
    for i, row in enumerate(bot_controls):
        if row['name'] == 'LocalDifficulty':
            # Existing installs keep the old solo caption unless it is rebuilt too.
            bot_controls[i] = _difficulty_row('LocalDifficulty', 'localDifficulty', 'LocalDifficultyNext')
        if row['name'] in ('LocalAllies', 'LocalEnemies'):
            for button in row['children'][1]['children'][0]['children']:
                if button['name'] in ('Less', 'More'):
                    bindings = button.setdefault('bindings', [])
                    bindings[:] = [binding for binding in bindings if binding[0] != 'input']
    rows[:] = [row for row in rows if row.get('name') not in (*bot_names, 'LocalRoomRules')]
    heading = {'class': 'UIStaticText', 'name': 'LocalSoloBotHeading', 'input': False,
               'classes': 'header4 text-color-white',
               'bindings': [['visible', 'localBotSetup']],
               'components': {
                   'SizePolicy': {'horizontalPolicy': 'PercentOfParent', 'verticalPolicy': 'FixedSize',
                                  'verticalValue': 50.},
                   'UITextComponent': {'text': 'Local/BotsTitle', 'align': ['HCENTER', 'VCENTER']},
               }}
    map_row, = [row for row in rows if row.get('name') == 'Map']
    index = rows.index(map_row) + 1
    # Both paths expose the common controls in the same order.
    rows[index:index] = [heading, *bot_controls, *bots, difficulty, room_rules,
                         duration, lives, ammo, teams, pilot, options]
    return True


def _order_settings_rows(root):
    """Keep every shared tile in the same place in solo and room forms."""
    container, = [node for node in _walk(root) if node.get('name') == 'scrollContainerControl']
    rows = container['children']
    names = (
        # Room-only metadata stays above the shared settings block and remains
        # hidden in the ordinary bot-battle form.
        'Title', 'DescriptionSelect', 'Description',
        'SolSetupPresetRow', 'SolSetupLineupRow', 'SolRoomLineupRow', 'Map',
        'LocalSoloBotHeading', 'LocalAllies', 'LocalRoomBots1', 'LocalEnemies',
        'LocalRoomBots2', 'LocalDifficulty', 'LocalRoomDifficulty', 'LocalRules',
        'LocalRoomRules', 'LocalRoomDuration', 'LocalRoomLives', 'LocalRoomAmmo',
        'LocalRoomTeams', 'LocalSensePilot', 'LocalRoomOptions',
    )
    by_name = {row.get('name'): row for row in rows}
    ordered = [by_name[name] for name in names if name in by_name]
    claimed = {id(row) for row in ordered}
    rows[:] = [*ordered, *(row for row in rows if id(row) not in claimed)]


def _room_bot_hint(description):
    paths = {
        'Container/Caption': 'Local/BattleSettings/RoomBotsCaption',
        'Container/TextFieldContainer/VerticalBox/Background/TextField/Hint':
            'Local/BattleSettings/RoomBotsHint',
    }
    changed = False
    for child in description['children']:
        key = paths.get(child.get('path'))
        if key is None:
            continue
        text = child['components']['UITextComponent']
        if text.get('text') != key:
            text['text'] = key
            changed = True
    return changed


def patch_form(document):
    root, = [n for n in document['Prototypes'] if n.get('name') == 'Content']
    container, = [n for n in _walk(root) if n.get('name') == 'scrollContainerControl']
    fields = {n['name']: n for n in container['children']}
    if set(fields) != {'Title', 'DescriptionSelect', 'Description', 'Map', 'Mode',
                       'Password', 'TeamKill', 'HideEnemyVehicles'}:
        raise ValueError('Unsupported native battle settings form')
    _room_bot_hint(fields['Description'])
    components = root['components']
    if 'UIActionComponent' in components or 'UIDataLocalVarsComponent' in components:
        raise ValueError('Native battle settings already have actions or local state')
    params = components.setdefault('UIDataParamsComponent', {}).setdefault('params', [])
    params += [
        ['int', 'localRecipe', '-1', '-1'],
        ['int', 'localReturnLevels', '1', '1'],
        ['bool', 'localSaved', 'false', 'false']]
    components['UIEventOnDataComponent0'] = {
        'watchedDataExpression': 'localRecipe', 'ifExpression': 'localRecipe >= 0',
        'eventName': 'LocalLoad'}
    components['UIEventOnDataComponent1'] = {
        'watchedDataExpression': 'localSaved', 'ifExpression': 'localSaved',
        'eventName': 'LocalSaved'}
    components['UIActionComponent'] = {'actionsPath': '~res:/'+ACTIONS.removesuffix('.dvpl')}
    components['UIDataLocalVarsComponent'] = {'data': [
        ['bool', 'localBotSetup', 'false'], ['int', 'localAllies', '6'],
        ['int', 'localEnemies', '7'], ['int', 'localDifficulty', '3'],
        ['int', 'localRules', '1'], ['int', 'localLargeTeams', '0']]}
    footer, = [n for n in _walk(root) if n.get('name') == 'CreateRoomButton']
    footer['bindings'] = [['input', 'not localBotSetup or (localRecipe >= 0 and not localSaved)']]
    for name in ('Title', 'DescriptionSelect', 'Description', 'Mode', 'Password', 'TeamKill',
                 'HideEnemyVehicles'):
        bindings = fields[name].setdefault('bindings', [])
        visible = next((binding for binding in bindings if binding[0] == 'visible'), None)
        if visible is None:
            bindings.append(['visible', 'not localBotSetup'])
        else:
            visible[1] = '(' + visible[1] + ') and not localBotSetup'
    allies = _counter_row('LocalAllies', 'Local/BattleSettings/Allies', 'localAllies',
                          'LocalAllyLess', 'LocalAllyMore')
    enemies = _counter_row('LocalEnemies', 'Local/BattleSettings/Enemies', 'localEnemies',
                           'LocalEnemyLess', 'LocalEnemyMore')
    difficulty = _difficulty_row('LocalDifficulty', 'localDifficulty', 'LocalDifficultyNext')
    rules = _row('LocalRules', 'Local/BattleSettings/Rules', [
        _button('Choice', RULES_CAPTION, 'LocalOpenModePicker', 360)])
    container['children'] = [allies, enemies, difficulty, rules, *container['children']]
    _room_rules(root)
    _room_duration_settings(root)
    _mode_picker(root)
    client_battle_setup.patch_form(document, root)
    _order_settings_rows(root)


STANDARD_MODE_KEYS = ('Elimination', 'Encounter', 'Supremacy')
BOT_MODE_KEYS = ('Elimination', 'Encounter', 'Supremacy', 'Gravity', 'BigBoss', 'MadGames', 'Uprising',
                 'Gravitizing')
MODE_KEYS = (*BOT_MODE_KEYS, 'Sense')
MODE_ART = ('regular', 'regular', 'regular', 'moongame', 'bossmode', 'madgames', 'hellgames',
            'gravitizing', 'sense_leakage')
MODE_DESCRIPTION_KEYS = {
    'Elimination': '#arenas:type/noBase/description',
    'Encounter': '#arenas:type/domination/description',
    'Supremacy': '#arenas:type/supremacy/description',
    'Gravity': 'hangar/battleType/moonFightShortDescription',
    'BigBoss': 'hangar/battleType/bossmodeShortDescription',
    'MadGames': 'hangar/battleType/MadGamesShortDescription',
    'Uprising': 'hangar/battleType/hellgamesShortDescription',
    'Gravitizing': 'hangar/battleType/gravitizingShortDescription',
    'Sense': 'Local/BattleSettings/ModeDescriptionSense',
}


def _mode_picker(root):
    """Show a categorized card-grid mode picker over the form while preserving draft settings."""
    local_vars = root['components']['UIDataLocalVarsComponent']['data']
    local_vars[:] = [row for row in local_vars if row[1] not in ('modePickerOpen', 'modePreview', 'modeCategory')]
    local_vars.extend([
        ['bool', 'modePickerOpen', 'false'],
        ['int', 'modePreview', '0'],
        ['int', 'modeCategory', '0'],
    ])
    root['children'][:] = [node for node in root['children'] if node.get('name') != 'LocalModePicker']
    for row in _walk(root):
        if row.get('name') in ('LocalRules', 'LocalRoomRules'):
            choice, = (node for node in _walk(row) if node.get('name') == 'Choice')
            choice['components']['UIInputEventComponent']['onTouchUpInside'] = 'LocalOpenModePicker'
    for child in root['children']:
        visible = next((binding for binding in child.get('bindings', []) if binding[0] == 'visible'), None)
        if visible is None:
            child.setdefault('bindings', []).append(['visible', 'not modePickerOpen'])
        elif 'modePickerOpen' not in visible[1]:
            visible[1] = f'({visible[1]}) and not modePickerOpen'

    def label(name, key, style, top, height):
        return _boss_label(name, key, style, top, height=height)

    def place(control, x, y):
        control['position'] = [float(x), float(y)]
        return control

    def artwork(art, x, y, width, height):
        return {
            'class': 'UIControl', 'name': 'Artwork', 'input': False,
            'position': [x, y], 'size': [width, height],
            'components': {'UITextureComponent': {
                'spritePath': f'~res:/Gfx/UI/Hangar/GameTypes/battle-type_{art}',
                'drawType': 'DRAW_SCALE_TO_RECT'}},
        }

    def title_expr(key):
        if key == 'Sense':
            return 'localize("Local/Sense/Title")'
        base = f'localize("Local/BattleSettings/{key}")'
        if key == 'Encounter':
            return f'when localBotSetup -> localize("Local/BattleSettings/Capture"), {base}'
        return base

    def desc_expr(key):
        return f'localize("{MODE_DESCRIPTION_KEYS.get(key, f"Local/BattleSettings/ModeDescription{key}")}")'

    def make_card(prefix, index, key, art, col, row_idx):
        card_w, card_h = 256., 104.
        gap_x, gap_y = 14., 12.
        x = 22. + col * (card_w + gap_x)
        y = row_idx * (card_h + gap_y)
        card_title = _boss_label('Title', key, 'header3 text-color-white', 10.,
                                 align='LEFT', left=86., right=10., height=30.)
        card_title['bindings'] = [['UITextComponent.text', title_expr(key)]]
        card_desc = _boss_label('Summary', f'ModeDescription{key}', 'text2-small text-color-white', 40.,
                                align='LEFT', left=86., right=10., height=52.)
        card_desc['bindings'] = [['UITextComponent.text', desc_expr(key)]]
        card_desc['components']['UITextComponent']['multiline'] = 'MULTILINE_ENABLED'
        card_desc['components']['UITextComponent']['align'] = ['LEFT', 'TOP']
        card_desc['components']['UITextComponent']['color'] = [.78, .85, .90, 1.]
        selected_frame = {
            'class': 'UIControl', 'name': 'SelectedBorder', 'input': False,
            'position': [0., 0.], 'size': [card_w, card_h],
            'bindings': [['visible', f'modePreview == {index}']],
            'components': {'Background': {'drawType': 'DRAW_FILL', 'color': [1.0, .54, .14, 1.]}},
        }
        inner = {
            'class': 'UIControl', 'name': 'Inner', 'input': False,
            'position': [2., 2.], 'size': [card_w - 4., card_h - 4.],
            'components': {'Background': {'drawType': 'DRAW_FILL', 'color': [.08, .11, .14, 1.]}},
            'children': [
                artwork(art, 4., 4., 72., 92.),
                card_title,
                card_desc,
            ],
        }
        card = {
            'class': 'UIControl', 'name': f'{prefix}Card{index}', 'input': True,
            'position': [x, y], 'size': [card_w, card_h],
            'components': {
                'Background': {'drawType': 'DRAW_FILL', 'color': [.17, .24, .30, 1.]},
                'UIInputEventComponent': {'onTouchUpInside': f'LocalPreviewMode{index}'},
                'Sound': {'touchUpInside': 'GUI/buttons/choose'},
            },
            'children': [selected_frame, inner],
        }
        if key == 'Sense':
            card['bindings'] = [['visible', 'not localBotSetup']]
        return card

    def build_grid(name, category_index, indices):
        cards = [
            make_card(name, idx, MODE_KEYS[idx], MODE_ART[idx], pos % 3, pos // 3)
            for pos, idx in enumerate(indices)
        ]
        return {
            'class': 'UIControl', 'name': name, 'input': False,
            'position': [0., 124.], 'size': [840., 348.],
            'bindings': [['visible', f'modeCategory == {category_index}']],
            'children': cards,
        }

    all_indices = list(range(len(MODE_KEYS)))
    std_indices = [i for i, key in enumerate(MODE_KEYS) if key in STANDARD_MODE_KEYS]
    fun_indices = [i for i, key in enumerate(MODE_KEYS) if key not in STANDARD_MODE_KEYS]

    grids = [
        build_grid('GridAll', 0, all_indices),
        build_grid('GridStandard', 1, std_indices),
        build_grid('GridFun', 2, fun_indices),
    ]

    cat_tabs = []
    cat_specs = (
        (0, 'ModeCatAll', 'LocalModeCat0'),
        (1, 'ModeCatStandard', 'LocalModeCat1'),
        (2, 'ModeCatFun', 'LocalModeCat2'),
    )
    cat_w, cat_gap = 256., 14.
    for cat_idx, str_key, event_name in cat_specs:
        tab = _button(str_key, f'localize("Local/BattleSettings/{str_key}")', event_name, cat_w)
        tab['size'] = [cat_w, 44.]
        tab['components']['SizePolicy']['verticalValue'] = 44.
        tab['bindings'] = [[
            'classes',
            f'when modeCategory == {cat_idx} -> "button button-color-orange", "button button-color-gray"',
        ]]
        cat_tabs.append(place(tab, 22. + cat_idx * (cat_w + cat_gap), 66.))

    summary_panels = []
    for index, key in enumerate(MODE_KEYS):
        summary_label = _boss_label('Text', f'ModeDescription{key}', 'text2-small text-color-white', 4.,
                                    align='LEFT', left=14., right=14., height=36.)
        summary_label['bindings'] = [[
            'UITextComponent.text',
            f'({title_expr(key)}) + " — " + {desc_expr(key)}',
        ]]
        summary_panels.append({
            'class': 'UIControl', 'name': f'ModeSummaryRow{index}', 'input': False,
            'position': [22., 480.], 'size': [796., 44.],
            'bindings': [['visible', f'modePreview == {index}']],
            'components': {'Background': {'drawType': 'DRAW_FILL', 'color': [.055, .08, .10, 1.]}},
            'children': [summary_label],
        })

    select_btn = _button('Select', 'localize("Local/BattleSettings/ModeSelect")', 'LocalApplyModePicker', 190)
    select_btn['classes'] = 'button button-color-orange'

    root['children'].append({
        'class': 'UIControl', 'name': 'LocalModePicker', 'input': False,
        'bindings': [['visible', 'modePickerOpen']],
        'components': {
            'IgnoreLayout': {},
            'Anchor': {f'{edge}AnchorEnabled': True for edge in ('left', 'right', 'top', 'bottom')},
            'Background': {'drawType': 'DRAW_FILL', 'color': [.045, .06, .07, 1.]},
            'UIShortcutEventComponent': {'shortcuts':
                'LocalCloseModePicker, Escape; LocalApplyModePicker, Enter; '
                'LocalPreviousMode, Left; LocalNextMode, Right', 'escape': 'LocalCloseModePicker'},
        },
        'children': [{
            'class': 'UIControl', 'name': 'Carousel', 'input': False, 'size': [840., 614.],
            'components': {
                'Anchor': {'hCenterAnchorEnabled': True, 'vCenterAnchorEnabled': True},
                'Background': {'drawType': 'DRAW_FILL', 'color': [.09, .12, .14, 1.]},
            },
            'children': [
                label('Heading', 'Rules', 'header2 text-color-white', 12., 44.),
                *cat_tabs,
                *grids,
                *summary_panels,
                place(_button('Cancel', 'localize("Local/BattleSettings/ModeCancel")',
                              'LocalCloseModePicker', 190), 221, 540),
                place(select_btn, 429, 540),
            ],
        }],
    })


def standalone_screen(source):
    import yaml

    document = yaml.safe_load(dvpl.read(source))
    screen, = (control for control in document['Controls'] if control['name'] == 'Screen')
    screen['children'].append({
        'path': 'Header/menuButton',
        'input': True,
        'components': {'UIInputEventComponent': {'onTouchUpInside': 'BACK_EVENT'}},
    })
    return dvpl.encode(yaml.safe_dump(document, sort_keys=False).encode())


def extra_resources():
    actions = '''action LocalLoad()
{
    ChangeData(localBotSetup, true);
    ChangeData(localFlags, int(localRecipe / @RULES_BASE@));
    ChangeData(localValue, localRecipe % @RULES_BASE@);
    ChangeData(localAllies, localValue % 10);
    ChangeData(localEnemies, int(localValue / 10) % 10);
    ChangeData(localDifficulty, int(localValue / 100) % 10);
    ChangeData(localRules, int(localValue / 1000) % 10);
    ChangeData(localLargeTeams, int(localFlags / 256) % 2);
    if (int(localFlags / 256) % 2 == 1)
    {
        ChangeData(localAllies, when localValue % 100 == 76 -> 14, localValue % 100);
        ChangeData(localEnemies, @LARGE_BOT_TOTAL@ - localAllies);
    }
    ChangeData(roomLivesOverride, localFlags % 2);
    ChangeData(roomAmmoOverride, int(localFlags / 2) % 2);
    ChangeData(roomMinutesOverride, int((localFlags % 256) / 4) - 1);
    DirectEvent("LocalSync", ".");
}
action LocalSaved()
{
    Event("SolbreakerSettingsSaved", arg1=localReturnLevels);
}
action LocalSync()
{
    if (localBotSetup)
    {
        ChangeProperty("**/Title/Container/TextFieldContainer/VerticalBox/Background/TextField", "", "text", "@TITLE@");
        ChangeProperty("**/Description/Container/TextFieldContainer/VerticalBox/Background/TextField", "", "text", "@PREFIX@" + str(localAllies)
            + "/" + str(localEnemies) + "/" + str(localDifficulty) + "/" + str(localRules)
            + "/" + str(@ROOM_LIVES@) + "/" + str(@ROOM_MINUTES@) + "/" + str(@ROOM_AMMO@)
            + "/" + str(localLargeTeams));
    }
}
action LocalDifficultyNext()
{
    if (localDifficulty >= @MAX_DIFFICULTY@) { ChangeData(localDifficulty, 0); }
    else { ChangeData(localDifficulty, localDifficulty + 1); }
    DirectEvent("LocalSync", ".");
}
action LocalOpenModePicker()
{
    ChangeData(modePreview, when localBotSetup -> localRules, @ROOM_MODE@ >= 8 -> 8, @ROOM_MODE@);
    ChangeData(modeCategory, 0);
    ChangeData(modePickerOpen, true);
}
action LocalModeCat0() { ChangeData(modeCategory, 0); }
action LocalModeCat1() { ChangeData(modeCategory, 1); }
action LocalModeCat2() { ChangeData(modeCategory, 2); }
action LocalCloseModePicker() { ChangeData(modePickerOpen, false); }
action LocalSenseTogglePilot() { ChangeData(roomModeOverride, when @ROOM_MODE@ == 9 -> 8, 9); }
action LocalPreviousMode() { ChangeData(modePreview, (modePreview + @MODE_COUNT@ - 1) % @MODE_COUNT@); }
action LocalNextMode() { ChangeData(modePreview, (modePreview + 1) % @MODE_COUNT@); }
action LocalApplyModePicker()
{
    if (localBotSetup) { ChangeData(localRules, modePreview); DirectEvent("LocalSync", "."); }
    else { ChangeData(roomModeOverride, when modePreview == 8 and @ROOM_MODE@ == 9 -> 9, modePreview); }
    ChangeData(modePickerOpen, false);
}
action LocalNoop() {}
action LocalRoomSingleLife() { ChangeData(roomLivesOverride, 0); DirectEvent("LocalSync", "."); }
action LocalRoomUnlimitedLives() { ChangeData(roomLivesOverride, 1); DirectEvent("LocalSync", "."); }
action LocalRoomToggleAmmo() { ChangeData(roomAmmoOverride, 1 - @ROOM_AMMO@); DirectEvent("LocalSync", "."); }
action LocalRoomDifficultyNext()
{
    ChangeData(roomDifficultyOverride, when @ROOM_DIFFICULTY@ >= @MAX_DIFFICULTY@ -> 0, @ROOM_DIFFICULTY@ + 1);
}
action LocalRoomTimeLess()
{
    ChangeData(roomMinutesOverride, when @ROOM_MINUTES@ <= 0 -> 6, max(1, @ROOM_MINUTES@ - 1));
    DirectEvent("LocalSync", ".");
}
action LocalRoomTimeMore()
{
    ChangeData(roomMinutesOverride, when @ROOM_MINUTES@ <= 0 -> 8, min(@MAX_ROOM_MINUTES@, @ROOM_MINUTES@ + 1));
    DirectEvent("LocalSync", ".");
}
action LocalRoomTimeDefault() { ChangeData(roomMinutesOverride, -1); DirectEvent("LocalSync", "."); }
action LocalRoomTimeEndless() { ChangeData(roomMinutesOverride, 0); DirectEvent("LocalSync", "."); }
action LocalRoomToggleTeams()
{
    if (localBotSetup)
    {
        if (localLargeTeams == 1)
        {
            ChangeData(localLargeTeams, 0);
            ChangeData(localAllies, 6);
            ChangeData(localEnemies, 7);
        }
        else
        {
            ChangeData(localLargeTeams, 1);
            ChangeData(localAllies, 14);
            ChangeData(localEnemies, 15);
        }
        DirectEvent("LocalSync", ".");
    }
    else { ChangeData(roomTeamOverride, 1 - @ROOM_TEAM@); }
}
'''
    actions = actions.replace('@TITLE@', TITLE).replace('@PREFIX@', PREFIX)
    actions = actions.replace('@ROOM_MODE@', ROOM_MODE_VALUE).replace('@ROOM_MINUTES@', ROOM_MINUTES_VALUE)
    actions = actions.replace('@ROOM_AMMO@', ROOM_AMMO_VALUE).replace('@ROOM_LIVES@', ROOM_LIVES_VALUE)
    actions = actions.replace('@ROOM_DIFFICULTY@', ROOM_DIFFICULTY_VALUE)
    actions = actions.replace('@MAX_DIFFICULTY@', str(len(DIFFICULTY_KEYS) - 1))
    actions = actions.replace('@ROOM_TEAM@', ROOM_TEAM_VALUE)
    actions = actions.replace('@MODE_COUNT@', f'(when localBotSetup -> {len(BOT_MODE_KEYS)}, {len(MODE_KEYS)})')
    actions = actions.replace('@RULES_BASE@', str(1 << RULES_SHIFT))
    actions = actions.replace('@LARGE_BOT_TOTAL@', str(LARGE_TEAM_SIZE))
    for name, delta, standard in (
        ('AllyLess', -1, 'ChangeData(localAllies, max(0, localAllies - 1));'),
        ('AllyMore', 1, 'ChangeData(localAllies, min(6, localAllies + 1));'),
        ('EnemyLess', 1, 'ChangeData(localEnemies, max(1, localEnemies - 1));'),
        ('EnemyMore', -1, 'ChangeData(localEnemies, min(7, localEnemies + 1));'),
    ):
        actions += f"""
action Local{name}()
{{
    if (localLargeTeams == 1)
    {{
        ChangeData(localAllies, min({LARGE_TEAM_SIZE - 1}, max(0, localAllies + ({delta}))));
        ChangeData(localEnemies, {LARGE_TEAM_SIZE} - localAllies);
    }}
    else {{ {standard} }}
    DirectEvent("LocalSync", ".");
}}
"""
    for team, value in ROOM_BOT_VALUES.items():
        actions += f"""
action LocalRoomBots{team}Less() {{ ChangeData(roomBots{team}Override, max(0, {value} - 1)); }}
action LocalRoomBots{team}More() {{ ChangeData(roomBots{team}Override, min({ROOM_BOT_LIMIT}, {value} + 1)); }}
"""
    actions += ''.join(f'action LocalPreviewMode{i}() {{ ChangeData(modePreview, {i}); }}\n'
                       for i in range(len(MODE_KEYS)))
    boss_actions = ''.join(f'action SolPick{i}() {{ ChangeData(solRole, solRole + 10 - solRole % 10 + {i}); }}\n'
                           for i in range(1, len(BOSS_CARDS) + 1))
    boss_actions += ''.join(f'action SolLevel{i}() {{ ChangeData(solRoleLevel, {i}); }}\n'
                            for i in range(1, big_boss.ROLE_LEVEL_COUNT + 1))
    boss_actions += 'action SolRespawn() { ChangeData(solRespawn, solRespawn + 1); }\n'
    boss_actions += 'action SolChangeTank() { ChangeData(solChangeTank, solChangeTank + 1); }\n'
    boss_actions += client_practice_picker.actions()
    return {ACTIONS: dvpl.encode(actions.replace('@MAX_ROOM_MINUTES@', str(MAX_ROOM_MINUTES)).encode()),
            BOSS_ACTIONS: dvpl.encode(boss_actions.encode())}


STRINGS = {
    'en': {'Settings': 'Battle settings', 'Kind': 'Battle type', 'Room': 'Training room', 'Allies': 'Allied bots',
           'Enemies': 'Enemy bots', 'Difficulty': 'Bot difficulty', 'Rules': 'Battle rules',
           'Easy': 'Easy', 'Normal': 'Normal', 'Hard': 'Hard', 'Unicum': 'Unicum', 'Capture': 'Base capture',
           'Elimination': 'Elimination', 'Encounter': 'Encounter',
           'Supremacy': 'Supremacy', 'Gravity': 'Gravity Force', 'BigBoss': 'Big Boss', 'MadGames': 'Mad Games',
           'Uprising': 'Uprising', 'Gravitizing': 'Gravitizing',
           'Save': 'Save', 'Saved': 'Settings saved', 'Create': 'Create',
           'Lives': 'Lives per tank', 'Duration': 'Battle duration', 'Minutes': 'min', 'ModeDefault': 'Mode default',
           'SingleLife': 'One life', 'Endless': 'Unlimited', 'NoTimer': 'No limit',
           'UnlimitedAmmo': 'Unlimited ammo', 'AmmoOn': 'On', 'AmmoOff': 'Off',
           'TeamSize': 'Battle size', 'StandardTeams': 'Standard', 'ThirtyTanks': '30 tanks',
           'RoomBotsCaption': 'Description',
           'RoomBotsHint': 'Optional', 'RoomBots1': 'Team 1 bots', 'RoomBots2': 'Team 2 bots',
           'RoomHeaderBots': 'Bots', 'RoomHeaderTime': 'Time', 'RoomHeaderDifficulty': 'Difficulty'},
    'ru': {'Settings': 'Настройки боя', 'Kind': 'Тип боя', 'Room': 'Тренировочная комната', 'Allies': 'Союзные боты',
           'Enemies': 'Боты противника', 'Difficulty': 'Сложность ботов', 'Rules': 'Правила боя',
           'Easy': 'Лёгкая', 'Normal': 'Обычная', 'Hard': 'Сложная', 'Unicum': 'Уникум', 'Capture': 'Захват базы',
           'Elimination': 'Перестрелка', 'Encounter': 'Встречный бой',
           'Supremacy': 'Превосходство', 'Gravity': 'Гравитация', 'BigBoss': 'Большой босс', 'MadGames': 'Безумные игры',
           'Uprising': 'Возрождение', 'Gravitizing': 'Гравитайзинг',
           'Save': 'Сохранить', 'Saved': 'Настройки сохранены', 'Create': 'Создать',
           'Lives': 'Жизни на танк', 'Duration': 'Время боя', 'Minutes': 'мин', 'ModeDefault': 'По режиму',
           'SingleLife': 'Одна жизнь', 'Endless': 'Без ограничений', 'NoTimer': 'Без лимита',
           'UnlimitedAmmo': 'Бесконечные снаряды', 'AmmoOn': 'Вкл.', 'AmmoOff': 'Выкл.',
           'TeamSize': 'Размер боя', 'StandardTeams': 'Обычный', 'ThirtyTanks': '30 танков',
           'RoomBotsCaption': 'Описание',
           'RoomBotsHint': 'Необязательно', 'RoomBots1': 'Боты команды 1', 'RoomBots2': 'Боты команды 2',
           'RoomHeaderBots': 'Боты', 'RoomHeaderTime': 'Время', 'RoomHeaderDifficulty': 'Сложность'}}


STRINGS['en'].update(PolygonSettings='Polygon settings', ModeCancel='Cancel', ModeSelect='Select', ModeTabMadGames='Mad Games',
                     ModeCatAll='All modes', ModeCatStandard='Standard', ModeCatFun='Fun modes',
                     ModeDescriptionSense='Free-for-all with random abilities, respawns and map voting.',
                     ModeDescriptionElimination='Destroy the enemy team.',
                     ModeDescriptionEncounter='Capture the base or destroy the enemy team.',
                     ModeDescriptionSupremacy='Capture control points to earn team points.',
                     ModeDescriptionGravity='Low gravity and a jump ability.',
                     ModeDescriptionGravitizing='Low gravity, three lives and a choice of upgrades after death.',
                     ModeDescriptionBigBoss='Five roles with special abilities and respawns.',
                     ModeDescriptionMadGames='Speed boosts, dashes and reinforced ramming.',
                     ModeDescriptionUprising='Three lives and abilities that grow stronger between respawns.')
STRINGS['ru'].update(PolygonSettings='Настройки Полигона', ModeCancel='Отмена', ModeSelect='Выбрать', ModeTabMadGames='Безумие',
                     ModeCatAll='Все режимы', ModeCatStandard='Обычные', ModeCatFun='Фан-режимы',
                     ModeDescriptionSense='Каждый за себя, случайные способности, возрождение и голосование за карту.',
                     ModeDescriptionElimination='Уничтожь команду противника.',
                     ModeDescriptionEncounter='Захвати базу или уничтожь противников.',
                     ModeDescriptionSupremacy='Захватывай точки и набирай очки команды.',
                     ModeDescriptionGravity='Низкая гравитация и прыжок танка.',
                     ModeDescriptionGravitizing='Низкая гравитация, три жизни и выбор усилений после гибели.',
                     ModeDescriptionBigBoss='Пять ролей со способностями и возрождениями.',
                     ModeDescriptionMadGames='Ускорение, рывки и усиленный таран.',
                     ModeDescriptionUprising='Три жизни и выбор усилений перед возрождением.')


for locale, respawn, title in (('en', 'RESPAWN', 'Choose a role'), ('ru', 'РЕСПАВН', 'Выбери роль')):
    strings = STRINGS[locale]
    strings['ChangeTank'] = 'СМЕНИТЬ ТАНК' if locale == 'ru' else 'CHANGE TANK'
    strings['ReturnToBattle'] = 'ВЕРНУТЬСЯ В БОЙ' if locale == 'ru' else 'RETURN TO BATTLE'
    strings.update(Respawn=respawn, BossRoleTitle=title,
                   BossRoleLevel='Role level' if locale == 'en' else 'Уровень роли')
    for index, (_, en_name, ru_name, en_ability, ru_ability, stats) in enumerate(BOSS_CARDS, 1):
        prefix = f'BossRole{index}'
        strings[prefix] = f'{index}  {en_name if locale == "en" else ru_name}'
        strings[prefix + 'Ability'] = en_ability if locale == 'en' else ru_ability
        for row, (en_label, ru_label, value, *units) in enumerate(stats, 1):
            unit = ' ' + units[locale == 'ru'] if units else ''
            strings[f'{prefix}Label{row}'] = en_label if locale == 'en' else ru_label
            key = f'{prefix}Value{row}'
            if isinstance(value, tuple):
                for level, amount in enumerate(value, 1):
                    strings[f'{key}L{level}'] = amount + unit
            else:
                strings[key] = value + unit

# Keep mixed-case titles for the desktop launcher before the DAVA
# controls below convert headings to uppercase.
BOT_MODE_NAMES = {locale: tuple(labels[key] for key in BOT_MODE_KEYS) for locale, labels in STRINGS.items()}
BOT_DIFFICULTY_NAMES = {locale: {key: labels[key.capitalize()] for key in DIFFICULTY_KEYS}
                        for locale, labels in STRINGS.items()}

for translations in STRINGS.values():
    for key, value in translations.items():
        if (key not in ('Saved', 'Minutes', 'RoomBotsHint')
                and not key.startswith('ModeDescription')
                and not (key.startswith('BossRole') and 'Value' in key)):
            translations[key] = value.upper()


def _boss_actions(root, *names):
    root['components']['UIActionComponent'] = {'actionsPath': '~res:/'+BOSS_ACTIONS.removesuffix('.dvpl')}
    root['components']['UIDataLocalVarsComponent'] = {'data': [['int', name, '0'] for name in names]}


def _boss_value(name, expression):
    return dict(name=name, **{'class': 'UITextField'}, visible=False, input=False,
                bindings=[['text', f'str({expression})']])


def _boss_label(name, key, style, top, *, align='HCENTER', left=7., right=7., height=22.):
    return {
        'class': 'UIControl', 'name': name, 'input': False, 'size': [140., height],
        'classes': style,
        'components': {
            'Anchor': {'leftAnchorEnabled': True, 'leftAnchor': left,
                       'rightAnchorEnabled': True, 'rightAnchor': right,
                       'topAnchorEnabled': True, 'topAnchor': top},
            'UITextComponent': {'align': [align, 'VCENTER'], 'fitting': 'FITTING_REDUCE',
                                'color': [1., 1., 1., 1.], 'colorInheritType': 'COLOR_IGNORE_PARENT'},
            'StyleSheet': {'styles': '~res:/UI/Screens/Fonts.yaml'},
        },
        'bindings': [['UITextComponent.text', f'localize("Local/BattleSettings/{key}")']],
    }


def patch_boss_screen(document):
    root, = document['Prototypes']
    _boss_actions(root, 'solRole')
    root['components']['UIDataLocalVarsComponent']['data'].append(['int', 'solRoleLevel', '1'])
    # The client resolves the original prototypes from its own installed resources.
    document.setdefault('ImportedPackages', []).extend((
        '~res:/UI/Screens/Battle/OptionalHUDControls/BossmodeAbility.yaml',
        '~res:/UI/Screens/Common/StyledButton.yaml',
    ))
    centered = {'hCenterAnchorEnabled': True}
    edges = {f'{edge}AnchorEnabled': True for edge in ('left', 'right', 'top', 'bottom')}
    detail = 'AbilityButton/Content/AbilityDetailContainer'
    cards = []
    for index, (icon, *_, stats) in enumerate(BOSS_CARDS, 1):
        prefix = f'BossRole{index}'
        rows = []
        for row, (_, _, value, *_) in enumerate(stats, 1):
            key = f'"Local/BattleSettings/{prefix}Value{row}"'
            if isinstance(value, tuple):
                key += ' + "L" + str(solRoleLevel)'
            rows.append({
                'prototype': 'BossmodeAbility/AbilityParam', 'name': f'Stat{row}',
                'size': [170., 32.],
                'components': {
                    'LinearLayout': {'enabled': False},
                    'SizePolicy': {'horizontalPolicy': 'PercentOfParent', 'horizontalValue': 100.,
                                   'verticalPolicy': 'FixedSize', 'verticalValue': 32.},
                },
                'children': [
                    {'path': 'Descr', 'classes': 'text2-small text-color-white-70', 'size': [112., 32.], 'components': {
                        'Anchor': {'leftAnchorEnabled': True, 'leftAnchor': 12.,
                                   'rightAnchorEnabled': True, 'rightAnchor': 47.,
                                   'topAnchorEnabled': True, 'topAnchor': 0.},
                        'SizePolicy': {'horizontalPolicy': 'Ignore', 'verticalPolicy': 'Ignore'},
                        'UITextComponent': {'align': ['LEFT', 'VCENTER'],
                                            'multiline': 'MULTILINE_DISABLED', 'fitting': 'FITTING_REDUCE'}},
                     'bindings': [['UITextComponent.text',
                                   f'localize("Local/BattleSettings/{prefix}Label{row}")']]},
                    {'path': 'Value', 'size': [38., 32.], 'components': {
                        'Anchor': {'rightAnchorEnabled': True, 'rightAnchor': 12.,
                                   'topAnchorEnabled': True, 'topAnchor': 0.},
                        'SizePolicy': {'horizontalPolicy': 'Ignore', 'verticalPolicy': 'Ignore'},
                        'UITextComponent': {'align': ['RIGHT', 'VCENTER']}},
                     'bindings': [['UITextComponent.text',
                                   f'localize({key})']]},
                ],
            })
        ability = _boss_label('Ability', prefix + 'Ability', 'text3-small text-color-white', 100.)
        ability['components']['IgnoreLayout'] = {}
        cards.append({
            'prototype': 'BossmodeAbility/Ability', 'name': f'Role{index}', 'size': [170., 226.],
            'components': {
                'SizePolicy': {'horizontalPolicy': 'Formula',
                               'horizontalFormula': f'(parent - {8 * (len(BOSS_CARDS) - 1)}) / {len(BOSS_CARDS)}',
                               'verticalPolicy': 'FixedSize', 'verticalValue': 226.},
            },
            'children': [
                {'path': 'AbilityButton', 'input': True, 'classes': 'button-choose-sound',
                 'components': {'SizePolicy': {'horizontalPolicy': 'PercentOfParent',
                                               'verticalPolicy': 'PercentOfParent'},
                                'UIInputEventComponent': {'onTouchUpInside': f'SolPick{index}'}}},
                {'path': 'AbilityButton/Content', 'components': {
                    'LinearLayout': {'padding': '0', 'spacing': 0.},
                    'SizePolicy': {'horizontalPolicy': 'PercentOfParent', 'verticalPolicy': 'PercentOfParent'}},
                 'children': [ability]},
                {'path': 'AbilityButton/Content/Fade', 'components': {
                    'SizePolicy': {'horizontalPolicy': 'PercentOfParent', 'verticalValue': 146.}}},
                {'path': 'AbilityButton/Content/Background', 'components': {
                    'Anchor': {'topAnchor': 48.},
                    'SizePolicy': {'verticalPolicy': 'Formula', 'verticalFormula': 'parent - 48'}}},
                {'path': detail, 'classes': '', 'components': {
                    'LinearLayout': {'orientation': 'TopDown', 'spacing': 0.},
                    'SizePolicy': {'horizontalPolicy': 'PercentOfParent', 'verticalPolicy': 'FixedSize',
                                   'verticalValue': 123.}}},
                {'path': detail + '/icon', 'components': {
                    'Background': {'drawType': 'DRAW_SCALE_PROPORTIONAL_ONE',
                                   'sprite': ('~res:/SolbreakerSupply/role' if icon == 'supply' else
                                              f'~res:/Gfx/Shared/HUD/bossmode/icon_role-{icon}_s')},
                    'SizePolicy': {'horizontalValue': 70., 'verticalValue': 70.}}},
                {'path': detail + '/Spacer', 'components': {
                    'SizePolicy': {'verticalValue': 4.}}},
                {'path': detail + '/BossmodeAbilityType', 'visible': False,
                 'components': {'IgnoreLayout': {}}},
                {'path': detail + '/AbilityName', 'size': [156., 24.], 'components': {
                    'SizePolicy': {'horizontalPolicy': 'PercentOfParent', 'horizontalValue': 94.,
                                   'verticalPolicy': 'FixedSize', 'verticalValue': 24.},
                    'UITextComponent': {'align': ['HCENTER', 'VCENTER'], 'fitting': 'FITTING_REDUCE'}},
                 'bindings': [['UITextComponent.text', f'localize("Local/BattleSettings/{prefix}")']]},
                {'path': detail + '/AbilityDescription', 'visible': False,
                 'components': {'IgnoreLayout': {}}},
                {'path': 'AbilityButton/Content/AbilityParamsContainer', 'children': rows},
            ],
        })
    levels = []
    for level in range(1, big_boss.ROLE_LEVEL_COUNT + 1):
        button = _button(f'Level{level}', f'"{level}"', f'SolLevel{level}', 42)
        button['components']['SizePolicy']['verticalValue'] = 30.
        button['bindings'] = [['classes', f'when solRoleLevel == {level} -> '
                               '"button button-color-orange", "button button-color-gray"']]
        levels.append(button)
    panel = {
        'class': 'UIControl', 'name': 'RoleSelection', 'input': False, 'size': [1060., 325.],
        'components': {
            'Anchor': dict(centered, vCenterAnchorEnabled=True, vCenterAnchor=59.),
            'SizePolicy': {'horizontalPolicy': 'Formula', 'horizontalFormula': 'min(parent - 24, 1060)'},
        },
        'children': [
            _boss_label('Title', 'BossRoleTitle', 'header0 text-color-white', 0., height=30.),
            _boss_label('LevelTitle', 'BossRoleLevel', 'text2-small text-color-white', 31.),
            {'class': 'UIControl', 'name': 'Levels', 'input': False,
             'components': {
                 'Anchor': dict(centered, topAnchorEnabled=True, topAnchor=54.),
                 'LinearLayout': {'spacing': 5.},
                 'SizePolicy': {'horizontalPolicy': 'PercentOfChildrenSum',
                                'verticalPolicy': 'PercentOfMaxChild'},
             },
             'children': levels},
            {'class': 'UIControl', 'name': 'Cards', 'input': False,
             'components': {
                 'Anchor': {'leftAnchorEnabled': True, 'rightAnchorEnabled': True,
                            'topAnchorEnabled': True, 'topAnchor': 96.},
                 'LinearLayout': {'spacing': 8.},
                 'SizePolicy': {'verticalPolicy': 'PercentOfMaxChild'},
             },
             'children': cards},
        ],
    }
    # Native code toggles this root, including the dimmer, as one unit.
    root['children'].insert(-1, {
        'class': 'UIControl', 'name': 'SolBossPicker', 'visible': False, 'input': False,
        'components': {'Anchor': edges, 'StyleSheet': {'styles': '~res:/UI/Screens/Fonts.yaml'},
                       'Background': {'drawType': 'DRAW_FILL', 'color': [.025, .035, .045, .57]}},
        'children': [panel, _boss_value('SolRoleValue', 'solRole'),
                     _boss_value('SolRoleLevel', 'solRoleLevel')],
    })


def patch_boss_menu(document):
    from copy import deepcopy
    root, = document['Prototypes']
    _boss_actions(root, 'solRespawn', 'solChangeTank')
    buttons = next(node for node in _walk(root) if node.get('path') == 'Middle/VerticalBox')['children']
    exit_button = next(button for button in buttons if button.get('name') == 'exitButton')
    respawn = deepcopy(exit_button)
    respawn.update(name='SolRespawnButton', visible=False, classes='button button-color-blue')
    respawn['components']['UIInputEventComponent'] = {'onTouchUpInside': 'SolRespawn'}
    respawn['children'][0]['components']['UITextComponent']['text'] = 'Local/BattleSettings/Respawn'
    buttons.insert(buttons.index(exit_button) + 1, respawn)
    root['children'].append(_boss_value('SolRespawnValue', 'solRespawn'))
    change_tank = deepcopy(respawn)
    change_tank.update(name='SolChangeTankButton', classes='button button-color-gray')
    change_tank['components']['UIInputEventComponent'] = {'onTouchUpInside': 'SolChangeTank'}
    change_tank['children'][0]['components']['UITextComponent']['text'] = 'Local/BattleSettings/ChangeTank'
    buttons.insert(buttons.index(respawn) + 1, change_tank)
    root['children'].append(_boss_value('SolChangeTankValue', 'solChangeTank'))
    client_practice_picker.patch_menu(document, root, buttons)


def _room_header(document):
    root, = [node for node in document['Prototypes'] if node.get('name') == 'ScreenContainer']
    header, = [node for node in _walk(root) if node.get('name') == 'HorizContainer2']
    mode, = [node for node in _walk(header) if node.get('name') == 'ModeTxt']
    mode['bindings'] = [['UITextComponent.text', ROOM_RULES_CAPTION.replace(
        ROOM_MODE_VALUE, '(when roomHeaderMode < 0 -> 1, roomHeaderMode)')]]
    level, = [node for node in _walk(header) if node.get('name') == 'LevelTxt']
    level['components']['UITextComponent']['text'] = ''

    notes, = [node for node in _walk(root) if node.get('name') == 'HorizContainer1']
    notes['components']['LinearLayout']['dynamicSpacing'] = False
    # Reserve separate widths for the label and text, including the row's padding and gap.
    for name, share in (('DescLab', '0.25'), ('DescTxt', '0.75')):
        child, = [node for node in notes['children'] if node.get('name') == name]
        child['components']['SizePolicy'].update(
            horizontalPolicy='Formula', horizontalFormula=f'max(0, (parent - 30) * {share})')
    return root, header


def patch_room(document):
    """Keep room metadata in its own row below map/mode so it never overlaps Description."""
    root, header = _room_header(document)
    panel, = [node for node in _walk(root) if node.get('name') == 'DescriptionPanel']
    params = root['components']['UIDataParamsComponent']['params']
    room_params = tuple((f'roomHeader{name}', default) for name, default in
                        (('Mode', -1), ('Minutes', -1), ('Bots1', 0), ('Bots2', 0),
                         ('Difficulty', 1)))
    names = {name for name, _ in room_params}
    params[:] = [row for row in params if row[1] not in names]
    params.extend(['int', name, str(default), str(default)] for name, default in room_params)
    header['children'][:] = [child for child in header['children']
                             if child.get('name') != 'RoomOptionsSummary']
    flow = header.get('components', {}).get('FlowLayout')
    if isinstance(flow, dict):
        flow['hDynamicSpacing'] = False
        flow['hSpacing'] = 24.0
    panel['children'][:] = [child for child in panel['children']
                            if child.get('name') != 'RoomOptionsSummaryRow']
    summary = {
        'class': 'UIStaticText', 'name': 'RoomOptionsSummary',
        'classes': 'text2 text-color-blue', 'input': False,
        'components': {'UITextComponent': {'colorInheritType': 'COLOR_IGNORE_PARENT'},
                       'SizePolicy': {'horizontalPolicy': 'PercentOfContent',
                                      'verticalPolicy': 'PercentOfContent'}},
        'bindings': [['UITextComponent.text',
                      'localize("Local/BattleSettings/RoomHeaderTime") + " " + '
                      '(when roomHeaderMinutes < 0 -> localize("Local/BattleSettings/ModeDefault"), '
                      'roomHeaderMinutes == 0 -> localize("Local/BattleSettings/NoTimer"), '
                      'str(roomHeaderMinutes) + " " + localize("Local/BattleSettings/Minutes")) + '
                      '"  •  " + localize("Local/BattleSettings/RoomHeaderBots") + " " + '
                      'str(roomHeaderBots1) + ":" + str(roomHeaderBots2) + "  •  " + '
                      'localize("Local/BattleSettings/RoomHeaderDifficulty") + " " + '
                      '(' + _difficulty_caption('roomHeaderDifficulty') + ')']]
    }
    row = {
        'class': 'UIControl', 'name': 'RoomOptionsSummaryRow', 'input': False,
        'components': {
            'SizePolicy': {'horizontalPolicy': 'PercentOfParent',
                           'verticalPolicy': 'PercentOfMaxChild'},
            'FlowLayout': {'enabled': True, 'hPadding': '10.000000', 'useRtl': True},
        },
        'bindings': [['visible', 'roomHeaderMode >= 0']],
        'children': [summary],
    }
    insert_at = next((i + 1 for i, c in enumerate(panel['children'])
                      if c.get('name') == 'HorizContainer2'), 1)
    panel['children'].insert(insert_at, row)

BATTLE_SETTINGS_UI_VERSION = 86


def upgrade_form(lab, manifest, *, use_external_source=True):
    """Refresh the installed native battle settings form in an idle client."""
    if manifest.get('battle_settings_ui_version') == BATTLE_SETTINGS_UI_VERSION:
        return manifest
    from hashlib import sha256
    import json
    import yaml
    from .client_ui import (BASE_LOBBY, BASE_LOBBY_ACTIONS, BATTLE_BUTTON, GAME_TYPES, HANGAR, HANGAR_ACTIONS, STRINGS_EN,
                            STRINGS_RU, _StringsLoader, patched_resource)
    from .connection import atomic_write
    from . import client_practice_picker

    overrides = dict(manifest.get('ui_overrides', {}))
    if not all(relative in overrides for relative in (FORM, ACTIONS, STRINGS_EN, STRINGS_RU)):
        return manifest
    data = lab/'client/Data'
    staged = {}
    has_room_form = False
    for relative in (FORM, STRINGS_EN, STRINGS_RU):
        target = data/relative
        if target.resolve(strict=True) != target or not target.is_file():
            raise ValueError('Room bot settings require a private UI overlay')
        original = target.read_bytes()
        raw = dvpl.decode(original)
        if relative == FORM:
            if manifest.get('battle_settings_ui_version') == 3:
                raw_src = Path(manifest.get('source_game', manifest['game']))/'Data'/FORM
                source = raw_src if raw_src.is_file() else target
                document = yaml.safe_load(dvpl.read(source))
                patch_form(document)
                changed = True
            else:
                document = yaml.safe_load(raw)
                changed = False
            root, = [node for node in document['Prototypes'] if node.get('name') == 'Content']
            description, = [node for node in _walk(root) if node.get('name') == 'Description'
                            and any(child.get('path') == 'Container/Caption' for child in node.get('children', []))]
            changed = _room_bot_hint(description) or changed
            rules, = [node for node in _walk(root) if node.get('name') == 'LocalRules']
            caption, = [node for node in _walk(rules) if node.get('path') == 'Caption']
            binding = ['UITextComponent.text', RULES_CAPTION]
            if caption['bindings'] != [binding]:
                caption['bindings'] = [binding]
                changed = True
            has_room_form = any(node.get('name') == 'scrollContainerControl' for node in _walk(root))
            if has_room_form:
                changed = _room_rules(root) or changed
                changed = _room_duration_settings(root) or changed
                room_rules, = [node for node in _walk(root) if node.get('name') == 'LocalRoomRules']
                room_caption, = [node for node in _walk(room_rules) if node.get('path') == 'Caption']
                room_binding = [['UITextComponent.text', ROOM_RULES_CAPTION]]
                if room_caption['bindings'] != room_binding:
                    room_caption['bindings'] = room_binding
                    changed = True
                _mode_picker(root)
                client_battle_setup.patch_form(document, root)
                _order_settings_rows(root)
                changed = True
        else:
            document = yaml.load(raw, Loader=_StringsLoader)
            locale = 'en' if relative == STRINGS_EN else 'ru'
            strings = {f'Local/BattleSettings/{key}': value for key, value in STRINGS[locale].items()}
            strings['#training_rooms:CreationScreen/Header'] = STRINGS[locale]['Settings']
            locale_index = 0 if locale == 'en' else 1
            strings.update({f'Local/Sb{key}': values[locale_index]
                            for key, values in client_practice_picker.STRINGS.items()
                            if key.startswith(('Stats', 'Target', 'Tm', 'Ai'))})
            strings.update({f'Local/SbSetup{key}': values[locale_index]
                            for key, values in client_battle_setup.STRINGS.items()})
            changed = any(document.get(key) != value for key, value in strings.items())
            document.update(strings)
        content = (dvpl.encode(yaml.safe_dump(document, sort_keys=False, allow_unicode=True,
                                              width=1 << 30).encode()) if changed else original)
        if changed:
            staged[target] = content
        overrides[relative] = sha256(content).hexdigest()
    if has_room_form:
        room = data/ROOM
        if room.parent.resolve(strict=True) != room.parent:
            raise ValueError('Room header requires a private UI overlay')
        if ROOM in overrides:
            if room.resolve(strict=True) != room or not room.is_file():
                raise ValueError('Room header requires a private UI overlay')
            document = yaml.safe_load(dvpl.read(room))
            patch_room(document)
        else:
            game = Path(manifest.get('source_game') or manifest['game']) if use_external_source else lab/'client'
            document = yaml.safe_load(dvpl.read(game/'Data'/ROOM))
            patch_room(document)
        content = dvpl.encode(yaml.safe_dump(document, sort_keys=False, allow_unicode=True,
                                             width=1 << 30).encode())
        staged[room] = content
        overrides[ROOM] = sha256(content).hexdigest()
    actions = data/ACTIONS
    if actions.resolve(strict=True) != actions or not actions.is_file():
        raise ValueError('Battle settings require a private actions file')
    actions_content = extra_resources()[ACTIONS]
    if actions.read_bytes() != actions_content:
        staged[actions] = actions_content
    overrides[ACTIONS] = sha256(actions_content).hexdigest()
    source = (manifest.get('source_game') or manifest.get('game')) if use_external_source else None
    if source:
        from .client_ui import local_directory
        game = Path(source).resolve(strict=True)
        screen_source = game/'Data'/TRAINING_SCREEN
        if has_room_form and screen_source.is_file():
            target = data/SOLO_SCREEN
            staged[target] = standalone_screen(screen_source)
            overrides[SOLO_SCREEN] = sha256(staged[target]).hexdigest()
        for relative in (BASE_LOBBY, BASE_LOBBY_ACTIONS, HANGAR, HANGAR_ACTIONS, BATTLE_BUTTON):
            if relative in overrides:
                target = data/relative
                if target.resolve(strict=True) != target or not target.is_file():
                    raise ValueError('Training return requires a private hangar overlay')
                staged[target] = patched_resource(game/'Data'/relative, relative)
                overrides[relative] = sha256(staged[target]).hexdigest()
        if GAME_TYPES in overrides:
            target = data/GAME_TYPES
            if target.resolve(strict=True) != target or not target.is_file():
                raise ValueError('Battle settings require a private game type picker')
            staged[target] = patched_resource(game/'Data'/GAME_TYPES, GAME_TYPES)
            overrides[GAME_TYPES] = sha256(staged[target]).hexdigest()
        menu_source = game/'Data'/BATTLE_MENU
        if menu_source.is_file():
            document = yaml.safe_load(dvpl.read(menu_source))
            patch_boss_menu(document)
            menu = data/BATTLE_MENU
            for parent in reversed(menu.parents):
                if parent.is_relative_to(data) and parent.is_symlink():
                    local_directory(parent, game)
            staged[menu] = dvpl.encode(yaml.safe_dump(
                document, sort_keys=False, allow_unicode=True).encode())
    elif BATTLE_MENU in overrides:
        # A standalone copy may have no pristine game tree. Update just
        # the panel, without duplicating menu buttons or action variables.
        menu = data/BATTLE_MENU
        if menu.resolve(strict=True) != menu or not menu.is_file():
            raise ValueError('Battle menu requires a private UI overlay')
        document = yaml.safe_load(dvpl.read(menu))
        root, = document['Prototypes']
        for index, control in enumerate(root['children']):
            if control.get('name') == 'SolTargetAI':
                root['children'][index] = client_practice_picker.ai_panel()
                staged[menu] = dvpl.encode(yaml.safe_dump(
                    document, sort_keys=False, allow_unicode=True).encode())
                break
    if data/BATTLE_MENU in staged:
        staged[data/BOSS_ACTIONS] = extra_resources()[BOSS_ACTIONS]
        for relative in (BATTLE_MENU, BOSS_ACTIONS):
            overrides[relative] = sha256(staged[data/relative]).hexdigest()
    for target, content in staged.items():
        atomic_write(target, content, replace_symlink=target in (data/ROOM, data/BATTLE_MENU))
    updated = dict(manifest, ui_overrides=overrides, room_bot_hint_version=1,
                   battle_settings_ui_version=BATTLE_SETTINGS_UI_VERSION)
    atomic_write(lab/'manifest.json', (json.dumps(updated, indent=2)+'\n').encode())
    return updated

