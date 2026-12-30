"""Small UI overrides for services that the local server does not implement.

Only the lab overlay is writable. The pinned game and the Steam installation
stay intact; generated game resources are never part of the repository.
"""
import hashlib
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
from xml.etree import ElementTree

import yaml

from . import client_garage
from . import dvpl, client_branding, client_provisions, client_recon, client_bot_mode, client_battle_settings
from .client_practice_picker import STRINGS as PRACTICE_PICKER_STRINGS
from .consumables import GRAVITY_JUMP_SPEC
from .item_strings import fill_item_strings, sense_ability_labels
from .localization import login_error_labels
from .resource_source import BASE_HEADER
from .profile import (BOT_QUEUE_TITLES, FOOTBALL_DESCRIPTION, FOOTBALL_TITLE,
                      PROVING_GROUND_DESCRIPTION, PROVING_GROUND_TITLE, SENSE_TITLE, SENSE_DESCRIPTION)


SHOP_SCREEN = "UI/Screens3/Lobby/Shop/Shop.yaml.dvpl"
SHOP_SECTION = "UI/Screens3/Lobby/Shop/ShopSection.yaml.dvpl"
SHOP_LOADER = "UI/Screens3/Lobby/Shop/ShopProduct/Loader.yaml.dvpl"
SHOP_CONTENT = "UI/Screens3/Lobby/Shop/ShopProduct/Content.yaml.dvpl"
SHOP_INFO = "UI/Screens3/Lobby/Shop/ShopProductInfo.yaml.dvpl"
CHEST_CONTENT = "UI/Screens3/Lobby/Chests/Usage/ChestUsageContent.yaml.dvpl"
SHOP_SLIDER = "UI/Screens3/Lobby/Shop/ShopSlider/ShopSliderContent.yaml.dvpl"
DAILY_CHEST_LOADER = "UI/Screens3/Lobby/Chests/DailyChestSlotLoader.yaml.dvpl"
CHEST_INFO = "UI/Screens3/Lobby/Chests/ChestInfo.yaml.dvpl"
SHOP_SLIDER_INFO = "UI/Screens3/Lobby/Shop/ShopSlider/ChestsShopSliderInfo.yaml.dvpl"
SHOP_PACK_DIALOG = "UI/Screens3/Lobby/Shop/ShopSlider/SwipableShopSliderInfo.yaml.dvpl"
SHOP_PACK_OPTION = "UI/Screens3/Lobby/Shop/ShopSlider/ChestQuantityOption.yaml.dvpl"
SHOP_PACK_CONTENT = "UI/Screens3/Lobby/Shop/ShopProductInfoContent.yaml.dvpl"
SHOP_PACK_IMAGE = "UI/Screens3/Lobby/Shop/ShopContentImageWrapper.yaml.dvpl"
SHOP_RESOURCES = (SHOP_SCREEN, SHOP_SECTION, SHOP_LOADER, SHOP_CONTENT, SHOP_INFO, SHOP_SLIDER,
                  DAILY_CHEST_LOADER, CHEST_INFO, SHOP_SLIDER_INFO, CHEST_CONTENT,
                  SHOP_PACK_DIALOG, SHOP_PACK_OPTION, SHOP_PACK_CONTENT, SHOP_PACK_IMAGE)
BASE_LOBBY = "UI/Screens3/BaseLobby.yaml.dvpl"
BASE_LOBBY_ACTIONS = "UI/Screens3/BaseLobby.actions.dvpl"
STATS_ITEM = "UI/Screens3/Lobby/StatsInfoPanelItem.yaml.dvpl"
INVENTORY_PANEL = "UI/Screens3/Lobby/InventoryPanel/InventoryPanel.yaml.dvpl"
INVENTORY_ACTIONS = "UI/Screens3/Lobby/InventoryPanel/InventoryPanel.actions.dvpl"
HANGAR = "UI/Screens3/Lobby/Hangar/Hangar.yaml.dvpl"
HANGAR_ACTIONS = "UI/Screens3/Lobby/Hangar/Hangar.actions.dvpl"
BATTLE_BUTTON = "UI/Screens3/Lobby/Hangar/BattleButton.yaml.dvpl"
TANKS_PANEL = "UI/Screens3/Lobby/Hangar/TanksPanel/TanksPanel.yaml.dvpl"
OWNED_TANK_CELL = "UI/Screens3/Lobby/Hangar/TanksPanel/OwnedTankCell.yaml.dvpl"
INVENTORY = "UI/Screens3/Lobby/Inventory/Inventory.yaml.dvpl"
SIDEBAR = "UI/Screens3/Lobby/Common/Sidebar/SidebarHangarMenu.yaml.dvpl"
COMMUNITY_LIST = "UI/Screens3/Lobby/Hangar/Sidebar/CommunityPanel/CommunityList.yaml.dvpl"
COMMUNITY_ICON = "Gfx/Lobby/icons/solbreaker-github"
ACCOUNT_OPTIONS = "UI/Screens/Common/Settings/PrimaryTab/PrimaryOptionsPage.yaml.dvpl"
KEYBOARD_OPTIONS = "UI/Screens/Common/Settings/KeyboardMouseControlOptionsPage.yaml.dvpl"
GAME_TYPES = "UI/Screens/Lobby/Hangar/GameTypeScreen.yaml.dvpl"
GAME_TYPE_CARD = "UI/Screens/Lobby/Hangar/GameTypeSelector.yaml.dvpl"
BATTLE_LOADING = "UI/Screens/Battle/BattleLoadingScreen.yaml.dvpl"
BATTLE_LOADING_STYLES = "UI/Screens/Battle/Styles/BattleLoadingScreenStyles.yaml.dvpl"
BATTLE_LOADING_RESOURCES = (BATTLE_LOADING, BATTLE_LOADING_STYLES)
RESULTS_ROOT = 'UI/Screens3/Lobby/BattleResults/'
GUN_MARK = 'UI/Screens3/Lobby/Common/GunMarks/GunMarkLobby.yaml.dvpl'
RESULTS_FOOTER = RESULTS_ROOT + 'Common/BattleResultsFooter.yaml.dvpl'
RESULTS_LABEL = RESULTS_ROOT + 'Common/InfoLabel.yaml.dvpl'
RESULTS_TABLE = RESULTS_ROOT + 'TeamEffectiveness/TeamEffectivenessTable.yaml.dvpl'
RESULTS_ROW = RESULTS_ROOT + 'TeamEffectiveness/CommandRow.yaml.dvpl'
RESULTS_TABLE_INIT = RESULTS_ROOT + 'TeamEffectiveness/TeamEffectivenessTable.animation.dvpl'
RESULTS_RESOURCES = (RESULTS_FOOTER, RESULTS_LABEL, RESULTS_TABLE, RESULTS_ROW, RESULTS_TABLE_INIT)
SENSE_RESULT_CONTESTANT_LIMIT = 18  # Archived matches can still have 18 contestants.
EQUIPMENT_CATALOG = "XML/item_defs/vehicles/common/"
GRAVITY_ABILITIES = EQUIPMENT_CATALOG + "consumables/lunar.xml.dvpl"
GRAVITIZING_PROVISIONS = EQUIPMENT_CATALOG + "provisions/gravitizing.xml.dvpl"
GRAVITY_CATALOGS = (GRAVITY_ABILITIES, GRAVITIZING_PROVISIONS)
SENSE_EFFECT_CATALOGS = (*GRAVITY_CATALOGS, *(EQUIPMENT_CATALOG + path + ".xml.dvpl" for path in (
    "consumables/madgames", "consumables/hellgames", "consumables/bossmode",
    "provisions/madgames", "provisions/hellgames", "provisions/bossmode")))
AVATAR_RATING = "UI/Screens3/Lobby/Hangar/PlayerAvatarWithRating.yaml.dvpl"
CALIBRATION_POPUP = "UI/Screens3/Lobby/Hangar/CalibrationPopup.yaml.dvpl"
NOTIFICATION_7X7 = "UI/Screens3/Lobby/Hangar/Notification7x7Enabled.yaml.dvpl"
SKIP_7X7 = "UI/Screens3/Lobby/Hangar/SolbreakerSkip7x7.animation.dvpl"
LOGIN_ENTRY = 'UI/Screens3/PreLogin/Entry.yaml.dvpl'
SERVER_SELECTION = 'UI/Screens3/PreLogin/ServerSelection.yaml.dvpl'
SERVER_MAP_ELEMENT = 'UI/Screens3/PreLogin/ServerMapElement.yaml.dvpl'
SETTINGS_CASE_RESOURCES = (
    'UI/Screens/Common/Settings/Settings.yaml.dvpl',
    *(f'UI/Screens/Common/Settings/PersonalizedTab/{name}.yaml.dvpl' for name in (
        'ParentalcareContent', 'PersonalizedContent', 'PersonalizedContentCategory',
        'PersonalizedOptionsPage', 'PersonalizedWithdrawResetContent')),
)
HIDDEN_SECTIONS = ("crew_skills", "clans", "tournaments")
PROVING_GROUND_MAP_NAME = '#maps:solbreaker_proving_ground:06_rudniki_rd/solbreaker_proving_ground.sc2'
SENSE_LOBBY_MAP_NAME = '#maps:solbreaker_sense_lobby:06_rudniki_rd/solbreaker_sense_lobby.sc2'
LOCAL_MAP_STRING_PREFIXES = ("#maps:user_map:", "#maps:solbreaker_proving_ground:",
                             "#maps:solbreaker_sense_lobby:", "#maps:asia:", "#maps:ordeal:", "#maps:lake:")
CAMO_SHOP = "UI/Screens3/Lobby/Inventory/Camouflages/CamouflagesShop.yaml.dvpl"
CAMO_PRICE_FOOTER = "UI/Screens3/Lobby/Inventory/Camouflages/CamouflagesPriceFooter.yaml.dvpl"
CAMO_ITEM = "UI/Screens3/Lobby/Inventory/Camouflages/CamouflageItem.yaml.dvpl"
CAMO_UI_RESOURCES = (CAMO_SHOP, CAMO_PRICE_FOOTER, CAMO_ITEM)
AVATARS_SCREEN = "UI/Screens3/Lobby/Avatars/AvatarsScreen.yaml.dvpl"
PROFILE_PLAYER_INFO = "UI/Screens3/Lobby/Profile/Common/PlayerInfo/PlayerInfo.yaml.dvpl"
PROFILE_UI_RESOURCES = (AVATARS_SCREEN, PROFILE_PLAYER_INFO)
UI_RESOURCES = (BASE_HEADER, *SHOP_RESOURCES, BASE_LOBBY, BASE_LOBBY_ACTIONS, STATS_ITEM, INVENTORY_PANEL, INVENTORY_ACTIONS,
                HANGAR, HANGAR_ACTIONS, BATTLE_BUTTON, TANKS_PANEL, OWNED_TANK_CELL, INVENTORY,
                SIDEBAR, COMMUNITY_LIST, ACCOUNT_OPTIONS, KEYBOARD_OPTIONS, GAME_TYPES, GAME_TYPE_CARD,
                AVATAR_RATING, CALIBRATION_POPUP, NOTIFICATION_7X7, *SETTINGS_CASE_RESOURCES,
                *CAMO_UI_RESOURCES, *PROFILE_UI_RESOURCES, GUN_MARK,
                LOGIN_ENTRY, SERVER_SELECTION, SERVER_MAP_ELEMENT, *BATTLE_LOADING_RESOURCES, *RESULTS_RESOURCES,
                client_battle_settings.FORM, client_battle_settings.ROOM,
                client_battle_settings.BATTLE_MENU, *client_recon.MARKER_OPACITY)
