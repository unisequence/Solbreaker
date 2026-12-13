"""Single source of truth for Solbreaker sandbox keybinding presets and tooltips."""
from __future__ import annotations

KEY_PRESETS = ('numpad', 'laptop')

# (slot_index, action_id, numpad_label, laptop_label, numpad_dava_key, laptop_dava_key)
BINDING_DEFAULTS = (
    (1, 'flight', 'Num 2', 'F2', 0x4B, 0x3C),
    (2, 'missile_view', 'Num 3', 'F3', 0x4C, 0x3D),
    (3, 'spawn_target', 'Num 4', 'F4', 0x4D, 0x3E),
    (4, 'jump', 'Num 5', 'F5', 0x4E, 0x3F),
    (6, 'next_target', 'Num 6', 'F6', 0x4F, 0x40),
    (10, 'restore_hp', 'Num 0', 'F9', 0x49, 0x43),
    (11, 'god_mode', 'Num .', 'F10', 0x53, 0x44),
    (13, 'ability_2', '8', '8', 34, 34),
    (14, 'ability_3', '9', '9', 35, 35),
)


def sandbox_tooltip(preset: str = 'numpad', *, lang: str = 'ru') -> str:
    if preset == 'laptop':
        if lang == 'en':
            return ('F2 — flight, F3 — ATGM camera, F9 — restore HP, F10 — god mode. '
                    'In flight use WASD, Space to ascend and Ctrl to descend. '
                    'F4 places a target in solo battle or in a room you own.')
        return ('F2 — полёт, F3 — камера ПТУР, F9 — восстановить HP, F10 — бессмертие. '
                'В полёте используй WASD, пробел для подъёма и Ctrl для снижения. '
                'F4 ставит мишень в одиночном бою или в своей комнате.')
    if lang == 'en':
        return ('Num 2 — flight, Num 3 — ATGM camera, Num 0 — restore HP, Num . — god mode. '
                'In flight use WASD, Space to ascend and Ctrl to descend. '
                'Num 4 places a target in solo battle or in a room you own.')
    return ('Num 2 — полёт, Num 3 — камера ПТУР, Num 0 — восстановить HP, Num . — бессмертие. '
            'В полёте используй WASD, пробел для подъёма и Ctrl для снижения. '
            'Num 4 ставит мишень в одиночном бою или в своей комнате.')
