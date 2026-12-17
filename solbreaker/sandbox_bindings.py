"""Single source of truth for Solbreaker sandbox keybinding presets and tooltips."""
from __future__ import annotations

KEY_PRESETS = ('numpad', 'laptop')

# (slot_index, action_id, numpad_label, laptop_label, numpad_dava_key, laptop_dava_key)
BINDING_DEFAULTS = (
    (1, 'flight', 'Num 2', 'F2', 0x4B, 0x3C),
    (2, 'missile_view', 'Num 3', 'F3', 0x4C, 0x3D),
    (3, 'spawn_target', 'Num 4', 'F4', 0x4D, 0x3E),
    (6, 'teleport', 'Num 6', 'F6', 0x4F, 0x40),
    (10, 'restore_hp', 'Num 0', 'F9', 0x49, 0x43),
    (11, 'god_mode', 'Num .', 'F10', 0x53, 0x44),
    (13, 'ability_2', '8', '8', 34, 34),
    (14, 'ability_3', '9', '9', 35, 35),
)

# (action_id, numpad_key, laptop_key, title_ru, desc_ru, title_en, desc_en)
SANDBOX_GUIDE_ROWS = (
    ('flight', 'Num 2', 'F2',
     'Полёт', 'Включить/выключить полёт (WASD, Пробел — вверх, Ctrl — вниз).',
     'Flight', 'Toggle flight (WASD, Space to ascend, Ctrl to descend).'),
    ('missile_view', 'Num 3', 'F3',
     'Камера ПТУР', 'Переключить вид от ракеты при стрельбе ПТУР.',
     'ATGM camera', 'Toggle missile follow camera for ATGM shells.'),
    ('spawn_target', 'Num 4', 'F4',
     'Поставить мишень', 'Поставить выбранный танк-мишень в точку прицела.',
     'Place target', 'Spawn the selected target tank at the aim point.'),
    ('teleport', 'Num 6', 'F6',
     'Телепорт', 'Переместить свой танк в точку прицеливания.',
     'Teleport', 'Teleport your tank to the aim point.'),
    ('target_menu', 'F7', 'F7',
     'Меню мишеней', 'Выбрать танк-мишень, модули, огонь и очистку мишеней.',
     'Target menu', 'Pick target tank, modules, return fire and clear targets.'),
    ('time_stop', 'F8', 'F8',
     'Остановка времени', 'Заморозить/возобновить ход боя в песочнице.',
     'Time stop', 'Freeze or resume battle time in sandbox mode.'),
    ('restore_hp', 'Num 0', 'F9',
     'Восстановить HP', 'Восстановить полную прочность танка.',
     'Restore HP', 'Restore your tank’s full HP.'),
    ('god_mode', 'Num .', 'F10',
     'Бессмертие', 'Включить или выключить режим бога.',
     'God mode', 'Toggle invulnerability.'),
    ('double_salvo', 'X', 'X',
     'Двойной залп', 'Удерживай X примерно 2,7 секунды, чтобы выстрелить из обоих стволов.',
     'Double salvo', 'Hold X for ~2.7 seconds to fire both barrels on double-barreled tanks.'),
    ('abilities', '7 / 8 / 9', '7 / 8 / 9',
     'Способности', 'Активация способностей (в «Гравитации» прыжок — 7).',
     'Abilities', 'Activate mode abilities (Gravity Force jump is 7).'),
    ('football', 'ЛКМ / 7', 'ЛКМ / 7',
     'Танковый футбол', 'Рывок и удар по мячу — выстрел (ЛКМ), прыжок — 7.',
     'Tank Football', 'Dash and kick the ball — Fire (LMB), jump — 7.'),
)


def sandbox_guide_rows(preset: str = 'numpad', *, lang: str = 'ru') -> list[tuple[str, str, str]]:
    """Return ``[(key_label, title, description), ...]`` for the chosen keyboard preset."""
    is_laptop = preset == 'laptop'
    is_en = lang == 'en'
    rows = []
    for action_id, num_key, lap_key, title_ru, desc_ru, title_en, desc_en in SANDBOX_GUIDE_ROWS:
        key_label = lap_key if is_laptop else num_key
        if action_id == 'football' and is_en:
            key_label = 'LMB / 7'
        rows.append((
            key_label,
            title_en if is_en else title_ru,
            desc_en if is_en else desc_ru,
        ))
    return rows


def sandbox_tooltip(preset: str = 'numpad', *, lang: str = 'ru') -> str:
    if preset == 'laptop':
        if lang == 'en':
            return ('F2 — flight, F3 — ATGM camera, F4 — place target, F6 — teleport, '
                    'F7 — target menu, F8 — time stop, F9 — restore HP, F10 — god mode. '
                    'In flight use WASD, Space to ascend and Ctrl to descend.')
        return ('F2 — полёт, F3 — камера ПТУР, F4 — мишень, F6 — телепорт, '
                'F7 — меню мишеней, F8 — стоп-время, F9 — восстановить HP, F10 — бессмертие. '
                'В полёте: WASD, Пробел — вверх, Ctrl — вниз.')
    if lang == 'en':
        return ('Num 2 — flight, Num 3 — ATGM camera, Num 4 — place target, Num 6 — teleport, '
                'F7 — target menu, F8 — time stop, Num 0 — restore HP, Num . — god mode. '
                'In flight use WASD, Space to ascend and Ctrl to descend.')
    return ('Num 2 — полёт, Num 3 — камера ПТУР, Num 4 — мишень, Num 6 — телепорт, '
            'F7 — меню мишеней, F8 — стоп-время, Num 0 — восстановить HP, Num . — бессмертие. '
            'В полёте: WASD, Пробел — вверх, Ctrl — вниз.')