STRINGS_EN = "Strings/en.yaml.dvpl"
STRINGS_RU = "Strings/ru.yaml.dvpl"
SANDBOX_BINDINGS_VERSION = 98
COMMUNITY_STRINGS = {
    STRINGS_EN: {'#community:Viber/OpenPage/Notification': 'Open Solbreaker on GitHub?'},
    STRINGS_RU: {'#community:Viber/OpenPage/Notification': 'Открыть Solbreaker на GitHub?'},
}
SANDBOX_BINDING_STRINGS = {
    STRINGS_EN: {'Title': 'Solbreaker Sandbox', 'Fov': 'FIELD OF VIEW (FOV)',
                 'Abl2': 'ABILITY 2', 'Abl3': 'ABILITY 3',
                 'Boost': 'Toggle boost', 'Flight': 'Toggle flight',
                 'Missile': 'Toggle missile camera', 'Target': 'Place training target',
                 'Reload': 'Fast reload and cooldowns',
                 'God': 'Toggle God Mode', 'God0': 'God Mode off', 'God1': 'God Mode on',
                 'TsGear': 'Time Stop is unavailable while a consumable is active.',
                 'Picked': 'Target selected. Aim at the ground and press your Place target key (Num 4 / F4).',
                 'NoTank': 'The selected tank cannot be used on this Polygon.',
                 'Jump': 'Gravity Force thruster',
                 'Boost0': 'Boost off', 'Boost1': 'Boost on',
                 'Fly0': 'Flight off', 'Fly1': 'Flight on',
                 'Cam0': 'Missile camera off', 'Cam1': 'Missile camera armed',
                 'Load0': 'Fast reload and cooldowns off', 'Load1': 'Fast reload and cooldowns on (0.5 s)',
                 'Spawn': 'Target placed', 'TP': 'Teleport to aim point',
                 'Moved': 'Teleported', 'Heal': 'Restore full HP', 'Healed': 'HP restored',
                 'Next': 'Cycle training target tank', 'Fire': 'Toggle target return fire',
                 'Clear': 'Clear training targets', 'Remove': 'Remove target under reticle',
                 'Own': 'Target tank: your tank', 'T59': 'Target tank: Type 59',
                 'KV1': 'Target tank: KV-1', 'PzIV': 'Target tank: Pz. IV',
                 'Fire0': 'New targets hold fire', 'Fire1': 'New targets return fire',
                 'Clean': 'Training targets cleared', 'Full': 'No target slot is available for this tank'},
    STRINGS_RU: {'Title': 'Песочница Solbreaker', 'Fov': 'ПОЛЕ ЗРЕНИЯ (FOV)',
                 'Abl2': 'СПОСОБНОСТЬ 2', 'Abl3': 'СПОСОБНОСТЬ 3',
                 'Boost': 'Включить или выключить форсаж', 'Flight': 'Взлететь или сесть',
                 'Missile': 'Переключить камеру ПТУР', 'Target': 'Поставить мишень на Полигоне',
                 'Reload': 'Быстрая перезарядка и откат',
                 'God': 'Режим бога', 'God0': 'Режим бога выключен', 'God1': 'Режим бога включён',
                 'TsGear': 'Остановка времени недоступна, пока действует снаряжение.',
                 'Picked': 'Мишень выбрана. Наведи прицел на землю и нажми клавишу постановки мишени (Num 4 / F4).',
                 'NoTank': 'Выбранный танк недоступен на этом Полигоне.',
                 'Jump': 'Прыгнуть в «Гравитации»',
                 'Boost0': 'Форсаж выключен', 'Boost1': 'Форсаж включён',
                 'Fly0': 'Полёт выключен', 'Fly1': 'Полёт включён',
                 'Cam0': 'Камера ПТУР выключена', 'Cam1': 'Камера ПТУР включится при пуске',
                 'Load0': 'Быстрая перезарядка и откат выкл.', 'Load1': 'Быстрая перезарядка и откат вкл. (0,5 с)',
                 'Spawn': 'Мишень установлена', 'TP': 'Телепорт в точку прицеливания',
                 'Moved': 'Танк перемещён', 'Heal': 'Восстановить прочность',
                 'Healed': 'Прочность восстановлена',
                 'Next': 'Выбрать следующий танк-мишень', 'Fire': 'Переключить ответный огонь мишеней',
                 'Clear': 'Убрать мишени с Полигона', 'Remove': 'Убрать мишень под прицелом',
                 'Own': 'Мишень — твой танк', 'T59': 'Мишень — Type 59',
                 'KV1': 'Мишень — КВ-1', 'PzIV': 'Мишень — Pz. IV',
                 'Fire0': 'Новые мишени не стреляют', 'Fire1': 'Новые мишени отвечают огнём',
                 'Clean': 'Мишени убраны', 'Full': 'Нет свободного места для этого танка'},
}
for _index, _locale in enumerate((STRINGS_EN, STRINGS_RU)):
    SANDBOX_BINDING_STRINGS[_locale].update(
        (key, value[_index]) for key, value in PRACTICE_PICKER_STRINGS.items())
    from .client_battle_setup import STRINGS as SETUP_STRINGS
    SANDBOX_BINDING_STRINGS[_locale].update(
        ('Setup'+key, value[_index]) for key, value in SETUP_STRINGS.items())
LOCAL_TRAINING_MAP_STRINGS = {
    STRINGS_EN: {"#maps:lagoon:15_lagoon_ln/15_lagoon_ln.sc2": "Lagoon"},
    STRINGS_RU: {"#maps:lagoon:15_lagoon_ln/15_lagoon_ln.sc2": "Лагуна"},
}
# Both name keys are absent from the pinned client for these vehicles.
VEHICLE_NAMES = {
    "#china_vehicles:Ch42_M41D": "M41D",
    "#china_vehicles:Ch34_WZ-131G_FT_BP": "Panlong",
    "#china_vehicles:Type_58TUR": "Type 58 50-08",
    "#european_vehicles:S07_Strv74BP": "Turbo",
    "#european_vehicles:Cz08_T-25BP": "Spark",
    "#european_vehicles:Cz20_ShPTK_TVP_100": "ShPTK-TVP 100",
    "#france_vehicles:ARL_44BP": "Eraser BP44",
    "#france_vehicles:F69_AMX_13D": "AMX Defender",
    "#france_vehicles:F140_Sentinelle": "Sentinelle",
    "#germany_vehicles:Waffentrager_IV_CL": "Waffenträger Ritter",
    "#germany_vehicles:PzVI_AusfTUR": "Tiger Frontline",
    "#japan_vehicles:PzVI_GuP": "Tiger Kuromorimine SP",
    "#other_vehicles:Oth36_Indien_Panzer_S1": "Magnate",
    "#other_vehicles:Oth37_T26_E4_SuperPershing_S1": "Fixer",
    "#other_vehicles:Oth38_50TP_Tyszkiewicza_S1": "Regressor",
    "#other_vehicles:Oth51_FD_24": "TSL-7 Defender",
    "#other_vehicles:Oth53_Rammer": "Rammer",
    "#other_vehicles:Oth84_FVE_Defender": "FVE Defender",
    "#other_vehicles:Oth85_Ghoul": "Biter",
    "#uk_vehicles:GB94_Centurion_Mk5-1_RAAC": "Centurion Mk. 5/1 RAAC",
    "#uk_vehicles:GB86_Mark_I_Male": "Mark I Male",
    "#usa_vehicles:A130_Super_Hellcat": "Super Hellcat",
    "#usa_vehicles:M36_BP": "Enforcer",
    "#ussr_vehicles:R175_IS_2E": "IS-2 shielded",
    "#ussr_vehicles:T34_85TUR": "T-34-85 Breakthrough",
    "#ussr_vehicles:R81_IS8_CL": "IS-8 Taurus",
}
VEHICLE_NAMES_RU = {
    "#china_vehicles:Ch34_WZ-131G_FT_BP": "Паньлун",
    "#france_vehicles:ARL_44BP": "Стиратель BP44",
    "#other_vehicles:Oth53_Rammer": "Костолом",
    "#other_vehicles:Oth85_Ghoul": "Кусака",
    "#ussr_vehicles:R175_IS_2E": "ИС-2 экранированный",
    "#ussr_vehicles:T34_85TUR": "Т-34-85 Прорывной",
    "#ussr_vehicles:R81_IS8_CL": "ИС-8 Taurus",
}
VEHICLE_NAME_KEYS = {
    "#germany_vehicles:G125_Spz_57_Rh": "Rhm. Pzw.",
    "#usa_vehicles:A121_T26E3_short": "T26E3 Eagle 7",
}
LOCAL_PROVISION_STRINGS = {
    STRINGS_EN: {'#artefacts:safety_set/descr': 'Effects are not implemented yet.'},
    STRINGS_RU: {'#artefacts:safety_set/descr': 'Эффекты пока не реализованы.'},
}
LOCAL_MODE_STRINGS = {
    STRINGS_EN: {'Local PoC': 'Solbreaker',
                 'Local/BotsTitle': 'BATTLE WITH BOTS',
                 'Local/BotsDescription': 'Fight alongside allied bots against enemy bots.',
                 PROVING_GROUND_TITLE: 'PROVING GROUND',
                 PROVING_GROUND_MAP_NAME: 'Proving Ground',
                 SENSE_LOBBY_MAP_NAME: 'Voting Lobby',
                 SENSE_TITLE: 'sense leakage', SENSE_DESCRIPTION: 'potato.',
                 FOOTBALL_TITLE: 'TANK FOOTBALL',
                 FOOTBALL_DESCRIPTION: 'Score goals in 3v3 Tank Football. LMB — Dash, 7 — Jump.',
                 'Local/Sense/Watch': 'Watch bots',
                 'Local/Sense/Objective': 'Free-for-all. Score the most kills in 10 minutes.',
                 'Local/Sense/Personal': 'You', 'Local/Sense/Opponents': 'Opponents',
                 'Local/Sense/Standings': 'Individual standings',
                 'Local/Sense/Placement': 'Place %(place) of %(count) · Kills %(kills)',
                 PROVING_GROUND_DESCRIPTION: 'Explore the proving ground solo. To play together, select Proving Ground when creating a training room.',
                 'Local/TargetTitle': 'TRAINING GROUND',
                 'Local/TargetDescription': 'Drive freely and practice against stationary targets.'},
    STRINGS_RU: {'Local PoC': 'Solbreaker',
                 'Local/BotsTitle': 'БОЙ С БОТАМИ',
                 'Local/BotsDescription': 'Бой вместе с союзными ботами против команды противника.',
                 PROVING_GROUND_TITLE: 'ИСПЫТАТЕЛЬНЫЙ ПОЛИГОН',
                 PROVING_GROUND_MAP_NAME: 'Испытательный полигон',
                 SENSE_LOBBY_MAP_NAME: 'Лобби голосования',
                 SENSE_TITLE: 'утечка смысла', SENSE_DESCRIPTION: 'картошка.',
                 FOOTBALL_TITLE: 'ТАНКОВЫЙ ФУТБОЛ',
                 FOOTBALL_DESCRIPTION: 'Забей мяч в ворота в режиме 3×3. ЛКМ — рывок, 7 — прыжок.',
                 'Local/Sense/Watch': 'Наблюдать за ботами',
                 'Local/Sense/Objective': 'Каждый сам за себя. За 10 минут уничтожь больше противников, чем остальные.',
                 'Local/Sense/Personal': 'Ты', 'Local/Sense/Opponents': 'Соперники',
                 'Local/Sense/Standings': 'Личный зачёт',
                 'Local/Sense/Placement': 'Место %(place) из %(count) · Уничтожено %(kills)',
                 PROVING_GROUND_DESCRIPTION: 'Свободные испытания на отдельной карте. Чтобы играть с друзьями, выбери «Испытательный полигон» при создании тренировочной комнаты.',
                 'Local/TargetTitle': 'ПОЛИГОН',
                 'Local/TargetDescription': 'Свободная езда и стрельба по неподвижным мишеням.'},
}
SENSE_DRAW_DESCRIPTIONS = {
    21: ('Dash forward or backward.', 'Рывок вперёд или назад.'),
    22: ('Spend HP to increase your damage.', 'Тратит прочность и усиливает урон.'),
    24: ('Boost engine power and top speed.', 'Повышает мощность двигателя и скорость.'),
    25: ('Go invisible and move faster.', 'Скрывает танк и ускоряет движение.'),
    26: ('Mark a target to deal more damage to it.', 'Повышает твой урон по отмеченной цели.'),
    36: ('Mark a target that loses HP as it moves.', 'Отмеченная цель теряет прочность при движении.'),
    37: ('Return to your position and HP four seconds ago.', 'Возвращает положение и прочность четырьмя секундами ранее.'),
    38: ('Make your tank look destroyed to opponents.', 'Твой танк выглядит уничтоженным для противников.'),
    42: ('Aim at a target to expose it to extra damage.', 'Отметь цель в прицеле, чтобы усилить урон по ней.'),
    43: ('Turn a target’s hull in a random direction.', 'Разворачивает корпус цели в случайную сторону.'),
    44: ('Leap up and in the direction of movement.', 'Подбрасывает танк вверх по ходу движения.'),
    46: ('Push back and damage nearby opponents.', 'Отбрасывает ближайших противников и наносит урон.'),
    52: ('Restore your HP and harm nearby opponents.', 'Лечит твой танк и наносит урон ближайшим противникам.'),
    62: ('Damage opponents with an explosion around your tank.', 'Взрыв вокруг танка наносит урон противникам.'),
    67: ('Charge a shot that poisons its victim.', 'Заряжает выстрел, который отравляет цель.'),
    72: ('Place a trap that pulls opponents in.', 'Ставит ловушку, которая притягивает противников.'),
    74: ('Increase damage dealt and taken. Aim and reload faster.', 'Повышает исходящий и входящий урон, ускоряет сведение и перезарядку.'),
    75: ('Reflect part of the damage you take.', 'Отражает часть полученного урона.'),
    244: ('Recover ammunition and reload faster.', 'Восполняет боекомплект и ускоряет перезарядку.'),
    245: ('Shoot a plunger to yank a distant enemy straight toward you.',
          'Выстреливает вантузом и с силой притягивает далёкого врага к тебе.'),
    246: ('Slam nearby enemies, launching them and breaking their tracks.',
          'Бьёт по области перед собой, подбрасывая врагов и сбивая им гусеницы.'),
    247: ('Slap a nearby opponent to send them flying with light damage.',
          'Шлёпает ближайшего врага с лёгким уроном и мощным отбросом.'),
    248: ('problem delivery service.', 'доставка проблем.'),
    249: ('Equip the test tool. Fire to push a nearby target.', 'Достаёт испытательный инструмент. Выстрел отбрасывает близкую цель.'),
    250: ('Act inside a temporary branch while time outside stands still.',
          'Позволяет действовать во временной ветке, пока снаружи время стоит.'),
    251: ('Toss a banana peel that sends the first enemy over it spinning.',
          'Кидает банановую кожуру — первый наехавший враг улетает в дикий занос.'),
    252: ('Blast a wide sonic cone that launches every opponent in front of you.',
          'Выдаёт широкий звуковой залп, сдувая всех противников перед собой.'),
    253: ('Instantly swap positions and momentum with an opponent in sight.',
          'Мгновенно меняет тебя местами и скоростью с противником в прицеле.'),
}
SENSE_DRAW_STRINGS = {
    'Title': ('ABILITY DRAW', 'ВЫДАЧА СПОСОБНОСТЕЙ'),
    'Respawn': ('RESPAWN IN', 'ДО ВОЗРОЖДЕНИЯ'),
    'Passive': ('PASSIVE ABILITIES', 'ПАССИВНЫЕ СПОСОБНОСТИ'),
    'ImpulseTool/Name': ('Impulse Tool', 'Импульсный инструмент'),
    'PortableProblems/Name': ('portable problems', 'переносные проблемы'),
    'Fish/Name': ('fish', 'рыба'),
    'Banhammer/Name': ('banhammer', 'банхаммер'),
    'Plunger/Name': ('plunger', 'вантуз'),
    'Banana/Name': ('banana peel', 'банановая кожура'),
    'Megaphone/Name': ('megaphone', 'мегафон'),
    'Swapper/Name': ('swapper', 'сваппер'),
}
SENSE_ITEM_NOTICE_STRINGS = {
    'Local/SiWait': ('Wait a moment before switching items.', 'Подожди немного перед сменой предмета.'),
    'Local/SiBusy': ('Item action in progress.', 'Предмет ещё действует.'),
    'Local/SiLoad': ('Item reloading.', 'Предмет перезаряжается.'),
    'Local/SiMiss': ('No usable target.', 'Нет подходящей цели.'),
}
BOT_QUEUE_STRINGS = {
    relative: {
        title: f'{client_battle_settings.STRINGS[mode_locale][name_key].upper()} ({suffix})'
        for (mode, title), name_key in zip(
            BOT_QUEUE_TITLES.items(), client_battle_settings.BOT_MODE_KEYS, strict=True)
        for mode_locale in ('en' if mode == 'mad_games' else locale,)
    }
    for relative, locale, suffix in (
        (STRINGS_EN, 'en', 'Battles with bots'), (STRINGS_RU, 'ru', 'Бои с ботами'))
}
BATTLE_LOADING_MODES = {
    'regular': 'Encounter',
    'arcade': 'MadGames',
    'hellgames': 'Uprising',
    'bossmode': 'BigBoss',
    'Lunar': 'Gravity',
    'gravitizing': 'Gravitizing',
    'virtual': 'Sense',
}
BATTLE_LOADING_STRINGS = {
    relative: {
        'Local/BattleLoading/Elimination': elimination,
        **{
            f'Local/BattleLoading/{key}': (
                LOCAL_MODE_STRINGS[relative][SENSE_TITLE] if key == 'Sense'
                else client_battle_settings.STRINGS['en' if key == 'MadGames' else locale][key].upper())
            for key in (*BATTLE_LOADING_MODES.values(), 'Supremacy')
        },
    }
    for relative, locale, elimination in (
        (STRINGS_EN, 'en', 'ELIMINATION'), (STRINGS_RU, 'ru', 'УНИЧТОЖЕНИЕ'))
}
# The native HUD shows the duration, including modifiers from installed equipment.
CONSUMABLE_STRINGS = {
    STRINGS_EN: {
        "consumables/fireControlSystem/Name": "Accelerated Aiming",
        "consumables/fireControlSystem/Description": "Reduces aiming time and shot dispersion by 30%.",
    },
    STRINGS_RU: {
        "consumables/fireControlSystem/Name": "Ускоренное наведение",
        "consumables/fireControlSystem/Description":
            "Уменьшает время сведения и разброс орудия на 30%.",
    },
}


def walk_dicts(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_dicts(child)


class _StringsLoader(getattr(yaml, "CBaseLoader", yaml.BaseLoader)):
    """Scalars stay verbatim text; a duplicate mapping key is an error."""

    def construct_mapping(self, node, deep=False):
        if isinstance(node, yaml.MappingNode):
            seen = set()
            for key_node, _ in node.value:
                key = self.construct_object(key_node, deep=deep)
                if not isinstance(key, str):
                    raise ValueError("Unsupported string table key")
                if key in seen:
                    raise ValueError(f"Duplicate string table key: {key}")
                seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _sandbox_binding_strings(relative):
    captions = {'Title', 'Flight', 'Missile', 'TP', 'Heal', 'God', 'Jump'}
    return {f'Local/Sb{key}': value.upper() if key in captions else value
            for key, value in SANDBOX_BINDING_STRINGS[relative].items()}


def _gravitizing_engines():
    from .uprising import GRAVITIZING_UPGRADES

    return {str(item.compact_id >> 8): item for item in GRAVITIZING_UPGRADES if item.family == 'engine'}


def _local_labels(relative):
    from .client_battle_setup import STRINGS as setup_strings

    locale, index = ('ru', 1) if relative == STRINGS_RU else ('en', 0)
    labels = {
        **LOCAL_MODE_STRINGS[relative],
        # These headings in the 11.22 newbie journal have no bundled translation.
        'missionJournal/newbie/DailyHeader': ('Daily missions', 'Ежедневные задачи')[index],
        'missionJournal/newbie/CompletedHeader': ('Completed', 'Выполненные задачи')[index],
        'Local/ShopSync': ('Synchronizing the shop…', 'Загружаем товары…')[index],
        **sense_ability_labels(locale),
        **login_error_labels(index),
        **BOT_QUEUE_STRINGS[relative],
        **BATTLE_LOADING_STRINGS[relative],
        **_sandbox_binding_strings(relative),
        **{f'Local/BattleSettings/{key}': value
           for key, value in client_battle_settings.STRINGS[locale].items()},
        **{f'Local/SbSetup{key}': values[index] for key, values in setup_strings.items()},
        **{f'Local/Sense/Draw/{key}': values[index] for key, values in SENSE_DRAW_STRINGS.items()},
        **{f'Local/Sense/Draw/Description/{ident}': values[index]
           for ident, values in SENSE_DRAW_DESCRIPTIONS.items()},
        '#solbreaker:Sense/ImpulseTool/Name': SENSE_DRAW_STRINGS['ImpulseTool/Name'][index],
        'Local/Sense/ImpulseTool/Name': SENSE_DRAW_STRINGS['ImpulseTool/Name'][index],
        'Local/Sense/PortableProblems/Name': SENSE_DRAW_STRINGS['PortableProblems/Name'][index],
        'Local/Sense/Fish/Name': SENSE_DRAW_STRINGS['Fish/Name'][index],
        'Local/Sense/Banhammer/Name': SENSE_DRAW_STRINGS['Banhammer/Name'][index],
        'Local/Sense/Plunger/Name': SENSE_DRAW_STRINGS['Plunger/Name'][index],
        'Local/Sense/Banana/Name': SENSE_DRAW_STRINGS['Banana/Name'][index],
        'Local/Sense/Megaphone/Name': SENSE_DRAW_STRINGS['Megaphone/Name'][index],
        'Local/Sense/Swapper/Name': SENSE_DRAW_STRINGS['Swapper/Name'][index],
        **{key: values[index] for key, values in SENSE_ITEM_NOTICE_STRINGS.items()},
        **COMMUNITY_STRINGS[relative],
    }
    for ident, engine in _gravitizing_engines().items():
        speed = f'+{engine.speed_kmh:g}'
        labels[f'Local/Gravitizing/Engine/{ident}'] = (
            f'%(engine__power) к мощности двигателя.\n{speed} км/ч к максимальной скорости.' if index else
            f'%(engine__power) to engine power.\n{speed} km/h to top speed.')
    labels['gameplaymode/Supremacy'] = labels['Local/BattleLoading/Supremacy']
    return labels


def _fallback_locale_patches(source, server_title):
    labels = _local_labels(STRINGS_EN)
    labels.update({'Local PoC': server_title, 'Solbreaker': server_title})
    dumper = getattr(yaml, 'CSafeDumper', yaml.SafeDumper)
    patches = {}
    for path in sorted((source/'Data/Strings').glob('*.yaml.dvpl')):
        relative = f'Strings/{path.name}'
        if relative in CONSUMABLE_STRINGS:
            continue
        strings = yaml.load(dvpl.read(path), Loader=_StringsLoader)
        if not isinstance(strings, dict):
            raise ValueError(f'Unsupported string table: {relative}')
        strings.update(labels)
        patches[relative] = dvpl.encode(yaml.dump(
            strings, Dumper=dumper, sort_keys=False, allow_unicode=True, width=1 << 30).encode())
    return patches


def _fill_missing_camo_strings(source, document, relative):
    """Fill missing camouflage/attachment localization keys so raw #vehicle_customization paths never appear."""
    import re
    import xml.etree.ElementTree as ET

    camos_xml = source / 'Data/XML/item_defs/vehicles/common/camouflages.xml.dvpl'
    if not camos_xml.is_file():
        return
    camos_yaml_path = source / 'Data/camouflages.yaml.dvpl'
    yaml_entries = {}
    if camos_yaml_path.is_file():
        try:
            parsed = yaml.load(dvpl.read(camos_yaml_path), Loader=getattr(yaml, 'CSafeLoader', yaml.SafeLoader))
            if isinstance(parsed, dict):
                yaml_entries = parsed
        except Exception:
            yaml_entries = {}
    is_ru = relative == STRINGS_RU
    default_desc = document.get('#vehicle_customization:Camouflage/Universal/Skin/Descr', '')
    root = ET.fromstring(dvpl.read(camos_xml))
    for paint in root.iterfind('camouflages/*'):
        name_key = (paint.findtext('userString') or '').strip()
        desc_key = (paint.findtext('description') or '').strip()
        # Version 57 used the first compatible tank (Spark) as this
        # multi-vehicle attachment's name and supplied a skin description.
        if paint.tag == 'set_flashlights':
            if name_key and document.get(name_key) in (None, '', 'Spark (Скин)', 'Spark (Skin)'):
                document[name_key] = 'Проблесковый маячок' if is_ru else 'Flashing Beacon'
            if desc_key and document.get(desc_key) in (None, '', default_desc):
                document[desc_key] = ('Красно-синий маячок на башне танка.' if is_ru
                                      else 'A red and blue beacon mounted on the turret.')
            continue
        entry = yaml_entries.get(paint.tag)
        if name_key and name_key not in document:
            resolved = None
            if isinstance(entry, dict):
                alt = entry.get('userString')
                if isinstance(alt, str) and alt in document:
                    resolved = document[alt]
            if not resolved:
                # Check icon stem alias (e.g. germany-G14_KpfPz_70R_RocketPlaywar.txt -> RocketPlaywar)
                icon = (paint.findtext('icon') or '').strip()
                if icon:
                    stem = Path(icon).stem.split('_')[-1]
                    alias_key = f'#vehicle_customization:camouflage/{stem}/Name'
                    if alias_key in document:
                        resolved = document[alias_key]
            if not resolved:
                # Try localized tank name + skin index from vehicleFilter
                veh = (paint.findtext('vehicleFilter/include/vehicle/name') or '').strip().split()
                if len(veh) == 1 and ':' in veh[0]:
                    nation, tank_tag = veh[0].split(':', 1)
                    tank_name = (document.get(f'#{nation}_vehicles:{tank_tag}_short')
                                 or document.get(f'#{nation}_vehicles:{tank_tag}'))
                    if tank_name:
                        m = re.match(r'^skin(\d+)_', paint.tag)
                        label = 'Скин' if is_ru else 'Skin'
                        suffix = f' ({label} {m.group(1)})' if m else f' ({label})'
                        resolved = f'{tank_name}{suffix}'
            if not resolved:
                cleaned = re.sub(r'^(?:skin\d*|set)_', '', paint.tag).replace('_', ' ').strip()
                resolved = cleaned.title() if cleaned else paint.tag
            document[name_key] = resolved
        # The description interpolates a separate battle name from
        # camouflages.yaml, even when the XML title is already localized.
        if isinstance(entry, dict) and document.get(name_key):
            for field in ('userString', 'shortUserString'):
                key = entry.get(field)
                if isinstance(key, str) and key.startswith('#') and not document.get(key):
                    document[key] = document[name_key]
        if desc_key and desc_key not in document:
            document[desc_key] = default_desc


def _weather_map_strings(document, relative):
    from .map_catalog import WEATHER_MAPS

    suffixes = {'evening': 'Закат', 'fog': 'Туман'} if relative == STRINGS_RU else {
        'evening': 'Sunset', 'fog': 'Fog'}
    directories = {'rudniki': '06_rudniki_rd', 'amigosville': '05_amigosville_am',
                   'italy': '22_italy_it'}
    for key, (_, base, preset) in WEATHER_MAPS.items():
        directory = directories[base]
        name = document.get(f'#maps:{base}:{directory}/{directory}.sc2')
        if name:
            document[f'#maps:{key}:{directory}/{key}.sc2'] = f'{name} — {suffixes[preset]}'


def _sandbox_controls(document):
    page, = (node for node in document['Prototypes'] if node['name'] == 'KeyboardMouseControlOptionsPage')
    scroll, = (node for node in page['children'] if node['name'] == 'ScrollView')
    container, = (node for node in scroll['children'] if node['name'] == 'scrollContainerControl')
    controls = container['children']
    bindings, = (node for node in controls if node['name'] == 'KeyBindings')

    title = {'class': 'UIStaticText', 'name': 'SolbreakerSandboxControls', 'input': False,
             'size': [1024., 38.], 'classes': 'pane-bg', 'components': {
                 'Anchor': {'leftAnchorEnabled': True, 'leftAnchor': 5.,
                            'rightAnchorEnabled': True, 'rightAnchor': 5.},
                 'Background': {'leftRightStretchCap': 5.},
                 'StyleSheet': {'styles': '~res:/UI/Screens3/Background.style.yaml'},
                 'UITextComponent': {'text': 'Local/SbTitle', 'fontPath': '~res:/Fonts/WarHeliosCondCBold.ttf',
                                     'fontSize': 22., 'color': [1., 1., 1., 1.],
                                     'colorInheritType': 'COLOR_IGNORE_PARENT',
                                     'align': ['HCENTER', 'VCENTER']}}}
    fov = {
        'prototype': 'SettingsCommon/SliderWithCaption', 'name': 'SolbreakerFieldOfView',
        'components': {
            'Anchor': {'leftAnchorEnabled': True, 'leftAnchor': 5.,
                       'rightAnchorEnabled': True, 'rightAnchor': 5.},
            'LinearLayout': {'spacing': 15., 'dynamicSpacing': False},
        },
        'children': [
            {'path': 'ValueAndCaption', 'components': {'SizePolicy': {'horizontalPolicy': 'PercentOfParent'}}},
            {'path': 'ValueAndCaption/GroupCaption', 'components': {'UITextComponent': {'text': 'Local/SbFov'}}},
            {'path': 'ValueAndCaption/Value', 'components': {'UITextComponent': {'text': '54°'}}},
            {'path': 'Slider', 'minValue': 40., 'maxValue': 100., 'value': 54., 'children': [
                {'class': 'UIControl', 'name': 'SolbreakerFovValue', 'input': False, 'visible': False},
            ]},
        ],
    }
    controls[:] = [node for node in controls if node['name'] not in (title['name'], fov['name'])]
    controls.insert(2, fov)
    controls.insert(controls.index(bindings), title)


def _fill_vehicle_names(document, relative):
    names = VEHICLE_NAMES
    if relative == STRINGS_RU:
        names = {**names, **VEHICLE_NAMES_RU}
    keys = {f"{key}{suffix}": name for key, name in names.items() for suffix in ("", "_short")}
    keys.update(VEHICLE_NAME_KEYS)
    for key, name in keys.items():
        current = document.get(key, "").strip()
        if current in ("", key, key.removeprefix("#")):
            document[key] = name


def patched_strings(source, relative, *, navigation_enabled=True):
    document = yaml.load(dvpl.read(source), Loader=_StringsLoader)
    if not isinstance(document, dict):
        raise ValueError("Unsupported string table")
    for key, text in CONSUMABLE_STRINGS[relative].items():
        if not isinstance(document.get(key), str):
            raise ValueError(f"Missing string table key: {key}")
        document[key] = text
    # The pinned training catalog exposes Lagoon without either locale label.
    for key, text in LOCAL_TRAINING_MAP_STRINGS.get(relative, {}).items():
        document.setdefault(key, text)
    _fill_vehicle_names(document, relative)
    document.update(LOCAL_PROVISION_STRINGS.get(relative, {}))
    locale = 'ru' if relative == STRINGS_RU else 'en'
    fill_item_strings(document, locale)
    document.update(_local_labels(relative))
    _settings_parameter_case(document)
    _weather_map_strings(document, relative)
    if navigation_enabled:
        document['#training_rooms:CreationScreen/Header'] = client_battle_settings.STRINGS[locale]['Settings']
    # Every scalar was loaded as text, so the dump quotes anything that would
    # otherwise resolve to another type; all other keys keep their values.
    return dvpl.encode(yaml.safe_dump(document, sort_keys=False, allow_unicode=True,
                                      width=1 << 30).encode())


_SETTINGS_SHARED_LABELS = frozenset((
    'Options', 'hangar menu settings', 'hangar menu logout', 'SETTINGS_BUTTON_LANGUAGE',
    'MARKER_SETTINGS_DESTROYED', 'Allies', 'Enemies', 'Apply', 'Cancel', 'Clear', 'Warning',
    '#battle_results:TeamPage/TeamAlly', '#battle_results:TeamPage/TeamEnemy',
    'Switch/HubridPanel/Lobby/Close',
))
_SETTINGS_SHARED_PREFIXES = (
    '#language:Selection/', '#common:DialogButton/', '#account:Completion/',
    '#account:Blocks/MobilePhone/', '#bonus_code:Dialog_Add/',
    'AccountDeletionCodeDialog/', 'AccountManagement/ClanLeaderWarningDialog',
    'DeletionConfirmationDialog/', 'DeletionPortalOnlyDialog/',
    'Persona/CredentialsConflict', 'Persona/UseExistingAccountError/',
)


def _settings_parameter_case(strings):
    for key, value in strings.items():
        if (not isinstance(key, str) or not isinstance(value, str)
                or any(marker in value for marker in ('{', '%', '<'))):
            continue
        setting = key.startswith('#settings:') and '/InBattleCommands/' not in key
        if not (setting or key in _SETTINGS_SHARED_LABELS or key.startswith(_SETTINGS_SHARED_PREFIXES)):
            continue
        if any(word in key.casefold() for word in ('description', 'tooltip', 'hint')):
            continue
        strings[key] = value.upper()


def _settings_label_bindings(document):
    for node in walk_dicts(document):
        for binding in node.get('bindings', []):
            if (isinstance(binding, list) and len(binding) >= 2
                    and binding[0] == 'UITextComponent.text'
                    and binding[1].startswith('capitalize(') and binding[1].endswith(')')):
                binding[1] = binding[1][11:-1]


def _battle_loading_labels(document):
    container, = (node for node in walk_dicts(document) if node.get('name') == 'battle-type-container')
    container['components']['LinearLayout']['skipInvisible'] = True
    chips = {chip['name']: chip for chip in container['children']}
    for mode_class in BATTLE_LOADING_MODES:
        name = f'solbreaker-loading-{mode_class}'
        chips[name] = {'prototype': 'battle-type', 'name': name}
        container['children'].append(chips[name])
    labels = {
        'battle-type-basic': 'Elimination',
        'battle-type-supremacy': 'Supremacy',
        **{f'solbreaker-loading-{mode_class}': key for mode_class, key in BATTLE_LOADING_MODES.items()},
    }
    for name, key in labels.items():
        chips[name]['children'] = [{
            'path': 'value',
            'components': {'UITextComponent': {'text': f'Local/BattleLoading/{key}'}},
        }]
    # UITipsView sets the stock hintText from its random hints when the map
    # loads. Give the objective its own text slot within that same control.
    hint, = (n for n in walk_dicts(document) if n.get('name') == 'hint')
    hint['components']['LinearLayout']['skipInvisible'] = True
    stock, = (n for n in hint['children'] if n.get('path') == 'hintText')
    objective = deepcopy(stock)
    # The imported Tips prototype normally uses only its own font sheet.
    # Its stock text must also see the battle loading screen's mode selector.
    stock['components']['StyleSheet'] = {
        'inheritsStylesFromParent': True,
        'styles': '~res:/UI/Screens/Fonts.yaml;~res:/UI/Screens/Battle/Styles/BattleLoadingScreenStyles.yaml'}
    stock['components']['UIOpacityComponent'] = {}
    del objective['path']
    objective.update(name='sense-objective', **{'class': 'UIStaticText', 'input': False})
    components = objective['components']
    components['UITextComponent']['text'] = 'Local/Sense/Objective'
    components['SizePolicy']['verticalPolicy'] = 'PercentOfContent'
    components['Anchor'] = {'hCenterAnchorEnabled': True}
    components['StyleSheet'] = {'inheritsStylesFromParent': True,
                                'styles': '~res:/UI/Screens/Fonts.yaml'}
    hint['children'].append(objective)
    header, = (n for n in walk_dicts(document) if n.get('name') == 'table-header')
    for name, key in (('title-left', 'Personal'), ('title-right', 'Opponents')):
        stock, = (n for n in header['children'] if n['name'] == name)
        label = deepcopy(stock)
        label['name'] = 'sense-' + name
        label['components']['UITextComponent']['text'] = 'Local/Sense/' + key
        header['children'].append(label)


def _battle_loading_styles(document):
    styles = document['StyleSheets']
    styles.extend([
        {'selectors': ['#sense-objective', '#sense-title-left', '#sense-title-right'],
         'properties': {'visible': False}},
        {'selectors': ['.virtual * #sense-objective', '.virtual * #sense-title-left', '.virtual * #sense-title-right'],
         'properties': {'visible': True}},
        {'selectors': ['.virtual * #hintText', '.virtual * #title-left', '.virtual * #title-right'],
         'properties': {'visible': False}},
        {'selectors': ['.virtual * #hintText'], 'properties': {'opacity-opacity': 0.}},
        {'selectors': [f'#solbreaker-loading-{mode_class}' for mode_class in BATTLE_LOADING_MODES],
         'properties': {'visible': False}},
        {'selectors': [f'.{mode_class} * #solbreaker-loading-{mode_class}'
                       for mode_class in BATTLE_LOADING_MODES],
         'properties': {'visible': True}},
        {'selectors': [f'.{mode_class} * #battle-type-container #battle-type-basic'
                       for mode_class in BATTLE_LOADING_MODES],
         'properties': {'visible': False}},
        # Event names take precedence over round rules. In a regular
        # Supremacy replay, the Supremacy flag takes precedence over Encounter.
        {'selectors': [f'.{mode_class} * #battle-type-container #battle-type-supremacy'
                       for mode_class in BATTLE_LOADING_MODES if mode_class != 'regular']
                      + ['.supremacyMode * #battle-type-container #solbreaker-loading-regular'],
         'properties': {'visible': False}},
    ])


def _sense_result_widgets(document, relative):
    sense = 'int(gameplayMode) == 21'

    def control(name):
        found, = (n for n in walk_dicts(document) if n.get('name') == name)
        return found

    if relative == RESULTS_FOOTER:
        root = control('BattleResultsFooter')
        variables = root['components']['UIDataLocalBindingsComponent']['data']
        title, = (row for row in variables if row[1] == 'gameModeStr')
        title[2] = f'when {sense} -> "{SENSE_TITLE}", ({title[2]})'
        # DAVA's results model has no individual place. Compare actual kills
        # so equal scores share a place even if the table is re-sorted by XP.
        ahead = ' + '.join(
            f'(when senseCount > {i} and senseContestants[{i}].kills > senseKills -> 1, 0)'
            for i in range(SENSE_RESULT_CONTESTANT_LIMIT))
        variables.extend([
            ['vector<TeamData>', 'senseContestants', 'results.teams.my.dataSort'],
            ['int', 'senseCount', 'Size(senseContestants)'],
            ['int', 'senseKills', 'results.battleStats.vehiclesDestroyed'],
            ['int', 'sensePlace', f'when {sense} -> 1 + {ahead}, 0'],
        ])
        game_type = control('GameType')['components']['UIChildComponent0']
        game_type['condition'] = f'({sense}) or ({game_type["condition"]})'
        game_type['args']['caption'] = (
            f'when {sense} -> format(localize("Local/Sense/Placement"), '
            '{ "place" = sensePlace; "count" = senseCount; "kills" = senseKills; }), ""')
    elif relative == RESULTS_LABEL:
        control('InfoLabel')['components']['UIDataParamsComponent']['params'].append(
            ['string', 'caption', '""', '""'])
        text, = (b for b in control('Value')['bindings'] if b[0] == 'UITextComponent.text')
        text[1] = f'when caption != "" -> caption, textValue == "{SENSE_TITLE}" -> localize(textValue), {text[1]}'
    elif relative == RESULTS_ROW:
        text, = (b for b in control('Kills')['bindings'] if b[0] == 'UITextComponent.text')
        text[1] = f'when int(gameMode) == 21 -> data.kills, ({text[1]})'
    elif relative == RESULTS_TABLE:
        root = control('TeamEffectivenessTable')
        local = root['components']['UIDataLocalBindingsComponent']['data']
        local.insert(0, ['bool', 'senseResults', sense])
        title, = (row for row in local if row[1] == 'myTeamTitle')
        title[2] = f'when senseResults -> "Local/Sense/Standings", ({title[2]})'
        for node in walk_dicts(document):
            for binding in node.get('bindings', ()):
                prop, expr = binding[:2]
                if prop == 'SizePolicy.horizontalValue' and expr == '(rowWidth * 2) + 1':
                    binding[1] = 'when senseResults -> rowWidth, ' + expr
        # Only the personal competition has one list. The native repeat
        # template normally pads both columns with teamData.teamTable.
        mine = control('MyCommandRows')['components']['UIRepeatComponent']
        mine['dataContainer'] = 'when senseResults -> myTeamData, teamData.teamTable'
        # The stock first-show animation otherwise moves rows from their old
        # damage-sorted slots and asks other players' rows for the local selection.
        mine['args']['item'] = 'when senseResults -> _index, (' + mine['args']['item'] + ')'
        other = control('EnemyCommandRows')
        other['components']['UIRepeatComponent']['dataContainer'] = (
            'when senseResults -> null, teamData.teamTable')
        control('TableNav')['components']['LinearLayout']['skipInvisible'] = True
        control('scrollContainerControl')['components']['LinearLayout']['skipInvisible'] = True
        for name in ('EnemyTeam', 'Separators', 'VerticalSeparatorWrapper',
                     'VerticalLineTopHolder', 'VerticalLineBottomHolder'):
            control(name).setdefault('bindings', []).append(['visible', 'not senseResults'])
        for binding in other['bindings']:
            if binding[0] == 'visible':
                binding[1] = 'not senseResults and (' + binding[1] + ')'


def _sense_effect_catalog(source, relative):
    from .sense_leakage.abilities import CATALOG

    root = ElementTree.fromstring(dvpl.read(source))
    # The battle-effects loader filters its particle and sound sources using
    # the arena's game mode and the native equipment XML names.
    names = {ability.spec.tag for ability in CATALOG}
    names.update(('engineBoostII', 'damageBoostII', 'reloadBoostII', 'rammingII', 'lightningII'))
    for equipment in root:
        if equipment.tag in names and (mode_filter := equipment.find('gameModeFilter')) is not None:
            if mode_filter.find('virtual') is None:
                ElementTree.SubElement(mode_filter, 'virtual')
    if relative == GRAVITIZING_PROVISIONS:
        # Stock 11.22 cards point at the stronger Hellgames descriptions.
        # Leave those strings alone and correct only the combined catalog.
        engines = _gravitizing_engines()
        for item in root:
            ident = item.findtext('id')
            if ident in engines:
                item.find('description').text = f'Local/Gravitizing/Engine/{ident}'
                item.find('display_params/engine__power').text = str(round((engines[ident].engine - 1.) * 100))
    if relative == GRAVITY_ABILITIES:
        jump = root.find('gravityJump')
        if jump is None or jump.findtext('id') != str(GRAVITY_JUMP_SPEC.ident):
            raise ValueError('Unsupported Lunar ability catalog')
        # Tier limits belong to the server's Lunar assignment.
        # The same item can be issued independently by the other sandboxes.
        vehicle_filter = jump.find('vehicleFilter')
        vehicle_filter.clear()
        exclude = ElementTree.SubElement(vehicle_filter, 'exclude')
        vehicle = ElementTree.SubElement(exclude, 'vehicle')
        ElementTree.SubElement(vehicle, 'tags').text = 'heavyTank'
        jump.find('script/cooldown').text = f'{GRAVITY_JUMP_SPEC.cooldown:g}'
    return dvpl.encode(ElementTree.tostring(root, encoding='utf-8'))


def _shop_art(detail):
    # A pack may replace a Quick Start sprite with a local URL too.
    from .market import NATIVE_SHOP_SPRITES
    sprite = ' or '.join(f'product.contentUrl == "{name}"' for name in NATIVE_SHOP_SPRITES)
    layers = []
    for native in (True, False):
        binding = 'Background.sprite' if native else 'UIUrlImageComponent.imageUrl'
        condition = f'({sprite})' if native else f'not ({sprite})'
        components = {
            'Background': {'drawType': 'DRAW_SCALE_PROPORTIONAL'},
            'Anchor': {'hCenterAnchorEnabled': True, 'vCenterAnchorEnabled': True,
                       'vCenterAnchor': 0. if detail else -14.},
            'SizePolicy': {'horizontalPolicy': 'PercentOfParent', 'verticalPolicy': 'PercentOfParent'},
        }
        bindings = [[binding, f'when {condition} -> product.contentUrl, ""']]
        if native:
            bindings.extend([['SizePolicy.horizontalValue', 'when product.id == 2003 -> 145, 90'],
                             ['SizePolicy.verticalValue', 'when product.id == 2003 -> 124, 69']])
        else:
            components['UIUrlImageComponent'] = {}
            components['SizePolicy'].update(horizontalValue=90., verticalValue=105. if detail else 69.)
            if detail:
                # With no guaranteed items 11.22 crops 72 px off the lower panel.
                components['Anchor']['hCenterAnchor'] = -32.
                bindings.append(['Anchor.vCenterAnchor', 'when product.content.Empty() -> 58, 22'])
        layers.append({
            'class': 'UIControl', 'name': 'SolbreakerArt' if native else 'ContainerArt', 'input': False,
            'components': components,
            'bindings': bindings,
        })
    return layers


def _chest_subtitle(root):
    """Keep the original scene, controls and rewards. Fill the optional second line."""
    from .containers import RECEIPT
    # ChestUsage reuses its screen on "Open again". LocalVars only take
    # initial values, whereas LocalBindings follow the inventory delta.
    components = root['components']
    variables = components.setdefault('UIDataLocalBindingsComponent', {'data': []})['data']
    old = components['UIDataLocalVarsComponent']['data']
    # Offline labs may have only the patched resource. Replace our own
    # entries in v80 LocalVars or v81–82 LocalBindings without touching others.
    patched = any(row[1] == 'openingText' for row in (*old, *variables))
    if patched:
        names = {'duplicateGold', 'duplicateCredits', 'duplicateText', 'bonusId',
                 'levelMask', 'openingChain', 'openingText'}
        for rows in (old, variables):
            rows[:] = [row for row in rows if row[1] not in names]
    for key, name in (('compensation', 'duplicateGold'), ('compensation_credits', 'duplicateCredits')):
        slot = f'"{RECEIPT[key].name}"'
        ids = 'session.artefacts.artefactIds'
        variables.append(['int', name, f'when {ids}.Contains({slot}) -> {ids}[{slot}], 0'])
    variables.append(['string', 'duplicateText',
                      '(when duplicateGold > 0 -> str1000Separated(duplicateGold) + " " + '
                      'localize("Local/Storage/Gold"), "") + '
                      '(when duplicateGold > 0 and duplicateCredits > 0 -> " + ", "") + '
                      '(when duplicateCredits > 0 -> str1000Separated(duplicateCredits) + " " + '
                      'localize("Local/Storage/Credits"), "")'])
    variables.append(['string', 'openingText',
                      'when not empty(duplicateText) -> localize("Local/Storage/Duplicate") + " — " + '
                      'duplicateText, ""'])
    if patched:
        return
    subtitle, = (node for node in walk_dicts(root) if node.get('name') == 'Description'
                 and ['UITextComponent.text', 'localize(descriptionText)'] in node.get('bindings', ()))
    subtitle['classes'] = 't-body bold yellow-lightning-text'
    subtitle['bindings'] = [
        ['visible', 'not empty(openingText) or not empty(descriptionText)'],
        ['UITextComponent.text', 'when not empty(openingText) -> openingText, localize(descriptionText)'],
    ]


def _chest_bulk_button(document):
    """Add a side-by-side bulk open button (up to 10 containers at once)."""
    holder = next((slot for slot in document.get('Slots', ()) if slot.get('name') == 'OpenChestHolder'), None)
    if holder is None:
        return
    children = holder.get('children', [])
    row = next((node for node in children if node.get('name') == 'OpenButtonsRow'), None)
    if row is not None:
        open_btn = next(node for node in row.get('children', ()) if node.get('name') == 'OpenButton')
        idx = children.index(row)
    else:
        open_btn = next(node for node in children if node.get('name') == 'OpenButton')
        idx = children.index(open_btn)
    open_btn.get('components', {}).pop('Anchor', None)
    bulk_btn = {
        'class': 'UIControl', 'name': 'OpenBulkButton', 'input': False,
        'components': {
            'SizePolicy': {'horizontalPolicy': 'PercentOfFirstChild',
                           'verticalPolicy': 'PercentOfFirstChild'},
            'UIChildComponent0': {
                'condition': 'chestsCount >= 2',
                'prototypePath': '~res:/UI/Screens3/Lobby/Shop/ShopSlider/ChestPurchaseButton.yaml',
                'args': {
                    'hideQuantity': 'false',
                    'description': 'capitalize(localize("Chests/Open"))',
                    'quantity': 'when chestsCount >= 10 -> 10, chestsCount',
                    'enabled': 'isAnimationsFinished',
                },
                'eventActions': [['OnButtonClicked', 'OnOpenAllAutoChests', '']],
            },
        },
        'bindings': [['visible', 'chestsCount >= 2']],
    }
    children[idx] = {
        'class': 'UIControl', 'name': 'OpenButtonsRow', 'input': False,
        'components': {
            'Anchor': {'hCenterAnchorEnabled': True},
            'LinearLayout': {'orientation': 'LeftToRight', 'spacing': 12.0},
            'SizePolicy': {'horizontalPolicy': 'PercentOfChildrenSum',
                           'verticalPolicy': 'PercentOfMaxChild'},
        },
        'children': [open_btn, bulk_btn],
    }


def _shop_description():
    """GGM refreshes every two minutes. Read charm counts from the live inventory."""
    from .containers import CHARMS, CHARM_TRACKS
    from .market import CONTAINER_OFFERS, _PRODUCTS_BY_ACTION

    ids = 'session.artefacts.artefactIds'
    cases = []
    for kind, (track, _) in CHARM_TRACKS.items():
        if 'container:' + kind not in _PRODUCTS_BY_ACTION:
            continue
        ident = _PRODUCTS_BY_ACTION['container:' + kind]['id']
        slot = f'"{CHARMS[track].name}"'
        count = f'(when {ids}.Contains({slot}) -> {ids}[{slot}], 0)'
        skus = [sku for sku, _, _ in CONTAINER_OFFERS.get(ident, ())] or [ident]
        match = ' or '.join(f'product.id == {sku}' for sku in skus)
        cases.append(f'{match} -> localize("Local/Shop/Progress/{ident}", {{ "count" = {count}; }})')
    return 'when ' + ', '.join(cases) + ', product.description'


def _daily_chest_row(root):
    # Reuse the game's live DailyChestSlot (countdown, free claim, purchase
    # confirmation). It is otherwise only instantiated on an empty shop.
    components = root['components']
    params = components['UIDataParamsComponent']['params']
    if not any(row[1] == 'shopModel' for row in params):
        params.append(['ShopData', 'shopModel', 'null', '{ }'])
    children = root.setdefault('children', [])
    children[:] = [node for node in children if node.get('name') != 'DailyChests']
    components.setdefault('SizePolicy', {})['horizontalPolicy'] = 'PercentOfMaxChild'
    args = {key: key for key in ('initializationEnded', 'isAtLeastMediumDevice', 'shopScrollBottomOffset',
                                 'shopScrollTopOffset', 'arabicLocalization', 'smallScreen', 'debugMode')}
    args.update(dailyChestsCommon='chestsData', dailyChest='_item', serverTime='session.serverTime',
                selected='false')
    children.append({
        'class': 'UIControl', 'name': 'DailyChests', 'input': False,
        'components': {
            'FlowLayout': {'hDynamicPadding': True, 'alignment': 'Center', 'hSpacing': 48., 'vSpacing': 36.},
            'SizePolicy': {'horizontalPolicy': 'FixedSize', 'horizontalValue': 816.,
                           'verticalPolicy': 'PercentOfChildrenSum'},
            'UIRepeatComponent': {
                'control': '~res:/UI/Screens3/Lobby/Chests/DailyChestSlot.yaml',
                'dataContainer': 'when section.id == 1002 and not isNull(shopModel) -> shopModel.chests, null',
                'args': args, 'eventActions': [['ON_CHEST_CLICKED', 'ON_CHEST_CLICKED', '_event']],
            },
        },
    })


def _shop_pack_options(footer):
    """Use the native quantity control on the standard (closed-box) slider too."""
    controls, = (c for c in footer['children'] if c['name'] == 'ButtonsWrapper')
    # Keep the existing swipe handler and bind to the same selection as the
    # pager. Only the visible selector changes, not payment or confirmation.
    controls['children'] = [{
        'class': 'UIControl', 'name': 'QuantityOptions', 'input': False,
        'components': {
            'LinearLayout': {'padding': '4', 'spacing': 2.},
            'SizePolicy': {'horizontalPolicy': 'Formula', 'horizontalFormula': 'childrenCount * 64 + 6',
                           'verticalPolicy': 'PercentOfMaxChild'},
            'UISwitchBarComponent': {'onSelectElement': 'CHANGED_SELECTED_ITEM',
                                     'onSelectElementData': '_selectedElement'},
            'UIRepeatComponent': {
                'control': '~res:/' + SHOP_PACK_OPTION.removesuffix('.dvpl'),
                'dataContainer': 'slider.products',
                'args': {'index': '_index', 'product': '_item', 'maxWidth': '62.000000',
                         'isSelected': 'currentIndex == _index'},
            },
        },
        'bindings': [['UISwitchBarComponent.selectedElement', 'currentIndex']],
    }]


def _shop_pack_option(document):
    # Empty product.content keeps these purchases closed. Native Mystery
    # options still use chest.stuff.quantity, including any timed offers.
    holder, = (node for node in walk_dicts(document) if node.get('control') == 'ChestInfo')
    holder['condition'] = 'not isNull(product)'
    label, = (node for node in walk_dicts(document) if node.get('name') == 'Quantity')
    text, = (row for row in label['bindings'] if row[0] == 'UITextComponent.text')
    text[1] = ('when not isNull(chest) -> "×" + str(chest.stuff.quantity), '
               'localize("Local/Shop/Quantity/" + str(product.id))')


def _shop_slider_layers(model):
    # The generic slider only loads backgrounds. Mystery has no content URL
    # and keeps the native illustration, quantity and possible rewards.
    visible = f'not isNull({model}) and not {model}.noArt'
    art = _shop_art(False)[1]
    art['components']['SizePolicy'].update(horizontalValue=82., verticalValue=62.)
    art['components']['Anchor']['vCenterAnchor'] = -21.
    art['bindings'] = [['UIUrlImageComponent.imageUrl', f'when {visible} -> {model}.contentUrl, ""']]
    quantity = {
        'class': 'UIControl', 'name': 'PackQuantity', 'input': False,
        'classes': 't-title bold white-wild-sand-text',
        'components': {
            'Anchor': {'hCenterAnchorEnabled': True, 'vCenterAnchorEnabled': True, 'vCenterAnchor': 99.},
            'SizePolicy': {'horizontalPolicy': 'PercentOfParent', 'verticalPolicy': 'PercentOfContent'},
            'StyleSheet': {'styles': '~res:/UI/Screens3/Font.style.yaml'},
            'UITextComponent': {'align': ['HCENTER', 'VCENTER']},
        },
        'bindings': [['UITextComponent.text',
                      f'when {visible} -> localize("Local/Shop/Quantity/" + str({model}.id)), ""']],
    }
    return [art, quantity]


def _shop_info_text(slot):
    # The stock six-line viewport cuts off odds and the duplicate table.
    # Use the empty space above the footer, keeping scroll on narrow screens.
    scroll, = (c for c in walk_dicts(slot) if c.get('name') == 'ScrollArea')
    scroll['components']['SizePolicy']['verticalFormula'] = 'min(maxChild, 350)'
    text, = (node for node in walk_dicts(scroll) if node.get('name') in ('description', 'Description'))
    text['components']['UIChildComponent0']['args'].update(
        defaultStyle='"t-body regular white-wild-sand-text"', text=_shop_description())
    text['components']['UIOpacityComponent'] = {'opacity': .83}


def _patch_shop(document, relative):
    root, = document['Prototypes']
    versions = {SHOP_SLIDER_INFO: 152, SHOP_PACK_DIALOG: 151, SHOP_PACK_IMAGE: 133}
    if document.get('Header') != {'version': versions.get(relative, 161)}:
        raise ValueError(f'Unsupported WebMarket resource: {relative}')
    if relative == SHOP_PACK_OPTION:
        return _shop_pack_option(document)
    if relative == SHOP_PACK_IMAGE:
        # Keep the product art inside the left half, clear of the title.
        image, = (node for node in walk_dicts(root) if node.get('name') == 'imageContent')
        image['bindings'] = [
            ['UIUrlImageComponent.imageUrl', 'imageUrl'],
            ['SizePolicy.horizontalValue', 'align * 0.72'], ['SizePolicy.verticalValue', 'align * 0.72'],
            ['Anchor.leftAnchor', 'align * 0.10'], ['Anchor.topAnchor', '320 - align * 0.36'],
        ]
        return
    if relative == CHEST_INFO:
        overlay, = (node for node in walk_dicts(document) if 'showChances' in node)
        overlay['showChances'] = 'not isNull(stuff) and not isNull(stuff.chestInfo)'
        return
    if relative == SHOP_SLIDER_INFO:
        overlay, = (node for node in walk_dicts(document) if 'rightCornerContent' in node)
        overlay['rightCornerContent'] = 'when not isNull(chest) -> InfoButton, null'
        return
    if relative == DAILY_CHEST_LOADER:
        # The server publishes the correct local URL for each card, including
        # its content hash. No fixed loopback port and no fallback to a CDN.
        image, = (row for node in walk_dicts(root) for row in node.get('bindings', ())
                  if row[0] == 'UIUrlImageComponent.imageUrl')
        image[1] = 'localize("Local/Shop/Daily/" + dailyChest.name)'
        return
    if relative == CHEST_CONTENT:
        for node in walk_dicts(document.get('Slots', [])):
            text = node.get('text')
            if isinstance(text, str) and text.startswith('localize(model.params.contentDescription,'):
                progress = 'model.params.resourceProgress.progress'
                node['text'] = (f'when {progress}.maximum > 0 and {progress}.value >= {progress}.maximum '
                                f'-> localize("Local/Storage/Guaranteed"), {text}')
        _chest_bulk_button(document)
        return _chest_subtitle(root)
    slots = {slot['name']: slot for slot in document['Slots']}
    if relative == SHOP_PACK_DIALOG:
        return _shop_pack_options(slots['Footer'])
    if relative == SHOP_PACK_CONTENT:
        _shop_info_text(slots['ProductDescription'])
        bundle, = (node for node in walk_dicts(slots['ProductContent']) if node.get('name') == 'BundleContent')
        bundle['components']['UIChildComponent1']['condition'] = 'not product.content.Empty()'
        return
    if relative == SHOP_SCREEN:
        # With no section backdrop, 11.22 resolves view.backgroundUrl to a
        # transparent CDN image. Keep the hangar blur and native particles.
        for child in root.get('children', ()):
            if child.get('name') == 'Background':
                child['components'].pop('UIUrlImageComponent', None)
                child['bindings'] = [row for row in child.get('bindings', ())
                                     if row[0] != 'UIUrlImageComponent.imageUrl']
        # In 11.22 the optional NetEase ticket is converted to a ResourceModel
        # before the China-only panel's visibility condition is evaluated.
        params = root['components']['UIDataParamsComponent']['params']
        params[:] = [row for row in params if row[:2] != ['ResourceModel', 'blackTicketModel']]
        for item in walk_dicts(root):
            if item.get('statsPanelAdditionalContent') == 'BlacketPanel':
                item['statsPanelAdditionalContent'] = 'null'
        document['Slots'] = [slot for slot in document['Slots'] if slot['name'] != 'BlacketPanel']
        # Leave enough space to scroll the previous section's prices offscreen.
        slots['SectionsHolder']['components']['LinearLayout']['padding'] = '32; 96'
        for repeat in walk_dicts(slots['SectionsHolder']):
            if repeat.get('dataContainer') == 'shop.sections':
                repeat['args']['shopModel'] = 'shop'
        label, = (c for c in slots['EmptyShop']['children'] if c['name'] == 'Label')
        label['components']['UITextComponent']['text'] = 'Local/ShopSync'
    elif relative == SHOP_SECTION:
        # Three starters and two rows of three container families.
        small = slots['SmallScreenChildren']['components']
        small['UIRepeatComponent']['args']['itemsLimit'] = '0'
        small['FlowLayout'].update(hDynamicPadding=True, alignment='Center')
        root['components']['Anchor'] = {'hCenterAnchorEnabled': True}
        grid = slots['DefaultChildren']
        grid['components']['FlowLayout'].update(hDynamicPadding=True, alignment='Center')
        grid['bindings'] = [['SizePolicy.horizontalValue', '816']]
        args = grid['components']['UIRepeatComponent']['args']
        args.update(itemsLimit='0', itemsInLine='3', sectionWidth='848')
        _daily_chest_row(root)
    elif relative == SHOP_LOADER:
        controls = {c['name']: c for c in root['children']}
        controls['Image']['children'] = _shop_art(False)
        # The PC build has no bg_shop_product_panel sprite.
        controls['Fade']['components']['Background'] = {'drawType': 'DRAW_FILL'}
    elif relative == SHOP_SLIDER:
        current, = (n for n in walk_dicts(root) if n.get('name') == 'Image')
        current['children'] = _shop_slider_layers('product')
        slots['ImageNext']['children'] = _shop_slider_layers('nextProduct')
        # The PC build has no bg_shop_product_panel for rotating offers either.
        for node in walk_dicts(root):
            bg = node.get('components', {}).get('Background', {})
            if bg.get('sprite') == '~res:/Gfx/Lobby/backgrounds/bg_shop_product_panel':
                node['components']['Background'] = {'drawType': 'DRAW_FILL'}
    elif relative == SHOP_CONTENT:
        # Keep the native quantity label. Offset the image above the prize strip.
        simple, = (node for node in walk_dicts(root) if node.get('name') == 'SimpleContent')
        simple.update(pivot=[.5, .5], scale=[1.36, 1.36])
        simple['components']['Anchor']['vCenterAnchor'] = -29.
        title, = (c for c in slots['SimpleTitle']['children'] if c['name'] == 'text')
        title['components']['SizePolicy'].update(horizontalFormula='parentRest')
        # The rotating card shows the count under its icon. Keep the full
        # product name with its pack size in the purchase dialog.
        text, = (row for row in title['bindings'] if row[0] == 'UITextComponent.text')
        text[1] = 'when product.id >= 3000 -> localize("Local/Shop/Name/" + str(product.id)), product.name'
        # The native New badge shares this line with the product name.
        title['components']['UITextComponent'].update(align=['HCENTER', 'VCENTER'], fitting='FITTING_REDUCE')
        footer, = (node for node in walk_dicts(root) if node.get('control') == 'FooterWrapper')
        footer['condition'] = 'footerVisible and not hideFooter'
    elif relative == SHOP_INFO:
        overlay, = (node for node in walk_dicts(root) if 'backContent' in node)
        overlay['backContent'] = 'null'
        image, = (node for node in walk_dicts(slots['Content']) if node.get('name') == 'ImageWrapper')
        image['children'] = _shop_art(True)
        _shop_info_text(slots['ProductDescription'])
        bundle, = (node for node in walk_dicts(slots['Content']) if node.get('name') == 'bundleContent')
        # Random contents and actions have no guaranteed currency to list.
        bundle['components']['UIChildComponent1']['condition'] = (
            'not isNull(product.subscriptionInfo) or product.content.Empty()')


def patched_resource(source, relative, *, navigation_enabled=True):
    if relative in CONSUMABLE_STRINGS:
        return patched_strings(source, relative, navigation_enabled=navigation_enabled)
    if relative in SENSE_EFFECT_CATALOGS:
        return _sense_effect_catalog(source, relative)
    if relative not in UI_RESOURCES:
        raise ValueError(f"Unsupported UI resource: {relative}")
    if relative == RESULTS_TABLE_INIT:
        text = dvpl.read(source).decode()
        header = 'animation TeamEffectiveness(bool replacing)'
        if not text.startswith(header) or '{' not in text:
            raise ValueError('Unsupported native team results animation')
        opening = text.index('{') + 1
        sort = ('\n    if (int(gameplayMode) == 21)\n    {\n'
                '        ChangeData(selectedFilter, int(eTeamEffectivenessFilterType.Kills));\n'
                '        Event("TeamPageTableSorting", arg1 = eTeamEffectivenessFilterType.Kills, '
                'arg2 = false);\n    }\n')
        return dvpl.encode((text[:opening] + sort + text[opening:]).encode())
    if relative == BASE_LOBBY_ACTIONS:
        text = dvpl.read(source).decode('utf-8')
        return dvpl.encode((text + '''
action SolbreakerSettingsSaved(int arg1)
{
    Event("BACK_EVENT");
    ChangeData(localSettingsSavedToast, true);
    Wait(3.0);
    ChangeData(localSettingsSavedToast, false);
}
''').encode('utf-8'))
    if relative == HANGAR_ACTIONS:
        text = dvpl.read(source).decode('utf-8')
        return dvpl.encode(client_bot_mode.patch_hangar_actions(text).encode('utf-8'))
    if relative == INVENTORY_ACTIONS:
        text = dvpl.read(source).decode('utf-8')
        before = 'Event("ON_INVENTORY_TAB_SELECT", arg1=selected);'
        if text.count(before) != 1:
            raise ValueError("Unsupported inventory selection action")
        # Hidden tabs must also be skipped by keyboard/controller selection.
        after = ('if (selected == InventoryTabType.CREW)\n'
                 '    {\n'
                 '        Event("ON_INVENTORY_TAB_SELECT", arg1=InventoryTabType.PROGRESS);\n'
                 '    }\n'
                 '    else\n'
                 '    {\n'
                 '        Event("ON_INVENTORY_TAB_SELECT", arg1=selected);\n'
                 '    }')
        return dvpl.encode(text.replace(before, after).encode('utf-8'))
    document = yaml.safe_load(dvpl.read(source))
    if relative == KEYBOARD_OPTIONS:
        _sandbox_controls(document)
    elif relative == BATTLE_LOADING:
        _battle_loading_labels(document)
    elif relative == BATTLE_LOADING_STYLES:
        _battle_loading_styles(document)
    elif relative == GUN_MARK:
        # A training result has level zero. Only the small icon set includes
        # that level, even though the results page requests the large variant.
        root, = (p for p in document['Prototypes'] if p.get('name') == 'GunMark')
        data = root['components']['UIDataLocalBindingsComponent']['data']
        path, = (row for row in data if row[:2] == ['string', 'iconPath'])
        before = 'when gunMarkSize == eGunMarkSize.Small ->'
        after = 'when gunMarkSize == eGunMarkSize.Small or index == 0 ->'
        if not path[2].startswith((before, after)) or 'GunMarks/gunMarker_' not in path[2]:
            raise ValueError('Unsupported gun mark sprite binding')
        path[2] = path[2].replace(before, after, 1)
    elif relative in RESULTS_RESOURCES:
        _sense_result_widgets(document, relative)
    elif relative == BASE_LOBBY:
        root, = [n for n in document['Prototypes'] if n.get('name') == 'BaseLobby']
        root['components']['UIDataLocalVarsComponent']['data'].append(
            ['bool', 'localSettingsSavedToast', 'false'])
        root['children'].append({
            'class': 'UIControl', 'name': 'LocalSettingsSavedToast', 'input': False,
            'size': [420., 56.],
            'components': {
                'Background': {'drawType': 'DRAW_FILL', 'color': [0., 0., 0., .85]},
                'UITextComponent': {'text': 'Local/BattleSettings/Saved',
                    'fontPath': '~res:/Fonts/WarHeliosCondCBold.ttf', 'fontSize': 22.,
                    'color': [1., 1., 1., 1.], 'align': ['HCENTER', 'VCENTER']},
                'Anchor': {'hCenterAnchorEnabled': True, 'topAnchorEnabled': True,
                           'topAnchor': 150.}},
            'bindings': [['visible', 'localSettingsSavedToast']]})
    elif relative == BATTLE_BUTTON:
        client_bot_mode.patch_battle_button(document)
    elif relative == TANKS_PANEL:
        client_bot_mode.patch_tanks_panel(document)
    elif relative == OWNED_TANK_CELL:
        client_bot_mode.patch_owned_cell(document)
    elif relative in client_recon.MARKER_OPACITY:
        if not isinstance(document, dict) or document.get('Header') != {'version': 161}:
            raise ValueError('Unsupported recon marker resource: ' + relative)
        client_recon.add_marker_opacity(document, relative)
    elif relative == CAMO_SHOP:
        for item in walk_dicts(document):
            if 'requiredTankRank' in item and isinstance(item['requiredTankRank'], str):
                item['requiredTankRank'] = '0'
    elif relative == CAMO_PRICE_FOOTER:
        for item in walk_dicts(document):
            if item.get('name') == 'ButtonPositive':
                params = item.get('components', {}).get('UIDataParamsComponent', {}).get('args')
                if isinstance(params, dict) and 'enabled' in params:
                    params['enabled'] = 'true'
    elif relative == CAMO_ITEM:
        for item in walk_dicts(document):
            bindings = item.get('components', {}).get('UIDataLocalBindingsComponent', {}).get('data')
            if isinstance(bindings, list):
                for row in bindings:
                    if isinstance(row, list) and len(row) >= 3 and row[:2] == ['bool', 'needRank']:
                        row[2] = 'false'
    elif relative == AVATARS_SCREEN:
        for item in walk_dicts(document):
            bindings = item.get('components', {}).get('UIDataLocalBindingsComponent', {}).get('data')
            if isinstance(bindings, list):
                for row in bindings:
                    if isinstance(row, list) and len(row) >= 3 and row[:2] == ['bool', 'selectedTabEmpty']:
                        row[2] = 'selectedCategory.avatars.Size() == 0'
    elif relative == PROFILE_PLAYER_INFO:
        for item in walk_dicts(document):
            if item.get('name') == 'PlayerAvatar':
                params = item.get('components', {}).get('UIDataParamsComponent')
                if isinstance(params, dict):
                    args = params.get('args')
                    if isinstance(args, dict):
                        args['interactive'] = 'false'
                        args['enabled'] = 'false'
                    actions = params.get('eventActions')
                    if isinstance(actions, list):
                        params['eventActions'] = [
                            act for act in actions
                            if not (isinstance(act, list) and len(act) >= 2 and act[1] == 'SHOW_AVATAR_INFO')
                        ]
    elif relative == ACCOUNT_OPTIONS:
        # Keep the native account/settings controls; remove only the branding
        # block. Its parent layout reclaims the unused vertical space.
        node = document["Prototypes"][0]
        if document.get("Header") != {"version": 161} or node.get("name") != "PrimaryOptionsPage":
            raise ValueError("Unsupported account options prototype")
        for name in ("Content", "ScrollArea", "scrollContainerControl"):
            matches = [child for child in node.get("children", []) if child.get("name") == name]
            if len(matches) != 1:
                raise ValueError(f"Unsupported account options child: {name}")
            node = matches[0]
        container = node
        left, = [child for child in container["children"] if child.get("name") == "Left"]
        player, = [child for child in left["children"] if child.get("name") == "PlayerData"]
        for parent, name in ((player, "CompleteAccount"), (left, "SocialNetwork"), (left, "AccountInfo")):
            matches = [child for child in parent.get("children", []) if child.get("name") == name]
            if len(matches) != 1:
                raise ValueError(f"Unsupported local account block: {name}")
            parent["children"].remove(matches[0])
        node, = [child for child in container["children"] if child.get("name") == "Right"]
        logos = [child for child in node.get("children", []) if child.get("name") == "Logo"]
        if len(logos) != 1 or {child.get("name") for child in logos[0].get("children", [])} != {"DefaultLogo", "NeteaseLogo"}:
            raise ValueError("Unsupported account branding block")
        node["children"].remove(logos[0])
    elif relative in SHOP_RESOURCES:
        _patch_shop(document, relative)
    elif relative == BASE_HEADER:
        expression = "when not isTutorialActive and showShopButton -> shopButton, null"
        matches = [item for item in walk_dicts(document)
                   if item.get("backButton") == "when showBackButton -> backButton, null" and "button" in item]
        if len(matches) != 1:
            raise ValueError("Unsupported BaseHeader shop binding")
        matches[0]["button"] = expression
    elif relative == STATS_ITEM:
        prototype = document["Prototypes"][0]
        if prototype["name"] != "StatsPanelItem":
            raise ValueError("Unsupported currency panel prototype")
        bindings = [item for item in prototype["bindings"] if item[0] == "input"]
        if len(bindings) != 1:
            raise ValueError("Unsupported currency input binding")
        bindings[0][1] = "false"
        for name in ("UIInputEventComponent", "UIVirtualActionEventComponent0",
                     "UIShortcutEventComponent", "Focus", "UILongTapComponent"):
            prototype["components"].pop(name, None)
        plus = [item for item in walk_dicts(document) if "isPlusTopPaneVisible" in item]
        if len(plus) != 2:
            raise ValueError("Unsupported currency plus bindings")
        for item in plus:
            item["isPlusTopPaneVisible"] = "false"
    elif relative in (HANGAR, INVENTORY):
        matches = [item for item in walk_dicts(document)
                   if item.get("crewFragmentVisible") == "lobby.crewFragmentVisible"]
        if len(matches) != 1:
            raise ValueError("Unsupported inventory crew visibility binding")
        matches[0]["crewFragmentVisible"] = "false"
        if relative == HANGAR:
            client_bot_mode.patch_hangar(document)
    elif relative == INVENTORY_PANEL:
        # Remove the actual switch-bar element, not just its icon. The shared
        # panel is used both in the hangar and inside equipment screens.
        parents = [item for item in walk_dicts(document)
                   if any(child.get("name") == "Crew" for child in item.get("children", []))]
        if len(parents) != 1:
            raise ValueError("Unsupported inventory crew tab")
        parent = parents[0]
        crew, = [child for child in parent["children"] if child.get("name") == "Crew"]
        if crew.get("prototype") != "Item/Item":
            raise ValueError("Unsupported crew tab prototype")
        parent["children"].remove(crew)
        # Prepared clients load their cosmetics from the pinned resources.
        # The live game's DLC status can remain false on a local server.
        root, = document['Prototypes']
        local_data = root['components']['UIDataLocalBindingsComponent']['data']
        camo_gate, = (row for row in local_data if row[1] == 'camoHasLock')
        camo_gate[2] = 'panel.camo.isUniqueInvisExist or isNull(tank)'
    elif relative == COMMUNITY_LIST:
        container, = (node for node in walk_dicts(document)
                      if node.get('name') == 'scrollContainerControl')
        children = container['children']
        slot, = (node for node in children if node.get('name') == 'Viber')
        footer, = (node for node in children if node.get('name') == 'WargamingNet')
        item = slot['components']['UIChildComponent0']
        if item['eventActions'] != [['COMMUNITY_SELECT', 'COMMUNITY_SELECT', '"VIBER"']]:
            raise ValueError('Unsupported community link dispatcher')
        item['args'].update(text='"GITHUB SOLBREAKER"', frame='0',
                            sprite=f'"~res:/{COMMUNITY_ICON}"')
        slot['position'] = [0., 708.]
        children.remove(slot)
        children.insert(children.index(footer) + 1, slot)
    elif relative == SIDEBAR:
        for name in ("Clans", "Tournaments"):
            matches = [item for item in walk_dicts(document) if item.get("name") == name]
            if len(matches) != 1:
                raise ValueError(f"Unsupported sidebar item: {name}")
            component = matches[0]["components"]["UIChildComponent0"]
            if component["args"]["switchId"] != f"int(eMenuType.{name})":
                raise ValueError(f"Unsupported sidebar switch: {name}")
            # Empty wrappers have zero height; no live button or focus target.
            component["condition"] = "false"
        rooms = [item for item in walk_dicts(document)
                 if item.get("name") == "TrainingRooms"]
        if len(rooms) != 1:
            raise ValueError("Unsupported training rooms sidebar item")
        component = rooms[0]["components"]["UIChildComponent0"]
        if component["args"]["switchId"] != "int(eMenuType.TrainingRooms)":
            raise ValueError("Unsupported training rooms sidebar switch")
        # Local training rooms are available without tutorial progression.
        component["condition"] = "true"
    elif relative == GAME_TYPE_CARD:
        root, = document['Prototypes']
        if root.get('name') != 'GameType':
            raise ValueError('Unsupported game type card')
        bindings = root.setdefault('bindings', [])
        visible_binding = ['visible',
            'mode.gameMode == eGameMode.Regular or mode.gameMode == eGameMode.Rating or ('
            + client_bot_mode.CARD_PROVING_GROUND + ') or (' + client_bot_mode.CARD_SENSE + ') or ('
            + client_bot_mode.CARD_FOOTBALL + ')']
        for index, row in enumerate(bindings):
            if row and row[0] == 'visible':
                bindings[index] = visible_binding
                break
        else:
            bindings.append(visible_binding)
        client_bot_mode.patch_card(document)
    elif relative == GAME_TYPES:
        panes = [item for item in walk_dicts(document) if item.get('name') == 'Pane'
                 and 'UIRepeatComponent' in item.get('components', {})]
        if len(panes) != 1:
            raise ValueError('Unsupported game type picker')
        panes[0]['components']['LinearLayout']['skipInvisible'] = True
        panes[0]['components']['UIRepeatComponent']['args']['hasBadge'] = 'false'
        checkbox, = [x for x in walk_dicts(document) if x.get('name') == 'CheckboxesContainer']
        checkbox['bindings'] = [['visible', 'false']]
        descriptions, = [x for x in walk_dicts(document) if x.get('name') == 'DescriptionContainer']
        descriptions['bindings'] = [['visible', 'true']]
        if navigation_enabled:
            descriptions['components']['Anchor']['bottomAnchor'] = 110.
            document['ImportedPackages'].append('~res:/UI/Screens/Common/StyledButton.yaml')
            info, = [x for x in walk_dicts(document) if x.get('name') == 'ButtonInfo']
            info.clear()
            info.update({
                'prototype': 'StyledButton/StyledButton', 'name': 'ButtonInfo',
                'classes': 'button button-color-gray',
                'bindings': [['visible', f'({client_bot_mode.SELECTED_BOT_MODE}) or '
                                         f'({client_bot_mode.SELECTED_POLYGON_MODE})']],
                'components': {
                    'Anchor': {'hCenterAnchorEnabled': True, 'vCenterAnchorEnabled': True,
                               'vCenterAnchor': 264.},
                    'SizePolicy': {'horizontalPolicy': 'FixedSize', 'horizontalValue': 360.,
                                   'verticalPolicy': 'FixedSize', 'verticalValue': 56.},
                    'UIInputEventComponent': {'onTouchUpInside': 'INFO_PRESSED'}},
                'children': [{'path': 'Caption', 'bindings': [['UITextComponent.text',
                    f'when {client_bot_mode.SELECTED_POLYGON_MODE} -> '
                    'localize("Local/BattleSettings/PolygonSettings"), localize("Local/BattleSettings/Settings")']]}]})
        else:
            info, = [x for x in walk_dicts(document) if x.get('name') == 'ButtonInfo']
            info['visible'] = False
    elif relative == AVATAR_RATING:
        root, = document['Prototypes']
        values = root['components']['UIDataLocalBindingsComponent']['data']
        matches = [row for row in values if row[:2] == ['bool', 'isRatingVisible']]
        if len(matches) != 1:
            raise ValueError('Unsupported avatar rating binding')
        # Mode 7 is a local bot battle, not competitive ranking/calibration.
        matches[0][2] = 'false'
    elif relative == CALIBRATION_POPUP:
        root, = document['Controls']
        slave, = [x for x in root['children'] if x.get('name') == 'Slave']
        slave['visible'] = False
        slave['bindings'] = [['visible', 'false']]
    elif relative in (LOGIN_ENTRY, SERVER_SELECTION, SERVER_MAP_ELEMENT):
        expressions = {
            'preLoginData.lastLogin.region': 'localize(preLoginData.lastLogin.region)',
            'preLoginData.serverNameTransitionData.nameFirst': 'localize(preLoginData.serverNameTransitionData.nameFirst)',
            'preLoginData.serverNameTransitionData.nameSecond': 'localize(preLoginData.serverNameTransitionData.nameSecond)',
            'capitalize(descr.name)': 'capitalize(localize(descr.name))',
        }
        changed = 0
        for node in walk_dicts(document):
            for binding in node.get('bindings', []):
                if binding[0] == 'UITextComponent.text' and binding[1] in expressions:
                    binding[1] = expressions[binding[1]]
                    changed += 1
                elif relative == LOGIN_ENTRY and binding == ['visible', 'not preLoginData.socialNetworks.Empty()']:
                    binding[1] = 'false'
                elif relative == LOGIN_ENTRY and binding == ['visible', 'preLoginData.socialNetworks.Empty()']:
                    binding[1] = 'true'
        expected = 2 if relative == SERVER_SELECTION else 1
        if changed != expected:
            raise ValueError('Unsupported server display name bindings')
    elif relative == NOTIFICATION_7X7:
        root, = document['Prototypes']
        if root.get('name') != '7x7Enabled' or 'CLOSE_NOTIFICATION' not in root['components']['UIDataParamsComponent']['events']:
            raise ValueError('Unsupported 7x7 notification')
        root['components']['UIAnimationComponent'] = {
            'animations': '_INIT,~res:/'+SKIP_7X7.removesuffix('.dvpl')}
        root['components']['UIOpacityComponent'] = {'opacity': 0.0}
    elif relative == client_battle_settings.FORM and navigation_enabled:
        client_battle_settings.patch_form(document)
    elif relative == client_battle_settings.ROOM and navigation_enabled:
        client_battle_settings.patch_room(document)
    elif relative == client_battle_settings.BATTLE_MENU:
        client_battle_settings.patch_boss_menu(document)
    elif relative in SETTINGS_CASE_RESOURCES:
        _settings_label_bindings(document)
    return dvpl.encode(yaml.safe_dump(document, sort_keys=False, allow_unicode=True).encode())


def local_directory(path, pinned_game):
    """Split one directory symlink into a writable directory of pinned links."""
    if not path.is_symlink():
        if not path.is_dir():
            raise ValueError(f"Missing lab resource directory: {path}")
        return
    source = path.resolve(strict=True)
    if not source.is_relative_to(pinned_game):
        raise ValueError(f"Resource directory is outside the pinned game: {path}")
    old_link = path.readlink()
    temporary = Path(tempfile.mkdtemp(prefix=".local-ui-", dir=path.parent))
    for item in source.iterdir():
        (temporary / item.name).symlink_to(item, target_is_directory=item.is_dir())
    path.unlink()
    try:
        os.rename(temporary, path)
    except OSError:
        path.symlink_to(old_link)
        raise


def sense_card_patches():
    assets = Path(__file__).with_name('assets')
    patches = {}
    for cover_ref in (client_bot_mode.SENSE_COVER, client_bot_mode.FOOTBALL_COVER):
        cover = cover_ref.removeprefix('~res:/')
        for suffix in ('', '@2x'):
            patches[f'{cover}{suffix}.packed.webp.dvpl'] = dvpl.encode(
                (assets / f'{Path(cover).name}{suffix}.packed.webp').read_bytes()
            )
    return patches


def community_icon_patches():
    assets = Path(__file__).with_name('assets')
    return {
        f'{COMMUNITY_ICON}{suffix}.packed.webp.dvpl':
        dvpl.encode((assets / f'solbreaker-github{suffix}.packed.webp').read_bytes())
        for suffix in ('', '@2x')
    }


def install_chat_filter(lab, manifest, *, use_external_source=True):
    """Disable word filtering in the prepared client while retaining domain rules."""
    if manifest.get('chat_filter_version') == 2:
        return manifest
    from .connection import atomic_write

    game = (Path(manifest.get('source_game', manifest['game'])).resolve(strict=True)
            if use_external_source else (lab/'client').resolve(strict=True))
    source = game/'Data/MessageFilters'
    patches = {}
    for original in sorted(source.glob('*_messenger_oldictionary.yaml.dvpl')):
        dictionary = yaml.safe_load(dvpl.read(original))
        if not isinstance(dictionary, dict) or not isinstance(dictionary.get('BadWords'), list):
            raise ValueError(f'Unexpected message dictionary: {original.name}')
        dictionary['BadWords'] = []
        if isinstance(dictionary.get('Spacious'), list):
            dictionary['Spacious'] = []
        patches[Path(original.name)] = dvpl.encode(yaml.safe_dump(
            dictionary, sort_keys=False, allow_unicode=True).encode())
    for original in sorted((source/'V2').glob('*.badwords.yaml.dvpl')):
        dictionary = yaml.safe_load(dvpl.read(original))
        if not isinstance(dictionary, dict) or not isinstance(dictionary.get('badwords'), list):
            raise ValueError(f'Unexpected message dictionary: {original.name}')
        dictionary['badwords'] = []
        patches[original.relative_to(source)] = dvpl.encode(yaml.safe_dump(
            dictionary, sort_keys=False, allow_unicode=True).encode())
    if not patches:
        return manifest
    data = lab/'client/Data'
    local_directory(data, game)
    target = data/'MessageFilters'
    local_directory(target, game)
    overrides = dict(manifest.get('ui_overrides', {}))
    for name, content in patches.items():
        if name.parent != Path('.'):
            local_directory(target/name.parent, game)
        atomic_write(target/name, content, replace_symlink=True)
        overrides[f'MessageFilters/{name.as_posix()}'] = hashlib.sha256(content).hexdigest()
    updated = dict(manifest, ui_overrides=overrides, chat_filter_version=2)
    atomic_write(lab/'manifest.json', (json.dumps(updated, indent=2)+'\n').encode())
    return updated


def install_ui_guards(lab):
    lab = lab.resolve(strict=True)
    manifest_path = lab / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    game = Path(manifest["game"]).resolve(strict=True)
    # Prepare every resource before changing the existing overlay.
    patches = {name: patched_resource(game / "Data" / name, name)
               for name in (*UI_RESOURCES, *CONSUMABLE_STRINGS)}
    patches.update(community_icon_patches())
    patches.update(sense_card_patches())
    from .server_identity import server_name
    name = server_name(manifest)
    source_game = Path(manifest.get('source_game', game)).resolve(strict=True)
    patches.update(_fallback_locale_patches(source_game, name))
    for relative in CONSUMABLE_STRINGS:
        document = yaml.load(dvpl.decode(patches[relative]), Loader=_StringsLoader)
        document.update({'Local PoC': name, 'Solbreaker': name})
        _fill_missing_camo_strings(source_game, document, relative)
        patches[relative] = dvpl.encode(yaml.safe_dump(
            document, sort_keys=False, allow_unicode=True, width=1 << 30).encode())
    patches[SKIP_7X7] = dvpl.encode(b'animation CONFIRM_7X7\n{\n    Event("CLOSE_NOTIFICATION");\n}\n')
    source = Path(manifest.get('source_game', game)).resolve(strict=True) / 'Data'
    patches.update(client_garage.patches(lab / 'client/Data', fallback=source))
    provision_source = source / client_provisions.RESOURCE
    if provision_source.is_file():
        patches[client_provisions.RESOURCE] = client_provisions.patched_resource(provision_source)
    for relative in SENSE_EFFECT_CATALOGS:
        original = source / relative
        if original.is_file():
            patches[relative] = patched_resource(original, relative)
    patches.update(client_branding.patches())
    patches.update(client_battle_settings.extra_resources())
    training_screen = source / client_battle_settings.TRAINING_SCREEN
    if training_screen.is_file():
        patches[client_battle_settings.SOLO_SCREEN] = client_battle_settings.standalone_screen(training_screen)
    # Custom-vehicle game views can expose client/Data/3d as their source.
    # Branding must always rebuild from the immutable pinned installation,
    # otherwise the second launch consumes its own already-patched scenes.
    branding_source = Path(manifest.get("source_game", game)).resolve(strict=True)
    if manifest.get('hangar', 'default') == 'default':
        patches.update(client_branding.scene_patches(branding_source))
    patches.update(client_branding.descriptor_patches(branding_source))
    # The map picker is driven by the profile's maps.yaml. Preserve its local
    # display name when rebuilding the pinned localization overlays at launch.
    for relative in (path for path in patches if path.startswith('Strings/')):
        target = lab / "client/Data" / relative
        if not target.is_file():
            continue
        current = yaml.load(dvpl.read(target), Loader=_StringsLoader)
        local_map_strings = {key: value for key, value in current.items()
                             if isinstance(key, str)
                             and key.startswith(LOCAL_MAP_STRING_PREFIXES)
                             and isinstance(value, str)}
        if not local_map_strings:
            continue
        document = yaml.load(dvpl.decode(patches[relative]), Loader=_StringsLoader)
        document.update(local_map_strings)
        patches[relative] = dvpl.encode(yaml.safe_dump(
            document, sort_keys=False, allow_unicode=True, width=1 << 30).encode())
    changed = False
    overrides = dict(manifest.get("ui_overrides", {}))
    # Materialize the root before walking children: a real child directory
    # reached through client/Data -> source/Data is not itself a symlink.
    # Without this split, replacing a child would write into the input tree.
    local_directory(lab / 'client/Data', game)
    for relative, content in patches.items():
        parent = lab / "client/Data"
        for component in Path(relative).parts[:-1]:
            parent /= component
            local_directory(parent, Path(manifest.get('source_game', game)))
        target = parent / Path(relative).name
        if target.is_symlink() or not target.is_file() or target.read_bytes() != content:
            temporary = target.with_name(target.name + ".local-new")
            temporary.write_bytes(content)
            os.replace(temporary, target)
            changed = True
        overrides[relative] = hashlib.sha256(content).hexdigest()
    xml_targets = [rel for rel in patches if rel.endswith('.xml.dvpl')]
    if xml_targets:
        from . import packs
        for rel in packs.reapply_pack_xml_patches(lab, xml_targets):
            rel_short = rel.removeprefix('Data/')
            overrides[rel_short] = hashlib.sha256((lab / 'client/Data' / rel_short).read_bytes()).hexdigest()
            changed = True
    if (changed or manifest.get("ui_overrides") != overrides
            or manifest.get('sandbox_bindings_version') != SANDBOX_BINDINGS_VERSION
            or manifest.get("hidden_ui_sections") != list(HIDDEN_SECTIONS)):
        manifest["ui_overrides"] = overrides
        manifest['sandbox_bindings_version'] = SANDBOX_BINDINGS_VERSION
        manifest["shop_ui_disabled"] = False
        manifest["hidden_ui_sections"] = list(HIDDEN_SECTIONS)
        temporary = manifest_path.with_suffix(".new")
        temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding='utf-8')
        os.replace(temporary, manifest_path)
    return {"shop_ui_disabled": False, "hidden_sections": list(HIDDEN_SECTIONS),
            "changed": changed, "files": list(patches)}


def install_sandbox_bindings(lab, manifest, *, use_external_source=True):
    """Update sandbox controls, local labels and inventory in a prepared client."""
    if manifest.get('sandbox_bindings_version') == SANDBOX_BINDINGS_VERSION:
        return manifest
    from .connection import atomic_write

    data = lab/'client/Data'
    if not all((data/relative).is_file() for relative in (KEYBOARD_OPTIONS, *SANDBOX_BINDING_STRINGS)):
        return manifest
    source = (Path(manifest.get('source_game', manifest['game'])).resolve(strict=True)
              if use_external_source else (lab/'client').resolve(strict=True))
    overrides = dict(manifest.get('ui_overrides', {}))
    patches = {
        KEYBOARD_OPTIONS: patched_resource(data/KEYBOARD_OPTIONS, KEYBOARD_OPTIONS),
        GAME_TYPE_CARD: patched_resource((source/'Data'/GAME_TYPE_CARD if use_external_source else data/GAME_TYPE_CARD),
                                         GAME_TYPE_CARD),
    }
    for relative in (BASE_HEADER, *SHOP_RESOURCES):
        original = source/'Data'/relative
        if (data/relative).is_file():
            patches[relative] = patched_resource(
                original if use_external_source and original.is_file() else data/relative, relative)
    patches.update(sense_card_patches())
    patches.update(client_garage.patches(data, fallback=source / 'Data'))
    if (source/'Data'/GUN_MARK).is_file():
        patches[GUN_MARK] = patched_resource(source/'Data'/GUN_MARK, GUN_MARK)
    if use_external_source:
        patches[INVENTORY_PANEL] = patched_resource(source/'Data'/INVENTORY_PANEL, INVENTORY_PANEL)
        for relative in (GAME_TYPES, HANGAR, HANGAR_ACTIONS, BATTLE_BUTTON, TANKS_PANEL, OWNED_TANK_CELL,
                         *SETTINGS_CASE_RESOURCES, *CAMO_UI_RESOURCES, *PROFILE_UI_RESOURCES,
                         *BATTLE_LOADING_RESOURCES, *RESULTS_RESOURCES,
                         *SENSE_EFFECT_CATALOGS, COMMUNITY_LIST):
            original = source/'Data'/relative
            if original.is_file():
                patches[relative] = patched_resource(original, relative)
        if COMMUNITY_LIST in patches:
            patches.update(community_icon_patches())
        from .server_identity import server_name
        patches.update(_fallback_locale_patches(source, server_name(manifest)))
    else:
        patches.update(community_icon_patches())
        for relative in GRAVITY_CATALOGS:
            if (data/relative).is_file():
                patches[relative] = patched_resource(data/relative, relative)
    for relative in SANDBOX_BINDING_STRINGS:
        strings = yaml.load(dvpl.read(data/relative), Loader=_StringsLoader)
        strings.update(CONSUMABLE_STRINGS[relative])
        strings.update(_local_labels(relative))
        _fill_vehicle_names(strings, relative)
        fill_item_strings(strings, 'ru' if relative == STRINGS_RU else 'en')
        _fill_missing_camo_strings(source, strings, relative)
        _settings_parameter_case(strings)
        _weather_map_strings(strings, relative)
        patches[relative] = dvpl.encode(yaml.safe_dump(strings, sort_keys=False, allow_unicode=True,
                                                       width=1 << 30).encode())
    for relative, content in patches.items():
        parent = data
        for component in Path(relative).parts[:-1]:
            parent /= component
            local_directory(parent, source)
            if parent.resolve(strict=True) != parent:
                raise ValueError(f'Expected a private client UI directory: {parent}')
        target = data/relative
        if target.is_symlink() or not target.is_file() or target.read_bytes() != content:
            atomic_write(target, content, replace_symlink=True)
        overrides[relative] = hashlib.sha256(content).hexdigest()
    xml_targets = [rel for rel in patches if rel.endswith('.xml.dvpl')]
    if xml_targets:
        from . import packs
        for rel in packs.reapply_pack_xml_patches(lab, xml_targets):
            rel_short = rel.removeprefix('Data/')
            overrides[rel_short] = hashlib.sha256((data / rel_short).read_bytes()).hexdigest()
    updated = dict(manifest, ui_overrides=overrides, sandbox_bindings_version=SANDBOX_BINDINGS_VERSION,
                   shop_ui_disabled=False)
    atomic_write(lab/'manifest.json', (json.dumps(updated, indent=2)+'\n').encode())
    return updated


def install_training_maps(lab, manifest):
    from .connection import atomic_write
    from .map_catalog import MAP_CATALOG_RESOURCE, expose_training_maps

    data = lab/'client/Data'
    target = data/MAP_CATALOG_RESOURCE
    if not target.is_file():
        return
    document = yaml.safe_load(dvpl.read(target))
    if not expose_training_maps(document):
        return
    local_directory(data, Path(manifest.get('source_game', manifest['game'])))
    atomic_write(target, dvpl.encode(yaml.safe_dump(
        document, sort_keys=False, allow_unicode=True).encode()), replace_symlink=True)


def install_server_name(lab):
    """Update prepared locale overlays before launch, retaining their other labels."""
    from .connection import ensure_lab, atomic_write
    from .server_identity import server_name
    lab, manifest = ensure_lab(lab)
    name = server_name(manifest)
    if manifest.get('display_server_name') == name:
        return
    patches = {}
    for relative in sorted(set(CONSUMABLE_STRINGS) | {
            path for path in manifest.get('ui_overrides', {})
            if Path(path).parent == Path('Strings') and path.endswith('.yaml.dvpl')}):
        target = lab/'client/Data'/relative
        document = yaml.load(dvpl.read(target), Loader=_StringsLoader)
        if document.get('Local PoC') == name and document.get('Solbreaker') == name:
            continue
        document.update({'Local PoC': name, 'Solbreaker': name})
        patches[relative] = dvpl.encode(yaml.safe_dump(
            document, sort_keys=False, allow_unicode=True, width=1 << 30).encode())
    for relative, content in patches.items():
        parent = lab/'client/Data'
        local_directory(parent, Path(manifest['game']))
        for component in Path(relative).parts[:-1]:
            parent /= component
            local_directory(parent, Path(manifest.get('source_game', manifest['game'])))
        target = lab/'client/Data'/relative
        temporary = target.with_name(target.name+'.local-new')
        temporary.write_bytes(content)
        os.replace(temporary, target)
        manifest.setdefault('ui_overrides', {})[relative] = hashlib.sha256(content).hexdigest()
    manifest['display_server_name'] = name
    atomic_write(lab/'manifest.json', (json.dumps(manifest, indent=2)+'\n').encode())
