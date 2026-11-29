"""Version-pinned sandbox controls and rendering on the prepared PE32 client."""
import base64
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib

from . import client_patch, client_recon

INPUT_SHA256 = '2dc4ab995f04313d93b998b366067538b035d45a696b4ced046de356ca7b5a3d'
PREVIOUS_MINIMAP_SHA256 = '583e6cc45da9df9972443a1043058ceb7a6d83f9d7d5104e82bea6cb183a1e38'
PREVIOUS_SANDBOX_SHA256 = '88f2855c5f1d6a57c4d6d8f056f1cb5e2ad034cc3290690a2a1147431204f713'
PREVIOUS_ROOM_DIFFICULTY_SHA256 = '13c85fd8d0dc97086c7c608365e22d71e9e381eee6e5e11e8f43fa56da842884'
PREVIOUS_CONTROLS_SHA256 = 'fdd5cfa3435b194df7dd3c5c93a9c8038ddbaa23e86fbbb090725f9d2c93a1d3'
PREVIOUS_SETTINGS_BACK_SHA256 = '2bceb98941ea41603e8daf8becb8ff0d6b4e37faaa3a911a2b4400c9a14fb4e0'
PREVIOUS_DIRECT_HANGAR_SHA256 = '898900f7de0473121ac6b84dd66924b5d0bc15e106be75a70fa174c3044f5199'
PREVIOUS_BATTLE_VOICE_SHA256 = 'd8964f5205bccfc42c10c488a8af9c5118be22ef4a26be6211e9135cebd2d3c6'
PREVIOUS_LINEUP_SHA256 = '93c9d574f4f8fd19d7c2deea5da8a00fa5ce1c98a1289644374172f214fd1811'
PREVIOUS_SUPPLY_SHA256 = 'f2115ab57d9fbcd828734831469a206e2e7b7cb4e83382a7da4a02b3f3c8569e'
PREVIOUS_SUPPLY_HUD_SHA256 = 'b31b6c6bee0c07970aa99362bb39622122ca03c4bd188f43654298639f1fcc4a'
PREVIOUS_SUPPLY_AURA_SHA256 = 'fa5ab2483a579a6bd0536f40c8bbdb45a3d89db5e064aece23f5aca439b0eb8d'
PREVIOUS_SUPPLY_COMBAT_HUD_SHA256 = '5fdedf6bc8f2123264163fdd1f46c3bd5d1bb66412f5c797dc552edccdd7a05d'
PREVIOUS_SUPPLY_TEAM_MARKER_SHA256 = '555e4ca71f2b052a088b1d89c7cd02535afb0412227a127645aa431ec5114061'
PREVIOUS_SUPPLY_ALIGNMENT_SHA256 = 'd1630dacc97c3db1651290718cbf360c87c3d2fc55ad1b03f26b42fd34a1a703'
OUTPUT_SHA256 = '04b231d0c5bda853b4a8889b51f41b0b26bbad3c1eb33f1c3baaab76afc3a874'
VA = 0x4B1EA00
RAW = 0x466E600
SECTION_USED = 0x2A00
# The sandbox occupies the final PE section, whose size is updated on patch.
SECTION_LIMIT = 0x10000
MAPS_OFFSET = 0x3000
BOSS_EXIT_OFFSET = 0x3900
CALLS = (
    (0x1C08309, 0xCE3490, 'sandbox_controls_page'),
    (0x1BC21D6, 0x15EAF10, 'sandbox_battle_fov'),
    (0x82C50B, 0x7890D0, 'sandbox_marker_visible'),
    (0xB7E690, 0xB84750, 'sandbox_zoom_changed'),
    (0xB00531, 0x7B70B0, 'sandbox_particle_update_queue'),
    (0x1323FBB, 0x132AD50, 'sandbox_tracer_update'),
    (0x1BC4C5A, 0x1314F10, 'sandbox_tracer_position'),
    (0xD540DD, 0xA95EB0, 'sandbox_scene_shader_clock'),
    (0x121FA7D, 0x11DE9F0, 'sandbox_load_keyboard'),
    (0x1C279C6, 0x120EBE0, 'sandbox_save_keyboard'),
    (0x1DCB58F, 0x1C61300, 'boss_stock_panel'),
    (0x17449D6, 0xCDDF80, 'boss_screen_root'),
    (0x1DF6D08, 0x194C490, 'sandbox_boss_menu_open'),
    (0x177257A, 0x1751400, 'sandbox_keep_replay_markers'),
    (0x1BE0647, 0xCE3490, 'sandbox_graphics_page'),
    (0xEEA26C, 0xA84AF0, 'sandbox_blur_material'),
    (0xEEA337, 0xA6A150, 'sandbox_scene_graded_blit'),
    (0xEEA356, 0xA6BC30, 'sandbox_scene_blit'),
    (0x1DBD5AC, 0x1DD0190, 'sandbox_refresh_score'),
    (0x1DBD5CA, 0x1DD0190, 'sandbox_refresh_score'),
    (0x1DBD5F0, 0x1DD0190, 'sandbox_refresh_score'),
    (0x1DC0417, 0x1DD0190, 'sandbox_refresh_score'),
    (0x1DCB148, 0x1DD0190, 'sandbox_refresh_score'),
    (0x1DCB169, 0x1DD0190, 'sandbox_refresh_score'),
    (0x4B1C441, 0x4B1CC42, 'sandbox_message'),
    (0x4B1C55B, 0x4B1CE1D, 'sandbox_reset'),
    (0x4B1C79C, 0x4B1D6CD, 'sandbox_frame'),
    (0x1E2303E, 0x1E111C0, 'sandbox_compute_marker'),
    (0x7BC3A3, 0xD54070, 'sandbox_draw'),
    (0xAB4D6A, 0xABA090, 'sandbox_mouse_hook'),
    (0x1C08FB0, 0x1C0C700, 'sandbox_binding_menu'),
    (0x1C33B6B, 0x1216C00, 'sandbox_binding_caption'),
    (0x1C1A825, 0x1216BE0, 'sandbox_binding_name'),
    (0x1C1A89E, 0x1216BE0, 'sandbox_binding_name'),
    (0x1C1A851, 0x123C830, 'sandbox_set_binding'),
    (0x1C1A939, 0x123C830, 'sandbox_set_binding'),
    (0x1C27475, 0x1232AB0, 'sandbox_reset_bindings'),
    (0x1232A15, 0x123DD70, 'sandbox_controls_version'),
    (0x14B8C28, 0x1232A20, 'sandbox_migrate_controls'),
    (0x14B8C46, 0x123DD70, 'sandbox_controls_version'),
    (0x1DB5AF7, 0x1DA4350, 'sandbox_minimap_extent'),
)
SLOTS = (
    (0x3742660 + 0x24, 0xAF52B0, 'sandbox_scene_particles'),
    (0x37BAD30, 0x2020840, 'sandbox_open_replay_folder'),
    (0x3753574 + 0x24, 0xC2DC40, 'sandbox_scene_animation'),
    (0x374CB8C + 0x24, 0xBB1D70, 'sandbox_scene_wind'),
    (0x374CAD4 + 0x24, 0xBB1BC0, 'sandbox_scene_wave'),
    (0x3742F20 + 0x24, 0xAF6220, 'sandbox_scene_trees'),
    (0x3851E20, 0x1DEB640, 'sandbox_notice_attach'),
    (0x3851E24, 0x1DEBE30, 'sandbox_notice_detach'),
    (0x371A36C, 0x82C280, 'sandbox_project_markers'),
    (0x380203C, 0x1846390, 'sandbox_gun_marker'),
    (0x3749420 + 0x24, 0xB7DD20, 'sandbox_blur_slider'),
    (0x3847AE0, 0x1D8E8F0, 'sandbox_training_roster_added'),
    (0x385E1B0, 0x1E98010, 'room_header_description'),
    (0x385E0A0, 0x1E98000, 'room_load_description'),
    (0x385E0D0, 0x1E8A240, 'room_get_description'),
    (0x3801FC4 + 0xEC, 0x183BC70, 'sandbox_move'),
    (0x3801FC4 + 0xF0, 0x1845DD0, 'sandbox_stop'),
    # Relocated native aura-start callback operands for modifiers 118–122.
    (0x17E739C, 0x180CC20, 'sandbox_start_healing_aura'),
    (0x17E7439, 0x180CC20, 'sandbox_start_healing_aura'),
    (0x17E74D6, 0x180CC20, 'sandbox_start_healing_aura'),
    (0x17E7573, 0x180CC20, 'sandbox_start_healing_aura'),
    (0x17E75E3, 0x180CC20, 'sandbox_start_supply_aura'),
)
INLINE_JUMPS = (
    (0x1237308, bytes.fromhex('807da300c745e800000000'), 'sandbox_zoom_migration'),
    (0x177D6B3, bytes.fromhex('c645fc2ee9eff1ffff'), 'sandbox_options_loaded'),
    (0xAF5450, bytes.fromhex('8b338b8e94000000'), 'sandbox_particle_lifetime'),
    (0x1BCA078, bytes.fromhex('0f54c80f54d0f30f58d1'), 'sandbox_spread_ring'),
    (0x4B1DE64, bytes.fromhex('837d0c7f7418'), 'sandbox_setup_reply'),
)
PREVIOUS_ENTRIES = {
    PREVIOUS_MINIMAP_SHA256: {
        'sandbox_controls_page': 0x4b28faf,
        'sandbox_battle_fov': 0x4b28c74,
        'sandbox_marker_visible': 0x4b28cac,
        'sandbox_zoom_changed': 0x4b29194,
        'sandbox_particle_update_queue': 0x4b27d3a,
        'sandbox_tracer_update': 0x4b27993,
        'sandbox_tracer_position': 0x4b27a08,
        'sandbox_scene_shader_clock': 0x4b27db8,
        'sandbox_load_keyboard': 0x4b27594,
        'sandbox_save_keyboard': 0x4b275d9,
        'boss_stock_panel': 0x4b240f7,
        'boss_screen_root': 0x4b2409d,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2057b,
        'sandbox_graphics_page': 0x4b20e75,
        'sandbox_blur_material': 0x4b28d04,
        'sandbox_scene_graded_blit': 0x4b28f43,
        'sandbox_scene_blit': 0x4b28ed7,
        'sandbox_refresh_score': 0x4b200ed,
        'sandbox_message': 0x4b27e47,
        'sandbox_reset': 0x4b287c3,
        'sandbox_frame': 0x4b201f1,
        'sandbox_compute_marker': 0x4b28adc,
        'sandbox_draw': 0x4b205dd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b276bc,
        'sandbox_binding_caption': 0x4b1ff3c,
        'sandbox_binding_name': 0x4b1ff01,
        'sandbox_set_binding': 0x4b1ffcd,
        'sandbox_reset_bindings': 0x4b1ff77,
        'sandbox_controls_version': 0x4b27657,
        'sandbox_migrate_controls': 0x4b27608,
        'sandbox_scene_particles': 0x4b27b51,
        'sandbox_open_replay_folder': 0x4b27801,
        'sandbox_scene_animation': 0x4b27af1,
        'sandbox_scene_wind': 0x4b27b09,
        'sandbox_scene_wave': 0x4b27b21,
        'sandbox_scene_trees': 0x4b27b39,
        'sandbox_notice_attach': 0x4b2016c,
        'sandbox_notice_detach': 0x4b201ab,
        'sandbox_project_markers': 0x4b2041d,
        'sandbox_gun_marker': 0x4b28896,
        'sandbox_blur_slider': 0x4b20f58,
        'room_header_description': 0x4b20b81,
        'room_load_description': 0x4b20a56,
        'room_get_description': 0x4b20c97,
        'sandbox_move': 0x4b2029e,
        'sandbox_stop': 0x4b203a7,
        'sandbox_zoom_migration': 0x4b25114,
        'sandbox_particle_lifetime': 0x4b25080,
        'sandbox_spread_ring': 0x4b250b6,
        'sandbox_setup_reply': 0x4b250d2,
    },
    'b7970803a7eecc465735bc4e7ae68323dc0d109e95ae40151261679dafab5c81': {
        'sandbox_message': 0x4b1ec0b,
        'sandbox_reset': 0x4b1eca2,
        'sandbox_frame': 0x4b1ecf9,
        'sandbox_draw': 0x4b1f2dc,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_move': 0x4b1f168,
        'sandbox_stop': 0x4b1f262,
    },
    'fbed408957de348ae4eac882d11b20916c67c7842682774a91470f5915485a5d': {
        'sandbox_message': 0x4b1ed94,
        'sandbox_reset': 0x4b1ee2b,
        'sandbox_frame': 0x4b1ee9c,
        'sandbox_draw': 0x4b1f499,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_move': 0x4b1f325,
        'sandbox_stop': 0x4b1f41f,
    },
    '1f09221f2c14db8e6484c7299d72612a4c2bc49dee2b373c35e0cc3bbd89b13c': {
        'sandbox_message': 0x4b1ee0e,
        'sandbox_reset': 0x4b1eea5,
        'sandbox_frame': 0x4b1ef16,
        'sandbox_draw': 0x4b1f513,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_move': 0x4b1f39f,
        'sandbox_stop': 0x4b1f499,
    },
    'b0d8f03c84bd857ef7638e240a1ce13d87387ce9b935ac144203da7ecae9750e': {
        'sandbox_message': 0x4b1ee0e,
        'sandbox_reset': 0x4b1eea5,
        'sandbox_frame': 0x4b1ef1c,
        'sandbox_draw': 0x4b1f549,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_move': 0x4b1f3d5,
        'sandbox_stop': 0x4b1f4cf,
    },
    '8ffc1ae8b1eb48a0002c752895fb837486f66874c85d7e17ad792615e34fd9a9': {
        'sandbox_message': 0x4b1ee0e,
        'sandbox_reset': 0x4b1eec1,
        'sandbox_frame': 0x4b1ef3e,
        'sandbox_draw': 0x4b1f57e,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_move': 0x4b1f40a,
        'sandbox_stop': 0x4b1f504,
    },
    '8cc056a117e07e3c0a35dd8520a9b4d8f7d2ee4e7d677ede22b76f4e9c78855b': {
        'sandbox_message': 0x4b1f094,
        'sandbox_reset': 0x4b1f147,
        'sandbox_frame': 0x4b1f1ca,
        'sandbox_draw': 0x4b1f8cc,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1ef4a,
        'sandbox_binding_caption': 0x4b1ef0f,
        'sandbox_binding_name': 0x4b1eed4,
        'sandbox_move': 0x4b1f758,
        'sandbox_stop': 0x4b1f852,
    },
    '25351797c142551b2c81a3ae16f8847a45e19212f7b960c38f6eb4159784de4b': {
        'sandbox_message': 0x4b1f0e6,
        'sandbox_reset': 0x4b1f199,
        'sandbox_frame': 0x4b1f21c,
        'sandbox_draw': 0x4b1f924,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1ef9c,
        'sandbox_binding_caption': 0x4b1ef0f,
        'sandbox_binding_name': 0x4b1eed4,
        'sandbox_set_binding': 0x4b1ef4a,
        'sandbox_move': 0x4b1f7b0,
        'sandbox_stop': 0x4b1f8aa,
    },
    '1f71dccda24e0343944cdcd11bee0ad5b50ad457ec5c61e2ffb0972e660ff4a3': {
        'sandbox_message': 0x4b1f3bc,
        'sandbox_reset': 0x4b1f46f,
        'sandbox_frame': 0x4b1f4f2,
        'sandbox_draw': 0x4b1fc13,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1f26d,
        'sandbox_binding_caption': 0x4b1f0fa,
        'sandbox_binding_name': 0x4b1f0bf,
        'sandbox_set_binding': 0x4b1f182,
        'sandbox_reset_bindings': 0x4b1f135,
        'sandbox_move': 0x4b1fa9f,
        'sandbox_stop': 0x4b1fb99,
    },
    '9367824443dd7116bfad201fe6c81044503e725808cbfed4340c2504ce7630dc': {
        'sandbox_message': 0x4b1f3bc,
        'sandbox_reset': 0x4b1f46f,
        'sandbox_frame': 0x4b1f4f2,
        'sandbox_draw': 0x4b1fc29,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1f26d,
        'sandbox_binding_caption': 0x4b1f0fa,
        'sandbox_binding_name': 0x4b1f0bf,
        'sandbox_set_binding': 0x4b1f182,
        'sandbox_reset_bindings': 0x4b1f135,
        'sandbox_move': 0x4b1fab5,
        'sandbox_stop': 0x4b1fbaf,
    },
    '30fe28798626af150dd0b81861c9888fdec91e2a22d39fda43ed2816b6040a6a': {
        'sandbox_message': 0x4b1f1bc,
        'sandbox_reset': 0x4b1f26f,
        'sandbox_frame': 0x4b1f2d2,
        'sandbox_draw': 0x4b1f9e9,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1f06d,
        'sandbox_binding_caption': 0x4b1eefa,
        'sandbox_binding_name': 0x4b1eebf,
        'sandbox_set_binding': 0x4b1ef82,
        'sandbox_reset_bindings': 0x4b1ef35,
        'sandbox_move': 0x4b1f875,
        'sandbox_stop': 0x4b1f96f,
    },
    '0b9d00ac43b3724f7062873070ec26e4bb22ab8d1cf0b887b07848de5dcfe1e1': {
        'sandbox_message': 0x4b1f21f,
        'sandbox_reset': 0x4b1f2d2,
        'sandbox_frame': 0x4b1f335,
        'sandbox_draw': 0x4b1fa4c,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1f0d0,
        'sandbox_binding_caption': 0x4b1ef5d,
        'sandbox_binding_name': 0x4b1ef22,
        'sandbox_set_binding': 0x4b1efe5,
        'sandbox_reset_bindings': 0x4b1ef98,
        'room_load_description': 0x4b1fd3f,
        'room_get_description': 0x4b1fed6,
        'sandbox_move': 0x4b1f8d8,
        'sandbox_stop': 0x4b1f9d2,
    },
    'db1b35c8deb8f36780ac04a08b2537d8bd6e9a41da1eb38b80adc467dfc05d13': {
        'sandbox_refresh_score': 0x4b1f29a,
        'sandbox_message': 0x4b1f319,
        'sandbox_reset': 0x4b1f452,
        'sandbox_frame': 0x4b1f4c3,
        'sandbox_draw': 0x4b1fbda,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1f14b,
        'sandbox_binding_caption': 0x4b1efd8,
        'sandbox_binding_name': 0x4b1ef9d,
        'sandbox_set_binding': 0x4b1f060,
        'sandbox_reset_bindings': 0x4b1f013,
        'room_load_description': 0x4b1fecd,
        'room_get_description': 0x4b20064,
        'sandbox_move': 0x4b1fa66,
        'sandbox_stop': 0x4b1fb60,
    },
    '533573b98a7f2f865c4efe7c079f7a237455179a947a14c2615885076e0f434f': {
        'sandbox_refresh_score': 0x4b1f45b,
        'sandbox_message': 0x4b1f4da,
        'sandbox_reset': 0x4b1f613,
        'sandbox_frame': 0x4b1f684,
        'sandbox_draw': 0x4b1fd9b,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1f30c,
        'sandbox_binding_caption': 0x4b1f199,
        'sandbox_binding_name': 0x4b1f15e,
        'sandbox_set_binding': 0x4b1f221,
        'sandbox_reset_bindings': 0x4b1f1d4,
        'room_header_description': 0x4b2013e,
        'room_load_description': 0x4b2008e,
        'room_get_description': 0x4b201dd,
        'sandbox_move': 0x4b1fc27,
        'sandbox_stop': 0x4b1fd21,
    },
    'cd807cc1df2732a28805d8b68342dbdf0c2476b2665ae58d039922529db8ca01': {
        'sandbox_graphics_page': 0x4b207f3,
        'sandbox_blur_material': 0x4b1ff34,
        'sandbox_refresh_score': 0x4b1f5aa,
        'sandbox_message': 0x4b1f629,
        'sandbox_reset': 0x4b1f762,
        'sandbox_frame': 0x4b1f7f9,
        'sandbox_draw': 0x4b20018,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1f45b,
        'sandbox_binding_caption': 0x4b1f2e8,
        'sandbox_binding_name': 0x4b1f2ad,
        'sandbox_set_binding': 0x4b1f370,
        'sandbox_reset_bindings': 0x4b1f323,
        'sandbox_blur_slider': 0x4b208d4,
        'room_header_description': 0x4b205d8,
        'room_load_description': 0x4b20528,
        'room_get_description': 0x4b20677,
        'sandbox_move': 0x4b1fdc1,
        'sandbox_stop': 0x4b1feba,
    },
    'a6af849b04c29f807cc7a11a4bcd4139f5e545cdfbef652aa18ed71dc9363ff8': {
        'sandbox_graphics_page': 0x4b20939,
        'sandbox_blur_material': 0x4b20069,
        'sandbox_refresh_score': 0x4b1fbaf,
        'sandbox_message': 0x4b1fc2e,
        'sandbox_reset': 0x4b1fd78,
        'sandbox_frame': 0x4b1fe15,
        'sandbox_draw': 0x4b2014d,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fa60,
        'sandbox_binding_caption': 0x4b1f8e8,
        'sandbox_binding_name': 0x4b1f8ad,
        'sandbox_set_binding': 0x4b1f970,
        'sandbox_reset_bindings': 0x4b1f923,
        'sandbox_gun_marker': 0x4b1fe8e,
        'sandbox_blur_slider': 0x4b20a1c,
        'room_header_description': 0x4b2071e,
        'room_load_description': 0x4b2065d,
        'room_get_description': 0x4b207bd,
        'sandbox_move': 0x4b1fef6,
        'sandbox_stop': 0x4b1ffef,
    },
    'ee3d1f40c9e22ed0e3ba67a21dc91a1a96e21b58fd22473de0f60e883cd2a834': {
        'sandbox_keep_replay_markers': 0x4b203aa,
        'sandbox_graphics_page': 0x4b20b6d,
        'sandbox_blur_material': 0x4b2040c,
        'sandbox_refresh_score': 0x4b1fd8b,
        'sandbox_message': 0x4b1fe0a,
        'sandbox_reset': 0x4b1ff54,
        'sandbox_frame': 0x4b1fff1,
        'sandbox_draw': 0x4b204f0,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fc3c,
        'sandbox_binding_caption': 0x4b1fac4,
        'sandbox_binding_name': 0x4b1fa89,
        'sandbox_set_binding': 0x4b1fb4c,
        'sandbox_reset_bindings': 0x4b1faff,
        'sandbox_project_markers': 0x4b20241,
        'sandbox_gun_marker': 0x4b2006a,
        'sandbox_blur_slider': 0x4b20c50,
        'room_header_description': 0x4b20952,
        'room_load_description': 0x4b20891,
        'room_get_description': 0x4b209f1,
        'sandbox_move': 0x4b200d2,
        'sandbox_stop': 0x4b201cb,
    },
    '8fe72ee71f7308ac3a349a4cbb80005c7ad11fb76811f1187bdcdbf147a5a95a': {
        'sandbox_keep_replay_markers': 0x4b2057c,
        'sandbox_graphics_page': 0x4b20d3f,
        'sandbox_blur_material': 0x4b205de,
        'sandbox_refresh_score': 0x4b1fe93,
        'sandbox_message': 0x4b1ff97,
        'sandbox_reset': 0x4b20126,
        'sandbox_frame': 0x4b201c3,
        'sandbox_draw': 0x4b206c2,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd44,
        'sandbox_binding_caption': 0x4b1fbcc,
        'sandbox_binding_name': 0x4b1fb91,
        'sandbox_set_binding': 0x4b1fc54,
        'sandbox_reset_bindings': 0x4b1fc07,
        'sandbox_notice_attach': 0x4b1ff12,
        'sandbox_notice_detach': 0x4b1ff51,
        'sandbox_project_markers': 0x4b20413,
        'sandbox_gun_marker': 0x4b2023c,
        'sandbox_blur_slider': 0x4b20e22,
        'room_header_description': 0x4b20b24,
        'room_load_description': 0x4b20a63,
        'room_get_description': 0x4b20bc3,
        'sandbox_move': 0x4b202a4,
        'sandbox_stop': 0x4b2039d,
    },
    '36bf7eed6fb772376123b0575bb068d900718a6f894c9389de60b201c93f7419': {
        'sandbox_keep_replay_markers': 0x4b205f7,
        'sandbox_graphics_page': 0x4b20dba,
        'sandbox_blur_material': 0x4b20659,
        'sandbox_refresh_score': 0x4b1febe,
        'sandbox_message': 0x4b1ffc2,
        'sandbox_reset': 0x4b201a1,
        'sandbox_frame': 0x4b2023e,
        'sandbox_draw': 0x4b2073d,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd6f,
        'sandbox_binding_caption': 0x4b1fbf7,
        'sandbox_binding_name': 0x4b1fbbc,
        'sandbox_set_binding': 0x4b1fc7f,
        'sandbox_reset_bindings': 0x4b1fc32,
        'sandbox_notice_attach': 0x4b1ff3d,
        'sandbox_notice_detach': 0x4b1ff7c,
        'sandbox_project_markers': 0x4b2048e,
        'sandbox_gun_marker': 0x4b202b7,
        'sandbox_blur_slider': 0x4b20e9d,
        'room_header_description': 0x4b20b9f,
        'room_load_description': 0x4b20ade,
        'room_get_description': 0x4b20c3e,
        'sandbox_move': 0x4b2031f,
        'sandbox_stop': 0x4b20418,
    },
    'ac04e480152e126363a20d8d7757255d2b782610b07511ddbc127a24653d036f': {
        'sandbox_keep_replay_markers': 0x4b205f7,
        'sandbox_graphics_page': 0x4b20dba,
        'sandbox_blur_material': 0x4b20659,
        'sandbox_refresh_score': 0x4b1febe,
        'sandbox_message': 0x4b1ffc2,
        'sandbox_reset': 0x4b201a1,
        'sandbox_frame': 0x4b2023e,
        'sandbox_draw': 0x4b2073d,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd6f,
        'sandbox_binding_caption': 0x4b1fbf7,
        'sandbox_binding_name': 0x4b1fbbc,
        'sandbox_set_binding': 0x4b1fc7f,
        'sandbox_reset_bindings': 0x4b1fc32,
        'sandbox_notice_attach': 0x4b1ff3d,
        'sandbox_notice_detach': 0x4b1ff7c,
        'sandbox_project_markers': 0x4b2048e,
        'sandbox_gun_marker': 0x4b202b7,
        'sandbox_blur_slider': 0x4b20e9d,
        'room_header_description': 0x4b20b9f,
        'room_load_description': 0x4b20ade,
        'room_get_description': 0x4b20c3e,
        'sandbox_move': 0x4b2031f,
        'sandbox_stop': 0x4b20418,
    },
    '28acc84d77bf0c8cdc7a4f859a506e796ffc0ca9ec4e687fefc59fe17b5865c1': {
        'sandbox_keep_replay_markers': 0x4b205f7,
        'sandbox_graphics_page': 0x4b20dba,
        'sandbox_blur_material': 0x4b20659,
        'sandbox_refresh_score': 0x4b1febe,
        'sandbox_message': 0x4b1ffc2,
        'sandbox_reset': 0x4b201a1,
        'sandbox_frame': 0x4b2023e,
        'sandbox_draw': 0x4b2073d,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd6f,
        'sandbox_binding_caption': 0x4b1fbf7,
        'sandbox_binding_name': 0x4b1fbbc,
        'sandbox_set_binding': 0x4b1fc7f,
        'sandbox_reset_bindings': 0x4b1fc32,
        'sandbox_notice_attach': 0x4b1ff3d,
        'sandbox_notice_detach': 0x4b1ff7c,
        'sandbox_project_markers': 0x4b2048e,
        'sandbox_gun_marker': 0x4b202b7,
        'sandbox_blur_slider': 0x4b20e9d,
        'room_header_description': 0x4b20b9f,
        'room_load_description': 0x4b20ade,
        'room_get_description': 0x4b20c3e,
        'sandbox_move': 0x4b2031f,
        'sandbox_stop': 0x4b20418,
    },
    '2794a4951c1a4e08e1ce681f9d42f10863a81a3ff97e13c90e5b318246289dbb': {
        'sandbox_keep_replay_markers': 0x4b2067d,
        'sandbox_graphics_page': 0x4b20e40,
        'sandbox_blur_material': 0x4b206df,
        'sandbox_refresh_score': 0x4b1febe,
        'sandbox_message': 0x4b1ffc2,
        'sandbox_reset': 0x4b20227,
        'sandbox_frame': 0x4b202c4,
        'sandbox_draw': 0x4b207c3,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd6f,
        'sandbox_binding_caption': 0x4b1fbf7,
        'sandbox_binding_name': 0x4b1fbbc,
        'sandbox_set_binding': 0x4b1fc7f,
        'sandbox_reset_bindings': 0x4b1fc32,
        'sandbox_notice_attach': 0x4b1ff3d,
        'sandbox_notice_detach': 0x4b1ff7c,
        'sandbox_project_markers': 0x4b20514,
        'sandbox_gun_marker': 0x4b2033d,
        'sandbox_blur_slider': 0x4b20f23,
        'room_header_description': 0x4b20c25,
        'room_load_description': 0x4b20b64,
        'room_get_description': 0x4b20cc4,
        'sandbox_move': 0x4b203a5,
        'sandbox_stop': 0x4b2049e,
    },
    '439eee8ea03ebf176694d8f27a1ed51c9c588bebfedb80327f63aea9424dfc44': {
        'sandbox_keep_replay_markers': 0x4b2067d,
        'sandbox_graphics_page': 0x4b20e40,
        'sandbox_blur_material': 0x4b206df,
        'sandbox_refresh_score': 0x4b1febe,
        'sandbox_message': 0x4b1ffc2,
        'sandbox_reset': 0x4b20227,
        'sandbox_frame': 0x4b202c4,
        'sandbox_draw': 0x4b207c3,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd6f,
        'sandbox_binding_caption': 0x4b1fbf7,
        'sandbox_binding_name': 0x4b1fbbc,
        'sandbox_set_binding': 0x4b1fc7f,
        'sandbox_reset_bindings': 0x4b1fc32,
        'sandbox_notice_attach': 0x4b1ff3d,
        'sandbox_notice_detach': 0x4b1ff7c,
        'sandbox_project_markers': 0x4b20514,
        'sandbox_gun_marker': 0x4b2033d,
        'sandbox_blur_slider': 0x4b20f23,
        'room_header_description': 0x4b20c25,
        'room_load_description': 0x4b20b64,
        'room_get_description': 0x4b20cc4,
        'sandbox_move': 0x4b203a5,
        'sandbox_stop': 0x4b2049e,
    },
    '2fbbf066bb74a01767aa0708a076a14587f59e305a14b7ef89d87fa2e038c265': {
        'sandbox_keep_replay_markers': 0x4b2073e,
        'sandbox_graphics_page': 0x4b20f01,
        'sandbox_blur_material': 0x4b207a0,
        'sandbox_refresh_score': 0x4b1ff41,
        'sandbox_message': 0x4b20045,
        'sandbox_reset': 0x4b202e8,
        'sandbox_frame': 0x4b20385,
        'sandbox_draw': 0x4b20884,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fe02,
        'sandbox_binding_caption': 0x4b1fc8a,
        'sandbox_binding_name': 0x4b1fc4f,
        'sandbox_set_binding': 0x4b1fd12,
        'sandbox_reset_bindings': 0x4b1fcc5,
        'sandbox_notice_attach': 0x4b1ffc0,
        'sandbox_notice_detach': 0x4b1ffff,
        'sandbox_project_markers': 0x4b205d5,
        'sandbox_gun_marker': 0x4b203fe,
        'sandbox_blur_slider': 0x4b20fe4,
        'room_header_description': 0x4b20ce6,
        'room_load_description': 0x4b20c25,
        'room_get_description': 0x4b20d85,
        'sandbox_move': 0x4b20466,
        'sandbox_stop': 0x4b2055f,
    },
    'e5d88c07d956c128d9713c53bb5cf69090459e30182ffabdb136e8787d3b504b': {
        'sandbox_keep_replay_markers': 0x4b2075d,
        'sandbox_graphics_page': 0x4b20f20,
        'sandbox_blur_material': 0x4b207bf,
        'sandbox_refresh_score': 0x4b1ff27,
        'sandbox_message': 0x4b2002b,
        'sandbox_reset': 0x4b20307,
        'sandbox_frame': 0x4b203a4,
        'sandbox_draw': 0x4b208a3,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fde8,
        'sandbox_binding_caption': 0x4b1fc70,
        'sandbox_binding_name': 0x4b1fc35,
        'sandbox_set_binding': 0x4b1fcf8,
        'sandbox_reset_bindings': 0x4b1fcab,
        'sandbox_notice_attach': 0x4b1ffa6,
        'sandbox_notice_detach': 0x4b1ffe5,
        'sandbox_project_markers': 0x4b205f4,
        'sandbox_gun_marker': 0x4b2041d,
        'sandbox_blur_slider': 0x4b21003,
        'room_header_description': 0x4b20d05,
        'room_load_description': 0x4b20c44,
        'room_get_description': 0x4b20da4,
        'sandbox_move': 0x4b20485,
        'sandbox_stop': 0x4b2057e,
    },
    '90c289d9213539a0ce2093cd4e9604483ffbd9705ec515978b218d93bc812790': {
        'sandbox_keep_replay_markers': 0x4b20781,
        'sandbox_graphics_page': 0x4b20f44,
        'sandbox_blur_material': 0x4b207e3,
        'sandbox_refresh_score': 0x4b1ff4b,
        'sandbox_message': 0x4b2004f,
        'sandbox_reset': 0x4b2032b,
        'sandbox_frame': 0x4b203c8,
        'sandbox_draw': 0x4b208c7,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fe0c,
        'sandbox_binding_caption': 0x4b1fc94,
        'sandbox_binding_name': 0x4b1fc59,
        'sandbox_set_binding': 0x4b1fd1c,
        'sandbox_reset_bindings': 0x4b1fccf,
        'sandbox_notice_attach': 0x4b1ffca,
        'sandbox_notice_detach': 0x4b20009,
        'sandbox_project_markers': 0x4b20618,
        'sandbox_gun_marker': 0x4b20441,
        'sandbox_blur_slider': 0x4b21027,
        'room_header_description': 0x4b20d29,
        'room_load_description': 0x4b20c68,
        'room_get_description': 0x4b20dc8,
        'sandbox_move': 0x4b204a9,
        'sandbox_stop': 0x4b205a2,
    },
    '7b4d05ca1caa9eb6f6a3cbae66cf88fac115ea621b2de99b184ade90e10c24c5': {
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20781,
        'sandbox_graphics_page': 0x4b20f44,
        'sandbox_blur_material': 0x4b207e3,
        'sandbox_refresh_score': 0x4b1ff4b,
        'sandbox_message': 0x4b2004f,
        'sandbox_reset': 0x4b2032b,
        'sandbox_frame': 0x4b203c8,
        'sandbox_draw': 0x4b208c7,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fe0c,
        'sandbox_binding_caption': 0x4b1fc94,
        'sandbox_binding_name': 0x4b1fc59,
        'sandbox_set_binding': 0x4b1fd1c,
        'sandbox_reset_bindings': 0x4b1fccf,
        'sandbox_notice_attach': 0x4b1ffca,
        'sandbox_notice_detach': 0x4b20009,
        'sandbox_project_markers': 0x4b20618,
        'sandbox_gun_marker': 0x4b20441,
        'sandbox_blur_slider': 0x4b21027,
        'room_header_description': 0x4b20d29,
        'room_load_description': 0x4b20c68,
        'room_get_description': 0x4b20dc8,
        'sandbox_move': 0x4b204a9,
        'sandbox_stop': 0x4b205a2,
    },
    'b55b41742ebbc5816722a51bc7092fb6d640b80af8c0097e81c20c2a0ce39022': {
        'boss_screen_root': 0x4b226d9,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20778,
        'sandbox_graphics_page': 0x4b20f3b,
        'sandbox_blur_material': 0x4b207da,
        'sandbox_refresh_score': 0x4b1fed8,
        'sandbox_message': 0x4b1ffdc,
        'sandbox_reset': 0x4b202e8,
        'sandbox_frame': 0x4b203b1,
        'sandbox_draw': 0x4b208be,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd99,
        'sandbox_binding_caption': 0x4b1fc21,
        'sandbox_binding_name': 0x4b1fbe6,
        'sandbox_set_binding': 0x4b1fca9,
        'sandbox_reset_bindings': 0x4b1fc5c,
        'sandbox_notice_attach': 0x4b1ff57,
        'sandbox_notice_detach': 0x4b1ff96,
        'sandbox_project_markers': 0x4b2060f,
        'sandbox_gun_marker': 0x4b20438,
        'sandbox_blur_slider': 0x4b2101e,
        'room_header_description': 0x4b20d20,
        'room_load_description': 0x4b20c5f,
        'room_get_description': 0x4b20dbf,
        'sandbox_move': 0x4b204a0,
        'sandbox_stop': 0x4b20599,
    },
    '60ca059183495048df198d664aeaf1c5af67d7c4ae5b9b5a77db53eb17e434bd': {
        'boss_stock_panel': 0x4b227a2,
        'boss_screen_root': 0x4b22719,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2077a,
        'sandbox_graphics_page': 0x4b20f3d,
        'sandbox_blur_material': 0x4b207dc,
        'sandbox_refresh_score': 0x4b1fece,
        'sandbox_message': 0x4b1ffd2,
        'sandbox_reset': 0x4b202de,
        'sandbox_frame': 0x4b203b3,
        'sandbox_draw': 0x4b208c0,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd8f,
        'sandbox_binding_caption': 0x4b1fc17,
        'sandbox_binding_name': 0x4b1fbdc,
        'sandbox_set_binding': 0x4b1fc9f,
        'sandbox_reset_bindings': 0x4b1fc52,
        'sandbox_notice_attach': 0x4b1ff4d,
        'sandbox_notice_detach': 0x4b1ff8c,
        'sandbox_project_markers': 0x4b20611,
        'sandbox_gun_marker': 0x4b2043a,
        'sandbox_blur_slider': 0x4b21020,
        'room_header_description': 0x4b20d22,
        'room_load_description': 0x4b20c61,
        'room_get_description': 0x4b20dc1,
        'sandbox_move': 0x4b204a2,
        'sandbox_stop': 0x4b2059b,
    },
    '7ed4eaef94a5c0886dc0d84976514695a68d13dbc8486cb4f2f9d7eb17296601': {
        'boss_stock_panel': 0x4b227b1,
        'boss_screen_root': 0x4b22728,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2077a,
        'sandbox_graphics_page': 0x4b20f3d,
        'sandbox_blur_material': 0x4b207dc,
        'sandbox_refresh_score': 0x4b1fece,
        'sandbox_message': 0x4b1ffd2,
        'sandbox_reset': 0x4b202de,
        'sandbox_frame': 0x4b203b3,
        'sandbox_draw': 0x4b208c0,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd8f,
        'sandbox_binding_caption': 0x4b1fc17,
        'sandbox_binding_name': 0x4b1fbdc,
        'sandbox_set_binding': 0x4b1fc9f,
        'sandbox_reset_bindings': 0x4b1fc52,
        'sandbox_notice_attach': 0x4b1ff4d,
        'sandbox_notice_detach': 0x4b1ff8c,
        'sandbox_project_markers': 0x4b20611,
        'sandbox_gun_marker': 0x4b2043a,
        'sandbox_blur_slider': 0x4b21020,
        'room_header_description': 0x4b20d22,
        'room_load_description': 0x4b20c61,
        'room_get_description': 0x4b20dc1,
        'sandbox_move': 0x4b204a2,
        'sandbox_stop': 0x4b2059b,
    },
    'ec2eb8266559abdd785efb14a6354b55c653849548db51a3ce9c77f3f49606bf': {
        'boss_stock_panel': 0x4b22816,
        'boss_screen_root': 0x4b2278d,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2078a,
        'sandbox_graphics_page': 0x4b20f4d,
        'sandbox_blur_material': 0x4b207ec,
        'sandbox_refresh_score': 0x4b1fed8,
        'sandbox_message': 0x4b1ffdc,
        'sandbox_reset': 0x4b202e8,
        'sandbox_frame': 0x4b203c3,
        'sandbox_draw': 0x4b208d0,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd99,
        'sandbox_binding_caption': 0x4b1fc21,
        'sandbox_binding_name': 0x4b1fbe6,
        'sandbox_set_binding': 0x4b1fca9,
        'sandbox_reset_bindings': 0x4b1fc5c,
        'sandbox_notice_attach': 0x4b1ff57,
        'sandbox_notice_detach': 0x4b1ff96,
        'sandbox_project_markers': 0x4b20621,
        'sandbox_gun_marker': 0x4b2044a,
        'sandbox_blur_slider': 0x4b21030,
        'room_header_description': 0x4b20d32,
        'room_load_description': 0x4b20c71,
        'room_get_description': 0x4b20dd1,
        'sandbox_move': 0x4b204b2,
        'sandbox_stop': 0x4b205ab,
    },
    'cf95e316b41fe904aef543d8fce2bc552138d10aeeb6d74a8a6ee62c3f67ac84': {
        'boss_stock_panel': 0x4b22816,
        'boss_screen_root': 0x4b2278d,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2077c,
        'sandbox_graphics_page': 0x4b20f59,
        'sandbox_blur_material': 0x4b207de,
        'sandbox_refresh_score': 0x4b1fed8,
        'sandbox_message': 0x4b1ffdc,
        'sandbox_reset': 0x4b202e8,
        'sandbox_frame': 0x4b203c3,
        'sandbox_draw': 0x4b208c2,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd99,
        'sandbox_binding_caption': 0x4b1fc21,
        'sandbox_binding_name': 0x4b1fbe6,
        'sandbox_set_binding': 0x4b1fca9,
        'sandbox_reset_bindings': 0x4b1fc5c,
        'sandbox_notice_attach': 0x4b1ff57,
        'sandbox_notice_detach': 0x4b1ff96,
        'sandbox_project_markers': 0x4b20613,
        'sandbox_gun_marker': 0x4b2043c,
        'sandbox_blur_slider': 0x4b2103c,
        'room_header_description': 0x4b20d3e,
        'room_load_description': 0x4b20c7d,
        'room_get_description': 0x4b20ddd,
        'sandbox_move': 0x4b204a4,
        'sandbox_stop': 0x4b2059d,
    },
    'f6cf366c1429643670347c99498abfddbe3eddb7a7bbbbe55c77e2029ff90b6a': {
        'boss_stock_panel': 0x4b22873,
        'boss_screen_root': 0x4b227ea,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2077c,
        'sandbox_graphics_page': 0x4b20f59,
        'sandbox_blur_material': 0x4b207de,
        'sandbox_refresh_score': 0x4b1fed8,
        'sandbox_message': 0x4b1ffdc,
        'sandbox_reset': 0x4b202e8,
        'sandbox_frame': 0x4b203c3,
        'sandbox_draw': 0x4b208c2,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd99,
        'sandbox_binding_caption': 0x4b1fc21,
        'sandbox_binding_name': 0x4b1fbe6,
        'sandbox_set_binding': 0x4b1fca9,
        'sandbox_reset_bindings': 0x4b1fc5c,
        'sandbox_notice_attach': 0x4b1ff57,
        'sandbox_notice_detach': 0x4b1ff96,
        'sandbox_project_markers': 0x4b20613,
        'sandbox_gun_marker': 0x4b2043c,
        'sandbox_blur_slider': 0x4b2103c,
        'room_header_description': 0x4b20d3e,
        'room_load_description': 0x4b20c7d,
        'room_get_description': 0x4b20ddd,
        'sandbox_move': 0x4b204a4,
        'sandbox_stop': 0x4b2059d,
    },
    '54bb379d5c6d4414891290ead6f587af863b20f4dcf0d4a1e70bc9b4c5885f5c': {
        'boss_stock_panel': 0x4b228db,
        'boss_screen_root': 0x4b22818,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20778,
        'sandbox_graphics_page': 0x4b20f55,
        'sandbox_blur_material': 0x4b207da,
        'sandbox_refresh_score': 0x4b1fece,
        'sandbox_message': 0x4b1ffd2,
        'sandbox_reset': 0x4b202de,
        'sandbox_frame': 0x4b203bf,
        'sandbox_draw': 0x4b208be,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd8f,
        'sandbox_binding_caption': 0x4b1fc17,
        'sandbox_binding_name': 0x4b1fbdc,
        'sandbox_set_binding': 0x4b1fc9f,
        'sandbox_reset_bindings': 0x4b1fc52,
        'sandbox_notice_attach': 0x4b1ff4d,
        'sandbox_notice_detach': 0x4b1ff8c,
        'sandbox_project_markers': 0x4b2060f,
        'sandbox_gun_marker': 0x4b20438,
        'sandbox_blur_slider': 0x4b21038,
        'room_header_description': 0x4b20d3a,
        'room_load_description': 0x4b20c79,
        'room_get_description': 0x4b20dd9,
        'sandbox_move': 0x4b204a0,
        'sandbox_stop': 0x4b20599,
    },
    'd94552ef253071421170506d65fd2ecc1104f6e6c3a5f8c37fda60ab6ec9d17d': {
        'boss_stock_panel': 0x4b228df,
        'boss_screen_root': 0x4b2281c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20772,
        'sandbox_graphics_page': 0x4b20f55,
        'sandbox_blur_material': 0x4b207d4,
        'sandbox_refresh_score': 0x4b1fec8,
        'sandbox_message': 0x4b1ffcc,
        'sandbox_reset': 0x4b202d8,
        'sandbox_frame': 0x4b203b9,
        'sandbox_draw': 0x4b208b8,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b1fd89,
        'sandbox_binding_caption': 0x4b1fc11,
        'sandbox_binding_name': 0x4b1fbd6,
        'sandbox_set_binding': 0x4b1fc99,
        'sandbox_reset_bindings': 0x4b1fc4c,
        'sandbox_notice_attach': 0x4b1ff47,
        'sandbox_notice_detach': 0x4b1ff86,
        'sandbox_project_markers': 0x4b20609,
        'sandbox_gun_marker': 0x4b20432,
        'sandbox_blur_slider': 0x4b21038,
        'room_header_description': 0x4b20d3a,
        'room_load_description': 0x4b20c79,
        'room_get_description': 0x4b20dd9,
        'sandbox_move': 0x4b2049a,
        'sandbox_stop': 0x4b20593,
    },
    '19a3e250125b95883752a51caf0de50e50b9e69c2a09099d6fed2c2a8435b6ed': {
        'boss_stock_panel': 0x4b228df,
        'boss_screen_root': 0x4b2281c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b206a8,
        'sandbox_graphics_page': 0x4b20e8b,
        'sandbox_blur_material': 0x4b2070a,
        'sandbox_refresh_score': 0x4b1fdee,
        'sandbox_message': 0x4b1fef2,
        'sandbox_reset': 0x4b2020e,
        'sandbox_frame': 0x4b202ef,
        'sandbox_draw': 0x4b207ee,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b229e6,
        'sandbox_binding_caption': 0x4b1fc76,
        'sandbox_binding_name': 0x4b1fc3b,
        'sandbox_set_binding': 0x4b1fcfe,
        'sandbox_reset_bindings': 0x4b1fcb1,
        'sandbox_notice_attach': 0x4b1fe6d,
        'sandbox_notice_detach': 0x4b1feac,
        'sandbox_project_markers': 0x4b2053f,
        'sandbox_gun_marker': 0x4b20368,
        'sandbox_blur_slider': 0x4b20f6e,
        'room_header_description': 0x4b20c70,
        'room_load_description': 0x4b20baf,
        'room_get_description': 0x4b20d0f,
        'sandbox_move': 0x4b203d0,
        'sandbox_stop': 0x4b204c9,
    },
    'bb2a0d02c74d0679c1c91c963c68b491270a46dfbf1c58eb85cbf3ef009d3dfe': {
        'boss_stock_panel': 0x4b228df,
        'boss_screen_root': 0x4b2281c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20699,
        'sandbox_graphics_page': 0x4b20e7c,
        'sandbox_blur_material': 0x4b206fb,
        'sandbox_refresh_score': 0x4b1fddf,
        'sandbox_message': 0x4b1fee3,
        'sandbox_reset': 0x4b201ff,
        'sandbox_frame': 0x4b202e0,
        'sandbox_draw': 0x4b207df,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b229e6,
        'sandbox_binding_caption': 0x4b1fc67,
        'sandbox_binding_name': 0x4b1fc2c,
        'sandbox_set_binding': 0x4b1fcef,
        'sandbox_reset_bindings': 0x4b1fca2,
        'sandbox_notice_attach': 0x4b1fe5e,
        'sandbox_notice_detach': 0x4b1fe9d,
        'sandbox_project_markers': 0x4b20530,
        'sandbox_gun_marker': 0x4b20359,
        'sandbox_blur_slider': 0x4b20f5f,
        'room_header_description': 0x4b20c61,
        'room_load_description': 0x4b20ba0,
        'room_get_description': 0x4b20d00,
        'sandbox_move': 0x4b203c1,
        'sandbox_stop': 0x4b204ba,
    },
    '594ab15bd9e62c4a640c1f6940fd8c440ec3630b7331391dced1aac416629991': {
        'boss_stock_panel': 0x4b228f1,
        'boss_screen_root': 0x4b2282e,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b206c8,
        'sandbox_graphics_page': 0x4b20eab,
        'sandbox_blur_material': 0x4b2072a,
        'sandbox_refresh_score': 0x4b1fddf,
        'sandbox_message': 0x4b1fee3,
        'sandbox_reset': 0x4b2022e,
        'sandbox_frame': 0x4b2030f,
        'sandbox_draw': 0x4b2080e,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b22af4,
        'sandbox_binding_caption': 0x4b1fc67,
        'sandbox_binding_name': 0x4b1fc2c,
        'sandbox_set_binding': 0x4b1fcef,
        'sandbox_reset_bindings': 0x4b1fca2,
        'sandbox_notice_attach': 0x4b1fe5e,
        'sandbox_notice_detach': 0x4b1fe9d,
        'sandbox_project_markers': 0x4b2055f,
        'sandbox_gun_marker': 0x4b20388,
        'sandbox_blur_slider': 0x4b20f8e,
        'room_header_description': 0x4b20c90,
        'room_load_description': 0x4b20bcf,
        'room_get_description': 0x4b20d2f,
        'sandbox_move': 0x4b203f0,
        'sandbox_stop': 0x4b204e9,
    },
    'f9b690f237a34f84a9143b0286508969455e15aa20c27682c36a112ccc925479': {
        'sandbox_load_keyboard': 0x4b22c19,
        'sandbox_save_keyboard': 0x4b22c5e,
        'boss_stock_panel': 0x4b228f1,
        'boss_screen_root': 0x4b2282e,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b206c8,
        'sandbox_graphics_page': 0x4b20eab,
        'sandbox_blur_material': 0x4b2072a,
        'sandbox_refresh_score': 0x4b1fddf,
        'sandbox_message': 0x4b1fee3,
        'sandbox_reset': 0x4b2022e,
        'sandbox_frame': 0x4b2030f,
        'sandbox_draw': 0x4b2080e,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b22d15,
        'sandbox_binding_caption': 0x4b1fc67,
        'sandbox_binding_name': 0x4b1fc2c,
        'sandbox_set_binding': 0x4b1fcef,
        'sandbox_reset_bindings': 0x4b1fca2,
        'sandbox_notice_attach': 0x4b1fe5e,
        'sandbox_notice_detach': 0x4b1fe9d,
        'sandbox_project_markers': 0x4b2055f,
        'sandbox_gun_marker': 0x4b20388,
        'sandbox_blur_slider': 0x4b20f8e,
        'room_header_description': 0x4b20c90,
        'room_load_description': 0x4b20bcf,
        'room_get_description': 0x4b20d2f,
        'sandbox_move': 0x4b203f0,
        'sandbox_stop': 0x4b204e9,
    },
    '74312cd3a6864d2425af2b362a04a7a435622ac74748a41e167ba3c2552cc702': {
        'sandbox_load_keyboard': 0x4b22d79,
        'sandbox_save_keyboard': 0x4b22dbe,
        'boss_stock_panel': 0x4b22a17,
        'boss_screen_root': 0x4b22954,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2038f,
        'sandbox_graphics_page': 0x4b20b7b,
        'sandbox_blur_material': 0x4b203f1,
        'sandbox_refresh_score': 0x4b1fde5,
        'sandbox_message': 0x4b22fb4,
        'sandbox_reset': 0x4b1fee9,
        'sandbox_frame': 0x4b1ffd6,
        'sandbox_draw': 0x4b204d5,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b22e75,
        'sandbox_binding_caption': 0x4b1fc6d,
        'sandbox_binding_name': 0x4b1fc32,
        'sandbox_set_binding': 0x4b1fcf5,
        'sandbox_reset_bindings': 0x4b1fca8,
        'sandbox_notice_attach': 0x4b1fe64,
        'sandbox_notice_detach': 0x4b1fea3,
        'sandbox_project_markers': 0x4b20226,
        'sandbox_gun_marker': 0x4b2004f,
        'sandbox_blur_slider': 0x4b20c5e,
        'room_header_description': 0x4b20960,
        'room_load_description': 0x4b2089f,
        'room_get_description': 0x4b209ff,
        'sandbox_move': 0x4b200b7,
        'sandbox_stop': 0x4b201b0,
    },
    '40daa946472993565494080760cc641e374d9092064bdef42807738203b09298': {
        'sandbox_load_keyboard': 0x4b22d79,
        'sandbox_save_keyboard': 0x4b22dbe,
        'boss_stock_panel': 0x4b22a0c,
        'boss_screen_root': 0x4b22949,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2038f,
        'sandbox_graphics_page': 0x4b20b7b,
        'sandbox_blur_material': 0x4b203f1,
        'sandbox_refresh_score': 0x4b1fde5,
        'sandbox_message': 0x4b22fb4,
        'sandbox_reset': 0x4b1fee9,
        'sandbox_frame': 0x4b1ffd6,
        'sandbox_draw': 0x4b204d5,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b22e75,
        'sandbox_binding_caption': 0x4b1fc6d,
        'sandbox_binding_name': 0x4b1fc32,
        'sandbox_set_binding': 0x4b1fcf5,
        'sandbox_reset_bindings': 0x4b1fca8,
        'sandbox_notice_attach': 0x4b1fe64,
        'sandbox_notice_detach': 0x4b1fea3,
        'sandbox_project_markers': 0x4b20226,
        'sandbox_gun_marker': 0x4b2004f,
        'sandbox_blur_slider': 0x4b20c5e,
        'room_header_description': 0x4b20960,
        'room_load_description': 0x4b2089f,
        'room_get_description': 0x4b209ff,
        'sandbox_move': 0x4b200b7,
        'sandbox_stop': 0x4b201b0,
    },
    'efcb00347f90f938158e4e92f6e127920f3b060168d28072db8efa15a4f66b2e': {
        'sandbox_load_keyboard': 0x4b22e5b,
        'sandbox_save_keyboard': 0x4b22ea0,
        'boss_stock_panel': 0x4b22a0c,
        'boss_screen_root': 0x4b22949,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203c8,
        'sandbox_graphics_page': 0x4b20bb4,
        'sandbox_blur_material': 0x4b2042a,
        'sandbox_refresh_score': 0x4b1fe1e,
        'sandbox_message': 0x4b2300e,
        'sandbox_reset': 0x4b1ff22,
        'sandbox_frame': 0x4b2000f,
        'sandbox_draw': 0x4b2050e,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b22ecf,
        'sandbox_binding_caption': 0x4b1fc6d,
        'sandbox_binding_name': 0x4b1fc32,
        'sandbox_set_binding': 0x4b1fcfe,
        'sandbox_reset_bindings': 0x4b1fca8,
        'sandbox_notice_attach': 0x4b1fe9d,
        'sandbox_notice_detach': 0x4b1fedc,
        'sandbox_project_markers': 0x4b2025f,
        'sandbox_gun_marker': 0x4b20088,
        'sandbox_blur_slider': 0x4b20c97,
        'room_header_description': 0x4b20999,
        'room_load_description': 0x4b208d8,
        'room_get_description': 0x4b20a38,
        'sandbox_move': 0x4b200f0,
        'sandbox_stop': 0x4b201e9,
    },
    '59681cc50583ad4680913adf312ab1b5ba78eeee9ce4e8d74d6e57b807ce8040': {
        'sandbox_load_keyboard': 0x4b23499,
        'sandbox_save_keyboard': 0x4b234de,
        'boss_stock_panel': 0x4b22af2,
        'boss_screen_root': 0x4b22949,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203e1,
        'sandbox_graphics_page': 0x4b20cef,
        'sandbox_blur_material': 0x4b20443,
        'sandbox_refresh_score': 0x4b1feb8,
        'sandbox_message': 0x4b2364c,
        'sandbox_reset': 0x4b23b73,
        'sandbox_frame': 0x4b1ffbc,
        'sandbox_draw': 0x4b20616,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b2350d,
        'sandbox_binding_caption': 0x4b1fd07,
        'sandbox_binding_name': 0x4b1fccc,
        'sandbox_set_binding': 0x4b1fd98,
        'sandbox_reset_bindings': 0x4b1fd42,
        'sandbox_notice_attach': 0x4b1ff37,
        'sandbox_notice_detach': 0x4b1ff76,
        'sandbox_project_markers': 0x4b20278,
        'sandbox_gun_marker': 0x4b200a1,
        'sandbox_blur_slider': 0x4b20dd2,
        'room_header_description': 0x4b20ad4,
        'room_load_description': 0x4b20a13,
        'room_get_description': 0x4b20b73,
        'sandbox_move': 0x4b20109,
        'sandbox_stop': 0x4b20202,
    },
    'b887d5adba62aa6759c372df146058a06febef0df402ffe59436c71274642c96': {
        'sandbox_load_keyboard': 0x4b23499,
        'sandbox_save_keyboard': 0x4b234de,
        'boss_stock_panel': 0x4b22af2,
        'boss_screen_root': 0x4b22949,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203e1,
        'sandbox_graphics_page': 0x4b20cef,
        'sandbox_blur_material': 0x4b20443,
        'sandbox_refresh_score': 0x4b1feb8,
        'sandbox_message': 0x4b2364c,
        'sandbox_reset': 0x4b23b73,
        'sandbox_frame': 0x4b1ffbc,
        'sandbox_draw': 0x4b20616,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b2350d,
        'sandbox_binding_caption': 0x4b1fd07,
        'sandbox_binding_name': 0x4b1fccc,
        'sandbox_set_binding': 0x4b1fd98,
        'sandbox_reset_bindings': 0x4b1fd42,
        'sandbox_notice_attach': 0x4b1ff37,
        'sandbox_notice_detach': 0x4b1ff76,
        'sandbox_project_markers': 0x4b20278,
        'sandbox_gun_marker': 0x4b200a1,
        'sandbox_blur_slider': 0x4b20dd2,
        'room_header_description': 0x4b20ad4,
        'room_load_description': 0x4b20a13,
        'room_get_description': 0x4b20b73,
        'sandbox_move': 0x4b20109,
        'sandbox_stop': 0x4b20202,
    },
    '6b9397f730e43284d9c7efa83a2b9701e68e323cb78a72130d4c3f278005dacd': {
        'sandbox_load_keyboard': 0x4b234fd,
        'sandbox_save_keyboard': 0x4b23542,
        'boss_stock_panel': 0x4b22aea,
        'boss_screen_root': 0x4b22949,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20375,
        'sandbox_graphics_page': 0x4b20caa,
        'sandbox_blur_material': 0x4b203d7,
        'sandbox_refresh_score': 0x4b1feb8,
        'sandbox_message': 0x4b236b0,
        'sandbox_reset': 0x4b23bfa,
        'sandbox_frame': 0x4b1ffbc,
        'sandbox_draw': 0x4b205aa,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23571,
        'sandbox_binding_caption': 0x4b1fd07,
        'sandbox_binding_name': 0x4b1fccc,
        'sandbox_set_binding': 0x4b1fd98,
        'sandbox_reset_bindings': 0x4b1fd42,
        'sandbox_notice_attach': 0x4b1ff37,
        'sandbox_notice_detach': 0x4b1ff76,
        'sandbox_project_markers': 0x4b2020c,
        'sandbox_gun_marker': 0x4b20035,
        'sandbox_blur_slider': 0x4b20d8d,
        'room_header_description': 0x4b20a8f,
        'room_load_description': 0x4b209ce,
        'room_get_description': 0x4b20b2e,
        'sandbox_move': 0x4b2009d,
        'sandbox_stop': 0x4b20196,
    },
    'fc4c1bf3f67057f64331d6e3e2019b284ec6b54c2842042196f33640c3cc2435': {
        'sandbox_load_keyboard': 0x4b23612,
        'sandbox_save_keyboard': 0x4b23657,
        'boss_stock_panel': 0x4b22aea,
        'boss_screen_root': 0x4b22949,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20398,
        'sandbox_graphics_page': 0x4b20cec,
        'sandbox_blur_material': 0x4b203fa,
        'sandbox_refresh_score': 0x4b1fedb,
        'sandbox_message': 0x4b237c5,
        'sandbox_reset': 0x4b23d1b,
        'sandbox_frame': 0x4b1ffdf,
        'sandbox_draw': 0x4b205cd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23686,
        'sandbox_binding_caption': 0x4b1fd2a,
        'sandbox_binding_name': 0x4b1fcef,
        'sandbox_set_binding': 0x4b1fdbb,
        'sandbox_reset_bindings': 0x4b1fd65,
        'sandbox_notice_attach': 0x4b1ff5a,
        'sandbox_notice_detach': 0x4b1ff99,
        'sandbox_project_markers': 0x4b2022f,
        'sandbox_gun_marker': 0x4b20058,
        'sandbox_blur_slider': 0x4b20dcf,
        'room_header_description': 0x4b20ad1,
        'room_load_description': 0x4b20a10,
        'room_get_description': 0x4b20b70,
        'sandbox_move': 0x4b200c0,
        'sandbox_stop': 0x4b201b9,
    },
    'd63f82760c48c028fc4d40b62c3fb179c1ae55615aec6af8d88495368e554ba4': {
        'sandbox_tracer_update': 0x4b237c5,
        'sandbox_load_keyboard': 0x4b23612,
        'sandbox_save_keyboard': 0x4b23657,
        'boss_stock_panel': 0x4b22aea,
        'boss_screen_root': 0x4b22949,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20398,
        'sandbox_graphics_page': 0x4b20cec,
        'sandbox_blur_material': 0x4b203fa,
        'sandbox_refresh_score': 0x4b1fedb,
        'sandbox_message': 0x4b2383a,
        'sandbox_reset': 0x4b23d90,
        'sandbox_frame': 0x4b1ffdf,
        'sandbox_draw': 0x4b205cd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23686,
        'sandbox_binding_caption': 0x4b1fd2a,
        'sandbox_binding_name': 0x4b1fcef,
        'sandbox_set_binding': 0x4b1fdbb,
        'sandbox_reset_bindings': 0x4b1fd65,
        'sandbox_notice_attach': 0x4b1ff5a,
        'sandbox_notice_detach': 0x4b1ff99,
        'sandbox_project_markers': 0x4b2022f,
        'sandbox_gun_marker': 0x4b20058,
        'sandbox_blur_slider': 0x4b20dcf,
        'room_header_description': 0x4b20ad1,
        'room_load_description': 0x4b20a10,
        'room_get_description': 0x4b20b70,
        'sandbox_move': 0x4b200c0,
        'sandbox_stop': 0x4b201b9,
    },
    '87b056839f0be9db9e7f94e89c1cc187bbde75687c45c3604330951f75b1fbaf': {
        'sandbox_tracer_update': 0x4b237c5,
        'sandbox_tracer_position': 0x4b2383a,
        'sandbox_load_keyboard': 0x4b23612,
        'sandbox_save_keyboard': 0x4b23657,
        'boss_stock_panel': 0x4b22aea,
        'boss_screen_root': 0x4b22949,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20398,
        'sandbox_graphics_page': 0x4b20cec,
        'sandbox_blur_material': 0x4b203fa,
        'sandbox_refresh_score': 0x4b1fedb,
        'sandbox_message': 0x4b23923,
        'sandbox_reset': 0x4b23e79,
        'sandbox_frame': 0x4b1ffdf,
        'sandbox_draw': 0x4b205cd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23686,
        'sandbox_binding_caption': 0x4b1fd2a,
        'sandbox_binding_name': 0x4b1fcef,
        'sandbox_set_binding': 0x4b1fdbb,
        'sandbox_reset_bindings': 0x4b1fd65,
        'sandbox_notice_attach': 0x4b1ff5a,
        'sandbox_notice_detach': 0x4b1ff99,
        'sandbox_project_markers': 0x4b2022f,
        'sandbox_gun_marker': 0x4b20058,
        'sandbox_blur_slider': 0x4b20dcf,
        'room_header_description': 0x4b20ad1,
        'room_load_description': 0x4b20a10,
        'room_get_description': 0x4b20b70,
        'sandbox_move': 0x4b200c0,
        'sandbox_stop': 0x4b201b9,
    },
    '0f04f3f47872911d0ced75351ef9b8ce2a9397761256fea86d91982f56b4e59a': {
        'sandbox_tracer_update': 0x4b2381c,
        'sandbox_tracer_position': 0x4b23891,
        'sandbox_scene_shader_clock': 0x4b239da,
        'sandbox_load_keyboard': 0x4b23669,
        'sandbox_save_keyboard': 0x4b236ae,
        'boss_stock_panel': 0x4b22aea,
        'boss_screen_root': 0x4b22949,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20398,
        'sandbox_graphics_page': 0x4b20cec,
        'sandbox_blur_material': 0x4b203fa,
        'sandbox_refresh_score': 0x4b1fedb,
        'sandbox_message': 0x4b23a69,
        'sandbox_reset': 0x4b23fc5,
        'sandbox_frame': 0x4b1ffdf,
        'sandbox_draw': 0x4b205cd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b236dd,
        'sandbox_binding_caption': 0x4b1fd2a,
        'sandbox_binding_name': 0x4b1fcef,
        'sandbox_set_binding': 0x4b1fdbb,
        'sandbox_reset_bindings': 0x4b1fd65,
        'sandbox_scene_animation': 0x4b2397a,
        'sandbox_scene_wind': 0x4b23992,
        'sandbox_scene_wave': 0x4b239aa,
        'sandbox_scene_trees': 0x4b239c2,
        'sandbox_notice_attach': 0x4b1ff5a,
        'sandbox_notice_detach': 0x4b1ff99,
        'sandbox_project_markers': 0x4b2022f,
        'sandbox_gun_marker': 0x4b20058,
        'sandbox_blur_slider': 0x4b20dcf,
        'room_header_description': 0x4b20ad1,
        'room_load_description': 0x4b20a10,
        'room_get_description': 0x4b20b70,
        'sandbox_move': 0x4b200c0,
        'sandbox_stop': 0x4b201b9,
    },
    'dbed056016d8a73f34de99beff35f59d45d6626eb1096747a6ed5b1303b164b5': {
        'sandbox_tracer_update': 0x4b239fb,
        'sandbox_tracer_position': 0x4b23a70,
        'sandbox_scene_shader_clock': 0x4b23bb9,
        'sandbox_load_keyboard': 0x4b23848,
        'sandbox_save_keyboard': 0x4b2388d,
        'boss_stock_panel': 0x4b22b4d,
        'boss_screen_root': 0x4b22af3,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203dc,
        'sandbox_graphics_page': 0x4b20b71,
        'sandbox_blur_material': 0x4b2438d,
        'sandbox_refresh_score': 0x4b1feeb,
        'sandbox_message': 0x4b23c48,
        'sandbox_reset': 0x4b24212,
        'sandbox_frame': 0x4b1ffef,
        'sandbox_draw': 0x4b2043e,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b238bc,
        'sandbox_binding_caption': 0x4b1fd3a,
        'sandbox_binding_name': 0x4b1fcff,
        'sandbox_set_binding': 0x4b1fdcb,
        'sandbox_reset_bindings': 0x4b1fd75,
        'sandbox_scene_animation': 0x4b23b59,
        'sandbox_scene_wind': 0x4b23b71,
        'sandbox_scene_wave': 0x4b23b89,
        'sandbox_scene_trees': 0x4b23ba1,
        'sandbox_notice_attach': 0x4b1ff6a,
        'sandbox_notice_detach': 0x4b1ffa9,
        'sandbox_project_markers': 0x4b20273,
        'sandbox_gun_marker': 0x4b2009c,
        'sandbox_blur_slider': 0x4b20c54,
        'room_header_description': 0x4b20956,
        'room_load_description': 0x4b20895,
        'room_get_description': 0x4b209f5,
        'sandbox_move': 0x4b20104,
        'sandbox_stop': 0x4b201fd,
    },
    '0eeaadc65daa4eac62d497c7506fb102bf405784e04285b56e5be31a154c8628': {
        'sandbox_tracer_update': 0x4b23b0e,
        'sandbox_tracer_position': 0x4b23b83,
        'sandbox_scene_shader_clock': 0x4b23ccc,
        'sandbox_load_keyboard': 0x4b2395b,
        'sandbox_save_keyboard': 0x4b239a0,
        'boss_stock_panel': 0x4b22b4d,
        'boss_screen_root': 0x4b22af3,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203dc,
        'sandbox_graphics_page': 0x4b20b71,
        'sandbox_blur_material': 0x4b244a0,
        'sandbox_scene_graded_blit': 0x4b246df,
        'sandbox_scene_blit': 0x4b24673,
        'sandbox_refresh_score': 0x4b1feeb,
        'sandbox_message': 0x4b23d5b,
        'sandbox_reset': 0x4b24325,
        'sandbox_frame': 0x4b1ffef,
        'sandbox_draw': 0x4b2043e,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b239cf,
        'sandbox_binding_caption': 0x4b1fd3a,
        'sandbox_binding_name': 0x4b1fcff,
        'sandbox_set_binding': 0x4b1fdcb,
        'sandbox_reset_bindings': 0x4b1fd75,
        'sandbox_scene_animation': 0x4b23c6c,
        'sandbox_scene_wind': 0x4b23c84,
        'sandbox_scene_wave': 0x4b23c9c,
        'sandbox_scene_trees': 0x4b23cb4,
        'sandbox_notice_attach': 0x4b1ff6a,
        'sandbox_notice_detach': 0x4b1ffa9,
        'sandbox_project_markers': 0x4b20273,
        'sandbox_gun_marker': 0x4b2009c,
        'sandbox_blur_slider': 0x4b20c54,
        'room_header_description': 0x4b20956,
        'room_load_description': 0x4b20895,
        'room_get_description': 0x4b209f5,
        'sandbox_move': 0x4b20104,
        'sandbox_stop': 0x4b201fd,
    },
    'aa05a1f91a5fff4a70c6c63c3df6621c7fe0f8ca3d34e1b33a4441ccc4310d2c': {
        'sandbox_tracer_update': 0x4b23ca0,
        'sandbox_tracer_position': 0x4b23d15,
        'sandbox_scene_shader_clock': 0x4b23e5e,
        'sandbox_load_keyboard': 0x4b2395b,
        'sandbox_save_keyboard': 0x4b239a0,
        'boss_stock_panel': 0x4b22b4d,
        'boss_screen_root': 0x4b22af3,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203ec,
        'sandbox_graphics_page': 0x4b20b81,
        'sandbox_blur_material': 0x4b2463c,
        'sandbox_scene_graded_blit': 0x4b2487b,
        'sandbox_scene_blit': 0x4b2480f,
        'sandbox_refresh_score': 0x4b1feeb,
        'sandbox_message': 0x4b23eed,
        'sandbox_reset': 0x4b244c1,
        'sandbox_frame': 0x4b1ffef,
        'sandbox_draw': 0x4b2044e,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b239cf,
        'sandbox_binding_caption': 0x4b1fd3a,
        'sandbox_binding_name': 0x4b1fcff,
        'sandbox_set_binding': 0x4b1fdcb,
        'sandbox_reset_bindings': 0x4b1fd75,
        'sandbox_open_replay_folder': 0x4b23b0e,
        'sandbox_scene_animation': 0x4b23dfe,
        'sandbox_scene_wind': 0x4b23e16,
        'sandbox_scene_wave': 0x4b23e2e,
        'sandbox_scene_trees': 0x4b23e46,
        'sandbox_notice_attach': 0x4b1ff6a,
        'sandbox_notice_detach': 0x4b1ffa9,
        'sandbox_project_markers': 0x4b20283,
        'sandbox_gun_marker': 0x4b2009c,
        'sandbox_blur_slider': 0x4b20c64,
        'room_header_description': 0x4b20966,
        'room_load_description': 0x4b208a5,
        'room_get_description': 0x4b20a05,
        'sandbox_move': 0x4b20104,
        'sandbox_stop': 0x4b2020d,
    },
    '562c1ebfd5cc7880b4b675edc2f80975cd527b19ef65a22695d390332a6cd98b': {
        'sandbox_tracer_update': 0x4b23e80,
        'sandbox_tracer_position': 0x4b23ef5,
        'sandbox_scene_shader_clock': 0x4b2403e,
        'sandbox_load_keyboard': 0x4b23b3b,
        'sandbox_save_keyboard': 0x4b23b80,
        'boss_stock_panel': 0x4b22ca6,
        'boss_screen_root': 0x4b22c4c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203ec,
        'sandbox_graphics_page': 0x4b20b98,
        'sandbox_blur_material': 0x4b2487e,
        'sandbox_scene_graded_blit': 0x4b24abd,
        'sandbox_scene_blit': 0x4b24a51,
        'sandbox_refresh_score': 0x4b1feeb,
        'sandbox_message': 0x4b240cd,
        'sandbox_reset': 0x4b246ea,
        'sandbox_frame': 0x4b1ffef,
        'sandbox_draw': 0x4b2044e,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23baf,
        'sandbox_binding_caption': 0x4b1fd3a,
        'sandbox_binding_name': 0x4b1fcff,
        'sandbox_set_binding': 0x4b1fdcb,
        'sandbox_reset_bindings': 0x4b1fd75,
        'sandbox_open_replay_folder': 0x4b23cee,
        'sandbox_scene_animation': 0x4b23fde,
        'sandbox_scene_wind': 0x4b23ff6,
        'sandbox_scene_wave': 0x4b2400e,
        'sandbox_scene_trees': 0x4b24026,
        'sandbox_notice_attach': 0x4b1ff6a,
        'sandbox_notice_detach': 0x4b1ffa9,
        'sandbox_project_markers': 0x4b20283,
        'sandbox_gun_marker': 0x4b2009c,
        'sandbox_blur_slider': 0x4b20c7b,
        'room_header_description': 0x4b2097d,
        'room_load_description': 0x4b208bc,
        'room_get_description': 0x4b20a1c,
        'sandbox_move': 0x4b20104,
        'sandbox_stop': 0x4b2020d,
    },
    '70a00be4cd1da6e12cfff6099aec2e12ebf4318bccc1b18233a9faf8db5c4f86': {
        'sandbox_tracer_update': 0x4b23ea0,
        'sandbox_tracer_position': 0x4b23f15,
        'sandbox_scene_shader_clock': 0x4b2405e,
        'sandbox_load_keyboard': 0x4b23b5b,
        'sandbox_save_keyboard': 0x4b23ba0,
        'boss_stock_panel': 0x4b22d5f,
        'boss_screen_root': 0x4b22d05,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203ec,
        'sandbox_graphics_page': 0x4b20b98,
        'sandbox_blur_material': 0x4b2489e,
        'sandbox_scene_graded_blit': 0x4b24add,
        'sandbox_scene_blit': 0x4b24a71,
        'sandbox_refresh_score': 0x4b1feeb,
        'sandbox_message': 0x4b240ed,
        'sandbox_reset': 0x4b2470a,
        'sandbox_frame': 0x4b1ffef,
        'sandbox_draw': 0x4b2044e,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23bcf,
        'sandbox_binding_caption': 0x4b1fd3a,
        'sandbox_binding_name': 0x4b1fcff,
        'sandbox_set_binding': 0x4b1fdcb,
        'sandbox_reset_bindings': 0x4b1fd75,
        'sandbox_open_replay_folder': 0x4b23d0e,
        'sandbox_scene_animation': 0x4b23ffe,
        'sandbox_scene_wind': 0x4b24016,
        'sandbox_scene_wave': 0x4b2402e,
        'sandbox_scene_trees': 0x4b24046,
        'sandbox_notice_attach': 0x4b1ff6a,
        'sandbox_notice_detach': 0x4b1ffa9,
        'sandbox_project_markers': 0x4b20283,
        'sandbox_gun_marker': 0x4b2009c,
        'sandbox_blur_slider': 0x4b20c7b,
        'room_header_description': 0x4b2097d,
        'room_load_description': 0x4b208bc,
        'room_get_description': 0x4b20a1c,
        'sandbox_move': 0x4b20104,
        'sandbox_stop': 0x4b2020d,
    },
    'ea59ad04772091ee8e54919d028977f567053909354884e996f8ce87aef3332f': {
        'sandbox_tracer_update': 0x4b23e88,
        'sandbox_tracer_position': 0x4b23efd,
        'sandbox_scene_shader_clock': 0x4b24046,
        'sandbox_load_keyboard': 0x4b23b43,
        'sandbox_save_keyboard': 0x4b23b88,
        'boss_stock_panel': 0x4b22d5f,
        'boss_screen_root': 0x4b22d05,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203ec,
        'sandbox_graphics_page': 0x4b20b98,
        'sandbox_blur_material': 0x4b24886,
        'sandbox_scene_graded_blit': 0x4b24ac5,
        'sandbox_scene_blit': 0x4b24a59,
        'sandbox_refresh_score': 0x4b1feeb,
        'sandbox_message': 0x4b240d5,
        'sandbox_reset': 0x4b246f2,
        'sandbox_frame': 0x4b1ffef,
        'sandbox_draw': 0x4b2044e,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23bb7,
        'sandbox_binding_caption': 0x4b1fd3a,
        'sandbox_binding_name': 0x4b1fcff,
        'sandbox_set_binding': 0x4b1fdcb,
        'sandbox_reset_bindings': 0x4b1fd75,
        'sandbox_open_replay_folder': 0x4b23cf6,
        'sandbox_scene_animation': 0x4b23fe6,
        'sandbox_scene_wind': 0x4b23ffe,
        'sandbox_scene_wave': 0x4b24016,
        'sandbox_scene_trees': 0x4b2402e,
        'sandbox_notice_attach': 0x4b1ff6a,
        'sandbox_notice_detach': 0x4b1ffa9,
        'sandbox_project_markers': 0x4b20283,
        'sandbox_gun_marker': 0x4b2009c,
        'sandbox_blur_slider': 0x4b20c7b,
        'room_header_description': 0x4b2097d,
        'room_load_description': 0x4b208bc,
        'room_get_description': 0x4b20a1c,
        'sandbox_move': 0x4b20104,
        'sandbox_stop': 0x4b2020d,
    },
    '9fad6cccad8c274b1561291f56e138f43350b7045a7e3f358270b06b64b0494a': {
        'sandbox_particle_update_queue': 0x4b242bb,
        'sandbox_tracer_update': 0x4b23f14,
        'sandbox_tracer_position': 0x4b23f89,
        'sandbox_scene_shader_clock': 0x4b24339,
        'sandbox_load_keyboard': 0x4b23bcf,
        'sandbox_save_keyboard': 0x4b23c14,
        'boss_stock_panel': 0x4b22d5f,
        'boss_screen_root': 0x4b22d05,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203f8,
        'sandbox_graphics_page': 0x4b20ba4,
        'sandbox_blur_material': 0x4b24b91,
        'sandbox_scene_graded_blit': 0x4b24dd0,
        'sandbox_scene_blit': 0x4b24d64,
        'sandbox_refresh_score': 0x4b1fef7,
        'sandbox_message': 0x4b243c8,
        'sandbox_reset': 0x4b249f1,
        'sandbox_frame': 0x4b1fffb,
        'sandbox_draw': 0x4b2045a,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23c43,
        'sandbox_binding_caption': 0x4b1fd46,
        'sandbox_binding_name': 0x4b1fd0b,
        'sandbox_set_binding': 0x4b1fdd7,
        'sandbox_reset_bindings': 0x4b1fd81,
        'sandbox_scene_particles': 0x4b240d2,
        'sandbox_open_replay_folder': 0x4b23d82,
        'sandbox_scene_animation': 0x4b24072,
        'sandbox_scene_wind': 0x4b2408a,
        'sandbox_scene_wave': 0x4b240a2,
        'sandbox_scene_trees': 0x4b240ba,
        'sandbox_notice_attach': 0x4b1ff76,
        'sandbox_notice_detach': 0x4b1ffb5,
        'sandbox_project_markers': 0x4b2028f,
        'sandbox_gun_marker': 0x4b200a8,
        'sandbox_blur_slider': 0x4b20c87,
        'room_header_description': 0x4b20989,
        'room_load_description': 0x4b208c8,
        'room_get_description': 0x4b20a28,
        'sandbox_move': 0x4b20110,
        'sandbox_stop': 0x4b20219,
        'sandbox_particle_lifetime': 0x4b22f25,
    },
    'd639bd4999ba62ef62aac68761a019eaa7197e8751a7fe6d7fd6932ba7bf507c': {
        'sandbox_particle_update_queue': 0x4b242bb,
        'sandbox_tracer_update': 0x4b23f14,
        'sandbox_tracer_position': 0x4b23f89,
        'sandbox_scene_shader_clock': 0x4b24339,
        'sandbox_load_keyboard': 0x4b23bcf,
        'sandbox_save_keyboard': 0x4b23c14,
        'boss_stock_panel': 0x4b22d5f,
        'boss_screen_root': 0x4b22d05,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20415,
        'sandbox_graphics_page': 0x4b20bc1,
        'sandbox_blur_material': 0x4b24b91,
        'sandbox_scene_graded_blit': 0x4b24dd0,
        'sandbox_scene_blit': 0x4b24d64,
        'sandbox_refresh_score': 0x4b1ff14,
        'sandbox_message': 0x4b243c8,
        'sandbox_reset': 0x4b249f1,
        'sandbox_frame': 0x4b20018,
        'sandbox_draw': 0x4b20477,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23c43,
        'sandbox_binding_caption': 0x4b1fd63,
        'sandbox_binding_name': 0x4b1fd28,
        'sandbox_set_binding': 0x4b1fdf4,
        'sandbox_reset_bindings': 0x4b1fd9e,
        'sandbox_scene_particles': 0x4b240d2,
        'sandbox_open_replay_folder': 0x4b23d82,
        'sandbox_scene_animation': 0x4b24072,
        'sandbox_scene_wind': 0x4b2408a,
        'sandbox_scene_wave': 0x4b240a2,
        'sandbox_scene_trees': 0x4b240ba,
        'sandbox_notice_attach': 0x4b1ff93,
        'sandbox_notice_detach': 0x4b1ffd2,
        'sandbox_project_markers': 0x4b202ac,
        'sandbox_gun_marker': 0x4b200c5,
        'sandbox_blur_slider': 0x4b20ca4,
        'room_header_description': 0x4b209a6,
        'room_load_description': 0x4b208e5,
        'room_get_description': 0x4b20a45,
        'sandbox_move': 0x4b2012d,
        'sandbox_stop': 0x4b20236,
        'sandbox_particle_lifetime': 0x4b22f25,
    },
    'b6d2a2f3fa047beab00fc97dcb2ab9524334f4d9716b8a2fa80f4d6fba167b39': {
        'sandbox_particle_update_queue': 0x4b242db,
        'sandbox_tracer_update': 0x4b23f34,
        'sandbox_tracer_position': 0x4b23fa9,
        'sandbox_scene_shader_clock': 0x4b24359,
        'sandbox_load_keyboard': 0x4b23bef,
        'sandbox_save_keyboard': 0x4b23c34,
        'boss_stock_panel': 0x4b22d6a,
        'boss_screen_root': 0x4b22d10,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20420,
        'sandbox_graphics_page': 0x4b20bcc,
        'sandbox_blur_material': 0x4b24be1,
        'sandbox_scene_graded_blit': 0x4b24e20,
        'sandbox_scene_blit': 0x4b24db4,
        'sandbox_refresh_score': 0x4b1ff1f,
        'sandbox_message': 0x4b243e8,
        'sandbox_reset': 0x4b24a41,
        'sandbox_frame': 0x4b20023,
        'sandbox_draw': 0x4b20482,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23c63,
        'sandbox_binding_caption': 0x4b1fd6e,
        'sandbox_binding_name': 0x4b1fd33,
        'sandbox_set_binding': 0x4b1fdff,
        'sandbox_reset_bindings': 0x4b1fda9,
        'sandbox_scene_particles': 0x4b240f2,
        'sandbox_open_replay_folder': 0x4b23da2,
        'sandbox_scene_animation': 0x4b24092,
        'sandbox_scene_wind': 0x4b240aa,
        'sandbox_scene_wave': 0x4b240c2,
        'sandbox_scene_trees': 0x4b240da,
        'sandbox_notice_attach': 0x4b1ff9e,
        'sandbox_notice_detach': 0x4b1ffdd,
        'sandbox_project_markers': 0x4b202b7,
        'sandbox_gun_marker': 0x4b200d0,
        'sandbox_blur_slider': 0x4b20caf,
        'room_header_description': 0x4b209b1,
        'room_load_description': 0x4b208f0,
        'room_get_description': 0x4b20a50,
        'sandbox_move': 0x4b20138,
        'sandbox_stop': 0x4b20241,
        'sandbox_particle_lifetime': 0x4b22f45,
    },
    'd27f01710bd265d9e3596e07052c2e5836ab0dfe9a5856012881c79afdc2a3e6': {
        'sandbox_particle_update_queue': 0x4b242db,
        'sandbox_tracer_update': 0x4b23f34,
        'sandbox_tracer_position': 0x4b23fa9,
        'sandbox_scene_shader_clock': 0x4b24359,
        'sandbox_load_keyboard': 0x4b23bef,
        'sandbox_save_keyboard': 0x4b23c34,
        'boss_stock_panel': 0x4b22d6a,
        'boss_screen_root': 0x4b22d10,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2042a,
        'sandbox_graphics_page': 0x4b20bd6,
        'sandbox_blur_material': 0x4b24be1,
        'sandbox_scene_graded_blit': 0x4b24e20,
        'sandbox_scene_blit': 0x4b24db4,
        'sandbox_refresh_score': 0x4b1ff29,
        'sandbox_message': 0x4b243e8,
        'sandbox_reset': 0x4b24a41,
        'sandbox_frame': 0x4b2002d,
        'sandbox_draw': 0x4b2048c,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23c63,
        'sandbox_binding_caption': 0x4b1fd78,
        'sandbox_binding_name': 0x4b1fd3d,
        'sandbox_set_binding': 0x4b1fe09,
        'sandbox_reset_bindings': 0x4b1fdb3,
        'sandbox_scene_particles': 0x4b240f2,
        'sandbox_open_replay_folder': 0x4b23da2,
        'sandbox_scene_animation': 0x4b24092,
        'sandbox_scene_wind': 0x4b240aa,
        'sandbox_scene_wave': 0x4b240c2,
        'sandbox_scene_trees': 0x4b240da,
        'sandbox_notice_attach': 0x4b1ffa8,
        'sandbox_notice_detach': 0x4b1ffe7,
        'sandbox_project_markers': 0x4b202c1,
        'sandbox_gun_marker': 0x4b200da,
        'sandbox_blur_slider': 0x4b20cb9,
        'room_header_description': 0x4b209bb,
        'room_load_description': 0x4b208fa,
        'room_get_description': 0x4b20a5a,
        'sandbox_move': 0x4b20142,
        'sandbox_stop': 0x4b2024b,
        'sandbox_particle_lifetime': 0x4b22f45,
    },
    '1d2821be53d48e38cd6d7043a4b8427d8015354011856a9305662f46f47d85b5': {
        'sandbox_particle_update_queue': 0x4b242db,
        'sandbox_tracer_update': 0x4b23f34,
        'sandbox_tracer_position': 0x4b23fa9,
        'sandbox_scene_shader_clock': 0x4b24359,
        'sandbox_load_keyboard': 0x4b23bef,
        'sandbox_save_keyboard': 0x4b23c34,
        'boss_stock_panel': 0x4b22d6a,
        'boss_screen_root': 0x4b22d10,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203c2,
        'sandbox_graphics_page': 0x4b20b6e,
        'sandbox_blur_material': 0x4b24c86,
        'sandbox_scene_graded_blit': 0x4b24ec5,
        'sandbox_scene_blit': 0x4b24e59,
        'sandbox_refresh_score': 0x4b1ff29,
        'sandbox_message': 0x4b243e8,
        'sandbox_reset': 0x4b24a4f,
        'sandbox_frame': 0x4b2002d,
        'sandbox_draw': 0x4b20424,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23c63,
        'sandbox_binding_caption': 0x4b1fd78,
        'sandbox_binding_name': 0x4b1fd3d,
        'sandbox_set_binding': 0x4b1fe09,
        'sandbox_reset_bindings': 0x4b1fdb3,
        'sandbox_scene_particles': 0x4b240f2,
        'sandbox_open_replay_folder': 0x4b23da2,
        'sandbox_scene_animation': 0x4b24092,
        'sandbox_scene_wind': 0x4b240aa,
        'sandbox_scene_wave': 0x4b240c2,
        'sandbox_scene_trees': 0x4b240da,
        'sandbox_notice_attach': 0x4b1ffa8,
        'sandbox_notice_detach': 0x4b1ffe7,
        'sandbox_project_markers': 0x4b20259,
        'sandbox_gun_marker': 0x4b24bef,
        'sandbox_blur_slider': 0x4b20c51,
        'room_header_description': 0x4b20953,
        'room_load_description': 0x4b20892,
        'room_get_description': 0x4b209f2,
        'sandbox_move': 0x4b200da,
        'sandbox_stop': 0x4b201e3,
        'sandbox_particle_lifetime': 0x4b22f45,
    },
    '2b2dee319d20bbad7a33ab3b1d77c26837b6615524d1c9db1cabb620bb022143': {
        'sandbox_particle_update_queue': 0x4b242db,
        'sandbox_tracer_update': 0x4b23f34,
        'sandbox_tracer_position': 0x4b23fa9,
        'sandbox_scene_shader_clock': 0x4b24359,
        'sandbox_load_keyboard': 0x4b23bef,
        'sandbox_save_keyboard': 0x4b23c34,
        'boss_stock_panel': 0x4b22d6a,
        'boss_screen_root': 0x4b22d10,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203c8,
        'sandbox_graphics_page': 0x4b20b74,
        'sandbox_blur_material': 0x4b24da8,
        'sandbox_scene_graded_blit': 0x4b24fe7,
        'sandbox_scene_blit': 0x4b24f7b,
        'sandbox_refresh_score': 0x4b1ff2f,
        'sandbox_message': 0x4b243e8,
        'sandbox_reset': 0x4b24a4f,
        'sandbox_frame': 0x4b20033,
        'sandbox_compute_marker': 0x4b24d17,
        'sandbox_draw': 0x4b2042a,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23c63,
        'sandbox_binding_caption': 0x4b1fd7e,
        'sandbox_binding_name': 0x4b1fd43,
        'sandbox_set_binding': 0x4b1fe0f,
        'sandbox_reset_bindings': 0x4b1fdb9,
        'sandbox_scene_particles': 0x4b240f2,
        'sandbox_open_replay_folder': 0x4b23da2,
        'sandbox_scene_animation': 0x4b24092,
        'sandbox_scene_wind': 0x4b240aa,
        'sandbox_scene_wave': 0x4b240c2,
        'sandbox_scene_trees': 0x4b240da,
        'sandbox_notice_attach': 0x4b1ffae,
        'sandbox_notice_detach': 0x4b1ffed,
        'sandbox_project_markers': 0x4b2025f,
        'sandbox_gun_marker': 0x4b24bf5,
        'sandbox_blur_slider': 0x4b20c57,
        'room_header_description': 0x4b20959,
        'room_load_description': 0x4b20898,
        'room_get_description': 0x4b209f8,
        'sandbox_move': 0x4b200e0,
        'sandbox_stop': 0x4b201e9,
        'sandbox_particle_lifetime': 0x4b22f45,
    },
    '947b7818e62bd00c36062c4c0ca2164bce8fb5698525e78960d25ca48dbac910': {
        'sandbox_particle_update_queue': 0x4b2440e,
        'sandbox_tracer_update': 0x4b24067,
        'sandbox_tracer_position': 0x4b240dc,
        'sandbox_scene_shader_clock': 0x4b2448c,
        'sandbox_load_keyboard': 0x4b23d22,
        'sandbox_save_keyboard': 0x4b23d67,
        'boss_stock_panel': 0x4b22d6a,
        'boss_screen_root': 0x4b22d10,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203c8,
        'sandbox_graphics_page': 0x4b20b74,
        'sandbox_blur_material': 0x4b25106,
        'sandbox_scene_graded_blit': 0x4b25345,
        'sandbox_scene_blit': 0x4b252d9,
        'sandbox_refresh_score': 0x4b1ff2f,
        'sandbox_message': 0x4b2451b,
        'sandbox_reset': 0x4b24b82,
        'sandbox_frame': 0x4b20033,
        'sandbox_compute_marker': 0x4b24f6e,
        'sandbox_draw': 0x4b2042a,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23d96,
        'sandbox_binding_caption': 0x4b1fd7e,
        'sandbox_binding_name': 0x4b1fd43,
        'sandbox_set_binding': 0x4b1fe0f,
        'sandbox_reset_bindings': 0x4b1fdb9,
        'sandbox_scene_particles': 0x4b24225,
        'sandbox_open_replay_folder': 0x4b23ed5,
        'sandbox_scene_animation': 0x4b241c5,
        'sandbox_scene_wind': 0x4b241dd,
        'sandbox_scene_wave': 0x4b241f5,
        'sandbox_scene_trees': 0x4b2420d,
        'sandbox_notice_attach': 0x4b1ffae,
        'sandbox_notice_detach': 0x4b1ffed,
        'sandbox_project_markers': 0x4b2025f,
        'sandbox_gun_marker': 0x4b24d28,
        'sandbox_blur_slider': 0x4b20c57,
        'room_header_description': 0x4b20959,
        'room_load_description': 0x4b20898,
        'room_get_description': 0x4b209f8,
        'sandbox_move': 0x4b200e0,
        'sandbox_stop': 0x4b201e9,
        'sandbox_particle_lifetime': 0x4b22f45,
        'sandbox_spread_ring': 0x4b22f7b,
    },
    '1bf4431d6bfb2843195f28638035a9b44f670e9ab1df8562bdf8a5e6d43f0063': {
        'sandbox_particle_update_queue': 0x4b2440e,
        'sandbox_tracer_update': 0x4b24067,
        'sandbox_tracer_position': 0x4b240dc,
        'sandbox_scene_shader_clock': 0x4b2448c,
        'sandbox_load_keyboard': 0x4b23d22,
        'sandbox_save_keyboard': 0x4b23d67,
        'boss_stock_panel': 0x4b22d6a,
        'boss_screen_root': 0x4b22d10,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203c8,
        'sandbox_graphics_page': 0x4b20b74,
        'sandbox_blur_material': 0x4b25106,
        'sandbox_scene_graded_blit': 0x4b25345,
        'sandbox_scene_blit': 0x4b252d9,
        'sandbox_refresh_score': 0x4b1ff2f,
        'sandbox_message': 0x4b2451b,
        'sandbox_reset': 0x4b24b82,
        'sandbox_frame': 0x4b20033,
        'sandbox_compute_marker': 0x4b24f6e,
        'sandbox_draw': 0x4b2042a,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23d96,
        'sandbox_binding_caption': 0x4b1fd7e,
        'sandbox_binding_name': 0x4b1fd43,
        'sandbox_set_binding': 0x4b1fe0f,
        'sandbox_reset_bindings': 0x4b1fdb9,
        'sandbox_scene_particles': 0x4b24225,
        'sandbox_open_replay_folder': 0x4b23ed5,
        'sandbox_scene_animation': 0x4b241c5,
        'sandbox_scene_wind': 0x4b241dd,
        'sandbox_scene_wave': 0x4b241f5,
        'sandbox_scene_trees': 0x4b2420d,
        'sandbox_notice_attach': 0x4b1ffae,
        'sandbox_notice_detach': 0x4b1ffed,
        'sandbox_project_markers': 0x4b2025f,
        'sandbox_gun_marker': 0x4b24d28,
        'sandbox_blur_slider': 0x4b20c57,
        'room_header_description': 0x4b20959,
        'room_load_description': 0x4b20898,
        'room_get_description': 0x4b209f8,
        'sandbox_move': 0x4b200e0,
        'sandbox_stop': 0x4b201e9,
        'sandbox_particle_lifetime': 0x4b22f45,
        'sandbox_spread_ring': 0x4b22f7b,
    },
    'd60c490960c7d3249b5795714374dc90d111abac91d8f60fdb43b566fc422335': {
        'sandbox_particle_update_queue': 0x4b244c2,
        'sandbox_tracer_update': 0x4b2411b,
        'sandbox_tracer_position': 0x4b24190,
        'sandbox_scene_shader_clock': 0x4b24540,
        'sandbox_load_keyboard': 0x4b23d22,
        'sandbox_save_keyboard': 0x4b23d67,
        'boss_stock_panel': 0x4b22d6a,
        'boss_screen_root': 0x4b22d10,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b203c8,
        'sandbox_graphics_page': 0x4b20b74,
        'sandbox_blur_material': 0x4b251ba,
        'sandbox_scene_graded_blit': 0x4b253f9,
        'sandbox_scene_blit': 0x4b2538d,
        'sandbox_refresh_score': 0x4b1ff2f,
        'sandbox_message': 0x4b245cf,
        'sandbox_reset': 0x4b24c36,
        'sandbox_frame': 0x4b20033,
        'sandbox_compute_marker': 0x4b25022,
        'sandbox_draw': 0x4b2042a,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b23e4a,
        'sandbox_binding_caption': 0x4b1fd7e,
        'sandbox_binding_name': 0x4b1fd43,
        'sandbox_set_binding': 0x4b1fe0f,
        'sandbox_reset_bindings': 0x4b1fdb9,
        'sandbox_controls_version': 0x4b23de5,
        'sandbox_migrate_controls': 0x4b23d96,
        'sandbox_scene_particles': 0x4b242d9,
        'sandbox_open_replay_folder': 0x4b23f89,
        'sandbox_scene_animation': 0x4b24279,
        'sandbox_scene_wind': 0x4b24291,
        'sandbox_scene_wave': 0x4b242a9,
        'sandbox_scene_trees': 0x4b242c1,
        'sandbox_notice_attach': 0x4b1ffae,
        'sandbox_notice_detach': 0x4b1ffed,
        'sandbox_project_markers': 0x4b2025f,
        'sandbox_gun_marker': 0x4b24ddc,
        'sandbox_blur_slider': 0x4b20c57,
        'room_header_description': 0x4b20959,
        'room_load_description': 0x4b20898,
        'room_get_description': 0x4b209f8,
        'sandbox_move': 0x4b200e0,
        'sandbox_stop': 0x4b201e9,
        'sandbox_particle_lifetime': 0x4b22f45,
        'sandbox_spread_ring': 0x4b22f7b,
    },
    'bc2ee600217ba0d9117ca6c2d56c736bb68c45b3d0f3d800aa992a89a39cded8': {
        'sandbox_particle_update_queue': 0x4b24882,
        'sandbox_tracer_update': 0x4b244db,
        'sandbox_tracer_position': 0x4b24550,
        'sandbox_scene_shader_clock': 0x4b24900,
        'sandbox_load_keyboard': 0x4b240e2,
        'sandbox_save_keyboard': 0x4b24127,
        'boss_stock_panel': 0x4b22d6a,
        'boss_screen_root': 0x4b22d10,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20407,
        'sandbox_graphics_page': 0x4b20bb3,
        'sandbox_blur_material': 0x4b25587,
        'sandbox_scene_graded_blit': 0x4b257c6,
        'sandbox_scene_blit': 0x4b2575a,
        'sandbox_refresh_score': 0x4b1ff6e,
        'sandbox_message': 0x4b2498f,
        'sandbox_reset': 0x4b25003,
        'sandbox_frame': 0x4b20072,
        'sandbox_compute_marker': 0x4b253ef,
        'sandbox_draw': 0x4b20469,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b2420a,
        'sandbox_binding_caption': 0x4b1fdbd,
        'sandbox_binding_name': 0x4b1fd82,
        'sandbox_set_binding': 0x4b1fe4e,
        'sandbox_reset_bindings': 0x4b1fdf8,
        'sandbox_controls_version': 0x4b241a5,
        'sandbox_migrate_controls': 0x4b24156,
        'sandbox_scene_particles': 0x4b24699,
        'sandbox_open_replay_folder': 0x4b24349,
        'sandbox_scene_animation': 0x4b24639,
        'sandbox_scene_wind': 0x4b24651,
        'sandbox_scene_wave': 0x4b24669,
        'sandbox_scene_trees': 0x4b24681,
        'sandbox_notice_attach': 0x4b1ffed,
        'sandbox_notice_detach': 0x4b2002c,
        'sandbox_project_markers': 0x4b2029e,
        'sandbox_gun_marker': 0x4b251a9,
        'sandbox_blur_slider': 0x4b20c96,
        'room_header_description': 0x4b20998,
        'room_load_description': 0x4b208d7,
        'room_get_description': 0x4b20a37,
        'sandbox_move': 0x4b2011f,
        'sandbox_stop': 0x4b20228,
        'sandbox_particle_lifetime': 0x4b23305,
        'sandbox_spread_ring': 0x4b2333b,
    },
    '522e741af622f4dd23670dc7300fd2169d79a61cf202147c9072b73feccf2980': {
        'sandbox_particle_update_queue': 0x4b2590c,
        'sandbox_tracer_update': 0x4b25565,
        'sandbox_tracer_position': 0x4b255da,
        'sandbox_scene_shader_clock': 0x4b2598a,
        'sandbox_load_keyboard': 0x4b2516c,
        'sandbox_save_keyboard': 0x4b251b1,
        'boss_stock_panel': 0x4b23930,
        'boss_screen_root': 0x4b238d6,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2039e,
        'sandbox_graphics_page': 0x4b20b61,
        'sandbox_blur_material': 0x4b2664a,
        'sandbox_scene_graded_blit': 0x4b26889,
        'sandbox_scene_blit': 0x4b2681d,
        'sandbox_refresh_score': 0x4b1ff05,
        'sandbox_message': 0x4b25a19,
        'sandbox_reset': 0x4b260b4,
        'sandbox_frame': 0x4b20009,
        'sandbox_compute_marker': 0x4b264b2,
        'sandbox_draw': 0x4b20400,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b25294,
        'sandbox_binding_caption': 0x4b1fd54,
        'sandbox_binding_name': 0x4b1fd19,
        'sandbox_set_binding': 0x4b1fde5,
        'sandbox_reset_bindings': 0x4b1fd8f,
        'sandbox_controls_version': 0x4b2522f,
        'sandbox_migrate_controls': 0x4b251e0,
        'sandbox_scene_particles': 0x4b25723,
        'sandbox_open_replay_folder': 0x4b253d3,
        'sandbox_scene_animation': 0x4b256c3,
        'sandbox_scene_wind': 0x4b256db,
        'sandbox_scene_wave': 0x4b256f3,
        'sandbox_scene_trees': 0x4b2570b,
        'sandbox_notice_attach': 0x4b1ff84,
        'sandbox_notice_detach': 0x4b1ffc3,
        'sandbox_project_markers': 0x4b20235,
        'sandbox_gun_marker': 0x4b2626c,
        'sandbox_blur_slider': 0x4b20c44,
        'room_header_description': 0x4b20946,
        'room_load_description': 0x4b20885,
        'room_get_description': 0x4b209e5,
        'sandbox_move': 0x4b200b6,
        'sandbox_stop': 0x4b201bf,
        'sandbox_particle_lifetime': 0x4b24165,
        'sandbox_spread_ring': 0x4b2419b,
    },
    '79671c0237466c225ef4d550c7c5059bcc7fc715c7ce52d8eca3911c9fcbaaab': {
        'sandbox_particle_update_queue': 0x4b25a34,
        'sandbox_tracer_update': 0x4b2568d,
        'sandbox_tracer_position': 0x4b25702,
        'sandbox_scene_shader_clock': 0x4b25ab2,
        'sandbox_load_keyboard': 0x4b25294,
        'sandbox_save_keyboard': 0x4b252d9,
        'boss_stock_panel': 0x4b23a13,
        'boss_screen_root': 0x4b239b9,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2039e,
        'sandbox_graphics_page': 0x4b20b61,
        'sandbox_blur_material': 0x4b26778,
        'sandbox_scene_graded_blit': 0x4b269b7,
        'sandbox_scene_blit': 0x4b2694b,
        'sandbox_refresh_score': 0x4b1ff05,
        'sandbox_message': 0x4b25b41,
        'sandbox_reset': 0x4b261e2,
        'sandbox_frame': 0x4b20009,
        'sandbox_compute_marker': 0x4b265e0,
        'sandbox_draw': 0x4b20400,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b253bc,
        'sandbox_binding_caption': 0x4b1fd54,
        'sandbox_binding_name': 0x4b1fd19,
        'sandbox_set_binding': 0x4b1fde5,
        'sandbox_reset_bindings': 0x4b1fd8f,
        'sandbox_controls_version': 0x4b25357,
        'sandbox_migrate_controls': 0x4b25308,
        'sandbox_scene_particles': 0x4b2584b,
        'sandbox_open_replay_folder': 0x4b254fb,
        'sandbox_scene_animation': 0x4b257eb,
        'sandbox_scene_wind': 0x4b25803,
        'sandbox_scene_wave': 0x4b2581b,
        'sandbox_scene_trees': 0x4b25833,
        'sandbox_notice_attach': 0x4b1ff84,
        'sandbox_notice_detach': 0x4b1ffc3,
        'sandbox_project_markers': 0x4b20235,
        'sandbox_gun_marker': 0x4b2639a,
        'sandbox_blur_slider': 0x4b20c44,
        'room_header_description': 0x4b20946,
        'room_load_description': 0x4b20885,
        'room_get_description': 0x4b209e5,
        'sandbox_move': 0x4b200b6,
        'sandbox_stop': 0x4b201bf,
        'sandbox_particle_lifetime': 0x4b24245,
        'sandbox_spread_ring': 0x4b2427b,
    },
    '5553bc8b38ec63670848b1cde9c9e8c933c114b1f18f9d5ba882f124712b4604': {
        'sandbox_particle_update_queue': 0x4b25b42,
        'sandbox_tracer_update': 0x4b2579b,
        'sandbox_tracer_position': 0x4b25810,
        'sandbox_scene_shader_clock': 0x4b25bc0,
        'sandbox_load_keyboard': 0x4b253a2,
        'sandbox_save_keyboard': 0x4b253e7,
        'boss_stock_panel': 0x4b23d8c,
        'boss_screen_root': 0x4b23d32,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20392,
        'sandbox_graphics_page': 0x4b20b47,
        'sandbox_blur_material': 0x4b268e0,
        'sandbox_scene_graded_blit': 0x4b26b1f,
        'sandbox_scene_blit': 0x4b26ab3,
        'sandbox_refresh_score': 0x4b1fef9,
        'sandbox_message': 0x4b25c4f,
        'sandbox_reset': 0x4b26356,
        'sandbox_frame': 0x4b1fffd,
        'sandbox_compute_marker': 0x4b26748,
        'sandbox_draw': 0x4b203f4,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b254ca,
        'sandbox_binding_caption': 0x4b1fd48,
        'sandbox_binding_name': 0x4b1fd0d,
        'sandbox_set_binding': 0x4b1fdd9,
        'sandbox_reset_bindings': 0x4b1fd83,
        'sandbox_controls_version': 0x4b25465,
        'sandbox_migrate_controls': 0x4b25416,
        'sandbox_scene_particles': 0x4b25959,
        'sandbox_open_replay_folder': 0x4b25609,
        'sandbox_scene_animation': 0x4b258f9,
        'sandbox_scene_wind': 0x4b25911,
        'sandbox_scene_wave': 0x4b25929,
        'sandbox_scene_trees': 0x4b25941,
        'sandbox_notice_attach': 0x4b1ff78,
        'sandbox_notice_detach': 0x4b1ffb7,
        'sandbox_project_markers': 0x4b20229,
        'sandbox_gun_marker': 0x4b26502,
        'sandbox_blur_slider': 0x4b20c2a,
        'room_header_description': 0x4b2092c,
        'room_load_description': 0x4b2086b,
        'room_get_description': 0x4b209cb,
        'sandbox_move': 0x4b200aa,
        'sandbox_stop': 0x4b201b3,
        'sandbox_particle_lifetime': 0x4b245c5,
        'sandbox_spread_ring': 0x4b245fb,
    },
    '5c3a758bf4e191c63205ab3ffda6e28808db6de75bc49883048091b6b76e7a01': {
        'sandbox_particle_update_queue': 0x4b25bc2,
        'sandbox_tracer_update': 0x4b2581b,
        'sandbox_tracer_position': 0x4b25890,
        'sandbox_scene_shader_clock': 0x4b25c40,
        'sandbox_load_keyboard': 0x4b25422,
        'sandbox_save_keyboard': 0x4b25467,
        'boss_stock_panel': 0x4b23e22,
        'boss_screen_root': 0x4b23dc8,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20392,
        'sandbox_graphics_page': 0x4b20b47,
        'sandbox_blur_material': 0x4b26960,
        'sandbox_scene_graded_blit': 0x4b26b9f,
        'sandbox_scene_blit': 0x4b26b33,
        'sandbox_refresh_score': 0x4b1fef9,
        'sandbox_message': 0x4b25ccf,
        'sandbox_reset': 0x4b263d6,
        'sandbox_frame': 0x4b1fffd,
        'sandbox_compute_marker': 0x4b267c8,
        'sandbox_draw': 0x4b203f4,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b2554a,
        'sandbox_binding_caption': 0x4b1fd48,
        'sandbox_binding_name': 0x4b1fd0d,
        'sandbox_set_binding': 0x4b1fdd9,
        'sandbox_reset_bindings': 0x4b1fd83,
        'sandbox_controls_version': 0x4b254e5,
        'sandbox_migrate_controls': 0x4b25496,
        'sandbox_scene_particles': 0x4b259d9,
        'sandbox_open_replay_folder': 0x4b25689,
        'sandbox_scene_animation': 0x4b25979,
        'sandbox_scene_wind': 0x4b25991,
        'sandbox_scene_wave': 0x4b259a9,
        'sandbox_scene_trees': 0x4b259c1,
        'sandbox_notice_attach': 0x4b1ff78,
        'sandbox_notice_detach': 0x4b1ffb7,
        'sandbox_project_markers': 0x4b20229,
        'sandbox_gun_marker': 0x4b26582,
        'sandbox_blur_slider': 0x4b20c2a,
        'room_header_description': 0x4b2092c,
        'room_load_description': 0x4b2086b,
        'room_get_description': 0x4b209cb,
        'sandbox_move': 0x4b200aa,
        'sandbox_stop': 0x4b201b3,
        'sandbox_particle_lifetime': 0x4b24645,
        'sandbox_spread_ring': 0x4b2467b,
    },
    'ceb3eb7fbfdde837df4e054c3cb8d905f15dd33c7967ff8d18bee23f855a9732': {
        'sandbox_particle_update_queue': 0x4b25d42,
        'sandbox_tracer_update': 0x4b2599b,
        'sandbox_tracer_position': 0x4b25a10,
        'sandbox_scene_shader_clock': 0x4b25dc0,
        'sandbox_load_keyboard': 0x4b255a2,
        'sandbox_save_keyboard': 0x4b255e7,
        'boss_stock_panel': 0x4b23f61,
        'boss_screen_root': 0x4b23f07,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20392,
        'sandbox_graphics_page': 0x4b20b47,
        'sandbox_blur_material': 0x4b26b06,
        'sandbox_scene_graded_blit': 0x4b26d45,
        'sandbox_scene_blit': 0x4b26cd9,
        'sandbox_refresh_score': 0x4b1fef9,
        'sandbox_message': 0x4b25e4f,
        'sandbox_reset': 0x4b2657c,
        'sandbox_frame': 0x4b1fffd,
        'sandbox_compute_marker': 0x4b2696e,
        'sandbox_draw': 0x4b203f4,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b256ca,
        'sandbox_binding_caption': 0x4b1fd48,
        'sandbox_binding_name': 0x4b1fd0d,
        'sandbox_set_binding': 0x4b1fdd9,
        'sandbox_reset_bindings': 0x4b1fd83,
        'sandbox_controls_version': 0x4b25665,
        'sandbox_migrate_controls': 0x4b25616,
        'sandbox_scene_particles': 0x4b25b59,
        'sandbox_open_replay_folder': 0x4b25809,
        'sandbox_scene_animation': 0x4b25af9,
        'sandbox_scene_wind': 0x4b25b11,
        'sandbox_scene_wave': 0x4b25b29,
        'sandbox_scene_trees': 0x4b25b41,
        'sandbox_notice_attach': 0x4b1ff78,
        'sandbox_notice_detach': 0x4b1ffb7,
        'sandbox_project_markers': 0x4b20229,
        'sandbox_gun_marker': 0x4b26728,
        'sandbox_blur_slider': 0x4b20c2a,
        'room_header_description': 0x4b2092c,
        'room_load_description': 0x4b2086b,
        'room_get_description': 0x4b209cb,
        'sandbox_move': 0x4b200aa,
        'sandbox_stop': 0x4b201b3,
        'sandbox_particle_lifetime': 0x4b247c5,
        'sandbox_spread_ring': 0x4b247fb,
    },
    'c1a1db9502f56394adcc6e96fea88e5df035862862f338203808c3c9b39c4995': {
        'sandbox_particle_update_queue': 0x4b25dc2,
        'sandbox_tracer_update': 0x4b25a1b,
        'sandbox_tracer_position': 0x4b25a90,
        'sandbox_scene_shader_clock': 0x4b25e40,
        'sandbox_load_keyboard': 0x4b25622,
        'sandbox_save_keyboard': 0x4b25667,
        'boss_stock_panel': 0x4b23f9b,
        'boss_screen_root': 0x4b23f41,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20392,
        'sandbox_graphics_page': 0x4b20b47,
        'sandbox_blur_material': 0x4b26bb7,
        'sandbox_scene_graded_blit': 0x4b26df6,
        'sandbox_scene_blit': 0x4b26d8a,
        'sandbox_refresh_score': 0x4b1fef9,
        'sandbox_message': 0x4b25ecf,
        'sandbox_reset': 0x4b2662d,
        'sandbox_frame': 0x4b1fffd,
        'sandbox_compute_marker': 0x4b26a1f,
        'sandbox_draw': 0x4b203f4,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b2574a,
        'sandbox_binding_caption': 0x4b1fd48,
        'sandbox_binding_name': 0x4b1fd0d,
        'sandbox_set_binding': 0x4b1fdd9,
        'sandbox_reset_bindings': 0x4b1fd83,
        'sandbox_controls_version': 0x4b256e5,
        'sandbox_migrate_controls': 0x4b25696,
        'sandbox_scene_particles': 0x4b25bd9,
        'sandbox_open_replay_folder': 0x4b25889,
        'sandbox_scene_animation': 0x4b25b79,
        'sandbox_scene_wind': 0x4b25b91,
        'sandbox_scene_wave': 0x4b25ba9,
        'sandbox_scene_trees': 0x4b25bc1,
        'sandbox_notice_attach': 0x4b1ff78,
        'sandbox_notice_detach': 0x4b1ffb7,
        'sandbox_project_markers': 0x4b20229,
        'sandbox_gun_marker': 0x4b267d9,
        'sandbox_blur_slider': 0x4b20c2a,
        'room_header_description': 0x4b2092c,
        'room_load_description': 0x4b2086b,
        'room_get_description': 0x4b209cb,
        'sandbox_move': 0x4b200aa,
        'sandbox_stop': 0x4b201b3,
        'sandbox_particle_lifetime': 0x4b24845,
        'sandbox_spread_ring': 0x4b2487b,
    },
    '305a19dd34bd8240800240d158de6db19e5da933f74d4195bf04a87ab03bee5a': {
        'sandbox_particle_update_queue': 0x4b25de2,
        'sandbox_tracer_update': 0x4b25a3b,
        'sandbox_tracer_position': 0x4b25ab0,
        'sandbox_scene_shader_clock': 0x4b25e60,
        'sandbox_load_keyboard': 0x4b25642,
        'sandbox_save_keyboard': 0x4b25687,
        'boss_stock_panel': 0x4b23fba,
        'boss_screen_root': 0x4b23f60,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20392,
        'sandbox_graphics_page': 0x4b20b47,
        'sandbox_blur_material': 0x4b26d33,
        'sandbox_scene_graded_blit': 0x4b26f72,
        'sandbox_scene_blit': 0x4b26f06,
        'sandbox_refresh_score': 0x4b1fef9,
        'sandbox_message': 0x4b25eef,
        'sandbox_reset': 0x4b267a3,
        'sandbox_frame': 0x4b1fffd,
        'sandbox_compute_marker': 0x4b26b9b,
        'sandbox_draw': 0x4b203f4,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b2576a,
        'sandbox_binding_caption': 0x4b1fd48,
        'sandbox_binding_name': 0x4b1fd0d,
        'sandbox_set_binding': 0x4b1fdd9,
        'sandbox_reset_bindings': 0x4b1fd83,
        'sandbox_controls_version': 0x4b25705,
        'sandbox_migrate_controls': 0x4b256b6,
        'sandbox_scene_particles': 0x4b25bf9,
        'sandbox_open_replay_folder': 0x4b258a9,
        'sandbox_scene_animation': 0x4b25b99,
        'sandbox_scene_wind': 0x4b25bb1,
        'sandbox_scene_wave': 0x4b25bc9,
        'sandbox_scene_trees': 0x4b25be1,
        'sandbox_notice_attach': 0x4b1ff78,
        'sandbox_notice_detach': 0x4b1ffb7,
        'sandbox_project_markers': 0x4b20229,
        'sandbox_gun_marker': 0x4b26955,
        'sandbox_blur_slider': 0x4b20c2a,
        'room_header_description': 0x4b2092c,
        'room_load_description': 0x4b2086b,
        'room_get_description': 0x4b209cb,
        'sandbox_move': 0x4b200aa,
        'sandbox_stop': 0x4b201b3,
        'sandbox_particle_lifetime': 0x4b24865,
        'sandbox_spread_ring': 0x4b2489b,
    },
    'd492d70d207bf5324b62929d5a9168f9ad6345157203959b4df8733b494e9cca': {
        'sandbox_particle_update_queue': 0x4b25f10,
        'sandbox_tracer_update': 0x4b25b69,
        'sandbox_tracer_position': 0x4b25bde,
        'sandbox_scene_shader_clock': 0x4b25f8e,
        'sandbox_load_keyboard': 0x4b25770,
        'sandbox_save_keyboard': 0x4b257b5,
        'boss_stock_panel': 0x4b23fe8,
        'boss_screen_root': 0x4b23f8e,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20589,
        'sandbox_graphics_page': 0x4b20d3e,
        'sandbox_blur_material': 0x4b26e50,
        'sandbox_scene_graded_blit': 0x4b2708f,
        'sandbox_scene_blit': 0x4b27023,
        'sandbox_refresh_score': 0x4b200f0,
        'sandbox_message': 0x4b2601d,
        'sandbox_reset': 0x4b268b5,
        'sandbox_frame': 0x4b201f4,
        'sandbox_compute_marker': 0x4b26cb8,
        'sandbox_draw': 0x4b205eb,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b25898,
        'sandbox_binding_caption': 0x4b1ff3f,
        'sandbox_binding_name': 0x4b1ff04,
        'sandbox_set_binding': 0x4b1ffd0,
        'sandbox_reset_bindings': 0x4b1ff7a,
        'sandbox_controls_version': 0x4b25833,
        'sandbox_migrate_controls': 0x4b257e4,
        'sandbox_scene_particles': 0x4b25d27,
        'sandbox_open_replay_folder': 0x4b259d7,
        'sandbox_scene_animation': 0x4b25cc7,
        'sandbox_scene_wind': 0x4b25cdf,
        'sandbox_scene_wave': 0x4b25cf7,
        'sandbox_scene_trees': 0x4b25d0f,
        'sandbox_notice_attach': 0x4b2016f,
        'sandbox_notice_detach': 0x4b201ae,
        'sandbox_project_markers': 0x4b20420,
        'sandbox_gun_marker': 0x4b26a72,
        'sandbox_blur_slider': 0x4b20e21,
        'room_header_description': 0x4b20b23,
        'room_load_description': 0x4b20a62,
        'room_get_description': 0x4b20bc2,
        'sandbox_move': 0x4b202a1,
        'sandbox_stop': 0x4b203aa,
        'sandbox_particle_lifetime': 0x4b24885,
        'sandbox_spread_ring': 0x4b248bb,
    },
    'e5a1dec215f16e5192a5d4644513d4b17feaf0052e04362e0065cea1388d5eb0': {
        'sandbox_particle_update_queue': 0x4b25f34,
        'sandbox_tracer_update': 0x4b25b8d,
        'sandbox_tracer_position': 0x4b25c02,
        'sandbox_scene_shader_clock': 0x4b25fb2,
        'sandbox_load_keyboard': 0x4b25794,
        'sandbox_save_keyboard': 0x4b257d9,
        'boss_stock_panel': 0x4b23fe8,
        'boss_screen_root': 0x4b23f8e,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20588,
        'sandbox_graphics_page': 0x4b20d3d,
        'sandbox_blur_material': 0x4b26e74,
        'sandbox_scene_graded_blit': 0x4b270b3,
        'sandbox_scene_blit': 0x4b27047,
        'sandbox_refresh_score': 0x4b200ef,
        'sandbox_message': 0x4b26041,
        'sandbox_reset': 0x4b268d9,
        'sandbox_frame': 0x4b201f3,
        'sandbox_compute_marker': 0x4b26cdc,
        'sandbox_draw': 0x4b205ea,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b258bc,
        'sandbox_binding_caption': 0x4b1ff3e,
        'sandbox_binding_name': 0x4b1ff03,
        'sandbox_set_binding': 0x4b1ffcf,
        'sandbox_reset_bindings': 0x4b1ff79,
        'sandbox_controls_version': 0x4b25857,
        'sandbox_migrate_controls': 0x4b25808,
        'sandbox_scene_particles': 0x4b25d4b,
        'sandbox_open_replay_folder': 0x4b259fb,
        'sandbox_scene_animation': 0x4b25ceb,
        'sandbox_scene_wind': 0x4b25d03,
        'sandbox_scene_wave': 0x4b25d1b,
        'sandbox_scene_trees': 0x4b25d33,
        'sandbox_notice_attach': 0x4b2016e,
        'sandbox_notice_detach': 0x4b201ad,
        'sandbox_project_markers': 0x4b2041f,
        'sandbox_gun_marker': 0x4b26a96,
        'sandbox_blur_slider': 0x4b20e20,
        'room_header_description': 0x4b20b22,
        'room_load_description': 0x4b20a61,
        'room_get_description': 0x4b20bc1,
        'sandbox_move': 0x4b202a0,
        'sandbox_stop': 0x4b203a9,
        'sandbox_particle_lifetime': 0x4b24885,
        'sandbox_spread_ring': 0x4b248bb,
    },
    '6bd237342afab27d8e8858c11050bcfe6a1b28efa53f49727c927c0c199cf40d': {
        'sandbox_particle_update_queue': 0x4b26194,
        'sandbox_tracer_update': 0x4b25ded,
        'sandbox_tracer_position': 0x4b25e62,
        'sandbox_scene_shader_clock': 0x4b26212,
        'sandbox_load_keyboard': 0x4b259f4,
        'sandbox_save_keyboard': 0x4b25a39,
        'boss_stock_panel': 0x4b23fe8,
        'boss_screen_root': 0x4b23f8e,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2059c,
        'sandbox_graphics_page': 0x4b20d51,
        'sandbox_blur_material': 0x4b26fea,
        'sandbox_scene_graded_blit': 0x4b27229,
        'sandbox_scene_blit': 0x4b271bd,
        'sandbox_refresh_score': 0x4b20103,
        'sandbox_message': 0x4b262a1,
        'sandbox_reset': 0x4b26b39,
        'sandbox_frame': 0x4b20207,
        'sandbox_compute_marker': 0x4b26e52,
        'sandbox_draw': 0x4b205fe,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b25b1c,
        'sandbox_binding_caption': 0x4b1ff52,
        'sandbox_binding_name': 0x4b1ff17,
        'sandbox_set_binding': 0x4b1ffe3,
        'sandbox_reset_bindings': 0x4b1ff8d,
        'sandbox_controls_version': 0x4b25ab7,
        'sandbox_migrate_controls': 0x4b25a68,
        'sandbox_scene_particles': 0x4b25fab,
        'sandbox_open_replay_folder': 0x4b25c5b,
        'sandbox_scene_animation': 0x4b25f4b,
        'sandbox_scene_wind': 0x4b25f63,
        'sandbox_scene_wave': 0x4b25f7b,
        'sandbox_scene_trees': 0x4b25f93,
        'sandbox_notice_attach': 0x4b20182,
        'sandbox_notice_detach': 0x4b201c1,
        'sandbox_project_markers': 0x4b20433,
        'sandbox_gun_marker': 0x4b26c0c,
        'sandbox_blur_slider': 0x4b20e34,
        'room_header_description': 0x4b20b36,
        'room_load_description': 0x4b20a75,
        'room_get_description': 0x4b20bd5,
        'sandbox_move': 0x4b202b4,
        'sandbox_stop': 0x4b203bd,
        'sandbox_particle_lifetime': 0x4b24b05,
        'sandbox_spread_ring': 0x4b24b3b,
    },
    'f868af37ff7d0a0ad675734075b3b73407ef4225ee86cc8e5934f394a6259b4d': {
        'sandbox_particle_update_queue': 0x4b26294,
        'sandbox_tracer_update': 0x4b25eed,
        'sandbox_tracer_position': 0x4b25f62,
        'sandbox_scene_shader_clock': 0x4b26312,
        'sandbox_load_keyboard': 0x4b25af4,
        'sandbox_save_keyboard': 0x4b25b39,
        'boss_stock_panel': 0x4b23fe8,
        'boss_screen_root': 0x4b23f8e,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b205a2,
        'sandbox_graphics_page': 0x4b20d57,
        'sandbox_blur_material': 0x4b270ea,
        'sandbox_scene_graded_blit': 0x4b27329,
        'sandbox_scene_blit': 0x4b272bd,
        'sandbox_refresh_score': 0x4b20109,
        'sandbox_message': 0x4b263a1,
        'sandbox_reset': 0x4b26c39,
        'sandbox_frame': 0x4b2020d,
        'sandbox_compute_marker': 0x4b26f52,
        'sandbox_draw': 0x4b20604,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b25c1c,
        'sandbox_binding_caption': 0x4b1ff58,
        'sandbox_binding_name': 0x4b1ff1d,
        'sandbox_set_binding': 0x4b1ffe9,
        'sandbox_reset_bindings': 0x4b1ff93,
        'sandbox_controls_version': 0x4b25bb7,
        'sandbox_migrate_controls': 0x4b25b68,
        'sandbox_scene_particles': 0x4b260ab,
        'sandbox_open_replay_folder': 0x4b25d5b,
        'sandbox_scene_animation': 0x4b2604b,
        'sandbox_scene_wind': 0x4b26063,
        'sandbox_scene_wave': 0x4b2607b,
        'sandbox_scene_trees': 0x4b26093,
        'sandbox_notice_attach': 0x4b20188,
        'sandbox_notice_detach': 0x4b201c7,
        'sandbox_project_markers': 0x4b20439,
        'sandbox_gun_marker': 0x4b26d0c,
        'sandbox_blur_slider': 0x4b20e3a,
        'room_header_description': 0x4b20b3c,
        'room_load_description': 0x4b20a7b,
        'room_get_description': 0x4b20bdb,
        'sandbox_move': 0x4b202ba,
        'sandbox_stop': 0x4b203c3,
        'sandbox_particle_lifetime': 0x4b24c05,
        'sandbox_spread_ring': 0x4b24c3b,
    },
    'dd52c40dfbca478a590e0096c91ad15dc06ac99b1bb8dd4d2b5daa89dd6462d8': {
        'sandbox_particle_update_queue': 0x4b2643a,
        'sandbox_tracer_update': 0x4b26093,
        'sandbox_tracer_position': 0x4b26108,
        'sandbox_scene_shader_clock': 0x4b264b8,
        'sandbox_load_keyboard': 0x4b25c94,
        'sandbox_save_keyboard': 0x4b25cd9,
        'boss_stock_panel': 0x4b240fb,
        'boss_screen_root': 0x4b240a1,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20544,
        'sandbox_graphics_page': 0x4b20cf9,
        'sandbox_blur_material': 0x4b272aa,
        'sandbox_scene_graded_blit': 0x4b274e9,
        'sandbox_scene_blit': 0x4b2747d,
        'sandbox_refresh_score': 0x4b200ab,
        'sandbox_message': 0x4b26547,
        'sandbox_reset': 0x4b26df9,
        'sandbox_frame': 0x4b201af,
        'sandbox_compute_marker': 0x4b27112,
        'sandbox_draw': 0x4b205a6,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b25dbc,
        'sandbox_binding_caption': 0x4b1fefa,
        'sandbox_binding_name': 0x4b1febf,
        'sandbox_set_binding': 0x4b1ff8b,
        'sandbox_reset_bindings': 0x4b1ff35,
        'sandbox_controls_version': 0x4b25d57,
        'sandbox_migrate_controls': 0x4b25d08,
        'sandbox_scene_particles': 0x4b26251,
        'sandbox_open_replay_folder': 0x4b25f01,
        'sandbox_scene_animation': 0x4b261f1,
        'sandbox_scene_wind': 0x4b26209,
        'sandbox_scene_wave': 0x4b26221,
        'sandbox_scene_trees': 0x4b26239,
        'sandbox_notice_attach': 0x4b2012a,
        'sandbox_notice_detach': 0x4b20169,
        'sandbox_project_markers': 0x4b203db,
        'sandbox_gun_marker': 0x4b26ecc,
        'sandbox_blur_slider': 0x4b20ddc,
        'room_header_description': 0x4b20ade,
        'room_load_description': 0x4b20a1d,
        'room_get_description': 0x4b20b7d,
        'sandbox_move': 0x4b2025c,
        'sandbox_stop': 0x4b20365,
        'sandbox_particle_lifetime': 0x4b24da5,
        'sandbox_spread_ring': 0x4b24ddb,
    },
    'b2a64a575e8269018c302880b4acc6d060116451edbada1e858dee7eb47e5db5': {
        'sandbox_particle_update_queue': 0x4b27324,
        'sandbox_tracer_update': 0x4b26f7d,
        'sandbox_tracer_position': 0x4b26ff2,
        'sandbox_scene_shader_clock': 0x4b273a2,
        'sandbox_load_keyboard': 0x4b26b7e,
        'sandbox_save_keyboard': 0x4b26bc3,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20544,
        'sandbox_graphics_page': 0x4b20d12,
        'sandbox_blur_material': 0x4b281f0,
        'sandbox_scene_graded_blit': 0x4b2842f,
        'sandbox_scene_blit': 0x4b283c3,
        'sandbox_refresh_score': 0x4b200ab,
        'sandbox_message': 0x4b27431,
        'sandbox_reset': 0x4b27d3f,
        'sandbox_frame': 0x4b201af,
        'sandbox_compute_marker': 0x4b28058,
        'sandbox_draw': 0x4b205a6,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b26ca6,
        'sandbox_binding_caption': 0x4b1fefa,
        'sandbox_binding_name': 0x4b1febf,
        'sandbox_set_binding': 0x4b1ff8b,
        'sandbox_reset_bindings': 0x4b1ff35,
        'sandbox_controls_version': 0x4b26c41,
        'sandbox_migrate_controls': 0x4b26bf2,
        'sandbox_scene_particles': 0x4b2713b,
        'sandbox_open_replay_folder': 0x4b26deb,
        'sandbox_scene_animation': 0x4b270db,
        'sandbox_scene_wind': 0x4b270f3,
        'sandbox_scene_wave': 0x4b2710b,
        'sandbox_scene_trees': 0x4b27123,
        'sandbox_notice_attach': 0x4b2012a,
        'sandbox_notice_detach': 0x4b20169,
        'sandbox_project_markers': 0x4b203db,
        'sandbox_gun_marker': 0x4b27e12,
        'sandbox_blur_slider': 0x4b20df5,
        'room_header_description': 0x4b20ade,
        'room_load_description': 0x4b20a1d,
        'room_get_description': 0x4b20b7d,
        'sandbox_move': 0x4b2025c,
        'sandbox_stop': 0x4b20365,
        'sandbox_particle_lifetime': 0x4b24e85,
        'sandbox_spread_ring': 0x4b24ebb,
    },
    'e224fb878864e50b7f0e4dd9b6cc76c5a4b2383d4ba7bd3896ab72af798a88fc': {
        'sandbox_particle_update_queue': 0x4b2722f,
        'sandbox_tracer_update': 0x4b26e88,
        'sandbox_tracer_position': 0x4b26efd,
        'sandbox_scene_shader_clock': 0x4b272ad,
        'sandbox_load_keyboard': 0x4b26a89,
        'sandbox_save_keyboard': 0x4b26ace,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20544,
        'sandbox_graphics_page': 0x4b20d12,
        'sandbox_blur_material': 0x4b280fb,
        'sandbox_scene_graded_blit': 0x4b2833a,
        'sandbox_scene_blit': 0x4b282ce,
        'sandbox_refresh_score': 0x4b200ab,
        'sandbox_message': 0x4b2733c,
        'sandbox_reset': 0x4b27c4a,
        'sandbox_frame': 0x4b201af,
        'sandbox_compute_marker': 0x4b27f63,
        'sandbox_draw': 0x4b205a6,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b26bb1,
        'sandbox_binding_caption': 0x4b1fefa,
        'sandbox_binding_name': 0x4b1febf,
        'sandbox_set_binding': 0x4b1ff8b,
        'sandbox_reset_bindings': 0x4b1ff35,
        'sandbox_controls_version': 0x4b26b4c,
        'sandbox_migrate_controls': 0x4b26afd,
        'sandbox_scene_particles': 0x4b27046,
        'sandbox_open_replay_folder': 0x4b26cf6,
        'sandbox_scene_animation': 0x4b26fe6,
        'sandbox_scene_wind': 0x4b26ffe,
        'sandbox_scene_wave': 0x4b27016,
        'sandbox_scene_trees': 0x4b2702e,
        'sandbox_notice_attach': 0x4b2012a,
        'sandbox_notice_detach': 0x4b20169,
        'sandbox_project_markers': 0x4b203db,
        'sandbox_gun_marker': 0x4b27d1d,
        'sandbox_blur_slider': 0x4b20df5,
        'room_header_description': 0x4b20ade,
        'room_load_description': 0x4b20a1d,
        'room_get_description': 0x4b20b7d,
        'sandbox_move': 0x4b2025c,
        'sandbox_stop': 0x4b20365,
        'sandbox_particle_lifetime': 0x4b24e85,
        'sandbox_spread_ring': 0x4b24ebb,
        'sandbox_setup_reply': 0x4b24ed7,
    },
    'bbbc1a4ca47976c2d39761908ae0134e42c4a6e40975137c60855de26b4dd3e2': {
        'sandbox_particle_update_queue': 0x4b2722f,
        'sandbox_tracer_update': 0x4b26e88,
        'sandbox_tracer_position': 0x4b26efd,
        'sandbox_scene_shader_clock': 0x4b272ad,
        'sandbox_load_keyboard': 0x4b26a89,
        'sandbox_save_keyboard': 0x4b26ace,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20544,
        'sandbox_graphics_page': 0x4b20d12,
        'sandbox_blur_material': 0x4b280fb,
        'sandbox_scene_graded_blit': 0x4b2833a,
        'sandbox_scene_blit': 0x4b282ce,
        'sandbox_refresh_score': 0x4b200ab,
        'sandbox_message': 0x4b2733c,
        'sandbox_reset': 0x4b27c4a,
        'sandbox_frame': 0x4b201af,
        'sandbox_compute_marker': 0x4b27f63,
        'sandbox_draw': 0x4b205a6,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b26bb1,
        'sandbox_binding_caption': 0x4b1fefa,
        'sandbox_binding_name': 0x4b1febf,
        'sandbox_set_binding': 0x4b1ff8b,
        'sandbox_reset_bindings': 0x4b1ff35,
        'sandbox_controls_version': 0x4b26b4c,
        'sandbox_migrate_controls': 0x4b26afd,
        'sandbox_scene_particles': 0x4b27046,
        'sandbox_open_replay_folder': 0x4b26cf6,
        'sandbox_scene_animation': 0x4b26fe6,
        'sandbox_scene_wind': 0x4b26ffe,
        'sandbox_scene_wave': 0x4b27016,
        'sandbox_scene_trees': 0x4b2702e,
        'sandbox_notice_attach': 0x4b2012a,
        'sandbox_notice_detach': 0x4b20169,
        'sandbox_project_markers': 0x4b203db,
        'sandbox_gun_marker': 0x4b27d1d,
        'sandbox_blur_slider': 0x4b20df5,
        'room_header_description': 0x4b20ade,
        'room_load_description': 0x4b20a1d,
        'room_get_description': 0x4b20b7d,
        'sandbox_move': 0x4b2025c,
        'sandbox_stop': 0x4b20365,
        'sandbox_particle_lifetime': 0x4b24e85,
        'sandbox_spread_ring': 0x4b24ebb,
        'sandbox_setup_reply': 0x4b24ed7,
    },
    '04d8fd455820b9f8cc7da89710570b436f74daa34fd254962d94c7830f3e22ce': {
        'sandbox_particle_update_queue': 0x4b27441,
        'sandbox_tracer_update': 0x4b2709a,
        'sandbox_tracer_position': 0x4b2710f,
        'sandbox_scene_shader_clock': 0x4b274bf,
        'sandbox_load_keyboard': 0x4b26c9b,
        'sandbox_save_keyboard': 0x4b26ce0,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20544,
        'sandbox_graphics_page': 0x4b20d1b,
        'sandbox_blur_material': 0x4b2830d,
        'sandbox_scene_graded_blit': 0x4b2854c,
        'sandbox_scene_blit': 0x4b284e0,
        'sandbox_refresh_score': 0x4b200ab,
        'sandbox_message': 0x4b2754e,
        'sandbox_reset': 0x4b27e5c,
        'sandbox_frame': 0x4b201af,
        'sandbox_compute_marker': 0x4b28175,
        'sandbox_draw': 0x4b205a6,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b26dc3,
        'sandbox_binding_caption': 0x4b1fefa,
        'sandbox_binding_name': 0x4b1febf,
        'sandbox_set_binding': 0x4b1ff8b,
        'sandbox_reset_bindings': 0x4b1ff35,
        'sandbox_controls_version': 0x4b26d5e,
        'sandbox_migrate_controls': 0x4b26d0f,
        'sandbox_scene_particles': 0x4b27258,
        'sandbox_open_replay_folder': 0x4b26f08,
        'sandbox_scene_animation': 0x4b271f8,
        'sandbox_scene_wind': 0x4b27210,
        'sandbox_scene_wave': 0x4b27228,
        'sandbox_scene_trees': 0x4b27240,
        'sandbox_notice_attach': 0x4b2012a,
        'sandbox_notice_detach': 0x4b20169,
        'sandbox_project_markers': 0x4b203db,
        'sandbox_gun_marker': 0x4b27f2f,
        'sandbox_blur_slider': 0x4b20dfe,
        'room_header_description': 0x4b20ade,
        'room_load_description': 0x4b20a1d,
        'room_get_description': 0x4b20b7d,
        'sandbox_move': 0x4b2025c,
        'sandbox_stop': 0x4b20365,
        'sandbox_particle_lifetime': 0x4b24ea5,
        'sandbox_spread_ring': 0x4b24edb,
        'sandbox_setup_reply': 0x4b24ef7,
    },
    'e317b1c0030a9cd5b6df2036a6847bd8ab26214f4ae37339069132eef684abd9': {
        'sandbox_zoom_changed': 0x4b28760,
        'sandbox_particle_update_queue': 0x4b274df,
        'sandbox_tracer_update': 0x4b27138,
        'sandbox_tracer_position': 0x4b271ad,
        'sandbox_scene_shader_clock': 0x4b2755d,
        'sandbox_load_keyboard': 0x4b26d39,
        'sandbox_save_keyboard': 0x4b26d7e,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20544,
        'sandbox_graphics_page': 0x4b20d1b,
        'sandbox_blur_material': 0x4b283ab,
        'sandbox_scene_graded_blit': 0x4b285ea,
        'sandbox_scene_blit': 0x4b2857e,
        'sandbox_refresh_score': 0x4b200ab,
        'sandbox_message': 0x4b275ec,
        'sandbox_reset': 0x4b27efa,
        'sandbox_frame': 0x4b201af,
        'sandbox_compute_marker': 0x4b28213,
        'sandbox_draw': 0x4b205a6,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b26e61,
        'sandbox_binding_caption': 0x4b1fefa,
        'sandbox_binding_name': 0x4b1febf,
        'sandbox_set_binding': 0x4b1ff8b,
        'sandbox_reset_bindings': 0x4b1ff35,
        'sandbox_controls_version': 0x4b26dfc,
        'sandbox_migrate_controls': 0x4b26dad,
        'sandbox_scene_particles': 0x4b272f6,
        'sandbox_open_replay_folder': 0x4b26fa6,
        'sandbox_scene_animation': 0x4b27296,
        'sandbox_scene_wind': 0x4b272ae,
        'sandbox_scene_wave': 0x4b272c6,
        'sandbox_scene_trees': 0x4b272de,
        'sandbox_notice_attach': 0x4b2012a,
        'sandbox_notice_detach': 0x4b20169,
        'sandbox_project_markers': 0x4b203db,
        'sandbox_gun_marker': 0x4b27fcd,
        'sandbox_blur_slider': 0x4b20dfe,
        'room_header_description': 0x4b20ade,
        'room_load_description': 0x4b20a1d,
        'room_get_description': 0x4b20b7d,
        'sandbox_move': 0x4b2025c,
        'sandbox_stop': 0x4b20365,
        'sandbox_zoom_migration': 0x4b24f99,
        'sandbox_zoom_cache': 0x4b24fbc,
        'sandbox_particle_lifetime': 0x4b24f05,
        'sandbox_spread_ring': 0x4b24f3b,
        'sandbox_setup_reply': 0x4b24f57,
    },
    'd2ee85023ae0aef18f10c14789cfecad94a9f93f5b27f7acf351b5cb777cb7e7': {
        'sandbox_zoom_changed': 0x4b28760,
        'sandbox_particle_update_queue': 0x4b274df,
        'sandbox_tracer_update': 0x4b27138,
        'sandbox_tracer_position': 0x4b271ad,
        'sandbox_scene_shader_clock': 0x4b2755d,
        'sandbox_load_keyboard': 0x4b26d39,
        'sandbox_save_keyboard': 0x4b26d7e,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20544,
        'sandbox_graphics_page': 0x4b20d1b,
        'sandbox_blur_material': 0x4b283ab,
        'sandbox_scene_graded_blit': 0x4b285ea,
        'sandbox_scene_blit': 0x4b2857e,
        'sandbox_refresh_score': 0x4b200ab,
        'sandbox_message': 0x4b275ec,
        'sandbox_reset': 0x4b27efa,
        'sandbox_frame': 0x4b201af,
        'sandbox_compute_marker': 0x4b28213,
        'sandbox_draw': 0x4b205a6,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b26e61,
        'sandbox_binding_caption': 0x4b1fefa,
        'sandbox_binding_name': 0x4b1febf,
        'sandbox_set_binding': 0x4b1ff8b,
        'sandbox_reset_bindings': 0x4b1ff35,
        'sandbox_controls_version': 0x4b26dfc,
        'sandbox_migrate_controls': 0x4b26dad,
        'sandbox_scene_particles': 0x4b272f6,
        'sandbox_open_replay_folder': 0x4b26fa6,
        'sandbox_scene_animation': 0x4b27296,
        'sandbox_scene_wind': 0x4b272ae,
        'sandbox_scene_wave': 0x4b272c6,
        'sandbox_scene_trees': 0x4b272de,
        'sandbox_notice_attach': 0x4b2012a,
        'sandbox_notice_detach': 0x4b20169,
        'sandbox_project_markers': 0x4b203db,
        'sandbox_gun_marker': 0x4b27fcd,
        'sandbox_blur_slider': 0x4b20dfe,
        'room_header_description': 0x4b20ade,
        'room_load_description': 0x4b20a1d,
        'room_get_description': 0x4b20b7d,
        'sandbox_move': 0x4b2025c,
        'sandbox_stop': 0x4b20365,
        'sandbox_zoom_migration': 0x4b24f99,
        'sandbox_zoom_cache': 0x4b24fbc,
        'sandbox_particle_lifetime': 0x4b24f05,
        'sandbox_spread_ring': 0x4b24f3b,
        'sandbox_setup_reply': 0x4b24f57,
    },
    '07d42dee84a66a933850831a531689976f2b05206ff04c858da369697db6b9ff': {
        'sandbox_zoom_changed': 0x4b28760,
        'sandbox_particle_update_queue': 0x4b274df,
        'sandbox_tracer_update': 0x4b27138,
        'sandbox_tracer_position': 0x4b271ad,
        'sandbox_scene_shader_clock': 0x4b2755d,
        'sandbox_load_keyboard': 0x4b26d39,
        'sandbox_save_keyboard': 0x4b26d7e,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20544,
        'sandbox_graphics_page': 0x4b20d1b,
        'sandbox_blur_material': 0x4b283ab,
        'sandbox_scene_graded_blit': 0x4b285ea,
        'sandbox_scene_blit': 0x4b2857e,
        'sandbox_refresh_score': 0x4b200ab,
        'sandbox_message': 0x4b275ec,
        'sandbox_reset': 0x4b27efa,
        'sandbox_frame': 0x4b201af,
        'sandbox_compute_marker': 0x4b28213,
        'sandbox_draw': 0x4b205a6,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b26e61,
        'sandbox_binding_caption': 0x4b1fefa,
        'sandbox_binding_name': 0x4b1febf,
        'sandbox_set_binding': 0x4b1ff8b,
        'sandbox_reset_bindings': 0x4b1ff35,
        'sandbox_controls_version': 0x4b26dfc,
        'sandbox_migrate_controls': 0x4b26dad,
        'sandbox_scene_particles': 0x4b272f6,
        'sandbox_open_replay_folder': 0x4b26fa6,
        'sandbox_scene_animation': 0x4b27296,
        'sandbox_scene_wind': 0x4b272ae,
        'sandbox_scene_wave': 0x4b272c6,
        'sandbox_scene_trees': 0x4b272de,
        'sandbox_notice_attach': 0x4b2012a,
        'sandbox_notice_detach': 0x4b20169,
        'sandbox_project_markers': 0x4b203db,
        'sandbox_gun_marker': 0x4b27fcd,
        'sandbox_blur_slider': 0x4b20dfe,
        'room_header_description': 0x4b20ade,
        'room_load_description': 0x4b20a1d,
        'room_get_description': 0x4b20b7d,
        'sandbox_move': 0x4b2025c,
        'sandbox_stop': 0x4b20365,
        'sandbox_zoom_migration': 0x4b24f99,
        'sandbox_particle_lifetime': 0x4b24f05,
        'sandbox_spread_ring': 0x4b24f3b,
        'sandbox_setup_reply': 0x4b24f57,
    },
    '8b2a7f1ba77e87fbc1285963ba1de255854e700faf4d8b29ab6727858683c9b1': {
        'sandbox_zoom_changed': 0x4b28745,
        'sandbox_particle_update_queue': 0x4b274c4,
        'sandbox_tracer_update': 0x4b2711d,
        'sandbox_tracer_position': 0x4b27192,
        'sandbox_scene_shader_clock': 0x4b27542,
        'sandbox_load_keyboard': 0x4b26d1e,
        'sandbox_save_keyboard': 0x4b26d63,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20544,
        'sandbox_graphics_page': 0x4b20d1b,
        'sandbox_blur_material': 0x4b28390,
        'sandbox_scene_graded_blit': 0x4b285cf,
        'sandbox_scene_blit': 0x4b28563,
        'sandbox_refresh_score': 0x4b200ab,
        'sandbox_message': 0x4b275d1,
        'sandbox_reset': 0x4b27edf,
        'sandbox_frame': 0x4b201af,
        'sandbox_compute_marker': 0x4b281f8,
        'sandbox_draw': 0x4b205a6,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b26e46,
        'sandbox_binding_caption': 0x4b1fefa,
        'sandbox_binding_name': 0x4b1febf,
        'sandbox_set_binding': 0x4b1ff8b,
        'sandbox_reset_bindings': 0x4b1ff35,
        'sandbox_controls_version': 0x4b26de1,
        'sandbox_migrate_controls': 0x4b26d92,
        'sandbox_scene_particles': 0x4b272db,
        'sandbox_open_replay_folder': 0x4b26f8b,
        'sandbox_scene_animation': 0x4b2727b,
        'sandbox_scene_wind': 0x4b27293,
        'sandbox_scene_wave': 0x4b272ab,
        'sandbox_scene_trees': 0x4b272c3,
        'sandbox_notice_attach': 0x4b2012a,
        'sandbox_notice_detach': 0x4b20169,
        'sandbox_project_markers': 0x4b203db,
        'sandbox_gun_marker': 0x4b27fb2,
        'sandbox_blur_slider': 0x4b20dfe,
        'room_header_description': 0x4b20ade,
        'room_load_description': 0x4b20a1d,
        'room_get_description': 0x4b20b7d,
        'sandbox_move': 0x4b2025c,
        'sandbox_stop': 0x4b20365,
        'sandbox_zoom_migration': 0x4b24f99,
        'sandbox_particle_lifetime': 0x4b24f05,
        'sandbox_spread_ring': 0x4b24f3b,
        'sandbox_setup_reply': 0x4b24f57,
    },
    'd160e901da3cfc189dff43bc26af2cf7f4251a6f332f602c262ed0e7d6f782f9': {
        'sandbox_zoom_changed': 0x4b28ae7,
        'sandbox_particle_update_queue': 0x4b27866,
        'sandbox_tracer_update': 0x4b274bf,
        'sandbox_tracer_position': 0x4b27534,
        'sandbox_scene_shader_clock': 0x4b278e4,
        'sandbox_load_keyboard': 0x4b270c0,
        'sandbox_save_keyboard': 0x4b27105,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2054b,
        'sandbox_graphics_page': 0x4b20dcc,
        'sandbox_blur_material': 0x4b28732,
        'sandbox_scene_graded_blit': 0x4b28971,
        'sandbox_scene_blit': 0x4b28905,
        'sandbox_refresh_score': 0x4b200b2,
        'sandbox_message': 0x4b27973,
        'sandbox_reset': 0x4b28281,
        'sandbox_frame': 0x4b201b6,
        'sandbox_compute_marker': 0x4b2859a,
        'sandbox_draw': 0x4b205ad,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b271e8,
        'sandbox_binding_caption': 0x4b1ff01,
        'sandbox_binding_name': 0x4b1fec6,
        'sandbox_set_binding': 0x4b1ff92,
        'sandbox_reset_bindings': 0x4b1ff3c,
        'sandbox_controls_version': 0x4b27183,
        'sandbox_migrate_controls': 0x4b27134,
        'sandbox_scene_particles': 0x4b2767d,
        'sandbox_open_replay_folder': 0x4b2732d,
        'sandbox_scene_animation': 0x4b2761d,
        'sandbox_scene_wind': 0x4b27635,
        'sandbox_scene_wave': 0x4b2764d,
        'sandbox_scene_trees': 0x4b27665,
        'sandbox_notice_attach': 0x4b20131,
        'sandbox_notice_detach': 0x4b20170,
        'sandbox_project_markers': 0x4b203e2,
        'sandbox_gun_marker': 0x4b28354,
        'sandbox_blur_slider': 0x4b20eaf,
        'room_header_description': 0x4b20b4f,
        'room_load_description': 0x4b20a24,
        'room_get_description': 0x4b20bee,
        'sandbox_move': 0x4b20263,
        'sandbox_stop': 0x4b2036c,
        'sandbox_zoom_migration': 0x4b24f99,
        'sandbox_particle_lifetime': 0x4b24f05,
        'sandbox_spread_ring': 0x4b24f3b,
        'sandbox_setup_reply': 0x4b24f57,
    },
    'dd4b446d7ded1c453f68e9e2953a4c4f1156ff0869304ec747524d2acfcbf28c': {
        'sandbox_zoom_changed': 0x4b28ae7,
        'sandbox_particle_update_queue': 0x4b27866,
        'sandbox_tracer_update': 0x4b274bf,
        'sandbox_tracer_position': 0x4b27534,
        'sandbox_scene_shader_clock': 0x4b278e4,
        'sandbox_load_keyboard': 0x4b270c0,
        'sandbox_save_keyboard': 0x4b27105,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2054b,
        'sandbox_graphics_page': 0x4b20e43,
        'sandbox_blur_material': 0x4b28732,
        'sandbox_scene_graded_blit': 0x4b28971,
        'sandbox_scene_blit': 0x4b28905,
        'sandbox_refresh_score': 0x4b200b2,
        'sandbox_message': 0x4b27973,
        'sandbox_reset': 0x4b28281,
        'sandbox_frame': 0x4b201b6,
        'sandbox_compute_marker': 0x4b2859a,
        'sandbox_draw': 0x4b205ad,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b271e8,
        'sandbox_binding_caption': 0x4b1ff01,
        'sandbox_binding_name': 0x4b1fec6,
        'sandbox_set_binding': 0x4b1ff92,
        'sandbox_reset_bindings': 0x4b1ff3c,
        'sandbox_controls_version': 0x4b27183,
        'sandbox_migrate_controls': 0x4b27134,
        'sandbox_scene_particles': 0x4b2767d,
        'sandbox_open_replay_folder': 0x4b2732d,
        'sandbox_scene_animation': 0x4b2761d,
        'sandbox_scene_wind': 0x4b27635,
        'sandbox_scene_wave': 0x4b2764d,
        'sandbox_scene_trees': 0x4b27665,
        'sandbox_notice_attach': 0x4b20131,
        'sandbox_notice_detach': 0x4b20170,
        'sandbox_project_markers': 0x4b203e2,
        'sandbox_gun_marker': 0x4b28354,
        'sandbox_blur_slider': 0x4b20f26,
        'room_header_description': 0x4b20b4f,
        'room_load_description': 0x4b20a24,
        'room_get_description': 0x4b20c65,
        'sandbox_move': 0x4b20263,
        'sandbox_stop': 0x4b2036c,
        'sandbox_zoom_migration': 0x4b24f99,
        'sandbox_particle_lifetime': 0x4b24f05,
        'sandbox_spread_ring': 0x4b24f3b,
        'sandbox_setup_reply': 0x4b24f57,
    },
    '20de03c44cc3cfc62c7a499f68e61e4601f98571e23ba6cc204f49a96b63ca5e': {
        'sandbox_zoom_changed': 0x4b28b55,
        'sandbox_particle_update_queue': 0x4b27866,
        'sandbox_tracer_update': 0x4b274bf,
        'sandbox_tracer_position': 0x4b27534,
        'sandbox_scene_shader_clock': 0x4b278e4,
        'sandbox_load_keyboard': 0x4b270c0,
        'sandbox_save_keyboard': 0x4b27105,
        'boss_stock_panel': 0x4b240e6,
        'boss_screen_root': 0x4b2408c,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2054b,
        'sandbox_graphics_page': 0x4b20e43,
        'sandbox_blur_material': 0x4b287a0,
        'sandbox_scene_graded_blit': 0x4b289df,
        'sandbox_scene_blit': 0x4b28973,
        'sandbox_refresh_score': 0x4b200b2,
        'sandbox_message': 0x4b27973,
        'sandbox_reset': 0x4b282ef,
        'sandbox_frame': 0x4b201b6,
        'sandbox_compute_marker': 0x4b28608,
        'sandbox_draw': 0x4b205ad,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b271e8,
        'sandbox_binding_caption': 0x4b1ff01,
        'sandbox_binding_name': 0x4b1fec6,
        'sandbox_set_binding': 0x4b1ff92,
        'sandbox_reset_bindings': 0x4b1ff3c,
        'sandbox_controls_version': 0x4b27183,
        'sandbox_migrate_controls': 0x4b27134,
        'sandbox_scene_particles': 0x4b2767d,
        'sandbox_open_replay_folder': 0x4b2732d,
        'sandbox_scene_animation': 0x4b2761d,
        'sandbox_scene_wind': 0x4b27635,
        'sandbox_scene_wave': 0x4b2764d,
        'sandbox_scene_trees': 0x4b27665,
        'sandbox_notice_attach': 0x4b20131,
        'sandbox_notice_detach': 0x4b20170,
        'sandbox_project_markers': 0x4b203e2,
        'sandbox_gun_marker': 0x4b283c2,
        'sandbox_blur_slider': 0x4b20f26,
        'room_header_description': 0x4b20b4f,
        'room_load_description': 0x4b20a24,
        'room_get_description': 0x4b20c65,
        'sandbox_move': 0x4b20263,
        'sandbox_stop': 0x4b2036c,
        'sandbox_zoom_migration': 0x4b24f99,
        'sandbox_particle_lifetime': 0x4b24f05,
        'sandbox_spread_ring': 0x4b24f3b,
        'sandbox_setup_reply': 0x4b24f57,
    },
    'a17050ea1704278055b2f380a2e21e1ee41be8a2ea1169abd0f50c1d683b0f4a': {
        'sandbox_zoom_changed': 0x4b28b75,
        'sandbox_particle_update_queue': 0x4b27886,
        'sandbox_tracer_update': 0x4b274df,
        'sandbox_tracer_position': 0x4b27554,
        'sandbox_scene_shader_clock': 0x4b27904,
        'sandbox_load_keyboard': 0x4b270e0,
        'sandbox_save_keyboard': 0x4b27125,
        'boss_stock_panel': 0x4b240f7,
        'boss_screen_root': 0x4b2409d,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2054b,
        'sandbox_graphics_page': 0x4b20e43,
        'sandbox_blur_material': 0x4b287c0,
        'sandbox_scene_graded_blit': 0x4b289ff,
        'sandbox_scene_blit': 0x4b28993,
        'sandbox_refresh_score': 0x4b200b2,
        'sandbox_message': 0x4b27993,
        'sandbox_reset': 0x4b2830f,
        'sandbox_frame': 0x4b201b6,
        'sandbox_compute_marker': 0x4b28628,
        'sandbox_draw': 0x4b205ad,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b27208,
        'sandbox_binding_caption': 0x4b1ff01,
        'sandbox_binding_name': 0x4b1fec6,
        'sandbox_set_binding': 0x4b1ff92,
        'sandbox_reset_bindings': 0x4b1ff3c,
        'sandbox_controls_version': 0x4b271a3,
        'sandbox_migrate_controls': 0x4b27154,
        'sandbox_scene_particles': 0x4b2769d,
        'sandbox_open_replay_folder': 0x4b2734d,
        'sandbox_scene_animation': 0x4b2763d,
        'sandbox_scene_wind': 0x4b27655,
        'sandbox_scene_wave': 0x4b2766d,
        'sandbox_scene_trees': 0x4b27685,
        'sandbox_notice_attach': 0x4b20131,
        'sandbox_notice_detach': 0x4b20170,
        'sandbox_project_markers': 0x4b203e2,
        'sandbox_gun_marker': 0x4b283e2,
        'sandbox_blur_slider': 0x4b20f26,
        'room_header_description': 0x4b20b4f,
        'room_load_description': 0x4b20a24,
        'room_get_description': 0x4b20c65,
        'sandbox_move': 0x4b20263,
        'sandbox_stop': 0x4b2036c,
        'sandbox_zoom_migration': 0x4b24fb9,
        'sandbox_particle_lifetime': 0x4b24f25,
        'sandbox_spread_ring': 0x4b24f5b,
        'sandbox_setup_reply': 0x4b24f77,
    },
    'b5d6c0b48322f06a000c667c1a9ba2e8b6ba2c49312fbbf446a7426f3ae2a35a': {
        'sandbox_marker_visible': 0x4b287c0,
        'sandbox_zoom_changed': 0x4b28bcd,
        'sandbox_particle_update_queue': 0x4b27886,
        'sandbox_tracer_update': 0x4b274df,
        'sandbox_tracer_position': 0x4b27554,
        'sandbox_scene_shader_clock': 0x4b27904,
        'sandbox_load_keyboard': 0x4b270e0,
        'sandbox_save_keyboard': 0x4b27125,
        'boss_stock_panel': 0x4b240f7,
        'boss_screen_root': 0x4b2409d,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2054b,
        'sandbox_graphics_page': 0x4b20e43,
        'sandbox_blur_material': 0x4b28818,
        'sandbox_scene_graded_blit': 0x4b28a57,
        'sandbox_scene_blit': 0x4b289eb,
        'sandbox_refresh_score': 0x4b200b2,
        'sandbox_message': 0x4b27993,
        'sandbox_reset': 0x4b2830f,
        'sandbox_frame': 0x4b201b6,
        'sandbox_compute_marker': 0x4b28628,
        'sandbox_draw': 0x4b205ad,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b27208,
        'sandbox_binding_caption': 0x4b1ff01,
        'sandbox_binding_name': 0x4b1fec6,
        'sandbox_set_binding': 0x4b1ff92,
        'sandbox_reset_bindings': 0x4b1ff3c,
        'sandbox_controls_version': 0x4b271a3,
        'sandbox_migrate_controls': 0x4b27154,
        'sandbox_scene_particles': 0x4b2769d,
        'sandbox_open_replay_folder': 0x4b2734d,
        'sandbox_scene_animation': 0x4b2763d,
        'sandbox_scene_wind': 0x4b27655,
        'sandbox_scene_wave': 0x4b2766d,
        'sandbox_scene_trees': 0x4b27685,
        'sandbox_notice_attach': 0x4b20131,
        'sandbox_notice_detach': 0x4b20170,
        'sandbox_project_markers': 0x4b203e2,
        'sandbox_gun_marker': 0x4b283e2,
        'sandbox_blur_slider': 0x4b20f26,
        'room_header_description': 0x4b20b4f,
        'room_load_description': 0x4b20a24,
        'room_get_description': 0x4b20c65,
        'sandbox_move': 0x4b20263,
        'sandbox_stop': 0x4b2036c,
        'sandbox_zoom_migration': 0x4b24fb9,
        'sandbox_particle_lifetime': 0x4b24f25,
        'sandbox_spread_ring': 0x4b24f5b,
        'sandbox_setup_reply': 0x4b24f77,
    },
    '185db12cadf1f6dd605cd55503e10ca795067b91d9d36bcb6679daad6b98c53d': {
        'sandbox_controls_page': 0x4b28faf,
        'sandbox_battle_fov': 0x4b28c74,
        'sandbox_marker_visible': 0x4b28cac,
        'sandbox_zoom_changed': 0x4b29194,
        'sandbox_particle_update_queue': 0x4b27d3a,
        'sandbox_tracer_update': 0x4b27993,
        'sandbox_tracer_position': 0x4b27a08,
        'sandbox_scene_shader_clock': 0x4b27db8,
        'sandbox_load_keyboard': 0x4b27594,
        'sandbox_save_keyboard': 0x4b275d9,
        'boss_stock_panel': 0x4b240f7,
        'boss_screen_root': 0x4b2409d,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2057b,
        'sandbox_graphics_page': 0x4b20e75,
        'sandbox_blur_material': 0x4b28d04,
        'sandbox_scene_graded_blit': 0x4b28f43,
        'sandbox_scene_blit': 0x4b28ed7,
        'sandbox_refresh_score': 0x4b200ed,
        'sandbox_message': 0x4b27e47,
        'sandbox_reset': 0x4b287c3,
        'sandbox_frame': 0x4b201f1,
        'sandbox_compute_marker': 0x4b28adc,
        'sandbox_draw': 0x4b205dd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b276bc,
        'sandbox_binding_caption': 0x4b1ff3c,
        'sandbox_binding_name': 0x4b1ff01,
        'sandbox_set_binding': 0x4b1ffcd,
        'sandbox_reset_bindings': 0x4b1ff77,
        'sandbox_controls_version': 0x4b27657,
        'sandbox_migrate_controls': 0x4b27608,
        'sandbox_scene_particles': 0x4b27b51,
        'sandbox_open_replay_folder': 0x4b27801,
        'sandbox_scene_animation': 0x4b27af1,
        'sandbox_scene_wind': 0x4b27b09,
        'sandbox_scene_wave': 0x4b27b21,
        'sandbox_scene_trees': 0x4b27b39,
        'sandbox_notice_attach': 0x4b2016c,
        'sandbox_notice_detach': 0x4b201ab,
        'sandbox_project_markers': 0x4b2041d,
        'sandbox_gun_marker': 0x4b28896,
        'sandbox_blur_slider': 0x4b20f58,
        'room_header_description': 0x4b20b81,
        'room_load_description': 0x4b20a56,
        'room_get_description': 0x4b20c97,
        'sandbox_move': 0x4b2029e,
        'sandbox_stop': 0x4b203a7,
        'sandbox_zoom_migration': 0x4b25114,
        'sandbox_particle_lifetime': 0x4b25080,
        'sandbox_spread_ring': 0x4b250b6,
        'sandbox_setup_reply': 0x4b250d2,
    },
    '7f887c9681e6aa9343f984bc12e795cd0c8dc669f8fda88b7891855b9a612683': {
        'sandbox_controls_page': 0x4b2901c,
        'sandbox_battle_fov': 0x4b28ce1,
        'sandbox_marker_visible': 0x4b28d19,
        'sandbox_zoom_changed': 0x4b29201,
        'sandbox_particle_update_queue': 0x4b27da7,
        'sandbox_tracer_update': 0x4b27a00,
        'sandbox_tracer_position': 0x4b27a75,
        'sandbox_scene_shader_clock': 0x4b27e25,
        'sandbox_load_keyboard': 0x4b27601,
        'sandbox_save_keyboard': 0x4b27646,
        'boss_stock_panel': 0x4b240f7,
        'boss_screen_root': 0x4b2409d,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2057b,
        'sandbox_graphics_page': 0x4b20e75,
        'sandbox_blur_material': 0x4b28d71,
        'sandbox_scene_graded_blit': 0x4b28fb0,
        'sandbox_scene_blit': 0x4b28f44,
        'sandbox_refresh_score': 0x4b200ed,
        'sandbox_message': 0x4b27eb4,
        'sandbox_reset': 0x4b28830,
        'sandbox_frame': 0x4b201f1,
        'sandbox_compute_marker': 0x4b28b49,
        'sandbox_draw': 0x4b205dd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b27729,
        'sandbox_binding_caption': 0x4b1ff3c,
        'sandbox_binding_name': 0x4b1ff01,
        'sandbox_set_binding': 0x4b1ffcd,
        'sandbox_reset_bindings': 0x4b1ff77,
        'sandbox_controls_version': 0x4b276c4,
        'sandbox_migrate_controls': 0x4b27675,
        'sandbox_minimap_extent': 0x4b25137,
        'sandbox_scene_particles': 0x4b27bbe,
        'sandbox_open_replay_folder': 0x4b2786e,
        'sandbox_scene_animation': 0x4b27b5e,
        'sandbox_scene_wind': 0x4b27b76,
        'sandbox_scene_wave': 0x4b27b8e,
        'sandbox_scene_trees': 0x4b27ba6,
        'sandbox_notice_attach': 0x4b2016c,
        'sandbox_notice_detach': 0x4b201ab,
        'sandbox_project_markers': 0x4b2041d,
        'sandbox_gun_marker': 0x4b28903,
        'sandbox_blur_slider': 0x4b20f58,
        'room_header_description': 0x4b20b81,
        'room_load_description': 0x4b20a56,
        'room_get_description': 0x4b20c97,
        'sandbox_move': 0x4b2029e,
        'sandbox_stop': 0x4b203a7,
        'sandbox_zoom_migration': 0x4b25114,
        'sandbox_particle_lifetime': 0x4b25080,
        'sandbox_spread_ring': 0x4b250b6,
        'sandbox_setup_reply': 0x4b250d2,
    },
    '62d14be53df8aede02c7c40e78892a4c52d9ab921a4f9b6ca91e238e8e1835e5': {
        'sandbox_controls_page': 0x4b296d5,
        'sandbox_battle_fov': 0x4b2939a,
        'sandbox_marker_visible': 0x4b293d2,
        'sandbox_zoom_changed': 0x4b298ba,
        'sandbox_particle_update_queue': 0x4b2842b,
        'sandbox_tracer_update': 0x4b28084,
        'sandbox_tracer_position': 0x4b280f9,
        'sandbox_scene_shader_clock': 0x4b284a9,
        'sandbox_load_keyboard': 0x4b27c5b,
        'sandbox_save_keyboard': 0x4b27ca0,
        'boss_stock_panel': 0x4b241ae,
        'boss_screen_root': 0x4b24154,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2049b,
        'sandbox_graphics_page': 0x4b20d95,
        'sandbox_blur_material': 0x4b2942a,
        'sandbox_scene_graded_blit': 0x4b29669,
        'sandbox_scene_blit': 0x4b295fd,
        'sandbox_refresh_score': 0x4b2000d,
        'sandbox_message': 0x4b28538,
        'sandbox_reset': 0x4b28ed8,
        'sandbox_frame': 0x4b20111,
        'sandbox_compute_marker': 0x4b29202,
        'sandbox_draw': 0x4b204fd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b27d83,
        'sandbox_binding_caption': 0x4b1fe5c,
        'sandbox_binding_name': 0x4b1fe21,
        'sandbox_set_binding': 0x4b1feed,
        'sandbox_reset_bindings': 0x4b1fe97,
        'sandbox_controls_version': 0x4b27d1e,
        'sandbox_migrate_controls': 0x4b27ccf,
        'sandbox_minimap_extent': 0x4b25297,
        'sandbox_scene_particles': 0x4b28242,
        'sandbox_open_replay_folder': 0x4b27ef2,
        'sandbox_scene_animation': 0x4b281e2,
        'sandbox_scene_wind': 0x4b281fa,
        'sandbox_scene_wave': 0x4b28212,
        'sandbox_scene_trees': 0x4b2822a,
        'sandbox_notice_attach': 0x4b2008c,
        'sandbox_notice_detach': 0x4b200cb,
        'sandbox_project_markers': 0x4b2033d,
        'sandbox_gun_marker': 0x4b28fbc,
        'sandbox_blur_slider': 0x4b20e78,
        'room_header_description': 0x4b20aa1,
        'room_load_description': 0x4b20976,
        'room_get_description': 0x4b20bb7,
        'sandbox_move': 0x4b201be,
        'sandbox_stop': 0x4b202c7,
        'sandbox_zoom_migration': 0x4b25274,
        'sandbox_particle_lifetime': 0x4b251e0,
        'sandbox_spread_ring': 0x4b25216,
        'sandbox_setup_reply': 0x4b25232,
    },
    '7222581ad0ae5db6fe240667c8089a065140c64860b7cb3f9ee617f39b3c4770': {
        'sandbox_controls_page': 0x4b296c5,
        'sandbox_battle_fov': 0x4b2938a,
        'sandbox_marker_visible': 0x4b293c2,
        'sandbox_zoom_changed': 0x4b298aa,
        'sandbox_particle_update_queue': 0x4b2841b,
        'sandbox_tracer_update': 0x4b28074,
        'sandbox_tracer_position': 0x4b280e9,
        'sandbox_scene_shader_clock': 0x4b28499,
        'sandbox_load_keyboard': 0x4b27c4b,
        'sandbox_save_keyboard': 0x4b27c90,
        'boss_stock_panel': 0x4b241ae,
        'boss_screen_root': 0x4b24154,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2049b,
        'sandbox_graphics_page': 0x4b20d95,
        'sandbox_blur_material': 0x4b2941a,
        'sandbox_scene_graded_blit': 0x4b29659,
        'sandbox_scene_blit': 0x4b295ed,
        'sandbox_refresh_score': 0x4b2000d,
        'sandbox_message': 0x4b28528,
        'sandbox_reset': 0x4b28ec8,
        'sandbox_frame': 0x4b20111,
        'sandbox_compute_marker': 0x4b291f2,
        'sandbox_draw': 0x4b204fd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b27d73,
        'sandbox_binding_caption': 0x4b1fe5c,
        'sandbox_binding_name': 0x4b1fe21,
        'sandbox_set_binding': 0x4b1feed,
        'sandbox_reset_bindings': 0x4b1fe97,
        'sandbox_controls_version': 0x4b27d0e,
        'sandbox_migrate_controls': 0x4b27cbf,
        'sandbox_minimap_extent': 0x4b25297,
        'sandbox_scene_particles': 0x4b28232,
        'sandbox_open_replay_folder': 0x4b27ee2,
        'sandbox_scene_animation': 0x4b281d2,
        'sandbox_scene_wind': 0x4b281ea,
        'sandbox_scene_wave': 0x4b28202,
        'sandbox_scene_trees': 0x4b2821a,
        'sandbox_notice_attach': 0x4b2008c,
        'sandbox_notice_detach': 0x4b200cb,
        'sandbox_project_markers': 0x4b2033d,
        'sandbox_gun_marker': 0x4b28fac,
        'sandbox_blur_slider': 0x4b20e78,
        'room_header_description': 0x4b20aa1,
        'room_load_description': 0x4b20976,
        'room_get_description': 0x4b20bb7,
        'sandbox_move': 0x4b201be,
        'sandbox_stop': 0x4b202c7,
        'sandbox_zoom_migration': 0x4b25274,
        'sandbox_particle_lifetime': 0x4b251e0,
        'sandbox_spread_ring': 0x4b25216,
        'sandbox_setup_reply': 0x4b25232,
    },
    'a891ccb726092cf5572cb348ffa1cd9ab092ccd633dbcb961fc55f653145e708': {
        'sandbox_controls_page': 0x4b298a8,
        'sandbox_battle_fov': 0x4b2956d,
        'sandbox_marker_visible': 0x4b295a5,
        'sandbox_zoom_changed': 0x4b29a8d,
        'sandbox_particle_update_queue': 0x4b2854a,
        'sandbox_tracer_update': 0x4b281a3,
        'sandbox_tracer_position': 0x4b28218,
        'sandbox_scene_shader_clock': 0x4b285c8,
        'sandbox_load_keyboard': 0x4b27d7a,
        'sandbox_save_keyboard': 0x4b27dbf,
        'boss_stock_panel': 0x4b24223,
        'boss_screen_root': 0x4b241c9,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2049b,
        'sandbox_graphics_page': 0x4b20d95,
        'sandbox_blur_material': 0x4b295fd,
        'sandbox_scene_graded_blit': 0x4b2983c,
        'sandbox_scene_blit': 0x4b297d0,
        'sandbox_refresh_score': 0x4b2000d,
        'sandbox_message': 0x4b28657,
        'sandbox_reset': 0x4b29087,
        'sandbox_frame': 0x4b20111,
        'sandbox_compute_marker': 0x4b293d5,
        'sandbox_draw': 0x4b204fd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b27ea2,
        'sandbox_binding_caption': 0x4b1fe5c,
        'sandbox_binding_name': 0x4b1fe21,
        'sandbox_set_binding': 0x4b1feed,
        'sandbox_reset_bindings': 0x4b1fe97,
        'sandbox_controls_version': 0x4b27e3d,
        'sandbox_migrate_controls': 0x4b27dee,
        'sandbox_minimap_extent': 0x4b252f7,
        'sandbox_scene_particles': 0x4b28361,
        'sandbox_open_replay_folder': 0x4b28011,
        'sandbox_scene_animation': 0x4b28301,
        'sandbox_scene_wind': 0x4b28319,
        'sandbox_scene_wave': 0x4b28331,
        'sandbox_scene_trees': 0x4b28349,
        'sandbox_notice_attach': 0x4b2008c,
        'sandbox_notice_detach': 0x4b200cb,
        'sandbox_project_markers': 0x4b2033d,
        'sandbox_gun_marker': 0x4b2918f,
        'sandbox_blur_slider': 0x4b20e78,
        'room_header_description': 0x4b20aa1,
        'room_load_description': 0x4b20976,
        'room_get_description': 0x4b20bb7,
        'sandbox_move': 0x4b201be,
        'sandbox_stop': 0x4b202c7,
        'sandbox_zoom_migration': 0x4b252d4,
        'sandbox_particle_lifetime': 0x4b25240,
        'sandbox_spread_ring': 0x4b25276,
        'sandbox_setup_reply': 0x4b25292,
    },
    '0d26ba11058a49490254fbcb36f19b8f7d70a527465767519cccb12bf6d71242': {
        'sandbox_controls_page': 0x4b297ea,
        'sandbox_battle_fov': 0x4b294af,
        'sandbox_marker_visible': 0x4b294e7,
        'sandbox_zoom_changed': 0x4b299cf,
        'sandbox_particle_update_queue': 0x4b284b5,
        'sandbox_tracer_update': 0x4b2810e,
        'sandbox_tracer_position': 0x4b28183,
        'sandbox_scene_shader_clock': 0x4b28533,
        'sandbox_load_keyboard': 0x4b27ce5,
        'sandbox_save_keyboard': 0x4b27d2a,
        'boss_stock_panel': 0x4b241e7,
        'boss_screen_root': 0x4b2418d,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2049b,
        'sandbox_graphics_page': 0x4b20d95,
        'sandbox_blur_material': 0x4b2953f,
        'sandbox_scene_graded_blit': 0x4b2977e,
        'sandbox_scene_blit': 0x4b29712,
        'sandbox_refresh_score': 0x4b2000d,
        'sandbox_message': 0x4b285c2,
        'sandbox_reset': 0x4b28fdb,
        'sandbox_frame': 0x4b20111,
        'sandbox_compute_marker': 0x4b29317,
        'sandbox_draw': 0x4b204fd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b27e0d,
        'sandbox_binding_caption': 0x4b1fe5c,
        'sandbox_binding_name': 0x4b1fe21,
        'sandbox_set_binding': 0x4b1feed,
        'sandbox_reset_bindings': 0x4b1fe97,
        'sandbox_controls_version': 0x4b27da8,
        'sandbox_migrate_controls': 0x4b27d59,
        'sandbox_minimap_extent': 0x4b252b7,
        'sandbox_scene_particles': 0x4b282cc,
        'sandbox_open_replay_folder': 0x4b27f7c,
        'sandbox_scene_animation': 0x4b2826c,
        'sandbox_scene_wind': 0x4b28284,
        'sandbox_scene_wave': 0x4b2829c,
        'sandbox_scene_trees': 0x4b282b4,
        'sandbox_notice_attach': 0x4b2008c,
        'sandbox_notice_detach': 0x4b200cb,
        'sandbox_project_markers': 0x4b2033d,
        'sandbox_gun_marker': 0x4b290d1,
        'sandbox_blur_slider': 0x4b20e78,
        'room_header_description': 0x4b20aa1,
        'room_load_description': 0x4b20976,
        'room_get_description': 0x4b20bb7,
        'sandbox_move': 0x4b201be,
        'sandbox_stop': 0x4b202c7,
        'sandbox_zoom_migration': 0x4b25294,
        'sandbox_particle_lifetime': 0x4b25200,
        'sandbox_spread_ring': 0x4b25236,
        'sandbox_setup_reply': 0x4b25252,
    },
    '19c17eaf7873671eac6b19e906598657ffedc616ba82eefcfbf22e172cc9b1ab': {
        'sandbox_controls_page': 0x4b29861,
        'sandbox_battle_fov': 0x4b29526,
        'sandbox_marker_visible': 0x4b2955e,
        'sandbox_zoom_changed': 0x4b29a46,
        'sandbox_particle_update_queue': 0x4b2851a,
        'sandbox_tracer_update': 0x4b28173,
        'sandbox_tracer_position': 0x4b281e8,
        'sandbox_scene_shader_clock': 0x4b28598,
        'sandbox_load_keyboard': 0x4b27d4a,
        'sandbox_save_keyboard': 0x4b27d8f,
        'boss_stock_panel': 0x4b2421e,
        'boss_screen_root': 0x4b241c4,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b2049b,
        'sandbox_graphics_page': 0x4b20d95,
        'sandbox_blur_material': 0x4b295b6,
        'sandbox_scene_graded_blit': 0x4b297f5,
        'sandbox_scene_blit': 0x4b29789,
        'sandbox_refresh_score': 0x4b2000d,
        'sandbox_message': 0x4b28627,
        'sandbox_reset': 0x4b29040,
        'sandbox_frame': 0x4b20111,
        'sandbox_compute_marker': 0x4b2938e,
        'sandbox_draw': 0x4b204fd,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b27e72,
        'sandbox_binding_caption': 0x4b1fe5c,
        'sandbox_binding_name': 0x4b1fe21,
        'sandbox_set_binding': 0x4b1feed,
        'sandbox_reset_bindings': 0x4b1fe97,
        'sandbox_controls_version': 0x4b27e0d,
        'sandbox_migrate_controls': 0x4b27dbe,
        'sandbox_minimap_extent': 0x4b252f7,
        'sandbox_scene_particles': 0x4b28331,
        'sandbox_open_replay_folder': 0x4b27fe1,
        'sandbox_scene_animation': 0x4b282d1,
        'sandbox_scene_wind': 0x4b282e9,
        'sandbox_scene_wave': 0x4b28301,
        'sandbox_scene_trees': 0x4b28319,
        'sandbox_notice_attach': 0x4b2008c,
        'sandbox_notice_detach': 0x4b200cb,
        'sandbox_project_markers': 0x4b2033d,
        'sandbox_gun_marker': 0x4b29148,
        'sandbox_blur_slider': 0x4b20e78,
        'room_header_description': 0x4b20aa1,
        'room_load_description': 0x4b20976,
        'room_get_description': 0x4b20bb7,
        'sandbox_move': 0x4b201be,
        'sandbox_stop': 0x4b202c7,
        'sandbox_zoom_migration': 0x4b252d4,
        'sandbox_particle_lifetime': 0x4b25240,
        'sandbox_spread_ring': 0x4b25276,
        'sandbox_setup_reply': 0x4b25292,
    },
    PREVIOUS_SANDBOX_SHA256: {
        'sandbox_controls_page': 0x4b29a4f,
        'sandbox_battle_fov': 0x4b29714,
        'sandbox_marker_visible': 0x4b2974c,
        'sandbox_zoom_changed': 0x4b29c34,
        'sandbox_particle_update_queue': 0x4b286ba,
        'sandbox_tracer_update': 0x4b28313,
        'sandbox_tracer_position': 0x4b28388,
        'sandbox_scene_shader_clock': 0x4b28738,
        'sandbox_load_keyboard': 0x4b27eea,
        'sandbox_save_keyboard': 0x4b27f2f,
        'boss_stock_panel': 0x4b243b2,
        'boss_screen_root': 0x4b24358,
        'sandbox_boss_menu_open': 0x4b22300,
        'sandbox_keep_replay_markers': 0x4b20546,
        'sandbox_graphics_page': 0x4b20e6f,
        'sandbox_blur_material': 0x4b297a4,
        'sandbox_scene_graded_blit': 0x4b299e3,
        'sandbox_scene_blit': 0x4b29977,
        'sandbox_refresh_score': 0x4b200b8,
        'sandbox_message': 0x4b287c7,
        'sandbox_reset': 0x4b2922e,
        'sandbox_frame': 0x4b201bc,
        'sandbox_compute_marker': 0x4b2957c,
        'sandbox_draw': 0x4b205a8,
        'sandbox_mouse_hook': 0x4b1ea0c,
        'sandbox_binding_menu': 0x4b28012,
        'sandbox_binding_caption': 0x4b1ff07,
        'sandbox_binding_name': 0x4b1fecc,
        'sandbox_set_binding': 0x4b1ff98,
        'sandbox_reset_bindings': 0x4b1ff42,
        'sandbox_controls_version': 0x4b27fad,
        'sandbox_migrate_controls': 0x4b27f5e,
        'sandbox_minimap_extent': 0x4b25497,
        'sandbox_scene_particles': 0x4b284d1,
        'sandbox_open_replay_folder': 0x4b28181,
        'sandbox_scene_animation': 0x4b28471,
        'sandbox_scene_wind': 0x4b28489,
        'sandbox_scene_wave': 0x4b284a1,
        'sandbox_scene_trees': 0x4b284b9,
        'sandbox_notice_attach': 0x4b20137,
        'sandbox_notice_detach': 0x4b20176,
        'sandbox_project_markers': 0x4b203e8,
        'sandbox_gun_marker': 0x4b29336,
        'sandbox_blur_slider': 0x4b20f52,
        'sandbox_training_roster_added': 0x4b242fe,
        'room_header_description': 0x4b20b6c,
        'room_load_description': 0x4b20a21,
        'room_get_description': 0x4b20c91,
        'sandbox_move': 0x4b20269,
        'sandbox_stop': 0x4b20372,
        'sandbox_zoom_migration': 0x4b25474,
        'sandbox_particle_lifetime': 0x4b253e0,
        'sandbox_spread_ring': 0x4b25416,
        'sandbox_setup_reply': 0x4b25432,
    },
}
CFLAGS = ('-m32', '-Os', '-std=c11', '-ffreestanding', '-fno-builtin', '-fpie',
          '-fno-stack-protector', '-fno-stack-clash-protection',
          '-fno-asynchronous-unwind-tables', '-fno-unwind-tables',
          '-fno-jump-tables', '-fno-ident', '-msse2', '-mfpmath=sse',
          '-mpreferred-stack-boundary=2', '-Wall', '-Wextra', '-Werror')


def build_blob():
    """Rebuild the position-independent code and its embedded constants."""
    source = Path(__file__).with_name('native')/'sandbox_client.c'
    with tempfile.TemporaryDirectory(prefix='solbreaker-sandbox-build-') as temporary:
        work = Path(temporary)
        obj, script, elf, raw = (work/name for name in ('client.o', 'layout.ld', 'client.elf', 'code.bin'))
        compiler = os.environ.get('SOLBREAKER_SANDBOX_CC', 'gcc')
        subprocess.run([compiler, *CFLAGS, '-c', str(source), '-o', str(obj)], check=True)
        listing = subprocess.check_output(['objdump', '-r', str(obj)], text=True)
        absolute = [line.split() for line in listing.splitlines() if 'R_386_32 ' in line]
        if absolute != [['00000007', 'R_386_32', '.text']]:
            raise ValueError('Unexpected absolute sandbox relocation')
        script.write_text(f'SECTIONS {{ . = {VA:#x}; .text : {{ *(.text*) *(.got*) '
                          f'. = {BOSS_EXIT_OFFSET:#x}; *(.boss_exit) *(.boss_ui) *(.boss_rodata) *(.late_sandbox) *(.rodata*) }} = 0x00 '
                          '/DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) } }\n')
        subprocess.run(['ld', '-m', 'elf_i386', '-nostdlib', '-static', '--build-id=none',
                        '-T', str(script), '-o', str(elf), str(obj)], check=True)
        headers = subprocess.check_output(['objdump', '-h', str(elf)], text=True)
        sections = [line.split()[1] for line in headers.splitlines() if line.strip()[:1].isdigit()]
        if sections != ['.text']:
            raise ValueError('Unexpected sandbox executable sections')
        symbols = {name: int(address, 16) for address, _, name in
                   (line.split() for line in subprocess.check_output(['nm', str(elf)], text=True).splitlines())}
        subprocess.run(['objcopy', '-O', 'binary', '-j', '.text', str(elf), str(raw)], check=True)
        return raw.read_bytes(), {name: symbols[name] for _, _, name in (*CALLS, *SLOTS, *INLINE_JUMPS)}


def recognizes(current, recorded):
    versions = (INPUT_SHA256, *PREVIOUS_ENTRIES, OUTPUT_SHA256)
    return current in versions[1:] and recorded in versions[:versions.index(current)+1]


def patch(data, blob=None, entries=None):
    digest = hashlib.sha256(data).hexdigest()
    if digest not in PREVIOUS_ENTRIES and (digest != INPUT_SHA256 or len(data) != RAW):
        raise ValueError('Sandbox requires the pinned ATGM client')
    previous_entries = PREVIOUS_ENTRIES.get(digest, {})
    code = BLOB if blob is None else blob
    symbols = ENTRIES if entries is None else entries
    if (len(code) <= BOSS_EXIT_OFFSET or SECTION_USED+len(code) > SECTION_LIMIT
            or any(code[MAPS_OFFSET:BOSS_EXIT_OFFSET])
            or set(symbols) != {name for _, _, name in (*CALLS, *SLOTS, *INLINE_JUMPS)}
            or any(not VA <= value < VA+len(code) for value in symbols.values())):
        raise ValueError('Invalid sandbox code layout')
    image = bytearray(data[:RAW])
    sections = [struct.unpack_from('<8sIIIIIIHHI', data, 0x2D8+i*40) for i in range(7)]
    # The pinned options migration overwrites SmartZoom=0 as if it were
    # missing. Boolean 0 and 1 are both saved values; keep defaulting a missing
    # or invalid value through the original setter.
    zoom = client_recon._offset(sections, 0x12372DC-client_recon.BASE, 9)
    before = bytes.fromhex('803801c645a3007404')
    after = bytes.fromhex('803801c645a3007604')
    if image[zoom:zoom+len(before)] not in (before, after):
        raise ValueError('Unexpected SmartZoom migration')
    image[zoom:zoom+len(after)] = after
    # Keep the graphics tab in battle. The existing graphics controller
    # continues to manage how each option is applied and persisted.
    graphics = client_recon._offset(sections, 0x1C130AC-client_recon.BASE, 6)
    if image[graphics:graphics+6] not in (bytes.fromhex('0f858d000000'), bytes.fromhex('e98e00000090')):
        raise ValueError('Unexpected battle graphics tab branch')
    image[graphics:graphics+6] = bytes.fromhex('e98e00000090')
    for address, target, name in CALLS:
        rva = address-client_recon.BASE
        offset = client_recon._offset(sections, rva, 5)
        target = previous_entries.get(name, target)
        if image[offset:offset+5] != b'\xe8'+struct.pack('<i', target-address-5):
            raise ValueError('Sandbox call site differs from the pinned client')
        image[offset:offset+5] = b'\xe8'+struct.pack('<i', symbols[name]-address-5)
    from .client_battle_settings import (EXTENSION_VA, NAVIGATION_AFTER, NAVIGATION_OFFSET,
        SHARED_RULES_MAPS, STANDALONE_NAVIGATION, STANDALONE_SETTINGS_EXTENSION)
    from .client_tls import THUNK_RAW
    extension = RAW - (VA - EXTENSION_VA)
    if extension + len(STANDALONE_SETTINGS_EXTENSION) > THUNK_RAW:
        raise ValueError('Battle settings overlap the pinned TLS code')
    settings = STANDALONE_SETTINGS_EXTENSION.replace(b'SolbreakerBotV2!', b'SolbreakerBotV4!')
    image[extension:THUNK_RAW] = settings.ljust(THUNK_RAW-extension, b'\0')
    navigation = slice(NAVIGATION_OFFSET, NAVIGATION_OFFSET + len(STANDALONE_NAVIGATION))
    if image[navigation] not in (STANDALONE_NAVIGATION,
                                 NAVIGATION_AFTER.ljust(len(STANDALONE_NAVIGATION), b'\x90')):
        raise ValueError('Unexpected battle settings entry point')
    image[navigation] = STANDALONE_NAVIGATION
    # Restore the stock runtime assignment in experimental builds with the
    # earlier SmartZoom cache hook.
    cache_address = 0x12466CF
    cache_original = bytes.fromhex('8886a4000000')
    if 'sandbox_zoom_cache' in previous_entries:
        cache = client_recon._offset(sections, cache_address-client_recon.BASE, len(cache_original))
        cache_jump = b'\xe9'+struct.pack('<i', previous_entries['sandbox_zoom_cache']-cache_address-5)+b'\x90'
        if image[cache:cache+len(cache_jump)] != cache_jump:
            raise ValueError('Unexpected SmartZoom cache hook')
        image[cache:cache+len(cache_original)] = cache_original
    for address, original, name in INLINE_JUMPS:
        rva = address-client_recon.BASE
        offset = client_recon._offset(sections, rva, len(original))
        def jump(target):
            return (b'\xe9'+struct.pack('<i', target-address-5)).ljust(len(original), b'\x90')

        old = jump(previous_entries[name]) if name in previous_entries else original
        allowed = (old, original) if name == 'sandbox_setup_reply' else (old,)
        if image[offset:offset+len(original)] not in allowed:
            raise ValueError('Sandbox jump site differs from the pinned client')
        image[offset:offset+len(original)] = jump(symbols[name])
    for address, target, name in SLOTS:
        rva = address-client_recon.BASE
        offset = client_recon._offset(sections, rva, 4)
        target = previous_entries.get(name, target)
        if (struct.unpack_from('<I', data, offset)[0] != target
                or not client_recon._relocated(data, sections, [(rva, rva+4)])):
            raise ValueError('Sandbox vtable slot differs from the pinned client')
        struct.pack_into('<I', image, offset, symbols[name])
    if len(SHARED_RULES_MAPS) > BOSS_EXIT_OFFSET-MAPS_OFFSET:
        raise ValueError('Battle map names overlap the sandbox extension')
    maps = SHARED_RULES_MAPS.ljust(BOSS_EXIT_OFFSET-MAPS_OFFSET, b'\0')
    code = code[:MAPS_OFFSET] + maps + code[BOSS_EXIT_OFFSET:]
    virtual_size = SECTION_USED+len(code)
    raw_size = (virtual_size+511)&~511
    image_size = (client_recon.MKRAY_RVA+virtual_size+4095)&~4095
    struct.pack_into('<I', image, 0x3D0, virtual_size)
    struct.pack_into('<I', image, 0x3D8, raw_size)
    struct.pack_into('<I', image, 0x230, image_size)
    struct.pack_into('<I', image, 0x1FC, 0x32F0200+raw_size-SECTION_USED)
    image.extend(code.ljust(raw_size-SECTION_USED, b'\0'))
    if OUTPUT_SHA256 and hashlib.sha256(image).hexdigest() != OUTPUT_SHA256:
        raise ValueError('Unexpected sandbox executable')
    return image


def upgrade(lab, manifest, current):
    recorded = manifest.get('client_exe_sha256')
    if current == recorded and current != INPUT_SHA256 and current not in PREVIOUS_ENTRIES:
        return manifest
    if (manifest.get('exe_sha256') != client_patch.BUILD_SHA256
            or not (current == recorded == INPUT_SHA256 or recognizes(current, recorded))):
        raise ValueError('Sandbox requires the recorded prepared client')
    target = lab/'client/wotblitz.exe'
    if target.resolve(strict=True) != target or target.stat().st_nlink != 1:
        raise ValueError('Sandbox requires a private executable')
    if current != OUTPUT_SHA256:
        client_patch._write_client(target, patch(target.read_bytes()))
    updated = dict(manifest, client_exe_sha256=OUTPUT_SHA256)
    client_patch._write_manifest(lab/'manifest.json', updated)
    return updated


# Generated from sandbox_client.c by build_blob() with GCC 14.2.0.
ENTRIES = {
    'sandbox_controls_page': 0x4b29a4f,
    'sandbox_battle_fov': 0x4b29714,
    'sandbox_marker_visible': 0x4b2974c,
    'sandbox_zoom_changed': 0x4b29c34,
    'sandbox_particle_update_queue': 0x4b286ba,
    'sandbox_tracer_update': 0x4b28313,
    'sandbox_tracer_position': 0x4b28388,
    'sandbox_scene_shader_clock': 0x4b28738,
    'sandbox_load_keyboard': 0x4b27eea,
    'sandbox_save_keyboard': 0x4b27f2f,
    'boss_stock_panel': 0x4b243b2,
    'boss_screen_root': 0x4b24358,
    'sandbox_boss_menu_open': 0x4b22300,
    'sandbox_keep_replay_markers': 0x4b20546,
    'sandbox_graphics_page': 0x4b20e6f,
    'sandbox_blur_material': 0x4b297a4,
    'sandbox_scene_graded_blit': 0x4b299e3,
    'sandbox_scene_blit': 0x4b29977,
    'sandbox_refresh_score': 0x4b200b8,
    'sandbox_message': 0x4b287c7,
    'sandbox_reset': 0x4b2922e,
    'sandbox_frame': 0x4b201bc,
    'sandbox_compute_marker': 0x4b2957c,
    'sandbox_draw': 0x4b205a8,
    'sandbox_mouse_hook': 0x4b1ea0c,
    'sandbox_binding_menu': 0x4b28012,
    'sandbox_binding_caption': 0x4b1ff07,
    'sandbox_binding_name': 0x4b1fecc,
    'sandbox_set_binding': 0x4b1ff98,
    'sandbox_reset_bindings': 0x4b1ff42,
    'sandbox_controls_version': 0x4b27fad,
    'sandbox_migrate_controls': 0x4b27f5e,
    'sandbox_minimap_extent': 0x4b25497,
    'sandbox_scene_particles': 0x4b284d1,
    'sandbox_open_replay_folder': 0x4b28181,
    'sandbox_scene_animation': 0x4b28471,
    'sandbox_scene_wind': 0x4b28489,
    'sandbox_scene_wave': 0x4b284a1,
    'sandbox_scene_trees': 0x4b284b9,
    'sandbox_notice_attach': 0x4b20137,
    'sandbox_notice_detach': 0x4b20176,
    'sandbox_project_markers': 0x4b203e8,
    'sandbox_gun_marker': 0x4b29336,
    'sandbox_blur_slider': 0x4b20f52,
    'sandbox_training_roster_added': 0x4b242fe,
    'room_header_description': 0x4b20b6c,
    'room_load_description': 0x4b20a21,
    'room_get_description': 0x4b20c91,
    'sandbox_move': 0x4b20269,
    'sandbox_stop': 0x4b20372,
    'sandbox_zoom_migration': 0x4b25474,
    'sandbox_particle_lifetime': 0x4b253e0,
    'sandbox_spread_ring': 0x4b25416,
    'sandbox_setup_reply': 0x4b25432,
}
BLOB = zlib.decompress(base64.b64decode(
    b'eNrsvX9cVGX2OD4Dgw44egclo9aKNtrVcpMpKydtQ2GQ0nHRcRB/piWm+DO8V6ykBi8jPDxeNfHXbrXbbr7b'
    b'PuVubpqiWA1gDJYVKquoVFRUF4dtR3ERsZzvOefe4YdZ237/jteLO/ee5zzneZ7znOc85zw/VQP8Zf0m6sw/'
    b'TFUTQ5IlJJlVNRQKZainbzIY5IOWqc0L9ly85GZfulhV1IaFNxtDtV6faFFKkx/+q4FVTJ8Z+tzmmz6zyi1M'
    b'8RVUWvNuNrIvp7iUfDOrUhyq3GIVYh1q6N6M0FHB6lBZvRAbqWS3T38YYgAi+yjTBYRzDPM9kI+cyBxDjnE+'
    b'vHkmhTYkn10SKbeHJJPNF7CxapuPOYKKI5hjyIBMTskMlW4CBOaHl4TWJZHekHiCO8x2R1DY5BP2+JTs89Nn'
    b'6alkqvW3GgwF1Z/B01XQUg8JMG8SlDIqqeYWI9s8FF6ZMhyf3sHw9B4SV5RFAZbtEFv77iqEj3/Xkyy3C9K/'
    b'lDXDtxkMyh/TtyKRRAhTnjILeyL5ZnpXVuLT9K4JYmdwSkQdQISR/DRg3bU2X8FbiOUaM84GedVCAlEp9kvS'
    b'XuXtDKBrO+33pgLQCESUsb3ZCyOIQgKSXlOXDAm/MAohLyQTfBA8hT03cQXLwTdjmkrKXXrmvFnwDL2J72rW'
    b'5VBIfgsBhqnibxeejle8SBnyiSSMVTzFKlgj5ZZ47opjqYlWNjkxTog1JeqUiTcaqVAtp+yMtfulQuWPWZBp'
    b'JaW3nqSWRQoX9tylZ8g7H0kQIeXpu6aoh7/DvCDQME3wvg0l9XvT8Qs4V/YgfMqXY8S+tqPyZZOS9pCwtXJI'
    b'LfOOBwSQA28G/Pq9k+EZTZh9JIufAl3wGegnX7asiFbSrtEiyG8hgw1iIt/0H6xLZUxIbs/Pu4an/scDVZpn'
    b'YZvHEx+R6sI2YEq6xhQsgLGapwFTeiFTMn+QKVNCtSn2F7Dwgjcak+gmfOrsW0D2/NnwzHTJLRa+LRh63OQ9'
    b'LXirUdA/NwqFb6Hsm1j1fEOSwTB/w0D4MoQ2JJ4D8a7y+oTCF1AOis6sBZEKbVkbXBLJ1/lQ9iuVov8gcBJz'
    b'q8zZEjrC3Sp3trCUEUpRLwUDQkcUZ6uy9TwKa8ooFswxAp66+lvIuLMFpbGfsMfROmpuXi8mb8BcGAF5DCAH'
    b'1ZmAxCqzdt7jPSr2LXG0Khn1no5RKyJ23lMs/x+gFsvbsR39EUsD5WX1VOLQi99C/qDcmew4NOyJoQ3n25ZE'
    b'2o4y93mvj5ryzTxzFJD8j+I8PxG0AuThTKg0CVqw3XE+3HTbp88C5kXNjnrNwL4M1doQ6xq5bCckGCFZbEc9'
    b'ZX9FvSVsrmS1qHqsY0ZAijx3vItPS2fL4rg0iGVZ+cx4IdYAasfMpqVPZ7njZ8kl6REGg3GmEDtmRJUbWveX'
    b'rpJBMYWnxd6j75thDonnbL7C09NnQjZIn6HqYB+62DG5ZRBz1KMGavGDgsGkYx0Ncsdcqa/f0YLNtNrRYAv0'
    b'th2SO6JX3MQdLe/EoPo4qqQbWf2FC7ajFy4AUK5MKp4c1UBhrN52tDq178e3XrigjI4AwsoaQ3OZgVD6Niju'
    b'Bu6snxSq7S5JzK8U1P51gSFTkRpc7H12FrIFKOyiInuaPjAUVCVgIADOQmZDx7ijvqcSPJaASrABniCHg6AO'
    b'bmd+m0/ePz4CC1TYH8qBRWzkjkb72tUJfQwG0RpyNMr5jX2kgM3XfBbQWgVrwQxAFKYcEoZVLI8pw8I3n9BC'
    b'1ll+DyHDanKbT+Z/1SpkrbHC9zzugPdYR/1JR73nsEXON0fOY46mk4ubPs2vP7n4Ky7VSwsgSWFPYUQy5MQe'
    b'FKfBp9+hYhUDe/GHO9WKRjPwnj5mtkQHM6ApMUviPvhOYDMSTdwRhNZpZu3MXa/uvRP7Lit312NfxWc2smBx'
    b'4fVIHSjzwtXjoWzYsH6L6gEyJPUBHGHPbkJhF9k59TtQT803XdGUM9UNNyELf38TsXCwvDJOgKa3IoJDVZcj'
    b'J9T7Hoc2PcLA/FKk/D7oKr+jEdUlc9TpAtSgrPnuWUjEUausMW3El8PcXcva1cWQIubp76T0eylbthBakzqZ'
    b'AsQI22nuaFK2vARgNVmDRZVj1RH47wgeEgZHhsF7Edw/DDaFwRUIvvStDo4Kgw8juCkM7gXgkt6FkKdpUIRR'
    b'M8XIsYF/4+c41PyeBxLEjmbsgbj7MOT/b1q0AdBhKVuOI6HnUIM4GgLlyhYLlrRdZYSjrPlMK5pQqGDK7iYI'
    b'WqJFH0hFp+gzKHp98xNYC1vUZ4nC2E40SCWIaHcTWl3zJET7HUQ+j5g1zNmkXk96rulCPQi18LZRyaj1dEQL'
    b'RYOp1htHCetvRI3vbowZraRG1AJS4CSrhEQ+v0RV4X2ke8of6EAnltgBerZB2TIAi5Vu4s5GFs/SzaBQ0i0s'
    b'3QpNl6XHcWcdS4+HmKVazML1mkoY2wvw3C3MHRTetirTaj2XIE8bsdan1bKZTcAOZWYLA5mN48LbWUbFhble'
    b'EZkcGLjQ3RQj+yKUydfXcgqXO4Rnpgtvx++/D6KD1RK1fya82I9JacpEY/I+lEi5I0Layt0t0IKYn020cHeQ'
    b'TbRC5UlQm+3Kluu1mvl3B/G1n+eZ3glilOzvHYiU/Wb54GDW3qV/TmSyapdaPAjaQNVmeMotZuYMqmX/gRo4'
    b'yzoUMIySDVFDPv2HCfQZNEgutbjY6dBxoEBE/MlDDWRVQX+QnsSKm1APHilKTy7KSK1y75uLn2BnHlMrHiVV'
    b'JKcaUVGqB7HbPwpcK03F9gnGicvKXBbmMjGXmbkGM9dw5kpgrkHMFc9cq5hrJStdC70oKy2mZyo9Z9NzFT2p'
    b'nZeOped4eh7ExEvjMMFSKz3j6Wmip4GeNYTzLb0/T+/b6LkJFZVcZtD+/PJu/Y3x4YjLh9JzMD0T6TmKniPo'
    b'2U7PID2X0XM+PV8xIq0DRo3WdF0FuSZ6j0I/ejqwlFWw44rn4E2eSHuE9A1/0gQm8NdKQdayZyLtvaWP5WcG'
    b'GcQT+zE6toaguvQCVBPYE2IlB30ahO7YPPfPiRgcOZdfgy/2Wull+1NmKcq+3CQK7BSrUeeBycieMrPlpml6'
    b'D696rof6r9wMT8gQaP2ZZni4LfBwWoXBVcLgz1uFqfhfBV3AQWHwZ/D6Gb62ChN9wrDVg6BTWNGvVZhVD/+1'
    b'8F8T6CdMOQ3xS+Kx/xh8DLqL+JnwyDDBI92smVHXYbL+G+EJUgiuRbhbbuJjJvNJWcyUCJaZibtmwI8ZtJnq'
    b'Qr1bc3tKImZPFfbWVqhWeJ0+GR6LW1qF23zw8lfT78nNgc/3uCsJsgrZzKqB3/WYT8AoSqDfmRXwvj6R3qce'
    b'gX/Ifdb0dHhphn9nsFWYcQowXFnwBYWamjIDwl3j4ZGSAWH/hJetgyn2jAqoQUgwdvpseLjmBhaymiG14fzd'
    b'BmnfdgYIHMbcxVOMrA8wP0O1fAArreMg5oyTAGyAwJMImAuAIzrNqXUAPYLQ+ZgaJaIXDAuxcBE8HhW9hyDg'
    b'RsRaRp04fKUAflYA/huFVMhGbBrwP+s9eMk0syAbB9yJXYIZnwf5jJ0Q16NrJHMP+kS+uhBFylHHVxfTS33Z'
    b'ZCDPt6xFVW+J8B5izsOiTclvCO2O8oB0KaWe6QXYH04JHeXOw0rpshtqDfCulKI5wy6GjmZxR+20+5GK1Lss'
    b'C34C/wgnPUVZlWiWm4KhvG91d1L917XYRbfBkyRkPHPsVsfNxQ5uNzulPvIf1HNSoq3NnxIfuskwiNWz5SvZ'
    b'LlQXOlHlsfaHmyeCzpafGmEQj0M89XGKJb4nP2U1SJk8JQE+rKxjSGVBx2fQpwprPoUO1xsiPvodDWSbOvzQ'
    b'92vqzu9oInWQkpAD2Wjg7kY0XnSBdTSh3RJ4lKeMkMsTqbk6XhHn5eSFaud5fU/MlMtRcRiItjRRpw5mT4RB'
    b'p69T98uIh1g/mIjGgj8MIeOo+fZITcliNC2kdRq8uVYVvAdEBt1cy0GbpsRfOHpzJXPv9HweIf6SpwzipWiX'
    b'ycEIljJIboyQ240Q97pDckWkemu6wdDm2GnqgWclPGsXXpT63Vhgz/7snZblJnncymSIkiD2Lhi3EjOP8Jjl'
    b'iZ0EPOc9QOBWgwdodZKIU/frJKKXU0Qr5DtlEKso+EwGRObc8UqEmJCTwB2vaEw0yc4dppzYHt/mtpRBVqFw'
    b'ISQqPzUY7N85qHXbQV/cPxMzUjQR+ZIyFKQlmbsm83FZwE/FUcbGJ5qgK4pL1FWNGuhAg6CMuw+AHmEpi5hr'
    b'GXf4oLmwFNGfgrof2FyUkgxN7eXnNZ3yx02k6Kq05j71sDDs/TwB4FteJHhlq/BwBcZJBYRaYfD72KaFYccI'
    b'548vEo2HTxHc6lqmtXzrum0Ut1kYdoTw1m3XvgH1DLZyEZEXURlqdckBu0UYfFLXZac0xRU7E0QH1MoMbPfO'
    b'JignFhhtNCxr6CK4uIM/APZZSWlOBc1kXaNpqdiFyzR1Y3XWoqqHUCycA4jHjluE6kUMXEsMFXtDp/5v6I7A'
    b'xxIGq8LgGi7t6LN85YXqZTeZDJLF2yYJ8lPDDVJ04Mmye9Gljyp7FfPrSgCvxcwuDjlir8h9WG9wmM8GaG7w'
    b'u7gRPY0maGgsCEInRvKUwRnQGNhZvTlAW4BuDZz3zgah8l9Rc0Djp+CrPzVeAkuDLQd7YuUUahTcuVM9Nsdg'
    b'yOqmHbQOqXgAdkjKAOyQPiTlZwVnQClajJ53qBT9dLT6ZLTstr4ONsIkgJLf7miB1JaEB70iwoNeyZmh0mQa'
    b'05LbQ+KEHgNeODA3JVRaF0S3H2LHcwf4wXZHUOoHYE8QfWxIDRxid9MUbUQM6gw6mj5AdD4FB66BMPBCc6JD'
    b'kgpuIob7xEb03Ws1Pb7vRrLApmQqb+FAifqX/qhKX+tPo2Zk6njn0ghM62ts8wwagwkPZHUbA5pN4z4juTKj'
    b'c9xHmXLXJL4Z46p1gVAoq0Ab+AHVKV3LvYuwoy78bhUNpyzDj9TvPJzopNirpF0KpZKzSlknbqVRtblkl+M4'
    b'nJp7uYeLlskls0v9KhYt1FZ4KmkfyO39VvRX4yBZJpmnRzUuvNk4a2aocaEvXimMxJEqGmsIR32NopZ1j3ry'
    b'jB7VsCgcNQminr+/MyqNEqjLKGo+PNWXz5BFXBW187ZbjOCQ16vlALEHpVvABq8E7VGvzsUMdcDLmsvaCxah'
    b'edEqJBruU5V8s4tdVq8lwomxaHAn8N78mUEMHA5Hg/rAGfKQlG04jAliLqt3QZbzouR2k5Q2RbCmmeSWeBqr'
    b'SovjmfHh0Sto9iGpIXSM+dGfeRnVdH7DnULR8+SMgftfrzY9BV499tgFD1AtPcPHmtJx1GyF/IxZyFumgNnl'
    b'bAT/Gjp6oKVebg6FfkqCWd6QNEJPQyGvVBoSkur+a8x30M9FSSVvpDLBQCNMwPRLAvLGDB2AamvWmb7B+DEw'
    b'XbN869WVLdR3P8gqNWsXjOX75bczMBRUyRtYyIDVTr+SGdrcanyT92PTNIgD5P1r6SUGK2hmcyworbC8YPKr'
    b'KHkGT/UNVU8+ec8n3ZK/GKDko+VvzGwn9mh6dJdLfYAijxewx2pXc1V0cliV6g+g19pOvvTEdvsGVcvZUUZv'
    b'0xQ56e1PjNNBDnV/gM8083yLIn9w/B+mKa5Q7SxgslCIVhifYoUcvNsKGasGciJ8zGihVBxBtga9GV5Enkim'
    b'BYLHKKX1/14dabdCDWWA6hB78UkWCOKe+stUhpt5+ghwMq/no0dQ5kpTNz6D6NHsHFD+4G7sUIJYSed0aZ7V'
    b'dsX4iUsd1w/LnNVPk2UH5NzKnCqX4tGQd1jIb4yjMSgw7Ru4IwHkmzsSQczUiV/rWVf/7wzlJ49V6VUaKS0E'
    b'l3xkikkCM8oMLj9PHmw3gqXmaJHLqQfmBrH3/aA2Hlgx2p4ymDqgJWex327hU0wcTLPBvDdzjWcp6XysmaVk'
    b'8F4808RSJjNXFk8DwAxwZ9WbsM2mJHJ3HXr4UjyXGnHYCYrgTuT5LUyKg64zatkB2cilJuZMYPkWdLslM3MP'
    b'kg8mIB/CtaaO6YuM+F1f8qKh5KB9wElDdjha1Hlf6bJQ3kwlTQw7aFbpOnDgR2aYpFjez54+WIoBtIzB6l+C'
    b'kLN8K2RCkWtnFhohTagLSH/adC3VKwxlyECFBTPwoQUzAL6KVWD5LzLnduxNt6lffkke92nmj/JUrgaL9HnW'
    b'rt7RrAvSKO7YDhyey/tSpvpJQwB4qz3NIv2Sb0sAdntPQwcVqawf9bflkfYa0aKsX3ZqNb5FAMmTIB/t6kfZ'
    b'iCbdxB0von+2DdK1cud27ni+W0cbauRpaC+cYu1K/ivqnzAD58DvbVebofIEq+MV0hprDtMAFppg/jVoDFPb'
    b'W4OWMhg7bEsjDdiCbtmCIL4Ov0G7WMEUGJ8Ypx4AsiFpGyQNGQjVAtnasDICQXQ3kTJqR3UENvJ6QJYPJnXL'
    b'ZKXJEO4DeL5ZXdAH+boCnuqfmpCwBbXClChDnIRzZyHpNjnfgrMRa1AH8eQRPH0GtKo4RZ79DfDIKMXkGAuq'
    b'EjJqDaFjeiqVZsMV9af2wVT81j44qVDQgjqKOT3skjq0SWskhVHLkv8J/TV1qo5CNfdrUrYDuRN61lVd45oa'
    b'l+UyaiSsSoqWy5JJNQ7tbFq/xPiJqN1OAeur8WvvJOR3IRTslOqajAa02SAO64xxq1z+LWpNqb9cPoj8lmi5'
    b'nEaZxRiMdkrNsRsMYXTB+xhl0mNPsQje6fjOa4w0nqVjv3oHJufhO0m22sRfcGch76U8S+JVC+L1LIlXLYhX'
    b'WzhbS7UhJK+I83ltQmFphG7Ni6JcTg6TeJNglUlyZBKLUhILRyNYSWBE1gbisKRDv9bKDXKkSv8mmUPhAD+A'
    b'5AN6MmcTidI5FCXbIXXp1ygf8Yw30ZSWqE/jyeUbyCss7EOD0IXqMWjiIPgT0uGRmQq2KdjOmSPgMWEUQxs6'
    b'bbzi2AGfacmMzB9oH+5acISxfdaBBqIh9bB7B/0wDnoQojr9G6KcvQPHZnZ2jUvBp7Sb02AV2O5do1T2XWja'
    b'CV4cbPMeFQqpR6gZUqtkhOSOR4QiFA0a1zmsjengyASOkEw8JAxb34BOxppoI5F/bYeWjPwKEhz8LeTxb1re'
    b'rZu136ntiLaT0KYeAzonhMGX4fU7eh22tZHI7afw2xB3a5M24gLpzvimVZh1AmBv6bSA/gyw+q3v1BPOrAph'
    b'8EcABu9papFKMxF+8oTeadE8pnYI5zTNBRj/hIDXMWLnwAs6LEUmQr2tQxiGIzZ+BAW1HOCACN9NBfuAyL6u'
    b'kz0DAAjHcRbiNUgqI5Yyjrxm8vOak/LSK9rvcxqXYnftNGiiUNNEMnY2g/nxM+YR6OVByq+Vy+dTU+w3JSzU'
    b'IQjK6mzCoVr5LZGmNn8FYllGYlnMzpFgOmv4zMMgklY2AzTcqSYSyh4uDGiJL6EDVrO+oC7mGp4xFPr8ftxt'
    b'CRozkrnbCj+pnYZoubq5FzoDf+yFUx8HPahtWtW3PwVF4n4+rGbM6vGv0HZ5Xtly/Wb0FkStYatvNyP4RXhV'
    b'ttwGIerfCLCTACMR8DwBdhNgHAI4AbYTYA4CnkTAzFcIICL1k+pjCHLsULZ44VuRykE9URPAJMc1o6Oyz468'
    b'fhWyRnM1/hVRaHOMoB5o/RSQfb+I8zShNzEaIbuUmYVyyyj2det27tYZrSZkQU3RKzspH0wNvYkFi8K5OJwI'
    b'p8I7Pa4og6fZGAawk1EJFB7W4VovoU6KQsUN3QEpbrLSsOdH3b3sE42bVSyoKl9qjNy6hRi5jEr1SpjRO7rK'
    b'+ajayaet/4d8mgQA+ek4YUUEv0dxlGuVwCqB5h8zocDV4hhPfrlBHGU7yqkYiuMEo9bJNq+icXb5aWMIHElj'
    b'5+cN+ClXm4yEBl7Maa5o+YA09xLrC9XTX+P0/sow2I9Z8QMM7BEcxjsbenOZtm7A6VFkKzCq23RlV0enM+k3'
    b'JmTSnfDMVN4sA30GrMoA/4cpO+EDWOX4GFOjD+9ueEYl/0U1gouM3MdvZesJ5NvZSZ2VhLg83aQFZ0bhhCnN'
    b'lFZpEKos5n3lG8qjw1yw0oqjSkLR/Tg+BLKjSQ6g7EBC9FS2nsdS7v6MGtB13GnmmykZoqgaoWNsvowTM6eF'
    b'wjasaC1rb9Zitk9mRgV37jVgG26Cb4G9uR1+Vli4l4K924lQIzzB73paKMIJb4288kKgMxFoBPFQq+BT+ozH'
    b'StaO2L3FYCi2RCbL7RYpqEXnbyEpZZoFDC/igiJaLUNOKJvPwLv9rBgzuiRVaC02xQTOgSTqjNpMpZxgNdYr'
    b'LyDekEpjBfvI3i7GJJeMjwhBEoC9GXMApc5QvJijjILK4IQcQ+goJzYqSm2YmVfU7u8isHYnR+gLIpizBWp0'
    b'+WlakwDmfdSG4R8aqC5poERb/oCexVYTlM7WpgYb9YkMK0EfAajagDCwTYLkd6nyJ9Trb66gMZHCI+IMMEmz'
    b'dCuabXgRKW7YQP29CpGEve9VnME+oDLcBygbrLPKsCc4xE5q4+axMs57Q+lw7i+oxw6qdZ+SF9GziGBeP2JE'
    b'M3ApSk+LlZq4qq4/hWVUoVhRCR/vRdlHy+SXaAamjaDuNkIoGoBR2nFK2g1Za1FPLYbgCSP0ryPzaOba+y/q'
    b'O1psR9Vt0BRCK0Yg3UrsQFrUfsCLqegDoof3ilHw+gyd1lbRi9TX/12bUwdsiMo61M2LsM8BupspAJwwVSkl'
    b'xsqf4hgDjhTlA1CYcgh6Pg+tABhWkZsDHzw86T8T+CTjjL/89IjIVmGor9jRKtkVR2uOUeG7aeQG+FSKa1HU'
    b'cnBDp00FgzSaFyEjARVj4WIUqRcjkLDH3Uo5adIUYyeDuSmxisfBvwX+B8H/cPgflVhl+Pnv57+f/37++/nv'
    b'57+f/37++/nv57+f/37++/nv57+f/37++/nv578r//SZW55vdqmv/ysUKqg6AE/1y+pQiK+bizNhVd5DYgY3'
    b'hmjQkFXgQgluUEpp3XWtdE8owwSgYSWekxA86ra8W0cNzIsZZRQHjDJL1wX6yuq1+2MNZoPwUuXyGEXeufhT'
    b'IzsbqmVBdkp9egAQzDcr8oaDmwDabXkA+9Dl4g+ZWVW1ozXERyd5fVJvm68Zd8lxAzuhlGZ89gKmHlBKd271'
    b'RNgzkqVGxd0qV6xSZEODJ2JSjjHnplCtJ78Vciy9CxmswDyXDfsjxnqzoCrjq9UR9iyT9GrOr0LHqFAv+g2T'
    b'01y/8Sebxo8e85vqZLOr4DJOpEtmXoRzuIEBF6oNs3HNDC9qh3wEIvlYKxsdzcfGcbclmY2NY6P74tqNx2PZ'
    b'6Gu4w8wm3sBGX8cd1urRtxrZ6JtprV7XapAKZTWOf2uzSw3aYu4poVo5Pyiw9hWRtIK1xdamPBSSL5ryEhSL'
    b'lTnrccPEQ7Wei9F5wsK2mGRFHFjL3fVQpK+02QR2kaYSWDC85MQFJevLqiYpBTihzk6GavnMbw/pi1HklhHe'
    b'o+LDrIodV9wHJyoemqk4wtwHlHJt7obzF7953AQ8bS4zcPcB5vCBMNzc5jAbxV8octKR5wzKzIZJLpxI4A4f'
    b'/p4MnQiYJ+H6T6hlxXkwdKLHXsDJARAx/1R44lYK/tAMdsx7SLo5x6Rt/bMYLF1b/1JmYMXQnrmxBXbXmMl3'
    b'iTcShrL1NYXGnvcfxIFekA2eMsN2lFnhp2AEIkrvF6w04cKtvMqClWZDgsEgbPn+ptiqM5CZ6sPwBFYMp/WQ'
    b'Y8y6qNXjoPT4RDM7pmz5D6SmPnUI177gMsnPEM5TzMqWa9YZDLaQOhuCEKZsuXcdrnIeDoHquE7gFAKOQOA9'
    b'ncCVBByFwJs7gdsImIxASydwDwFTEXihJgz8JwHTEfh5J/DfBByPwA86gf3WIzALgWWdwF8RMAOBL9XgitY1'
    b'hdsMBn9q4tClK4dNYimT4TVpaV6SQYhNTRykjE2iaJMTBxWnJt6JsRbX4CrF8rixcsgsfcrlA2Yclpf07XDP'
    b'GTTmKVt+Cwm9AzVrUEd2Jj4RE09NNKmDAQQJxY3JnbOEyT4z5SD+0flJ+NsvZU7u3Hnw0j/JwNr19ONsbZCD'
    b'6znGPuOHLJgSlbRw5vpBUH9uSlRrMaRw19BogyFNvhwlNYyVq+JY+6jh0p5mXF4hHxzeTQreUlEKquFJjZCm'
    b'YyqYI4iD9VumQl5Vjx+nLYLKlrz1+oRJi7pIg4HUyTiRo26grVZapCKMNK4LwYxrYZZ2Q9iGCLeFqb6MVGVc'
    b'yoKEB4TBbxA4Tgd/W91JbhCSS0By9AoSeUuJ62kI9J2JBN24xYfUDwO+/LURF0F1qK2XaG4J12qdAnn98B5c'
    b'80EJIkW1DoO1lOj74CWcOqZMnKJM1OiZyNMyoS3tkzOw3Nsu0RxpOVIzVMsm/NG2FIl9bb55F1KeTn9E2Oxj'
    b'fiq7CpmZh7vBQkLhRwZcoIIY5mRK68v1uKMVUSlvarSWGkS5C6KUpDxNWIYNBoNP7RXGgjKqje+GEWMI8RlC'
    b'HAiItWp3vLJOvM87uirDBnjqCxDE5KwIYucIuTyDFusMA44pVBj1PdrDJt7ACYm7g6q9A6OUxRBrmIxY8kFL'
    b'98Wrz4NamcscG7hjA3Nv4g9ZacaTlPxOAVR8/vPcuaPsAUjJXiGMrbH57DXLc0riens6aqUJyjKj/cPlk0tm'
    b'9DYWz3xOrlrmuSTk9S1xP1edGrW7Vq5MCAwsQfhshAs6/Ih8JoEFAzd68p8rkOIJ8sazAOir5L7DWj2XrsuL'
    b'hJjFk6N2Jwc2Vqf23Q01YGvj+ZtKAGQ7PWJTb9CWUAlV7NPoywAu1gDJ9orlp6AUivP5rkl9vZPx3GeQelGz'
    b'r/KMMEiRNh/1O7ZD2sbiWH1jcTIGngFVHkW4uJsLtx9DLzSJZ81gxcsgGVYsmrXZ4r8BSsFI1OSC98+oTMaZ'
    b'Ci6iPtc2CrJquSrTFrJf1FaXz5Of2mMQl3meChmkHE/5m2jXSHP4mtmklESzsMe1D/rI3/E1c7sgZQC5n6+Z'
    b'3wXZD5DbQTNjTupxw9jNtK4hCMFxfA1mTckwsi34Mo+tSps9tqAKF9o1S4CW1WOT4Icu2gwrt8QxR5PfoaYt'
    b'mvPYPL+jBRSb45vJTyzLho9zSQYlJYk7mxS3WuxoEfakRdrrhU2+FOimcBFWuxpdRbs3ubtRvbMdWvOlGOkD'
    b'ohuO902x4xzEM10R70hlZ7yOCxgvSvpAPhjXTTKdjar/C9R6tV/oWi+DOWpKViPD/I7g0iVJBtmXBL3Cpm04'
    b'NXmuZDWyiU8aLsQ6GgG8HcCIEOv4wO9oWL48CZA+4Y6aHKP6F0iRlyKfbb6pyroxG2hN1SafGKPEbVTWDhyO'
    b'usc1IsMWAnxVRGzXqByj4vwAv+fCd9Y0nlqebDvKnTXygXLMEu5zH6vegWUJRUqf8ZQsCvWUr6TATZVqf6Qj'
    b'owxVNEYyRxnu6wZjRVmzbRNtJ1LWKBvwZTsYJjxVhmo5iBPre1EFIamR5VirwsZKtaYtFNK/ZFoWtjf1qdnc'
    b'NaOi0ayMj4DOYbdiiVBSIwZy9yueJwbewpw7hU3QXRzgjoPCnkPMuQPIqRMqcOEjvB5glViutW04Sb4TGBKJ'
    b'202dB4Q9yf1GxeT1VUwepbAXMgVJOGu4G7J4UO0H8XMMndGdGN19kNYH1ahbvguFpoUcvrFyvs8seIeglEJf'
    b'7qxBPbxM55ca+o+2K4fAPvNIGcvEUyZjIb/AsJQZyrrsDST9cZrVpKxzwbfYS4PLxAX6zN+AlTZeq2EfRM7q'
    b'uaoZ935YuGcVdLi4sdepCnszzMLe5F7KqAjcJZQftD9pzs0oCKEl9kw6q6j4rJeyNsYCLRrYLwXtweV3yx1R'
    b'YpKwx86lFvsF6Ub5coRkEfY8YRxZXghkpb5yvgp54ZLKLFvGJMsVyYFqKNhBS3jvBlqXbY1oXV6CZ6atDc1b'
    b'5mhg7sNKkSYGPqVo5CaN047D0AjYORWPEcGFYo6ahdVxxnrbaZAMqABeuA2tB+aoRzGpRQ3kqOHOBnsVsA8U'
    b'1CZfNFRMfbG7TthzVN10PhTy5NcZhMKXNUx71fJbeOoLjcDaX3hWPmCQrvGsjLhFSY/A406ctdRS6wJWpWjj'
    b'Bmxwddqmt1pIgLt9uDWg3zsoP3XcWYsC0KCOhxSyINOEccD+/E5PNAq+T6OEMRrexkYPoXVqFCDLl43SIPx2'
    b'1Ctbt2MPV96F0NQaCqWAWhC8sZAMmEgmwXvm8pVL1VEtxNFGiyb1V29h5EZWHd76d25IpdxxT15vW6i5zoBl'
    b'oMMKoIMPn1fgbtEPKwhJ5p4bj4LaxqMmtf85NMWsuAtD3Otto34B9JaQGuRkU+E+pAS+i7pfWys2cDOZKE1g'
    b'otzc2mWy4Hdsa9gc0r6N9I29OHxrS2K+OUdnp5zVumrNqGEybXKWaduzbKWNgE1Rvgc3GbUuTtv7DU5SIo8Z'
    b'UlFwcfe6wkjwNlbjusQqm6/gYuO7AIjmq9M1QBW5WxU8GX1ik72mszvkWVb7MSmKJ8cFrrGfEkqrhD2nuale'
    b'x/pMO0EI936/r67DpWinps8M7NLs0xs+QU39K3i6JqJZuvqgUTu8wUP8CqKHsgNr+OQBiIjMzCH75x2EvXtA'
    b'tyabUP/Jh2mLn/p6GNoHt/bLdRr09+H4t1HYI3i4gDeM+ThhNmiYSxFTboKPzn4PlQBPjlcvaVslfs1dCXxc'
    b'ov295TfwO+VKk71aaoWPGB4BH2xMe+Cc3Gxi4xI7NxC5cPcYlG6MCexvLN27WLridloHrWlqbmTHQhmDcQW+'
    b'3tI8VGPuFtV7WV+ko52oIJcfpoWjv5DLqW2J/eXyBnqJlsubaEF2DBnD6u8v0zr/EHOrfNMljKXZyepSrRxx'
    b'2paPvjw2IzQpCcQcI4PTY5JqSSH9Em0/ECkLiU4wxxCVsfifxpDUFKrFraUIvqJVvY/bHfItXMLiMjyXoIUU'
    b'iv196MjMYKV428Rx3G22d0h9eUoc/PwSHKt+gUE8xWqPEFuAf4Ev2pLHR4gxmrU+MBgKTcADDhzBTN5nCh5g'
    b'9Sxqtelm0I6BF3scoIKnTcn7NX1zDNIHfuzvwQ8Gfcvb1BA3tR7WyqR+RwfhaMzAY0ZyEnAvnjqUPCnLBKn3'
    b'23jaRuCDHimRFYQNHyUWV7OzEno6WoCdd8j7wxW0P1xB+8MV1D1DHWo7JK4U4eEAyp9qiYBql1rE2/lIb0i8'
    b'lbu+1evrHcCz+yWh0z1pV7/7hrYCDLCFgKUCogLFs+pmLI7fPlI0QQ3hsVlxbWOBm/0076pdrcZlhSNBlclV'
    b'ZnuV9Gx3o55p5wnQMRAJe7VTLXZhalUc+1Gh8xwBwYuLnuVnLBGaxdr9sAE+xWLzgU6J5GPNdhnHkiTzyFLc'
    b'MCAOZ/TNOapOPtbil82Q3m/J3fqW/CXgHm43qlH3/wvbIBqgXG4hO0bbdBDBzqJFZKDCc/k8xj2rB00HwwD3'
    b'JX3xL9zFFe41fSex13wXntpyRDfygc6vUEft0crYrKuaKvSYtqbfB5phYRk2ORVD3yfV30KLEUfcF9ak6oNl'
    b'xH9SrsCcGHSaTJjrSs310s6WULbGIblBZfremujwlokYbECongO/0F21rU12wDy3FwseT0RpcMiMhF9rQWiC'
    b'UfdhWVAuRxQyhc636N6eGmaSEVn0cUvYK0Yz4hTt2Gr+Nwl1t+GBP9aj+v1rPQ0SJYFFwJx19hLUwUJhADsS'
    b'emc1uCMKNPG3UNtK+fCBWH7IaLXjGMQ5rKwZVIqyW6Os6UcvB0scx+T8wwZwBBrRK2hwLVoqFjsapV5Q6t6B'
    b'OKCGNoq7QY3E4vbWi9oH4e4a9RuoFzbWxAEuarCD6imCmQkGwlyvbOkPSalVBLbI/kF+PDsmFLrsOObJPwaO'
    b'1RPk3kA6deAsl9JI1hZELh9F3SYQuBnzKo+gHRt16hMYKKdrtamlMBRTmANw8OXk8SSLGA78p5M/AEfNC3Sl'
    b'Ykf0O4lMRncyyBz1eoLjKQe2kDLWhpyxgV/RyAkXWDRpwZLH9PIiY868iaM85Xgewlj0C94HWwc02MhfUm6J'
    b'7oOUfw8K44E3NWEspMNLNtBzLT2L9e6UGfRSZ2Ju1r5J2Va2TCcaxVQ2jKzmvkn7tiELYOv0p6aJhJQ1s0ux'
    b'5SIOHo5Fu/fqwQhClKikqA8NOYZJdHbgAJ4PRlnTjStx7yCeO9ZJGxIEhe44g4dCoILcZ6Y2z060vtZ9SxAW'
    b'c2tHF1u3YQM6vRvZ16LpGmo7qEMC8VSIYsTYRxhBQ/eGU6/mNof1CHpC9bqm0HQKtBJdqTfvbL7iVLeSf6LW'
    b'WP9PTWvE6adoYZ+W3yQUrjZhD6Pad+kmRV/oYmkHVPN8E5ZWH0SxtannVNIjdhpJEaPAtf/qAUUz0UClkJWG'
    b'tXMa1ellq5RkawvbgdjMd2G4OgD3QZDNGFb/qgFAzZ9FYqRYabiw18p5LcaSD8Oz4rO4ikZrdA3ndfQVj6/1'
    b'9Doouia6trkUI37TX748QCh6Ht7fwROiWBCPMWPVimc25u4EGBz2TbuQnlCYF6ktRz4EPoV6DrsiQX40kqQC'
    b'cCewA1QiCU9IojS1/lpNAzO1eSTlcrh0TVvKM8mCNwLy7ymngTRpeiAKLfnfhU1byAH1ztpAm1G9Hjc/dBvJ'
    b'i1G/x4gLuC9BS+1JCG124/JqcK7mduIBzYiuwTu1+uueo4F76Du+8/vlr7tMbfze8nW3POirzwHU3EI19msp'
    b'vnsGF3wdtssDY+XLgzEwI5wLdXwnpcBt8uUhIpT9LmlY9+i3deYFwoXUcC61VPtCYOAJJe243N47z5yxDw9j'
    b'CmTKl++UonPwwBBDRCAd+TxML2nYywAC6pGvejKy4qtwIQN/UtLel9uj8m7C6hGvQ7qGZM1aOnaOjrQUCku7'
    b'6kw7UUPneCtumK1Q0i6xSrk9Ii9JWTMAS5vfxI5gH9vIC0kuki/sXp94Dx3ORmdWsU0EDsRA5YtRbRVG0JPQ'
    b'XzqbVD/2WflN8uVIKZbLB2K0xoH9aHrgJnDkpFs1aLIShwa0YWSpLwaHMj4nPYUhdFadNyR4cfxVSQvJ7b2E'
    b'NVX03g6ME4p2EGsQVUmtbh8pawS20FjI7pQdmP/yV+BZ8ZVZLseWaBAfUVLvtYBO1AeoabiYmCvEUntTc7/s'
    b'ct/02noYd9j6PKvuHXgLL7X0IXdWGX/vwAzk24wvO4X2FjBvpwauF/ZCEhnEdqgAs0GdclY7TvQXOKpMyiNg'
    b'1aNcC0ZG82+uPIbyZC0qrE9qUWGhb5sA7Zfl16t30Oi3Zk+IedzdpD7cFAqNJFtCfKzLs92Hs4Hfc29zDD/g'
    b'3Q7/grxbHJ2HT1uIczSKdN+SldMRW+VoGjV/gi1SU7uCd5Tmg4Jwlf1Ns71uo+4BE7O1MamRekDI5P4vUG/i'
    b'WYW2Njvpb7GPfugiKKnj3DUCdI2zAezMu9/RzlFNymDuutBR7q7DI2CuI3+bXTzWGO1o8LZJ0beQrSmkXoDe'
    b'tBe4N5eNK+7neociToA+C8cct67EnmTp38k56o/5uBPyQVs3THlD9MFdxeQxBgM3ANFEPHuE6EI+tV6m+QKp'
    b'UvlylFCExPU4Op/34QjR95icgdb41dn8wWc6m6VNzS8Ywow0Ct4NJMZxeue+mug1qYWfo5lpl7HFiMu6V26y'
    b'4X+o3CnhVMWh8KlVLdtl6qpgaAbdzlILW7I95PHBD1EeJ3yodaCDGHTmxTjbCjU2G/r5Gew4q1I2mG/0RtoH'
    b'ShPkpxMNYvpCd3284qF5103X7oaqUPIbJtGEQotBvAksA9shOb8+Tinded0nRmFrhVJoppPbzmbggVLOBm2W'
    b'uHO7me6Tujj4jG98gJP/78CTtuFb1M9f1vfg3/sq1fa1fIOFdsiKfUdmxktmbGmRtO3egpa/HFTrcdv9tB67'
    b'/GcQ1QUf4HmytMFf5S+TMY7bwqsyozyf4jY0zWPzs3r1/f8Hof3QYCBHpxJA0nlqyPrJF2ZtC5UF6fpjP9B9'
    b'Fi7pu6h+83LnLirDgGpjJm2j0shrHk3O/0ONjFvZ4iGF33pPi/fhZkEWXBHBeylb56P74lTVRq3MN3KnKu/T'
    b'3KrfoyslWTQdV6/+qbHHvifzD6yvcC2ekytOW7p08VVDH1yyIjtXzJ57dYRwqHOptDz7e6Fj5jy6MG9O7g/E'
    b'pTiu7CXLF4gLViwQn/jx0AeXuJYsWLYsO9e5dG7PlO64Y8bcpY9Ki7OXiMtnLF+66JHc7DkLs3N/sxzw4edJ'
    b'SPyORxYs+cH1JT8U/9GlS8TcpYuW3yEuXvZj61P+a3w9caP2iDAajT25tHTpcpHeJmUvWjoHj1g0jF4QZtjo'
    b'Rx+Vcuc8CtyZLOXmZhNiurRokRaaOmfxnMeIHenZcxaJ84leLiSv04PaoXoZm7vgB8vgWrrIlS1KyyZBNrJz'
    b'e8LQ57sSLyM3e3m2uDwMmzwn97FsMWPBowv1yJ0wqClpUTYhTl+0YEm2tCwB35Nsd941/O577h1hn/PIo3Oz'
    b'5yFs2KPScnHpYtsweMceAvvsqB6CRo8H6QHPBzNxjANhmQ/S40F6PGh4MAs+s3pK0oK5cxdlD8sEQV3w6JxF'
    b'Y5auHNbF8p+AN3rxUmmJ+KN4XRVn+Al4VxC8Cl5X9f84PcC7MndXx+sUop+G14PoVfC6RPHH6Wl4/728XQL9'
    b'4/QQ73sFvgpeV7P4KXg/IX+djeu/5I/w/ju9rib6X+QP8X6S/IUbuuGn4PWkeBW8q6qLH8D7Xn1A+0+ZP2fJ'
    b'Y9mT5yxZmDlnkZT94+v7QHFKqQvmLFr62LDbbhvWI/YYSRSXLtFoTspevmxO3hKN4Pfi6KHhCKMfWbAIOo2M'
    b'OUuyF+l5mrR0UfZ4KH/3787cwfeYpcuXd9NiXX/jl0Jph7keIWWQZDD0Qz/jSrjt+/C0RU/gsiKD5ftw29Xg'
    b'KXMWJ/0A/Kr440GVYIS+V4HbrgJ3IYOuAncuXZE99yrw3+VpfWafK+CT77ZfFT4u03ZVeMaTpK2/z4cFudlX'
    b'yz/Cr5b/lEXZc66W/zRdeVxJHxsjFuzKehm7dO5V+Qzwq/J58vKx2XNyv0+HhOUq9CcsRdH9Pnz0AhfpzL7f'
    b'gzsXLF9+NbnKnZudm0Sw78NtPwC/83vwyYuvTn/yYuTQ1eDjFiy6Knzs0iXZV4NrNRCGG36s/XQr/9X+eraT'
    b'BY/NF3+Y7pX4WMoFi7I7y//f8DUj5afTf0jS7EDLT8QPGwU/lf7kDA0W8xPxJ2SvFP+X/GC7+l/wsb3l/g/1'
    b'pUnTT6cP7a2Hvvjv/FwMmuqn83P0I4vu/F/yA/h3/RT8q9jPPexJs44H8LAI0190Fzwsqj3qu9Nu/j5+WPTo'
    b'r3cXvIfd2Q1/cvai7GVLc8Ue/AU4ioymnHrCtXR1AenbBQ+LwJXlClf1lfkJVyn99eqeT63qrsyn3k3feWV+'
    b'dPhd/1U+fsz/Wpj9xCNLwfv8/+u/dcb/MefxR+LPW7qCkv6xcCTN78qYOEluwYPUTYmZU9RVdDOG2Ytnn5sS'
    b'lbmJpmlTswTvacN3l/g6PK6qeQy8yi1miBCXCI/xiaZM9bvRtLizebAz5ruCfAuOJuXeBi+40Dnv5tncYfnN'
    b'am2tS0Zoz0qcJfowjWLMaX7sxD3fyfmWZ4TCASWhUHMbC4VmT1HnpWMwrRKpdrxkmOPJfyk8BNa86sbHv31+'
    b'tvrI5lBIKX7zjGi0O03Sg9xt4JN2eo+KD/CNCdo4zN1Kce2aZyLtMdLtfBIeXpWoFJseKkTA9fPk/Tgft1Cy'
    b'EtFpBZXXGOjQv+FzXmie8s2vv1NWwLcnFf/1sZqd5ThW8xY89YnOmQfZMTViM11igYNoW4GgXcaLAsR4XJdU'
    b'T4PV6h8240hIA6MQgEYFja8ZcKZLKMzGkb/0ZbiCYxq+GkMZCcxRh0EP0aBg/Ty/43Mc2YzKuGEjTpDiur3D'
    b'uALLWSfsKex1cIvBkKE4Ps/gjppQrWeEQbRo45ZncdzyMK5dko7YQrY2ll8rX44SEyCq7SgNeGJ0PJNXbjex'
    b'Crw/6cixrwO9bb538Fwj1nGLa5X40P7eNEkRJUYqGXdNwistHE04KTZsE7AivwlXnE7FQUyVuw/b3S3SdXhQ'
    b'GOYHsteVpcjo/FrISS99SjXFapfx3gVpqa1tYfUg+UAk3r9gEF2UmrcNEst8oFtilaWdiU2T7sDE8g/b81uk'
    b'WyCxm76XWF9lwvXEAmQAJhsp/SEQhWzD0/F6jDB+vQ8HyVr2aYNkQwEDj7c7huyr7TxQU/BW4pDtxBB7v6Dj'
    b'8jO4xPYfWI90Visez/MS1WptFI1EQhlLkWVPJxq0GVPFcVwYXDR3Gy0cRUViOwS1SBOg9fpwNHMevnCB59eM'
    b'xrt94vBahSq5IzrvU8XRYDua7D0k9nmwZHLfE8XWN4yBIBWtEM9edRyWfRHVqVENCUpGJDsLbx+nw+MTYEUt'
    b'c7co7ob51+CAKw51XnFREAjzF2UozMEyFGYzcwf5Bro3aieeP62UP6oYDFOACI6Gt3h90i8VWTu1Gi9aekAp'
    b'fVKh06qPw5dtCk3a3qaUFnUBB8n5wQildDRA8noppTfB7/xIQ4Q2xdujDh7FfPjnl4WXJJrli3OZs0VwnLW/'
    b'gQdNQtbEuaxK8WTc9kgEnkkd5M6WQpzBPcRKECGQJuytqGi2AmJBVe2KRyJahdsqup3UV5OhHc80tcisnUJu'
    b'SszBPTTHgBQooHSpF6OEel5WUM1qXPJ+7dDLY+Kvb1+NV3Hsw875/kh4yxu30Je1z0STwhfO0sUkQyoC9/D9'
    b'eEbi7avphMQKb0i86f6XEDu+bC7V9JB24fWKfdsBdOGsYhkRiNKuNDmlLRVvDlwOhfTkXbwM1/TYTtsvLR/J'
    b'2ofUH1GN9QtrLJHr8DYpe6z0C55rtvnsj5ukG/los301nYhECx4DfZdHKVnGwLvMH6iw+XqcFs2Ou9TmPVjz'
    b'bXuw5hPk/em0mukB0DpCIe1ge4+vG6+vKkOiZY8i5cGyCCJcHkMzES3YKdorwzddpVXu/zpSm9S3nxDSTrxD'
    b'hXLXA2taZV8SSjXN9Re7P8a5F1xuC5DPAXKhlZ1ALGUsAJq4oy4qfMWV+wuQ30l4OFgdX4dZzDFG0ZGntVcu'
    b'wuQbh2ra/iGsNE7rKqDNWJh/yEcFIT9kZUXSkEom03qL8iSabfAefVpQVmOm96mRWh1OYRVYD+rRy1es3lUr'
    b'3kQJrX4Tt2Qdtx2lFWqDcCV5jXr/RrooCJr6xwZtHuWf8NtNdeANbtCRbjhAN2L5hDtqn+ylaQy5bCet55Lw'
    b'jE+z4sbjsguqku54D/E9u+m8TDwyMqsX/L5Hp9bjoZ94pL6njEKz8PaNWGcLhqkYyUfgWFxll2PMiZykbNhJ'
    b'C8KAj8eg//F7wlfFBO5U3tmoUJBSvFOL5a5XSpPiS/FiDTxutx5PC9eyKHindpsqlPfTydhC4bPhzZE0WRjP'
    b'SyZrjBdZNV89V5st/DUugg8vBaFoICO62BTjTVdY3VDLttBY21F7OW2nPMsLy5EUrkCaXqMvacd1SXNJUGmx'
    b'CzsrbO5ceXFPTVfu9EVotqPYhCaqL2ygWYqcbudAz+K/M0Mup/ApFmFPZVv1t9J4nHkey5+y2i+KJm9IGrXQ'
    b'N4hxuhjIHTRWCXuqmUwXBAXVB57FadegXx4P37hWqOKMdcFRFCFjJStNH9htvSet2ExljoOaSO/HFU8G5tzJ'
    b'HLuFwudQFsdY2TG8964MF8ZpPWJ4xXJZQRXiY78t55dBB8qXW3lKHHfuHFKD847Xen1PD4jqIb/QqWi9XA30'
    b'hBWN5uigPSVeKKTbhFLiuRN6fW8bj8TlXlG4gyrFjBP7B6F7REafw61EKSbcv+gTH7P5oNL0aqJpIeqv0uX2'
    b'R/IekPNroldcB6B9WuelV+yFs9SooZm36AHMcSBZi3zhLHcc0K+2gz6NO33QRe3WzrbD8y3lpywG8Wlc1r+H'
    b'h0JkBJDyjFSmPABVFT+Juw8qjsPqfk5XiXFcCF43K9DLdsjmsx21tYGm6syusKmioAMtBSa1QMEw34VHxGuU'
    b'jK+wS+0r+wbqGUbxg7yMs2h5GStXDQJJE7wl3dd5VzRfL3/WW69MS3QJXgIjFNJJiw8l4M5M0crd5iHvyR2/'
    b'FNZsoM5dWxxKt0sd+8p7Tly+8CJYOCNRgIyi5cLxm49rd8kEpoUnV93hNeH6pOpE6OBwWhUM630GQ4IBbxJx'
    b'B/H8XnZKvVwVnlhNvHCcbIGbiZycbzYIDoeZpSQEYkbLF6Ekud+7nK51Jy7V+3anvqfFjIuRamj18ke4g3Pf'
    b'+s4tdLiCRP34IKRVHq8t2qDlxrQApHNjSKgt5ZkEsZ/tkH6EOu7z+IjINSC5nPXh3WSbDuKln+I9NENP6yBx'
    b'IYKWSKqOVbgL7xOk8wmVjMF64K/X00ZFuo0vJI4Ei/Uu7QI+PI2XO4JR2hmMsUV08mIt11F9olXYs4lQce3K'
    b'pHW4iN/RkoH3gK7OmqZxJHx9YzWrxenlbpqp68bGBE/HXKkPfNP6H8fHtjdioH3ymS1t56pTb/ikEh6f7pzH'
    b'HKeEPY5TbeeEPQexFaTe0DCPI6xOSTGB3OPdjQWoBdjZ4sk3fKx1bD0XA4PCUt2vY+3Mep0OM6WF5N54XLat'
    b'JMBTPcrpJtfL2poHWjtU1qBVzadYNV7EKlhp7UBQEZ1aPdbEFaSgbFmNS9VPKcDpF5CCXcaY2s0OWkQ6/LZy'
    b'hVn74lb9N8sKJkaV2LfEElG8NioRQMmBf9sOKZvoveR5WzzUafEgFLhoKWgLKXtMuEqHEpErI0rWjmyChHzN'
    b'JmHPoRJLv+KHeuugsfJnAgHMcmie9CHfjPmMws6TU3EzFC+m0HliaE85vv3vyKnhf6clp+OZewcoVWVL+91Q'
    b'yPS1GoPo3FzHbshrhrkkwha6r/BezJpoHiuHrNLZwGMlY4y20yMK79KgKfIlhE6s+NqkjIkwXmKOnYqjvHhG'
    b'3/LRzPGKfNEuRnH3zsCbnvxyY97t3LHTM2KmdIucvwO3u+fv4NIrrduVMaA/d2PYSmOC2EsZE0mfu+WD47vd'
    b'0Jnp4mNMavbf0AbLpRUsoqSUYgWxi7jMYPha/ezSh1m7thConulrBJ1yfqqBbWsE/q0cajtUTr7ZxV7QhKVU'
    b'YayUjpYU1Nc5odR3oZ6lKtFQLf2kj6HNBQv8D1nwGF4zHWFc7DC3bu8ycBp3oIHz5Q40cHBNOrgDLdo9CjMZ'
    b'HQqPayGforXNcnkjrQxLNokByNHXtKSZpGsVR7nCUPA3fSWbRmB1FMf1SpbbzSAaPmU9crpkUyRmxHcGJOJo'
    b'SVxs8eQ0sw6TPxc0QDREsUv/nOdPe3JmQtkqdM6ndu6iUIdhZqtH7EAdVsVq2XvspGrgxEcrO6ltqMaLOFpK'
    b'QqHpNt+sroX9avA1ZPp3r2kuD20uUHZtuhutbH3B9bkUdXcJrQt3Bu2XoP+Qq+PU4+9oewRPhzVH+D6XF4ne'
    b'34geXkOh8Hs3Aifc2nWetOwNMl+ypkwzoHdrPiDuBlRKc9bRalZtk2BjseMcLiAeAWnjVr9GGjxQ8yBhvgZP'
    b'FJ/nB92TVO341DBNbo/O66dkwMcnBjCo8a4kaHfSx4E+2iqmXb/cSJRx4WvpQ5CK+jlU4hR2VqN5yzvdzduF'
    b'h2JQAD59FQWg6VU6dMDmo87BqqwV4oA3JXFG8DZ7Q9/dlBw4p+Q32Y4a27nTXGKJLbZYxxQeks7h1Y6sXn2S'
    b'UdfU3cl8GglX8VeRQ8ng5gJbFF6DTEqiDSk0BpJGy6cPK7umYc7pDl9hT3I0LgYfawQDyu6okXopu1KpXHXo'
    b'w5casH+JYcgtdlbZxXDPYCVyMPXtUGgqmDV2J8V5vFucekz2eHE4zq7OOFaIs9Bv4c7D0zyrjA/ihr5df+oW'
    b'sRkjvqBH1KJ8/BaeCSAf3EYWbdMsW5uSlgSVdBLb1hklzVbsqK92nDbYL0h9qh3104sdJ6sdp2bqFN1NaaoT'
    b'6RkUZ71GcC0QnIpjNXv9jnqXOEe0teHG0bG5S/2ORmkZSExaEsRW3PXkOB227zyo+XtpZC+CzVerdhRhT1qH'
    b'y99veQt3uEVKh7Bc+YdtbcZ2MMcUGSsUrEtF/oS2+e2GMOhTb/x2OJV2ZJE2QHVA2OSoWXg8piQ16bfFDmj2'
    b'ZcZKTOD3WgLMD71dDVQMXYVadgB3q4u/9OTXGMRBEFIV7p3rruyd8XqCupC0m51VV3+Hphwer+1X5LaNtIKt'
    b'Tl30nV6Cg+qcA/qOzjpIY/IB3PWKO1EolX7CHneVFpK3hvbn9RG8tm7WjhrxCshdxYBXNHfaRsM72OKVgk13'
    b'kUkr5wcN4hg5FCXej9eQZiV5T4u/tvkWBm/EQ0UOGY+XxPUDsTffF9dHih4dOOsZ1ccgXgOKqZd0GiKM5ckj'
    b'gFygTK4JdSqnI9Q3rf8r6qdtf+2ysVpy4pQtdcBi9faCUOhh3EyNW7dTbOJIm28frjNRtkyGYPZp62v+SAxA'
    b'G8jZmmNUOzzaGs7+dAm3MS/Gn2KiIYkUc897n/F2RdWKSVfdAM+J5AaqyR59hdpmme5YcOBW7Vj9Lg/ouH43'
    b'2J5uES0Zxlass1hTYo+Fby71nZeR4GF4gnudJO9LwH1M4q+FYXLc7w2G3Bv5tKHe09K1wp6N28nPvQ381Bls'
    b'eCR5pxWToqyvzzJqdDtPVXGBzTxQ2UbXcVyHl1xaC4ZG4nb3gII7/KIa//5XPGHlS1Aeoyn1CS+j8kBEN14j'
    b'uli7RpRLceizou+7OIhe8HmwEmoRqQWRAGRNRsysQYh+Hpzmj7WLH7KqEDoUPk5qH1nJowDynJXOqK4S1ryk'
    b'eewvJRGgUVizUQMkwP8yq35x6X8g3lcIAOjUs9pH1uykVmFWozDspeF4f+ksCN6VSETOr4D6mIp3lU6dD9me'
    b'mp4I2P/Ubs7MSh+OF5wKw/gIjDUYYpWOolhHVvwCcL+A//cB7QvtPs/YX8H/LFMgEr1q/RZ0fWhHveb/UPJu'
    b'/D9d8uLk/Tu0dX1NeIHSarotdnV4CIAL73yFy/Wi3tmtj1wcoDEs3LQnFKIOtl9kzkaBbnJXwGYvfdGIrVR+'
    b'ng4s77w3UsbBLFr1icePN6n3XcbNH4fwbm2IfUfFkxHiPLxrMBmP/S7foV3HN6sGhRErT9YGOkAy6XIM7WNN'
    b'aueFqrd9hPADBMdRvVk4IrIGL14VewtT1tRto7EL2fe9bYRq5HaUHut2lJ6hzFnDS2hnC3Q5h4TC83gWxX66'
    b'PIMdFwq/hE8aXcKh9dXLtLGLm3m+eYi/IIQDeCvi8MrMw6Fa2yG2DqM1vxGBbKnjW1YSW9aIPdmyZlUnW0g3'
    b'3/Id9Y14lyGOAqlPClJfvg5zlGNonkMdIPYLKM41fB1uyIHW0/6BJtOOOryopQXYClm6/e352thQVUHoWo1f'
    b'i/HmEULCqxSnEi/xzSrjvYt5A4TBeGXsCeBe6Xjtgtn39g2OwS2AwuAjOHagX1j7njC4Vr8rkk/WBk9B2Ge9'
    b'lKFFauRblmlJH9bveOFZ2s0n74F6SOMOc7dLahsB/JI+AntOayCzXpqhETooDMZg/Jdna/fXynN/30n5ufna'
    b'HZgvpWu3tnwsDPsiDxvzS4s0ucA2cZAYVqfxEBvwMm1w11kT9eL5j5AUXldZulIj/5yo/Zau0pJp6LzKErVI'
    b'I40zArkGjdykqNkXPsIOa90GbUjrGrpWx+qsmRSV9FoEqjQLqrQ1i3Ao1r/8PmHviYp/49XBpXqJ/agLO3lx'
    b'Slc9Ffptntjs30dZDpjDlcTzITXcQ1XgX1b3EaZ5K9VaLCY8lXsAZRIyvFArJSSP99w4INJaLYvxyMxiCMW7'
    b'hOW14ZHu0Aldyowkvt0vQlS/fBH1xTfwdN1eYkC3Guxp+eJNK24WrKsHoUx6huJzYxKGpViZK06IjWw+ounD'
    b'jeaIcKO07k+g96lrNmg1B+4iVXQHvL+RSO/WPwzWfl+N137/YtJwzmp3/kwFoc1C/I1WgmedRTpxGg4wMPYp'
    b'HOxcbu66i9S6cagWSrcaW7QapVuNS5K0gA/wYmOrdjMP3pBsfXWQFoCaZxxq4ne1W6djI+nyvi5PofpPqDyO'
    b'/UlTHg5V4b/ahEdctXbuoj6NO2N88js+UqZOVSm9exMZZHjHRJO65GntIodz6rZd9AZApTQVUPhejKI6wwi2'
    b'NlUCFJ2S1A+JvmIwhGnpMSdj8td1Ek3ZpR1ABMnOhBA9cmfqwfww4vXdUp/flfpHYQRl1xrczNf6BuaAkkXr'
    b'd3mpfvkDxBIx5T/lh83mv5VqZrOqnuyKk4WR/tAtkoyRcvK7TGZVfbULfZYYVTJ2SSCyZKxZ2XUcohX6kEBl'
    b'NwJ4CZU6RCcADiyReOwNnEdVla14bYX6AXz5Hf/CNcKg1RV5wCZyr8SkJMNU3FEqa2dahMcpWfDCWVysrs9H'
    b'nIVkit3nFPe/1MpV2iWZaR241WeLz3YUbOqRRcgoaSC54PLlvpLFdjRcMZvRk0L2uRvUff9AO7VBSQNPpRFn'
    b'D7E7lfProRPFC2n1KFIvnlrUK9AXKvdyX8HhaITPpVw6jNe4LlB2fVtKPc7Dcn4tOHBqKc6FskpwiB+SxvG9'
    b'iTTLJOz1QXrAiAkmBo7ABAt3NNgddWKisNdor5X6e554EBffuxsqPjcr4sCBgdiQo6GgAtd9B+o0oshc7I7q'
    b'1Y+e6l41ApQhS85v7AcmodTY/P4VN6aCaSnvo2KwKu428wLcACXGVI9eYmSTC5YGzNWjzfgWQ7c8ln1LV/Bp'
    b'U9/oiOcH9UkttFEefx51zpPP08hNPFnkNTRZhHeeMKmR34sb0Hrvw/G2gI0XpGI39T42OBzRUjKDcsc1AlUN'
    b'7nW8CSTjH4iyz6QNpOJxVPqsQK8gukCxkhO3Nhak4ylUbHwMnn9jrfgsDvczZsR0bm2cHKNvbbQdiq5lnFI9'
    b'yXr3pBjEQa1v+tNWR9tRsASCFy6wE6wamdiiDtivbWp8EDv+A7swwQl0KWcppqNtvApTWrYfB1brSZgK47t2'
    b'w3W83qlfIjqhytOX1MO7cR4kIm+Ivj/O2YjjMw28UEbuJV/YvU/bHdfANhEkYKJdUJCtvbhN1xHeDzciWrP1'
    b'0KZND/wCHc4bNWjXfrhR8LVcZAQNLJK/McuXe+fNfcUozdYwFVP1SJmQfifsLUyhy8FLE/X5rVg5nXisnQVE'
    b'jIS3gby0OFrrhILqn/+OOcIRYHX+PhA88oCaH7gc3tAWZlLuniv2p9n/gKMUv/2DNlufwPBu2RZoC7hbpV7Z'
    b'+iI29/wmtXWlNgI4IkobTq63ncZRZ9IrHu+zNOtFVu7mSvlSf2Gzr7BSvMXbJv0at7+3kWOn4v4a3PkODXz7'
    b'StwQlRI4jLMVf6Y1GS3auFzyCm2kTigs0SoL/FHH33BCsC6SVUqTleTncFvk+H23Yj2/VLF8jF9OGKiZ36AI'
    b'OnJQX8uFFlAPg+27cORMTGD0a/NVyzgkZvAXyuMs2kwT+J79pH9zwqflJtLt9l04jCvewuhX2YUDq/twQwO7'
    b'0PoqbqRdi7gc01TeGI+nUVyO0bcvOup7XtQjrK4mMM4xFuv39Qir3wDYyXw03zzoH83jjnNokjScdDR4Dluw'
    b'nPOgCZ9cHPw0v+Hk4nM8v0Hqv1DGVC3sorG+eG2v6y1EFRqSUozjPiiSd7fox2Vk4j6+s4oHByMy6MzAf2nu'
    b'7v24Q6lD/QMwOGDDZKTbFY5llDuyxSjgnHSrftvRQ+2hEGka/dsKtLUjFmnTcMdjUn89JAdo76NzOOrkjnmS'
    b'yXYo8L7cMVeKl/MbDGK0Zxcy3BhY7iE2GgM5yphtcrsxbzKEG6/z2dpkX2+5Y754HauGt0B/itbfX7gLKwjV'
    b'VZq9OvdMoC9AvuqjQQItGm2tMo2Ba6tljXY/ZYyCtAcy+XlLZ96fvhAKNT+A1dSRJ6yhWxgp6SivdmLG6r1G'
    b'AhmU3GJJYLuKMaqWWuBa6lnESGUMY7IWQJJDvYjcESHGQBvYtQEggZtZZYVqtrVVnDHJ4N9hcIww9jgrxVC5'
    b'3bQiAnfjberKlyUAnMPyNG9FDdixWPBu04QFqknZgGc+Yi/ylKTtLJN3aHWubCjSQ+ZIqO4QbGDy7GtQ6WXp'
    b'8xgZ2Nfs2m7Rzgg8pxa+pjdePHbmEME0AVY/eZW2kwHOO6glg+rHO8OAdLAEqAdobgM3SxmzEXmbIncswd3T'
    b'WKq3+5DKTr7QppUyMJBTAd+O6oJ3K/AvzkBF7CFSm+TGS2KMXAPFfly8MfAbuWOReK1GlFOUikYTdLjRtXJN'
    b'RIYevQZkspnMgI5coXAW0AmsUlbjTXq47/rxgo71uCjOzKihBHILOnAmXbqZl+K3sKf8S9IASq7RfgEr1Fgs'
    b'IyTwYEEHqm0pVm9hnt2Rt5JYJRV04DizNFgPsB1VUo2/ZVaWYWIZ5kCssjqH0o5AeXuxq5hZWMyPoLuehGeT'
    b'uFU1EzKe1fzWt2hbhjXvldcCq6/jyq/qsk00SzUjEmeptmOXv/lFeKr/WQy9oBdfpWm20y6u4KvifQUxPuWb'
    b'EbPia1OK+u/FeFMqwYXYwvvRaJgqX7pL+kDx4vv8JDwaYMumMXSbO8ZS1k2GD3W7B0cCe1xTSTY7q6ARsH6Y'
    b'uapfbKIhI+wd2pXScjQlP8nV5Go7zYuNCPeBKMClHyLCW7n6aS1iPqjAIk0tasNci7rfYfZw5x1m+ebwHWbC'
    b'nlrpHv0as7oxndeYYX7PP6NdYyZa8Lay4i04mhKIEfbQS7F+f5lavAXzpS74QldegQhbj5N41d/iCjh/Sikt'
    b'QaHNsNDV19Kd9XJ75NOP4KCJluWiVzDLEwGwfofmBIKqh3w/wKoUvIy6AdrLxIA2GljPTnYulGuCIGUrjlJC'
    b'lNQXGpT1m+A9Jy5TtT3TjeVadl7fiNnZvVE7pFh54SBW78mClgwUB6pkrQK3YgWqdy8KHwKAJtwavIpeeTth'
    b'Yg5OBpME8Mj7UV9KveSnTFGBPvfThfJm+Hh6RXwgC3q6yfBukCbgJcJSuvyUxSiNyVSHefAKwR0QPyN0AmQJ'
    b'31zha5m9B5DuZh9mLHxTvIIZy+SUZKg2K02usuL5CQU9B45wDs7/LIpRHTzV77DtSFbajRsVbL7BmAmO/0Dm'
    b'lw9avEfplnD9YDj9KLTwve+FROJZJLE/R7v3XfE0BhJwb/s57ar4P3+rGcbqbMT1Zz+rzb8VtCDv2CUVm203'
    b'PioKsblK/TKH+CnFFFQl3HaLsdvtmNo5Y6qZ0r7m2fCe4vPqvTl42yF3nmdVwOUn4o2iLVORl318C1443SYm'
    b'QjFG5ujnC11Lm4rjLusdKxn19TlYRhxu7Lq/8C8bMJXX8dmC622Z0kg2nJU74/B07811+Al8U/B2eOZtwFns'
    b'vy/AaqEQDeyPMvh9Rn3JhrcJQFJ/+WKk1JfPMt1+Y8ElvCR5xa85xWbOOAbkKR3mMHNCZ5JFL30Iz/YUF+jG'
    b'hWWffsrVIMi733seUEGgDRWXImxHy1Dv+73tALub3r7FSXF6Q1vrfnozwRseLGU/Jd7J+/FRzyrpRnaACMmh'
    b'3tJ1/kIF35NRqNMj/YVEZDTugGU1gfeUzRiomFazzSoVvwU/HeeZF90IxYvAnMj5WOyM0JsNxBDiHxWq61JY'
    b'q7ad+/71KCJj1qPtW9CS2AvZXXeRbjqdPh9i7QwGl0SCiHkbADgf5wgylKI4vFIxdDz9fnQmhKJf4yCpt+mS'
    b'jsC89Rdxor2obguh8VJc+smqlaImtKQ312JoqBRXhYZPuFLWB3EMgYImZoSOskolLaRTP4TDyEe1aEJhubbY'
    b'W5FnmyJw1SaBmT/LG8IDnGxHA6MVbwv0jLjtnnkxcEqoNCO0JJLThw2XmZ7glMN53JQxz17oRnQpaoz9XO7X'
    b'pLXs5yTQDeLkeVwLmwcf14+ZJ7fPkJILOuj8ghHz5AMUZpB+o7EmxzAfTwXMicgx5PTGLZXJUMRV55ZEoice'
    b'De8JrUsiA3HQ3Dnxt6Aq2QwFkMzdr1rXG8CfFQz/u0LTyahPrTwfWlsLx2kNnH6pmKdPvwzM0adf8Cw7n9g/'
    b'PAMTXfBMAlT2AyuuQymWM/52p5Hl48J6h3X6LE2ktTnnSks40aGUqJ0StUB62sZ+NVNLChJ9dQGZYVhlaFcU'
    b'PEEpCEW00EpLV/Cuo49RlIkl2g2n/PeIoc7MwTasAgVtFau2fvUh72kc4A1GqdO8kfZI6T6bj08xsZQ43pu5'
    b'BuH6srH/X2fXH99UleVfS9KmWH0p6oAI2BV3p65KqaBDhdJfpD+ksaFtqEgLpu0rRNKkm7zXUseObdNQXp8R'
    b'RlQYVh3GcXf8tZ+pDOsCorQUoWh1ClQpP0ZRUV8tn7GuKEVcs+ec+5ImpTjO/JGX9879fe+5555777nfi5ZH'
    b'SoyyFKhJcvGtSg4QZiux5K1ALraQj5KhyQgSAXluRPC95XpjYUoUlVPDFKPa7dmdcWofJ3+KVWZQr/80EGBi'
    b'p2d37fTXQvQJYfTO60fpQ2dG6YkVfwzRj4bo2iLfRwpW5V8VrMok8oM136tOFFhdnlZXrEZBM4x1iSaowepr'
    b'nY/zPWlYyU1KzYnnfUhNfWOEEM9QEvpzLWhsnltyC7x0dw1Fy+WqfDz1mXPg5lmaVmq1WusL13TFa6D+Ftxb'
    b'OK1h+qMEnoPN0XSWbUMkrOaacJfAQn4SwQ9NnofljrM0GVXllnMMhxByBNneifmQNw4zx9R16Mi3yAwnC22v'
    b'1FTzWbEWjehgus0puo1rjoCqdEbJMBAi1xmliV17OzCaiyNikv/uc/65wN39ivnM/Ks8U0AirtDJ8Ua5zKhT'
    b'6gyyaDQo1v6h/qg+pfyMIp1SrAMB0L+myLWkhK5HFbN8WPYOs+V6cy/ineCmoxl3MvUdRX/kwnAx8LYN4Gx1'
    b'YTs20WJ4qmIltor6djWZekwLdqGrU6nA0hXL5f/FVYPXjzCzj3A7jREZY9G343jYaFD/tZLZQ3TrO2p/yREU'
    b'yYDqYfGma/HK3eJc75cWLfKblYXyhdR7dOJ0JYEhXy89oiFfS3p5svegztulG/pA/pUu8pbfYrWRkm6XQzIi'
    b'nmQE7dCcU7dVaALiG4EJiHMMTTstWLq5igXVjNua9yHkX+oxaaZ35+ME/jfpYBO+sP20hKYtrFrpn24M6Vjx'
    b'Ail/8fctX47Vqn6+PhDQc/LoWhzoSknKL2RTrzyiPKxT7jXI0oBSG6/kGWWpH/Hnn8bFnvp4WepL/UBa1Zxe'
    b'klOcIq1sflhXUlRUIi1NNfdLS3B55Yh6p8C0668gBOWYb/0sDu2gp5PR7RTedwxdcg3+vEDzBRjfbuDb3kRK'
    b'+YB82NLczXVAOxwd3I4Jlk5JPSrZtdRskFpxSWYJSKw4WrWAxA5VaRZecRGW1hKlbcS0H4DX+aUG3meLw+ld'
    b'e9nk+KaLVTCvPbn+KSMaBWZ5v7tCUgezwDm1vI/3odklS5H3ocIBqWbmmyHVY1ww1eIqph7xrfFxobuSY3jf'
    b'DwgavdKgvIEggM0XyQ6+bdBACFKtH8F/6jOIFsi3voeo6fQOslRQTL2j9rM6LnQ4hE9qOrMF4dXPf0VHRKz9'
    b'uD/Xbuon69oPOxLJNv4v3ouVdVexswNoZR+yvUXcP/lCEZkc454WOCqPzgvubvpO8k/sKwr0DeYjVHupMfWE'
    b'lKhVdCIWOSu/QJqM6Hnfqf8N/D14I2b/KN+CK2nB6mlj1bPIal7G+ybrteqRzX1qSiXTvPjWL2JDNRStmKF+'
    b'j8eSuTO6vQuv83Ohbd6El2+zGg2gK8TibArRoV+BN2Ar3vs8BpD65Z6bh70j0/gNW2LRLBZy9pVqfREnqW2x'
    b'pJglDD6FF8H/UJJ5z2K+dW6s1p7ZUaMZTkZBWK9r/qG4NNMizYRI2OpdSwVjozRMqtQgb8QeNpgci9HlmTIL'
    b'pBms+lYa1NIKnN4w+6n9b0PFxJGvpYX52dKD4MF78Ub+8U7vxUIGUBvvz/7BOxLFt30cE+Sea7XE+mIieLYr'
    b'hkzp0OXVmHA03+dj2FmwErzghW/9DYvoAa5Yb3mpDnT2wbYYVlO+GTGYlaLCYuDWScwbK9+ztmBzLEdyOMBq'
    b'dLBjdvO+hehYaMCiCS9A0WZhxCd4n3nCaBVmTmANBGM539qJfP5dSb7ZxPt2RFMz+ZfGpx7mfVMR4q/e4P3B'
    b'IIlKbry8j/+fga4vjPL7cR+AvP4umvcd1rPbCw7B/wvfB1ATeUMflue/3h/M8x/0l+b5ypvYRRC+dlzZ3VrF'
    b'zsepa/4M2a4PcqL64v3BVdlKfYgNJ/A+q55QtU5fhKEZIQOLMKwLK8mLR3swt7nxazqrovpkLwpf+LxK9s7W'
    b'wKnmEv714/SkAZYGMlR1BtTcVZCBybQ21xctPYjxpAQgJtnr0LJowGReq6Vwq6MY/KZFp3A04PbL1tNouHKK'
    b'RmCYh/fi+IgLsU0dbNfaBO4Jm0R2TkNZy/69DzGcQt4Hc2NucDMB1P0frnzdp5lji7Mx7UegPhQlj9Im7DQv'
    b'naryLtKOyRBfaUdr0JKbGUUoGINowggWY4V6MfNDd+BlMZOxZnBfg9UJ1hBayEFeYnnfl8gDm9CufRcepxw8'
    b'EP3TS7sgvLRPsarDAm/TCoyWJurrK2l7yfs8NQyWfzM0z8taRScewuX3vijeVz2BUfzo/wRtEahvYd8lxv4u'
    b'pygzV3KEGE9aEWS8WRNGZRfvQ4Ongy1NGnwSDGDe3Y/QRlhLK8MfllvWk0Z4PpolNwm078EvoqkPtcrRTB61'
    b'1sKcy19qQFmaFz3ar3AwwAEuq/BekFPRIVnaq35aHhxtnokOH202ot3KrwyQ4Dotbl8j7Qf1gjAQpzApuobV'
    b'ubdTh52lPJoyjnEVRTOh0ZqG1dXYr9xwvjvD1/E035oChPk5RpaLb7szxOu+zXnIIF6tPKmyEZCAVlVhO8zt'
    b'dn9i8KBzYrgznqpWc7bjKl/Xl1d4P48FbxM911Wfz3moM0pMCHn0F05Ub2Cx8BhLY3R4LJMImBScz3dzoBmL'
    b'M8DbNbsmA9Wj34U7JyGv6olXmK+mKPI1edd1zNeUCF87wJfvZMPPvAFdfXgmpqtbtfDcNL71Luzuuz+Zumsq'
    b'Hls2wuv1u6ax6K6PiE6AQIOI8fYanYzJMYIyeEI+3qUmdH1skD/0no46PNj8MR2fXUcHbwa8Hxm71GjvaTQP'
    b'bv4cV7lE/d5Ocop7SzEP/DPP5VXE9cknur7Qx/VAWPBBn0OxXV/ENH+Cx96BqkNq3EDciJzzEIijnMTBdZgl'
    b'aUDOM/qfzOp9RYejJahwa3UyqHCNA/K84KLIx6knBvEmHhoDiwoLQGz3juDKOQ7z+c8FAkMLmeD8t+Xaysms'
    b'IP9LNykt09gsZCqM2dK1SiGKC9XxOwhlAO4bfOdbWvtiN9aEraGVG2AGXez3Tn/3FZ2mYE+C6FesRDbEfU95'
    b'32gn66G5iX87nngiqSFTj5PP+7cTHH/LI0QjoO6WYXqepaeBXL+n9xF6TiPKfpINX7+Uckg+L7fPIwzqAkJY'
    b'JzFIB9XkdjpH1n4vPcvoeT896RBaOwEgtxMAcvt6epL5WHtTCKmdusTXL+HS3wBtWJbZRjcsw5bN5RG2cF7X'
    b'iAvnDzfSKmWZcq8OJaB5j5Iul3fKX8umneqvl+J0c79+Y2VrVEDaGZA6SxXzHjScxctT1BmkRND5sfdI3u1P'
    b'Oan+131kb6dYd6CM2wlylLbz1j2GPF2y7hwZyBkf3fEbtHLnZ/XwLWspLB7vT4bfKpyVrNShLSO+zQNBK+3A'
    b'L51i2qNs+T6KjdhoGJy6Fb94H5qzyz23tCCvekeq+LY/kOL6Hp+0/2u+7DHNxqYFbYL4pLfhtZ2ZAC07Aj9I'
    b'd9khkPKaPZTx0Z1sYb1O8Jt6oDpkaydmYRs8Gp9DC63n4SG8jIZxHarpJO4amHrwEhDzHrR86+ATWnSkhQwo'
    b'jaeAgl6NGMiIwY3SNnk7GhHJu9HsaOgOHHqgeAkvMuujhGeZFVPCVmaxlLCbWR8lPMYsjxK2T9HoSSRUsX4b'
    b'Kfw0LXyiFv4mzd+tWjhmgmQEXuEYpWUuxtBC1g5UkQjlLr99c7cXpiYGbN8llSH+wZ2N4JoPzmDv/CVOI7N/'
    b'SScNgtNIMvpTy0rYasWA2lFKiNdyt7+5M+GjKLyb5aSYFDr4OCP1T5is9DO5R62/F0Eeb/Fi3tJwhQBtTY1o'
    b'nT4As0f5K5yXjy6r+htPgZgbUQ8cDwQCf8JyyF+VgtfRVcrQmpj/QczoVngu8ZsN3rNTINpM5K58g5LKmh5Z'
    b'wLhpBxvsgQWWIEvQlgqf1MOXKIxlcdti1mGehld1bbG2YYEhe5iNmbIH/v0daKmnN577M6fsNRIk9ilm75WA'
    b'xpQrkMuUTmZGqOzXLARR/1B6MfRvm9j02ayyrCSYzvpNp2E6b1EKvw+87zepFrxmEt77Uj+UzviF4WWjxtHP'
    b'NtD6NzwtsnlE7S/S5vI3L2WZNSjmEVpKfwXmUvctpzWB9szpGHQVBRXh2doppitLDB1RMMu/UylaAH/YK719'
    b'WB2zsuY9OE2aCt93L0jpJE0Fe/DWTn5WF2/aF3ZTGKt8I0U7vSFY+dMgZiVKadDBNBIZJKUI1/b65QP64buf'
    b'54pKA9IACWdo9GHVbSVgf2a65EYpdxCFNaqDGguBencfM/OQh/HQipqyFE26NpLV2J3KBrzQATTKW+cXxks/'
    b'B+7aQFvYFyrrsQRtO1hVo3ZnbNupfZzx7mWqasMtbfNI6e5hJpPEE5oxJYqLnqChJDYkmWajqWr5YTKSLHuL'
    b'Tzqs2bDCr2wfBn5c2/3Ck9FezeyzSztS7d2jOZ4dsiobFjBNePHNPWyxM2s0LTTXXKFoZqsorhQWLXIYcRly'
    b'jlHpH0M86zef8v+7/gna7pqyiStuPoAHu2VzfwCPrgKPsRPaliXQXwPvw4je9pSmmoSxGDZpWj026d312PGN'
    b'CMoqTcEV5sZraNGWLg8xGfECIquF9OJuHAWG1UVd2NK4Py83XqM0DsvSFL939p7/5HD/xKrKjfGy1aCd1QlB'
    b'0R6uw7Q+qPubaQ0Whqc10DlOWpbf/UhaqgtTOijWBbSDGYRMu6kwhEy7ce67HAHT4m0owIRPsNs1/JvXPolH'
    b'SFWjVTsjdyNRlwNV/b6EXcSzGbdz5QO4MVeCviCLTMf/dRHugfFP7POdlA8ys58MX0BcoE0w27bRuaO25wg8'
    b'Zcz50nXsBAv/6ubntIs+BtTX3ozAt9X2xRTJUKy2SViTj8NTff0eSrX1DAH4Kjk02cdlpeCZPzW7JDhhRbO2'
    b'4N0snywJzkjIjLAxnpN+7u8IWfgAy6CNT6e8Fc1i5JYtaOvRgoYSQ1enbkGaJEGbpZKD9AC8phzqOh3tHRHq'
    b'r1XKjUeHvF2G9U9FY3wZ3guJ0mcK+cxgMXlHpkp38q+2oN3BAl19XNNuslupu9q/NTwHH3794pCulR0PjMoD'
    b'PS0+XAtUfSIqPI+KpPDchAwFrADjE8wBv1b/w0yoOahO3tPLEIcHvBcmyOa+9i0FBLDRdDGqPgd3pa2n1d/2'
    b'YuP2je5Wy/vOH5lpVVtPitEpnXF9/kdxt5qdskFzXehg16DoVsX76b48PHQ+gDjMjf16S+5OWiINjm7EkX/x'
    b'IEd+7GEcOQ/YUQcZ9Ft7Uk7KB9TEXrxjB48OQW/fjKbxMipQCdY9DGvn+NHTM029opsdbvc/SdcEm/av6Z4R'
    b'1aOY91sCR7wXJ9Rfj7gsx/1Pdrw9M+qoCpMFS0Dar5gNgSNDt0G8i57ezyeb9rj/Cffuz2nmBtcU+dc1HZup'
    b'naJh3kGE7PevY9dMZnsvwrSwDlF1TL1UJIgXWkDyCO45t8+qcji4XEHM9DQ4KxcLDXiwTEBCqd1Z5aovWe0W'
    b'bFUWt6tS8Hjyq7hFNtFWVhyCiCqx1wjFoqu2THCKgntWva3usj5qBPcqgXzU2501NZQuuDsFh5YJRIUssFe4'
    b'be6GTM7isDUUuyRnVSY3CkhVItTUutw2R67DLlauvixslUhYYQzVmKDDnGuwVJ7x8EEv7yDY3JWrk5dIgrth'
    b'PPd7bKLd5UzOttXi/7jQsnbB/WPu2Q6bx/NjHlgSmZWivU64XAKXd6XoL++MBZd+rOR5dqc4nrPFLdSNm1sE'
    b'+7uUzi0VVtsrHeMAojJINw0PdSxM8yUQzYjtbHNWVbjW5kkVo86Z+WFeIYVxa2K1y+UJz8C4lcmYZlzM4fzx'
    b'kZcRzNIzmny2q6YGchiBvolNFEEw1dSKDREUq9NWZ7M7bBVQR+H0PFc9V4RIeOFE6EmVa7hcyVlgB5csmyg6'
    b'hDzromT4FdgaIK1Mh6OhRLDVEK5stssp2uxOYMMIMmdyCjXj+Yqkc/T0hJwhAZckgigQhUrR5U4e45xc4qpN'
    b'xi/ojsksZ4zHshnKeHJxpcstZK3iHEK1mGyDDLFU3AhAmCxg0ozAuIOAvPOrIDIEXhcc9hq7k/pDOeeRat1C'
    b'ja2yoZxb5bYh9Ho5V2FftbLC5fGUczW2qpWrbDUCvII/u8fuXAVvToxAFKrKueW2mhpXIrdchHJ6ErmUO8q5'
    b'KqHaJjlEcKtxVQmJiAVeJ3jQDwgv+KtwifjlhJJDrCG0Wswh9UFnQyQceYQPBkZe6ByXWl0dSV4k2LDHogiO'
    b'oGeOS82CfI2NmGgQ7Vgs9GAMIYGDHkMfBbYKqHnEQURgYwZuaIdet8hew8GgQIiH9hqU5cTv8A8cF3xlGMXo'
    b'RRJdRUKlqw5lpuaY7UCOzcOOkeeS3Jw1v7DWVgltBt2l1uWE9h1ToQKCCUcW3uHAvFzi7fZIEnLvJf6yCbV9'
    b'THyQzUgKlLpqPF81wHGVY1KhDjwGkZ7lsFhwQM8QqjgtJ6HvZVBwArXMsTscWmnwNZhjRgo1hkYeHRqAKUMf'
    b'wZSxPcmtToCoBNPaTG500M1x1bFGoWems0oLncyontWCIzjqFufBWG+xiatz3K6a/EUFdo9YGjbkZkNPctuy'
    b'HNBybhd4cAJf2Bx0w0HYdwH2l3BCJvSxCA8oIbHNInyZ7U5JjAyIXJkylnA7EfJAEdEuVwj7DIuCUUZjGP2+'
    b'nYM6E0ESeHDsofYsAg+FVCmesIqjTsEVV4K8ciy1C/XJHnoNCbmQLAuFMLswDqygZLxMYpUblZZkU5UdRWRY'
    b'xOCh2GGvYkNbGNEiuCuxE/w9aebYBUdVYTV6ppMCy7G0t1W73DXldH+BIXbNAxH4r1whV8BlcUWcicvkFsOz'
    b'iFtJXxagZ3LL4CuH/Cwit0vwY39CePxawlnhWcyV4DTpyvgrJsbG6LkJ+lhDXDwXFR0z8Yorr/q78U1BC/2H'
    b'77eooba5rQKq+Uej+Cnh/5H7OUL5HxP4ljHhZ8/2JD6UOHv27ETTuDj24RoAKoXh36jmRUo8h43J/NkhmYEg'
    b'pZHpzZod/g1Tg4cjc9SUO/HYzAUc15MFH+kclwj/TemuSd67Nuz7Jo3jtqWXbdi38J3eXvDTkg3fe9/pfXnv'
    b'nDmb0G9G2YashUU7ZyzkuEeyuaZnF73TW5A2Z44H3I5kV1d/BuHi0y3+yWnV1f+SfnbJzrTub1an75yhT4e4'
    b'F57kD2Uc+KAy/bGJMemdjzWnI5rinDlz0m/wrUmf2/SL+fC+F973pu7IS3szsTN94rHfp0H2If9NWZAOpNkE'
    b'v84Mq9UK/xkZ8P3m2SXzIJ15aZDftGO/r4U4N2aCG9Jed02acBf4T/9/pHUDOw=='
))
# GCC changes only this immediate when the native room parser's per-team bot
# limit moves from 15 to 29. Keep the otherwise identical generated payload
# stable so the source diff remains reviewable.
_ROOM_BOT_LIMIT_OFFSET = 0x9c0
if BLOB[_ROOM_BOT_LIMIT_OFFSET] != 15:
    raise RuntimeError('Generated sandbox room limit differs')
BLOB = (BLOB[:_ROOM_BOT_LIMIT_OFFSET] + bytes((29,))
        + BLOB[_ROOM_BOT_LIMIT_OFFSET + 1:])

# Keep the previous 0.4.0 sandbox executable upgradeable, then select the
# freshly generated room-difficulty parser and its relocated entry points.
PREVIOUS_ENTRIES[PREVIOUS_ROOM_DIFFICULTY_SHA256] = ENTRIES
ENTRIES = {
    "sandbox_controls_page": 78813775,
    "sandbox_battle_fov": 78812948,
    "sandbox_marker_visible": 78813004,
    "sandbox_zoom_changed": 78814260,
    "sandbox_particle_update_queue": 78808762,
    "sandbox_tracer_update": 78807827,
    "sandbox_tracer_position": 78807944,
    "sandbox_scene_shader_clock": 78808888,
    "sandbox_load_keyboard": 78806762,
    "sandbox_save_keyboard": 78806831,
    "boss_stock_panel": 78791602,
    "boss_screen_root": 78791512,
    "sandbox_boss_menu_open": 78783232,
    "sandbox_keep_replay_markers": 78775726,
    "sandbox_graphics_page": 78778162,
    "sandbox_blur_material": 78813092,
    "sandbox_scene_graded_blit": 78813667,
    "sandbox_scene_blit": 78813559,
    "sandbox_refresh_score": 78774560,
    "sandbox_message": 78809031,
    "sandbox_reset": 78811694,
    "sandbox_frame": 78774820,
    "sandbox_compute_marker": 78812540,
    "sandbox_draw": 78775824,
    "sandbox_mouse_hook": 78768652,
    "sandbox_binding_menu": 78807058,
    "sandbox_binding_caption": 78774127,
    "sandbox_binding_name": 78774068,
    "sandbox_set_binding": 78774272,
    "sandbox_reset_bindings": 78774186,
    "sandbox_controls_version": 78806957,
    "sandbox_migrate_controls": 78806878,
    "sandbox_minimap_extent": 78795927,
    "sandbox_scene_particles": 78808273,
    "sandbox_open_replay_folder": 78807425,
    "sandbox_scene_animation": 78808177,
    "sandbox_scene_wind": 78808201,
    "sandbox_scene_wave": 78808225,
    "sandbox_scene_trees": 78808249,
    "sandbox_notice_attach": 78774687,
    "sandbox_notice_detach": 78774750,
    "sandbox_project_markers": 78775376,
    "sandbox_gun_marker": 78811958,
    "sandbox_blur_slider": 78778389,
    "sandbox_training_roster_added": 78791422,
    "room_header_description": 78777353,
    "room_load_description": 78776969,
    "room_get_description": 78777684,
    "sandbox_move": 78774993,
    "sandbox_stop": 78775258,
    "sandbox_zoom_migration": 78795892,
    "sandbox_particle_lifetime": 78795744,
    "sandbox_spread_ring": 78795798,
    "sandbox_setup_reply": 78795826
}
BLOB = zlib.decompress(base64.b64decode(
    b'eNrsvX9cVFX6OD4Dgw44egcjo9aKkjY1S6asnNU2FEaonBYdB/FnWmKKPxfuFSupwcsgh+M1E0V3q912673re3N33TRFsRrAAMsK'
    b'kVVUKiqqi8O2o7iIaM7neZ57hx9mbe/v6/tnvF7cufc5z3nOOc95znOe85xfqgH+Mu6MOP0PU9WUoGQJSmZVDQaDaWpSnMEgH7TM'
    b'aF2858JFN/vSxaoiNi65xRis8/pEi1KS+NifDaxi1pzg5zbfrDlVbmG6L7/SmnuLkX053aXkmVmV4lDlNqsQ7VCD96cF6wWrQ2WN'
    b'QnS4ktk56zGIAYjso3QXEM4yLPJAPrLCswxZxkXw5pka3Jh4Znm43BmUTDaf38aqbT7mCCiOQJYhDTI5PT1YshkQWA28xLUvD/cG'
    b'xePcYbY7AsJmn7DHp2SemzVXTyVdffHnBkN+9f/A05Xf1ggJMG8ClDIioXaYkW0ZBa9MGYNP73B4eg+Jq8oiAMt2iK1/dw3CJ7/r'
    b'SZQ7BelfSuHOrQaD8ruDpUgkHsKUZ8zCnnC+hd6V1fg0vWuC2GmcElGvIcJIfiaw7jqbL/8txHJNfMQGedVC/BFJ9ovSXuXtw0DX'
    b'dqrGmwxAIxBRUvqzl8cShTgkXWhNhIRfHo+QlxMJPhSewp6buYLl4FswTSXpHj1z3gx4Bt/EdzXjcjAov4UAwwzxl0tOxSpepAz5'
    b'RBLGKp5kFazhclssd8Ww5HgrmxYfI0Sb4nXKxBuNVLCOU3ZS7DVSgfK7Bsi0ktRfT1LLIoULe+7RM+RdhCSIkPLsPdPVw99iXhBo'
    b'mCl434aS1nhT8Qs4V/YQfMqXo8SBtnr5skmZ9LCwtXJEHfNOBgSQA28a/NZ4p8EzkjAHSJYaCnTBp3+QfNmyKlKZdK0WQX4LGWwQ'
    b'4/nm/2BdKhODcmde7rU8+T8eqNJcC9symfiIVJd0AFNSNaZgAYzVfBIwpR8yJf17mTI9WJdkfxkLL3gjMYlewqcOiwfZqxkBz3SX'
    b'3Gbh2wLBX5u8pwRvNQr650ah4C2UfROrXmRIMBgWbRwCX4bgxvizIN5VXp9Q8DLKwbqfrweRCpauDywP5xt8KPuVyjobAqcyt8qc'
    b'bcEj3K1yZxtLGqusm0gBwSOKs13ZuhJEliWNZ4EsI+Cpay9Bxp1tKI2DhD2O9vELcvsxeSPmwqhsTZgIyAF1DiCxyoyd93nrxYHF'
    b'jnYlrdHTNX5V2M77iuT/AdQi+TVsR7/D0kB5WSOVOPjKJcgflDudHYOGPSW48VzH8nBbPXOf8/qoKd/C08cDyf8oznNTQCtAHk4H'
    b'SxKgBdsd50JNt3PWXGBexLyI1w3sy2CdDbGulct2QoJhksVW7yn7M+otYUslq0PVY504FlLk2ZNdfGYqWxnDpaEsw8rnxArRBlA7'
    b'ZjYzdRbLnjxXLk4NMxiMc4ToiWOr3NC6v3QVD40qOCX2n/CL2eageNbmKzg1aw5kg/QZqg72oYsdlduGMkcjaqC2GlAwmHS0o0nu'
    b'WiANrHG0YTOtdjTZ/P1th+SuyFU3c0fbO1GoPuqVVCNrPH/eVn/+PADlyoSiaRFNFMYabfXVyQM/vu38eWVCGBBWCg2tZQZCGdik'
    b'uJu4s3FqsK63JLEaJb/uz4sN6YrU5GLvszOQLUBhFxTZ0/KBIb8qDgMBcAYyGzzKHY19lWDpLagEX4EnyOFQqIM7WI3NJ++fHIYF'
    b'KhgM5cAiNnNHs3392rgBBoNoDTqa5bzmAZLf5ms9A2jtgjV/NiAK0w8Joytyosqw8K3HtZANRdsgZHRtduuJvK/ahYzC9fC9kDvg'
    b'PdrReMLR6DlskfPM4QuZo+XEspZP8xpPLPuKS43SYkhS2FMQlgg5sQfEmfBZ41CxioG9+MOdakWzGXhPH3PaIgNp0JSYJX4ffMex'
    b'2fEm7ghA6zSzTuZuVPfejX2Xlbsbsa/ic5pZoKjgBqQOlHnB2slQNmxYv0T1ABmSBgCOsGc3obAL7Kz6Lain1puvaMrpqisOWTgn'
    b'jlg4Sl4dI0DTWxXGoarLkRPqL34NbXqsgdVI4fL7oKtqHE0IZ4465mhA7jYqhVNfQMBhpXDGC1jAZtSnzFHL3YdZp7oQEsas/Y10'
    b'fz+ltH4jYreoTgoQw2ynuKNFKf0UwKpdg0WUYw0S+DSCbw2Bw0PgdgQPCIFNIfC3CD53SQdHhMBmyJf6cQjcD8DF/QsgTzMho+Pn'
    b'iOEp/n/j5yPYAXgejBO7WrEj4u5ayP+ftGjXQL+llA5GQptRkTga/eVK6XwseSfpH69PKbyRGNEiFBzFlN0tEPSkFn0IFZ2iuyl6'
    b'Q+tTWBml8RqFxG40SGUUot1FaHWtUwktQUO7XkO7V0mxKKUPaKmpJgCiQmoCNnuHYcaxzElIpPViMJjIHE2tFqTyK8jCQxipljlb'
    b'1A8uotJsOd8ILUR426ik1Xm6IoV1n2Ofmtc8Xni+Ed6WuJujJijJYVDbzf4TrBLysOUiVSh1sd359+jA/r1zu0QHnr2MeQJN3qiU'
    b'LsKgVBN3NrNYPqeJpZpBa6VaWKqVOxtYxlCWGsOddSw1FuLfocUveF5TPSn9ANXdxtwB4W2rMrPOcxGyuwnFamYdm9MC/FbmtDFo'
    b'GzFceDvDqLiwQKvCE/1DlrhbomRfmDLthjpO4XLXjc/NEt6O3f8LiA7WUcT+OfBiPypNUqYYE/ehhMtdYdJW7m6Dlspq2BQLdwfY'
    b'FCtIhwTi0qmUrtDKuK6LamSQ57n+cWKEXNPfHy7XmOWDo1hnj547ns6qXeoXQ6GtVZ2Bp9xmZs6AmvYfqOIzrEsBrZJoiBjx6T9M'
    b'oDeh4XOpzcVOBY8BBSJSkzjKQNYbVHNqAitqwRZ4ZF1q4rq05Cr3vgX4CfbsUXXGE6Ty5GQjKmT1IJoX9cC1kmTUA2AEuazMZWEu'
    b'E3OZmWs4c41hrjjmGspcscy1hrlWs5L10FuzkiJ6JtNzHj3X0JP0SUkKPSfT8yAmXhKDCZZY6RlLTxM9DfSsJZxL9P4SvW+j52ZU'
    b'iHKZQfurkXfrb4yPQVw+ip7D6RlPz/H0HEvPTnoG6LmSnovoud2ItA4YNVqzdFXnmuKth/76lH8Fq2DHFM/Bmz3h9jDpG/60CUzt'
    b'r5X8jJXPhdv7Sx/Lzw01iMf3k5arxWrqfx6qCewWsZKD3g5At29e8Id4DA5fwK/FF3ud9Cf7M2Ypwp5jEgV2ktWqC0Hm2TNmlmOa'
    b'qVsS6qkboP4rz8ATMgS9yxwzPNwWeDitwvAqYfjn7cIM/K+CruagMPwzeP0MX9uFKT5h9NptwLRVg9qFuY3wXwf/tf5BwvRTEL94'
    b'M/ZTw49CtxQ7Bx5pJnikmjVzTcRka56GJ0ghDGFC3X8LnziNT81gpniwAE3cNRt+zKA6VBeq79o7kuIxe6qwt65CtcLrrGnwWNbW'
    b'Loz0wcufPdtoOAWf73FXAmQVsplRC7/PYz4BY91L9DunAt6ff4XeZxyBf8h9xqxUeGmFf2egXZh9EjBcGfAFhZqRNBvCXZPhkZQG'
    b'Yf+El62vUezZFVCDkGD0rHnwcC3wL2G1I+pC+RsJaY88DQQOY+42U4yMDzA/27V8ACutj0DM2ScA2ASBJxCwAABHdJozGgB6BKGL'
    b'MDVKRC8YFmLJUng8IXoPQcBNiLWSjAX4SgL8DD/8NwvJkI3oScD/jPfgJd3MAuwR4E70csz4Qshn9KMxfbpgMivltuF8bQH1qw18'
    b'bRG9NJZNA/K8dD32JZYw7yHmPCzalLym4O4ID0iXUuKZlY8d8fRgPXceVkpW3lhngHelBM0mdiFYn8EddTMfQCpS/7IM+PH/I5T0'
    b'dGVNvFluCQRzL+nDVjU1Fk2BqfAkCZnMHLvVL57AHnQ3O6l2nUM9J8XbOmqSYoM3G4ayRpazmu1CdaETVZ7sfKx1Cuhs+ZmxBvEY'
    b'xFMj/0Pa8T35GatBSudJcfBhZV0jKvO7PoNOWyj8FHp0b5D4CJYF2cCOGjAhNHVX42ghdZAUlwXZaOLuZjSSdIF1tKB95H+CJ42V'
    b'y+M1o2S7uDArN1i30Ot7ao5cjorDQLSlKTp1MK/CDDp9nXqNjHiI9b2JaCy4ewQZYa13hGtKFqNpIXwmvLnW5L8HRIbeUsdBmybF'
    b'nq+/pZK5d3o+DxNv5UlDeQnaf3IgjCUNlZvD5E4jxL3+kFwRrr6VYjB0OHaa+uBZCc/agxehbgE8YX/mTkuOSX5kdSJEiRP75z+y'
    b'GjOP8Kic+G4CnnMeIHCbwQO0uknEqFN1EpE5FNEK+U4ayiryP5MBkTl3bA8T47LiuGO7xkST7Nxhyoru823uSBpqFQqWQKLyM8PB'
    b'zp6PWrcT9MUDczAj66YgX5JGgbQkctc0/kgG8FNxlLHJ8SboimLidVWj+rvQLCjj7gOgR1jSUuZayR0+aC4sSaxJQt0PbF6XlAhN'
    b'7U+xvyGd8jvrb1DRVWnNfcZhYfT7uQLAS4cSvLJdeKwC4yQDQp0w/H1s08Loo4Tzu6FE47GTBLe6Vmot37ohhuK2CqOPEN6GOO0b'
    b'UE9jKxcReSmVoU6XHLBehOEndF12UlNc0XNAdECtzMZ272yBcmKB0QjEsgYvwFB6+AfAPispzRmgmayFmpaKXrJSUzdWZx2qegjF'
    b'wjmAePQjS1G9iP7riKFif+jU/w3dEYzlhOGqMLyWSzsG5Kw+X73yZpNBsng7JEF+ZoxBivQ/XXY/ug4iyv6C+XXFwejIzC6MOGKv'
    b'yH5Mb3CYzyZobvC7rBlHNC3Q0FgAhE4M50nD06AxsDN6c4C2AN2aKb6nQajDfk7NAY2f/K9+33wRbdAcsCdWT6dGwZ071SXzDYaM'
    b'XtpB65C+uAY7pNZrsEP6kJSfFQYdyrr/JX9ACfoD0OqT0bLbagIbYSpAyT/gaIPUloeca2Eh51pierAkkXxncmdQfLSPYw0dgNOD'
    b'JQ0BdC9A7FjugPG23RGQBgHYE8CxPKQGA293y3TN8wZ1Bh3NACC6iIL910IYjHazIoOSCsNRDPeJzegjqNP0+L6byAKbnq68hQ4Z'
    b'9dvBqEr7X0PeOTJ1vAvI09P+Otsym3w9IYdZL1/TPPIvjePK7G7/kjL9nql8C8ZVl/qDwYx8zcEEqlO6jnuXYkdd8O0actusxI/k'
    b'bz2c6CTZq6RdCqWStUbZECgl790Css7R36dmX+4zFEznktmlTsB8V/0KnsqkD+TOQasGqztOA1nJPCuiecktxrlzgs1LfLFKQTh6'
    b'xMinEYraj6LG9I7661BUw9JQ1ASImvBAd1TyRqjvR2PUE/BUf3maLOKqiJ0jhxlh4N+ougBiD0jDwAavBO3RqF5ClC54KbysvWAR'
    b'Wk1rkGioT1XyzC52Wc0mwp5oNLjjeH/+3FAGww5Hk3q8lUZwyjZ0l4KYy+o9kOXcCLnTJE2aLlgnmeS2WPKJTYrh6bEhLxk0+6DU'
    b'FDzKanBU8ydU03lNdwvrXqLRXjN3NKprnjEYWrHHzn+Qauk5nmJKRe/cKvk5s5C7UgGzy9kM43jo6IGWWgo5+TEJZniD0lg9DYWG'
    b'vdKIoNTwX2O+gwNplFQajVTGGciTBUxPtyJvFsBTPaTqTN9o/BiYrlm+jaq1jfruh1ilZu2CsfyA/HYahoIqeQML6bfa6VcyQ5tb'
    b'i2/yfmyaBvEaef96eonCCprTGg1KKyQvmPxxAZP/Ep7qw6HkE/d80iv5F/yUfKT8jZntxB5Nj+5yqb+lyNsF7LE61SiVhr9V6mN+'
    b'HNB20mB9Sqd9o6rlrJ7R20xFTnj7E+MskEN9PMDnmHmeRZE/OPYP03RXsG4uMFkoQCuMT7dCDt5th4xVAzkRPs75KRVHgBXiaIav'
    b'o5FIugWCJyoljf9eG263Qg2lgeoQ+/GpFgjiHhxBA8ItPHUsDDJv4BPGUuZKkjc9h+iR7CxQzrwXO5QAVtJZXZrndlzhp3GpfxqE'
    b'Zd49SJNlB+Tcypwql2LRkHdYaNwYQ74uMO2buCMO5Js74kHM1Nav9KyrD5ym/OSyKr1Kw6UlMDAfl2SSwIwyc2cLTxxuN4Kl5miT'
    b'y6kH5gax/wOgNh5cNcGeNJw6oOVnsN9u49NNHEyz4bw/c01mSak8xcyS0ng/nm5iSdOYK4NPAsBsGM6qe7HNJsVzdwN3NjIplkvN'
    b'6N6CIrjjeV4bk2Kg64xYeUA2cqmFOeNYngWH3ZKZuYfKB+OQD6FaU18eiIx4fSCNoqHkoH1gkIbscLSpl7/UZcHVSiWNDw3QrNL1'
    b'MIAfl2aSovkge+pwKQrQ0oarfwxAzvKskAlFrptTYIQ0oS4g/ZmztFSvMJQhA0MpAyMpAzBWsQos7xXmfA17021qHmXAdorVRHgq'
    b'14JF+hLrVKtVXZDGc8drwOEFfCBlapA0AoC32SdZpFv5tjhgt/cUdFDhyvPj/5oTbq8VLcrzK0+uxbcwIHkC5KNTfTIT0aSbueMV'
    b'HJ9tg3St3Pkad7zUq6MNNvNJaC+cZJ1K3nb1ftR3Z2Hc26m2QuUJVsd20hqFh8lDhiZYTSEaw9T2CtFSBmOHlTaTYxh0SymC+Ab8'
    b'Bu1iBVNgcnyMOg3IBqVtkDRkIFgHZOtCyggE0d1CyqgT1RHYyLcDsnwwoVcmK02GUB/A88zqwQHI13p4qve3IGELaoXpEYYYCefo'
    b'gtJIOc+Csx6FqIN44lieOhtaVYwiz/sGeGSUorKM+VVxaXWG4FE9lUqz4Yr6UxdiKjVLB+DkRX4b6ijm9LCL6sEvtEZSELEy8Z/Q'
    b'X1On6ihQo74mZTuEO6FnXdPjP9W4LJdRI2FVUqRclkiqcVR307oV4x+A+MCuClaNX7+aivwugIKdVP0uNKDNBnF0d4zb5PJLqDWl'
    b'wXL5UBq3RMrl5M0WozDaSTXMbjCE0AXvk5RJjz3JInhn4TuvNZI/S8eeeBcm5+E7SbY6xJ9xZwHvp7xA4lUH4vUCiVcdiFdHKFv9'
    b'NReSV8R5ww6hoCRMt+ZFUS6nAZN4s2CVSXJkEosSEgtHM1hJYETW+WOwpAe/0soNcqRK/yaZQ+GAcQDJB/RkzhYSpbMoSrZDav+v'
    b'UT5iGW+hqTNRny6UyzfSqLBgADm7C9QlQBgE/9FUeKQng20KtnP6WHg8Op6hDT1psuLYAZ+TEhmZP9A+3HUwEMb22QAaiFz3oeEd'
    b'9MPo9CBEddY3RDlzB/pmdvb4peBT2s3JWQW2e4+Xyr4LTTvBi842b71QQD1C7Yg6JS0odz0urEPRIL/OYc2ng54J9JBMOSSMfj4D'
    b'BxmFkUYi//oOLRl5OxIcfgny+Fct79Yt2u+MTkTbSWgzjgKd48Lwy/D6Lb2O3jqbyO2n8JGIu3UejXYw3dnftAtzjwPsLZ0W0J8N'
    b'Vr/1nWmEM7dCGP4RgGH0NGPdAiQ0uoZGQu8s0kZMnRDOaToNMP4JAX/HiN2OFxywrPPQUGZklzAaPTY1CFqq5QAdInw3FewDIvt3'
    b'nexpAEA4+lmI1yCpjFjKOPKayS9pg5RXt2u/L2pcit6106CJwrwWkrEzaawGP/8Io42ZIOXXyeWLqCkOmh4S6q2Pw0CkuwkH6+S3'
    b'RJpC/TmIZRmJZRE7S4LprOVzDoNIWtls0HDZLSSUfYYwoCW+hA5YDXxOXcy1PG0U9PmDuNsSMKYlcrcVfpK7DdFyNdAPBwNd/Wgw'
    b'QD4ehWbg29W0T0GduLdpcookF32FFsw2pXTFZhwzrCTDnkYUb7ZiyEu6Cip9DsLVPxBsRwi2EWEKwXaGYK8g7CmC7Q7B9iAsk2Cv'
    b'hGCHETYFYXNeC8E+xTycUMch1LFdKQ3AtyKVgyqjxqlnbGgrjmv22bFq/gJloCmkmlURaKKMpQ6rMx2aSo2I00fBNzEmIbuUOR65'
    b'bTz7uv01vkUbwVAjLJwOdUuv7IR8MDn4JjIhAmcJcYqeGEXsc0UYPK3GEIydiIgjlJDi17oWdXUEavtnIzRtj341NBc0/l9U6z7W'
    b'+F/FAuq/WjTWbzVuQdYvpRp5LVQ12/uUebjam3lbrRBDjVF7M3nrrQgzAEx+NkZYFcbvUxzlWoWySkitxQ08qRYnevLKDeJ4Wz2n'
    b'YiqO42wLpsOo1dvq5WeNQRiaGrs/b8RPudpkJDQYF53itEAjlOz9W7COPGrh18gnsVdICmZoBYDBzkH34Jngm0u1dQ/EDUW2Ajt7'
    b'zbj29KE6K+80ISvvgWe68mYZqEpgaFo0SvPOb4iba5swTfrw7oZnROIfVSOMvrGO8FvZOh1Ze2Zqd20iLk81acHpETjnS5O9VRqE'
    b'qpR5t39D2XSY81db0WElrHsAXU8gZ5qUAcoOJERPZauIBT3TTG3zeu408y2UDFFUfwl9butlnPM5JRR0oDhoWXuzDrN9Ij0isHOv'
    b'AdVDC3wL7M3X4GeVhXsp2PsaEWqGJwzpnhXW4Zy9Rl552d+dCLQZN1QvDFd9xqPF68cmwNi7yBKeKHdapIAWnb+FpJSZFrDpiAuK'
    b'aLWMOK5sOQ3v9jNi1ITiZKG9yBTlPwvyqjNqC5XyUauxUXkZ8UZUGivYR/ZOMSqxeHJYEJIA7C2YAyh1muLFHKXlVwYezTIE6zmx'
    b'UVHqQsy8onZ/FYa16w7T13QwZxvU6M6TtKwCRg4RG8d8aKC6JB+MtoIDBy1bC4Ddtg71zmZ9jsRK0M+xEq5HGJg9ARrSqb6PyaDY'
    b'UkHuloIj4mywdjN0A51tfAUpbtxIpoQKkYS971Wcxu6lMtS9KButc8uwkznETmgu+WgZp+6hdDi5GNBjB9ToT2mA0reIYLk/bkQL'
    b'E6eK5DYrjRtU9fAJLKMKxYqI+3gvyj4aPbeihTlpLPXkYcK6azBKJ86quyFrbep1yyD40bH616CFNPnu/Rd1S222evWf0BSCq8Yi'
    b'3Ursm9rURyBLM3B4iYPH7UbB6zN0G3LrXiEz4m/asgDAhqisS61fgt0Z0N1CATC+U5USYqzvE3RfoBMqD4DC9EPQqXpoEcPoiuws'
    b'+OChdQtzgE8yLlqQnx0b3i6M8hU52iW74mjPMio8YSs6hYBPJbicRp0H4/2ZM8DWjeTrkJGAirFwPY3UjxFI2ONup5y0qH/9uNsU'
    b'BgZzU3wVj4F/C/wPhf8x8D8+vsrw099Pfz/9/fT3099Pfz/9/fT3099Pfz/9/fT3099Pfz/9/fT309//z3/6jCrPM7vU7G+Cwfwq'
    b'Dzo+v6wOBvmGBThDVeU9JKZxY5A8bqwCFzBwg1JC66HrpPuCaSYAjS72nIDg8SNzbxs/JDdqvFG8ZrxZut4/UFav2x9tMBuEVytz'
    b'ohR557JPjexMsI4F2En12WuAYJ5ZkTce3AzQXtP27EOXiz9sZlXVjvYgn5Dg9Un9bb5W3CXHDey4UpL22cuYul8p2bnVE2ZPS5Sa'
    b'FXe7XLFGkQ1NnrCpWcasm4N1nrx2yLH0LmSwAvNcNvp3GOvN/Kq0r9aG2TNM0l+yfh48SoV6pcYwbZLrzppE0+QJE++sTjS78i/j'
    b'BLdk5utwbtV/zflqwzxcy8LXdUI+/OE8xcomRPKUGO62JLKUGDZhIK6p+HU0m3Atd5jZlBvZhOu5w1o94TYjm3ALraHrWaVRoaxF'
    b'57E269OkLbKeHqyT8wIC61wVTitL22wdysNB+YIpN06xWJmzETcyPFznuRCZKyzpiEpUxCF13N0IRfpKc8WzC+SHZ4HQUhAXlGwg'
    b'q5qq5ONENzsRrONzLh3SF4nIbWO99eJjrIodU9wHpyge8vQfYe4DSrk2PcL5K9/82gQ8bS0zcPcB5vCBMNzS4TAbxZ8pcsKRFw3K'
    b'nKapLvTCc4cPf08Ej/vNU3FdJtSy4jwYPN5nL+B1bSBiNTfCE7c48Idns6PeQ9ItWSZt65/FYOnZ+pc0GyuG9syl5NtdE6fdI95E'
    b'GMrWr9eT43b/QfSSgmzwpNm2emaFn/yxiCi9n7/ahAuqcivzV5sNcQaDUPrdTbGFfshM9UZ4AivG0DrFiWZd1BrRozs53syOKqU2'
    b'xWBQnzmEa1Jw+eJnCOdJZqV0CgTYguo8CEKYUpqj4OrjMRCoPtINLCHgWATe1w3cTcDxCLylG9hAwEQEWrqBZwmYjMDztSFg9AYE'
    b'piLw827gHQScjMAPuoEPEzADgWXdwMcJmIbAV2txpWmhYZvBUJMcP2rF6tFTWdI0eE1YkZtgEKKT44cqKQkUbVr80KLk+Lsx1rJa'
    b'XD1YHpMiB83Sp1w+YEaftqRvh3vRoDFPKX0aEnoHatagjutOXMHEk+NN6nAAQUIxE7PnL2eyz0w5iH1iUQL+Dkqan71gIbwMTjCw'
    b'Tj39GFsH5OAGjrFP10AWTPHKpFDmBkHQYG6KV+swpGDXqEiDYZJ8OUJqSpGrYljn+DHSnlZc9iAfHNNLCjytKAXF8KRGSHMZFcwR'
    b'QE936RbIq+qpQZ9/QCndtUGfbWhTl2owkDp5WhjgbKQtpVqkKoz0SA+CGdeorOiF0IAII0NUP0eqsnUAzQao14TA3xA4Rgdfqu4m'
    b'NxTJxSE5egWJHFbsehYCfafDQTeWXkLqhwFf/tqIi5O61HbauoU7hdhJkNcP78O1GJQgUlQbMFhLib4PXsQ5WsrEkOcxE7V6JnK1'
    b'TGhL7uQ0LPe2izTTWI7UDNWyCX+0rT7iQJtv4fmkZ1MfF7b4WA2VXYXMLMRdWkGh4CMDLhxBDHMipXXL87ijFVEpb2qklhpEuQei'
    b'FCc9S1jjAcun9gthQRnV5ndDiFGE+BwhTgXEOrU3Xlk33uddPZWxDPDUlyGIyRlhxM6xcnkaLaIZDRxTqDDqe7S3TLyRExJ3B1R7'
    b'F0YpiyLWMBmx5IOW3otKXwK1soA5NnLHRubezB+20nQhKfmdAqj4vJe4c0fZg5CSvUJIqbX57LU5WcUx/T1dddKjykqj/cOcacWz'
    b'+xuL5rwoV630XBRyBxa7X6xOjthdJ1fG+YcUI3wewgUdfkQ+HccC/ps8eS/mS7EEeeMFAAxUst9h7Z6L1+eGQ8yiaRG7E/2bqpMH'
    b'7oYasHXwvM3FALKdGru5P2hLqIQq9mnkZQAXaYBEe0XOSSiF4nypZ95c72Q8vzBI/ajZV3nGGqRwm4/6HdshbWNxtL6xOBEDT4Mq'
    b'jyBc3GWF24+hF5rKM2azopWQDCsSzdpU618BJX8canLB+wdUJo+Y8i+gPtc28LFquSrdFrRf0FZ9L5Sf2WMQV3qeCRqkLE/5m2jX'
    b'SPN54TxSSqJZ2OPaB33kr3jhgh5IGUAe4IWLeiD7AXKHUooFZo24keuWIEkJBMfwQsyakmZkpfiykK2ZNC8lvwoXwLVKgJbRZ/Pe'
    b'hy7aDCu3xTBHS41DnbR0/pMLaxxtoNgc30x7amUmfJxNMChJCdzZorjVIkebsGdSuL1R2OxLgm4KF0d1qpFVtOGSu5vVuzuhNV+M'
    b'kj4guqF43xQ5zkI80xXxjlR2x+s6j/EipA/kgzG9JNPZrBa3oNbb3KJrvTTmqC1eiwyrcQRWLE8wyL4E6BWs23Be72zxWmQTnzpG'
    b'iHY0AzgOZwgBIdrxQY2jKScnAZA+4Y7aLKP6R0iRlyCfbb4ZyoZnn6e1Tpt9YpQSs0lZP2Qlrl51jU2zBQFfFRHbNT7LqDg/wO8F'
    b'8J0xkyeXJ9rqubNWPlCOWcJ97inqXViWYLj0GU/KoFBP+WoK3FypDkY6MspQRXM4c5Thvm4wVpTCf5XQNh+l8BAqMsdrYJjwZBmq'
    b'5SDOSu9FFYSkxpVjrQqbKtXajmBQ/5Jpudbe5GfmcdfsimazMjkMOofdiiVMSQ4bwt3bPU8NGcacO4XN0F0c4I6Dwp5DzLkDyKmP'
    b'VuCCRHg9wCqxXOs7cIZ5JzAkA7eBOg8IexIHjY/KHaiYPEpBP2QKknDWcjdk8aA6COJnGbqjOzG6+yCuF4Gv0m+DwZlBhy9FzvOZ'
    b'Be8IlFLoy521qIdX6vxSg//RdssQ2GceJ2OZeNI0LOQXGJY0W9nwh+dJ+mM0q0nZ8Dx8i/00uExcoM99z2OlTdZq2AeRM/quNsY9'
    b'GRbuWQMdLm64darC3jSzsDexnzI+DHfv5AXsT5uz0/KDaIk9l8oqKj7rp6yPskCLBvZLAXsg5165K0JMEPbYudRmPy/dJF8OkyzC'
    b'nqeM48oLgKw0UM5TIS9cUpmldGKiXJHor4aCHbSE9lSgdbnvM7Qu34Fnuq0DzVvmaGLuw8o6TQx8yrqNJRqnHYehEbCzKh4jggu4'
    b'HLVLqmOMjbZTIBlQAbxgG1oPzNGIYlKHGshRy51N9ipgHyiozb5IqJjGIneDsKde3XwuGPTkNRiEgj9pmPaqnGE8+eVmYO3PPKsf'
    b'NEjXelaHDVNSw/C4E2cdtdQGv1VZ9+Hz2OAa9B3ykAB3+3DJ/qB3UH4acGczpNOkToYUMiDThHHA/tJOTyQKvk+jhDGa3sZGD6EN'
    b'agQgy5eN0lD8djQqW5uxhyvvQWhpDwaTQC0I3mhIBkwkk+A9ffnKJeSoFmJoA0SL+vO3MHIzqw5tyTs7olLuui+3vy3Y2mDAMtBh'
    b'BdDBh84rcLfphxUEJXPfDUEBbUNQizr4LJpiVtwdIe71dlC/AHpLSA5wsqlwf1Ac30Xdr60dG7iZTJQWMFFuae8xWfA7uj1kDmnf'
    b'RvrGXhy+tfUk35yls1POaF21ZtQwmTYfy7QdWbbSBr2WCN9Dm41aF6ftyYZBUjyPGlGRf2H3hoJwGG2sxfWCVTZf/oXmdwEQydem'
    b'aoAqGm5V8EQcE5vstd3dIc+w2o9KETwxxn+t/aRQUiXsOcVNjTrWZ9oJQrgn+311Ay7oOjlrjn+XZp82f4Ka+jQ8XVPQLF170Kgd'
    b'3uAhfgVwhKJiDZ84ABGRmVlk/1xE2LsHdGsyDk9RkA/T1jv17yFoCkEbNOhvQvFHUtjv8GwEbwjzr4TZpGGuQEy5BT66+z1UAjwx'
    b'Vr2obWG4nbvi+CPx9vdybuR3y5Ume7XUDh9RPAw+2MRO/1m51cQeie/e2OPCXV1QuokmsL+xdO9i6Yo6aX2ypqm5kR0Npg3HlfF6'
    b'S/NQjbnbVO9lfYWLUKBgx1t+mBZ0/kwup7YlDpbL6RgKMVIub6GF0lFkDKu/uUzr74PMrfLNFzGWZierK7RyxGhbMQby6LTg1AQQ'
    b'c4wMgx6TVEcK6Va0/UCkLCQ6gSxDRNqyfxqDUkuwDrd8IviKVvU+bkPIs3AJi8vwvIA2Uij296EjM4OV4u0QH+Fus71LGsiTYuDn'
    b'VhhYDfIP5UlWe5jYBvzzf9GRODlMjNKs9SGBYPBRPHjAEUjnA6bjAVYvoFabZQbt6H+lzwEqeNqUvF/TN0chfeDH/j78YNC3vE0N'
    b'cXP7Ya1M6rd0EI7GDDxmJCsO98ipo2gkZXlU6v82HrPh/6BPSmQFYcNHicVV5qyYno42YOdd8v5QBe0PVdD+UAX1zlCX2gmJK+tw'
    b'077y+zoioNqlNvEOPs4bFG/jrkt6fb0DePYaSegennSq335DS/SvsQWBpQKiAsUz6hYsTo19nGiCGsJjs2I6UoCbg7TRVadajWvy'
    b'xoEqk6vM9irphd5GPdP2+dPxDHF7tdMmdmFqVRz7UaF7f7/gxcXI8nOWMM1i7X0IAJ9usflAp4TzFLNdRl+SZB5Xggv5xTGMvjlH'
    b'1clTLDWyGdL7JQ23LtF4CbiH24Bq1f3/wjaIBiiX28iO0TYDhLEzaBEZqPBcPodxz+hBs8AwwP1CX/wLd1eFek35JPaaDJ7aWj43'
    b'8oHOlVDH79HK2KqrmiocMW0tsINmWFKGTU7F0PdJ9bfRSj7RHtKk6kNlxH9SrsCcKBw0mTDXldrQSzvzQdmahuSGlul7XiJDWxmi'
    b'sAGhevb/TB+qbY1DzLN7seCxRJScQ2Yk/HobQuOM+hiWBeRyRCFT6FybPtpTQ0wyIos+bguNitGMOEk7qVr/TULdyz0w/wSq3yUn'
    b'yEmUABYBczbYi1EHCwV+7EjondXiTiXQxFOgtpXyMUOw/JDRasfRBDrq5tebUHZrlcIn6OVgseOonHfYAAOBZhwVNLmWrhCLHM1S'
    b'Pyh1f38MUEMbxd2khmNx++tFHYBwd636DdQLSzFxgIsa7KB6kmBmgg2is1OehKTUKgJb5JqhNSmXcAXvZcdRT95RGFg9RcMbSKdB'
    b'KV2yiTxZpYhcPp66TSCwCvMqj6WdFA3qUxgop2q1qaWQjynMBziM5eTJJIsYDvynEzkAR83196SyAdHvJjJpvckgc9QbCI6nD9iC'
    b'SooNOWODcUUzJ1xg0dTFy5/Uy4uMOf0mennK8ZyCFBwXvA+2DmiwcbdSbonu7yj/HhTGA29qwlhAh4pspOd6ehbp3Skz6KV+HXOz'
    b'/k3KtlK6k2gUUdkwspr9Ju2nhiyArTOYmiYSUgrf3IQtF3HwcCzaVdcIRhCiRCREfGjIMkylswOv4XlglLXctBr39OG5Y920IUFQ'
    b'6I7TeFgDKsh9Zmrz7Hj767236mAxt3b1sLUBm8Wp3ci+Nk3XUNtBHeKPpUIcRIx9hBEw9G44jWp2a0iP4EioUdcUmk6BVqIr9dad'
    b'rVec6uY8hlrDdUzTGjH6KVrYp+W1CAVrTdjDqPZdukkxELpY2pnUusiEpdWdKLYO9axKesROnhQxAob2Xz2oaCYaqBSy0rB2TqE6'
    b'vWyVEmwdITsQm/kuDFevwT0HZDOG1L9qAFDrZ+EYKVoaI+y1cl6HseTD8Kz4LKai2RpZy3kDfcXiayO9Do2sjaxrLcGI3wyWL18j'
    b'rHsJ3t/Bo6FYAI8xY9WKZx7m7jgYHPbNu5CeUJAbrq3lPQRjCvUsdkWC/EQ4SgXiPsoOUIkkPLyI0tT6a3USmKmt4yiXY6RrO5Ke'
    b'SxS8YZB/Tzk50qRZ/gi05H8VMm0hB9Q7a442o3oD7iLo5cmLUr/DiPO4tF9L7WkIbXXj2mQYXC3oxgOaYT3OO7X6677ewD30Hdv9'
    b'/aeve0xt/C79ulcetDRlALW2UY3dLsX2zuDir0N2uT9FvjwcA9NCuVAnd1Pyj5QvjxCh7PdIo3tHH9mdFwgXkkO51FIdCIH+p5RJ'
    b'x+TO/rnmtH14SJI/Xb58txSZhQd5GML8qcjn0XpJQ6MMIKAe+aovIyu+ChXS/3tl0vtyZ0TuzVg94vVI15CoWUtHz9KRlkJBSU+d'
    b'aSdd6BxvB+XHKpRJF1ml3BmWm6AUXoOlzWthR7CPbeYFJBeJ53c/P+9eOpyNzpJimwnsj4LKFyM6KoygJ6G/dLaoNdhn5bXIl8Ol'
    b'aC4fiNIaB/ajqf6bYSAn3aZBE5UYNKAN40p8UejK+Jz0FIbQWXXeoOBF/6syKSh39hMKq+i9ExgnrNtBrEFUJbm6c5ysESglX8ju'
    b'pB2Y//Lt8Kz4yiyXY0s0iI8ryfdbQCfqDmpyFxNzhWhqb2r2lz3DN722HsOdrz7PmvuHDOMllgE0nFUm3z8kDfk2+8tuoR0G5u0M'
    b'/w3CXkgijdgOFWA2qNPPaMeJ/gy9yqQ8/FY9ynVgZLTeeeUxlC8dQYX1xyOosHBsGwftl+U1qneR91uzJ8Rc7m5RH2sJBseRLSE+'
    b'2TOy3Yezgd8Z3mYZvmd0O+YLGt2idx4+bUHO0SjSx5asnI6+KkfTqPUTbJGa2hW847UxKAhX2V8122skdQ+YmK2DSc3UA0Im93+B'
    b'ehPPKrR12El/iwP0QxdBSR3jrrGga5xNYGfe+452jmpCGnM3BOu5uwGPZrmextvswtHmSEeTt0OKHEa2ppB8HnrTfjC8uWxc9QDX'
    b'OxTxUeiz0Oe4dTf2JCv+RoOjwZiPuyEftO/BlDtCd+4qJo8x4L8RiMbjmSBEF/Kp9TKt50mVypcjhHVIXI+j83kfeoi+w+Q0tMav'
    b'zuYPPtPZLG1ufdkQYqRR8G4kMY7RO/e1RK9FLfgczUy7jC1GXNm7chMN/4fKnR5KVRwFn1rVsl2mngqGZtDrjLOQJdtHHi0foTwO'
    b'/kjrQIcy6MyLcLYVamwe9POz2TFWpWw03+QNtw+RHpWfjTeIqUvcjbGKh+ZdN18XgKpQ8pqm0oRCm0G8GSwD2yE5rzFGKdl5/SdG'
    b'YWuFUmCmE9XOpOFBT84mbZa4e6+WPiZ1cRgzSh/i5L8MT9oeb1E//5O+N/7+v1BtX8c3WmjnqjhwXHqsZMaWFk7b4S1o+csBtRG3'
    b'w8/ss/v+ZqJ654d4nixtvFf5n8gYx+3aVekRnk9xD5c2Yqthjer7/wuhg9BgoIFOJYCkc9SQ9RMpzNr+o48+QOb98wN9zMIlfQvS'
    b'nX/q3oJkuKbamE57kDTy2ogm639RI+M+sFhI4ZfeU+IvcMsdC6wK4/2Ura/h8MWpqs1amW/iTlXepw2rfoNDKcmi6bhG9ffNfTYN'
    b'mb9nfYVr2fxsceaKFcuuGvrQ8lWZ2WLmgqsjhEKdK6SczO+ETpz/xJLc+dnfE5fiuDKX5ywWF69aLD71w6EPLXctX7xyZWa2c8WC'
    b'vindddfsBSuekJZlLhdzZuesWPp4dub8JZnZd+YAPvw8DYnf9fji5d+7vuT74j+xYrmYvWJpzl3ispU/tD7lv8bXEzdqjzCj0diX'
    b'SytW5Ij0NjVz6Yr5ePShYcLiEMMmPPGElD3/CeDONCk7O5MQU6WlS7XQ5PnL5j9J7EjNnL9UXET0siF5nR7UDtVLSvbi7y2Da8VS'
    b'V6YorZwK2cjM7gvDMd+VeGnZmTmZYk4INm1+9pOZYtriJ5bokbthUFPS0kxCnLV08fJMaWUcvifY7r5nzL333T/WPv/xJxZkLkTY'
    b'6CekHHHFMttoeMceAvvsiD6CRo+H6AHPh9LRx4Gw9Ifo8RA9HjI8lAGfGX0lafGCBUszR6eDoC5+Yv7SiStWj+5h+Y/Am7BshbRc'
    b'/EG8nooz/Ai8KwheBa+n+n+YHuBdmbur43UL0Y/D60P0Kng9ovjD9DS8/17eHoH+YXqI950CXwWvp1n8GLwfkb/uxvVf8kd4/51e'
    b'TxP9L/KHeD9K/kIN3fBj8PpSvAreVdXF9+B9pz6g/Sctmr/8ycxp85cvSZ+/VMr84fV9oDil5MXzl654cvTIkaP7xJ4oieKK5RrN'
    b'qZk5K+fnLtcIfieOHhqKMOHxxUuh00ibvzxzqZ6nqSuWZk6G8vf+7s4dfE9ckZPTS4v1/E1eAaUd7XqclEGCwTAIxxlXwm3fhU9a'
    b'+hQuKzJYvgu3XQ2eNH9ZwvfAr4o/GVQJRhh4FbjtKnAXMugqcOeKVZkLrgL/Va7WZw64Aj7tXvtV4Y+k264KT3uatPV3+bA4O/Nq'
    b'+Uf41fKftDRz/tXyP0lXHlfSx8aIBbuyXlJWLLgqnwF+VT5Py0nJnJ/9XTokLFeh/+gKFN3vwicsdpHOHPgduHNxTs7V5Cp7QWZ2'
    b'AsG+C7d9D/zu78CnLbs6/WnLkENXgz+yeOlV4SkrlmdeDa7VQAhu+KH206v8V/vr204WP7lI/H66V+JjKRcvzewu/3/D14yUH0//'
    b'YUmzAy0/Ej9kFPxY+tPSNFjUj8R/NHO1+H/JD7ar/ws+trfs/0N9adL04+lDe+ujL/47P5eBpvrx/Jzw+NK7/y/5Afx7fgz+Vezn'
    b'PvakWccDeEiE6S+yBx4S1T713W03fxc/JHr0178H3sfu7IU/LXNp5soV2WIf/gIcRUZTTn3hWrq6gAzsgYdE4Mpyhar6yvyEqpT+'
    b'+vXOp1Z1V+ZT76bvvjI/Ovye/yofPzT+WpL51OMrYPT5/3X81h3/hwaPPxB/4YpVlPQPhSNpfk/alKlyGx5wbopPn66uoZsxzF48'
    b'k9wUryyIN82ckSF4Txm+vcg34DFSrRPhVW4zQ4SYeHhMjjelq99OoMWdrcOdUd/m51nQm5Q9El5woXPuLfO4w3LnWm2tS1pwz2qc'
    b'JfpwEsWY3/rk8fu+lfMszwkF1xQHg60dLBicN11dmIrBtEqk2vGqYb4n79WQC6x1zU2/vvTSPPXxLcGgUvTmadFod5qkh7jbwKfu'
    b'9NaLD/JNcZof5l6lqK7wuXB7lHQHn4qHSsUrRaaHCxBww0J5P87HLZGsRHRmfuW1BjqMb8z8l1unf3P7t8oq+PYk47/uq8k5gL6a'
    b'fHjqE51zDrKjatgW9DPiXREFW4GgXcYD/MVYXJfUSM5q9bdb0BPSxCgEoBEB4+sGnOkSCjLR85e6EldwzMRXYzAtjjkaMOhhcgo2'
    b'LqxxfI6ezYi0GzfhBCmu2zuMK7CcDcKegn6JeBCt4vg8jTtqg3WesQbRovktz6Df8jCuXZKO2IK2DpZXJ1+OEOMgqq2eHJ4YHc/K'
    b'lTtNrALvTzpy9Gt/f5vvHTwUiHUNc60RH97fnyYpIsRwJe2eqdzZhOetuhvV0ZuBFXktuOJ0BjoxVe4+bHe3SdfjAV6YH8heT5bC'
    b'I/PqICf99CnVJKtdxvsQpBW2jiXVQ+UD4XgvgkF0UWreDkgs/cFeiVWWdCc2U7oLE8s7bM9rk4ZBYjd/J7GByqM3EAuQAZhsuPRb'
    b'fwSyDU+t6+Nh/Mt+dJLt3K85yUYBBh47h3eNsLrugy4FbyW6bKcE2fv5XZefwyW2/8B6pDNU8WybV6lW6yLIEwllLEGWPRtv0GZM'
    b'FccxYfi65q20cBQVie0Q1CJNgDbq7mjmPHz+PM+rnYB3+8TgdQdVcldk7qeKo8lWn+g9JA54qHjawONF1jeM/gAVrQDPRHUcln1h'
    b'1ckRTXFKWjg7A28fp8LjE2BFHXO3Ke6mRdeiwxVdnVdcFITnn+5DYd69D4XZzNwBvpHujdqJ50Ir5b9fbzBMByLoDW/z+qRbFVk7'
    b'TRovWnpQKdmznk6RPgZftuk0aTtSKanqAQ6V8wJhSkkeQHL7KSWz4HdRuCFMm+LtUwc/x3zUjNoXWpJoli8sYM42wXHG/gYeAAlZ'
    b'ExewKsWTNvLxMDwrOsCdbQU4g3uIFSOCf5Kwt6Ki1QqI+VV1qx4PaxdGVvQ6Qa82TTvbaMa6Au10cFN8Fu6hOQqkQAGlSv0YJdT3'
    b'EoFqVuuS92uHUR4Vb79jLV6RsQ875wfC4S33kSW+jH0mmhQ+f4YuDBlR4b+P78ezC+9YSycXVniD4s0PvIrYsWULqKZHdAp/r9j3'
    b'GoDOn1EsY/0R2lUjJ7Wl4q3+y8GgnryLl+GaHtsp+8WccaxzROMR1di4pNYSvgFvk7JHSz/j2Wabz/5rk3QTn2C2r6XjhGjBo39g'
    b'ToSSYfS/y2r8FTZfn1Oc2TGXumMv1vz+vVjzcfL+VFrN9CBoHaGAdrC9xzdM1leVIdGyJ5DycDkAIlweRTMRbdgp2itDN11Nqtz/'
    b'dbg2qW8/Lkw6/g4Vyt0IrGmXfQko1TTXX+T+GOdecLktQD4HyPl2dhyxlBQAtHBHQ0Toiiv3FyC/U/FkrQa+AbOYZYygo0jrrlyE'
    b'yTeN0rT9w1hpnNZVQJuxsJoRH+UHayArqxJGVDKZ1luUJ9Bsg7f+WUFZi5nep4ZrdTidVWA9qPWXr1i9qxbsQQkt3oNbso7Z6mmF'
    b'2lBcSV6rPrCJ7vaBpv6xQZtH+Sf89lIdeIMbdKQbD9CNWD7hrrqn+2kaQy7bSeu5JDx706y48Rjr/KqEu95DfM9uOscSj3LM6Ae/'
    b'79Fp8ngYJx517ymj0Ay8FSPa2YZhKkbyETgaV9llGbPCpyobd9KCMODjUeh/ajyhK1z8dyvvfLiegpSinVosd6NSkhBbghde4DG4'
    b'jXiKt5ZFwTuj11ShvJ9OrBYKXghtjqTJwlhePE1jvMiq+doF2mzh7bgIPrQUhKKBjOhiAzKh3WgGtWwLptjq7eW0nfIMLyhHUrgC'
    b'aVatvqQd1yUtIEGlxS7sjLCle+XFfbU9udMXodnqsQlNUV/eSLMUWb3OZ57Lf2WGXE7n0y3CnsqO6kvSZJx5TuHPWO0XRJM3KI1f'
    b'4hvKOF3Y4w4Yq4Q91Uymi3sC6oMv4LRroEaeDN+4VqjitHVxPYqQsZKVpA7ptd6TVmwmM8dBTaT344onA3PuZI7dQsGLKIsTrewo'
    b'XjNVhgvjtB4xtGK5LL8K8bHflvPKoAPlOVaeFMOdO0fU4rzjdV7fs9dE9JFf6FS0Xq4WesKKZnNkwJ4UKxTQLT9JsdwJvb63g4fj'
    b'cq8I3EGVZMaJ/YPQPSKjz+JWoiQT7l/0iU/afFBpejXRtBD1V6ly5+O5D8p5tZGrrgfQPq3z0iv2/Blq1NDM2/QA5jiQqEU+f4Y7'
    b'DuhX20Gfxp0+6KJ2awfD4fmd8jMWg/gsLuvfw4NBMgJIeYYr0x+Eqoqdyt0HFcdhdT9H7oPxUwcd/lx/P9shm89Wb+sATdWdXWFz'
    b'RX4XWgpMaoOCYb4LjojXKmlfYZc6UPYN0TOM4gd5ecSi5SVFrhoKkiZ4i3uv865ovUH+rL9emZbIYrycRSigYwofjsOdmaKVu80j'
    b'3pO7bhUKN1Lnri0OpVufjn7lPSvmLLkAFs44FCCjaDl/7JZj2h0v/pmhyVV3aE24Pqk6BTo4nFYFw3qfwRBnwBs+3AE8V5edVC9X'
    b'hSZW488fI1vgFiIn55kNgsNhZklx/qgJ8gUoSfZ3Lqfb8w9cquf7h76nxYyLkWpp9fIA3MG57/nuLXS4gkT9+CCkVR6rLdqg5ca0'
    b'AKR7Y0iwI+m5OHGQ7ZB+tDnu8/iIyMUiuaznQ7vJNh/ESz933ksz9LQOEhciaIkk61gFu/A+QTrcT0kbrgfe/jxtVKTb+ILiOLBY'
    b'79Eu4MNTcrkjEKEdYBi9jo4trOM6qk+0Cns2EyquXZm6ARfxO9rS8B7QtRkzNY6Erm+sZnU4vdxLM/Xc2Bjn6VogDYBvWv/j+Nj2'
    b'RhS0Tz6nreNsdfKNn1TC49OdC5njpLDHcbLjrLDnILaC5BubFnKENShJJpB7vLsxH7UAO1M07caPtY6t72JgUFhq7E6snVt30kmg'
    b'tJDcG4vLtpU4eKr1nG5yvayteaC1Q2VNWtV8ilXjRaz81dYuBK2j06RTTFxBCkrp27hU/aQCnH4ZKdhljKnduKBFpFNmK1eZtS9u'
    b'1X8zrGBiVIkDiy1hResj4gGU6P+37ZCymd6LX7JNgzotGooCFykFbEFlTyKu0qFE5Mqw4vXjWiAhX6tJ2HOo2DKo6OH+OihF/kwg'
    b'gFkOLpQ+5FswnxHYeXIqbprixRS6j9vsK8ff/A051fk3WnI6mbl3gFJVSsdA0mrqeo1BdOuAYzfkNc1cHGYL/qLgfsyaaE6Rg1bp'
    b'jP/J4olG26mxIE8ETZIvInRKxdcmZWKY8SJz7FQc5UWzB5ZPYI7t8gW7GMHdO/1vevLKjbl3cMdOz9g50jA5bwdud8/bwaXt7a8p'
    b'E0F/7saw1cY4sZ8yMZw+d8sHJ/e6oTPdxSea1OFYgqr7tGUiklKCFcQu4DKDMev1gz8fY53aQqBGpq8RdMp5yQa2rRn4t3qU7VA5'
    b'jc0u9IMmLCULKVIqWlJQX2eFEt/5RpasREK1DJI+hjYXyK952IIn2ZrprOAih7n9tR4D59W/ooHzv39FAwfXpMNwoE2732AOo8Pa'
    b'cS3kM7S2WS5vppVhiSbRDzn6mpY0k3St4ShXGArjTV/x5rFYHUUx/RLlTjOIhk95HjldvDkcM+I7DRJRXxwTXTRtklmHyZ8LGiAS'
    b'otilfy6smfT0nLiyNTg4n9G9i0I9uwPr/tIO1GFVrI69x06oBk58tLIT2oZqvCCjrTgYnGXzze1Z2K/uwqhVFTu0IQ9tLlB21Y1B'
    b'K1tfcH02Sd1dTOvCnQH7Reg/5OoY9dg72h7BUyHNEbpn5Qmi92uih9dDKHw93UdJt3XSGB6HgsWFZZoBnbCNVDzuBlRK/qTQalZt'
    b'k2BzkeMsLiAeC2njVr9mch6ouZAwL8STvhfWgO5JqHZ8apgpd0bmDlLS4OMTAxjUeIcRtDvpY/8AbRXTrtwXiDIufC0pRD38OVTi'
    b'dHZGoznsnd7m7ZJDUSgAf3wdBWD763TogM1HnYNVWS+kAW+KY4ww2uwPfXdLov+sktdiqzd2cqe52BJdZLFOLDgkncUrF1mj+jSj'
    b'rqn3IHMCEq761evIoUQY5gJbFH4jLh9OoA0p5AOZRMunDyu7/o45pzt8hT2JkbgYPMUIBpTdUSv1U3b9hsrVgGP4kvFgvKpRDLnF'
    b'zii7PsE9g5XIweS3g8EZYNbYnRSnulecOzHZY0WhOOZNoThWiLOkxsKdh2d61hgfwg19u871ivhLjPiyHlGL8vFbeCaAnLiNLNqW'
    b'ubYOZVICVNIJbFunlUm2IkdjteOUwX5eGlDtaJxV5DhR7Tg5R6fobpmkOpGeQXE2agTXA8EZ6KvZW+NodInzRVsHbhxNyV5R42iW'
    b'VoLETEqA2Iq7kQZOh+07D2rjvUlkL4LNV6d2rcOetAGXvw97C3e4hUuHsFx5h20dxk4wxxQZKxSsS0W+B88iB+2Udxj61JvGjqHS'
    b'jlunOagOCJsdtUuORRUnJ/yyyAHNvsxYiQn8RkuA1UBvVwsVQ7eXlh3A3erirZ68WoM4FEKqQr1zw5W9M14b0BCUdrMz6tpv0ZTD'
    b's6lrFPmRTbSCrUFd+q1egoPq/AP6js4GSGPaAdz1ijtRKJVBwh53lRaSW0j78wYIXlsva0d9dzvIXcXx7dpw2kbuHWzxSn7d3WTS'
    b'ynkBgzhRDkaID+D1oBkJ3lPi7TbfksBNeKjIIeOx4phBIPbmX8QMkCIn+M94xg8wiNeCYuonnYIIKTxxLJDzl8m1wW7ldIT6pqmY'
    b'dPXs7T02VltWjFJqBRard+QHg4/hZmrcup1kE8fZfPtwnYlSuvEeyNan7a/XhGMA2kDO9iyj2uXR1nAOpku4jblRNUkmckkkmfve'
    b'+4y3HqpH/4yt7TN4TqFhoJro0VeobZHp7gMHbtWO1u/YgI7rV8PtqRbRkmZsxzqLNsX3WfjmUtcSwY3whOF1grwvDvcxibcLo+WN'
    b'IPnZN/GZo7ynpOuEPZteo3HuSBinzmZjwml0WjE1wvr3uUaNbvepKi6wmYco2+iajOvx8klr/qhw3O7uV3CHX0Tz3/6MJ6x8CcrD'
    b'RKkP/jMqD0R04/Wey7TrPbkUg2NWHPsuC+Ao+BxYCXWI1IZIALImImbGUEQ/B4Pmj7ULGTKqEDoKPk5oHxmJ4wHy4no64LlKKHxV'
    b'G7G/uoMAzULhJg0QB/8rrfqFov+BeF8hAKAzzmgfGfMS2oW5zcLoV3fivaJzIXjXK0Tk3Cqojxl4h+iMRZDtGanxgP1P7UbLjNQx'
    b'ePGoMJrvxljDIVZJGcU6supngPsF/L8PaF9o92xG/xz+55r84Tiq1m9B1107auP/oOR9/j+65MXI+3do6/pa8GKjtXSL69qQC4AL'
    b'73yFy/Ui3tmtey4OkA8LN+0JBaiD7ReYs1mgm9wVsNlLXjFiK5VfotO+u+9zlNGZRas+8ezuFvUXl3HzxyG8Wxti31XxdJi4EO8A'
    b'PIA74st3aNfkza1FYcTKkzVHB0gmXVqhfRT6ui86HfkRwg8QHL16c9EjUogXoor9hemFaZpHT/Z9ZxuhWv0aSk/Dayg9o5izlhfT'
    b'zhbocg4JBefwLIr9dKkFOyYUfAmf5F1C1/ralZrv4haeZx5Rkx9EB96qGLzK8nCwznaIbcBorW+EIVsaeOlqYkuh2JcthWu62UK6'
    b'edi31DfiHYPoBVKfFqSBfAPmKMvQOp86QOwXUJxr+QbckAOtp/MDTaYdDXiBShuwFbJ0x9uLNN9QVX7wOo1fy/BGEELCKw5nEC/x'
    b'zSrjfYi51wjD8SrX48C9klrt4tf39g2Pwi2AwvAj6DvQL5J9Txhep9/hyOs05ykI+9xXD2uRmnnpSi3pw/rdK7xBu4X2PVAPk7jD'
    b'3Ovy2GYAv6p7YM9qDWTuq40aoYPCcAzGf7lJu1dWbt7WTfnFFu2+21cP0u/cj4XRX+RiY35V1eQC28RBYliDxkNswG2aKDhrI145'
    b'9xGSwmskS85p5F8MaL8lnVoyTd1XTKIWaSY/I5Br0shNjZh3/iPssDZs1Fxa19J1N1Zn7dSIhNfDUKVZUKUVLkVXbE3OL4S9xyv+'
    b'jVf6luglrkFd2M2Lk7rqqdBv2cRm/z7Kst8cqiSeB6nhHqr8mpUNH2Gat1GtRWPCM/glQJmKDDfQTS+YPN4/44BI67UsxiIzTRCK'
    b'd/zK5t/onu7gcV3KjCS+vS8oVLf/AfXFG/B03VFswGE12NPyhZtX3SJY1w5FmfSMwuemBAxLsjJXjBAd3npE04ebzGGhRmndH0fv'
    b'Mwot2q2iMFykiu6C9zfi6d362+Ha719itd8/mjScM9pdPDNAaDMQf5OV4BlnkE6MhgMMjH4GnZ055p47Qq2bRmmhdNuwRatRum24'
    b'OEEL+AAvHLZqN+bgzcXWvwzVAlDzPIKa+F3tNujocLpUr2ekwF5B5bH1FU15OFSFP1OCR1y1d++iPoU7Y3zyOz5Spk5VKSkuIYMM'
    b'L2hoUZc/q92CcFbdtove8Ar5kt8ACt+LUVRnCMHWoUqAolOSBiHR7QZDiJYe838x+eu7iSbt0g4ggmTfgBA9cnfqgbwQ4g29Un+r'
    b'J/WPQgjKrlNo3ba/gTmgZNH6rd2k35wAsQ5hyr/PC5nNYSWa2ayqJ3riZGCkf/eK1IiRsvJ6TGZV/UsP+lwxojhluT+8OMWs7LoD'
    b'UAt8SOC6kh4CKhIYoROAASyRePINuvZe2Yp3PqgfwFeN41+4Rhi0uiIvKqHhlZiQYJiBO0pl7UyLkJ+SBc6fwcXq+nzEGUimyH1W'
    b'cf9LrVyjXV45qQu3+pT6bPVgU49bh4yShtAQXL48ULLY6kMVswVHUsg+d5O67x9opzYpk2Ck0oyzh9idynmN0IniRbF6FKkfT17X'
    b'zz8QKvfyQMHhaIbPFVw6jNerLlZ2TSmhHucxOa8OBnAPlOBcKKuEAfHD0iN8bzzNMgl7fZAeMOJRE4OBwKMW7miyOxrEeGGv0V4n'
    b'DfY89RAuvnc3VXxuVsQhQ/zRQUdTfgWu+/Y3aESRudgdNaofPdO7agQoQ4ac1zwITEKpufX9K24yBdNS3kfFYFXcbeb5uAFKjKqe'
    b'sNzIpuWv8JurJ5jxLYpuXyy7RFfjaVPfOBDPC+iTWmijjHkZdc4vXybPTSxZ5HSXvRsvDGFSM78fN6D134f+Nr+N5ydjN/U+Njj0'
    b'aCnpAbnrWoGqBvc63gyS8Q9E2WfSHKl4HJU+K9AvgEOgaMmJWxvzU/EUKjY5Cs+/sVZ8FoP7GdOiurc2TovStzbaDkXWMU6pnmD9'
    b'+1IMoFPrm8G01dFWD5ZA4Px5dpxVIxPb1Gv2a5saH8KO/8AuTPBRuiyzBNPRNl6FKK3cj47VRhKmgtie3XBdf+/WL2HdUOXZi+rh'
    b'3TgPEpY7Qt8f52xG/0wTL5CRe4nnd+/Tdsc1sc0E8ZtoFxRkay9u03WE9sONjdRsPbRpU/0/wwHnTRq0Zz/cePjKERlB/Uvlb8zy'
    b'5f65C7YbpXkapmKqHicT0q+EvQVJdGl3Sbw+vxUtpxKPtbOAiJHwNoSXFEVqnVBA/cPfMEfoAVYX7QPBoxFQ64OXQxvaQkzK3nPF'
    b'/rRLv0UvRdiL2mx9HMM7X9ugLeBulUZl63+wuee1qO2rNQ/g2AjNndxoO4VeZ9IrnoqNNOtFVu6WSvniYGGLr6BSHObtkG7H7e8d'
    b'NLBTcX8N7nyHBv7aatwQleQ/jLMVf6A1GW2aXy5xleapEwqKtcqC8ajjrzgh2BDOKqVpSuKLuC1y8r7bsJ5frciZWCPHDdHMb1AE'
    b'XVmor+UCC6iH4fZd6DkT4xj92nzVMrrEDDUF8iMWbaYJxp6DpH9zwqflJtId9l3oxhWHMfpVdqFjdR9uaGDn2/+CG2nXIy7HNJU3'
    b'JuNpFJej9O2Ljsa+t9wIa6sJjHOMRfplN8LaNwB2Ig/NNw+OjxZyx1k0SZpOOJo8hy1YzoXQhE8sC3ya13Ri2Vme1yQNXiJjqhZ2'
    b'wdhYtL7fDRaiCg1JKUK/D4rkvW36cRnpuI/vjOJBZ0QanRn4L224+wDuUOpSfwsM9tswGekOhWMZ5a5MMQI4J92mXxX0cGcwSJpG'
    b'/8Y7drUjFmnTcNeT0mA9JAto76NzOBrkroWSyXbI/77ctUCKlfOaDGKkZxcy3OjP8RAbjf4sZeI2udOYOw3Cjdf7bB2yr7/ctUi8'
    b'nlXDm38wRRtcU7ALKwjV1SR7dfZp/0CAfDVAg/jbNNpaZRr911XLGu1BykQFaQ9h8kuW7rw/ez4YbH0Qq6krVyik2xEp6QivdmLG'
    b'2r1GAhmU7CJJYLuKMKqWmv866lnEcGUiY7IWQJJDvYjcFSZGQRvYtREg/ltYZYVqtnVUnDbJML7D4Cgh5RgrwVC507QqDHfjbe7J'
    b'l8UPnMPytG5FDdi1TPBu04QFqknZiGc+Yi/yjKTtLJN3aHWubKzSQ+ZLqO4QbGDyvGtR6WXo8xhp2Nfses2inRF4Vi14XW+8eOzM'
    b'IYJpAqx+8hfaTgY476CWDKgf7wwBUsESoB6gtQOGWcrETcjbJLlrOe6exlK9PYBUduL5Dq2U/iGcCvh2RA+8V4F/dhoqYg+R2iw3'
    b'XxSj5Foo9q/Fm/x3yl1Lxes0opyiVDSboMONrJNrw9L06LUgk61kBnRlCwVzgY5/jbIW747Dfde/zu96HhfFmRk1FH92fhfOpEu3'
    b'8BL8FvaUf0kaQMk22s9jhRqLZIT4H8rvQrUtRestzLM7/DYSq4T8LvQzS8P1AFu9kmz8JbOyNBNLM/ujlbVZlHYYytsrPcXMwGJ+'
    b'BN31VDybxK2q6ZDxjNa3LqFtGdK8V17Xq2ZvwR58zRaapZodjrNUr2GXv+UVeKr/WQa9oBdfpZm2Uy6u4Kvi3Y4Yn/ItiFnxtSlJ'
    b'/fcyvMGU4EJ0wQNoNMyQL94jfaB48X1RAh4NUFo3gW5Zx1jKho3woVry0RPY5/pIstlZBXnAjuCytKpPN5PLCHuHTqXEilcxfpKt'
    b'ydVrNC82NtQHogCXDEOEt7L101rEPFCB6zS1qLm5lva+AOyx7gvA8syhC8CEPXXSffodYNaJoTvAEuBNne3R7gATLXjVV1EpelP8'
    b'UcIeeinSL/9Si0oxX+riL3Tl5Q+z9TmJVzViuWr6b6YlKLQZFrr6OjXGj/Ua/uzj6DTRsrwuHoZg2VMA8PxwbRAIqh7y/SCrUvCS'
    b'6CZoL1P8mjewkZ3oXijXAkHKVvRSQpTkl5uU5+vugR47Jl39zXO9WK5lJxsX5NWsLtEOKVZePojVeyK/LQ3FgSpZq8CtWIHqvUtD'
    b'hwCgCVeIV8Qrb8dNycLJYJIAHv4A6kupn/yMKcI/4AG66N0MH8+uivVnQE83Dd4N0qN4ua+UKj9jMUoT09WtHrx/bwfETwseB1nC'
    b'N1foumTvAaS7xYcZC93grmDG0jklGazLmCRXWfH8hPy+jiOcgyvehGK0DZ7qt9h2JCvtxo0ItN5oTIeB/xBWIx+0eOvp9m79YDj9'
    b'KLTQfewpRMKNJPZnafexK55mfxzubT+rXeH+h0uaYawOQ9yaEZu0+bf8NuQd3v+Y1YePikJsrlK/zCJ+SlH5VXEjhxl7XS2pnTOm'
    b'vv8Cpn3ihdCe4nPq/Vl4VSB3nmNVwOWnYo2iLV2RV348DC+C7hDjoRjjsvTzha6jTcUxl/WOlYz6xiwsI7obey7/y6RUcvDZhutt'
    b'mdJMNpyVO2PwdO8tDfgJfFPw1nbmbcJZ7L8txmqhEA1cE2Go8Rn1JRveFgBJg+UL4dJAPtd0x035F/Hy4lW3c4rNnDEMyFM6zGHm'
    b'hM4ki176IJ7tKS7WjQvLPv2Uq6GQ9xrvOUAF4TZUXAyz1Zeh3q/xdgLsXnq7hJPi9Ia21gP0ZoI3PFjKflK8mw/i419QUo3sABGS'
    b'g/2l62sKFHxPRKFODa8pICITcAcsq/W/p2zBQMW0lm1Rqfht+Ok4x7w4jFC8CMwKX4TFTgu+2UQMIf5RoXruXbVq27kNG1FE+m1E'
    b'2ze/Lb4fsrvhAl0TOmsRxNoZCCwPBxHzNgFwEc4RpCnrNuLa4OCx1AdwMCGsux2dpN6WizoC8zZewIn2dWkaGi/BpZ+sWllnx8mh'
    b'LXUYGizBVaGhE66U5x2b8YZODJqSFqxnlcqkoE79ELqR67VoQkG5tthbkeeZwnDVJoFZTYY3iAc42er9ExRvG/SMuO2eeTFwerAk'
    b'Lbg8nNOHDZeZHueUw4XclLbQXuBGdCliov1s9tektexnJdAN4rSFXAtbCB83TFwod86WEvO76PyCsQvlAxRmkO7UWJNlWISnAmaF'
    b'ZRmy+uOWykQo4pqzy8NxJB4J73Hty8P9MdDcOfE3vyrRDAWQzL2vQNcbwIINGJ69gaaTUZ9aeR60tjaO0xo4/VKxUJ9+GZKlT7/g'
    b'WXY+cXBoBiYy/7k4qOwHV12PUiyn/fVuI8vDhfUO66y5mkhrc86VllCi//5/nV1/fFNVln8taZti9aX+GFARu+Lu4Ki0FXQaofRn'
    b'+kMbG9qG8qtgmr5CJE26yXstday2TUN9fUQYfyKrDuO4M/7aj5VxXUCUliIUrU6BKhVYRUXn1fJZ6/qDIo7Zc859SZNSXGf+yMt7'
    b'5/6+99xzz7333O8NYKJ/C9AIB+mxg/3qYpYUJPq8g9QwbDLUK1qbKAW+gwytWLq8/wH6WECZcLHrQZXH0YdadRf2YRViYFaszH71'
    b'Nv8xXOAdjVOX+acYp0i3pncrlTo571IlQS6fgfZlhWh5pMQri4E6Wy6/QSkAQpqSQN5K5HIL+agYmYYgEZDnZgTfWx5nKE2PoXJq'
    b'mGJUu307s4/v4eTPsMr06pWfBYNM7PTtrL/qtTB9SgS9+8px+sjJcXpK9Uth+uEwXVvke2YDVuW2DViVs8kP1ny/OlVgdXlCXbkG'
    b'Bc0o1iWaoIaqr30+zvekUaVwtrEgifcj1fjGGCGeoSQMFFrQ2Lyw4np46e0ZiZWrVPkD41PfgJt3cWal1WptLF3bk6SB+ltwb+GE'
    b'humPEnguNkfLKbYNkbyGa8FdAgv5SQE/NHkelbtO0WRUldu+YTiEkCPI9nbMh7xplDka16Mj3yYznCy0vVKN5lNiPRrRwXSbU3Sb'
    b'1h4CVemkkq0nRK6TSgu7M3ZoPBeHxNmB274JzAPuHlTMJ+df5J0OEnGlTk4yyCsMOqVBL4sGvWIdHBmMGVCqTirSccU6FAT9a7pc'
    b'T0ro/ahiVo3KvlG2XG/uR7wT3HQ0405mXFfZS1wELgbetgGcrcYo2EQ8PFXRjq2ivl1Lph4zQl3oEiMVWLpgufy/uGrw+iFm9hFp'
    b'p/FaJ8ZyoBPHw2a9+is7s4fojeuq/w1HUCRDqpfFm6XFK/eK83xfWrTIr1MWymeMd+jEq5Rkhny9+JCGfC3FydN8+3W+Ht3Ih/K9'
    b'uugrcsvVbEr6js6wjEgiGUE7NN+oW6s1AfGtwATENwxNOzNUunmKBdWMG1v3IOSf8Yg0y7f9YQL/u3h/C76w/bTkls2sWumfbgzp'
    b'WvkcKX9Jy5Yvx2pVn5eDwbi98vhaHOhKs5Vfy6Z+eUy5T6cs0cvSkFKfpBQZZGkQ8eefxMWexiRZGjB+KK1uzaooKE+XVrXep6so'
    b'K6uQFhvNg9IiXF45pN4iMO36KwhBOebbP09EO+iryOh2Ou8/gi6F+kBRsPUMjG9X8x1vIqVqSD5oae3luqAdDg9vwwQrpxsPSw4t'
    b'NRukVl6RUwESK5FWLSCxAzWahVdilKW1RGkbMO274HV+pZ732xJxete5YlpSy9kamNceu/8JAxoF5vq+v0BSh3PB2Vg1wPvR7JKl'
    b'yPtR4YBUc4rNkOoRLpRqeQ1Tj/j2pMTwRcPxvP9HBI1epVfeQBDA1rNkB98xrCcEqfaP4d/4FKIF8u3vIWo6vYMsFRRT/7j9rI4L'
    b'Hw7hZ7fcuRnh1U9/RUdErIO4P9dpGiTr2o+6Usg2/r99Z+0NF7GzA2hlH7a9Rdw/+UwZmRzjnhY4Kg9khHY3/cf4R/aUBQeGixGq'
    b'vdJgPCqlaBWdgkXOLS6RpiF63vfqfwJ/D1+D2T/Mt+FKWqh6Olj15FvNS3n/tDitemTzgJpuZ5oX3/5FQriGYhUz1O8HCWTujG7v'
    b'wuv8QmibN+Hlu9xmPegKCTibQnTol+EN2Ir3PYsBpEG577pR39gMfuPmBDSLhZx9pVqfx0lqRwIpZsnDT+At6j9W5NxxO98+L0Fr'
    b'z7yY8QynoiBs1LX+WF6ZY5FmQSRs9a6tmrFRJiZVqZc3YQ8bTk3A6IpMOSXSTFZ9q/RqZTVOb5j91N63oWISydfi0uI86W7w4Dt7'
    b'Df9wt+9sKQOoTQrk/egbi+E7PokPcc9lWmID8VE82xNPpnTo8mp8JJrvs/HsLFgFXvDCtz/OIrqLK4+zvNAAOvtwRzyrKf/MeMxK'
    b'WWk5cOvFzBsr39O2UHMsR3IkwGpsqGP28v6F6Fiqx6IJz0HR5mDER3m/ecp4FeZMYQ0EYznf3o18/n1FsdnE+1+JpWYKLE4yHuT9'
    b'VyDEX6Pe96NeEpXCJHkP/19DPV8Y5PcTPwR5/X0s7z8Yx24vOAD/z/0QRE3kjbiIPP/PnaE8/ynu3DxfeC27CMLfiSu7W2rY+Th1'
    b'7V8g240hTlSfvzO0KmuPC7PhFN5vjSNUrRNnYWhGyMAyDOvGSvLh0R7MbWHS2u6amAHZh8IXPi+SfWkaONU8wr9+mJ40wNJAhqrO'
    b'kPrSasjANFqbG4iV7sZ40oMQk+xzalnUYzKv1VO4NTEMftOiUzgacAdl6wk0XDlOIzDMw/txfMSF2JYbaAa/xATuyQ+J7JyGso79'
    b'++5hOIW8H+bG3PBjBFD3N1z5WqaZY4tpmPYGqA9FKaK0CTvNR6eqfPnaMRniK+1oDVpyM6MIBWMQTRjB7VihPsz8yM14Wcw0rBnc'
    b'12B1gjU0/CBtyCTw/i+RBx5Cu/YdeJxyeF/szy/t9s0RpX2CVR0WeKtWYLQ0UV9fRdtLvmepYbD8j0HzvKhVdMoBXH4fiOH9tVMY'
    b'JYD+j9IWgfoW9l1i7O8LynIKJWeY8aSVIcabM2VcdvF+NHja39aiwSfBAObbuYE2wtraGf6w3HY/aYSnY1lyd4P2PfxFLPWhdjmW'
    b'yaP2ephzBSr1KEuLYsf7FQ4GOMDlli4BORUblqX96mdVodHmqdjI0WYT2q3cq4cE12tx+5tpP6gfhIE4nUnRtazOfd067CxVsZRx'
    b'jKsslgmN9kysruZB5erTvdn+rif59nQgzC8wsFx815stXv5dwT168RLlUZWNgAS0qgrbYG6381O9F51TIp3xVLVasA1X+Xq+vMD3'
    b'1wTwNtV7ee3pgnu6Y8TksMdA6VT1ahYLj7E0x0bGcjEBk4Lz6V4ONGNxJni7dMc0oHrjduDOSdirevRl5qslhnxN23E58zU9ytcr'
    b'4Mt/rOkXvqCuMTITV6lbtPDcDL79VuzuOz+9YscVeGzZAK9X7pjBorsyKjoBAg0jxttrdDKmwADK4FH5gx41uecTvfyR70TMweHW'
    b'T+j47Ho6eDPk+9jQo8b6TqB5cOtfcZVLjNvdTU6JbynmoX/muaLqxAH5aM8XcYl9EBZ80OdIQs8X8a2f4rF3oOqQmjiUOCYX3APi'
    b'qCBleD1mSRqSiwyBR3P7X9bhaAkq3DqdDCpc85CcEVoU+cR4dBhv4qExsKy0BMR2/xiunOMwX/xMMDiykAnOf12urZzMCfG/dK3S'
    b'NoPNQq6AMVu6TClFcaE6fw+h9MB9w+98R2tf7MaaiDW0Kj3MoMsDvqvefVmnKdgXQ/QrVyEb4r6nvGe8k/XR3CSwDU88kdSQqcfJ'
    b'pwPbCI6/bQPRCKi7bZSep+ipJ9cf6H2MnjOIspdkw9cvpB+QT8udGYRBXUII6yQG6aCa3EnnyDqX0HMFPe+kJx1C6yQA5E4CQO68'
    b'n55kPtbZEkZqpy7x9Qu49DdEG5Z7beMblhHL5vIYWzg33osL53n30irlCmWJDiWgeZeSJVd1y1/Lpu3qbxfjdHNv3CZ7e0xQ2h6U'
    b'uisV8y40nMXLU9T1pETQ+bH3SN7tTT+m/scysrdTrK+gjNsOcpS289Y/iDxdsb6emVI9kPY4Wrnzc/r4tnUUFo/3p8JvNc5KVunQ'
    b'lhHfMkDQSq/gl04x7VI2/xDDRmw0DDZuwS/ej+bsct/1bcirvrEavuNPpLi+x8/e+zW/4kHNxqYNbYL42W/DayczAVp6CH6Q7tID'
    b'IOU1eyjDA/Mep4X1BiFg6oPqkK3dmIWt8Gh+Bi20noWH8CIaxnWppmO4a2Dqw0tAzLvQ8q2LT27TkRYypDQfBwp6NWAgAwY3SFvl'
    b'bWhEJO9Es6ORm3HogeIlP8+sj5KfZlZMyVuYxVLyTmZ9lPwgszxK3jZdo88moYr120zhZ2jhU7Tw12r+btDCMRMkA/AKxyht8zCG'
    b'NrJ2oIpEKHf57et6fTA10WP77rCH+Qd3NkJrPjiDPfMbnEYm3EMnDULTSDL6U1dUsNWKIbWrkhCv5d5Aa3fyxzF4N8sxcXb44ONM'
    b'458xWekXcp/auARBHq/3Yd4ycYUAbU0NaJ0+BLNH+Sucl48vqwaaj4OYG1P3fRAMBv+M5ZC/qgSv46uU4TUxC2V0JTwXBcx636np'
    b'EG0OclexXjGypkcWMDyUxlQbYIFFyBK0pcLP7uMrFMayuG0x5yBPw6u6rlzbsMCQ+czGTMmA/0AXWurFGb75C6fsNhAk9nFm75WM'
    b'xpQrkcuUBRRgpZLN9kPMqH8oRRj6dy1s+mxWWVaSTacCphMwnbcopT8E3w+YVAteMwnvA8aPpJMBYXTpuHG0cDetf8PTIpvH1MEy'
    b'bS5/3WKWWb1iHqOl9JdhLrVsOa0JdOZchUF/RUEz4NneLWYpi/RdMTDLv0UpWwB/2Ct9Jdgr5uRm3D1DugK+b1uQ3k2aCvbgLd38'
    b'nB7etCfipjBW+YebyP67KVT5MyBmJUZp0sE0EhkkvQzX9gblfXGjtz3LlVUGpSESztDoo6rHSsD+zHTJg1JuPwprVAc1FgL1bhkz'
    b'85BH8dCKmr4YTbo2kdXYLcpGvNABNMob5pcmSb8E7tpIW9hn7I1Ygo5XWFWjdmfo2K59nPTtZqpq0/UdGaR09zGTSeIJzZgSxUVf'
    b'yFASG5JMs9FUteogGUmueIuffVCzYYXfij0Y2KDtfuHJaJ9m9tmjHan2ZWiOp0asysYFTBO+/bo+ttiZO54WmmuuVDSzVRRXCosW'
    b'OYy4DDnHoFgmEE8FzMcD/7bsYdrumv4QV966Dw92y+bBIB5dBR5jJ7Qti6C/Bt+HEb3jCU01iWAxbFJuHTbpReuw4xsQlFWajivM'
    b'zZfSoi1dHmIy4AVEVgvpxb04Coyq+T3Y0rg/LzdfqjSPytL0gC9t1x853D+xqnJzkmzVa2d1wlC0DzdiWk83/r9pDZdGpjXUPUla'
    b'lt//RFrqTZjS/ozGoHYwg5BpHyoNI9NumvcuR8C0eBsKMOEj7HaNwGNjj+ARUtVg1c7IXUPUY0BVf6hgF/E8htu58j7cmKtAX5BF'
    b'puP/tgz3wPhH9viPyfuZ2U+2Pygu0CaYHVvp3FHHMwSeMuF86Xp2goV/9bFntIs+htTX3ozCt9X2xRRJX67e1oA1uQSe6ut3UKrt'
    b'JwnAVymgyT4uK4XO/Kl5FaEJK5q1he5m+XRRaEZCZoTNSZz0y0BX2MIHWAZtfLrlLWgWI7dtRluPNjSUGLnEuBlpkgRtZiQH6S54'
    b'TT/QcyLWNyY0XqZUGQ6P+Hr09z8Ri/Fl+86kSJ8r5DObxeQbu0K6hX+1De0OFugaE1t2kt1KwyWBLZE5+Ojr50d07ex4YEwR6GlJ'
    b'kVqgWiShwlMmkcJzLTIUsAKMTzAH/Fr9dzOh5qA6eUc/Qxwe8p2ZIpsHOjeXEMBGy9mYxgLclbaeUH/Xj407ML5bLe85fWiWVW0/'
    b'JsamdycOBB7A3Wp2ygbNdaGDXYqiWz1+J92Xh4fOhxCHuXkwzlK4nZZIQ6MbceRWETnyjyLjyAxgRx1kMGDtSz8m71NT+vGOHTw6'
    b'BL39MTSNl1GBSrbuYlg7Hxw+McvUL3rY4fbAo3RNsGnv2t6ZMX2Kea8leMh3dkrjlYjL8kHg0a63Z8UcVmGyYAlKexWzPnho5EaI'
    b'N//JvXyqaZfnn3Dvvp5pRZ5LywLrW47M0k7RMO8gQvYG1rNrJvN8Z2Fa2ICoOqZ+KhLECy0geQXP3Jvm1DidXKEg5nibXPbbhSY8'
    b'WCYgodLhqnE3VqzxCLYai8dtF7ze4hou3ybaVpSHIaIqHHVCueiuXyG4RMEzp9HWcF4fdYJntUA+Gh2uujpKF9xdglPLBKJCljiq'
    b'PTZPUw5ncdqayt2SqyaHGwekqhDq6t0em7PQ6RDta84LWyUSVhhDNSboMNdaLJV3MnzQ8zsINo99TeoiSfA0TeZ+h010uF2pebZ6'
    b'/J8UWtYheH7KPc9p83p/ygNLIscuOhqE8yVwfleK/vzOWHDpp0pe5HCJkzlbPELDpLlFsL9z6dxiYY3D7pwEEJVBuml4qBNhms+B'
    b'aEZsZ5urptq9rkiqHnfOKY7wCilMWhNr3G5vZAYmrUzGNJNiDhdPjryMYJbe8eTz3HV1kMMo9E1soiiCqa5ebIqiWF22BpvDaauG'
    b'OoqkF7kbuTJEwoskQk+yr+UKJVeJA1xybaLoFIqs+anwK7E1QVo5TmdThWCrI1zZPLdLtDlcwIZRZM7kEuom8xVN5+jpDTtDAm5J'
    b'BFEgCnbR7Umd4Jxa4a5PxS/ojqksZ4zH8hjKeGq53e0RcldzTqFWTLVBhlgqHgQgTBUwaUZg3EFA3sU1EBkCrwtOR53DRf2hivNK'
    b'9R6hzmZvquJWe2wIvV7FVTtWr6p2e71VXJ2tZtVqW50Ar+DP4XW4VsObCyMQhZoqbrmtrs6dwi0XoZzeFC79ZiDVOGprHXbJKTal'
    b'cILNC/GtsXnAb41QawMq+Khz1wgpCBLeIHgxMEg1+Kt2i/jlgiqB5MIwtph16pyupmic8igfDKW81DUptbY2mpwv2LAro2yOoudM'
    b'Ss2FfE2MmGgQ7USQ9FAMYUmEHsMfJbZqaBIESETEY4Z66IDumO+o42C0IChERx0KeeoI8A+sGHpl4MXoRRLdZYLd3YDCVHPMcyIr'
    b'F2GPKXJLHs5aXFpvs0NjQj+qd7ug4SdUqIAow9GFdzoxL+d4uymahGx9jr88gnOfEB9kM5oCpa6ZzFcdsKJ9QirUsydA1bMclgtO'
    b'6DJCDaflJPy9FApOaJcFDqdTKw2+hnLMSOHG0MjjYwYwZfgjlDK2J7k1CBCVYFqXw42PxgXuBtYo9Mxx1WihUxnVu0Zwhobj8iJQ'
    b'Aiw2cU2Bx11XnF/i8IqVEWNxHnQxjy3XCS3ncYMHF/CFzUlXH0R8l2B/iSTkQOeL8oCiE9ssyld+uD9GRe5wSWJ0dMir6RMJNxGh'
    b'CPQW7S6GiM+IKBhlQlKMOB7t+PdNHFSvCNLEi+MXNX0ZeCil+vNG1DH1H67cDjLPudghNKZ66TUsKMPyMBzC7MY4sC5T8UKK1R5U'
    b'fFJNNQ4UsxERg4dyp6OGDY8RRIvgsWN/+XvSLHAIzprSWvTMLceS3ljr9tRV0f0H+oS1d0Xhx3KlXAmXy5VxJi6Hux2eZdwq+rIA'
    b'PYdbCl8F5Cef3M7Bn/0Z4fFrEWeFZzlXgdOsC5MumJoQH8dNiUvQJyZxMbHxUy+48KK/Gx8VtNh/+H6MOmqXG6uhin8yip8T/h+5'
    b'3yOc/wmBr58QPi3Nm3JPSlpaWoppUhz8SA0ClcrIb1QTowWj08aGhrSwaEGQ0+j05qRFfsPU4r7oHLUUTj0yawHH9eXCRxbHpcB/'
    b'S5b7Yt+tG/d8m8lxW7NWbNyz8J3+fvDTlgffu9/pf3H33LkPod/sFRtzF5Ztn7mQ4zbkcS1P57/TX5I5d64X3A7l1dZ+DuGSsiyB'
    b'aZm1tf+SdWrR9szeb9dkbZ8ZlwVxLzzGH8je96E968Gp8VndD7ZmIRrj3Llzs672r82a1/Lr+fC+G953G18pynwzpTtr6pE/ZEL2'
    b'If8tuZAOpNkCv+5sq9UK/9nZ8P3mqUUZkE5GJuQ388gf6iFONDTPRtrr7oun3Ar+s/4Pzhid7w=='
))

# Zero is a login/disconnect sentinel, not a keyboard schema. Preserve the
# current executable as an upgrade source for the corrected controls hook.
PREVIOUS_ENTRIES[PREVIOUS_CONTROLS_SHA256] = ENTRIES
ENTRIES = {
    "sandbox_controls_page": 78813765,
    "sandbox_battle_fov": 78812938,
    "sandbox_marker_visible": 78812994,
    "sandbox_zoom_changed": 78814250,
    "sandbox_particle_update_queue": 78808752,
    "sandbox_tracer_update": 78807817,
    "sandbox_tracer_position": 78807934,
    "sandbox_scene_shader_clock": 78808878,
    "sandbox_load_keyboard": 78806762,
    "sandbox_save_keyboard": 78806831,
    "boss_stock_panel": 78791602,
    "boss_screen_root": 78791512,
    "sandbox_boss_menu_open": 78783232,
    "sandbox_keep_replay_markers": 78775726,
    "sandbox_graphics_page": 78778162,
    "sandbox_blur_material": 78813082,
    "sandbox_scene_graded_blit": 78813657,
    "sandbox_scene_blit": 78813549,
    "sandbox_refresh_score": 78774560,
    "sandbox_message": 78809021,
    "sandbox_reset": 78811684,
    "sandbox_frame": 78774820,
    "sandbox_compute_marker": 78812530,
    "sandbox_draw": 78775824,
    "sandbox_mouse_hook": 78768652,
    "sandbox_binding_menu": 78807048,
    "sandbox_binding_caption": 78774127,
    "sandbox_binding_name": 78774068,
    "sandbox_set_binding": 78774272,
    "sandbox_reset_bindings": 78774186,
    "sandbox_controls_version": 78806957,
    "sandbox_migrate_controls": 78806878,
    "sandbox_minimap_extent": 78795927,
    "sandbox_scene_particles": 78808263,
    "sandbox_open_replay_folder": 78807415,
    "sandbox_scene_animation": 78808167,
    "sandbox_scene_wind": 78808191,
    "sandbox_scene_wave": 78808215,
    "sandbox_scene_trees": 78808239,
    "sandbox_notice_attach": 78774687,
    "sandbox_notice_detach": 78774750,
    "sandbox_project_markers": 78775376,
    "sandbox_gun_marker": 78811948,
    "sandbox_blur_slider": 78778389,
    "sandbox_training_roster_added": 78791422,
    "room_header_description": 78777353,
    "room_load_description": 78776969,
    "room_get_description": 78777684,
    "sandbox_move": 78774993,
    "sandbox_stop": 78775258,
    "sandbox_zoom_migration": 78795892,
    "sandbox_particle_lifetime": 78795744,
    "sandbox_spread_ring": 78795798,
    "sandbox_setup_reply": 78795826
}

# The direct-return build changes only the settings adapter, not the sandbox blob.
PREVIOUS_ENTRIES[PREVIOUS_SETTINGS_BACK_SHA256] = ENTRIES
PREVIOUS_ENTRIES[PREVIOUS_DIRECT_HANGAR_SHA256] = ENTRIES
PREVIOUS_ENTRIES[PREVIOUS_BATTLE_VOICE_SHA256] = ENTRIES

# Generated from sandbox_client.c by build_blob() with GCC 14.2.0.
ENTRIES = {
    'sandbox_controls_page': 0x4b29a48,
    'sandbox_battle_fov': 0x4b2970d,
    'sandbox_marker_visible': 0x4b29745,
    'sandbox_zoom_changed': 0x4b29c2d,
    'sandbox_particle_update_queue': 0x4b286b0,
    'sandbox_tracer_update': 0x4b28309,
    'sandbox_tracer_position': 0x4b2837e,
    'sandbox_scene_shader_clock': 0x4b2872e,
    'sandbox_load_keyboard': 0x4b27eea,
    'sandbox_save_keyboard': 0x4b27f2f,
    'boss_stock_panel': 0x4b243b2,
    'boss_screen_root': 0x4b24358,
    'sandbox_boss_menu_open': 0x4b22300,
    'sandbox_keep_replay_markers': 0x4b205ae,
    'sandbox_graphics_page': 0x4b20f32,
    'sandbox_blur_material': 0x4b2979d,
    'sandbox_scene_graded_blit': 0x4b299dc,
    'sandbox_scene_blit': 0x4b29970,
    'sandbox_refresh_score': 0x4b20120,
    'sandbox_message': 0x4b287bd,
    'sandbox_reset': 0x4b29227,
    'sandbox_frame': 0x4b20224,
    'sandbox_compute_marker': 0x4b29575,
    'sandbox_draw': 0x4b20610,
    'sandbox_mouse_hook': 0x4b1ea0c,
    'sandbox_binding_menu': 0x4b28008,
    'sandbox_binding_caption': 0x4b1ff6f,
    'sandbox_binding_name': 0x4b1ff34,
    'sandbox_set_binding': 0x4b20000,
    'sandbox_reset_bindings': 0x4b1ffaa,
    'sandbox_controls_version': 0x4b27fad,
    'sandbox_migrate_controls': 0x4b27f5e,
    'sandbox_minimap_extent': 0x4b25497,
    'sandbox_scene_particles': 0x4b284c7,
    'sandbox_open_replay_folder': 0x4b28177,
    'sandbox_scene_animation': 0x4b28467,
    'sandbox_scene_wind': 0x4b2847f,
    'sandbox_scene_wave': 0x4b28497,
    'sandbox_scene_trees': 0x4b284af,
    'sandbox_notice_attach': 0x4b2019f,
    'sandbox_notice_detach': 0x4b201de,
    'sandbox_project_markers': 0x4b20450,
    'sandbox_gun_marker': 0x4b2932f,
    'sandbox_blur_slider': 0x4b21015,
    'sandbox_training_roster_added': 0x4b242fe,
    'room_header_description': 0x4b20c09,
    'room_load_description': 0x4b20a89,
    'room_get_description': 0x4b20d54,
    'sandbox_move': 0x4b202d1,
    'sandbox_stop': 0x4b203da,
    'sandbox_zoom_migration': 0x4b25474,
    'sandbox_particle_lifetime': 0x4b253e0,
    'sandbox_spread_ring': 0x4b25416,
    'sandbox_setup_reply': 0x4b25432,
}

PREVIOUS_ENTRIES[PREVIOUS_LINEUP_SHA256] = ENTRIES

# Generated from sandbox_client.c by build_blob() with GCC 14.2.0.
ENTRIES = {
    'sandbox_controls_page': 0x4b29d27,
    'sandbox_battle_fov': 0x4b299ec,
    'sandbox_marker_visible': 0x4b29a24,
    'sandbox_zoom_changed': 0x4b29f13,
    'sandbox_particle_update_queue': 0x4b2898f,
    'sandbox_tracer_update': 0x4b285e8,
    'sandbox_tracer_position': 0x4b2865d,
    'sandbox_scene_shader_clock': 0x4b28a0d,
    'sandbox_load_keyboard': 0x4b281c9,
    'sandbox_save_keyboard': 0x4b2820e,
    'boss_stock_panel': 0x4b243b2,
    'boss_screen_root': 0x4b24358,
    'sandbox_boss_menu_open': 0x4b22300,
    'sandbox_keep_replay_markers': 0x4b20629,
    'sandbox_graphics_page': 0x4b20fe4,
    'sandbox_blur_material': 0x4b29a7c,
    'sandbox_scene_graded_blit': 0x4b29cbb,
    'sandbox_scene_blit': 0x4b29c4f,
    'sandbox_refresh_score': 0x4b2019b,
    'sandbox_message': 0x4b28a9c,
    'sandbox_reset': 0x4b29506,
    'sandbox_frame': 0x4b2029f,
    'sandbox_compute_marker': 0x4b29854,
    'sandbox_draw': 0x4b2068b,
    'sandbox_mouse_hook': 0x4b1ea0c,
    'sandbox_binding_menu': 0x4b282e7,
    'sandbox_binding_caption': 0x4b1ffea,
    'sandbox_binding_name': 0x4b1ffaf,
    'sandbox_set_binding': 0x4b2007b,
    'sandbox_reset_bindings': 0x4b20025,
    'sandbox_controls_version': 0x4b2828c,
    'sandbox_migrate_controls': 0x4b2823d,
    'sandbox_minimap_extent': 0x4b25497,
    'sandbox_scene_particles': 0x4b287a6,
    'sandbox_open_replay_folder': 0x4b28456,
    'sandbox_scene_animation': 0x4b28746,
    'sandbox_scene_wind': 0x4b2875e,
    'sandbox_scene_wave': 0x4b28776,
    'sandbox_scene_trees': 0x4b2878e,
    'sandbox_notice_attach': 0x4b2021a,
    'sandbox_notice_detach': 0x4b20259,
    'sandbox_project_markers': 0x4b204cb,
    'sandbox_gun_marker': 0x4b2960e,
    'sandbox_blur_slider': 0x4b210c7,
    'sandbox_training_roster_added': 0x4b242fe,
    'room_header_description': 0x4b20c88,
    'room_load_description': 0x4b20b04,
    'room_get_description': 0x4b20e06,
    'sandbox_move': 0x4b2034c,
    'sandbox_stop': 0x4b20455,
    'sandbox_zoom_migration': 0x4b25474,
    'sandbox_particle_lifetime': 0x4b253e0,
    'sandbox_spread_ring': 0x4b25416,
    'sandbox_setup_reply': 0x4b25432,
}

PREVIOUS_ENTRIES[PREVIOUS_SUPPLY_SHA256] = ENTRIES

# Generated from sandbox_client.c by build_blob() with GCC 14.2.0.
ENTRIES = {
    'sandbox_controls_page': 0x4b29d9c,
    'sandbox_battle_fov': 0x4b29a61,
    'sandbox_marker_visible': 0x4b29a99,
    'sandbox_zoom_changed': 0x4b29f88,
    'sandbox_particle_update_queue': 0x4b28a04,
    'sandbox_tracer_update': 0x4b2865d,
    'sandbox_tracer_position': 0x4b286d2,
    'sandbox_scene_shader_clock': 0x4b28a82,
    'sandbox_load_keyboard': 0x4b2823e,
    'sandbox_save_keyboard': 0x4b28283,
    'boss_stock_panel': 0x4b243ff,
    'boss_screen_root': 0x4b243a5,
    'sandbox_boss_menu_open': 0x4b22300,
    'sandbox_keep_replay_markers': 0x4b20629,
    'sandbox_graphics_page': 0x4b20fe4,
    'sandbox_blur_material': 0x4b29af1,
    'sandbox_scene_graded_blit': 0x4b29d30,
    'sandbox_scene_blit': 0x4b29cc4,
    'sandbox_refresh_score': 0x4b2019b,
    'sandbox_message': 0x4b28b11,
    'sandbox_reset': 0x4b2957b,
    'sandbox_frame': 0x4b2029f,
    'sandbox_compute_marker': 0x4b298c9,
    'sandbox_draw': 0x4b2068b,
    'sandbox_mouse_hook': 0x4b1ea0c,
    'sandbox_binding_menu': 0x4b2835c,
    'sandbox_binding_caption': 0x4b1ffea,
    'sandbox_binding_name': 0x4b1ffaf,
    'sandbox_set_binding': 0x4b2007b,
    'sandbox_reset_bindings': 0x4b20025,
    'sandbox_controls_version': 0x4b28301,
    'sandbox_migrate_controls': 0x4b282b2,
    'sandbox_minimap_extent': 0x4b254d7,
    'sandbox_scene_particles': 0x4b2881b,
    'sandbox_open_replay_folder': 0x4b284cb,
    'sandbox_scene_animation': 0x4b287bb,
    'sandbox_scene_wind': 0x4b287d3,
    'sandbox_scene_wave': 0x4b287eb,
    'sandbox_scene_trees': 0x4b28803,
    'sandbox_notice_attach': 0x4b2021a,
    'sandbox_notice_detach': 0x4b20259,
    'sandbox_project_markers': 0x4b204cb,
    'sandbox_gun_marker': 0x4b29683,
    'sandbox_blur_slider': 0x4b210c7,
    'sandbox_training_roster_added': 0x4b2434b,
    'room_header_description': 0x4b20c88,
    'room_load_description': 0x4b20b04,
    'room_get_description': 0x4b20e06,
    'sandbox_move': 0x4b2034c,
    'sandbox_stop': 0x4b20455,
    'sandbox_zoom_migration': 0x4b254b4,
    'sandbox_particle_lifetime': 0x4b25420,
    'sandbox_spread_ring': 0x4b25456,
    'sandbox_setup_reply': 0x4b25472,
}
BLOB = zlib.decompress(base64.b64decode(
    b'eNrsvX9clFX2OD4Dgww4+gxFRmWJRRuam0xZOWkbCiOUjouOg/gzLTHFnyvPI1ZSgw+DXK6Pmii2/Xq379pdt61dS1MUy+FH'
    b'gGU1KiUqFhnZg8O2KC4ilvM55zwz/DBre3//+v4RrxfPPM+5555777nnnnvO/anq4C/jt2Fn3jZUTvJLJr9kVFW/35+mvh+r'
    b'08lVpmnNC3ddvORk3zhYZdjGRYP1fq/bI5qU4sRH/6pj5TNm+U9ZPDNmVTqFqZ68CnPOYD37ZqpDyTWySsWmyi1mIcqm+u9P'
    b'8x8WzDaV1QtRoUpmx4xHIQYgsk/THUA4S7fABfnICs3SZekXwJtrsn9j4tmloXKHXzJYPD4Lq7Z4mK1VsbVm6dIgk1PT/cWb'
    b'AYHVwEts29JQt188ym1Gq61V2OwRdnmUzPMzZgdSSVftd+h0edVOeDryWuohAeZOgFKGJdTepmdbhsErU0bg0x0PT/cBcWVp'
    b'GGBZDrB1H6xG+IQPXIlyhyD9Syl49QWdTnll5x+RSByEKU8bhV2hfAu9K6vwafjAALHTOCWiXkuEkfx0YN31Fk/ee4jlGDve'
    b'AnnVQnxhSdZL0m7l/X1A13Kixp0MQD0QUVLC2csjiUIski549SFI+OXRCHk5keAD4SnsGsQVLAffgmkqSfcEMufOgKf/XXxX'
    b'My77/fJ7CNBNE3+36ESM4kbKkE8koa/kSWbBHCq3xHBHNEuOM7MpcdFClCEuQJl4o5HyezllJ8VaI+Urr1RBppWk8ECSWhYp'
    b'XNh1TyBD7gVIgggpz9wzVT34A+YFgbrpgvt9KGmNOxW/gHOlD8OnfDlS7Gc5LF82KOMeEbZWDPEy9wRAADlwp8FvjXsKPCMI'
    b's69kqqFAB3z6+suXTSsjlHHXaRHk95DBOjGOb/4P1qUy1i935OZcx5P/44IqzTGxLROIj0h1UTswJVVjChZAX83HAVP6IFPS'
    b'f5IpU/3eJOvLWHjBHYFJ9BA+9bM4kL2aY/BMd8gtJv58q/8PBvcJwV2Ngn5KL+S/h7JvYNULdAk63YIJMfCl82+MOwfiXen2'
    b'CPkvoxys/XA9iJS/ZF3r0lC+3oOyX6Gs/QyBk5lTZfYW/yHuVLm9hSWNVNaepgD/IcXepmydAyLLkkaz1iw94KlrvoeM21tQ'
    b'GvsLu2xto+fl9GHyRsyFXtnqGQPIreosQGIVGdvvcx8W+xXZ2pS0elfn6JUh2+8rlP8MqIXy69iOXsHSQHlZPZXY/+r3kD8o'
    b'dzr7HBr2JP/G8+1LQy2HmfO820NNeTBPHw0k/6PYz08CrQB5OOMvToAWbLWdDzbdjhmzgXlhc8L+rmPf+L0WxLpOLt0OCYZI'
    b'JsthV+lfUW8JWyqYF1WPeexISJGvmODg01PZ8mguDWQZZj4rRojSgdoxsumpM9iKCbPlotQQnU4/S4gaO7LSCa37G0fRwMj8'
    b'E2L4mAdmGv3iOYsn/8SMWZAN0meoOtgnDnZEbhnIbPWogVpqQMFg0lG2BrlzntSvxtaCzbTa1mDxhVsOyJ0RKwdxW8v+SFQf'
    b'h5VUPau/cMFy+MIFAMoVCYVTwhoojNVbDlcn9zt5+4ULypgQIKwU6JpLdYTSr0FxNnB7/WS/t6cksRolz/vXhbp0RWpwsI/Y'
    b'WcgWoLCLiuxq+liXVxmLgQA4C5n1H+G2+t5KMPVWVIJp8AQ5HAh1cCersXjkvRNCsED510A5sIiN3NZoXbcmtq9OJ5r9tkY5'
    b't7Gv5LN4ms8CWptgzpsJiMLUA8Lw8uzIUix881EtZP2qFyFkeO2K5mO5p9uEjILV8D2f2+A9ylZ/zFbvOmiSc42h85mt6diS'
    b'pi9z648tOc2lemkhJCnsyg9JhJxYW8Xp8FljU7GKgb34w+1qeaMReE8fs1oiWtOgKTFT3B74jmUz4wzc1gqt08g6mLNe3X03'
    b'9l1m7qzHvorPamSthfk3InWgzPPXTICyYcP6HaoHyJDUF3CEXTsJhV1k59QfQD01D7qiKbOj6azaoX4PPWNepXEwpNFiZPZW'
    b'dXcHNJWzrFN5XqdL1IUN+fJtA1Qo5IhLLQ52wv85UCAiNYnDdNStQINITWCFTSgIh9amJq5NS6507pmHn9DRHlF1T1BdyMl6'
    b'lBS1CvXeYZDX4mTMIGhnh5k5TMxhYA4jc8QzxwjmiGWOgcwRwxyrmWMVK04FNQL49Nx3PT6b6GkiCBW0OIWeE+hZhYkXR2OC'
    b'xWZ6xtDTQE8dPWsJ53t6f4nen6fnZqwpuVSn/dXIOwNvjI9AXD6MnvH0jKPnaHqOpGcHPVvpuZyeC+i5TY+09uk1WjMCYuyY'
    b'5D4MiuSEbxkrZ58rrqpBrlBriPQdf8oANsC3Sl7G8mdDreHSSfnZgTrx6F6MzmqxmpZ2QjWBQhUrOAhUK+gj47w/xWFw6Dx+'
    b'Hb5YvdJfrE8bpTBrtkEU2HFWq86HPpM9bWTZhukBFac1pku3YGMKHUSNaZi8KloAJbwyhEOjL8MkVdtK0O4jdaxGCpU/gl6r'
    b'xtZAWbF5ma0O21m9UjB5CwIOKgXTtqCoN2LPymy13HmQdagzL4ElAkL6D7IC+iglhzcjdpOaRAFiiOUEtzUpJV8CWB2uwcLK'
    b'sC0T+AyCY4Lg0CC4DcH6INgQBP+A4DOdAXBYEGyEfKlHguA+AC4Kz4c8TYeMjp4lhqb4/o2f49EUcD0UK3Y2o0nCnbWQ/5e0'
    b'aNeCBaOUXIOEirACbPW+MqVkLpa8Q11FOErBzcSIJiH/CKbsbIKgWVr0AVR0ij6eotc1P4nNsiROo3BfFxqkMgzR4gjN2zyZ'
    b'0BI0NEFDu1dJMSklD2qpqZ0XsVkxZwOw2X0bZhzLnIREvoSgRGZraDYhld9DFh7eoslRk1p5EbvPpgv1oCuF9/VKmtfVGSGs'
    b'PYXWVW7jaGFDPbwtcjZGjlGSQ6C2G33HWAXkgV+kCiVjqyv/KwPA8J65nRsAnruMeYI+vV4pWYBBqQZub2QxfFYDSzWCPkg1'
    b'sVQzt9exjIEsNZrbvSw1BuIP1uLnb9A6oZQ+gOpsYc5W4X2zMt3rugTZ3YRiNd3LZjUBv5VZLQy0ZDQX3s/QKw4s0MrQRN+A'
    b'Rc6mSNkToky50cspXO68+dkZwvsxex+A6GAnh+2dhe3miDROmaRP3IMSLneGSFu5swV0Nqthk0zc2commUE6JBCXDqVkmVbG'
    b'3A6qkf6uZ8NjxTC5JtwXKtcY5aphrIOamarcBC2s4k/whBYHvcssIzycJnjYzUJ8pRB/qk2Yhv+V0NVUCfFfwetX+NomTPII'
    b'w9cUQuezsn+bMLse/r3wX+vrL0w9AfGL8rGfij8C3VLMLHikGeCRatTMtd9gsjVD4QnKHlyYYPffxMdO4ZMzmCEOLEADd8yE'
    b'HyMIjOrARlt7Z1IcZk8VdnvLVTO8zpgCjyUtbcJQD7z8dfmL5E7B54fckQBZhWxm1MLvBswnYKxdR7+zyuF9w0Z6n3YI/iH3'
    b'GTNS4aUZ/u2tbcLM44DhyIAvKNS0pJkQ7pgAj6Q0CPsMXrZuptgzy0FRQoJRM+bAwzHPt4jVDvEG8zcU0h56BggcxNzlU4yM'
    b'jzE/z2v5AFaax0PMmccA2ACBxxAwDwCHAjSn1QH0EEIXYGqUSKBgWIhFi+HxuOg+AAG3INZyMhbgKwnwM3zw3ygkQzaixgH/'
    b'Mz6El3Qja2XjgTtRSzHj8yGfUROje1kxZFbKLfF8TT5p0zq+ppBe6kunAHlesg41iCnEfYDZD4oWJbfBvzPMBe1IKXbNyEP1'
    b'O9V/mNsPKsXLb/bq4F0pRrOJXfQfzuA27/QHkYoUXpoBP763g0nLpUZUrKKR528cBCGVcqcpJ4wnb4yshMcDlc4AAvTeYgRb'
    b'Rzg+AZH6sAkbI30GeD6g9WCQfVYrX9KXhQP+DQfk8nD3YSH5mLU+O1z45yG919d30eEBSrI5XF87pB6iTFVWxxnlplZ/zvcB'
    b'j1l9Ngb7nrXwJOGcwGw71XcfR5W9kx1Xnz2PDUuKs7TXJMX4B+kGsnqWvYrtQIMgUB7liY5Hm5ddAH319Eid+DnEU9dTLPFD'
    b'+WmzTkrnSbHwYWadQyryOr+CXkIo+BK6ELefqhC6MjK/bTXQZ2kGTY2tiTr8pNgsyEYDdzaifRZoK7YmNM18j/OkkXJZnNYL'
    b'bhPnZ+X4vfPdnidnyWVoGuiItjQpQB0suxBdgH6Aeo2MeIj1k4loLNgdT/Zf852hmhmF0bSQtOnw5lid9yEQGTjYy8FeSoq5'
    b'cHhwBXNud50KEW/lSQN5MZqecmsISxooN4bIHXqIizUVqm5I0enabdsNvfDMhGfuxgtTnwA8YW/mdlO2QR6/KhGixIrheeNX'
    b'YeYRHpkd10XAdd4FBG7XuYBWF4loNS5AIiKbIpoh30kDWXneVzIgMvub20LE2KxYbtumMdEg2980ZEX1+ja2Jw00C/mLIFH5'
    b'6Xgw8eeiXdUBqurBWZiRtZOQL0nDQFoSuWMKH58B/FRspWxCnAF6jOi4gJZTl3diP1TKnftAhbGkxcyxnNs80FJZkliThNYd'
    b'sHltUiK08r8YXyJ19oruJdSxlZqmmXZQGP5RjgDwEhPBK9qER8sxTjIgeIX4j1CdCMOPEM4rJqLx6HGCmx3LNaVjXm+guM3C'
    b'8EOEt96sfQPqGVQwIiIvpjJ4A5ID3aUQfyygRo9rOjNqFogOaLSZqHLsTVBOLDBaHVjWfOg7hfiPgX1m0tfTQCmaCzQFGbVo'
    b'uabpzHYv9jIQioWzAfGo8YtRs4m+64mhYjiY7f2gTYEbKcSrQnwtl97sm73qQvXyQQadZHK3S4L89AidFOF7qvR+HLUIK30D'
    b'8+uIBcfMyC4OOWQtX/FooMFhPhugucHvkkZ0ppqgobFWEDoxlCfFp0FjYGcDzQHaAhiuhrjuBqFuu52aA/a2eaf/p/ESGj3Z'
    b'4DGsmkqNgtu3q5lzdbqMHtpB6wtvjMa+8JZo7As/Ib1rBitXWWvfgEMRxTgUgWaGjKbE1nMlOt1kgNLQhK0FUlsaHNcLCY7r'
    b'Jab7ixNp2E7u8IsTe43p4djjVH9xXSuObEDsGG4DV99qa5X6A9jVisMIkBr4/M6mqdqgH9QZ9HF9gegCCvZdB2HgaGdF+CUV'
    b'PGEM94iNODzh1bqQPbeQlp6arryHY0HqiGtRlY6+lgYGyZlxz6NBpra/sy0zaZgpOFbXY5hrDg1tjeLKzK6hLWXqPZP5Foyr'
    b'nj3j92fkaWNboDql67l7MdoI+T+sphGj5fiR/IOLE50ka6W0Q6FUslYr6xv/SAOH88gcxKFGdcXlXl5oOpeMDnXVNeiD5sNT'
    b'Gfex3NF/5TWqBZJlknFGWOOiwfrZs/yNizwxSn4oDsbRcEow6oMU9eGeUdubA1F1i4NREyCqZ3RXVBoIUUMoan94qpXN5PNW'
    b'hm0fepve7wVprweItVW6DYy+CtAe9WoeZqgTXgouay9YhOaTzyDRYHeu5Bod7LL6tygk/G4UutSxPJw/O5CBnWtrUGc2k8ug'
    b'PI8jtSDmsnoPZDknTO4wSOOmCuZxBrklhobjxkXz9JjgAB00e7/U4D/CatCM/guq6dyGu4W1L5F70cht9aoT8tGMxkLeQ1RL'
    b'z/IUQyoODK6UnzUKOcsVsPjsjdwJVn4d0FJvgpz8kgQz3H5pZCAN5Qfqiof4pbr/GnM/2g8oqWT+VsTqaBANmK6YkTd/hKc6'
    b'UQ0wfaP+JDBd823r1S0+6rsfZhWaPwvu8IPy+2l6sljYO1hIn9lKv5IR2twafJP3YtPUidfKe9fRSyRW0Kzmkna/PygvmHx/'
    b'Sv5GTP7TbwPJJ+76okfyA7TkI+TvjGw79miB6A6HekjAyCcF7LE61A3fkr9VqTadQQ+qg7zDSR3WjaqWs8OM3qYrcsL7X+hn'
    b'gBwGPH4+y8hzTYr88edvG6Y6/N7ZwGQhHw1APtUMOfj635CxaiAnwseTPkrF1soKcLyCr6WxhnQTBI9Viuv/vSbUaoYaSgPV'
    b'Ifbhk00QxF3osgHCYJ46EryaG/mYkZS54uRNzyJ6BDsHlM+MwA6lFSvpXECaZ7f3HiJKd6gn+2OZm/trsmyDnJuZXeVSDPoQ'
    b'NhONDEXTMBt4FQ3cFgvyzW1xIGbq0tOBrKsVzZSfHFYZqNJQaRF4gqOSDBKYUUZwP3livFUPlpqtRS6jHpjrxPAHQW08tHKM'
    b'NSmeOqB1/8J+u4VPNXAwzeJ5OHNMYEmpPMXIktJ4H55uYElTmCODjwPATA7pjsY2mxTHnXXgdDIphkuNOLIGRXDG8dwWJkVD'
    b'1xm2fJ+s51ITs8eyXBP6eZKROQfKVbHIh2CtqXX9kBGN/WicDEoO2ofZW5EdthZV/iYgC/UqlTQuOARjlm4Aj3FUmkGK4v2t'
    b'qfFSJKClxaueFshZrhkyocjeWfl6SBPqAtKfPkNL9QpDGTLgoAw8ShkAN8kssNxXmf117E2fV0MoA5YTrCbMVbEGLNKXwCkd'
    b'rwYEaTS3vQ4cnsf7Uab6S0MAeLt1nEm6lT8fC+x2n4AOKlTZMPqt7FBrrWhSNiw/vgbfQoDkMZCPDvW++YgmDeK2V9E1fB7S'
    b'BV/9dW57qUdH62/k49BeOM46lNxt6j7MwDlWDtGXnoVOxmzbRlqj4CANyaAJVlOAxjC1vQK0lMHYYSWNNCYNuqUEQXw9foN2'
    b'MYMpMCEuWj2Gc3rS85A0ZMDvBbLeoDICQXQ2kTLqQHUENvKbgCxXJfTIZIVBF+wDeK5RvdQX+RpuApWw72skbEKtMDVMFy3h'
    b'9KBfGirnmnDCpQB1EE8cyVNnQquKVuQ53wGP9FJklj6vMjbNq/MfCaRSYdRdUX/qy5hKzZ/64rxJXgvqKGZ3sUvqw19rjSQ/'
    b'bHniZ9BfU6dqy1c3nCZlO4DboWdd3T10q3FZLqVGwiqlCLk0kVTjsK6mdSvGH4Pa7Tiwvhq/oicjv/OhYMfV7Q40oI06cXhX'
    b'jNvlsu9Ra0rXyGUDyW+JkMtoIF2MxGjH1f0jdboguuB+gjLpsiaZBPcMfOe1ehpACWDX/BaTc/HtJFvt4k3cns/7KM+ReHlB'
    b'vJ4j8fKCeLUHs/X54+TduEWcsmwX8otDAta8KMpl5DCJgwSzTJIjk1gUk1jYGsFKAiPS64vGkj58Wis3yJHa+R3JHAoH+AEk'
    b'H9CT2ZtIlM6hKFkOqOtOo3zEMN5Es3ZiYKZSLttIXmF+Xxpnz1dboYWB4E9MhUd6MtimYDunj4THxNEMbehxExTbm/A5LpGR'
    b'+QPtw+kFHxzbZx1oIJo1CLp30A/jeAshqo3/IsqZb+Kw0PbukWf4lHZyGo4G2717HNq6A007wY3D6eBt51OPUDvEq6T55c7H'
    b'hLUoGjSkdFAbTsJBERycmXRAGL4hFZ2Mggg9kf/7m1oy8jYkGP895PEtLe/mLdrvtA5E205o044AnaNC/GV4/YFeh2+dQOT2'
    b'UvhQxN2aRt4OpjvzuzZh9lGAvRegBfRngtVv3p9MOLPLhfhPAQze07S1U5DQ8BryhPZnaB5TB4RzmskDjM8g4J8YsWvMBx2W'
    b'tcvJlRnaKQzHwaIaBM3UcoBjMXwnFexjIvvPANkzAIBwHOIhXoOkMmIp48hrJr+kOSmvbdN+X9S4FLVju04ThW++Jhk7m8Zq'
    b'8PMPj0EvD1J+vVy2gJpi/6lBoZ4PQp3R1YT9Xvk9kWZvfwNiWUpiWcjOkWDaa/msgyCSZjYTNNyFr0koe7kwoCW+gQ5YlU5R'
    b'F3MdTxsGfX5/7jS16tMSudMMP8mBWdrh4aht7gnXtE0CCohyEO3WS2r9F6BLtqj4UY3kLn2LM9n4rWydtRVdhiocp3Ujulr3'
    b'DQa2dAGUrUsARX2PwN/3AD+D4L8QWOfvBq9H8AYCG3qAX0fwKgK39iCyF8FzEfzy+R7gjzFXx9RUDHB3EOgLACnv9UXXo5y5'
    b'a7szfBv2g549zVhjb0DxaCqjZmUYWi4jlS0Uo0PNmQWtqEbEqQz/uxR7CyWlUHirQ3nZi8TGzYZUCnCSkh3zv4tsASeM+KgU'
    b'6FzNerDdlIJYLdibMT2o/LXuRf17GNbBP8O0OsBGiiZDsBomneyqBmI4a1X/cLq7Jv5NNeGhgp0npH2Xg8XvVeC7m67k4mXk'
    b'4k1NV/LcDBKuGgAsPxMtrAzh92k15T4gTVNe1srNlFIkf1ydOhP4Uy0muojFOvF+y2FOYYr7DsTcghmwHJaf1vvBg9Ufwteb'
    b'8VWuNOgp0Fovfenrw5V9PTJ2O+QgwNnVX2P2ansE3ovZy0Swxg5gOJY+DLmP6zNIKIl5jjAz8D4IY8fCYgnlCu7/1oDct8Az'
    b'XXk3AzQs1MH2a7AdpP2LKsB7AgnSh3sKPMMS/1fVg9OOhPFb2WqDLLGzk7uygLg81aAFp4fhLDVNT1dqEMoHc6f+i8TEZsxb'
    b'ZcZxLmHtgzhiBXKoSSGgTEBC9FS2PoblfqiRmvQN3G7kWygZoqjqoatuvoxzEyeE/HbUPlrW3l2O2T6WHta6fbcOtUo+fAvs'
    b'3WT4WWkCn5xKlUyEXPAET/AZYS2uMtDIKy/zrkSgZf0AyYCX69EfKVo3MhZc9kJTaKLcYZJatej8PSSlTDeBKUhcUESzachR'
    b'ZUsRvFvPipFjipKFtkJDpO8ciHiAUVuolBPN+nrlZcQbUqEvZ59aO8TIxKIJIX5IArC3YA6g1GmKG3OUllfROjFL5z/MiY2K'
    b'sjzIzCtq9/chWLuOkMAqFGZvgRq9fIwWgoDDEbZxxCc6qksautHWnKCvs3UFsNvSrj79ZWDy1ExQL1bCE19qKrGVPEG1/0my'
    b'Q7aU0yhN/iFxJhjJGQG7nm18FSlu3EgWiAqRhN0flp/BXqki2CspG82zS7FvOsCOaZMIUTIuNoDS4SRYayB2q/roF+TX9C4i'
    b'GPyP6dEwXYrS02Imd0NVb6QyqlCssNiTu3F9BNpKt6JyGTeSDIAQYe21GKUD1wE4IWst6p5lEDxxZOBrznxaLuD+F/VmLZbD'
    b'6m0NwOWVI5FuBXZpLeofIUvT0CtFn3ObXnB7dF3239pXyfr4h7aQAbAhKutUxaXYCwLdLRQAbqGqFBNj+3+Box44dpULQGHq'
    b'AeiLXbTsYnj5iiz44MGVFrOATzIus5CfGRnaJgzzFNraJKtia8vSKzz2BRxLAj4V4wIgdQh4UNOngYkcwdciIwEVY+EKIKkP'
    b'I5Cwy9lGOWlSLzV0WdDAYG6Iq+TR8G+C/4HwPwL+R8dV6n79+/Xv179f/379+/Xv179f/379+/Xv179f/379+/Xv179f//5/'
    b'/heY1uS5Roca92+/P68yAZ7qN9V+P18/D2cBKt0HxDSu99P4FSvHVQRcpxTTtgOvdJ8/zQCg4UWuYxA8emjO7aMH5ESO1ovX'
    b'jjZKN/j6yer1e6N0Rp3wWkV2pCJvX/Klnp31e1krO64+cy0QzDUq8saqzQDtMXfOPnE4+CNGVllta/PzMQlujxRu8TTjLjmu'
    b'Y0eV4rSvXsbUfUrx9q2uEGtaotSoONvk8tWKrGtwhUzO0mcN8ntduW2QY+kDyGA55rl0+CsY6928yrTTa0KsGQbpjazf+I9Q'
    b'oV6t0U0Z5/htTaJhwpixv61ONDryLuMss2Tka3GC03fthWrdHFoCu7YD8uEL5SlmNiaCp0RzpymRpUSzMf1wYcMfotiY67jN'
    b'yCbdzMbcwG3m6jG369mYwbSQrXupRLmyBoditTVADdoi66l+r5zbKrCOlaG0vLPF0q484pcvGnJiFZOZ2etx+fojXtfFiBxh'
    b'UXtkoiIO8HJnPRTptLb5iV2kCWXWGlyP4YCS9WOVk5U8nG3GSQc+6/sDgZUacstI92HxUVbJPlecVZMUF81bHGLOfUqZNkLO'
    b'+avf/cEAPG0u1XHnPmbzgDAMbrcZ9eJNipxw6EWdMqthsgPHtLnNg7/H/Ed9xsm4OBJqWbFX+Y/22gt4oAVErOZjeOJOIv7I'
    b'THbEfUAanGXQtv6ZdKburX9JM7FiaM9cSp7VMXbKPeIthKFs5RtoGHRvFY45gmzwpJmWw8wMP3kjEVH6KG+VAVc15VTkrTLq'
    b'YnU6oeTHm2JHYmaqE+EJrBhBiwXHGgOiVo/joxPijOyIUvIZpKY+fQAXhuAawq8QzpOMSsl/IMDiV+dAEMKUkus34hLgERCo'
    b'ju8C3k/AkQi8rwuYQcDRCBzcBVxFwEQEmrqAJQRMRuCF2iDwXQKmIvBUF/BTAk5A4MddwO8ImIHA0i5gn+cQmIbA12pxuWdB'
    b'6ws6XU1y3LBlq4ZPZklT4DVhWU6CTohKjhuopCRQtClxAwuT4+7GWEtqcQlfWXSK7DdKX3J5nxFHiKXAdrgXdRrzlJJbIKH9'
    b'ULM6dVRX4hZMPDnOoMYDCBKKHrti7lIme4yUg5jHFyTgb/+kuSvmzYeXaxJ0rCOQfrSlHXJwI8fYZ2ogC4Y4ZVwwc/0h6Bpu'
    b'iFO9GJK/Y1iETjdOvhwmNaTIldGsY/QIaVczrj2Qq0b0kIK7z6AUPABPaoQ0M1DObK04blxihbyqrhocQW9VSqY+Fxi7b1EX'
    b'azCQOnlKCOBspC2lWqQnMNL4bgRjX/he1gNhFSIMDVItQKqyuS+NravXBsGbCBwdAH9f3UVuIJKLRXL0ChJ5W5HjGQj0nAkF'
    b'3VjyKlI/CPjyt3pcIdSptl2iaQ5cyHQc5DXpflwQQQkiRbUOg7WU6LvqEs6IUib2UiZqA5nI0TKhrXuT07Dcz1+iab0ypKar'
    b'lg34o+2oE/tZPPMvJD2T+piwxcNqqOwqZGY+7r3yC/mf6nD1BmIYEymtD57DHa2ISnlTI7TUIMo9EKUo6RnCagQsj9oniAVl'
    b'VBs/CCJGEuKzhNgOiF61J15pF96pzu7KiNoEab0MQUzOCCF2jpTL0mgly3DgmEKFUT/UdozdzAmJO1tVK26zkksjiTVMRiy5'
    b'ytRzZedLoFbmMdtGbtvInJv5I2aafCMlv10AFZ/7Ere/WfoQpGQtF1JqLR5rbXZWUXS4q9MrTVSW662fZE8pmhmuL5z1oly5'
    b'3HVJyOlX5HyxOjlsp1euiPUNKEL4HIQLAfgh+Uwsa/Xd4sp9MU+KIcg7zwGgn7JiP2tzXbohJxRiFk4J25no21Sd3G8n1ICl'
    b'neduLgKQ5cTIzeGgLaESKtmXEZcBXKgBEq3l2cehFIr9pe6p00An43pAJ/WhZl/pGqmTQi0e6ncsB7SNxVGBjcWJGHgGVHkY'
    b'4eJWENx+DL3QZJ4xkxUuh2RYoWjUJi7fApS8UajJBfefUJmMN+RdRH2ubdti1XJlusVvvagtvZ4vP71LJy53Pe3XSVmusnfR'
    b'rpHm8oI5pJREo7DLsQf6yN/zgnndkFKAPMgLFnRD9gLkTmicmJN63C852E9SAsHRvACzpqTpWQm+zGerx81JyavEVWjNEqBl'
    b'9Noj+4mDtkDKLdHM1lRjU8ctnvvE/BpbCyg223dTnlyeCR/nEnRKUgK3NylOtdDWIuwaF2qtFzZ7kqCbwhVKHWpEJW2z485G'
    b'9e4OaM2XIqWPiW4w3neFtnMQz3BFvEMVXfE6cYvLpTDpY7kquodk2hvV0d+g1kv+JqD10pittmgNMqzG1rpsaYJO9iRAr6B7'
    b'EWfJzhWtQTbxySOEKFsjgM043wYIUbaPa2wN2dkJgPQFt9Vm6dX/hRR5MfLZ4pmmrL91Ey042uwRI5XoTcq6Abp7cY3/yDSL'
    b'H/BVEbEdo7P0iv1j/J4H3xnTeXJZouUwt9fK+8owS7jPPUW9C8viD5W+4kkZFOoqW0WBmyvUa5COjDJU3hjKbKW4rxuMFaXg'
    b'pRLaa6MULNmEL6+DYcKTZaiWKpzj3Y0qCEmNKsNaFTZVqLXtfn/gS6Y1U7uTn57DHTPLG43KhBDoHHYqphAlOWQAd25zPTng'
    b'NmbfLmyG7mIft1UJuw4w+5tATp1YjqsC4XUfq8ByrWvH+drtwJAM3Pxn3yfsSuw/OjKnn2JwKfl9kClIwl7LnZDFKrU/xM/S'
    b'dUW3Y3RnFbfvxK+SH/z+6X6bJ0XO9RgF9xCUUujL7bWoh5cH+KX6/6NtWSGwxzhKxjLxpClYyK8xLGmmst62iaQ/WrOalPX3'
    b'wLfYR4PLxAX6nLUJK22CVsMeiJzRe8kvbowwcddq6HBxm6VdFXanGYXdiX2U0SG4hSa31fqUcUVanh8tsWdTWXn5V32UdZEm'
    b'aNHAfqnV2pp9r9wZJiYIu6xcarFekG6RL4dIJmHXk/pRZflAVuon56qQFy6pzFQyNlEuT/RVQ8GqTMGNDWhdLjqF1uUyeKZb'
    b'2tG8ZbYG5jyorNXEwKOsfahE47TtIDQCdk7FY0RwFZWtdlF1tL7ecgIkAyqA5z+P1gOz1aOYeFED2Wq5vcFaCewDBbXZEwEV'
    b'U1/orBN2HVY3n/f7Xbl1OiH/LxqmtTL7Np78ciOw9ibXqod00nWuVSG3KakheNyJ3Usttc5nVtau2IQNri6wLxoS4E4Prpvv'
    b'vx/lpw73s0I6DeoESCEDMk0Y+6wvbXdFoOB7NEoYo+F9bPQQWqeGAbJ8WS8NxG9bvbI1H3u4sm6Epja/PwnUguCOgmTARDII'
    b'7jOXr1zHjWohmnYhNKm/eQ8jN7Lq4L64c0Mq5M77csIt/uY6HZaBDiuADj54XoGzJXBYgV8y9t6V06rtymlSrzmHppgZtyiI'
    b'u93t1C+A3hKSWznZVLhJJ5bvoO7X0oYN3EgmShOYKIPbuk0W/I5qC5pD2reevrEXh29tdcZ35+jslLNaV60ZNUymPf4y7fqX'
    b'zbRLrinM8/BmvdbFaTtxwUmK45FDyvMu7lyfHwrexhpctFdp8eRdbPwAABF8TaoGqCR3q5wnok9ssNZ2dYc8w2w9IoXxxGjf'
    b'ddbjQnGlsOsEN9QHsL7SThDCvZEfqetxudTxGbN8OzT7dNOXqKlfgKdjEpqla6r02uENLuJXK3oo67CGj+2DiMjMLLJ//gdh'
    b'H+wLWJNVqP/kg7T/Tf1nEOojaJ0G/WMw/lAKG1sM8d1BzEnFiNmgYS5DTLkJPrr6PVQCPDFGvaTtI7iDO2L5+Djrh9k387vl'
    b'CoO1WmqDj0geAh9sbIfvnNxsYOPjunbXOHBrFZRurAHsbyzdB1i6wg5aJKxpaq5nR/xp8bg8PdDSXFRjzhbVfTmwXkTIV7Dj'
    b'LTtIqypvksuobYnXyGV0+IAYIZc10WrlSDKG1T/SqjSLnzlVvvkSxtLsZHWZVo5obT9EPx6V5p+cAGKOkcHpMUheUki3ou0H'
    b'ImUi0WnN0oWlLflM75ea/F7cd4ngK1rVR7gXINfEJSwuw13iLaRQrB9BR2YEK8XdLo7nTqO1U+rHk6Lh51ZwrPr7BvIkszVE'
    b'bAH++b5uT5wQIkZq1vqAVr9/Im43t7Wm875T8QCr51CrzTCCdvS92uv8DjxtSt6r6ZsjkD7wY28vfjDoW96nhri57aBWJvUH'
    b'OghHYwYeM5IVixvV1GHkSZkmSuHv4+EKvo+vPCnkE1pnhRKLS71ZET1tLcDOu+S9wQraG6ygvcEK6pmhTrUDElfW4tkYyv94'
    b'iYBqlVrEO/kot1+8nTu+D9TXfsCz1khCl3vSof7wHa2Tv9biB5YKiAoUz6pbsDg11lGiAWoIj82Kbk8BbvbXvKsOtRqisVGg'
    b'yuRKo7VSeq6nUc+04zToFJTY3doZAzswtUqO/ajQdYyG4MYVwfKzphDNYu151gafarJ4QKeE8hSjVcaxJMk4qhhX04sjGH1z'
    b'jqqTp5hqZCOk9ztyt74nfwm4h3txatW9uBBPRgOUyy1kx2gr8kPYWbSIdFR4Lp/HuGcDQTPAMMBNO1//C7c4BXvNe09gr2mF'
    b'p7Yyzol8oONb1NG7tDI2B1RNJXpMW6OtoBkWlWKTUzH0I1L9LbQuzmANalL14VLiPylXYE4kOk0GzHWF5nppR6soWxtHAvLA'
    b'0sDGk4jgfoJIbEConn03BVy1rdsR89xuLHgMEaXBISMS/jvujpFj9QEflrXKZYhCptD5loC3pwaZpEcWnWwJesVoRhyn7UzN'
    b'/yah7jE8cO1xVL83HadBomFgETB7nbUIdbCQf1soynUVLabH7UKgidM2Q5HKXr8ey48ZtR1ES9SrFDxNh5fUFtm8YPw3oifQ'
    b'4Fi8TAQzWs49CPZzo9QHMMN90UAIzRNng2pEAuGBUvZFuLNWbYMqYSkGHo67WelgjMfw6JIGAht7gOcj+AMCm3qAlyP4HwQ2'
    b'WzxyrlcnxXAZM9yFkoUonFCi5Zr4mpQOXInut4HK84KpYCW3CDJZp5RIm2kEbDYil42m7hYIuLCs8kjaBlGnjsFAOVXfIwVc'
    b'Na8OATj4gPIEkmEMh3qjA3MAR33I153K84je+S6SSetJBnmqniI4nlpg8SspFuSuBfnJCRfYPHnh0icgCjIQufoO4ueX4fkG'
    b'KehPfAQ2Emi+pFspt0R3G+XfhUKc/64mxPl05s9Geq6jZ2GgG2a6QKnfxdxMeZeyrZTsJRqFVDaMrD7wLm2GhiyAjXQNNWkk'
    b'pBTs34wtHnHwUC3aElcPxhOihCWEfaLL0k2mMwev5blgzDXdsgo35OF5ZV20IUHoCPqdwUMeULHuMZKuYEfb/t5znw0W89HO'
    b'brbOw3b82k5kX4umo6jNoe7xxVAhpiBGHmG06no2uHr1geag/kEPqj6gYTRdBK0r0Bk0r2q+4jS4ms9R23z0uaZtogOnb2Ff'
    b'mNsk5K8xYM+k6ncETJF+0DXTtqLmBQYsbWDwxdKu7lVJ/1hpBEYMY9Xy6YcUzbQDVUTWHdbOCVTDl81SgqU9aD+ietiB4eoJ'
    b'Fa3EKSS2gTW8tQBq/ioUI0VJI4TdZs69GEs+CM/yr6LLG80RtZzX0VcMvtbT68CI2ghvczFG/O4a+fK1wtqX4H0/HiTEWvH4'
    b'M1atuOZg7o6CoWLdvAPpCfk5odqK2gPgi2w/h12YID8eilKBuBPZPiqRhEfdUJpaP6/2B/O2eRTlcoR0XXvSs4mCOwTy7yqj'
    b'AThphi8MPYDfB01iyAH16toAnV49hTs4eowAHv72R4zYjyAttbHIEyeuEAanbF4XHtAM6R70U9d/23sU8Rn6jun6Xvptt4mO'
    b'37N75kFLczyAmluoxu5ArdSdQcu3QXvelyJfjsfAtGAu1OguSr6h8uUhIpT9Hml4z+jnTgfzAuFCcjCXWqqfQaDvSWXc53JH'
    b'eI4xbQ+eYeZLly/fLUVk4SkcuhBfKvJ5eKCkQe8ECKh/PN2bkex0sJC+/1HGfSR3hOUMwuoRb0C6ukTNynrxHB2FKeQXd9eZ'
    b'dkxFgONlPtymooy7xCrkjpCcBKXgWixtbhM7hH1zI88nuUi8sHND6wg61I1OHmKbCeyLhMoXw9rL9aAnoZ+1N6kbsK/LbZIv'
    b'h0pRXN4XqTUO7H9TfYPAAZRu16CJSjQa3rpRxZ5IHAI5RXoKQ+iMO7dfcOO4rTLOL3f0EQoq6b0DGCesfZNYg6hKcnXHKFkj'
    b'UEJjKDuT3sT8l22DZ/lpo1yGLVEnPqYk328CnRgY2KZhZmKuEEXtTX3gm263L1Bbd9B2Hdfq+wfcxotNfckNVibcPyAN+Rb3'
    b'TZfQ+qAnn+a7UdgNSaQR26ECjDp10FntGNKbcDSalIfPHIjyJTCp+bdXHl854DAqrBsPo8JCnzgW2i/LrVfvolFzzQ4Rc7iz'
    b'Sb2jye8fRTaI+ES3R7wHZxF/5BZn6X7CK/7+FHnFOKoPnxY/52hMBXxSVkYn05WhSdXchi1SU7uCe5Lmu4Jwud7SbLaHqHvA'
    b'xCztTGqkHhAyuQZ3otEZh5Z2K+lvse/72mGNF9rZ59wxEnSNvQHs03v3a+evJqQxZ53/MHfW4bkqN5Cfzi4eaYywNbjbpYjb'
    b'yEYVki9AbxoObtHlPmChXgAJzAn3jd8/SBc0UCEDU6HjwJHLTcnYrwz5B7lY12CuWqDUtBfBkHN3YIgYCEkGfY3vbsXggp+b'
    b'IK1b8ZwPSg6yr3U+zf/RUIW1mIYvbL++13DEHhxx+hHzp/4E711fBXgvlTS/rAtyVy+4N1IpogM9/hoi1qTefwptVquMzUhc'
    b'3jPRRN3/ocYjg6mKw+BTq2+2w9Bd69A2epxLGDSLewnpHz5FIZU+1XrVgQx6+EKcuoVqnAOd/0z2OatUNhpvcYdaB0gT5Wfi'
    b'dGLqImd9jOKiSdzN17ugRpTchsk0O9GiEweBuWA5IOfWRyvF22/4Qi9sLVfyjXQK4tk0PDXK3qBNOXftYA44uA4ODujxT3Al'
    b'wWl40oZ3k7rlL4Hd7mf+RpV+Pd9oor2oYr9R6TGSEZvfLjzEALfTtypyq1qPG9yn99pPn09UN36Ch9PSVnr1d38hyx43YFem'
    b'h7m+xO1VmvtXw+rVZyAt3h+tCPKaKgAUf55ad+CMCaO2NWgE0q0Z+UnAAeJSYHdQ45+7dgfprq3Wp9P2II285h7d/DdU07hF'
    b'KwZS+J37hPgAbpVjrStDeB9l6wj0heyqWvwGlfkWblflPZqP9kf0yySTpvjq1cmNvfbzGLvXZziWzF0hTl+2bMlVV288vHRl'
    b'5goxc97VEYKh9mVSduaPQsfOfXxRztwVPxGX4jgyl2YvFBeuXCg++fOhDy91LF24fHnmCvuyeb1TuuuumfOWPS4tyVwqZs/M'
    b'Xrb4sRWZcxdlrvhtNuDDz1OQ+F2PLVz6k+tTfir+48uWiiuWLc6+S1yy/OfWt/zX+IHE9dojRK/X9+bSsmXZIr1Nzly8bC6e'
    b'UKobszDIsDGPPy6tmPs4cGeKtGJFJiGmSosXa6HJc5fMfYLYkZo5d7G4gOitgOQD9KB2qF5SViz8yTI4li12ZIrS8smQjcwV'
    b'vWHoP16Jl7YiMztTzA7Cpsxd8USmmLbw8UWByF0wqClpcSYhzli8cGmmtDwW3xMsd98z4t777h9pnfvY4/My5yNs+ONStrhs'
    b'iWU4vGNPgX13WC9Bo8fD9IDnw+k4RoKw9Ifp8TA9HtY9nAGfGb0laeG8eYszh6eDoC58fO7isctWDe9m+S/AG7NkmbRU/Fm8'
    b'7orT/QK8KwheBa+7+n+eHuBdmbur43UJ0S/D60X0Knjdovjz9DS8/17eboH+eXqI96MCXwWvu1n8ErxfkL+uxvVf8kd4/51e'
    b'dxP9L/KHeL9I/oINXfdL8HpTvAreVdXFT+D9qD6g/SctmLv0icwpc5cuSp+7WMr8+fWBoDil5IVzFy97YvjQocN7xR4rieKy'
    b'pRrNyZnZy+fmLNUI/ihOIDQYYcxjCxdDp5E2d2nm4kCeJi9bnDkByt/zuyt38D12WXZ2Dy3W/TdhGZR2uOMxUgYJOl1/9Deu'
    b'hFt+DB+3+ElclqQz/RhuuRo8ae6ShJ+AXxV/AqgSjNDvKnDLVeAOZNBV4PZlKzPnXQX++xytz+x7BXzKvdarwsenW64KT3uK'
    b'tPWP+bBwRebV8o/wq+U/aXHm3Kvlf1xAeVxJHxsjFuzKeklZNu+qfAb4Vfk8JTslc+6KH9MhYbkK/YnLUHR/DB+z0EE6s9+P'
    b'4PaF2dlXk6sV8zJXJBDsx3DLT8Dv/hF8ypKr05+yBDl0Nfj4hYuvCk9ZtjTzanCtBoJw3c+1nx7lv9pf73ay8IkF4k/TvRIf'
    b'S7lwcWZX+f8bvmak/HL6j0iaHWj6hfhBo+CX0p+SpsEifyH+xMxV4v8lP9iu/i/42N5W/B/qS5OmX04f2lsvffHf+bkENNUv'
    b'5+eYxxbf/X/JD+Df80vwr2I/97InjQE8gAdFmP4iuuFBUe1V311284/xg6JHf+Hd8F52Zw/8KZmLM5cvWyH24i/AUWQ05dQb'
    b'rqUbEJB+3fCgCFxZrmBVX5mfYJXSX5+e+dSq7sp8Brrpu6/MTwB+z3+Vj5/zvxZlPvnYMvA+/7/6b13xf855/Jn485etpKR/'
    b'LhxJ83vSJk2WW/CAdENc+lS14F5c5ml045nmhjhlXpxh+rQMwf2i7odLfD2eBdUcAq9yixEiRMfBY0KcIV2NtNHi0GZ1QuQP'
    b'ebkmHEBaMRReauAlZ/AcbjP9do22VibNv2sVzhadeJhizG2+4+h9P8i5pmeF/CPM72/eBY85U9WnxmMwrTKptr2mm+vKfS04'
    b'6tU8+pY/fP/SHPXWLX6/UvjuGVFvtRukh7lTxydvdx8WH+KbYrWhl3uVQm/Bs6HWSOlOPhlPhopTCg2P5CPgxvnyXpyXWySZ'
    b'iej0vIrrdHSi3oi5Lzdf/90dPygr4duVjP+B4Zlv9uHwzFl4yi0JOFE6q4odUSs243gj3jCQvxUIWmW8Z0OMwXVN9TRorU7f'
    b'goMfDYxCABrWqv+7Dme8hPxMHOpLXY4rQKbjq96fFstsdRj0CI0C1s+vsZ3CEc6wtJs34fwqzrYexBVc9jphV36fBDxNVrGd'
    b'SuO2Wr/XNVInmrTxy7M4fnkQ1z5Jhyx+SzvL9cqXw8RYiGo5TIOIGB0PvJU7DKwc7186dORbX7jFsx+P6GGdtzlWi4/sDafR'
    b'xzAxVEm7ZzK3N+Chqc569d/FwIrcJlyxOk2Kw8NbnAetzhbpBjyFC/MD2evOUmhErnccjmG6n6S1fGarjNeWSMss7Yuq4+V9'
    b'oXh9iU50UGrudkgs/aEeia3pTmy6dBcmlnvQmtsi3QaJDfpRYv2UiTcSC5ABmGyo9IIvjCapua3XdTvqwDIcF4st08bFhgEG'
    b'nh2HN1Qwb9dplYK7AkeJJ/nZR3mdl5/FJbpvYz3SQah40sxrVKveMBp8hDIWI8ueidNpM6eK7XMhfq33BVp4iorEcgBqkSZC'
    b'6wN3CDH7wQsXeG7tGLwbKBpvJamUOyNyvlRsDZbDie4DYt+Hi6b0O1pofkfva6Wi5ePBpraDsiekOjmsIVZJC2Vn4e1kKjy+'
    b'AFZ4mbNFcTYsuA7HWHF084qLhkCYY/aiMMftRWE2Mmcr30j3Tm3Hw52VsqQNOt1UIIKj4i1uj3SrImtHQuNFTQ8pxdM30FHQ'
    b'n8OXZSpN3g5Vip/oBg6Uc1tDlOLBAMnpoxT71+t0C0J1IdpUb686eH4P1sFLe4JLGo3yxXnM3iLYzlrfwVMcIWviPFapuNKG'
    b'PhaCBz63cntLPs7kHmBFiOAbJ+wuL282A2JepXflYyFtwtDyHsfg1aZpJw1NWytqR3wb4rJwD84RIAUKKFXqwyih3pcQVLNa'
    b'h7xXO1HyiHjHnWvwJps92Dk/GApvOeMXeTL2GGhy+MJZutdnSLnvPr4XDyC8cw0dP1ju9ouDHnwNsWNK51FND+kQ/lm+53UA'
    b'XTirmEb6wrQbgY5rS82bfZf9/kDyDl6Ka4IsJ6yXskexjiH1h1R9/aJaU+h6vI3KGiXdxFcYLR7rHwzSLXyM0bqGDvehBZO+'
    b'ftlhSobe9wGr8ZVbPL2OYmafO9RbSrHmh5ZizcfKe1NpNdRDoHWEfNoB9yFfPyGwKg2Jlj6OlOPlRhDhskiafGjBTtFaEbwp'
    b'a1zF3m9Dtcl961Fh3NH9VChnPbCmDZd/gFTTnH+h8yROFONyXYCcAsiFNnYUsZQUADRxW11Y8Ios59cgv5PxnKs6vh6zmKUP'
    b'o/NEvVcu4uSbhmna/hGsNE7rK6DNmFjNkE/z/NgBrUwYUsFkWndRlkATDO7DzwjKGsz0HjVUq8OprBzrQT18+YrVv2r7LpTQ'
    b'zl24petzy2Fa4TYQV6LXqj88RzfCQFM/qdOmTj6D3x6qA2+Ag4504z66Ucsj3OV9qo+mMeTS7bQeTMIDNI2KE8+izqtMuOtD'
    b'xHftpMMo8TzGjD7w+yEdCY8nauJ59a5SCs3AWzWi7C0YpmIkD4GjcJVelj4rdLKycTstKAM+HoH+p8YVvGnJd7eyf8UGClIK'
    b't2uxnPVKcUJMMV6YgWfZ1uNR3FoWBfe0HlOG8l46dlrIfy64uZImDWN40RSN8SKr5mvmabOGd+Ai+uCSEIoGMhIQG5AJ7UY0'
    b'qGWLP8Vy2FpG2zHP8vwyJIUrmG6qDSyJx3VN80hQadELOyts6VqB0V7TnbvAIjbL4XRaS6rO3EgzEyt7nLKcxacaQVoe5zmm'
    b'C9Wrv4duKAN7pAoRjA3Jzlq1K7XkxmcXeeL1lUUpJo8ajsuQ5Vq8Xau1/DuzsKtqYTvKDZOx48KJktOQTo1cBV9+ulOQ7fBc'
    b'32PxKC3/TAa9r8n3XlyNpGP27cy2U8ivRMEca2ZH8KaiUlxlp3WPweXPpXmViI+duJxbCr0pz47BuyXs24fUypf1K693e565'
    b'NqyXMDNbldbl4Vrv8kZjRKs1KVbIx2bNkmJpR4C7nYfi2rFS3Ef1dDSu9Ewya4vpn44j5r+C25MccTwpGlf8b8SvJKO2beFy'
    b'KCLkEsiAmyY94hMWD9R0oG5p+qgKKztV7ngs5yE5typi5Q0A2qP1eAFpuHCWNAHohpZAALPtS9QiXzjLbfsC9+lBR8jtHujX'
    b'dmpnu+G54PLTJp34DG4XGMP9frIcSOOGKlMfAimMmcydtYrtoGrjOGMOFpMXrITZvj6WAxaP5bClHdRbV3aFzeV5nWheMKkF'
    b'Cob5zj8kXqekncZ+uJ/sGRDIMMos5GW8SctLilwZL/sNgvuxnovLy5tvlL8KD1S6KaIIr2UR8umkwUdicTuoaOZO45AP5c5b'
    b'hYKNZBFoK1LpRrcjp93nxOxFF8EsGoXSpRdNFz4f/Ll2u4tvenAS1hlciB6YfJ0EvSJOv4I1vkeni9Xh3R7OVjxRFxe9VgYn'
    b'YOMufE4GxGAiJ+cadYLNZgSZ8EWOkS+GCu4VV6wOSFfb3sb1gZfeDmykMeJKplpaMv1P3DaavKFr3x4uP1EXVEFaZTHaig9a'
    b'40yrR7p2o/jbk56NFftbDgQONcfNJZ8SuX1I7j/rg1vYBlXhmaKJ99L0Pi2+xFUMWiKfBrDyd+AlhnQ+n5IWHwh8Zz3tjqQr'
    b'AP3iKDBz79Fu/cPzcaGxhmlnEEatpZMHvTyA6hGhYW8mVFz4clLBnQO2ljS8fHRNxnSNI8E7I6uZF6ehe6iz7msiY12d86S+'
    b'8E2Lh2wnLe9EQjvms1raz1Un3/xFBTy+3D6f2Y4Lu2zH28+BNsFWkHxzw3yOsDolyQByjxdG5qG2YGcLp9x8UusNe69ARi2n'
    b'pm3H3nwmPltGo05yl+L6X2UfPNVZXFsqcQeupChtoL2L1UI+zq5zN2LkrTJ3YiWsDUNQioErGFspfgzXxi8EFlgLMJbg/kYX'
    b'jELHx1asNGpf3Kz9gjWmePA70czfwxdrhxijvUEO4FlkeqBw3YNV8Ob7wnJY0V6L8m9sGgHNyhA1FlqaBFK0Hyfk5H0lj6Cp'
    b'JYbtHwD5grBhko8TGXZOedELUZSdYUhAMTxQVNTUF3GqQzzNBmHXgSJT38KJ4UVFX+NiqK8E+jRaK6SjGgG+BUvIiT9K8qoI'
    b'7XjNNMWN5MC+7dX1X/oHdv3+f2DXj6u9wVBu0Y7vDy2is8jDLYeb/0dbH43H9DfS8qlEg6iCODXRemHi5KB1wBAZQ6VPLJ6i'
    b'zSOrsNTRfRLlDiOU2rPHSqWW7+kHEimG0Vm9EDYMb+VU9mN5izaHdgJLPGegiIeLoq8vnDLOGIDJpwQNEMEqEq3lUp0y1qD3'
    b'VCf3CZmlpBngNzSWeadP69rIoA7GUlXj6hS8qsrLPmTH1FySFNHMjml7mvGiiIUAm2HxzO5eW6+eegul7bu3NK+B1vcrO+aM'
    b'QEM1sOb5XJJq4bQ0295qvQTaVK6OVh0ebZveiWA7Ct43sonovUL08JoEhXPkl5OuSSQ3eB+t9JTfHxYSWIZa/NAm6hux1dep'
    b'HxTRck/QF//eD/JUEBNCxmrsi6QZcecexXlkY3BDX2Oh7RxGXAcRcVteIznq6kcQmxdEQ2xwuE9aEqptX+qmyx0ROf2VNPj4'
    b'QgfGK176Y/Er0klfX23l0I6VxZQnXGxaPBSSUO8DqlPZWY1mzv6epuSiA5EoUtveRJF68006IMDiIZ1qVtYJjfdAJUfrwbML'
    b'hy6vKdF3TsltshzWd3C7scgUVWgyj80/IJ3DW0hZvfoJI43e06FLQcKVjjeRlYngUgL/FD4Ql+yG0+YRGm8YR0uWDyo7/oE5'
    b'LzUjt3YlRoBloqTowVyw2mqlPsqO56lcdegvFzeC76bOZsgtdlbZcRL3yVQgB59/3++fxu1VVjvF+aBHnGGY7NCuOOGbg3Hm'
    b'QZxFNSZuPzjdtVr/MG6+29HWI+KDGPFsoRZRi2J5H/fvywkvkvXYNNvSroxLgEo6ht3xGWWcpdBWX207obNekPpW2+pnFNqO'
    b'VduOzwpQdDaNU/+E9HQKSAkRbHwP8o3jIrtrbPUOca5oacdNnikrltXYGqXlCTrccW+vU5z15KQctG6PCyGJG0fmWC2QVScW'
    b'otjV4Xr1nPdwN1qodADLlXvQ0q7vACtGkbFCwXhT5MF4brVtJ4RBV3RL7T1U2lFr46gq9gmbbbWLPo8sSk74XaENtEipvgIT'
    b'+NdaSoDVQCdRCxVD90ua3sOd5eKtrtxanTgQQiqDnVrdlZ0anrNf55d2srPqmh/QAsJTmWsU+ZHNdGJsnbr4h0AJqtR39wV2'
    b'X9ZBGtv24Q5V3DVCqfQXdjkrtZCPCmgvXV/BbelhJKgf/Q3krvzE3zTX1UJDKagalLw5d5MlKOe26sSxsj9MfBBvzM1IcJ8Q'
    b'77B4FrXeggeAHNB/XhTdH8Te+EB0XylijO+sa3RfnXgdqL8+0gmIkMITRwI5X6lc6+/SYofINMnApKvn/K3bNGnJilZKXgUW'
    b'q8/m+f2P4sZn3GadZBFHgZbFNR1KSSxWzJdtf68JxQA0HextWXp1Yp62bvIaujBbnxNZk2Qg9z/J2PuOZryhUD22DVvbN/Cc'
    b'RC6XutkVWADWLNNlATbcVh0VuJRCNPLfx1tTTaIpTd+GdRZliLtiXZnKkWJ18TY6lpt2tWzR0a3lBropCnsMdahb68//Sb0x'
    b'BdA55dRhsC8tJ5Q043Z/2xtFka6Ls0Sbxf/Auvux9xCNKbLfLJ31PVk0Vm85MDLfokHB5kPo46xDrggpbzToawvzb0aCSXmX'
    b'kKS0yxcmX7JKY7VTz/U5VtcDs6QR8ns6OgP9Wk4vyrtdeWh7XRkb4npKH6tlW4xQxuq1Vy27eVVYsu4O9oW/ojZ85a+09rSS'
    b'jzVg6dxYTdRxsk+gazqVH1grv5zVa0tkC9YEjqqejRYsK8WOdZVN2XjJhD4QYGz3v08OwdG2N6pl7CN18sU+YLXmGoWUXBMu'
    b'BLV4rJ1CsedCPcvnGA040V867uunlCJ6oCxdh8yoZ/6C1d0OT3AdE+Q9sbgjTLxDGC67QC+tuIVPH+Y+IV0v7Nr0Onn8Q8Fj'
    b'n8lGhJKfXj45zPzP2Xqt1rvOp3GAIzBAeZ5u/bgBr/E05w0LxYMDfArulQxr/Mdf8ayab0C1L6bUV/0FVTsiOvGi1CXaRalc'
    b'ikbvHUcBlrTieMD5LGj/iNSCSAAyJyJmxkBEP98mTDup3S+RUYnQYfBxTPvISBwNkBdX08HTlULBa9rYxWsvEaBRKNikAWLh'
    b'f7k5cDXrfyDeaQQAdNpZ7SNjTkKbMLtRGP7aq3hD62wI3rGRiJxfCa1lGt7GOm0BZHtaahxgf6bdDZqROgKvcBWG89cxVjzE'
    b'Kt5GsQ6tvAlwv4b/jwDta+3G0qjfwP9sgy8UxxcC98kHBrnUxD9jU0r9c0AvRMt739QWNTbhPU1r6NrpNcHBEC7sP42iHrZ/'
    b'Z2AMZx+N5uH2RyEf77ewXmT2RkH+M43mtvDiV/WoQ+WX6BTyruspZRzWoyWveKZ4k/rAZdwOcwBvKYfYd5U/FSLOxysN38Sz'
    b'Bcre1G79m12LqgIrT9aGfEBv0B0c2kfB9q4rY4d+ivB9BMfxzdk4NlSAV8uK4cLUgkRtbFP2/GhDpnrX6yg9D7yO0jOM2Wt5'
    b'Ee31AYPggJB/Hk/12Et3dLDPhfxv4JPG2XCSYc1ybRRnMLSbITV5fhzKXBmNN3Me9HvB4F+P0ZrfCUG21PGSVcSWArE3WwpW'
    b'd7GFes7bfiDLBa9MxPEw9SlB6sfXY46ydM1zqU/EXhvFuZavxy1K0Ho6PtZk2laH98G0AFshS3e+v0AbJavM81+v8WsJXnBC'
    b'SHhj4zTiJb6ZZbzeMedaIR4vxT0K3Csu1a7Q/XBPfCRuphTiD+HASeBK3g+FeG/gSkru0YaRQdhnv7ZPi9TIS5ZrSR8MXCXD'
    b'q7T7fD8E9TCO24w9ruFtBPBrgbHoc1oDmf1arUaoSojHYPyXD2o39MreF7sov1in3Rz82k76nX1SGP51Djbm1+o1ucA2UUUM'
    b'q9N4iA24QRMFe23Yq+c/RVJ4K2Zxk0b+xUbtt1jVkmnoujETtUgjjbgCuQaN3OSwORc+RXNi/UZtcO86ur3HbK+dHJbw9xBU'
    b'aSZUaQWLcVC6JvsBYffR8n/j5cjFgRLXoC7s4sXxgOopD1wais3+I5RlnzFYSTwXUsNdZXk1y+s+xTRvp1qLwoSn8RZAmYwM'
    b'b9VKCcnjdTo2iLROy2IMMvM8hOJtyXJHcMzffzQgZXoS315uXvSfsBeK+RP1Qh/RsQqNyoahJdDVfHSua3ZvG901K5fFap5I'
    b'o7LVWqJ5ItV4hMGoZ7QjBM6pmTvoDYDK1lRA4TswinpjEMHSro7dgaMkREnqj0TpcmGNViBmBiZ/OjdI1IxEiRAlPRfp5u9I'
    b'oO1gOFirluXiWHS9TthSbjnsbgfPy9I++ENAVj97RwsR+3dlH48h6kppMaa0OpiSsrsI70d/FSNp2QIjfXfOFkqY8Fch/oTc'
    b'gHW/++0tmnXfqBZ0x8nASK/0iLQWI12f223ZN6pTe6Ibi+RbcDYntAjsrd3HIWa+B2lU96CxFWkcWa3RoDEzjVD/d3CCtVEp'
    b'xh2ZqhgoLljNGWJfcMRkT3i5Gsqqi+T4EHQLv7XEDo9Vtr5dQs6ez4L0ZQ/4Ed+C5V9o8yE3l6zWfNhG+bJe2FqBd/etf5uO'
    b'nVgZRTeq1aFH8a1aDMAMZGt8l1S8XqLxF8+taFDjVmvC4KxT7W/jhpr4YBW+VYIHD7UKm2iYl2TowtPB6h78Nm4Lx2M98Orl'
    b'f+FKaDrfQ1dCjq2YkKBjYJXb9hXhls5GxfkvGko9h1TeJip1OFBxUEtPGVEOfAA8KyRzEE9IKd+OLKu3Vgsy7nHCLbpC/h4a'
    b'hSQZk7FasHYxQfU3btzVDH7nZ/lYZeSLg8+3+/oSnD72i/O5tA86ikfl3CqdsrtlC07msgr5lPCINJ7v2Ey7yYTdHubE4z4m'
    b'GqATUiaaQJWAuynGCbv1Vq90jevJh3HDgNNbfsqoiAMG+KL8Nm9eOS5c99VpRImP4O0cVD95qqcg9YfCZPhtdXJunfFHJ31o'
    b'F4rjkKUxeMl3RLULZU3vM1QnGvV8o4maZz7dnITXQH57ie7o06bvcSTk++8CE3NoXZx6Ca2LMy/RhukY8nRQ7pgTryBhUiO/'
    b'HzfThe/BpHwWnrcThyg/Qg2CF7Up6a1y53XCWk9g3+YgSzt7G1H2GLRxXTySKzCz4f4OJS5KsuM2zbxS3CXG9uFuzEZz+VfR'
    b'uDfT071Nsyq4TdNyIMLLOKV6jIX3pojXVsnfXUPbNi2HoQ9vvXCBHWXVyMcWVdijbdB8GLvsfTswwYl0a2exp2trZpDS4j0o'
    b'CamkTLQBRW2PWfs/uk6qCOmCKs9cUmtR5flDcoYE9vrZG1FAG3g+7aNOvLBzj7bTr4FtJojPQDu6IFs7dqKsBvf2bQvs7UNr'
    b'NNV3Ezryt2jQ7r19b8JXtsgI6lssf2eUL4fnzNuml+ZomIqhepRMSL8XducnPY/5KUYxRZsErC/isXYeEjES3gbw4o5Irfto'
    b'VV9+C3OEA9LqvFKQPfIsmx+6HNycF2TS0nevHE3/8wsoPG+9QMITy/Dy2RZsyNg+lZJd2NjO5WhOnthHG9qutxywnKBzalSl'
    b'ILOYpu3ION1SIV+6BjRNfoU4BGchpd/SCQDM2Ugus6ptI2/hzgb1lRzaFJfkq9amK6P60LZczZ26X9LcKSG/M4xqDJz90TiO'
    b'lFsXyiokp5L4Iu7ztO+5HSv7tfLspBp54/Wa9QyqrzML+y25qR/ohCHQHLWBTvEWRr+K3OWVsRr0TQMOGacI1LVKCRQLB5rF'
    b'2xn9KjIO6u7B0V886qrtDdwf3IIROKas7J2Ah3P4I4W1b2lranpfoSOsSQgjY2h94BodYc0gABzLRQOsAD2c+dx2Do2KxmO2'
    b'RtdBExZ1PjTlY0tav8xtPLbknHTtIhnTMxXZG/X1hevCbzQFWmeLsp5G1d4+o50aIuRXGXA/Mw3zXMTbeFRzS2D76xsG7bwV'
    b'Z6OqAJObXzCgqq0LFdwbMQ4VFapF7swUI5CP7pO6rouCSj5AYfhGwn6IahKE7S9v4FcqjqqWIft0rNjYX6cr7UOD5aXk88om'
    b'gNTI5v7a2jgwSJcHKR4pocMMnpNo25dScooOi2qAMDVXwvpu0LFqsR/JcINqfQP9bovH3Y5HW7SwVvWON9AGwYSV9IHgP6cc'
    b'ZcWY2t6btTNBUioYpYtnK4KmVpls6K8drLilHUp/Cn2NziekGC0U4Yk+v38P+tLNT+LE/AG5c76QT9c7dc6TbsEMiSbXDhQY'
    b'fTOeQ+LagXKhb8bZNGXs82D6yB36HBsetlY/ah8VPXsQp9lrdjFFXQomF+lhrZ+4Hz59nxHVCE0M9b451SRqet9UZayCxGJG'
    b'yd9DCcUUi5/RGyvDUvjuV8ZyDIcnfsudkngDL0aERMWk6Z11xI0V4b6+OFScGih+V2E3/geYsBW747GFtKOYroUiJGVCRaFG'
    b'LEBEkJeSL9SgvpGL5xCo/YKFmIzf2LfKnSFiJPQeO1ohzDeYVZSrRsuB8jMGGZxVDI4UUg6xYgyVOwwrQ7pr5Xw/rVYkNcCe'
    b'QAavw33w7cT9JYJ7Uw9ZxINB1WnZAbl5gg7NHEh1q6pjs7EnwC8Aegdgf/BOYCPpG+iN7ojWhAAt479pqm0TVTbBtAat7t9G'
    b'GwQB59W36Oa/9/8RBAyB3p06x2acFlDGbsJaGCd3LsVN8li6PX2pN0u8cFYrrW8ApyLuCeuGU5G7amI17sPvh5kbu1luvCQO'
    b'kDv/II2Ra9EcxXKIg5v/jf1z52Lxei0NThTKGw1gnUR45doQjRg1960XgNr7hL9CiiSjofkNNELW4M2WuOlezOvcgCshjYyU'
    b'ik/K68TlE9JgXozfwq4d3/TFZqM8ord+IoYqY/WFMkJ8E/I6sRqkqIA2cu0MvZ3E9p68TlxnJt0ZCOC50J0qyeG/Y2aWZmBp'
    b'Rl+UsiaLkg/JGcBkXS9JPADl95nJrG6ZDDB1EJ5LSDPDPpCTntaT2lZM87/wdNxZpENDp5J55YuDVg4WzGsGopC60B7km8gX'
    b'STIzR7QQFdp8SBss2oQWlzZiYd4bS+/TCr7X3NoiE33P7IT3d+Lo3fxCvPb7Roz2+78GDeesdu/qNPDoMxB/k5ngGWeRTrSG'
    b'A95l1NO4JiYbvMlp4PZnHEfMYVooOPNRM0yau5uBnn1RghbwMQQ4zNrtqBkfY9oDtQAclhmPw1QfQEAVfITSBeqVV95DrXo3'
    b'IYvqN9HQ7UyahH0d5yq3vIqTsH+CarC68VWabjnh4Aq+Ku5tiPEl34KY5d8aktQXs/BqXoILUfkP4jTlNPnSPdLHCk3pLkjA'
    b'YzNK5ozBURair6yPhQ/1nmdwxL7Xvag0XcfKaaR6OGauctQmGjxEa6NDKb6MXUvRMq0xvk5HMY0M2lTYwouj8MLMhcsCJyCJ'
    b'ucCVtVrfqg14Lu55Rd2jXVfU5RqDV9QJu7zSfYFb6l4dE7ylzoP5lXO1W+pEE15GV1iC42q+SGEXvRQGrqdTC0swX2pRo99/'
    b'Nbmcqj76HDrtjz9Hy7JoTzjofK+6+FuU+dBnHsPhMy3La6NfgixPAsCGmJe0JVL1mO+HWKWCt583gJL527faqH09O9a1eLSJ'
    b'nE6cTYAoyS83KBvmwHtWdLrqWd2D5Vp2vBsxO3UbtYO/lZdxOpkdy2tJQ3GgStYqcCtWoPrVguABGdiRFSTU3qZX3o+dlIVr'
    b'HUgCeOiD2NakPvLThjBf3wdxdYpkhI9nVsb4MsBmmgLvOmki3lotpcpPm/TS2HT1/Vy8IfJNmsk+CrKEb47gPeDafP0WmkXH'
    b'28CnxEVzBTOWzilJvzdjnFxpxrNF8noPIeKOd3UDitF5eKp/w7uuJTNtSg9rbb5Zn+738gGsRq4ygbWB19IHXLDA8YLkhH3i'
    b'UP9MJN5GEvOBBF4TqrgafbF47sM5alrNf/pec7TUPMStcW/QZt7zWpB37JJ61xO9+KgoxOZK9bkniJ9SZF5l7NDb8AT+nrMr'
    b'6Q51CKV974bg1vrz6tfz8TJL8W5Wma64lp+8Tc/t5yEj9erZ+YGTuq4nl/cWKIt2+Ai6huufwJLhcHP3pZQfr0fax/DZEkv3'
    b'CjeSJwAKNhrPyd9Sh5/ALaWerqptwOte583HyqCQ/9fZs8dFcV47wK4shmQWYysxxnCrvSExEVHTuFHkuYAJG5bHiokgrjDI'
    b'6rJLd3dAWmmAZcVhutHGRlNjU/v4pWnTm9DU9qqxlYdVTGiLhkai3sQm3mYI3F9ptBFjmr3nnG922SUkffyxszPne5xvzpzv'
    b'fI9zvnMY+JSWO9Udpdoh+S4DSJzlvR4j3ixv0Cya33oDY3E33CVTack0W4LqCY9k1MmUXRLj1XcOoJfce2pUr3bxR1R/cWcB'
    b'copC58JCi+u5EZ169jAOkacohO79dIcBjA10h5qdNLpDxQ26aDOc9yyVb5FXfcufHyUdo4rQI8Ztp9r9eJ+BrJwfc6qdKsnE'
    b's+BS/+ir/qcw0a9pk9TQvrgG9RuvSr5xip6LwC0xtfja5sAvLxJBiH70UpNBbPXMl0GtHxnD7se9utaxhbhG8g9dp/C1CQKU'
    b'6hofd8QAY/kuArAWNXhmf0cLWskH3shPwyUp34HmMH7f5RtqBsk3DHkhWwbLJu9BI2jppL/jLpzTPzWIqYE9aB8d9BXn37Vs'
    b'H0aOxaQic+Cs1OvPDai1n6ZZNyvGt7/Cjj34vRs10Wi/TGDp1DpfAP2hpZ4dzfT7xv4OCMqgFh8mlgX2mAOOGJkeaO5/TqYW'
    b'1sgac42h3YLZRW2W4QPXeySrDB+IIBE8pTUyS6uBh7lZNd6JcjGj9SNy3rGixnuM0mCRyEizhatF/5pbordwW2LxcHEGvOL2'
    b'DxwxuJ8TB/dJVxwxo7Ohk8tE39a+DB28gKgL9SzVuwR0gAEZ04dlsgpBKaqXm6GPjcmo1kLlaGOVqhwdqFGVo+gVstszK6gf'
    b'jWt9PAk+dnrDbcjFXvN/LY2SmvGIiVG/fgNjaWY60hsfRFpGSKsIKUx/dMyrhRLPUAHSjTU0XcVPhpOt1ibCwHeQ9SDDy/ue'
    b'oIdV1AgHC1srfwdzKLduxj6sQA3MnptZcj/ku4Ab/ONa5TFfjCFGfBBm1WUaKXu2HCuVzJOyE+U8NKeTZ8hrAZosldwr5wJg'
    b'iRxL2QqkEjPlKB2dgx5SoM3N6MZyvVZfmBpF76l65yPq9h/NuNjLSf+LJNMpzX8KBJjY6T9af8crIbgQBu++fRJuCoMnbXop'
    b'BL8/BFeteuI7kZSJnUjKZMqDlB9Quq2MlpeU2QIKmnGkZX7UJPnaV1II73E5L9mQG8/7EGr4zQT5DkRJ6M8z47GLvNJFcNPX'
    b'MxotVSjSm4Znr0Kae21amcViaSzc2hOvhscwo27pkhodAyXwMvwcLWNMDZVQy7WglshMeZIgD23BjEtdY3RURpHarjKPnjJa'
    b'kkmHsR3S7nGWaNiBiXybxDzHoUGhYjCNweIYGggLXk7W7N56FiZIl+UMHS2KL8stLJbx8GQrznqS/Q9d9S8H7h6STZdX3uJO'
    b'BIm4QSPF66VyvUZu0EkevU62DI0ORQ3KFZdl8SKsRgMw60qU6mlavhMdSVaMS95xpq4xDaCrHzQJMKGdgbar+CUuzCkMxq0B'
    b'zlZsO/ETiXBV7tmIX0VprSKLrXnBLnSrgV5YvGm99AHuPf3iD8x6K9zcagHVkrITR8FmnXKpklkr9Wm76r/OkR+eYeVuVm+6'
    b'Wq/U51nu/YtZrfxuebV03fCIxnOHnMB8yBf8QfUhL2qlOd5TGm+PZvQt6RuayNDNJcrzHYj6UEdIRsSTjCAN3VVlbaUqIF7Y'
    b'xATEVeaXPi34dstlM04u7mvtReeZhnPiAu/hb5MbzVmnWvCG6VMTWp5mZKV/ir3TteEnNOWLf2z9eiSrMgvaoL2nY3JHF2ZI'
    b'yfIDknFAmpAf18jrdJI4LNfHy/l6SRzCSA4H44CVG+MlcdDwlri5Nb00tyRVrGx9XFNaXFwqrjWYhsQi3Kc7q4xZ2Zz6KpSg'
    b'FsNwEYcnAu4g6/NE3nceU/J0/vxA63UY3+7kO/oRUjEsnTG39nFd8B1eH/klIixLNLwu2lRsVsBWUppZyvu+FUcbXoDscRVZ'
    b'R1zEmYNthFuPuOvgdmWZjvdVx+FKuLN8TnzLjeqG6NQLOw/o0dI1y/vRTaIyYoRkQ8Ug70NbYoaR9+GEA7BmrjEB1nNcEGuc'
    b'lU2P+HY+LhQAewbvi0K0lTr5N7h523qDToR0jOnIp1r7Zfg3PIv+M/n2YYw/QPcgSwXZODBpFK7hQsek+OQW8zMYqODaX+mw'
    b'lGUI9bOdxiHSc7zdlUSnRP7He6Oq4RZ2igbPm4QMytETpnS9mOztUacJifITK4Labd8F/qne4sDgSAEGPSjTG86LSSqhk/CV'
    b's9YUiHPQn+RHygvA3yNfxua/zret1E6Sp4ORJ8diepT3zdWq5JFMg8p7lcGdwf+LDVEoWjYBfS/Gkq0/pp2B25V58G364ebD'
    b'rGYd345GK17ys34I7oCteO8LWEAckvrvHvdOzON3PROLtt7Qsr8qN/0YFiEjnbE0MUsY+R4Qr/WT0sxHHubbH4hVv2du1GSD'
    b'l6IgbNS0flJSlmkWF0AlbPt3RSVjowxEVaaTdmMPG1kai9XlGzMLxPmMfJU65WZ8szeZdePRfiBMPOVaW7gmW2yGDP7sT/wl'
    b'b3snovi93Rh2fS86fI7z3ijkfe/MCDJQ/waGb3BGBNv2zCDTWUz51Yxw19jPz2AHI0sxWhLf/h1W0RauRGt+oQHWDiMdMxix'
    b'fPNnYGuKC0uAYWexbOwVLRuCX2Q9gsO9FUcH+2Yf71uNiYU6fLvE5+DtFmPF53mfKWaSipkx7BvBcM63dyOrf1S6xmTkfYei'
    b'6Uv518YbzgBDoN/LRp33E53okfPipV7+v4d73tdLb8S9BSIbSOM7o2WhQE7D/08+DuBk5DfasDZ/vyLY5h9rP93mmxeyqCq+'
    b'TkiU9lezw6LKhgFodmOQGZWKiuDOfpU2xIkxvM+Chca9l27A6Ix+NIux7JeQSF4854atzYvf2l0dNSh5Uf7C4y2Sd4nqnG05'
    b'OZP/Nl1pjKWxDGc7w8oNGJxG0BrD2zwYLX4N60kNQE2S16428RVs0yv1VK42ivmkNWtkthE9JFkuoe3SRRqEYQE+gEMknnxq'
    b'mUdL93VGSE/Y42GHluRt7N+7nTnv5H2wKOZG9pHXxr/jPuFj6jEDzxLEnQ64ZTmfcK8i94F0xNCbo54ZI75Sz5nhCQVmFyNj'
    b'DR4jVvBJOdIIGz96P0ZemoOUQQUZowlSaORJ0uzF8r6/IA/sQc3HETxbPHIy+p9/2+efCXvbA4x0+MIH1RdGYyOlvpz0lN7n'
    b'6cPg+++Dz/MzldC34sme5sEo3lcTwyAZmP886ZqUX2P3Jcb+KLc4M0+0hxgveX2Q8RbHTIov3oc2b6faWlRfYjCGeY9+E7e9'
    b'pbZ25sxbattJk8Jr0QzdfTABH3k/mvpQuxTNRFJ7HSy7/GU6FKeoPQz2KxwPcIzLKlzH+1KiQ+J0QHn6seCA82x0+ICzG9UJ'
    b'39ABwh1q3b5mUiwOgDDwJDJBupXR3Nutwc5SEU0Nx7qKo5nQaE9DcjUPyXde68vwdX2Xb08FwMpcPWvFh30Znts+zN2u89wq'
    b'71XYIEjehxXhJVjeHX1X58bkpPBkdDGg5L6E23s9f7nJ+14sZJvpvq3mWu727ihPQiijv3CmcierhcdamqPDa0H3yAoHydf6'
    b'OJgce+ZDttlHUO3m1h75ImYKZlXOv8hytURRrjlHbmO5EiNyHUJ3lBeavugNaBrDG3GHsl8tz83j2x/E7n703blH5uIZfj3c'
    b'3n5kHqvu9ojqhBdR/kPuV+jEV64e5oPnpTd7lISed3TS295LUWdGWt+hs+Q7FmLvGPb+Sd+jRHsvoaF/63u4veXRHu+mpLhX'
    b'ZdPwl3kuf1PcoHS+531tXD+UhRz0OBrb8/6M1nfRBwRANQiNG46bkHK3gzjKTRrZgU0Sh6V8vX9v1sDPNThgwixum0aCWVzz'
    b'sLQiuC/yjuH8CIa1omGwuLAAxPbpCTKEgJH+44OBwOhqJjgXrlM3TxYH+V9cKLfNYwuRuTBsi1+QC1FcKHc+C6V0wH0jr35I'
    b'm14s/FPY5lmFDhbRJX7vHb//uUadY/+2LBDYUIlsOEzKqclO1k/LE//LeOLvSDL1Luxx0jX/yxTbou2bBCP74LZxuo7RVUep'
    b'H9P9BF3nEeQEyYYrL6Selq5JnWSo0EnnADtJDNKpTamTDlV2rqNrOV030pVOZHaSV/BO8greuZOuZEHY2RIKe0Bd4soLuOc3'
    b'TJpv/fpJzXfYfrk0wXbMn/067pg/93XaniyX12lQApqOyelSRbd0RTIeVnJKcMV5Qru7qj0qIB4OiN1lsukYWrZjJCLl7Hqc'
    b'RND5yT+SvDuRekHZWEYml7LlEMq4wyBHSRm8A9VNfOmOjUzt8ETSATyvwi/u59u2UVn0dZECv824MKnUoDkr3q0AQSsewieN'
    b'bDwmP/1xFBux0Y2DYT8+8b7DSOr+RW3Iq96Jar7jxzR3/SOffOIKX/6kqkloS6JjKa/BbSdTdDx6Fn6A99HTIOVVkzj9EwsP'
    b'0I56g+A39gM5JEs3NuEgXJp/hEZ6z8NF+BnaRnYplX9GdYGxHy1iTMfQ+LGLT2jT0CxkWG6+CBDMqsdCeiyuFw9KL6OqRDqK'
    b'ypXR+3HogddL+CnTsST8gOlqEvYzvUzCUaZjSXiS6VcSXk5U4WTCRPRtpvLz1PJJavmFar571XJM0aIHXuEYpG051tCGzC4R'
    b'ITEugvTa3X1eWJ3o8Pu+tzHEP6jSCG774CJ2QxOuJLc00Zmh4EqS7D4VvohtWAwrVaXsXFCfv7U74U9RGOjogic5dAh4vuEX'
    b'iFb8otSv3GNBw59FXmxbGm4SoLmxHo+PDMMCUvorLs0nd1b9zRdBzE0oly4HAoFfLCcrqTLIOrlRGdoW++U2bGgPXIv8Jp13'
    b'LBGqzUTuWqOTDezTIwvo9ySxqQ2wQBGyBOlS+OR+vlRmLIv6isVneBpelUVmVVOBJZdTSb2cDP/+LjTW1Oqv/oGTj+vJMPAi'
    b'02oloD3tBuQy+V4qsEFewhQhJpx/yCuw9Pda2ArapLCmJBjH/MZLsKI3y4UfB97wG1HZeRHvBw1vi5f9wvijk/bxrzbiq74B'
    b'V7NkmlA6CtXl/MVi1lidbJqg3fQXBwOBx9bTtkBn5h1YdBcVfQau7d2edLlI1xUFC/2vyMWr4A97pXcV9orFWSu+Nk+cC88P'
    b'rUrtppkK9uD93fziHt7YGxZ2jxF/BVWb0xgk/jyoWY6SmzSwkkQGufwIbu8NSSe14w89zxWXBcRhEs7w0ceVLxdTlAwyp2x3'
    b'kREKCmucDqosBNO7x9iZfmkczUiUy1jkOG4YcdD4XRgdBWaU964sjBfvAu7a9W06hFDViG/QcYiRGmd3+o7D6sNl73E2VW1a'
    b'1LGCJt39zGqWeEK1p0Vx0R+0lcUPSdb5aK1ccYbsZMtf5ZPPqGbM8CvvxcKcqvZCNwFe1fK3R/Uv4E1WE8dGLfKuVWwm/PDd'
    b'/Wy/M2sSF1rsbpBVy2UUVzKrFjmMuAw5Ry9nTAGO+U0X/c/k7yM9V+IerqT1JHo5kExDATySDTzG3BWYi6C/Bt6AEb3jgDo1'
    b'CWMx/KSCiJ/0q2ipMqZHp8RiIm4yN8+mfVuKxGPUYzQvnYnmxX04CowrD2BgMPSvMCY1z5abxyUx0e9dcuw5DlUoFkVqjpcs'
    b'OvUwXcgV83UP4tL+Y1wHCsJxvfbraXCZv/85uJR9iOnUM56AenKKPDPnFoQ8M+9e/nuOHDNjaCFgwqdYqBr/vj8/jUejlb4i'
    b'9TDMlwh6GqDKS0UsqtU+1ONKJ6HffZdyQRPZHD+nEJVf/FO9vgvSKWZCluELeFapC8yOg+QfqONH5EloyrnpHeyIGf+rfT9S'
    b'o+YMK+/2Rvh3VlVjsqgrUV5yIyVfgatS/zBhbR8lYzA5lxb7b+FijQ4cS9eVD83BBSs67ggGOtr7SHBF8nOyVY3nxLv8XSEL'
    b'MWCZa1d+Ctf9ZE/VNoG2Mm1oVjJ6q+FphInb4ZsZKEH8Ktymnu65FJ2G3nEavyBX6F8f9fbodh6IxhozvNeTxMsy5c1gdXkn'
    b'5nq03olc8Sv8r9rQLGOVpjGu5SiZDTXc6t8f3pC3r/x0VNPOwohE5cPk7ObwyaDynAvnPS+6aN6zEPkKOAKGKVgKXlGKHiJb'
    b'c5xVPtfPHG8Pe6/HSKbBzqcLyOlMy42oxlzUSlsusVjJpsFJbbXUe+3sAovSfsETndodN+h/ArXV7DQcmg5CP5uNElyJ2UAx'
    b'KNGnwjC6I28e0przDtNmaXCQI8b85KvImNEuxpgrgCu71sCgbOlPvSCdVLb1o4EyHvGDTr8PD0lIOI9KsBxj/qfefP3SAuOA'
    b'x8V8N/j3Uuht44mtffOj+mXTCXPgrPdGTOPt6KvoTf/ertcWRL2uwJrBHBBPyCZd4OzofVBvzndP8CnGY67/QN39RjY5cs0u'
    b'9u9oObdAPU/FsoMkOeHfwUK3ZntvwOqwAc+cGQfolaBe+AKiW3AtW7q42m7n8gRPprvJUfWw0IQHQAUElNkc1c7G0lqXYK02'
    b'u5xVgtu9pprLsXqs5SUht2mltjqhxOOsLxccHsG1uNHa8Jk56gTXZoFyNNocdXWEF9Idgl1tBHpKLbBtclldTZmc2W5tKnGK'
    b'jupMbtJJW6lQV+90We15dpunqvYzXbl5yH8e8/RN7vQcW/Gt3NP5zP3sBMHqqqpNKRIFV9N06Y9YPTanIyXbWo//07pbtgmu'
    b'z0vPtlvd7s/LwFBkVnlsDcJnIfjsVKr+s5PxxcXPe/N8m8MzXbLZJTRM21p0gPlpOLdWqLVV2adxEszcHKo+gqe6Lv+U23L0'
    b'd251VG9ybssXN00mZ64JywoYpqVErdPpDm/AtMRkTDOtH+4103sjRwev7kn02c66OmhhhEda/EQRAGNdvacpAmJxWBusNrt1'
    b'E9AoHJ7vbOSK0TtkOBB6UtVWLk90FNggJcvq8diFfEtOCvwKrE2AK9NubyoVrHXkaznb6fBYbQ5gwwgwZ3QIddPlioRzdHWH'
    b'kgGBU/SAKPAIVR6nK2VKckqpsz4Fn6A7prCWMR7LZp73U0qqnC4hazNnF2o8KVZoEMPiQqecKQKiZgDGHeTcfk01VGYLIxhB'
    b'ie8dTZFu8SNyMKf4hY5poTU1keAcwYq9BMVeBDxzWmiW0+OeWjHBoNqpPvmDNYQ6OWYMPRRYN8Hboj9OdLDNnGzagNNzbHUc'
    b'CGKuRKyvtzetqWK9I9NWh6KU2A3+4YMHb5nbbMwiepzFQpWzAUWWmphtR4bJR77Md4ouzrKmsN5aBSQFbq13OoC8nGC31dkc'
    b'JGsqOLdY7xLqrFVNFdxmlxVDPVRwm2ybKzc53e4Krs5aXbnZWifALeSzuW2OzXDnwAo8QnUFt95aV+dM4tZ7gIfcSVzq/QCq'
    b'ttXU2KpEu6cpiROsbqiv1uqCvNVCjRWgkKPOWS0kYVCCBsGNhaHZ8LcJaAV/DmA3QBfJAAI64Y78WHY70u5T2ZZGgpDDP5Uv'
    b'm6IdTKkPaBkJga9UPV2uOqBc1RQs1MmnRHJgLSwR7NB7hGpObUno+VH4OuQMNtdmt6tvg7fBFjNQiHlU8OTwATQMPaCINqPL'
    b'fZTJdBNsC3Ik4yd6LEDBNZnIsAYfg5jRIzm0RDBuy+Qmx/VcZwNjPLpmOqpV5CkM6q4V7MGBvSQfphNmq6c21+WsW5NTYHN7'
    b'ysJG9WxgKJc1yw7c6XJCBgd0A6udAouEPRcgd4QDMoHVIjLgu+Anj8iVE+K+iMptDtETWR12zdSpgKUEyIcZkBrpJOwxrAoG'
    b'mYKKASernXxeygF9PdB33DgSEucUQ4ZCop87jMYkLriSKpCe9rU2oTHFTbchkRuSrKESJifWgbRMwXAvm104hUoxVttQYIdV'
    b'DBlK7LZqNtCGAc2Cqwplwr+CM9cm2KsLazAz7jjgu95X43TVVVB8EV3s1i0R/pm5Qq6Ay+KKOSOXyT0M12Kukp7MAM/kHoWn'
    b'XMqTQ2mf8u/8T5THpyLOAtcSrhRXbjfH3zQzdoaWi9HG6uLiuajoGTNvuvmWf9n/MMyI/+34M3X0Ze7bBET+3Cr+mfL/Tvyc'
    b'UPunFF40pfySJe6k7UlLlixJMk4bZyJ8NoIT1PBnnHJGSla7lY2FS0KyCQ+tROJbvCT8GZYpj0e2qCVv5rkFqziuPwse0jku'
    b'Cf5b0p2zvA/u6v1bGscdTC/f1bv6dwMDkKctG56P/27gZ8eXLduDeTPKd2WtLj48fzXHfTOba/lBzu8GCtKWLXND2tnsmpo/'
    b'Q7n4dLN/TlpNzX+mjxUdTuv7W2364fnadKh79QX+dMbJt6rSn5w5I737ydZ09Ha6bNmy9Dt9W9OXtzywEu6Pw/1xw6H8tN8m'
    b'dafPPPfDNGg+tL8lC/AAzhb4dWdYLBb4z8iA59+OFa0APCvSoL1p535YD3XuzoQ0hP3aOSvmQcif/v8aaa8u'
))

PREVIOUS_ENTRIES[PREVIOUS_SUPPLY_HUD_SHA256] = ENTRIES

# Generated from sandbox_client.c by build_blob() with GCC 14.2.0.
ENTRIES = {
    'sandbox_controls_page': 0x4b29e42,
    'sandbox_battle_fov': 0x4b29b07,
    'sandbox_marker_visible': 0x4b29b3f,
    'sandbox_zoom_changed': 0x4b2a02e,
    'sandbox_particle_update_queue': 0x4b28aaa,
    'sandbox_tracer_update': 0x4b28703,
    'sandbox_tracer_position': 0x4b28778,
    'sandbox_scene_shader_clock': 0x4b28b28,
    'sandbox_load_keyboard': 0x4b282e4,
    'sandbox_save_keyboard': 0x4b28329,
    'boss_stock_panel': 0x4b243ff,
    'boss_screen_root': 0x4b243a5,
    'sandbox_boss_menu_open': 0x4b22300,
    'sandbox_keep_replay_markers': 0x4b20629,
    'sandbox_graphics_page': 0x4b20fe4,
    'sandbox_blur_material': 0x4b29b97,
    'sandbox_scene_graded_blit': 0x4b29dd6,
    'sandbox_scene_blit': 0x4b29d6a,
    'sandbox_refresh_score': 0x4b2019b,
    'sandbox_message': 0x4b28bb7,
    'sandbox_reset': 0x4b29621,
    'sandbox_frame': 0x4b2029f,
    'sandbox_compute_marker': 0x4b2996f,
    'sandbox_draw': 0x4b2068b,
    'sandbox_mouse_hook': 0x4b1ea0c,
    'sandbox_binding_menu': 0x4b28402,
    'sandbox_binding_caption': 0x4b1ffea,
    'sandbox_binding_name': 0x4b1ffaf,
    'sandbox_set_binding': 0x4b2007b,
    'sandbox_reset_bindings': 0x4b20025,
    'sandbox_controls_version': 0x4b283a7,
    'sandbox_migrate_controls': 0x4b28358,
    'sandbox_minimap_extent': 0x4b254d7,
    'sandbox_scene_particles': 0x4b288c1,
    'sandbox_open_replay_folder': 0x4b28571,
    'sandbox_scene_animation': 0x4b28861,
    'sandbox_scene_wind': 0x4b28879,
    'sandbox_scene_wave': 0x4b28891,
    'sandbox_scene_trees': 0x4b288a9,
    'sandbox_notice_attach': 0x4b2021a,
    'sandbox_notice_detach': 0x4b20259,
    'sandbox_project_markers': 0x4b204cb,
    'sandbox_gun_marker': 0x4b29729,
    'sandbox_blur_slider': 0x4b210c7,
    'sandbox_training_roster_added': 0x4b2434b,
    'room_header_description': 0x4b20c88,
    'room_load_description': 0x4b20b04,
    'room_get_description': 0x4b20e06,
    'sandbox_move': 0x4b2034c,
    'sandbox_stop': 0x4b20455,
    'sandbox_start_healing_aura': 0x4b2a1b0,
    'sandbox_start_supply_aura': 0x4b2a1b9,
    'sandbox_zoom_migration': 0x4b254b4,
    'sandbox_particle_lifetime': 0x4b25420,
    'sandbox_spread_ring': 0x4b25456,
    'sandbox_setup_reply': 0x4b25472,
}

BLOB = zlib.decompress(base64.b64decode(
    b'eNrsvX9cVGX2OH4HBhlw9A5JRmWJRe/QLJl0y0nbUBjBFBcdB/FnWmqKP1fvFdskBy+DPDxdI1FsN9t3+673btu6u5amKJYD'
    b'GGBZjcgqKq1UVBeHWpQWEcv5nHPuDD/M2t7fv75/xOvFnXvPc57z/DrPec45zy9NgL/Me8POv2GsnOqXzX7ZpGl+vz9deydW'
    b'EJQj5pnNS/ddvuJknztYZVjRsiEGv9ftkcxqceJjfxJY+ey5/k+tntlzK53iDE9uhSV7iIF9PsOh5phYpWrXlBaLGGXX/A+m'
    b'+2tFi11j9WJUqLqoY/ZjEAMQ2UcZDiCcJSxxQT6yQrOELMMSeHNN8xclXlgZqnT4ZaPV47OyKquH2VtVe2uWkA6ZnJHhL94G'
    b'CKwaXmLbVoa6/dIpbjfZ7K3iNo+4z6Mu+mb2vEAqGVra3YKQW+WEpyO3pR4SYO4EKGVYQs2dBrZ9OLwydRQ+3fHwdB+V1pWG'
    b'AZb1KHv23Q0In/yuK1HpEOWv1Pz5LwqC+nvpd0gkDsLUp03ivlC+nd7V9fg0vmuE2OmcEtEGEGEkPwuq7iarJ/dtxHKMn2SF'
    b'vOohvrAk2xV5v/rOBqBrPVvtTgagAYioKeHspdFEIRZJ57/8CCT80liEvJRI8EHwFPcN5iqWg2/HNNWkkYHMuTPh6X8L37XM'
    b'q36/8jYChJnSL5edjVHdSBnyiSQMlTzJIlpClZYY7ohmyXEWNj0uWowyxgUoU93opPxeTtlJsVXLeerv8yDTalJ4IEk9ixQu'
    b'7hsZyJB7CZIgQuozI2dox77DvCBQmCW634GSVrtT8QtqrnQifCpXI6V+1lrlqlGd8Ki4o2Kol7knAwLwgTsdfqvd0+EZQZh9'
    b'ZXM1BTrg09dfuWpeF6FOuFGPoLyNFSxIcXzbv7Et1fF+pSMn+0ae/G8XNGm2mW2fTPWIVJe1Q6Wk6pWCBTBU8QlQKX2wUjJ+'
    b'sFJm+L1Jtpew8KI7ApPowXzaP+KA96pPwzPDobSY+Qut/l8b3WdFdxUy+qcGMe9t5H0jq1oiJAjCkskx8CX4i+IuAntXuj1i'
    b'3kvIB5vdzwFL+UuebV0Zyrd4kPcr1M1FCJzGnBpLa/Ef506Np7WwpNHq5j9QgP+4mtam7ogFlmVJY1lrlgHwtE3fQsbTWpAb'
    b'+4v77G1jF2b3YUoR5sKg7vCMA+RWbS4gsYrM3Q+4a6V+hfY2Nb3e1Tl2XcjuBwqU/wXUAuVV7Ee/x9JAeVk9ldj/8reQPyh3'
    b'BjsJHXuqv+ib9pWh1lrm/Mbtoa48hGeMBZL/VtO+mQpSAfJw3l+cAD3YZv8m2HU7Zs+DygubH/YXgX3u91oR60aldDckGCKb'
    b'rbWu0j+h3BK3VzAvih7L+NGQIl8z2cFnpbLV0VwexDItfG6MGCWA2DGxWamz2ZrJ85TC1BBBMMwVo8aPrnRC7/7cUTgoMu+s'
    b'FD7uoTkmv3TR6sk7O3suZIPkGYoO9qGDnVBaBjF7PUqglmoQMJh0lL1B6Vwo96u2t2A3rbI3WH3h1qNKZ8S6wdzecjgSxUet'
    b'mmpg9ZcuWWsvXQKgUpFQMD2sgcJYvbW2Krnfx3dduqSOCwHCar7QXCoQSr8G1dnA0+qn+b09OYlVq7nePy0VMlS5wcHeZxcg'
    b'W4DCLquKq+kDIbcyFgMBcAEy6z/B7fW9hWDqHSgE0+EJfDgI2uAeVm31KAcnh2CB8m6AcmARG7m90fbspti+giBZ/PZGJaex'
    b'r+yzepovAFqbaMmdA4jijKPiiPK1kaVY+OZTesiW0TshZETNmubTOV+0iZn5Y+F7MbfDe5S9/rS93nXMrOSYQhcze9PpFU3n'
    b'cupPr/iCy/XyUkhS3JcXkgg5sbVKs+Cz2q5hE0P14g9P08obTVD39DG3JaI1HboSM8cdgO9YNifOyO2t0DtNrIM567X99+PY'
    b'ZeHOehyr+NxG1lqQdwtSB8o8b9NkKBt2rF+ieIAMyX0BR9y3l1DYZXZR+w7EU/Pga7oyO5XBqhzatzAy5laahkAaLSaW1qrt'
    b'74CucoF1qi8IQqIQNvTcG0ZoUMgRl1sc7Kz/JFAgItWJwwUaVqBDpCawgiZkhOObUxM3pydXOg8sxE8YaE9owpPUFkqyATlF'
    b'O4Jyrxb4tTgZMwjS2WFhDjNzGJnDxBzxzDGKOWKZYxBzxDDHBuZYz4pTQYwAPj0P3YTPJnqaCUIFLU6h52R6HsHEi6MxwWIL'
    b'PWPoaaSnQM8awvmW3nfS+wv03IYtpZQK+l+1sjfwxvgoxOXD6RlPzzh6jqXnaHp20LOVnqvpuYSerxmQ1iGDTmt2gI0dU921'
    b'IEjO+laxcnZSdR0Z7Aq1hchf898YQQf4Us3NXL0x1BYuf6xsHCRIpw5idFaDzbSyE5oJBKpUwYGhWkEemRb+IQ6DQxfyG/HF'
    b'5pX/aHvaJIfZ1holkZ1hNdpiGDPZ0ya21jgrIOL0znTlduxMoYOpMw1X1keLIITXhXDo9GWYpOZbB9J9tMCq5VDlfRi1qu0N'
    b'lBW7l9nrsJ/Vq/n9ShBwTM2PLkFWb8SRldlruPMY69DmXAFNBJj0b6QF9FFL1O2I3aQlUYAUYj3L7U1qye8ArI3QYWFl2JcJ'
    b'/L8IjgmCQ4PgvyHYEAQbg+BSBJ/vDIDDguBKBJ8IgvsAuDA8D/I0CzI6dq4UmuL7F35OQlXA9Uis1NmMKgl31kD+d+rRBoAG'
    b'o5Z8gIQKsQHs9b4ytWQQlrxDW084an69XjQx7wSm7GyCoLl69IFUdIo+iaLXNT+F3bLk3Hai8EAXGqTyJaLFEZq3eRqh+XQ0'
    b'UUf7hZpiVks6AhXZeRm7FXM2QDW778SMY5mvIpFzEJTI7A3NZqTyK8iCsUTnoyat8jIOn02X6kFWiu8Y1HSvqzNC3Pwpalc5'
    b'jWPF5+rhbZmzMXKcmhwCrd3oO80qIA/8MjUoKVtd+V8XAIb3zO2CAPDiVcwTjOn1asmdmH6qkac1shg+t4GlmkAepJpZqoWn'
    b'1bHMQSw1mqd5WWoMxB+ix897Th+EUvoAqrOFOVvFdyzqLK/rCmR3K7LVLC+b2wT1rc5tYSAlo7n4TqZBdWCB1oUm+gYuczZF'
    b'Kp4QdfotXk7hSudtG2eL78QcfAiig54cdnAu9psT8gR1qiHxAHK40hki7+DOFpDZrJpNNXNnK5tqAe6QgV061JJhetPndFCL'
    b'9HdtDI+VwpTqcF+oUm1SjgxnHdTNNPVW6GEVf4An9DgYXeaa4OE0wyPNIsZXivGftokz8b8ShpojYvwn8PoJvraJUz3iiE2p'
    b'IKHW9W8T59XDvxf+a3z9xRlnIX5hMo5T8SdgWIqZC490IzxSTbq69l+YbPUweIKwBxMmOPw38fHT+bRMZowDDdDIHXPgxwQM'
    b'ozmw09bckxSH2dPE/d5yzQKvs6fDY0VLmzjMAy9/SthJ5hR8vscdCZBVyGZmDfw+h/kEjM2T6XduObw/l07vM4/DP+Q+c3Yq'
    b'vDTDf1prmzjnDGA4MuELCjUzaQ6EOybDIykdwv4BLzumU+w55SAoIcGo2fPh4VjoW8ZqhnqD+RsGaQ87DwSOYe6SKUbmB5if'
    b'TD0fUJWWSRBzzmkANkDgaQQsBMDxAM2ZdQA9jtAlmBolEigYFmLZcng8IbmPQsDtiLWalAX4SgL8TB/8N4rJkI2oCVD/me/B'
    b'S4aJtbJJUDtRKzHjiyGfUVOie2kxpFYqLfF8Ux5J0zq+qYBe6kunA3le8ixKEHOI+yhLOyZZ1ZwG/94wF/Qjtdg1OxfF7wx/'
    b'LU87phavvs0rwLtajGoTu+yvzeR276yHkYocXpoJP743gkkrpSYUrJKJ5xUNhpBKpdOcHcaTiyIr4fFQpTOAAKO3FMGeJRyf'
    b'iEh92OSiSJ8Rng/pIxhkn9UoVwxl4YB/81GlPNxdKyafttWvDRf/ftzg9fVdVjtQTbaEG2qG1kOUGeqGOJPS1OrP/jZgMWsb'
    b'Y3Ds2QxPYs7JzL5Xe+sJFNl72Rlt4zfYseQ4a3t1Uox/sDCI1bO169keVAgC5VGf7HisedUlkFdPjxakkxBP20KxpPeUpy2C'
    b'nMGTYuHDwjqHVuR2fgKjhJh/DoYQt5+aEIYyUr/t1TBm6QpNtb2JBvyk2CzIRgN3NqJ+Fugr9iZUzXxP8KTRSlmcPgq+Ji3O'
    b'yvZ7F7s9T81VylA1EIi2PDVAHTS7ECFAP0C9WkE8xPrBRPQq2B9P+l/zPaG6GoXR9JD0WfDm2JD7HhAZNMTLQV9KirlUO6SC'
    b'OXe7Pg2R7uBJg3gxqp5KawhLGqQ0higdBoiLLRWqPZciCO323cZeeBbCs3TjhWlPAp54cNFu81qjMml9IkSJlcJzJ63HzCM8'
    b'cm1cFwHXNy4gcJfgAlpdJKK1uACJiLUU0QL5ThrEynM/UQCRpe16LUSKzYrl9tf0SjQqabuMWVG9vk3tSYMsYt4ySFR5Oh5U'
    b'/AWoV3WAqHp4LmZk81Ssl6ThwC2J3DGdT8qE+lTtpWxynBFGjOi4gJTTVnfiOFTKnYdAhLGk5cyxmts90FNZklSdhNodVPPm'
    b'pETo5X+s0cXZ7z0kYyt1STPzmDji/WwR4CXHCF7RJj5WjnGSAcErxr+P4kQccYJwfn+MaDx2huAWx2pd6Fi2HKG4zeKI44S3'
    b'xat/A+p5FDASIi+nMngDnAPDpRh/OiBGz+gyM2ousA5ItDkoctKaoJxYYNQ6sKx5MHaK8R9A9VlIXs8EoWjJ1wVk1LLVuqSz'
    b'pHlxlIFQLJwdiEdNWo6STfLdRBUqhYPa3g/6FJiRYrwmxtdweVfftesvVa0ebBRks7tdFpWnRwlyhO83pQ+i1yKs9HXMryMW'
    b'DDMTuzz0uK18zWOBDof5bIDuBr8rGtGYaoKOxlqB6aRQnhSfDp2BXQh0B+gLoLga47o7hPbaXdQdcLTN/eK/G6+g0rMWLIb1'
    b'M6hT8LTd2qIFgpDZQzroY+Et0TgW3h6NY+GHJHctoOWqm01F6IooRlcEqhkKqhI7/rpDEKYBlFwT9hZIbWXQrxcS9OslZviL'
    b'E8ltp3T4pSm9fHroe5zhL65rRc8GxI7hdjD1bfZWuT+AXa3oRoDUwOZ3Ns3QnX7QZjDG9QWiSyjYdyOEgaGdFeGXNbCEMdwj'
    b'NaJ7wqsPIQduJyk9I0N9G31B2qgBKErHDiDHIBkz7oXkZGr7C9s+h9xMQV9dDzfXfHJtjeHqnC7Xljpj5DS+HeNqF877/Zm5'
    b'um8LRKd8E3cvRx0h77sN5DFajR/J37k40UmyVcp7VEola4O65eXfkeNwIamD6GrU1lztZYVmcNnk0NbfgDZoHjzVCR8oHf3X'
    b'3aBZIVkmm2aHNS4bYpg319+4zBOj5oWiM47cKcGoD1PUiT2jtjcHogrLg1ETIKpnbFdUcoRoIRS1Pzy1ymayeSvDdg+70+D3'
    b'ArfXA8TWKt8JSl8FSI96LRcz1Akv+Vf1FyxCs7IRiQaHczXH5GBXtT9HIeG3otCkjuXhfOMgBnquvUGb00wmg/oCemqBzRVt'
    b'JGQ5O0zpMMoTZoiWCUalJYbccROieUZM0EEH3d4vN/hPsGpUo/+IYjqn4X5x804yLxq5vV678owgNKOykPsItdJGnmJMRcfg'
    b'OmWjScxerYLGl9bInaDl1wEt7VbIyU9JMNPtl0cH0lC/o6F4qF+u+48xD6P+gJxK6m9FrEBONKh01YJ181t4alO0QKUXGT6G'
    b'Stdt23ptu4/G7omsQrdnwRx+WHkn3UAaC3sTC+mz2OhXNkGf24RvykHsmoI0QDn4LL1EYgPNbS5p9/uD/ILJ96fkb8HkP/oy'
    b'kHzivn/2SH6gnnyE8rWJ7cYRLRDd4dCOixj5YxFHrA7tuS/J3qrUms6jBdVB1uHUDluRpuesltHbLFVJeOefhtnAhwGLn881'
    b'8Ryzqnxw8g3jDIffOw8qWcxDBZDPsEAOPvsXZKwKyEnw8ZSPUrG3snz0V/DN5GvIMEPweLW4/l+bQm0WaKF0EB1SHz7NDEHc'
    b'hSYbIAzhqaPBqrmFjxtNmStO3roR0SPYRaB8fhQOKK3YSBcD3DyvvbeLKMOhfdwfy9zcX+dlO+TcwtI0LsegDWE3k2comtxs'
    b'YFU0cHss8De3xwGbaSu/CGRdq2im/GSzykCThsrLwBIck2SUQY0ygfnJE+NtBtDU7C1KGY3AXJDCHwax8ci6cbakeBqAnv0K'
    b'x+0WPsPIQTWL5+HMMZklpfIUE0tK5314hpElTWeOTD4BAHM4pDsW+2xSHHfWgdHJ5BguN6JnDYrgjOM5LUyOhqEzbPUhxcDl'
    b'JpYWy3LMaOfJJuYcpByJxXoItppW1w8rorEf+cmg5CB9WForVoe9RVM+D/BCvUYljQu6YCzyzWAxjkk3ylG8vy01Xo4EtPR4'
    b'zdMCOcuxQCZUxTs3zwBpQltA+rNm66leoyhDBhyUgccoA2AmWUSW8zJLexVH0xe0EMqA9SyrDnNVbAKNdCcYpZO0ACON5fZX'
    b'oYYX8n6Uqf7yUADeZZtglu/gL8RCdbvPwgAVqj439q9rQ201kll9bvWZTfgWAiRPA390aA2LEU0ezO0vo2n4AqQLtvqr3L6z'
    b'x0Drb+QTUF84wzrUnNe0Q5iBi6wcoq+8AIOMxf4aSY38Y+SSQRWsOh+VYep7+agpg7LDShrJJw2ypQRBfAt+g3SxgCowOS5a'
    b'O41zevILkDRkwO8Fst6gMAJGdDaRMOpAcQQ68i5AVo4k9MhkhVEIjgE8x6Rd6Yv1Gm4GkXDoMyRsRqkwI0yIlnF60C8PU3LM'
    b'OOGSjzKIJ47mqXOgV0WryvyvoY4McmSWIbcyNt0r+E8EUqkwCde0n/YSplL9h744b5LbgjKKpbnYFW3iZ3onyQtbnfgPGK9p'
    b'ULXnac99QcJ2IE+DkXVDt+tWr2WllDoJq5QjlNJEEo3Du7rWHRh/HEq3M1D1VfgVPQ3rOw8Kdkbb7UAF2iRII7pi3KWUfYtS'
    b'U75BKRtEdkuEUkaOdCkSo53RDo8WhCC66H6SMumyJZlF92x85zUGcqAEsKvvxeRcfDfxVrt0K0/L433U54m9vMBezxN7eYG9'
    b'2oPZ2rCQrBu3hFOW7WJecUhAm5ckpYwMJmmwaFGIcxRii2JiC3sjaEmgRHp90VjSiV/o5QY+0jq/Jp5D5gA7gPgDRrK0JmKl'
    b'i8hK1qPas18gf8Qw3kSzdlJgplIpKyKrMK8v+dnztFboYcD4U1LhkZEMuinozhmj4TFlLEMdesJk1b4LPickMlJ/oH84vWCD'
    b'Y/+sAwlEswZB8w7GYfS3EKLW+BVRXrQL3UK7uz3P8Cnv5eSOBt292w9t24OqnehGdzpY23k0ItQM9arpfqXzcXEzsga5lI7p'
    b'7iR0iqBzZupRccRzppfQ/I0wEPm/7NKTUV5DgvHfQh7/qufdsl3/ndmBaLsJbeYJoHNKjL8Kr9/R64gdZiJ3kMKHIe4Oy0uE'
    b'C+nO+bpNnHcKYG8HaAH9OaD1Ww4bCWdeuRj/EYDBepq5ORoJjagmS+hwDIU/1gHhnGbyAOMfEPB3jNjl80GDZXMCmTLDOsUR'
    b'6CyqRtAgPQfoi+F7qWAfENm/B8ieBwCEo4uH6ho4lVGVMo51zZSdupHyymv674t6LUXt2S3orPD5Z8RjF9JZNX7e9ASM8sDl'
    b'NyllS6gr9p8RZGozMHVmVxf2e5W3JZq9/S9gy1JiywJ2kRgzrYbPPQYsaWFzQMJd+oyYspcJA1LicxiANflTGmJu5OnDYczv'
    b'z53mVkN6Inda4Cc5MEs7IhylzchwXdokIIOox1BvvaLV/xNkyXYNP6qQ3JUvcSYbv9UdMS+gyXAE/bRuRNfqPsfAli6AuiMe'
    b'ULS3CfxtD7ANwX8ksODvBk9E8HMENvYAP4bg9QRu7UFERvACBL/0TQ9wAebqtJaKAe4OAv0WQOrbfdH0KGfumu4M34njoOdA'
    b'M7bY61A8msqoXheGmstodTvF6NBumwe9qFrCqQz/WxR7OyWlUnirQ33Ji8RaAE3Nx0lKdtr/FlYLGGFUj2q+4Go2gO6m5sfq'
    b'wd7MWUHhrw8v2l/CsA3+Hqa3AXZSVBmCzTD1465moApnrdqvv+huidepJTxUsG8I6dDVYPF7Ffj+pmtr8QDW4q1N19b5+wg2'
    b'Alh5JlpcF8If0FvKfVSeqb6kl5uppUj+jPbdHKifKinRRVUsSA9aazmFqe67EXM7ZsBaqzxt8IMFaziOr7fhq1JpNFCgrV4+'
    b'5+vD1UM9MtaIjabX7IbPMHs1PQJbMXuLEKxXB1Q4lj4Max/XZxBTUuU5wixQ90EYOx0WSyjX1P69Rqx9Kzwz1LcyQcJCG+y+'
    b'AftB+lfUAN6zSJA+3NPhGZb4P5oBjHYkjN/qDuG3gH5hWlcWEJenGvXgjDCcpabp6UodQvlg7tSviE3sptz1FvRziZsfRo8V'
    b'8KHOhYAyGQnRU91xGySiPdJIXfpmnmbi2ykZoqgZYKhuvopzE2fFvHaUPnrW3lqN2T6dEda6e7+AUiUPvkX2VjL8rDODTU6l'
    b'SiZCLniCJfiMuBlXGejk1Zd4VyLQs76DZMDK9RhOFD47uhEyVGAOTVQ6zHKrHp2/jaTUWWZQBakWVMliHnpK3V4I77YLUuS4'
    b'wmSxrcAY6bsILB6oqO1UyikWQ736EuINrTCUs49sHVJkYuHkED8kAdjbMQdQ6nTVjTlKz61onZIl+Gs5VaOqrg5W5jWt+6sQ'
    b'bF1HSGAVCktrgRa9epoWgoDBEVY06kOB2pJcN/qaE7R1dtwLpbO2a0+fC0yeWgjKsRGePKeLxFayBLX+H5Mesr2cvDR5x6U5'
    b'oCRnBvR6VvQyUiwqIg1Eg0ji/vfKz+OoVBEcldQiy7xSHJuOstP6JEKUgosNoHQ4CdYaiN2qPfZPsmt6FxEU/scNqJiuRO5p'
    b'sZC5oWm3UBk1KFZY7Mf7cX0E6kp3oHCZMJoUgBBx8wCM0oHrAJyQtRbtsdUQPGV04KvPk7RcwP0VjWYt1lrtzgao5XWjkW4F'
    b'Dmkt2m8hSzPRKkWb8zWD6PYIXfrf5pdJ+/ibvpABsCEq69RuWYWjINDdTgFgFmpqMVVs/3+i1wN9VzkAFGcchbHYRcsuRpSv'
    b'yYIPHlxpMRfqScFlFsozo0PbxOGeAnubbFPtbVkGlTeSLwnqqRgXAGlDwYKaNRNU5Ai+GSsSUDEWrgCS+zACifucbZSTJu1K'
    b'Q5cGDRXMjXGVPBr+zfA/CP5Hwf/YuErh57+f/37++/nv57+f/37++/nv57+f/37++/nv57+f/37++/nv/+d/gWlNnmNyaHH/'
    b'8vtzKxPgqX1e5ffzLQtxFqDSfVRK5wY/+a9YOa4i4IJaTNsOvPID/nQjgEYUuk5D8Nhh2XeNHZgdOdYgDRhrkm/29VO0mw5G'
    b'CSZBfKVibaSq7F5xzsAu+L2slZ3RnhkABHNMqlJ0ZBtAe8ydsw8dDv6oiVVW2dv8fFyC2yOHWz3NuEuOC+yUWpz+yUuYuk8t'
    b'3r3DFWJLT5QbVWebUr5BVYQGV8i0LEPWYL/XldMGOZbfhQyWY55LR/weY72VW5n+xaYQW6ZRfj3rv/wnqFAvVwvTJzjurU40'
    b'Th43/t6qRJMj9yrOMssmvhknOH0DLlUJ82kJ7OYOyIcvlKdY2LgInhLNneZElhLNxvXDhQ2/jmLjbuR2E5t6Gxt3M7dbqsbd'
    b'ZWDjhtBCtu6lEuXqJnTF6muAGvRF1jP8XiWnVWQd60JpeWeLtV191K9cNmbHqmYLS6vH5euPel2XI7LFZe2Riao00Mud9VCk'
    b'L/TNT+wyTSiz1uB6DAeUrB+rnKbm4mwzTjrwud8eDazUUFpGu2ulx1glO6k6j0xVXTRvcZw5D6lluoec85e//rUR6rS5VODO'
    b'Q8zuAWYY0m43GaRbVSXh+IuCOrdhmgN92tzuwd/T/lM+0zRcHAmtrKYd8Z/qtRfwaAuwWPUH8MSdRPzROeyE+6g8JMuob/0z'
    b'C+burX9Jc7BhaM9cSq7NMX76SOl2wlB3TCgiN+jBI+hzBN7gSXOstcwCP7mjEVF+P3e9EVc1ZVfkrjcJsYIglnx/U+xozExV'
    b'IjyhKkbRYsHxpgCr1aN/dHKciZ1QS9Drqj19FBeG4BrCTxDOk0xqyW4IsPq1+RCEMLWkFvOVNAoCtUldwIsEHI3AB7qAA56n'
    b'HYkIHNIFHEnARASau4BTCZiMwEs1QeBqAqYi8NMuYCEBJyPwgy7gnwmYicDSLmA5AdMR+EoNLvfM3/2iIFQnxw1ftX7ENJY0'
    b'HV4TVmUnCGJUctwgNSWBok2PG1SQHHc/xlpRg0v4yqJTFL9JPseVQyb0EMuB7XAvCnrlqSWnIaHD0LKCNqYr8RZMPDnOqMUD'
    b'CBKKHr9mwUqmeEyUg5gnliTgb/+kBWsWLoaXGxIE1hFIP9raDjm4hWPs89WQBWOcOiGYuf4QdAM3xmleDMnbMzxCECYoV8Pk'
    b'hhSlMpp1jB0l72vGtQfKkVE9uOD+88gFD8GTOiHNDJQzeyv6jUu+gbxqrmr0oLeqJTdsDfjuW7TlOgy4TpkeAjhFtKVUj3TH'
    b'Vtys041g6gvfq3ogjESEYUGq45CqYulLvnVtQBCcRuDoAPjbqi5yg5BcLJKjV+DIOwsdz0Cg53woyMaS2Uj9GOArXxpwhVCn'
    b'1naFpjlwIdMZ4NekB3FBBCWIFLU6DNZTou8jV3BGlDIhUyZqApnI1jOhr3tT0rHcL1yhab0ypCZUKUb80XfUSf2snsWXkp5J'
    b'fVzc7mHVVHYNMrMY9175xbyPBFy9gRimRErLtRV3tCIq5U2L0FODKCMhSmHSM4T1ImB5tD5BLCij1vhuEDGSEDcS4huA6NV6'
    b'4pV24X3a2d0Yx7C6XoIgpmSGUHWOVsrSaSXLCKgxlQqjvafvGLuNExJ3tmo23GallEZS1TAFsZQj5p4rO3eCWFnI7EXcXsSc'
    b'2/ijFpp8IyG/WwQRn7OTp+0qfQRSspWLKTVWj61mbVZhdLir0ytPUVcbbB+unV44J9xQMPdFpXK164qY3a/Q+WJVcther1IR'
    b'6xtYiPD5CBcD8OPK+VjW6rvdlfNirhxDkDefB0A/dc1h1ua6cnN2KMQsmB62N9G3tSq5315oAWs7z9lWCCDr2dHbwkFaQiNU'
    b'snMRVwFcoAMSbeVrz0Ap1LSd3VOngUHG9ZAg96FuX+kaLcihVg+NO9aj+sbiqMDG4kQMPA+iPIxwcSsIbj+GUWgaz5zDClZD'
    b'MqxAMukTl38FlNwxKMlF9x9QmEwy5l5Gea5v22JVSmWG1W+7rC+9Xqw8vU+QVrue9gtylqvsLdRr5AU8fz4JJckk7nMcgDHy'
    b'Vzx/YTekFCAP8/wl3ZCDALlHLcECs3rcLznET1wCwdE8H7OmphtYCb4sZhsmzE/JrcRVaM0yoGX22iP7oYO2QCot0czeVG3X'
    b'Jixf8OTiansLCDb719OfWr0IPi4mCGpSAk9rUp1agb1F3Dch1FYvbvMkwTCFK5Q6tIhK2mbHnY3a/R3Qm69Eyh8Q3WC8rwvs'
    b'FyGe8Zp4xyu64nXiFpcrYfIHypHoHpyZ1qiN/RylXvLnAamXzuw1hZuwwqrtratWJgiKJwFGBc+LOEt2sXATVhOfNkqMsjcC'
    b'2AtgRIiyf1Btb1i7NgGQ/sntNVkG7X8gRV6M9Wz1zFS3fLyVFhxt80iRavRW9dmBwi9wjf/odKsf8DUJsR1jswxq2gf4vRC+'
    b'M2fx5LJEay1Pq1EOlWGWcJ97inYflsUfKn/CkzIp1FW2ngK3VWg3IB0Feai8MZTZS3FfNygrav6MHbTXRs2PL8aXV0Ex4ckK'
    b'NMsRnOPdjyIISY0pw1YVt1ZoNe1+f+BLoTVT+5Ofns8dc8obTerkEBgc9qrmEDU5ZCB3vuZ6auCdLG23uA2Gi0PcfkTcd5Sl'
    b'7QJy2pRyXBUIr4dYBZbr2Xacr90NFTIAN/+lHRL3JfYfG5ndTzW61Lw+WClIIq2GOyGLR7T+ED9L6IqehtGdR3jaXvwq+c7v'
    b'n+W3e1KUHI9JdA9FLoWxPK0G5fDqQH1p/n/rW1YI7DGNUbBMPGk6FvIzDEuao24Rion7o3WtSd3yNTSX1EeHK1QL9BlTjI02'
    b'WW9hD0TO7L3kFzdGmLlrAwy4uM0yTRP3p5vE/Yl91LEhuIUmp9X2G9Oa9Fw/amIbU1l5+Sd91GcjzdCjofrlVlvr2l8onWFS'
    b'grjPxuUW2yX5duVqiGwW9z1lGFOWB2TlfkqOBnnhssbMJeMTlfJEXxUU7Ig5uLEBtctln6J2uQqeGdZ2VG+ZvYE5j6mbdTbw'
    b'qJs7S/Sath+DTsAuaniMCK6istcsq4o21FvPAmdAA/C8F1B7YPZ6ZBMvSiB7DU9rsFVC9YGA2uaJgIapL3DWiftqtW3f+P2u'
    b'nDpBzPujjmmrXHsnT36pEar2Vtf6RwT5Rtf6kDvV1BA87iTNSz21zmdRN99bjB2uLrAvGhLgTg+um+9/GPmnDvezQjoN2mRI'
    b'IRMyTRiHbDt3uyKQ8T06JYzR8A52egit08IAWblqkAfht71e3fEIpKKVdSM0tfn9SSAWRHcUJAMqklF0n7967TpuFAvRtAuh'
    b'SfuvtzFyI6sK7ou7OLRC6XwgO9zqb64TsAx0WAEM8MHzCpwtgcMK/LKp966cVn1XTpN2w0VUxSy4RUHa726ncQHklpjcykmn'
    b'wk06sXwPDb/WNuzgJlJRmkBFGdLWrbLgd1RbUB3Svw30jaM4fOurM76+SGenXNCHal2pYQrt8Vdo179ioV1yTWGeidsM+hCn'
    b'78QFIymORw4tz728d0teKFgbm3DRXqXVk3u58V0ARPBNqTqgksytcp6INrHRVtM1HPJMi+2EHMYTo3032s6IxZXivrPcWB/A'
    b'+kQ/QQj3Rr6vbcHlUmdmz/Xt0fXTredQUv8Ono6pqJZuOmLQD29wUX21ooWSgi18+hBExMrMIv1nFsLePRTQJjei/FOO0f43'
    b'7e9B6B8JWqdDfxuMP4zCvsP47iCmeRtiNuiYqxBTaYKPrnEPhQBPjNGu6PsI7uaOWD4pzvbe2tv4/UqF0VYlt8FHJA+BDza+'
    b'w3dRaTaySXFdu2scuLUKSjfeCPo3lu5dLF1BBy0S1iU1N7AT/vR4XJ4e6GkuajFni+a+GlgvIuapOPCWHaNVlbcqZdS3pBuU'
    b'Mjp8QIpQyppotXIkKcPab2lVmtXPnBrfdgVj6XqytkovR7S+H6Ifj0r3T0sANsfIYPQYZS8JpDtQ9wOWMhPrtGYJYekr/mHw'
    b'y01+L+67RPA1vep93AuQY+YyFpfhLvEWEii292EgM4GW4m6XJnGnydYp9+NJ0fBzBxhW/X2DeJLFFiK1QP35PmtPnBwiRera'
    b'+sBWv38Kbje3t2bwvjPwAKvnUarNNoF09L3c6/wOPG1KOajLmxOQPtTHwV71wWBseYc64ra2Y3qZtO/oIBy9MvCYkaxY3Kim'
    b'DSdLyjxFDn8HD1fwfXDtSSEf0jor5Fhc6s0K6Wlvgeq8TzkYbKCDwQY6GGygnhnq1DogcXUzno2h/reXCGg2uUW6h49x+6W7'
    b'uOPbQHsdBjxbtSx2mScd2ndf0zr5AVY/VKmIqEDxgrYdi1NtGyMZoYXw2Kzo9hSozf66ddWhVUE0NgZEmVJpslXKz/dU6pl+'
    b'nAadghK7Xz9jYA+mVslxHBW7jtEQ3bgiWNloDtE11p5nbfAZZqsHZEooTzHZFPQlyaYxxbiaXhrF6JtzFJ08xVytmCC9X5K5'
    b'9S3ZS1B7uBenRjuIC/EUVEC50kJ6jL4iP4RdQI1IoMJz5RuMeyEQNBsUA9y089lXuMUpOGr+4iyOmjZ46ivjnFgPdHyLNnaf'
    b'XsbmgKipRItpR7QNJMOyUuxyGoa+T6K/hdbFGW1BSapNLKX6J+EKlROJRpMRc12hm1760SrqjsbRgDyoNLDxJCK4nyASOxCK'
    b'Z9+tAVNtx27EvLgfCx5DRMk5ZELCf8HdMUqsIWDDslalDFFIFfqmJWDtacFKMmAVfdwStIpRjThD25ma/0VM3cM9MOAMit9b'
    b'z5CTaDhoBCytzlaIMljMuzMU+foILabH7UIgiftuhyKVvXoTlh8zaj+GmqhXzX+AztyoKbR7QflvREugwbF8lQRqtJJzDPTn'
    b'RrkPYIb7ooEQqifOBs2EBMIDpeyLcGeN1gZNwlKMPBx3s9LBGLfheR0NBDb1AA9B8LsENvcA34PgvxHYYvUoOV5BjuEKZrgL'
    b'5S5E4YQSrVTHV6d04Ep0vx1EnhdUBRuZRZDJOrUkYTt5wOYhctlYGm6BwBgsqzKatkHUaeMwUEk19EhhAqYwFOBgAyqTiYcx'
    b'HNqNDswBHO0RX3cqDkTvfAvJpPckg3WqfUpwPLXA6ldTrFi7VqxPTrhQzdOWrnwSomAFYq2+ifh5ZXi+QQraE++DjgSSL+kO'
    b'yi3RfYLy70ImzntLZ+I8OvOniJ7P0rMgMAwzIVDq1Zib6W9RttUSmWgUUNkwsvbQW7QZGrIAOtIN1KWRkJr/m+3Y4xEHD9Wi'
    b'LXH1oDwhSlhC2IdCljCNzhwcwHNAmWu6fT1uyMPzyrpoQ4IwEPQ7j4c8oGA9YCJZwU61/aXnPhss5mOd3dW6EPvxK3ux+lp0'
    b'GUV9DmWPL4YKMR0xcgmjVejZ4eq1h5qD8gctqPqAhNFlEfSuwGDQvL75mtPgqk+itHn/pC5togOnb+FYmNMk5m0y4sikGfYE'
    b'VJF+MDTTtqLmJUYsbcD5Ym3XDmokf2zkgZHCWJXyxSOqrtqBKCLtDlvnLIrhqxY5wdoe1B9RPOzBcO2shlridGLbwBreGgA1'
    b'fxKKkaLkUeJ+C+dejKUcg2f5J9HljZaIGs7r6CsGX+vpdVBETYS3uRgjfn2DcnWAuHknvB/Gg4RYKx5/xqpU13zM3SlQVGzb'
    b'9iA9MS87VF9RexRskd0XcQgTlSdCkSsQdwo7RCWS8agbSlMf57X+oN42j6FcjpJvbE/amCi6QyD/rjJywMmzfWFoAfwqqBJD'
    b'DmhU1x10Bu1T3MHRwwNY++X3KuIwgvTUxmOdOHGFMBhlC7vwgGZIt9NP2/Jlby/iM/Qd0/W98stuFR2/5/XMg57mJAA1t1CL'
    b'3Y1SqTuD1i+D+rwvRbkaj4HpwVxo0V2UfMOUq0MlKPtIeUTP6Be/COYFwsXkYC71VP8Bgb6n1AknlY7wbFP6ATzDzJehXL1f'
    b'jsjCUziEEF8q1vOIQEmD1gkQ0H77Re+KZF8EC+n7b3XC+0pHWPZgbB7pZqQrJOpa1osX6ShMMa+4u830YyoCNV7mw20q6oQr'
    b'rELpCMlOUPMHYGlzmthxHJsbeR7xReKlvc+1jqJD3ejkIbaNwL5IaHwprL3cAHISxtm0Ju05HOtympSroXIUVw5F6p0Dx99U'
    b'32AwAOW7dGiiGo2KtzCm2BOJLpBPSU5hCJ1x5/aLbvTbqhP8SkcfMb+S3jug4sTNu6hqEFVNruoYo+gESsiHsjdpF+a/7DV4'
    b'ln9hUsqwJwrS42ryg2aQiQHHNrmZqXLFKOpv2kOfd5t9gda6m7bruDY8OPBOXmzuS2awOvnBgelYb3GfdzGtD0bymb5bxP2Q'
    b'RDpVOzSASdAGX9CPIb0VvdEkPHyWQJRzUEnN9157fOXAWhRYt9SiwEKbOBb6L8up1+4jr7muh0jZ3Nmk3d3k948hHUR6stsi'
    b'PoCziN8zi7OEH7CKv/2UrGL06sOn1c85KlMBm5SV0cl0ZahSNbdhj9TFruieqtuuwFyuv+o62yM0PGBi1nYmN9IICJnchDvR'
    b'6IxDa7uN5LfU9x39sMZL7ewkd4wGWZPWAPrpLw7r568mpDNnnb+WO+vwXJWbyU5nl080Rtgb3O1yxJ2ko4rJl2A0DQez6Gof'
    b'0FAvAQdmh/smHR4sBBVUyMAMGDjQc7k1GceVoX8jE+sGzFULlJr2Ihiz7w+4iIGQbDRU++5XjS74uRXSugPP+aDkIPv64NP8'
    b'bx1V3Ixp+MIOG3q5Iw6gx+l7lT/jB+re9Umg7uWS5peEYO0aRHcRlSI6MOJvImJN2oOfos5qU7AbSat7Jpoo/B9aPDKYqjQc'
    b'PvX2ZnuM3a0OfaPHuYRBtbgXk/76I2RS+SN9VB3EYIQvwKlbaMb5MPjPYSdZpVpkut0dahsoT1GeiROk1GXO+hjVRZO4225y'
    b'QYuoOQ3TaHaiRZAGg7pgPark1Eerxbtv/qdB3FGu5pnoFMQL6XhqVFqDPuXctYM5YOA6OBigZz7ElQRfwJM2vJu17X8M7HY/'
    b'/2dq9Jt4kZn2okr9xmTEyCbsfvvwEAPcTt+qKq1aPW5wn9VrP30eUS36EA+npa302i//SJo9bsCuzAhzncPtVbr5V83qtWcg'
    b'Ld4ftQiymioAFP8N9e7AGRMmfWvQKKRbPfrDgAHE5cDuoMb/7dodJAyoMmTQ9iCdvG4e3fZnFNO4RSsGUvil+6z0EG6VY63r'
    b'QngfdccotIXSNK34dSrz7TxNUw7oNtpv0S6Tzbrgq9emNfbaz2PqXp/hWLFgjTRr1aoV1129MXHlukVrpEULr48QDE1bJa9d'
    b'9L3Q8QueWJa9YM0PxKU4jkUr1y6Vlq5bKj3146ETVzpWLl29etGatFULe6d0331zFq56Ql6xaKW0ds7aVcsfX7NowbJFa+5d'
    b'C/jw8xtI/L7Hl678wfUpPxT/iVUrpTWrlq+9T1qx+sfWt/zH+IHEDfojxGAw9K6lVavWSvQ2bdHyVQvwhFJh3NJghY174gl5'
    b'zYInoHamy2vWLCLEVHn5cj00ecGKBU9SdaQuWrBcWkL01kDyAXrQOtQuKWuW/mAZHKuWOxZJ8uppkI1Fa3rD0H68Fi99zaK1'
    b'i6S1Qdj0BWueXCSlL31iWSByFwxaSl6+iBBnL1+6cpG8OhbfE6z3jxz1iwceHG1b8PgTCxctRtiIJ+S10qoV1hHwjiMFjt1h'
    b'vRiNHhPpAc+JGegjQVjGRHpMpMdEYWImfGb25qSlCxcuXzQiAxh16RMLlo9ftX5Ed5X/BLxxK1bJK6UfxetuOOEn4F1D8Dp4'
    b'3c3/4/QA79rcXR+vi4l+Gl4votfB62bFH6en4/3n8nYz9I/TQ7zvFfg6eN3d4qfg/YT8dXWu/5A/wvvP9Lq76H/gP8T7SfwX'
    b'7OjCT8HrTfE6eNcVFz+A9732gP6ftGTByicXTV+wclnGguXyoh9fHwiCU05eumD5qidHDBs2olfs8bIkrVqp05y2aO3qBdkr'
    b'dYLfixMIDUYY9/jS5TBopC9YuWh5IE/TVi1fNBnK3/O7K3fwPX7V2rU9pFj33+RVUNoRjsdJGCQIQn+0N66FW78Pn7D8KVyW'
    b'JJi/D7deD560YEXCD8Cviz8ZRAlG6HcduPU6cAdW0HXgaavWLVp4HfivsvUxs+818Om/sF0XPinDel14+m9IWn+/HpauWXS9'
    b'/CP8evlPWr5owfXyPyEgPK6lj50RC3Ztu6SsWnjdegb4det5+tqURQvWfJ8OMct16E9Zhaz7ffi4pQ6Smf2+B09bunbt9fhq'
    b'zcJFaxII9n249Qfg938PPn3F9elPX4E1dD34pKXLrwtPWbVy0fXgegsE4cKP9Z8e5b/eX+9+svTJJdIP070WH0u5dPmirvL/'
    b'J3xdSfnp9B+VdT3Q/BPxg0rBT6U/PV2HRf5E/CmL1kv/l/xgv/q/4GN/W/N/aC+dm346fehvveTFf67PFSCpfnp9jnt8+f3/'
    b'l/wA/sifgn8d/bmXPmkK4AE8yML0F9END7Jqr/bu0pu/jx9kPfoL74b30jt74E9ftHzR6lVrpF71C3BkGV049Ybr6QYYpF83'
    b'PMgC15Yr2NTX5ifYpPTXp2c+9aa7Np+BYfr+a/MTgI/8j/zxY/bXskVPPb4KrM//r/ZbV/wfMx5/JP7iVeso6R8LR9J8ZPrU'
    b'aUoLHpBujMuYoQ1/AJd5mtx4prkxTl0YZ5w1M1N0vyh8d4VvwbOgmkPgVWkxQYToOHhMjjNmaLvttDi0WZsc+V1ujhkdSGuG'
    b'wUs1vGQPmc/t5ns36Wtl0v371uNsUe6jFGNB892nHvhOyTFvFPNOML+/eR885s/QYidjMK0yqbK/Iixw5bwS9Ho1j73919/u'
    b'nK/dsd3vVwveOi8ZbGlGeSJ3Cnzabnet9AjfGqu7Xn6hFnjzN4baIuV7+DQ8GSpOLTA+moeAWxYrB3FebplsIaKzcituFOhE'
    b'vVELXmq+6eu7v1PXwbcrGf8D7pnPD6F75gI8lZYEnCide4Sd0Cq2ob8RbxjI2wEEbQresyHF4LqmenJaa7O2o/OjgVEIQMNa'
    b'DX8RcMZLzFuErr7U1bgCZBa+Gvzpscxeh0GPkhewfnG1/VP0cIal37YV51dxtvUYruBKqxP35fVp/a0gpKv2T9O5vcbvdY0W'
    b'JLPuv7yA/stjuPZJPm71W9tZjle5GibFQlRrLTkRMToeeKt0GFk53r90/MSXvnCr5zAe0cM673RskB49GE7exzApVE0fOY2n'
    b'NeChqc567V/FUBU5TbhidaYch4e3OI/ZnC3yzXgKF+YHstedpdCIHO8E9GG6n6K1fBabgteWyKus7cuq4pVDoXh9iSA5KDV3'
    b'OySW8UiPxDZ1JzZLvg8Tyzlmy2mR74TEBn8vsX7qlFuoCrACMNlQ+Xe+MJqk5vZe1+1og8rQLxZbpvvFhgMGnh2HN1Qwb9dp'
    b'laK7Ar3EU/3s/dzOqxtxie4b2I50ECqeNPMKtao3jJyPUMZirLJn4gR95lS1nxTjNxe9SAtPUZBYj0Ir0kRofeAOIZZ27NIl'
    b'nlMzDu8GisZbSSqVzojsc6q9wVqb6D4q9Z1YOL3fqQLLmwZfKxUtDw82tR9TPCFVyWENsWp6KLsAbx+nwuOfUBVe5mxRnQ1L'
    b'bkQfK3o3r7loCJg55iAyc9xBZGYTc7byIrp3ajce7qyWXX1OEGYAEfSKt7g98h2qoh8JjRc1PaIW31hER0GfhC/rDJq8HaYW'
    b'39ENHKTktIaoxQ1AJruPWnwQfpeECiH6VG+vNnjhALbBzgPBJY0m5fJCltYi2i/Y3sRTHCFr0kJWqbrShz0eggc+t/K0ljyc'
    b'yT3KChHBN0HcX17ebAHE3ErvusdD2sRh5T2OwatJ108amrl5lH7EtzEuC/fgnABSIIBS5T6MEup9CUEVq3EoB/UTJU9Id9+z'
    b'CW+yOYCD88Oh8JY9aZkn84CRJocvXaB7fYaW+x7gB/EAwns20fGD5W6/NPjhVxA7pnQhtfTQDvHv5QdeBdClC6p5tC9MvxHo'
    b'jL7UvNl31e8PJO/gpbgmyHrWdmXtGNYxtP64ZqhfVmMO3YK3Udmi5Fv5GpPVY/u1Ub6djzPZNtHhPrRg0tdvbZiaafC9y6p9'
    b'5VZPr6OY2UmHdnsptvywUmz5WOVgKq2GegSkjphHO+De41smB1alIdHSJ5ByvPIysHBZJE0+tOCgaKsI3pQ1oeLgl6H65L7t'
    b'lDjh1GEqlLMeqqYNl38AV9Ocf4HzY5woxuW6APkUIJfa2CnEUlMA0MTtdWHBK7KcnwH/TsNzrur4FsxiliGMzhP1XruIk28d'
    b'rkv7R7HROK2vgD5jZtVDP8r14wC0LmFoBVNo3UVZAk0wuGufEdVNmOkDWqjehjNYObaDVnv1mtW/Wvs+5NDOfbil66S1lla4'
    b'DcKV6DXad8/TjTDQ1T8W9KmTf8BvD9GBN8DBQFp0iG7U8oj3eX/TR5cYSuluWg8m4wGaJtWJZ1HnVibc9x7iu/bSYZR4HmNm'
    b'H/h9j46ExxM18bx6VymFZuKtGlFpLRimYSQPgaNwlV6WISt0mlq0mxaUQT2egPGn2hW8acl3v3r43iIKUgt267Gc9WpxQkwx'
    b'XpiBZ9nW41HcehZF98weU4bKQTp2Wsx7Pri5kiYNY3jhdL3iJVbFNy3UZw3vxkX0wSUhFA14JMA2wBP6jWjQylZ/irXWVkbb'
    b'MS/wvDIkhSuYbq0JLInHdU0LiVFp0Qu7IG7vWoHRXt2du8AiNmttBq0l1eYU0czEuh6nLGfxGSbglid4tvlS1YZvYRjKxBGp'
    b'QgJlQ05jrfqVWkrjxmWeeENlYYrZo4XjMmSlBm/Xai3/2iLuO7K0HfmGKThw4UTJF5BOtXIEvvx0pyDb47mpx+JRWv6ZDHJf'
    b'5++DuBpJYGm7mX2vmFeJjDnewk7gTUWluMpOHx6Dy59LcysRHwdxJacURlO+NgbvlkjbPbRGuWpYd5Pb88yAsF7MzOxH9CEP'
    b'13qXN5oiWm1JsWIedmuWFEs7AtztPBTXjpXiPqqno3GlZ5JFX0z/dBxV/u9xe5IjjidF44r/IvxKMunbFq6GIkIOgYy4adIj'
    b'PWn1QEsH2pamj45gY6cqHY9nP6LkHIlYdzOADugjXoAbLl0gSQCyoSUQwOyHEvXIly5w+6HAfXowEPI0D4xre/Wz3fBccOVp'
    b'syA9g9sFxnG/nzQHkrih6oxHgAtjpnFnjWo/ptk5zpiDxuQFLWGer4/1qNVjrbW2g3jryq64rTy3E9ULJrdAwTDfecelG9X0'
    b'L3Ac7qd4BgYyjDwLeZlk1vOSolTGK36j6H685+Ly8uZblE/CA41ujijEa1nEPDpp8NFY3A4qWbjTNPQ9pfMOMb+INAJ9RSrd'
    b'6HbiC/dFae2yy6AWjUHuMkjmSyeHnNRvd/HNCk7COoML0QOTr1NhVMTpV9DGDwhCrIB3ezhb8URdXPRaGZyAjbt0khSIIURO'
    b'yTEJot1uAp7wRY5TLoeK7jXXrA7I0NrewPWBV94IbKQx4UqmGloynYXbRpOf69q3h8tPtCVHIK2yGH3FB61xptUjXbtR/O1J'
    b'G2Ol/tajgUPNcXPJR0QuG8n9e0twC9vgI3imaOIvaHqfFl/iKgY9kY8CWHl78BJDOp9PTY8PBL65hXZH0hWAfmkMqLkj9Vv/'
    b'8Hxc6Kxh+hmEUZvp5EEvD6B6JOjY2wgVF758rOLOAXtLOl4+uilzll4jwTsjq5gXp6F7iLPuayJjXZ0L5b7wTYuH7B9b34yE'
    b'fszntrRfrEq+7Z8V8Di3ezGznxH32c+0XwRpgr0g+baGxRxhdWqSEfgeL4zMRWnBLhRMv+1jfTTsvQIZpZyWvhtH8zn4bBmL'
    b'Msldiut/1UPw1OZyfanE3biSorSB9i5WiXk4u87diJG73tKJjbA5DEEpRq5ibLX4NrD0tKVQBbZ8jCW6PxeCUej42Ip1Jv2L'
    b'W/Rf0MZUD34nWvjb+GLrkGL0N8gBPAvNDxU8+/ARePP901qr6q+Febc0jYJuZYwaDz1NBi46jBNyyqGSR1HVksIOD4R8Qdhw'
    b'2ceJDLuovuiFKOreMCSgGh8qLGzqizhVIZ5mo7jvaKG5b8GU8MLCz3Ax1CcifZpsFfIpnQDfjiXkVD9q8voI/XjNdNWN5EC/'
    b'7TX0X/kbDv3+v+HQj6u9QVFu0Y/vDy2ks8jDrbXN/62vj8Zj+htp+VSiUdKAnZpovTDV5OBnoUIUDJU/tHoKt40+gqWO7pOo'
    b'dJig1J4DNiq1MrIfcKQURmf1QthwvJVTPYzlLdwW2glV4jkPRawtjL6pYPoEUwCmfCrqgAhWkWgrl+vU8UaDpyq5T8hcNd0I'
    b'v6GxzDtrZtdGBm0IlqoKV6fgVVVe9h47reUQp0gWdlrf04wXRSwF2GyrZ1732nrt078it339V91qoPX96p75o1BRDax5vpik'
    b'WTktzU5rtV0BaapURWsOj75N72ywHwXvG9lK9H5P9PCaBJVPwPpy0jWJZAYfopWeyjvDQwLLUIs7t9LYiL2+Tnu3kJZ7grz4'
    b'12Hgp/yYEFJWG3V7C3fuUZyw54Mb+hoL7Bcx4rMQEbflNZKhrr0PsXl+NMQGg/tja0KV/ZwwS+mIyO6vpsPHPwVQXvHSH6tf'
    b'lT/29dVXDu2xbqM84WLT4s9RfD0AVGewCzrN7MM9VcllRyORpV7bhSy1axcdEGD1kEy1qM+KjSOhkaMNYNmFw5DXlOi7qOY0'
    b'WWsNHTzNVGiOKjBbxucdlS/iLaSsXvuQkUTvadClIOFKxy6sykQwKaH+VH4KazOcNo+Qv2ECLVk+pu5ZijkvtWBt7UuMAM1E'
    b'TTGAumCz18h91D0OKlcd2svFL4Ltps1jWFvsgrrnBdwnU4E1+MI7fv9MnnbElkZxXD3ifInJDuuKU9EVZyHEWVZt5mnHZrk2'
    b'GCbi5rs9f+sRsQMjXijQI+pRrO/g/n2l9UXSHpvmWdvVCQnQSKdxOD6vTrAW2Our7GcF2yW5b5W9fnaB/XSV/czcAEVn0wTt'
    b'D0hPUIFLiGDj25Bv9Ivsr7bXO6QFkrUdN3mmrFlVbW+UVycIuOM+rU511pORcsy2Oy6EOG4CqWM1QFabUoBsV4fr1bPfxt1o'
    b'ofJRLFfOMWu7oQO0GFXBBgXlTVUaaG/eXgiDoej2mpFU2jGb46gpDonb7DXLTkYWJif8ssAOUqTUUIEJfLWZEmDVMEjUQMPQ'
    b'/ZLmt3FnuXSHK6dGkAZBSGVwUKu7dlDDc/br/PJedkHb9B1qQHgqc7WqhG2nE2PrtOXfBUpwRHvrUGD3ZR2k8doh3KGKu0Yo'
    b'lf7iPmelHvJ+Pu2l6yu6rT2UBO39PwPflZ/9s266WsmVgqJBzZ1/P2mCSk6rII1X/GHSw3hjbmaC+6x0t9WzrPV2PADkqOFk'
    b'YXR/YHvTQ9F95YhxvguusX0F6UYQf33ksxAhhSeOBnK+UqXG3yXFjpNqkolJV83/c7dq0pIVrZa8DFWsbcz1+x/Djc+4zTrJ'
    b'Ko0BKYtrOtSSWGyYc21/qQ7FAFQd0tqyDNqUXH3d5A10YbYhO7I6yUjmf5Kp9x3NeEOhdvo17G2fw3MqmVzaNldgAVizQpcF'
    b'2HFbdVTgUgrJxH8Vb0s1S+Z0Qxu2WZQxrve6sgDZTUR2C5LVxgNFvlGCptgAomwQLUpER0jiuA1o3w2CVn6uVLe5ZqvOVlVJ'
    b'f3cVGlPcAubNRBiF1CkG1TxxqLe8I8RWs+HBZe1mVdk95x8CH3V/luDfs3zwk0Y6qgZPh7lZVSwrPgHOyfNI/bIEsEQ/Wilk'
    b'+E90HeEe0AY//xNW+Vd/osPDae/NdoHuVjfSfVY4rml5ebrW8XfSGSiATlOnYY2ds55V0027/W2vF0a6Ls+V7Fb/Q88+iGOc'
    b'ZEpR/Bb5gu+pwvEG69HReVYdCpopQp9gHUpFSHmj0VBTkHcbEkzKvYIk5X2+MOWKTR6vn81uyLa5Hporj1LeFuik9gGcXtS3'
    b'uvLQ9qo6PsT1G0Osnm0pQh1v0F/17OYewZJ1qwHf/BFldscfaYVsJR9vxNK5kZloeGcfwgA6Ni+won81q9cX8jbmBg7Unod6'
    b'NivF4X+9XS26YkZLDTB2+98hs+VU2+tVCo7kgnK5D+jWOSYxJceMy1WtHlunWOy5VM/yOEaDmugvn/H1U0sRPVCWrqNwtGTM'
    b'Z2U6PIEDEpQDsbhvTbpbHKEk7hSENbfzWcPdZ+WbxH1bXyW/xLD32sQ5bFQoeRPKp4VZ/j7PoPNm1yk6DuCugeoLdDfJzXjZ'
    b'qCV3eCgeb+BTcUdnWOPf/oQn6nwOA1DV/2Lqtf+LAxAiOvE61xX6da5cjkYfA/oqVrSi1+Ib4EAvIrUgEoAsiYiZOQjRv2kT'
    b'Z36s34KRWYnQ4fBxWv/ITBwLkBfH0vHYlWL+K7qH5ZU5BGgU87fqgFj4X20JXCD7b4j3BQIAOvOC/pE5P6FNnNcojnhlPt4j'
    b'Ow+C96QTkW/WQZ+eiXfGzlwC2Z6ZGgfY/9BvMM1MHYUXzYoj+EKMFQ+xipdQrOPrbgXcz+D/fUD7TL9XNeq/4H+e0ReKXpDA'
    b'rfcBV5z2u1exK/3PqwHpFa0c3KUvvWzC26Q20eXYm4IuGy4e/gJZPezw3oCn6RD5HHGTppiHt3DYLrO0RlH5X/I5t/Dilw0o'
    b'6ZWddFZ61yWaCjofaWEunnzepD10FTftHMW71CH2feW/CZEW48WLy/HE8bJd+t2E82pQoGHjKbpjCqQb3RSif+Sv7rrYdthH'
    b'CD9EcPTCzkMPVj5egCuFizPyBd0Dq3i+t21UK3gFuWfbK8g9w1laDS+kHUmgthwV877Bs0cO0k0i7KSY9zl8kjcQp0I2rdZ9'
    b'TUOg3wytzvWjw3VdNN4feszvBbNkC0ZrfjMEq6WOl6ynasmXeldL/oauaqHx/c7vSL/Cix3Ra6f9RpT78S2YoyyheQGN3Khb'
    b'IDvX8C24kQp6T8cHOk/b6/DWmhaoVsjSPe8s0X15lbn+m/T6WoHXsBAS3is5k+oS3ywKXkKZPUCMx6t7T0HtFa/XL/p970B8'
    b'JG75FOOPo3sncHHwe2K8N3BxJnfpzm5g9nmvbNAjNfKS1XrSxwIX3vA8/dbh90A8TOB2U4/LghsB/ErAY35R7yDzXinQCR0R'
    b'4zEY/5Vn9XuElaKdXZRf3KZfCPqKRL/zPhZHfJaNnfmVF3S+wD5xhCqsTq9D7MA7dVZIqwl7+ZuPkBTe3Vn8qk7+xZf13+LX'
    b'9GQauu71RCnSSH5hINegk5sWNv/SR6j0bCnSh8Mb6Y4hS1rNtLCEv4SgSDOjSMtfjq7z6rUPiftPlf8Lr3AuDpS4GmVhV12c'
    b'CYie8sDVptjt30de9pmCjcRzIDXc+5ZbvbruI0zzLmq1KEx4Jt8FKNOwwnfrpYTk8dIfO0R6Vs9iDFbmXgjFO52V0uDMhP9U'
    b'gMsMxL69jNGVL+MotOZlGoXep8MfGtXnPi+Boeaui11zkK/RjbhKWaxuLzWqO74p0e2lKjxoYXuOftDBRe3wm/QGQHVHKKio'
    b'fA9G0aQggrVd2/km+nKIktwfidIVyDqtQMwBEFNL7CKahUSJECU9COnm7UmgTWvoUtZuzEGPeb0gbi+31rrbwT60tg95D5C1'
    b'EW/qIVL/ruzjYUldKd2NKZ3cEEhJ3W/Hgne+gTnUr27uo+6/v4QSJvyRiP/HDQEbZP/yEt0GadQau+NkYqSZPSKNx0i/3tBt'
    b'fzRqb/RENxUqt+OcU2ghaIX7t0NM0JeARm4PGtOQxr0BGuTZ0wkteQOngRvVYtw3qn34hl5c0O0zpb5gLiqe8HItlFUVKvEh'
    b'aLx+aY0dEavuWL6DTFKfFekrHrB2vgT7pMDuw9qsflq3tBuVqwZxRwXeMKjtpsMx1kXRvW91aPd8qX0FwEys1vgurnhsh16/'
    b'eLpGg/bM0zozOOu0P+3GbT/xwSZcsgOPR2oVt5Izmnho6tPB5n56N25ex8NH8ILor3C9Np1CUlZC5reUkCAwsB3shwpx42mj'
    b'6vyKHL4XkUpfolKH7pRjenrqqHKoB8CzQTLH8ByXWzEv9npblajgTizcSCzmHSBfKfGYgs2CrYsJai5UwXATxIg8bDLyGIBl'
    b'ur+2BCe5/dJiLh+CgeIxJeeIoO7/UwlOObMK5VPxUXkS37ON9ryJ+z3MiYeSTDHCIKROMYMoAaNYihP3G2xe+QbXUxNxW4PT'
    b'W/6pSZUGDvRF+e3e3HJcXu+r04lSPYJNdkyL/01PRlryd2gEv71Oyakzfe88Ev3ac3SsmoJXkUdUuZDXDD5jVaLJwIvM1D0V'
    b'ut8JL6v88grdJKgvMkB/TcbXgelD1C7G7qTzj3bStu4YsseQ75gTL0phciN/ELf8hR/ApHxWnrsXHanvowTB6+TUjFal80Zx'
    b'syewu3SwtZ29gSgHjLr3GQ8OC8y/nPsKOS5KTsPNpLmluJeNHcI9o42W8k+icQepp3sz6ZHgZlLr0Qgv45TqaRbemyJerqV8'
    b'fQNtLrXWwhjeeukSO8WqsB5btKWl+jbSiThkH9qDCU6hu0WLPV0bSIOUqnCWsyyVhInu9tR3wqX/res8jZAuqPrMFe2OPTjj'
    b'FJI9NLAjMa0RGbSB59Fu78RLew/o+xEb2DaC+Iy07wyy1W8v8mpwB+JrgR2IqI2m+m5Fd8PtOrR7B+Iu+ForMYL6litfm5Sr'
    b'4dkLXzPI83VM1Vg1RiGkX4n785JewPwUI5uiTgLaF9WxfmoTVSS8DeTFHZH68NGqXdqFOUK3ufbOfuA9sn+bH7ka3EIYrKSa'
    b'vdf6/P2/ReYJ/x0xTyzDK3JbsCNj/1RLfo0CbnK2buRJfXQHfL31qPUsnaajqfmx22hykZTT7RXKlRtA0uRVSENxrlS+l84p'
    b'YM5GMuw1fbN7C3c2aB3raOtekq9Kn1SN6kObh3Vz6nlJN6fEvM4wajHWoZX8BYVoXSirkJ1q4ou4GzXtwF3Y2K+Ur02qVopu'
    b'0rVnEH2dWThuKU39QCYMhe6ou2Ol2xn9qkqXVcaq0TYNGGScItDQKidQLHSHS3cx+lUVdD0fQB81HsjV9jruYm7BCBxTVg9O'
    b'xiNE/JHi5r/qK396X/QjbkoII2VoS+CyH3HTYACczkEFLB8tnMXcfhGVisbT9kbXMTMWdTF05dMrWs/lNJ5ecVEesEzB9MyF'
    b'aY2G+oJnw28xB3pni7qFfH99z+tnm4h5R4y465qcUZfxziAtyxfYpPu6UT8VxtmofQmV3Pw7I4raulDRXYRxqKjQLErnIikC'
    b'69H9sdB1nVGJC5nhERnHIWpJYDbhdfxKRd9vGVafwIpN/QWhtA+59EvJ5lXMAKlWLP31FXygkK4OUtyyg45c8Em0OU0teYn8'
    b'Zw0Qpp2SsL0bBFYl9SMebtCKcYsaVL67HQ/gaGGtWi7uituDCasZg8B+TjnFijG1g7fpJ5ekVDBKF0+ABEmtMcXYXz/+cXs7'
    b'lP5TtDU6n5Rj9FCE/w4q8QDa0s1P4fKBo0rnYjGPLqHqXCjfjhmSzK49yDCGZjwtxbUH+cLQjHN+6vgXQPVROgzZdjwSrn7M'
    b'ISr62sGc5tjZ5RStBnQiksP6OPE8fPr+QVQjdDY0+OZXEasZfDPU8SoSixmjfAsllFKsfkZvrAxL4XtQHc8xHJ74rXTK0s28'
    b'GBESVbMud56l2lgT7uuLDu3UQPG7Clv0b6iEHTgcjy+gfc90eRUhqZMrCnRiASKispJsoQbNmIOnJWj9goXYtQH5DsZWpTNE'
    b'ioTRY08rhPmGsIpyzWQ9Wn7eqICxisGRYspxVoyhSodxXUh3q3zTT28VvJSaqieQwVW4ib6dan+F6N7agxfx+FJtz5oA39xB'
    b'R3sOorbVtJ1rcCTALwB6B+J48GZgu+vraI3uidaZADXj13TRtpUam2B6h9Zufo22MQJO5y66nzDmb0GAAqM7DY7NOHmhjt+K'
    b'rTBB6VyJW/mxdAf60miWeOmCXlrfQE5FPBDWDacid7XEyS+goP0wc+O3KY1XpIFK56/lcUoNqqNYDmlI879wfO5cLt2kp8GJ'
    b'QnmjEbSTCK9SE6ITo+6+4xJQe4fw18iRpDQ0v45KyCa8fxOPBpByO5/D9ZomRkLFJ+d24iIPeQgvxm9x357P+2K3UR812D6U'
    b'QtXxhgIFIb7JuTgnI8hRAWnk2ht6F7HtyNxOXA0n3xMI4DkwnKrJ4b9kFpZuZOkmX5S6KYuSD8keyBShFyfeCQ3ts5Ba3TIN'
    b'YNpgPD2R5q99wCc9tSctDdcIVjnh6binUEBFp5J5lcuD1w0RLZsGIZO6UB/kW8kWSbIwR7QYFdp8XHcWbUWNS/dYWA7G0vvM'
    b'/EO6WVtopu85nfD+Zhy9W34Xr/++HqP//o9Rx7mg3w47Eyz6TMTfaiF45gWkE63jgHUZ9TSu3FkL1uRMMPszzyDmcD0UjPmo'
    b'2Wbd3M1Ey74wQQ/4AAIcFv0O18wPMO1BegC6ZSahm+pdCDgCH6F0zXvltbdla8O2YhXdv5Vct3NoqvhVnFHd/jJOFV9ZClqV'
    b'G1/lWdazDq7iq+p+DTHO8e2IWf6lMUn791K8QJjgYlTewziZOlO5MlL+QKWJ5yUJeLhHyfxx6GUh+uqWWPjQ1BycV+h1eytN'
    b'KrJycnyz59H9s/15ch6ittGhFh/AoaVppd4ZX6UDo0YHdSrs4cXHEKFyZeCcJikHamWzPrbqDs/lPS/Se6zrIr0cU/AiPXGf'
    b'V34gcJfey+OCd+l5ML8fb9Dv0pPMeGVeQQn61XyR4j56KQhcoqcVlGC+tKZzfv/1+HKGdqAIjfa3i2jxGO1cB5nv1arwhuWO'
    b'0GceR/eZnuXNdZjlqQB4rl53B4C+APl+hFWqeEd7AwiZ0C/1uYV6drpriWsTGZ045wFRkl9qUJ+bD+9Z0RnaLRt6VLmenWGU'
    b'nfuK9OPJ1Zdw0pudzm1JR3agRtYbcAc2oDZmSfAYDxzI8hNq7jSo78ROzcIVGcQBPPRh7GtyH+VpY5iv78O4hkY2wccz62J8'
    b'maAzTYd3QZ6Cd2vLqcrTZoM8PkOLycF7LHfRfPsp4CV8cwRvK9dXFWynuX68s3x6XDRXMWMZnJL0ezMnKJUWPAElt7cLEffl'
    b'j38O2WgKPLVQvJFbttDW+bDW5tsMGX4vH8iqlSNm0DbCwYAKmGCBQxDJCPvQofm3IIm+SMKzGDJxAedcGn2xeDrFRepazX/4'
    b'Vje0tLOIW/3/Orv2gCjOaz/AriyGOIsx1Rg13Gobc5OIqGndKPJyASMblpf4AM0Cu7K67NLdHZBWGmB2JcNk1WrzsklqH7dN'
    b'mz5ImrZobORhFRPboqGRqI009bZD4N6SaCLGNHvPOd/ssmtIbts/dnbm+775HmfOd77HOd/vXNzN7ANaRpF20nXlEVsUHQMB'
    b'InOvMmIjegpTW3qT/3M++gmI1AGtK1ZEKnvP7hAAwBUlzYYuN71LpN51gea6P82PkU1XoCKDylqbiic2k5a886AtDCIFl4aK'
    b'DVuG280TrjPvpLyX4nU0mbwfD9FKAATsDETzf2wAH4FagUFyqHsBndK+YsWPQTEs+ISWO9EVo1pL+S9BkDBdvBYn3Cxv1tw9'
    b'r+U6egyvv1OmtyXTDAmyp3Iko06m5JKQqLY5iFi+PquKvZd4SEW1uwfqfoIc/MJCi+u+Hpt6phOHyBPk6Pc+ukM3ywa6Q81O'
    b'Gt2h4gaB5AznvEvkafLKbwTyYqQjlBHidtx2whfA+wxk5by4Ez7KJBNPrEt9I68GHsPIgKZVUh0Q4xo0YLwi+cfIxy8Gbour'
    b'wWabg7+8QAQh+lGjJlzt6hniQs+jyBjHH8W9upbRBbhGCgxcIye726vhrY6xMWccMJb/AgTWoJ7RHGjLQG+ewTfy0nBJyreh'
    b'0U7Af+m6mkDyD0JaSMaxZPJ+NNWWjgfa3sYJ8mP9GBvcj1bcIUS7wJ7/xQ04iio0B89IPYGcoJr7SZp1s9d438vscEZAfEgT'
    b'i1bWFCydWO8PImpb6pmRzIB/9B9QQBnk4sfIsuB+c9AZJ9MDzf3PylRDm6wx2wy+UkwuaLMM77n/RrLK8J4AEsFbYpNZnA0e'
    b'ZmfZxPFyIaPlQ4IYWW4Tj1AcLBIZabZxNYgCui12G7ctHo9AZ0ATd77njMP9nAS4T77sjBuZAZ1cJvq29GbooAGCLtyzVAwM'
    b'6ABflDF+iUy2KyhF9XIT9LFRGdVaqMI9XamqcL9oU1W4iF3Z5Z0e0uImtDycDB87vf425GLR/NMlMVITHoQx6jdtZizNDFx6'
    b'EkOFvtCOhf6mncY1KI9hbyg2VhQUethK01X8ZDjZammkEvg2snFk5fL+3fSwkirhZM515acwhVJrwz6sQA7M6pzZmz/gP48b'
    b'/GNaZaM/zhAn3A+z6jKNlD1DjpeK50jZs+RcNPqTp8jrIHShVHyPnAMBi+V4SpYvFZspRcnITMRxgTo3IdjmJq2+IDWG2qli'
    b'CBJ1+w5nXOjhpP9GkumUs0PBIBM7fYfr5r4cDj8aEd51+0T4DyPCkyt/Hg7fEw5XbY9sEpLSjZYvowspDVL+lDLbwmg5pDir'
    b'UdCMIS3zYibI51tBjsbH5NyFhpxE3o+hhlfGCeEQJWEg14yHQ3JL7oab3u6RWKlCkd40PHsF4jzr0spKS0sbCrZ3J6pOPMyo'
    b'WxpSfXigBF6Kn6N5lKmhkmq4ZtQSmSlNMqShLZgxqWOUDvQoUusVhjsqo72b1In1kPaOsUjDLozkWyWGb4dmj4rBNAqLY6gg'
    b'LHg5WbN3+xmYIF2SM3S0KL4kNzOPy4MTtTjjXRh44EpgGXD3gGy6tGKaZxZIxM0aKVEvles1cr1O8up1cunAyEBMv1xxSRYu'
    b'wGo0CLOuWVIdTcsfQbjLijFJHGPqGtMpBCRCwwUTWkNoO4p+zkVA16B3HeBspbcNP9Ef4Kr4tuBXUc5Xkl3ZnFAXusVADRZu'
    b'2iS9h3tPN/+B2ZhFGoU1US5SG46CTTrl/i3MpqpX21H3NY7QggYVkeWbruYr9XqXiX83q5nfJa+Srhke1HjnykkM6f4Hv1eR'
    b'7gWtNFM8oRG7NSNvSV/XRDuYLlZiqehpbWEZkUgygjR0V5SOzaqA0FYyAXGFoeenhVq3TDbj5OLelh6E+DScFeaLnd8ksM/p'
    b'J5rxhulTk5qfZGSlf/IQ1LH5RzTlS9y4aROSVXHsCga1vl0TO7owQ1oof1kynpLG5Yc18nqdJAzKdYlynl4SBtDfxMEEYOWG'
    b'REnoN7wlbG1JL8kpThW2tDysKSkqKhHWGUwDQiHu051RcixsTn0F3qAaw3CRgOcW5pKN/Czefw5jcnWBvGDLNRjf7uDb+jCk'
    b'YlA6bW7p5TrgO7w+/EsssGyW4XXBrpZmgdKKSzJLeP83EmjDCwp78yFWWFtC1MmIHVS2HsuuhdsVZTreX52AK+H28pmJzder'
    b'62NTzz/ytB7tcbPED28SlGEjRBsq+nk/WjyzEnk/Tjig1Mw1Jij1LBcqteohNj3ifXxC2E33FN4fg8Vu0cmv4OZty3U6t9I2'
    b'qiPkN98l+Dc8iyifvG8QvSTQPchSq2w8NWG6ruHCh7n4hc36p9GdwtV36UhX6QDqZ9uNA6TnuNiRTGdZ/iRer6qfxs764KmY'
    b'sNk74nVK14roVADqNCFS3r08pN32n+cf6ykK9g/no2uGMr3hnJCsEjoZm5y1Jl+YiaiXHypa6EbDX8Dqv863rtBOkKeNkWd1'
    b'qWkD75+tVckjmfqVzC2hncH/iQ9TKFY2AX0vxNOJBIw7DbcrcuHb9MHNB1lNOt6HRisiocG/BHfAVrz4PL4gDEh9d42J43P4'
    b'Pd+KR4t0qNm7ivUHsAgZbo+niVnS8LeBeC0fl2Q+uJb3fTle/Z45MRMVXoKCsEHT8nFxWaZZmA+ZsO3ffZsZG2VgUWU6aS/2'
    b'sOEl8ZhdnjEzX5jHyLdFp2zdjIsaZoM5ow8Ik0ip1hWsyRaaIEEg++NA8UVxPIZ/vAudwz+OsNQJ4vUC3v/2lBADfV4tr39K'
    b'FNt2TyEDX4z51ZRIAO/nprDjmyVoTsX7nmIZbeOKtebn62HtMNw2hRHLP28K1qaooBgYdjpLxpr484rQF9mEwZGYyrGhvtnL'
    b'+1dhZIEOW+f+L2jdIsz4HO83xU1QMTOOfSMYznlfF7L6hyVrTEbe/1IsfanAukTDaWAIROds0Ikf6wSvnJso9fC/Hux+Ry+9'
    b'kfAWiGwgjf+0ljksOQn/P/ooiJORV7QRdb5eHqrzD7WfrPPNC5jvF387REoHqtmRVqXzNah2Q4gZlV+Xh3b2q7RhTozj/aX4'
    b'0pg4dB1GZ0T7LMJ3dyKRRDyNh7XNTdzeVR3TL4kof+FxmiQuViHklhHk/TfpSmMsjWU42xlUSkE6DKM1htjUHyt8FfNJDUJO'
    b'kuhQq3grFvNyHb1XE8OQc80amW1ED0ilQ2i7dIEGYViAn8IhEs9nNV9ghgtGiE/a72VHq+Qd7F/cySBGeT8sirnhJwhb8h+4'
    b'T7hRPQzhXYxlPwX0kOU8KnslgRzSQUhxtXqyjfhKPQ2H5yiYXYyMOXiNmMF6JKiIlR+5D/1DzUTKoIKM0QQpNLyPNHvxvP/v'
    b'yAP7UfNxCE9ADx+P/edbWxPZ2qcZ6bDBB9UGo7GR8uom0lOKz9GHwfY/AZ/nJyqha3+LW/r9MbzfFsdCDmD6c6RrUmZi9yXG'
    b'/jCnKDNXcIQZr3VjiPEWxU2IL96PNm8nWptVxDMYw8TDj+K2t9TqY5DjUusjNCm8GsuKa4MJ+PA7sdSHfFIsE0m+Wlh2Bcp0'
    b'KE5RexjqVzge4BiXVbCe96fEhsXpKeW9DaEB59nYyAFnL6oTvq6DAnepefubSLF4CoSBdxYTpNsZzcUuDXaWiliqOOZVFMuE'
    b'hi8NydU0IN9xtTfD3/EM70uFgBU5elaLD3ozvLd9kLNT571FflxhgyBhJCtHfwbLu8N/0XkwOjkyGoEQlIOoB73Y/febxL/F'
    b'Q7KpnttsV3N2dsV4k8IJAwVTlUaWC4+5NMVG5jKdDrhD9NVeDibH3nmQbMYhVLt5tIc+h4lCSZVlaqrmGEo189BtLNWsqFTT'
    b'EDTzfOPnxKCmIbISc5UrP2Xvc3N43/3Y3Q//Zfah2Yg0oIfb2w/NYdndHpXd0Z+i/IfUL9O5tBw9zAfPSW92K0ndb+uki+JQ'
    b'zOnhlrfpxPuuBdg7BsU/67uVWHEIjyO0/A23t7zao10UlfCqbBr8As/lVSb0S+e639Em9MG7kIIeR+K735nS8hdEqoBQDYYm'
    b'DCaMSzk7QRzlJA/vwioJg1KePvB41qkXNDhgwixuh0aCWVzToLQ8tC/ytuHcMDrfomGwqCAfxPbJcTKEgJF+3cFgcGQVE5xf'
    b'L1M3TxaF+F9YILfOYQuR2TBsC7fKBSgulMZn4C0dcN/wqx/QphdzUhWxeVahg0V0cUCc+/sXNOoc+w7IfvMWZMNBUk5NdLI+'
    b'Wp4EXsRziYcWUu/CHiddDbxIHjhaH6Uwsg9uHaPrKF11FPsR3Y/TdQ6FHCPZcPn51JPSVamdDBXa6bRiO4lBOlsqtdPRz/b1'
    b'dC2n60N0pXOj7YRd3k7Y5e2P0JUsCNubw84ZqEtcfh73/AZJ871t44TmO2K/XBpnO+bjX8Udc+5rtD1ZLq/XoAQ0HZHTpYou'
    b'6bJk7FSeLcIV5zHt3ipfTFDoDApdZbLpCNrfo78k5Z5NOImgU55/JHl3LPW8cngdmVzKpS+hjOsEOUrK4F2obuJLdiUztcPu'
    b'oafxVA2/qI9v3UHvIiJHCvy24sJkiwbNWfFuOQha4SV80sjGI/KTH8WwERvBJgwH8In3dyKp++5uRV4Vx6v5th/S3PWP/MJj'
    b'l/nyfaomoTWZDs+8BrftTNGx4Qz8oNwNJ0HKqyZx+t2X2I56vTVg7ANySKVdWIWDcGn6PhrpPQcX60/QNrJD2fJXVBcY+9Ai'
    b'xnQEjR87+KRWDc1CBuWmCxCCSfX4kh5f1wsHpRdRVSIdRuXKyH049EDzkn7MdCxJ32W6mqQDTC+TdJjpWJL2Mf1K0ouz1HAy'
    b'YSL6NtH7c9T3k9X3F6jp7lHfY4oWPfAKx0Jal2EOrcjsEhESvTdIr93VK8LqRIffN/OhMP+gSiO07YOL2M4duJI8toNONoVW'
    b'kmT3qdjNbMNiUPlNMTu91Bto6Ur6cwy6YzrvXRg+qjzP8AssVvic1Kf4StDw524R65aGmwRobqzHQy6DsICU3sWl+cTOaqDp'
    b'Aoi5cWXoUjAY/MUyspIqg6QTG5XhbTGeKno7XAsDJp04OguyzUTuWqOTDezTIwvo9w+xwR5YoBBZgnQp/MI+vkRODusrFp3m'
    b'aXhV/AWqpgLfvMJYWlbgP9CBxppa/ZU/cPJRPRkGXmBarSS0p92MXCaPMktSeUw1EsX5hzyOb3+7ma2gTQqrSpJxNGAcghW9'
    b'WS74KPhGwIjKzgt432+4KFwKWMc2TNjHL2gg/79wNUumceXPD6rL+S8VscrqZNM47ab/rD8Y3LiJtgXaM+fiq8P1+Or7cPV1'
    b'edPlQl1HDCz0vyQXrYQ/7JXiR0iORVnLvzpHmA3PD6xM7aKZCvbgA138om7e2BPhHJARfx9l+2x9iPhzIGc5Rm7UwEoSGWTV'
    b'g7i9NyAd14498BxXVBYUBkk4w0cfUx4uJF8eZE7pc5MRCgprnA6qLATTu40MeUAaQzMSZRW0VDyKG0YcVH4P+nCBGeU9KwoS'
    b'hTuBu/Z8kw4hVDVgC9peYqTG2Z2+rVN9uCQeZVPVxrvbltOku49ZzRJPqPa0KC76Qray+CHJOh+tlStOk51s+av8wtOqGTP8'
    b'ynvw5S6VjRDMQFQtf7tVFARRUSNHR0rlPSvZTHjtXX1svzNroiy02N0sq5bLKK5kli1yGHEZco5e5p6JDhwNmC4EvhX3JOm5'
    b'Zu3niluOIxaDZBoI4sFx4DEGqmAuhP4afANG9Lan1alJBIvhJz3qxU/6GlqqjOoROlmYhZvMTTNo35b8BRn16HOsMp/mxb04'
    b'Cowp30APZIgCMSo1zZCbxiRhVkBcfOQHHKpQShWpKVEq1alH/sKA0cVU1pb/v6wP1kaW9YXJyjJ/5zPKUt71oELjfU9QPd9F'
    b'+NEH14bxo/cu+z1H8NHoAAmY8DHmUCfwxHeewgPcytxC9TDM5ynU9xT6Py1kvreeQD2udBz63VUzpoIqsjn+sw+i8ot/rMd/'
    b'XjrBTMgy/EHvSnWB2XaQUIzavk94Rzec7t7FDsLxv3ri+6pvn0ElrScKhVpVjcmCrlhJwPb13gpX5dUHqFTfCBmDyTm02H8L'
    b'F2t0LFq6ppjNoQUrwouE3DGNmUIrkhfIVjWRE+4MdIQtxIBlrl7+MVwPkD1V6zjayrSiWcnILYYnMUzYCd/MQBHCV+A29WT3'
    b'UGwaYvg03CpX6F8fEbt1jzwdizlmiNeShUsypc1geYnjs71acTxH+BL/q1Y0y1ipaUhoPkxmQ/W3BA5EVuTi5R+PaHzM2UlM'
    b'HkzObo6cDCqcG+c9OjfNexYgXwFHwDAFS8HLyvNryNYcZ5VcH4MHHxSvxUmm/vYn8wkap/l6TEMOaqVLh5RC9Ips6p/QVks9'
    b'V8/ML1V8572xqV0J/YHdqK1mZ/bQdBD62QyU4EpFBXnKROSHQQRNbxrQmnM7abM0NMgRY67/CjJm+VcYYy4HrpwKFQyU9qWe'
    b'l44rZxAbpA0PIkKnfwIPSUg4j0oqPcJQst58fWi+8ZTXzRAmAo+Tg3Djse2982L6ZNMxc/CMeD2u4XZEVHoz8HjHa/NjXldg'
    b'zWAOCsdkky54ZuReyHf1M8f4FOMR93+g7j75GWZuMKMosKv57Hz1PBVLDpLkWGAXczCbLV6H1WE9njkznqImQb7wBaS+1DPD'
    b'5Pq5jxhr+C24FzxW99Ili6odDi7X6s30NDqr1lob8eyqFQPK7M5qV0NJjdtqqTa7XVVWj2dNNbfa4rWUF4cR30rstdZir6uu'
    b'3Or0Wt2LGiz1n5qi1ureaqUUDXZnbS2VC/FOq0OtBIK85tsr3RZ3YyZndlgai12CszqTm8CXK7HW1rncFkeuw+6tqvlUFDov'
    b'Qf8xkHJCAnRux1Z5JoP7/fQIq8VdVZNSKFjdjZPFP2jx2l3OlGxLHf5PihRtt7o/Kz7bYfF4PisBKyKzymuvt35aAZ8eS9l/'
    b'ejQ2XPislufZnd7Jos1ua/2ktUXszk+Gc+usNfYqxyT4xgyhUYU3vhF1/ROI6wjVbnFWV7p25AmVE9GZayKSQgmTUqLG5fJE'
    b'VmBSYjKmmRRCfM3kQOqITeuZKD7bVVsLNYwC08VPFBVgrK3zNkaFlDot9Ra7w1IJNIoMz3M1cEUIbBkZCD2pajuXKzjz7RCT'
    b'ZfF6Hda80tUp8Mu3NEJZmQ5HY4nVUksw0dkup9didwIbRgVzRqe1drJU0eEcXT3haCjAJXhBFHitVV6XO+WG6JQSV10KPkF3'
    b'TGE1YzyWzZwGpBRXudzWrK2cw2rzpligQqwUN+KJplixaBbAuINw+ddUQ2b2CIJRKPG9szEa0T8qBcPzL3BOGmqzRQevtlqw'
    b'l6DYiwrPnDQ0y+X13JgxhUG2N7oTCOUQ7uSYMPyQb6mE1iKUKGKDM3xQO3D6anstB4KYKxbq6hyNa6pY78i016IoJXaDf/jg'
    b'oVuG+I1JBK+ryFrlqkeRpUZmO5Bh8pAv81yCmytdU1BnqQKSArfWuZxAXs7qsNfanSRrKjiPUOe21lqqGiu4rW4Leqmo4Crt'
    b'W7dUujyeCq7WUr1lq6XWCreQzu6xO7fCnRMz8FqrK7hNltpaVzK3yQs85EnmUu+DoGq7zWavEhzexmTOavFAfjUWN6Stttos'
    b'EAopal3V1mT0p1Bv9eDLUG34qwRawZ8T2A2Ki2YAK+KHR38shwNp94lkS6KDkMM/kS6bHDXckB/QMjoEvlL1ZKlqgXJVN5RC'
    b'nfwGJxSshsVWB/QeazWn1iT8vAG+DuHY5tgdDrU1eBuqMQsKM48aPDF8AA3DDyiizegtAGUy3YTqghzJ+Ike81FwTUSyUkOP'
    b'oZIRTB1qYjXuyOQmxvUcVz1jPLpmOqvVwlNYqKfG6ggN7MV5MJ0wW7w1OW5X7ZrV+XaPtyxiVM8GhnJbshzAnW4XJHBCN7A4'
    b'yCdKxHM+ckdkQCawWlQCbAt+8qhUq8PcF5W53Sl4o7PDrpl6Y8ASCsiDGZDqpCXiMSILFnJDUSxwItuJ5yUc0NcLfceDIyFx'
    b'ThEkKCD6eSJoTOKCK64C6elYZ7c2pHjoNixyw5I1/IbJhXkgLVPQU81WN06hUozVdhTYERlDgmKHvZoNtBGBZqu7CmXCv1Jm'
    b'jt3qqC6wYeIQfvAmbPC9Npe7toL8o+jit2+LwpfmCrh8Losr4oxcJrcWrkXcFnoyQ3gmtwGecijNaor7BD71P/E+PhVypXAt'
    b'5kpwTXdz4k1T46douThtvC4hkYuJnTL1ppun/cv4yTAt/rf959TS57m3Eij9mVn8M+//O/5/wvW/4eW7b3h/8WJP8s7kxYsX'
    b'Jxsn9ZMROSXBWWrkM847o8Wrw8IGxMVhAYXHWaLLW7Q48hkWMA9H16g5d+rZ+Ss5ri8LHtI5Lhn+m9Nd08X79/S8n8ZxB9PL'
    b'9/Ss+t2pU5CmNRuej/7u1E+OLl26H9NmlO/JWlXUOW8Vxz2azTV/d/XvTuWnLV3qgbgz2TbbX+G9xHRzYGaazfbF9NHCzrTe'
    b'92vSO+dp0yHvVef5kxnH36pK3zd1SnrXvpZ0RGtdunRp+h3+7enLmr+8Au6Pwv1Rw0t5ab9N7kqfevZ7aVB9qH9zFpQDZTbD'
    b'ryujtLQU/jMy4Pm3o4XLoZzlaVDftLPfq4M892ZCHIb9xjU97n5In/5/wV0L5Q=='
))

PREVIOUS_ENTRIES[PREVIOUS_SUPPLY_AURA_SHA256] = ENTRIES

# Generated from sandbox_client.c by build_blob() with GCC 14.2.0.
ENTRIES = {
    'sandbox_controls_page': 0x4b2a387,
    'sandbox_battle_fov': 0x4b2a04c,
    'sandbox_marker_visible': 0x4b2a084,
    'sandbox_zoom_changed': 0x4b2a573,
    'sandbox_particle_update_queue': 0x4b28faf,
    'sandbox_tracer_update': 0x4b28c08,
    'sandbox_tracer_position': 0x4b28c7d,
    'sandbox_scene_shader_clock': 0x4b2902d,
    'sandbox_load_keyboard': 0x4b287e9,
    'sandbox_save_keyboard': 0x4b2882e,
    'boss_stock_panel': 0x4b244d4,
    'boss_screen_root': 0x4b2447a,
    'sandbox_boss_menu_open': 0x4b22300,
    'sandbox_keep_replay_markers': 0x4b2064c,
    'sandbox_graphics_page': 0x4b21015,
    'sandbox_blur_material': 0x4b2a0dc,
    'sandbox_scene_graded_blit': 0x4b2a31b,
    'sandbox_scene_blit': 0x4b2a2af,
    'sandbox_refresh_score': 0x4b201be,
    'sandbox_message': 0x4b290bc,
    'sandbox_reset': 0x4b29b45,
    'sandbox_frame': 0x4b202c2,
    'sandbox_compute_marker': 0x4b29eb4,
    'sandbox_draw': 0x4b206ae,
    'sandbox_mouse_hook': 0x4b1ea0c,
    'sandbox_binding_menu': 0x4b28907,
    'sandbox_binding_caption': 0x4b2000d,
    'sandbox_binding_name': 0x4b1fb5b,
    'sandbox_set_binding': 0x4b2009e,
    'sandbox_reset_bindings': 0x4b20048,
    'sandbox_controls_version': 0x4b288ac,
    'sandbox_migrate_controls': 0x4b2885d,
    'sandbox_minimap_extent': 0x4b255b7,
    'sandbox_scene_particles': 0x4b28dc6,
    'sandbox_open_replay_folder': 0x4b28a76,
    'sandbox_scene_animation': 0x4b28d66,
    'sandbox_scene_wind': 0x4b28d7e,
    'sandbox_scene_wave': 0x4b28d96,
    'sandbox_scene_trees': 0x4b28dae,
    'sandbox_notice_attach': 0x4b2023d,
    'sandbox_notice_detach': 0x4b2027c,
    'sandbox_project_markers': 0x4b204ee,
    'sandbox_gun_marker': 0x4b29c6e,
    'sandbox_blur_slider': 0x4b210f8,
    'sandbox_training_roster_added': 0x4b24420,
    'room_header_description': 0x4b20cb9,
    'room_load_description': 0x4b20b35,
    'room_get_description': 0x4b20e37,
    'sandbox_move': 0x4b2036f,
    'sandbox_stop': 0x4b20478,
    'sandbox_start_healing_aura': 0x4b2a6f5,
    'sandbox_start_supply_aura': 0x4b2a6fe,
    'sandbox_zoom_migration': 0x4b25594,
    'sandbox_particle_lifetime': 0x4b25500,
    'sandbox_spread_ring': 0x4b25536,
    'sandbox_setup_reply': 0x4b25552,
}
BLOB = zlib.decompress(base64.b64decode(
    b'eNrsvX14FEXyOD6bbMgmLMxGI8YTJWo8A+KRVU5ZwTOQLInCaiAshNcTJchLeJHMEHyJJEw2pNMMxxlefAHfTznlTk4QAkHd'
    b'vJgERV0gBwHiGTXixI0aiBdCUPZbVTObF0TPz++P31/meTI7U1NdXV1dXV3d012tCfCXcVPY1/8yV04IyNaAbNG0QCCQpn0X'
    b'KwhKlXVq8/xdZ8+52ZfprDJs3cJrTAGfxytZ1ZLEP78qsPLpMwOf273TZ1a6xSne/ApbzjUm9uWUdDXXwipVp6a02MQopxa4'
    b'LS1wSLQ5NVYvRoWqmR3T/wwpAJF9PDkdCC8Q5uUBHwtCFwgLTPPgLm9iYF3iqcWhSkdANtu9fjurtnuZs1V1ti4Q0oDJKZMD'
    b'JesBgdXATWzb4lBPQDrKnRaHs1Vc7xV3edXM76fPMnKZrD1+gyDkVzO4pue31EMGzJMApQxLqL3OxDYMhVumDserJx6unv3S'
    b'8tIwwLLvZ2veewzh49/LS1Q6RPkbtbDleUFQnxWeRyJx8E591CLuCuUb6F5dgVfze2ZIncYpE+1SIozkp4HoLrd7899GrPQx'
    b'4+zAq/7GH5bkOCfvVt+xAF37iRpPMgBNQERNCWdbRhCFWCRdOD4RMt4yCiFbEgk+EK7irkFcxXLwDZinmnSLwZwnA66Bt/Be'
    b'yzgfCChvI0CYKv1p4YkY1YOUgU8kYarkSTbRFqq0xPD0aJYcZ2OT4qLFKHOcQZlko5MK+Dixk+KokQvUZ20okqRwI0udRXov'
    b'7rrFYMgzD0kQIfXxW6ZoB35EXhAoTBM970BJazyp+ASSK70LHpXzkVI/+yHlvFkde7e4qWKwj3nGAwLogScNfms8k+AaQZh9'
    b'ZWsNvUyHR39/5bx1eYQ69jI9gfI2CliQ4vj6/2JdqmMCSkduzmU8+b95UKU5VrZhPMkRqS5sB6Gk6kLBApiq+VgQSh8UyuSf'
    b'FcqUgC/JsQULL3oiMIseyqf1uR50r6YfXCenKy1W/mRr4CGz54ToqUZF/9wkFryNum9m1fOEBEGYt/VKeBIC6+JOg3pXerxi'
    b'wRbUg9Ub14NKBTauaV0cytd6Ufcr1NUvIHAic2vM1RI4yN0ad7WwpBHq6jfpReCg6mpTN21DZU0axVoXmABPW/UDMO5qQW3s'
    b'L+5yto2ak9OHKeuQC5O6KWsMILdqMwGJVWRsv9VzSOpX7GxT0+rzOkctD9l+a5HyN0AtUl7GdvQslgbKy+qpxIHnfwD+oNyT'
    b'2RFo2BMC675vXxxqP8Tc33u81JSv4ZNHAcn/qq7vJ4BVAB6+DpQkQAt2OL8PNt2O6bNAeGH3hb0usC8DPjtiXaaUbocMQ2Sr'
    b'/VBe6atot8QNFcyHpsc2ZgTkyJeNT+fTUtnSaC4PZBk2PjNGjBLA7FjYtNTpbNn4WUpxaoggmGaKUWNGVLqhdX+ZXjwwsuCE'
    b'FD769hmWgHTa7i04MX0msEH2DE0H+yidHVZaBjJnPVqglhowMJh1lLNB6Zwj96txtmAzrXY22P3h9v1KZ8TyQdzZ8m4kmo9D'
    b'aqqJ1Z85Yz905gwAlYqEoklhDfSO1dsPVSf3++T6M2fU0SFAWC0UmksFQunXoLobuKt+YsDXU5NYjZrve3W+MFmVG9LZB+wU'
    b'sAUo7Kyq5DV9KORXxuJLAJwCZgOHubO+txF8+Fo0ggVwBT0cCHVwI6uxe5W940OwQAWXQDmwiI3c2ehYsyq2ryBItoCzUclt'
    b'7Cv77d7mU4DWJtryZwCiOGW/OKw8O7IUC998VH+zNvlFeDOsdlnzsdyTbWJGYdULgjCXO+E+yll/zFmfd8Cq5FpC5zJn07FF'
    b'TZ/m1h9bdJLL9fJ8yFLcVRCSCJw4WqVp8Fjj1LCKQbz4w11aeaMFZE8PM1siWtOgKTFr3B54jmUz4szc2Qqt08I6mLte230z'
    b'9l027q7HvorPbGStRQW/Q+pAmResGg9lw4b1JzQPwJDcF3DEXTsJhZ1lp7UfwTw1D7qgKbOjk1l1unbTNSDHylFwVVoszNWq'
    b'7e6ApnKKdapPCkKiEDb403+ZoUKBIy63pLMTgSNAgYjUJA4VqFuBBpGawIqaUBEOrk5NXJ2WXOneMwcfoaM9rPWbS3WhJJtQ'
    b'U7Qq3e4lRbMkG0uysiQzS7KwpHiWNJwlxbKkgSwphiU9xpJWMCU1BpIoyXQdH4NksBcLnQO3infgHamhgiB/U6OUCvofvD4E'
    b'6FhuZd/leG2iq5UIDKcrSUVJoet4ulYhp0o0cqfY6BpDVzNdBbrWEs4PdL+Z7p+k63qsVmWnkT8rGY4YJUPpGk/XOLqOousI'
    b'unbQtZWuS+k6j65bTUhrn0mnNd3Q9PQJnkNga074l7BydkTNqxqUF+oIkb/lj5jBTfhKzc9YujLUES5/oqwcKEhH92JyVos1'
    b'Oa4TahJsrlTBQedawWRZ5rwQh69D5/DL8Mbhk19xPGqRwxzZZklkx1mtlgTdKnvUwrLN0wwrqLe3iEHY3qIHUXsbqqyIFsFO'
    b'Lw/hYBfKMEttykroAEYIrEYOVT6ACq5xNhArTh9z1mFTrFcLi59BwAG18K/PYGtoxM6XOWu5+wDr0BznwFkBPf4nOQp91I2R'
    b'hN2kxdILKcR+gjub1I2XA1iz6rCwMmzuBL4Wwf/tNMChQfCNCP5PEGwOgv+I4JogOCwITkTw9iC4D4CLwwuAp2nA6KiZUmiK'
    b'/zt8HIfeQt6dsVJnM3ot3F0L/D+sJ7sUnBx1491I6EGsAGe9v0zd+BSWpUNzE45a6NaLJhYcxpzdTfDqdj35ACo6JY+n5HXN'
    b'D2PL3ThDp3BpFxrkMgfRTITma55IaPN0tJazhPZHNcWqbpQNQR4FIPZeDSBmz3XIOJb5USSyD14lMmdDsxWp3Ass5D+j61GT'
    b'9vxZ7GGbztSDORXfMalpvrzOCHH15+iA5TaOEv9SD3cL3Y2Ro9XkEKjtRv8xVgE8zCMeRPLHuvhPN4DhPbn9kwE8fR55gm6/'
    b'Xt34PL5KNXNXI4vhMxtYqgWafqqVpdq4q45lDGSp0dzlY6kxkP58h646f9H7qZQ+gOpuYe5W8R2bOs2Xdw7YfQLVapqPzWwC'
    b'easzWxgY0mguvpNhUtOxQMtDE/0DFrqbIhVviDrpdz5O75XOq1ZOF9+J2Xs7JAdXOmzvTGw3h+Wx6gRT4h7UcKUzRN7E3S1g'
    b'1lkNm2Dl7lY2wQbaIYO6dKgbX9XLOI14lPrnrQyPlcKUmnB/qFJjUaqGsg5qZtoz4CrlV7wJV2hx0AHNtMDFbYWLyybGV4rx'
    b'n7eJU/G/EnqjKjH+M7j9DG/bxAlecdiqROivlvdvE2fVw78P/mv9/cUpJyB9cT10XWL8Yei5YmbCJc0Ml1SL7tENx2xrRsIV'
    b'+gMY5QQ9hCY+ZhKfmMHMceAkmnn6DPixgMJo6dhoa29MikP2NHG3r1yzwe30SXBZ1NImDvHCzav7XqARFzy+z9MTgFVgM6MW'
    b'fv+CfALG6jT6nVkO93858ALeTz0I/8B9xvRUuGmGf1drmzjjOGCkZ8ATFGpq0gx4nz4eLklp8O7fcLNpElGaUQ6GEjKMmn4f'
    b'XNLn+Bey2sG+IH9DIO8hXwOBA8hdPeWX8SHyk6HzAaK0jYOUM44BsAFeHkPAHAAcNGhOrQPoQYTOw9woE6NgWIiFWXB5QPLs'
    b'hxdXI9ZS8ifgKQnwM/zw3ygmAxtRY0H+Ge/DzWQLa2XjQDpRi5HxucBn1D3RvRwd8jyVlni+qoCsaR1fVUQ39aWTgDzfuAYt'
    b'iDXEs5+5Dkh2NbchsDMsD9qRWpI3PR/N75TAIe46oJYsvconwL1agp4VOxs4lMGdvml3IBU5vDQDfvz/CmatlFrQsEoWXrBu'
    b'ELypVDqtOWE8eV1kJVxur3QbCNDBSxFsDeH4RUTqw8avi/Sb4Xq73oMB+6xWOWcqCwf8K/Yr5eGeQ2LyMUd9drj4xkGTz993'
    b'4aEBarIt3FQ7uN7o9LTnYlApX4lBpfyIBGCD7kZdfcUGHDaU4LAB27uCbXrTEBhSTAQoDSOcLdDIFgfH4CHBMXgijKwTaYgN'
    b'o3Dpnl7jb5wnmBIoqWvFUQikjuFOcMth8C33B3BeK7r8kBv45+6mKfoAHUwIKFtfIDqPXvsvg3fgFC+ICMgaeK343is14lDC'
    b'p9flnqtJXFMmq2/juE3bczn2p1WX0yCefAnPHHKM2l5nG2bQkDA4ru4xJL2PhqEjuTqjaxiqTrllIt+AaTXnd4FARr4+DoWe'
    b'Tr6ce7KwsRb8+BiN7pbiQ/KPeZzoJDkq5R0q5bLgMXXt0OdpkD+H7DJOC2jLzvfyGCdz2ZKu/TgA/UUr8K2O/VDp6L/8Es3z'
    b'LZCVLdPDGhdeY5o1M9C40BujFoTiwBmHPlPUx+IsSlNrIOcHY5ZE24dEqmvgStZmPHPu1B6Zj33wTnZc46fRUspx9vaapJjA'
    b'IGEgq2fZK9gOdAYNftQHO/7c/Oh/oQN6dIQgHYF02tOUSnpfedQmyJN5Uiw82Fjn4Ir8zs9AGGLhp+ATeALUJsE3oSGXswac'
    b'EN2JrXE2kQeXFLsA2Gjg7kb0yQ3j52xCd9z/AE8aoZTF6W7NVmnugpyAb67H+/BMpQx9PYFoyxMM6uDNhwgGfYN6jYJ4iPWz'
    b'megiqPw9+fzNN4bqrjMm099cx+Au/bH894HIwGt8PB185Zgzh64B5dye93mIdC1PGshLcLihtIaAM600higdJkiLTS9UWzpW'
    b'ENqd28298GyEZ+vGC9NSAU/cm7ndmm1Wxq1IhCSxUnj+uBXIPMIjs+O6COR9nwcErhegxXWTiNbCDBIR2ZTQBnyDb1+e/5kC'
    b'iMy1bWuIFLsglju36kI0K65t5gVRvZ4t7UkDbWLBQshUeTQehnWz0VHugL7njpnIyOoJKJekoaAtiTx9Eh+XAfJUnaVsfJwZ'
    b'XIDoOKPb0p7rQMeilLv3QZ/EkrJY+lLu9ILpZUlSTRK66yDm1UmJYLZfWar3T8/Ow/FffKXedUw9IA77IEcE+EaJ4BVt4p/L'
    b'MU0yIPjE+A+wfxCHHSacZyWi8efjBLelL9V7EdvaLErbLA47SHhrV+jPgPo19hgSImdRGXyG5oD/I8YfM/rF43onGDUTVAe6'
    b'qBnYh7iaoJxYYHQjsaw7zoCNiP8QxGejDngq9HK2Qr3Hi1q4VO+6bC4fug3wFgvnBOJR47Kwq5L8l5NApXAYql0BbUqc4hXj'
    b'NTG+lsvb+mavOFO9dJBZkK2edllUHh0uyBH+R0pvw5mqsNLXkN/0WBiMW9jZwQcd5cv+bDQ45LMBmhv8LmrEAXQTDvVaQemk'
    b'UJ4UnwaNgZ0ymgO0BRiJmOO6G4S28zpqDug+5Z98rvEcerHZw1n6iinUKLhruzbgQUHI6GEdui3WuEvQYk27pIfFOtxsWCwh'
    b'K2ixEsBiZd2hWyy3MVei2SjpILhqzzfTsLgybPuQ60wBHwjnLYA4WuXrwOmrAGWr12Z9DSidcCN26jfIS/PqVUg02J2ruZZ0'
    b'dl7bHYWEq6Nw1B3Lw/nKgQz8XGeD5mimIYP6JE7mglQU7RZgOSdM6TDLY6eItrFmpSWGZuzGRvPJMcE5PNCSgNwQOMxq0I1+'
    b'BVt1bsPN4urNNLxo5M56LZAvCM3oLOTfSZ3DSp5iTsW5w+XKSouYs1QFj8/VyN3g5dcBLa1DCwR+TYYZnoA8wshjAPnx8uCA'
    b'XPc/U76L/gN2kOT+VsQKNM8GQn/GhrJ5Da7ajZoh9HWmT0Do+ti2XlvmJ1N/F6vQx7MwHL5DeSfNRB4LexML6bc56Fe2gPlc'
    b'hXfKXvQIBOlSZe8auonECprZvLE9EDAqnbIfSNnfiNlv+8rIPnHXf3pk3/Y1ZR+hfGth29EAGsnT07VPRUz8rYgGrkPL+orG'
    b'W5Va+dc4guqg0eGEDsc6TefsEKO7aaqS8M5/TNNBD40RP59p4blWVfnwyL/MU9IDvlkgZLEAHUA+xQYcfAEdPasGchI8TPZT'
    b'Ls5WVoizFHw1zTVMtsLrMWpJ/XerQh02qKE08FikPnyiFV7xPByyAcI1PHUEjGp+x0ePIOZKkp9YiegR7DRQrhmO9qcVK+m0'
    b'oc3DOnrPIk1O1/z9scyd/XVddgLnNubSuByDYwinlSaPomkmDkYVDdwZC/rNnXGgZtq4kwbr2nPNxE8OqzSqNFReCCPBkUlm'
    b'GXpdCww/eWK8wwQdu7NFKSODzQUp/A7wVu5cPtqRFE/2av43aOZb+BQzh548noez9PEsKZWnWFhSGu/DJ5tZ0iSWnsHHAmAG'
    b'h3yvwDabFMfddTDoZHIMlxtx8g2K4I7juS1MjgZLG7Z0n2LichNzxbJcK47zZAtzD1SqYlEOwVrTPu+HgjjVj6bSoORgfZir'
    b'FcXhbNHu+9LQhbc0KmlccArGJl8BI8aRaWY5ivd3pMbLkYCWFq9taQHOcm3AhKr4ZhaYIE+oC8h/2nQ91wv8KmBgNjGwlBiA'
    b'YZJNZLnPM9fLaHyf1D5tQgbsJ1hNWF7FKnBgNsOgNF4zFGkUd74MEp7D+xFT/eXBALzeMdYqX8ufjAVxe06AXxyq/mXUP7JD'
    b'HbWSVf3L0uOr8C4ESB4D/ejQUpcgmjyIO5/HoeGTkC+M1V/mzs097HKgkY/F7uU461Bzt2pPIQOnWTkkX3wKOhubcytZjcID'
    b'NCWDPXZNIfpO1PYK0bGCvpFtbKRpa7AtGxHE1+IzWBcb9Bzj46K1XfjZT34SsgYGAj4g6wsaI1BEdxMZow40R+BSMUBWqhJ6'
    b'MFlhFoJ9AM+1aBFWlGsMXLWnvkDCVrQKU8KEaBm/IAbkIUquFb/JFKIN4okjeOoMaFXRqnLftyAjkxy5wJRfGZvmEwKHjVwq'
    b'LMIF9ae93hfHPG/2xU8r+S1oo5grj53Tfv+F3kgKwpYm/huGCeTLOwu0rJNkbAdwFzj0j3XP7upSVkqpkbBKOUIpTSTTOLSr'
    b'aV2L6a9G63YcRF+NT+fTUN4FULDj2tMT0d+yCNKwrhTXK2U/oNWUL1HKBpKbG6GU0Vy7FInJjmsPOQQhiC56HiQm8xxJVtEz'
    b'He95rYkmUAzsl2/C7PL4dtKtdulK7irgfdS/knr5QL3+SurlA/VqD7KlZZEz7JHwq2a7WFASYjh/kqSUkX8tDRJtCmmOQmpR'
    b'QmrhbITBGfgcPn80lvT3J/Vygx5pnd+SzqFygNtI+gE9mauJVOk0qdJCtFFepSqmhjImoSqYm1K2jgYRBX1pKr5A+xCaOCj+'
    b'PalwmZwMrgy4WpNHwOWeUQxdrrHjVec2eBybyGjUBe3D7YMxOLbPOrBA9GEhOBqAfhjnWwhRa/yGKGduw2mh7d3z3fAo7+Ql'
    b'OAkNrl73PLRjB44oRQ/OuMNou4B6hNrBPjUtoHTeL65G1aAppQP6dBJOiuDkzIT94rC/bEWftDDCRORf36Zno2xFgvE/AI//'
    b'0Hm3bdB/p3Yg2nZCm3oY6BwV48/D7Y90O2zTNiK3l94PQdxN28k5xnxnfNsmzjoKsLcNWkB/BjiJtndfJpxZ5WL8xwAGZ3vq'
    b'6p30PaaGHOd3S3UHuwPec/rYBxj/hhdvYMKuOR/0b1fvI893SKc4DCeLagikc4BzMXwnFexDIvuGQfZrAMB7nOIhWYOmMhIp'
    b'4+uF4CcAePnSVv33GV1KUTu2C7oqVHxBnsPxNFaDj4MmC8JU0PLLlbJ51BT7T6FmwE5p9dDWpk0JqvhebIV6C3flBXzK26hy'
    b'Qob0e1DSUlLSInaa1NRVy2ceAAW1sRmgpNVfoAmL6eX/gs34ErpjLflz6nAu42lDwQPoz93WVlNaInfb4CfZmG8ZFo6259Zw'
    b'3fYkoLqoB/BLwDnt1f+AZdmg4UM1kvvmK/z0jc/qpg1bcN6iCmdtPYiuvfQlvmzpAqib/gYo2hoC/9ADvAvBMoGFQDe4GsGz'
    b'CGzuAW5AcAqBW3sQOY3gBARv+b4HOOxZ4OqYdjm+8HQQaACA1Lf74vxHOfPUdjN8GntF755mrL/XoHj0YaNmeRj6MSPUDZSi'
    b'Q3t0LrSpGgk/bATeotQbKCuV3remq1t8SOxuGIOohfhVkx0LvIViCfg4yVEtFPKaTeDJqYWx+mtfxrRgV6B3NtrrYWT/w/Q6'
    b'wCaLDkSwGmI/6aoGEjhr1R442V0TN2CZPV4q2PeEtO98sPi9CmxqulCKt0JS7esvLpR5KoIPo149Hi0uD+G36jXl2S9PVbfo'
    b'5WZqKZI/rk3PBPlUS4l5JGJBus1+iNM71XMDYm5ABuyHlEdNAXFDhekg3l6Ft0ql2UQvHfXyp/4+XN3Xg7GZWGm6ZMcRe7U9'
    b'Xi5C9oYjWBcHCBxLH4bSxwUdpJQkvPQwG8g+CGPHwmIJ5QLp32RG6Q+H62T1rQywt1AH2y/BdpD2DVXAcyeQID14JsE1LPFF'
    b'zRSQLUgYn9VNuVgHpyZ2sYC4PNWsv54chp+16Xt2pQ4hPpgn9RtSE6clf4UNJ0nE1XfgdAfooa6FgDIeCdFV3fQ0lrt/IzXp'
    b'K7jLwjdQNkRRk6fBGO88fqk4IRa0oy3SWXtrKbJ9bHJY6/bdApqVAngW2VvJ8LPcyj302pNMhPLgCuPCx8XVuCxBJ69u4V2Z'
    b'QMt6aDoUtMLuNR0uXjMi6zlBKLKGJiodVrlVT87fRlLqNCs4hiQFVbJZBx9VNxTDveOUFDm6OFlsKzJH+k+DihuC2kClvMdm'
    b'qle3IN7gClM5+9jRIUUmFo8PCUAWgL0BOYBSp6ke5Cgtv6L1ngVC4BAnMarq0qAwL6jde0OwdieHGMtWmKsFavTDY7RyBIYf'
    b'YeuGfyRQXdL8sb5IBUc+m14Dcdvbtbs/NT6l2ghqgTJrt36qm8RWGhdqnzSQV7KhnKaKCw5KM8BlzjC8fLbueaS4bh35Ixok'
    b'Ene/X/419lEVwT5KXWebVYo91X52TP+kEKXg6gQoHX4SazVSt2p/+A+NcnoXEdz/+03opj6E2tNio8GHpjXXYxk1KFZY7Ce7'
    b'cUEFek7XonEZO4LcgRBx9aWYpAMXDriBtRbNnQ2v7xlhPP0wn9YXeL6hvq3Ffkg7DU0hsHwE0q3ADq5FmwcsTcUxKo5At5pE'
    b'j1fo8gZXP0++yD/1lQ+ADUlZp2ZbBh0f0t1AL2CQqKklJNhPPsE5EJxAzwWgOGU/9Mx5tE5jWPmyBfDAg0szZoKcFFyXoTw+'
    b'IrRNHOotcrbJDtXZtsCk8iya0AY5leCKIe1l6LemTQWHOYKvRkECKqbCJUNyH0YgcZe7jThp0t5v6PKnQcDcHFfJo+HfCv8D'
    b'4X84/I+KqxR++/vt77e/3/5++/vt77e/3/5++/vt77e/3/5++/vt77e/3/7+//0zvlnyXEu65v4uEMivnANX7cvqQICvnYOT'
    b'+pWe/VIaNwVoOoqV4xIBLqgltKfAJ98aSDMDaFhx3jF4PWpIzvWjBuREjjJJl46yyFf4+yna5XujBIsgvlSRHakq2xd9amKn'
    b'Aj7Wyo5rj18KBHMtqrKuaj1Ae3wYZx+lp/O7Layy2tkW4KMTPF453O5txl1yXGBH1ZK0z7Zg7n61ZPumvBBHWqLcqLrblPLH'
    b'VEVoyAuZuMC0YFDAl5fbBhzL7wGD5chz6bBnMdVb+ZVpJ1eFODLM8msLfh84TIV6vkaYNDb9pppE8/jRY26qTrSk55/HT8iy'
    b'ha/Gr5f+S89UC/fR+tbVHcCHP5Sn2NjoCJ4Szd3WRJYSzUb3w1ULD0Wx0Zdxp4VNuIqNvoI7bdWjrzex0dfQoqbudRDl6iqc'
    b'WdUX+DToK6inBHxKbqvIOpaH0lK/Fnu7endAOWvOiVWtNuaqx7Xpd/vyzkbkiAvbIxNVaYCPu+uhSCf1zU/sLH0tZq3BxRbp'
    b'ULJ+rHKimo+fkvEbAp/5w35jGYbSMsJzSPozq2RHVHfVBDWPPkMcZO59apk+4c35898+ZAaZNpcK3L2POb2gDNe0Oy0m6UpV'
    b'STj4jKDObJiYjlPU3OnF32OBo37LRFwoB7WsuqoCR3vtBexsARWrMeHkNquGKp7BDnv2y9csMOtb/6yCtXvrX9IMrBjaM5eS'
    b'70gfM+kW6WrCUDe9uoFmNfdW4RQi6AZPmmE/xGzwkz8CEeUP8leYcclSTkX+CosQKwjixp9uip2PzFRLcAVRDKeFY2MshqrV'
    b'43Tn+DgLO6xuPAW5aY/ux1UfuJ7sM4TzJIu6MWqjINgD2n3wCmHqxls24nLQ4fBSG9cFTCfgCATe2gWUCDgKgdd0AdcTMBGB'
    b'1i7gmwRMRuCZ2iDwIAFTEfh5F9BPwPEI/LALGLkJgRkILO0CXkvANAS+VItL/wrHvyAINclxQ5esGDaRJU2C24QlOQmCGJUc'
    b'N1BNSaBkk+IGFiXH3YypFtXisuCy6BQlYJE/5co+C074ysZ2uGcEXXjqxtsho3ehZgVtZFfmLsw8Oc6sxQMIMooes2z2YqZ4'
    b'LcRBzAPzEvC3f9LsZXPmws0lCQLrMPKPtrcDB7/jmPrrGmDBHKeODTLXH15dws1xmg/fFOwYGiEIY5XzYXJDilIZzTpGDZd3'
    b'NePCAqVqeA8teOBr1ILFcKVGSBP95czZitPAG93Aq5ZXgxPirerG7E3GVHyLlqXDcO/YpBDAWUdbSvVECiYa141g6QvPS3og'
    b'rEeEIUGqL26iXWR9aapcuzQI/ieBow3wD9Vd5AYiuVgkR7egkdcVpz8OL71fh4Jt3LgPqR8AfOUrEy7/6dTaztFXC1yldBz0'
    b'VfsTrnagDJGiVoev9ZzoueocfuAkJo4QE7UGEzk6E/qiNiUNy/3kOfpKV4bUhGrFjD+sBFd5SP3s3rlnkh5PvV/c4GU1VHYN'
    b'mJmL27ACYsHHAi7NQAxLIuX12Sbc0YqoxJsWoecGSW6BJMVJjxPWD4Dl1foEsaCMWuN7QcRIQlxJiJc8KQg+rSdeaRfe553d'
    b'lXET4Glb4BVTMkJInCOUsjRapjIMJKZSYbT39c1jV3FC4u5WzYErNpXSSBKNvi9QqbL2XLa5GczKHOZcx53rmHs9v9tG39LI'
    b'yG8XwcTnbuaubaV3Qk6OcjGl1u511GYvKI4Oz+v0yfeoS02Oj7InFc8INxXNfEapXJp3TszpV+x+pjo5bKdPqYj1DyhG+H0I'
    b'Fw34QeXrWNbqvzov95l8OYYgb/4VAP3UZe+ytrxzV+SEQsqiSWE7E/1PVCf324nbH9t57vpiANlPjFgfDtYSKqGSfRpxHsBF'
    b'OiDRUZ59HEqhujZ3fwk1Opm82wW5DzX7yrwRghxq91K/Y9+vbyyOMjYWJ+LLr8GUhxEubtrA7cfQC03kGTNY0VLIhhVJFv07'
    b'5D8AJX8kWnLR8wIak3Hm/LNoz/U9WaxaqZxsDzjO6ts55iqP7hKkpXmPBgR5QV7ZW+jXyLN54X1klCSLuCt9D/SR9/LCOd2Q'
    b'UoDcwQvndUP2AuRGdSMWmNXjZshraE1FK7yO5oXImppmYhvxZi57bOx9KfmVuMSsWQa0jF57ZD9Kp/2NSks0czbVOLWxWbMf'
    b'nFvjbAHD5vx20sNLM+HhdIKgJiVwV5Pq1oqcLeKusaGOenG9Nwm6KVx+1KFFVNIeOu5u1G7ugNZ8LlL+kOgG031b5DwN6cwX'
    b'pDtY0ZWu8wymC5M/VKqie2imq1Fb9CVavRVfGlYvjTlri1ehwGqcrUsWJwiKNwF6hRkv4Eev08WrUEx84nAxytkI4Cz8fAYI'
    b'Uc4Pa5wN2dkJgPQf7qxdYNJehBx5CcrZ7p2qrv3Tk7SaaL1XilSjn1DXDNj2R1zvPSLNHgB8TULs9FELTKrrQ3yeA88Z03hy'
    b'WaL9EHfVKvvKkCXc556i/QHLEgiVP+NJGfQ2r2wFvVxfoV2CdBTUofLGUOYsxX3d4KyohXWbad+FWsiexJuXwTHhyQpUSxV+'
    b'st2NJghJjSzDWhWfqNBq2wMB44m264q7kx+9j6fPKG+0qONDoHPYqVpD1OSQAdy9Ne/hAdcx13ZxPXQX+7izSty1n7m2ATnt'
    b'nnJc8ge3+1gFlmtNO35+3Q4CWYc7+1z7xF2J/UdF5vRTzXlqQR8UCpJw1XI3sFil9Yf0C4Su5C5M7q7irp34tPHHQGBawOlN'
    b'UXK9FtEzGLUU+nJXLdrhpYa8tMB/9e0LBPZaRipYJp40CQv5Bb5LmqGunf0kaX+07jWpa++FZ6mPDldICvT48JNYaeP1GvZC'
    b'4oze63lxs5WV5z0GHS7uoXRp4u40i7g7sY86KgS3U+S2Oh6xLEvLD6AntjKVlZd/1kddE2mFFg3il1sdrdl/VDrDpARxl4PL'
    b'LY4z8tXK+RDZKu562DSyrADIyv2UXA144bLGrBvHJCrlif5qKFiVNbhZCr3LzZ+jd/kSXCfb29G9Zc4G5j6grtbVwKuuztms'
    b'S9p5ABoBO61hGBFcFOWsXVgdbaq3nwDNgArgBU+i98Cc9agmPrRAzlruanBUgvjAQK33RkDF1Be568Rdh7T13wcCebl1gljw'
    b'io7pqMy+jidvaQTRXpm34k5BvixvRch1amoIhjtx+ail1vlt6uq1T2KDqzM2PUMG3O3FRfH930X9qcPNqpBPgzYecsgApglj'
    b'n2Pz9rwIVHyvTglTNLyDjR7e1mlhgKycN8kD8dlZr256Hnu4sm6EprZAIAnMguiJgmzARTKLnq/PX7hIG81CNG0xaNJ+/zYm'
    b'bmTVwT1SpwdXKJ235oTbA811ApaBghVABx+MV+BuMYIVBGRL7x0arfoOjSbtktPoitlw/4G029NO/QLYLTG5lZNPhRs2YvkO'
    b'6n7tbdjALeSiNIGLck1bt8uCz1FtQXdIfzbRM/bi8Kwvtvj2NMUQOBXcwo9OTXDbfvdGfmAszHvXepPexenbbGGQFMcjB5fn'
    b'n925tiAURhurcEVepd2bf7bxPQBE8FWpOqCShlvlPBHHxGZHbVd3yDNsjsNyGE+M9l/mOC6WVIq7TnBzvYH1mR5BCDc+fqCt'
    b'xdVPx6fP9O/Q/dPKT9FSfwTX9Anolq6qMunBG/JIXq04QtmKNXxsHyREYS4g/6cMYe/tM7zJRrR/ygHaC6W9EYSGP4XQOh36'
    b'VDD9EHo3C95pniDmIsJs0DGXIKbSBA9d/R4aAZ4Yo53TNwncwNNj+bg4x/vZV/GblQqzo1pug4dIHgIPbEyH/7TSbGbj4rq2'
    b'zqTjdk0o3Rgz+N9YuvewdEUdtAJYt9TcxA4H0uJx7bnR0vKoxtwtmue8sfxDLFCx4y07QEsmr1TKqG1JlyhlFFlAilDKmmgp'
    b'ciQ5w9pTtMjMHmBuja8/h6l0P1lbopcjWt/s0I9HpQUmJoCaY2IY9JhlHxmka9H3A5Wykuq0LhDC0hb92xSQmwI+3IOH4Ata'
    b'1Qe40D/XymUsLsMt4C1kUBwfQEdmAS/F0y6N426Lo1Pux5Oi4edaGFj19w/kSTZHiNQC8vN/0Z44PkSK1L31Aa2BwD24l9zZ'
    b'Opn3nYIBrP6KVm26Bayj//le8Tsw2pSyV7c3hyF/kMfeXvJg0Le8Qw1xfdsBvUzajxQIRxcGhhlZEIubX7WhNJKy3iOHv4OR'
    b'E/wfXhgp5CNaNoUai+u4WTFdnS0gzj8oe4MVtDdYQXuDFdSToU6tAzJXV2PgC/U5HxHQHHKLdCMf6QlI1/P0H4z6ehfwHDWy'
    b'2DU86dB+/JYWwV9qD4BIRUQFiqe0DVicGsdIyQw1hGGzottTQJr99dFVh1aNW1NHgilTKi2OSvmvPZ16psfKoCgosbv1AAI7'
    b'MLdKjv2o2BUjQ/Tgcl9lpTVE91h7BtLgU6x2L9iUUJ5icSg4lyRbRpbgUnlpOKNnztF08hRrjWKB/P5Ew60faLwE0sONNrXa'
    b'XlxXR5FGuNJCfoy+3D6EnUKPSKDCc+V7THvKeDUdHAPckfPFN7h/Kdhrzj2BveYiuOoL3dwoBwrfoo3apZex2TA1lThi2uR1'
    b'gGVYWIpNTsO3H5Dpb6FlbtsdQUuq3VVK8ifjCsKJxEGTGbmu0IderASjpaib1iC5gaXGrpKI4GaBSGxAaJ79VxpDtU0zEPP0'
    b'bix4DBGlySELEn4dt74osSZjDMtalTJEIVfo+xZjtKcFhWRCEX3SEhwVoxtxnPYqNX9HSt1jeiD5OJrfe4/TJNEIDE3iOuAo'
    b'RhssFnSEol5X0Up57KvBEmc9DSzeSyxmxFC5QbF86sZchN9G8BkUlIagytM0kI5B+R1Qy1bAjXYJIjmr0IGtVQtLnibPBZyK'
    b'PXpEpRpnfWYCDiTq0uSs7DOn7PvBE1cqEpTcKvDCjxW5j+OCQx84MSp09e/twuXLQOveH1g46M6fwAEWp3hVdwN01JcIehwn'
    b'2mLlg/4aAWEJYR8JC4SJFOZORC7/2nT1CtzgFcLCA85apWagklt7teiZT6MjHzK+8RXgUi17+XJgPx1yrHbWJkAR1MJqnXu1'
    b'sJRu9hVDeuAThj+NWISG9KwlUpGzUe4DHIb7o4N8N2j9kO9wo4L7Itzt1TreAmCKmQNc0mH7tCaCWQimS3ofSvpDAlt7gLfg'
    b'JN4uAtuUmvialA6MJHPeWZuXWztc9NzfozTep2lajyFy2SjyIYDAB1RXI2jjxgEtC18qqaYeVXwEM54EcBjYKuOpYeJ7UEY+'
    b'nPTSpy34ujuXLxD9eiKT1pMMykzrR3CMs2APqCl2FJgdqreREy5IbuL8xQ8aYkB5fbITp7zKMCJDCg6SPoAKBXMeFk/cEt02'
    b'4j8PW+YbO/WWWUAxhNbRdQ1diwzfgglGqQWM9LJyJ7GtbgzD0YtSRGXDxFrmTtrt261PTEFCut5yjji/rGGX8lyfusnQMAzC'
    b'1kUbMoTebUQzhqXA3mKPhQwgO9r2es+dQVjM4rPdYrXdDmx9tAPF16IbXjIkaFD9MXqREGMbYbQKPa2IT8vUgkYVh4U+w2zq'
    b'BhZMhtHDNb+kXRDi7rojaEKHHNFNaLQRUgw7+NwmsWCVGbtbbeibhn/VD/wN2gjVPM+MpTVmlOzt2pdfkVF10LSSFMaqlZN3'
    b'qrq/CvaVXFasnRPYt5y3yQn29qBTjDZvB77X+mjo+k4itTXWGbcB2ebPQjFRlDxc3G3j3IeplANwLf8surzRFlHLeR09xeBt'
    b'Pd0OjKiN8DWXYMJvL1HOXyqu3gz372LoI9aKMd1YtZp3H3J3FLwvx/odSE8syAnVV/3uhwHWiVPYL4vKA6GoFYh7D9tHJZIx'
    b'OA/lqTsvmgMc9OaRxOVw+bL2pJWJoicE+M8ro1lFebo/DIc19wb9fOCAXBV91tGk9cNdJj2mNX88+RNBfI0gPbdFKBM3rmKG'
    b'keacLjygGdI9k6ntOdl7avTv9BzT9fzUye5xBz6zkz140PNcDqDmFqqxG+SYngzOOBkcpPhTlPPx+DItyIV2Zxcl/xDl/GAJ'
    b'yn6LPKxn8qu6eIH3YnKQSz1XAV76H1bHHlE6wnMsaXswMJt/snL+ZjliAYaZEEL8qSjnYUZJg0MuIKBVfdlbkDu/DBbS/5w6'
    b'9gOlIyxnEFaPdAXSFRJ117H6FMX3FAtKuutMj8NgSPwk7pstV8eeYxVKR0hOglp4KZY2t4kdRIejkReQXiSe2fmXzX+kSHUU'
    b'K4mtJ7A/EipfCmsvN4GdBOfB1aTt9QNfuU3K+VA5iiv7IvXGgU5Fqn8QjGrl63VoohqNowlhZIk3Eud1Pic7hW8ocJ8nIHpw'
    b'MlodG1A6+oiFlXTfAYITV28j0SCqmlzdMVLRCWykiaGdSduQ/7KtcC0/aVHKsCUK0v1q8m1WsInGbD3NnZNwxShqb1pmU/dY'
    b'1qitibSlKO+x2wZcx0usfWlsr46/bUAayu3epi6lHQDuyVT/78TdkEUaiR0qwCJod7fqsVWvxCl2Mh5+m5EkEryc5psujMm5'
    b'7CAarIcPosHCgX4stF+WW6/9gT4F6M6VlMPdTdrELwKBkeRYSQ92D/P34KfRn4z1Fwg/M9S/4XMa6uOnCni0BzhHD9EYaLMy'
    b'iqBXhn5icxu2SN3sip4J+oAclOv1bbojeid1D5iZvZ3JjdQDApP/+BztJgZutLc7yH5Lfd/R/aUz7ewITx8BtsbVAE73H9/V'
    b'g8ompDF3XeAQd9dh4JAraPKBnT3cGOFs8LTLEdeR4y0mn4HeNBzGeuf7gNt9BjQwJ9w/7t1BQtDrBgamcHc9Tsc+0Yre6aR/'
    b'0LjxEuTqcuCK9kuYc2425r2BkGw21fhvVs158HMl5HUtBrKg7IB9vfNp/q+OKq7GPPxh75p6zbHswWm0nwh/ys/I/vVGQ/by'
    b'xuYtQlC6JtGzjkoRbfT4q4hYk3b/Z+iIOyiSobS0Z6aJwv+hxv8YzFUaCo96fbMd5u5ah7ZRQtMuJTY97iZpXS8l/fAjVNK6'
    b'j/RedSBz1fMi/B4N1XgfdP4z2BFWqa6zXO0JdQyQ71EejxOk1IXu+hg1j75Mr798KPT0am7DRPrk0iJIg7izHvzl3PpotWT7'
    b'Ff8xiZvK1QILRWs8lYZxrlwN+nf0rj3Xxqg9ncOo+lZkp9IJV9qib9W8fzP251/2d6r0y/k6K+2elfqNnBwjW7D5fYajSQwA'
    b'0KoqrVo9bsmf1isCQOOHSPW7DzHiLm3+1+b/jYYruGW8cnJY3qe4BUwf09aweu3vW+Ftf/QiaChYAaD0NmrdRlQMi759aR3S'
    b'rdn0oTGq47Kxg6nv37p2MAmXVpsm0xYmnbw+5kvdimYat5HF4IDBc0K6HbfzsdblIbyPuqkRB3guTXtHL/PV3KUpe/SB51M4'
    b'2JStuuGr13I/7bXnyHLR9Sfpi2Yvk6YtWbLoom/vWrw8c5mUOefiCMG3riVyduZP3o6Z/cDCnNnLfiYtpUnPXJw9X5q/fL70'
    b'8C+/vWtx+uL5S5dmLnMtmdM7pz/8YcacJQ/IizIXS9kzspdk3b8sc/bCzGU3ZQM+/DwCmf/h/vmLf3b9zc+lf2DJYmnZkqzs'
    b'P0iLlv7S+p3/md7I3KRfQkwmU28pLVmSLdHdxMysJbMxAqswen5QYKMfeEBeNvsBkM4kedmyTEJMlbOy9LfJsxfNfpDEkZo5'
    b'O0uaR/SWQfYGPagdqpeUZfN/tgzpS7LSMyV56URgI3NZbxiODi/ES1uWmZ0pZQdhk2YvezBTSpv/wEIjcRcMakrOyiTE6Vnz'
    b'F2fKS2PxPsF+8y3D/3jrbSMcs+9/YE7mXIQNe0DOlpYssg+De+w0sBsP66VodLmLLnC9azLOASFs8l10uYsudwl3ZcBjRm9N'
    b'mj9nTlbmsMmgqPMfmJ01ZsmKYd0i/xV4oxctkRdLv4jXXXHCr8C7gOBF8Lqr/5fpAd6F3F0cr0uJfh1eL6IXwetWxV+mp+P9'
    b'7/J2K/Qv00O8nxT4InjdzeLX4P0K/roa1//gj/D+N73uJvo/9A/xfpX+BRu68GvwelO8CN5FzcXP4P2kPqD9J82bvfjBzEmz'
    b'Fy+cPDtLzvzl9Y9gOOXk+bOzljw4bMiQYb1Sj5ElaclinebEzOyls3MW6wR/ksZ4G0ww+v75WdBppM1enJll8DRxSVbmeCh/'
    b'z+cu7uB5zJLs7B5WrPtv/BIo7bD0+8kYJAhCfxx6XAi3/xQ+NuthXHYlWH8Kt18MnjR7UcLPwC+KPx5MCSbodxG4/SLwdBTQ'
    b'ReCuJcsz51wEfm+O3mf2vQA+6Y+Oi8LHTbZfFJ72CFnrn8ph/rLMi/GP8Ivxn5SVOfti/I81jMeF9LExYsEurJeUJXMuKmeA'
    b'X1TOk7JTMmcv+ykdUpaL0L9nCaruT+Gj56eTzez3E7hrfnb2xfRq2ZzMZQkE+ync/jPwm38Cn7To4vQnLUIJXQw+bn7WReEp'
    b'SxZnXgyu10AQLvxS++lR/ov99W4n8x+cJ/083QvxsZTzszK7yv+/8HUn5dfTv1vW/UDrr8QPOgW/lv6kNB0W+Svx78lcIf1f'
    b'+MF29X/Bx/a27P9QX7o2/Xr60N562Yv/Lc9FYKl+vTxH35918/+FH8C/5dfgX8R/7uVPWgw8gAdVmP4iuuFBVe1V311+80/x'
    b'g6pHf+Hd8F5+Zw/8SZlZmUuXLJN6yRfgqDK6ceoN1/M1FKRfNzyoAheWK1jVF/ITrFL669OTT73qLuTT6KZvvpAfA37L/9SP'
    b'Xxp/Lcx8+P4lMPr8/zp+60r/S4PHX0g/d8lyyvqX3iNpfkvahIlKC0Z3N8dNnqJNuB2XsVo8GJDdHKfOiTNPm5ohesoCP5zj'
    b'azGQVfO1cKu0WCBBdBxcxseZJ2uX3U2LX5st4yN/zM+14lzSsiFwUwM3Odfcx53Wm1bpa4HSArtW4Iejk/dQitnNKUdu/VHJ'
    b'ta4UC9qKAoHmI3C5b4rmScPXtIqm2vmSMDsv96XgBFjzjKse+mHzfdqY9YGAWvTW15LJ4TLLd3G3wCdu9xyS7uRPxOqzMH9U'
    b'i3yFK0MdkfKNfCIGsopTi8x3FyDgd3OVvfiJbqFsI6LT8isuEygc4PDZW5pv++aGH9Xl8JyXjP80n5K4D+dTUvbp8ylDmdOH'
    b'UdLwLAbm64rLKHoqcHZxQoB9kN95fiWuV/0XzpdRyE+MovISTab5wmjSqo/oKcEJucfjBP2Lm+o8IsavHvgCrcJErbPvZ85a'
    b'+oBWbxyow1wHzpzhubWj8aCcaDx/o1LpjMj5VHU22A8levZLfe8qntTvaJHtTZO/laYcCzCEp/OA4g2pTg5riFXTQtkpuPsk'
    b'FS7/ScMPaO4W1d0w7zKcm8NZsQtO3Zmcro0qwzmqcXDFA1/crXwdHcK0HaOnq2XiBkGYAkRwNrXF45WvVRU95jqeWnSnWvL7'
    b'DRRr/Qg82afQR78haskt3cCBSm5riFryDWhXTh+15AP4nRcqhOifCHtNCO7bi3VQuTe4vs+inJ3DXC2i85TjTYxXCKxJc1il'
    b'mpc25P4QjKjeyl0tBfgFcD8rRgT/WHF3eXmzDRDzK33L7w9pE4eU9wj4VpumR9GZutqrxz42xy3ADSmHgRRoa6rch1FGvcPt'
    b'V7PadGWvHjvxsHTDjavwzJY9aMnvCIW7nHELvRl7zPRR8cwpOuRmcLn/Vr4XQ+3duIoC7ZV7AtKgO15C7JjSOVTTgzvEN8r3'
    b'vAygM6dU6wh/mH48znF93XWz/3wgYGSfzktxgYz9hONc9kjWMbj+oGaqX1hrDV2LRzM5ouQr+TKL3et4yCxfzUdbHKsocA2t'
    b'HvT3yw5TM0z+91iNv9zu7RV0mB1J18bswZqfsAdrPlbZm0pLg+5kzjqxgLaDvc/XjjeWaCHR0geQcrwyFKRXFkmT1i1oQR0V'
    b'wWOjxlbs/SpU/yjsOCqOPfouFcpdD6Jp0xcyFOG34voi9yf4gRHXrgLkc4CcaWNHEUtNAUATd9aFBc+Lcn8B+jsRYzjV8bXI'
    b'4gJTGEXO9F24opE/MVQ3DXdjpXH6Lg9txspqBn+cH0BrtTxhcAVT6Ht9WQJNTHsOPS6qq5DpPVqoXodTWDnWg3bofM+lsGGN'
    b'/3wVt099CS0mshTldkUpyg1PunCjvXRqXI7GEy/0AzowlmMLRrduxWiO34Oa+RCzBTEAZEtEtIyBiPs9qOQnelDDjEqEDoWH'
    b'Y/pDRuIogDyDIY3EYZViIdYLBn7UxGGNYuET+lMs/C+1GYeB/BcSnUQAQKee0h8y7ktoE2c1isNeqgVCy2fB6x0HiOT3yycA'
    b'Gp7/MXUecD81Fax+xr/10ygyUofjoSHiMO7DVPGQqqSOUh1cfiXgfgH/HwDaF/oZGVG/h/9ZZn8oLhkwDjnDdt20C9u1f5du'
    b'W1OVvZNiaD76AHOVigWf4Seh3FKB6yttjogFHxsqV0NtKszW8aGgPosHPLGNmFJ1N6HlKNx2JZV9UwO1ZdtzjS8g0Z0o9+0Y'
    b'EX0bH2dDMsuwtkNp5a+Fu6sG+8Do3jEOd4+ZPYfkQbhMrH30+BCx4C76SHNggWCoV/MIing5JLMWyDu3qy5fTSEyQK0kyczT'
    b'LQzDpE+tYhh6PSMJD+zI9KImNE7oGcW/Eb+aIIlt3F2Kq0u2/0hfTxBzHwbs3IcR1f/Q+kgfseBZvUKddRSQXXXjASe4WQnD'
    b'crpaoERhz3//MZouxIhy+bBdjIsGJZ+Xn1vLsT/GqJVO4GLW6iYQiD8R4K+GQO0N486qG52WsPHmnwmH+X7QOGqYDhlejSHi'
    b'Ie+JYQmvh5jIXmIzxPNScpFn+oCrrkNp2aEAHeLTXtFZDkymYYSynUrlQEel6JF/svZYe38ntp9jO7H9DGWuWl5Ma1Wg04X6'
    b'+gG32uylqJioDd/AI1UIKAxftVT/dnkNz7UMrskPoEldHo1HJxwI+KAbWIvJmveGYGdbxzeu0EOWKq0vYOCvQokCoXVVTOFj'
    b'JtqqBlpRCx2ldsUPVC0Y2x7rQ3tElPvxtcjZAqF5Nq0MghppwjZdy9fiUpuJpJzUsKnGZraIU/YDaze+M8+kRzTND1yu87Co'
    b'1qg0G+mMs5ViuyJzKOScS8V4PI7mKNRbyfdUHzPe3xMfiSsdxfiDaJWMw3DeF+N9xtkB/Ae94qDRz3qpQ0/UyDcu1bM+YARx'
    b'5YIe2vR9sItjoQn0OACnEcAvGbV/WjcUs14y60fnVInx+Br/FQuBMhTri12Un7HpZyK81ELJZ30iDvsiBy3aS9H64TloG6pI'
    b'YHW6DNGKxbyoB/6vNbR4Kh5fUBKrk39moP5bEqdn09B1tAE26UbqAXA1lE5uYth9Zz7GPaxr1+lW/jKKm2tz1XZpqxW1tTAL'
    b'O8ma7NvF3UfLv0NjXWKUuAZ1vksWxw37W26c7oCt4QOMN0stgSqJ50JuuDoqv2Zp3ceY5/VUa1GY8VQeD2xPRIEP1UsJ2WMg'
    b'WyckWqOzGIPCTIC3eE6RMvxFwwcJHDW0zERq3KutQEetPf8vXKP4+r+MzTzRyt5t+ge9JoyqvooOiVsVPCSOi++exO90Ye/u'
    b'FPRPv1XkkeB6ZrEAQ9c6zjJXo6j8gzzSFl7yvF45hXojUTb3biTKy12NRMMvv9934JKw/Xj8IFD5Q/kjIdJcPLdixIv47Xmb'
    b'frTDLLKY2PspO3XqpO9KqZHVqK6DnoZ8jPB9uqEtR3njwYp4IJQULk4pHKX7aYr3wo/H67bT98/tuNP4iP0QLbweiBukarW5'
    b'nE4hg9J+Ykjg3/Dbw4mv1m3sun100CO0dB9aXvTdldLttExZxqDNFmjrUMb8yoQ/vI/4eXpRMAZwRh9dQ6KcTRjFGY/UyNPL'
    b'loEnOUW5WsgfwEReAkfh4vEFpgWhE9V128nUgUdzmDsbavKCFee/WX33TxvolVq0XU/lrldLEmJK8JAm9B3q8fgHnUXRM7XH'
    b'og9lLx11IBb8NbjnnzQlhhdP0jVPYtV81Rzddt6Ae7uCi/pMxiJRw4ED70w/qBNamz2QYj/kKKMoAad4QRmSwoW1BeXGTi1c'
    b'bjuHOkNatshOiRu61tD9ubybu+CxVVBNuMVBe4/pqz1wc1+PAxty+CwrX25h9UrjSqXDnPOgp1164F1cfI5HXYTRujRx18eO'
    b'j5e5+CM2x3nJ7AnIY9ibeBYkYlhYMR4I6R+20Btf7rfNP4H+nDo8BJctrMWzH7U/FQcCNYV4wlKADgRmz3ov77HJYYp2+z9R'
    b'q0b/k7SKdCpO2Zuheyv10iRHMa7llcaj9EYnXFR62Mp5Ma4Bhrv+uD8HfFdyZXFNBC+kVcMnuKseVy7f7gVBnMDth98LxiJq'
    b'F7jK2rUA54X6RhBpvueEHKG8gzkL0gw8CG/TFFzsur+YzgIEjBQCrkfgTgLiIOxmAILHrG56EeGbi3FZANDGzQgVWvm7tHzc'
    b'VQ+sOH3IyhsAYc+mxfxkQwOoUTL4TlQE5trO77YxZymuXt4JBbxiZDFKXxZrnDtJEfQaCLHvB2eDHddexQMBaeEw6ObjFIwU'
    b'H+wBe7uSu1OQQnl2DB4a5N4+2KecNy2/3ON9/NKwXs44OGv+MFotzZ215Y2WiFZHUqxYQGdoJsVyVxWUqZ2HYhn8uAcqyYIF'
    b'q1LOh2JB6wlkxsgGXulBOy6ONuqKlkPQ4DtV6bg/504ltzZi+RU9F2JT7Z45RSMUGLO0GC+Yc1+invjMKe7cZxx6CwN07vLC'
    b'eLtUj6eKJ3Moj1oF6XHc8LdZCQT2hgvGSDBUnXIn6slE8EZVcAefV3AF2AGOW8TqZvn72PfjqaX2dnCGutgV15fnd+IWWSa3'
    b'QMGQ74KD0mVq2kmcH+ineAcYDGMLBl7GWXVeUpTKeCVgFj3FPb2w8ubfKZ+FGxtzrBHFeI6WWEDRfe+OxZgNko27LYPfVzqv'
    b'FQvX0UyFvm2kBDEPn/SclrIXno1X9o3EdmWSrGeOXHNEP47LPy24qMgd3C1mLCaaAKN17FjGx5n3CEKsgIcxuVsxpj1oSlNZ'
    b'cEFR3JkjNLFxDZFTci2C6HRaoK79kaOVs6GiZ9kFq90maytfww6y+DWjg7Tgytxa2tf0ASr/c6u7Ntfjckqtch9qZYy+gpE2'
    b'ItFqyK4to4H2pJWxUn/7fuNYEdwB+jGRq0dyaauD+8wf2YdxvFv+SMvVaIcErsrTMxliYBXswJOGKSaumhZvvOy3mkIY0Dm9'
    b'AWmkuKvgFv1oXnTJwV6F6XF/o1ZTtF8fN1C9kk3ctZ5QcSHniELc3udsScMTwldlTNMlEjzYuZr5cFlVD/PUfZZzbF7nHLkv'
    b'PNNiWOcn9jcjxV1ePrOl/XR18lX/qYDLp9vnMudxcZfzePtpcVcVtoLkqxrmcoTVqUlm0Hs81Tmf7MKpoklXfaKP0ntvE7If'
    b'Am+/YSt6+368tozCPRWeUtyko+6Dq1aq6J3BDeh2lDZQgIFqsQBXi3EPYuSvsHViJawOQ1CKmauYWi15HDewVXkCAUchphI9'
    b'XwrBJBSyvWK5RX/iNv0XhgeqF58TbfxtvHF0gK2mO+AArsXW24vW3FEFd/7/2A+p+m1xwe/WQQUXmaPGQEuTQYvexVUlyr6N'
    b'd+MUkBT27gDgC94Nlf2cyLDT6jOPQRJ1ZxgSUM23Fxc39UWc6hBvs1nctb/Y2rfonvDi4i9wce9nIj1aHBXyUZ0A34Al5CQf'
    b'NXlFhB7SOk31IDkYWvVyhFa/il3W2lexy8ItWRbmbtEP0Jm1ik4DCbcfan5O38SEB+U00nLgRLOkgTo10aYekuQjBSAQBd/K'
    b'H9m9xetHLMVSR/dJVDosUGrvHgeVWrmlH2ikFEbx8eHdUDw6W30Xy1u8PrQTROL9Gop4qDj68qJJYy0GTPlc1AERrCLRUS7X'
    b'qWPMJm91cp+QmWqaGX5DY5lv2tSu3YbaP17BFl36CrboSuZj77NjWj1pimRjx/TAI3hUUxXAptu9s7o3wGmLMWll7iv6bCZt'
    b'wlN3WLGNnjA2Jp1O0tYoegfY6jgH1lSpjtb+WarvpT8RbEfBE7+uJno3ET08qEjlr6K83AGj+xUL9tHOBeWdoXTyMPTFJdOf'
    b'pBk4bPV1WqxCfS/Yi7shj+LCmBCaRHtMnwfG7fWUZu7G4K77xiLnaUz4FVQg7p1vxF3C9drvS9EriIbUc2ugySZUOz8Vpikd'
    b'ETn91TR4+I9Q5P4ET2mzB1T5E39ffSXsjieeIp7QFSgZC1lofwWqU9gpneah3T2nuBbuj6TzX/+GKjXybxTFx+4lm2pT14hr'
    b'hkMlR5sKDknh0OU1JfpPq7lN9kOmDu6yFFujiqy2MQX75dN4VDir1wavIovec9h/+GUU5ecvoygTmesAyE/lI3BDTPh5w28R'
    b'C8bqW3DUHe8j56U2lNauxAjcLpViAk/E4ayV+6g7dlK56nBIWLJtPa7lz0dpsVPqjrO4mbUCJdi2KxCYCt6Aw0VpPuuRJhWz'
    b'9XSlue7pYJp3Ic3CGit3HZiW95jpLtwhv0N8ujvhVEw43kioJ1mzC4PsKGteIG+waZa9XR2bAJV0DLvjr9Wx9iJnfbXzhOA4'
    b'I/etdtZPL3Ieq3Yen2lQdDeN1X7Iw4gAKmgJERyJfOMS9901zvp0abZkb8dIDCnLltQ4G+WlCQKGxXHVqe56mjw94NgeF0Ia'
    b'N5a2jNNsxt/zUO3quLtWO/QWbhkPlfdjuXIP2NtNHeDFqApWKHhzqjJ1C02dwTvoiq6W6JCvupGr46gq9onrnbULj0QWJyf8'
    b'qcgJVqTUVIEZpOoZsBroJGqhYuiE5wffwvAv0rV5ubWCNBDeVAY7tboLOzU86aYuIO9kp7RVP6IHhCch1KjK3KcpSnudlvWj'
    b'UYIqzfaWESKhDvIIfQvDSODWTsqlv7jLXam/+f1K2vDeV/TYezgJ2pQXQe/KF7yoT6nbaRoSTYOab72FPEElt1WQxiiBMOkO'
    b'PNY+IwG88hvs3oWtV2OUrv2mI8XR/UHtLbdH95UjRvtP5Y3qK0iXgfnrI4MD3ZrCE0cAOX+pUhvosmIHyTVpegEN2XcvdLsm'
    b'LQui1Y3jQcTa8YcDgT9jdBKMhZJkl0aClcVBjrrxALL1advrNaH4Al0HV9sCk/b3h/V9AJdgiPpRppzImiQzzQQkWXp1uzU4'
    b'etEyMetKCa4TaACqfbfCWNCc/Bgd1+PE2CdRxrFQkoXfG+9ItUrWNFMb1hlOTBy+CNn+RPYqJKttAYp8pQRV8RiYsoG0yB4/'
    b'0CSOfgxHuwOhlv9Sqo9Ap6vuVlVJe28JDi25zXNIugt6IfUek2q9a7CvvCPEUfvYbQvbraqyfca/BT785gVCYEfWoAfNFE8O'
    b'Q7hdoSq2RZ+B5hR4pX4LYCiR8PFiYXLgcNexKXqHuPx5tF65z/ecGYhhzkbtnkd1T4OO70mz4fc9nAMZOdkiel7uPUNABxDc'
    b'Y2WuJpyQXK2HqOGXMleLWrT1SvyiofF0i/0EczUwKNa6+2IoEsHISGkgjNYsyiNmQQ5hh7mrQakY6Hhf/gL0KdkPkJq8rgnk'
    b'sVYWyoGtvz9KleHC2YLVqfoUGHRSSTiPMA7nnvDE66gknC0eZ1WqYnr4vaufQ+V64jk6moS2Am/AkS3zmOnIXuzBtf8apX6D'
    b'vCN6QWe1UAfOPrWfUNMs2wNtrxVH5p2dKTntgdvX3Ia9uWRJUQI2+ZT/4eIxJvv+EQV2HQo+OEIfYB1KRUh5o9lUW1RwFRJM'
    b'yj+HJOVd/jDlnEMeo5/8Yspx5N0+Ux6uvC3QOTCXcrpR3+rioe1ldUxI3iOmWJ1tKUIdY9JvdXbzq7Bk3fW78Vms3y3P0t6W'
    b'Sj7GjKXzYLMhR4Z9BK7CPx419uItZfX6FpwJDxvHdczCEQUrRUdnhVNdd86KY03A2B54hwZoR9teq1bQZxGUs31gFJFrEVNy'
    b'rbjRxO51dIol3jP1rIBjMpBEf/m4v59aiuhGWboi82knt2A7+S9cQdcTlD2xOJMh3SAOU8ZDJS+7mk8bCrpyubjriZeF4Pz7'
    b'DDY8lBSgfGKY7Y1ZXVPuRlC/dGhHA9Qn6Ry0K/Bgc1v+0FCMtuRXg8dkr8Bca1ZuIel8QFuaG9W/3L8ZRPBSO/axDSiurXSI'
    b'sFIWq3ssjeqmhzbrHks1xiNZ/IgeD+S09uQbdAdAdVMeoPAdmERzBRHs7Zr8Bo6miJLcH4nSMeA6LSPlOsz+ii6iSUiUCFHW'
    b'TyHdgh0JtA0Sp7i0bx/GGbx6QdxQjqN78NDs7de8D8ia5Q39jdS/i32MKdaV08uY0xsPGzmpuytwf+vhfyKH+vHlfdTdbzxD'
    b'GRP+dsRf+bDhBezG0HbYAzdqe7rTZGCiIz0SvYuJ7n642wNo1Ip7oluKlavxa3RoMdjl3ZcANlgsoHG+B42PkUYfgwaNrXVC'
    b'OPcEv2oJ7kTWXv2nXlzoXTOkvuCwKd7wci2UVRcr8SHoPn5ljx0Wq25q3kxOod+O9BUv+BtfgYdQ5PSjNJ9fofu6jcp5k7ip'
    b'Ak/ZLP8HxZBZHkVnH9ah5/GVVg3ADBRrfJdWNGzW5YtBaBq0KSt0ZXDXaXn/wI1k8cEq/HIzRhFrFZ+gkDWkQ0NWBKsb90zp'
    b'MXrwTO1vcNk/BesZsZkcYCkhQWDQe+P28Tqk5v6GplxOI5WmHHIBcEBzQM9PHV4OcgA8B2RzAMMdfb8NRVbvqBYV3Nun5B6A'
    b'Yf0emq0gHVOwWrB2MUPtsXwMUQD+6Y35WGXks4NvuPvezTiLGJDmcnkfmIk/40Z2dXccQKV0VgEDmLvlcXzHetpFKe72MjfG'
    b'7rnHzFy16j1WcIfALZXixN0mh0++JO/hu3CjjNtX/rlFlQYM8EcFnL78crT7/jqdKMnRix8DTTk9FWk0FCYj4KxTcussPwnb'
    b'Q5OSlTi1YVFKdX2OqM5DXTP5zdWJFhNfZ0W1WZpHp5rhga1fnaPTNOvpUx2OmOpOGwsL8MvC2KewA5nwFEU/iCGPCPUOujfw'
    b'U5jcyG/DTaThezArv53n78SpjA/QguCRiurkVqXzMnG119ivPMjezv6FKHvM+vwPxtcz5oNnYjSg81GyC7cn55fi7ki2D3ch'
    b'N9rKP4vGPcne7u3JVcHtyfb9ET7GKddjLLw3RTxSTvn2EpoWth+CwX3rmTPsKKtGObZoY97SNybjN122bwdmeA+dr1vi7dqS'
    b'HKT0HLrHZalkTPSJB31v5eDXu8LOhHRB1cfPaefQCgVCcgYbe1xdjaigDbyA4gckntm5R9/h2sDWE8Rvpp2MwNbJ7airwT2t'
    b'W409rfgVP9V/JTr8V+vQ7j2t2+ApW2IE9Wcp31qU8+E5c7aa5Pt0TNVcPVIhpHvF3QVJTyI/Jaim+GUDnDuSsR7cjAQJdwN4'
    b'SUek/rmpVfP9HTnCiStt007QPfJAm+88H9yUGhTSC/+6cNYtYhMqT/QmUp5YhsdEt2BDxvapbvwWG9v1ku58SH30KbB6+350'
    b'mhqZU1ML85+ijx30YWpDhXLuErA0BRXSYPx2I99E4TyYu5Fca00Pn9DC3Q3awWzaDJrkr9Y/8kT1oe3oeje/4CG9mxcLOsOo'
    b'xjCc0VY0onWhrEJ2q4nP4P5m157rsbJfKs9OqlHWXa5/gAHT17kA+y2lqR/YhMHQHPUJEelqRr+q0uUtsBr0mQxHgVMC6lrl'
    b'BEqFE1LS9Yx+VQUnf/bgLBHGrWt7DffFt2ACjjmre8djpJ1ApLj6H7R6rL738VbiqoQw+ly11jjiSlw1CADHcvGDbSEuC5nL'
    b'nadp0cExZ2PeASsWdS405WOLWj/NbTy26LR86UIF87MWuxpN9UVrwn9nNVpni7qWRt/sWz0EkFhQZcZ9/DQcPIsnZWnad8a2'
    b'79fMevAkd6PmBSE3P21GU1sXKnrWYRoqKlSL0pkpRaAcPZ8IXYd4bfwRlSFmGfZDVJOgbMdewadUnH0pQ/EJrMTSXxBK+9Ck'
    b'Win5YooVIDWKrb++EBT8qKVBin23UBCPqodou6O68Xc0gm2Ad9r2h7C+GwRWLfUjHW7Qsl5Bf9Du9bRjnJoW1qpNewV9EMxY'
    b'nTwQ/LqUo6wEc9t7lR7gJ6WCUb4YyQUstcYUc389SuoGcKOaP8c1Cp0PyjH6W4THgKT2oI/X/DCuW9mvdM4VCxbjrGbnHPlq'
    b'ZEiy5u1AhTE1Y1ChvB2oF6ZmnHVXxzwJro/SYcpxYuTE+pH7qOjZgzh982NnU7QqcJ/IDuv9hAqP/n8T1QhdDU3++6pJ1Uz+'
    b'KeoYFYnFjFR+gBJKKfYAoztWhqXw36aO4fgervisdMrSFbwEERJVq2531pA0loX7++KUUqpR/K7CrvsvCGETdsdjimgnPY2Y'
    b'CEkdX1GkEzOIiMpimkdo0IRHMP6G1i9YiK3olGPfqnSGSJHQe+xohXf+a1hFuWax7y//2qw0ivQ6Ukw5yErwrdJhXh7SXSvf'
    b'99NrxdViiMdg8Bs/MNhO0l8kep7ooYsY5Vdbs8TQG4Ui4A6kutU0eQn2BPgEQN8A7A/eNDZQv4ZfoHdE60qAnvHfdNP2BFU2'
    b'wfQGrZ1+mTbGAs7hv9OpnKdeCwJmQO9OnWMzTh+qY57AWhirdC7G4BBYuj19qTdLPHNKL61/AKci7gnrhlORu2piEha0HzI3'
    b'Zr3SeE4aoHQ+JI9WatEdxXJI1zR/h/1zZ5Z0uZ4HJwowdAPvJMKn1IboxKi5bzoD1N4h/GVyJDkNza+hE7IKj53FYBNSfudf'
    b'cJmRhZFR8cv5nfjRWb6Gl+CzuGvHl32x2ah3mxwfSaEwmCtSEOIfn9+J1SBHGdYob2fo9aS2t+R34jpZ+UbjBc+F7lRNDv8T'
    b's7E0M0uz+KPUVQso+5CcAUwRemniC1B+v43c6paJANMGYZBR+oLkBz3p6T1pU9Zhj3U/XNNvLBbQ0alkPuXsoOXXiLZVA1FJ'
    b'89Af5E/QWCTJxtKjxajQ5oP6eoEn0OPSVynY9sbS/dTCGfoymGIrPc/ohPs34+je9nS8/vtajP77olnHOaWfkDwVhvUZiP+E'
    b'jeAZp5BOtI5zHAz6ozgDkG0BzHp4exwxh+pvD8KL6VZ9eUwGrgQq/n+dPX9cVFW+Fxhg0Kk7lJtaWuzTfdlWImqtkxK/f6gg'
    b'I8P4G3WAQUaHGWLmYuxKMQwDXq9Xe5nWa7Os7e1Wtm/px5aamyCW6FKLxCallVvsdln4vCgtUXrO+36/584wY9Tb3T/mzrnn'
    b'1/fcc77nnO8531+zWMI7kGDSMz/GK95B2FNYAsojLEbxvrcg4Ri8RIm9KJ93tcd4Ze5O7KKUnXSlsIaYNc8iT2P3PmTW9JQD'
    b'VeXDoLAq6YxJkjEo+57DHJ9IuzFn2+eaDOXdcnSiTfF8fGMysjNWekfmCO/IxPqpmIWc+T26dLzoo/rlHZ1paByrBm/2wnwW'
    b'07W+2EZXT7t24JH6mR14f6xDamNY3nU3evz9wyY2GZ8lu2rzAjQVzvBdCzHDE5tUc2buOrxmYXsrO4jbQ91Hrgu6j6zTBtxH'
    b'8q91CXerHiTz0gMeJO0QUkoE5kHSrUNHkVv3/Bdi3Tj+NQpsVV1HKlv3YLuUkj6/fyy8XK60y3hoPykzsQMSZDkrdimZA4jz'
    b'UQ+UoMgMa3LzemzyUojYWcbEh4BegHaniO2ygCdLWGQ8A+x2r1f8gMCh1Ys+OnTirSMUydx7Vt6pg/DGCcuUp9whXc6aM5ea'
    b'M19mVvzlvch2Ej/wDBoRHWiQ2QA+igOoTLAGDMPgRtY0q2NahPxmwtKNyBMlDJCiknGuCTHeX2iiB8YnIxdb0MLLAzWTBlYA'
    b'zVQEYU5Ygv7lhVzvL3QRQvoyZa+A3ltfJI7XacAlDOEhhVxdM77ebuK2ZU7Xi0XTJ0gyNmyZRCD9XSuyve16tKnjuUr0sGA7'
    b'4tDa7YhDs2DTFYuPie8pI6XBu5FnUF7Mi0JT7mmMSfL5FTpgAvFJC6KytQzfz4qUCRKihyL2c35iXljxnJBbhbeGqzAY4Tcm'
    b'qFyiRSRd2gvH9E+RXxxtnPowUCwdKNrQiTZp83v41xpjtjwFCCZnfQpI1uHvqp8HRAMzXvIlDmMnWnMVTqH8hFjX5b0S7U6A'
    b'okndxOvB4vp9tEOKbXDQv+3Ue58PxCa1HkEfwuLlaaYt7kUkhIDlomTjnEIp/6wMqGHuVabC93vq+nBoVgrT0busudNgHhQm'
    b'o5twbA80b7RJUXF1XdlowMRXS9aJ9QYviYE4k77Z9PYM7+EolAqAczNBA5orSl6WEgKspSQIbJUwE4HVdRrqBoVpAOyW7wC7'
    b'Rl5yYxCPEWyU8DiTCCF5wLDRRTsejm3E/4OncsWCdnb1ZGojeqh/asQyf5d0g3jce0wHtGQsHI91/xtiW4Mdsd81KbdTFfdg'
    b'FW9YyG17u1x/biABrdl8RQtnf/tldoxWYjHv8Wu3Mf6rZxBnhjiieC1hs0SWaRK1K3+z0GwRxnnaE346DZ2lhN6xA37+TkTY'
    b'b4oBgyEXlHkWdCPsni22L5Prqz6aFiHlX4CG9CrZFtWo4kS60EgFCMykEh78P7Pgl6EQ9qg7YBPVXYLPwQTy6H6OznmwfU5A'
    b'lya7e/AVekvuJSfhZ9HR9sH1ONUohUUfj+aOt0ao0ii+PogSrvNeihKukdZqbr/ZM9KHcva3SlRazJ8gQvUER8zSSpRdFHTq'
    b'N/vRoPmD61UDpLqDqmnPW6Htx8lpOSxSXNtIZFL3ASSAjpPz8rsohK7jDRTC++RkCuF1MVrTNHzoni1dKy34Dzk3QjxMFaGd'
    b'n8nHG2UMp+JClRt1vJEqSUOzFmLHwEl5NybKmgZRdaqONwxy1gXRN0R+yzFyY1QFfrbR//uz1CHUf/RRo+7D9cxCy/80I2J8'
    b'3Yw3sZ7B6XgClnsukePw8nVQqmVoyBEFiOU7C5EVyMcxys2dOP397+cm44UD34xCEbKvb0TNIPp6IS9k286ySbtQRUd8W25e'
    b'h8ef3V2Y6t+F2jsBs57yzk170Wc3Ji01+rvFo3K2X639BJ2pWDG+8Q2mwSV712siUbuGosXjK3x+tN+Y1D2QJvsGYbqgJR3R'
    b'h4nL/buMfkeURC90sjstUQvLJY2x3NBoxuxCdLrhq+rPaQYbvhJgvXcXlUssrRxebkwv9w6vEVI9l8kk0bxy72FK44Q7Wdds'
    b'5CrQFPLGyI3cxli0k5AKn7jlK0cU3tbFQTjhvCNqYAJMcon619OeqoUPELTBmaXazIEJUNiE6ZYmkg3APVIv1cEcG5TwMh1Z'
    b'ZJ3FKovsxxaVRYYGfFvd1wW4ZHGeBxNgsFNqJiMWe42/nR0h1pH2h371WobSTIDgqC4A9CMfAh30EdUC8JitHsXCQAHQ36+n'
    b'wwgOGZLSnlqCwDeTDBmDy/t20MsCaoSDOQyX/hNzKBUWnMMK1MC0jZie0SLfGRT3HopWVvmiDFHCPXBmWq4RMyZIsaJpipgx'
    b'ScpBoSopRloGsTNE0x1SNkTMkmIpW55oMlKOooGJKEAJba5Di8Oro/UFSRH0naohVerdjkOpZ49y4l+xy7TK5s/8frbsdByq'
    b'mvpGMH5dSHzrTaPxOSHxCSW/C8YnBuNV2Y6HG7Ern27ErpxBebDnO5UfrWF9eU6xrcOFZgj7MjditPsa5+PuKwxJOTMM2Tre'
    b'h7GGN4fJzCuuhHKOEfeTnKLbIdDeNhApFiviB4YnL0Caa1nycrPZvLlgU5tO9WRkRI2Dc6ojI1yB5+Bw1A8yic34Cq4edQaM'
    b'lCcB8tAF25DYMkg0gCI2XGDGlyWUJxIPYDvEh4ZYoqEJE/kGkdnDRLEyxZA/6K5C+UDzoMRJmoc2dQP52yelaunKo0+qZ17k'
    b'e0db0e2eIS+6IM8F7O5BzuS1rkmwIq7ViDq9uEavQTlbt14rmXsGeiK6pOI+STgLW7MfaOpJYhUduraizd/iIdE7xIS28ztR'
    b'kwUZw/nIbY5uKfwdF2LqCl2MAWYrXzTgEF2Bp/LgKhwV5f1iktuZEphC1xvog4Xxq8Wv8GbxRyeYDE+o0M3zVMuBBtwF67TK'
    b'XauYzEp7dEvVL0iSFna4B1i9KWq9Yrt7rvcLo1r5bdK94iXDEo17qhTP3H38d4fq7kOIFid6j2u8bZqBj8UHNKM+3RG6SZlJ'
    b'oJMbgmuEjtYI0te4oOxfqS4QXDFbIC4wFyLJga+bKxmRuLjTcxTtHBtOC9O8Bx4hi8fXHa/HAJOQj69/jHUr/ZObtJa1zxNB'
    b'r1u1ejV2q/KYx++PfsUzel/PNFM7xGEpRarSSys0Yl2vlKsVhR7pfh05VokDVHbpRKHL8K6wwTO/KNuUJKzz/EJTVFhYJCyT'
    b'hB7DRaEA72G7lZQ17MwUjy5ucnVIssaMC+OCX4xDPSetbPR7LsMOdwvf/FeMMfcaPUe5FhiH7v4eBGiaZDgl2FRoFoBmKkor'
    b'4n0tcUTwogei1QzUr+PC6n80LsiI3w7B+SYt7/PG4T3HtrzrdfWXymoik05s3a5Hecd07+XxgtJfBsmG/C7eN0QuZBAi70OC'
    b'A6CmLcwHqKe5ANS1qxl5xDfORLhMzBxo1gQEu1orvYlX854R0ldsHh9HliIboxDAk2gVmG+8iK5iKAxrqTVMNFjDBZV4+Rn1'
    b'T6DmWe/FL0mV19yDYsvbsnqIi/VJSwLpMH7kHSmtuZbpeKI2ZFCsGAXExUsBEXFqubRjXkDnCQZ199FCf1f/JvRPY9IbTgo5'
    b'akfnSC6Nz+/+seeKyWw0CpPlzTqD0IMX0L3iJfFD5YuP/f7+uVDMcyUtfWGeMBETPlSquiB6KkQbTvEN06MDvSg8AD2Yac5f'
    b'yftiowM9OGVV4F54MDbYg5G872N4k9L1mPAeBOdnwMCdhMA36XVavrE1lnUl3uFKWT3IhfktBG8b9g5P4Xc+E4tkRg+1Usl+'
    b'Gg6f/TshynCS9+2BXjWYYXCXRIwO7j24Kro0otAJH7o8zShMg6Lssr9uJUOrAgRk0ooP4YzrT4M3T11nblZannAz68/VWmXp'
    b'SjzDsvPc+KPQBTeybMsKFmYIdZBDzrgimz7xDkfwe1q9lyP5PWitP847UsD7vogJdMh4FeJHMWGI/G4MiVRiSntMqF+D38ew'
    b'M2ARCrAA/rOKNnKmaOP+GjhN9D+CMTgred/EGGpQYYEJsHgcy8m+c/eKwDBYMTrU2nxkmXTNdOZhypeLiYu1+IUr9sEXzoth'
    b'3ZobNdqbKH4rmTQ4PH9A7L9ctDA/i/e9hDe5y3UGcw/vmxxFsx5OrSj56ZYydOJR/vXetr/rxdNxn8AyDp3jOxvNPDn1wP/z'
    b'3/qRQDkRHdLkT5cHmvxy9A80eTckio+XsZOxcvc70OqGIPY9uTwwfx3RofN3PeXo8Z4b8db1RMC2LRixtAV7qQlVNvnXTbpN'
    b'3WURXWLTHfSaca3YxLR9xSbU/RWbHqEn7btNuL+J2TPEIWUBrBj9E0kftStSEKCgLunMptYykZTIEMi32KYnqyhLT6TYhGp+'
    b'jGKCuQzkkvkc6umcxc05C3Wg8lE/qH6LKtUDifF73Ey1ZwfTTYwnJUTeJwHuIxefvkyJwnvhVd432ZaCU1ppWI4uO3OpxUjl'
    b'SU2kEt+Uqeo4E16piqtJJ7xvMv3JHViDOwcrSMOmN2HTB34GjY8WJmLHwF62h3UJdlD/TmKg98TyvsuIBnuQ13UQTSf0H4n8'
    b'R7605+mQL32CdRp+7D71Y1GZTHl9GRKsPWLTczQm2JP8ozA0L6qdbD2CDJyuCN4nRLEY3zLiYiNnUeFx9uLNpOdydmFajmAP'
    b'Il2lOYB0yVGhy1ViFCrI1XMBzV2t99B2ZHKIDY30rhMbthKRGKOC2w0Eef+lSJo+jU2RbMtp3AjHMNmkxXUzK3J0Shkiafcx'
    b'pResALoyUsVeMb9T+agogMC/jQxF4KeQefSAFgDuJu5xJ+1oYqS6XLon4PT8OU7JHI0hC6Yk8U8ytFhTKZXoMfyJb6SV8ZaL'
    b'7am+lr18YxK8zc+GxSgNcnzTnuqe/E32Fq37ejaG0CYysK40vABnvUOfaV2YnBCajKZTlNIX8Ca37Yvx3s9jIds41+Tyi9lb'
    b'WiPc8cGMcsE4ZQGrhcda6iJDa0EL8MpUSL7YzgGl7L4Zsk04iNdBruiDN3ABnMJevvg8y1UfQbkmHpzMck0Ky3UKDZGeqb3B'
    b'69dsDm3EVOV1tTw3hW9EKwVQx40Hb0TbJHoI3nRwCqvuprDqGqBQP0pMvEFKQNl6IA4/FD9oU+LbPtWKn3jPRZzq93xKN2ZN'
    b'pGPU6/2Lvk2J9J5D2W/P53iT6Y4+0kpJcSel/N6f8FxuSVyX+GHb36PjOqAs5KDXgdi2v8d4PkPbNhCrwdi43rhhMXsLrEPZ'
    b'Cf3of0wSeuU96Z0vaWATEO/XiUDMVenFFRqprlecF7gk+dRwsj8NXRq6NJ4rhQV5WYKO7eW5v/T7B4o8V4rSliwW7marZkWh'
    b'epuyIKhYN1tqmMJOJjNgq4YNdDGWV0ofg9I30Ib7EZyb+/cM+/2Aif37v6E7MebIL+RurVgLZ2yT7J367ksalQQfWer3r12H'
    b'eHkpTJeP9/XT6UV+GSUjD3bTZMMJKF6UX0YNMLFhO8WR0GLDED0H6YmWksWGbyk8TM8pFEPGARpQsU5sWEFPIznaOL9fvHhw'
    b'Bt50vIxuBM7vTzohXhS3kRjLtjzyTEOLJmlCittIUXHbCnquoed6epKW4zbylbCNfCVs20pP0kvfVh/0cEOz6Px+vDPsJbmI'
    b'n5hH5SJCuCniMOOn9Akk/yvQ5fUaINnx0JZ/WEoRi1vF82LWAWVlPjkEiX6otDHCLxzwC63LpfzDKB+NTueUccuQ5BCzXuUb'
    b'/0zr47GkM4qwlJRwJfOruCYegJWXRAWakBnJFzW9yCwi7Kh/BrUe+JkdfMP9VBbN/iTCbwMebNZp0EgEhubB0iy8im8aKeuw'
    b'9Ni3EWx3x/ttw+Pf0gaFUrNix+0NiN7e4TK++TdE+/6Zn3HsPL/mYZXP1JBAyg1/hOA2xgZb2Q0/NDNwAvYFVcFav6OR8Vtq'
    b'rDIcZ/IPi2Y0myDsg0fds6jy/RyaUngRNe1blLQ+ZCZldaC8VD7aS6hs4eMbkJkGs0eqO4vWMF5E5fvn0C7Bs2hQYZ/4MjLS'
    b'xEPIehu4C3cqtAvxAuPAxT/DOHnxjzOuXfwhxoGLf5hx3+JfnqTGk4Ab9W8dlZ+ilk9Qy09X892hlmNsOD3gCsdiGuZiDQ0d'
    b'2HnUkegCR/zjbe3ekbIaLY7v0Jog/iDDK3BthIfgZ114En3FRZongZMoWRFQpi9mFx69yv1LmHZJu+xpjf9LBPq0O+OeoU7E'
    b'KOFmwysIVrhB7FBSClAs7HYvti0ZLxnQiIc+n2hxOOJ+iUf70ZtZue4srIzDytFP/X7/K3NJhm45ZB296Axeq41UY0PHQUOX'
    b'yvla7+AkqDYNsWuhVjKwoUcU0O+qZ4QQoMBSRAnitPEzOvgiiaEscrNmwv6K27GSukjlY2HJRxifVdoK/3ILqv5H6y/8iZOO'
    b'6Els9CzjecajdYa1iGXSdiqwVnpINTmA5Ir0GJZ+qp6dwFHiGpsSnzUoZ53zHtcYpYJv/e/LWcgKP4vhLsMnQp9sHVo5KtWr'
    b'p0+9BZ5GMX9YeWKheh3wZR5rrFbKH6bb+OH3/P5Vq+laYVvaVCz65/uwaB88G1vdKdJSbUuEr9t9t1S4AP5wVnqfwFkxM33e'
    b'z6cIN8L7ogVJrUTZ4Ax+vJWf2cZnHQ3xsMo6/wGqVr4v0PlToGYpQqrVwEkUEeRSLqO23o4eWvQcV7jcL/TS6g2DPqTck0cO'
    b'kUjYlgyloNQ034jEo4pCQAquYnry4hAKGSmXsMgRvHDioPE7kWYF+vOO+QU64VbArp2PkOh06Wb8guZXWVcjPahvPqC+9HmP'
    b'MMK29vZmRq93jFoj8arWGXC56AhYXsCBHCJc6TrPF58iqwtrTvIzTqlGMeC35igWrlCZoihM71XtSLSpOvverWri4IBZ2rmA'
    b'0c2Lb+tg96Xpo7DQ/sNaSbWDgcuVxKpFDCMsI1l9ad9VkYNy/ln5l/V7iQs6aRdn8ryNlgPE/B4/KvYCjjETAMalMF/97wMR'
    b'0PyESs2EoBgO6X4nDukhJ5kXQqs1wiS8pK6bQPe+5HQtS4+OG6fmEF3cjrvAkPIZKjujzYJBsW6CVDckCpNk76zDv+aQBWNW'
    b'xDqdaNaqKllBA/UpBGvJ/w/rpexQWJvHgmV8+gdgKR85kCHS5/Cr+jdkr351dtBe/UNz3+XIXD16kQMk3M28ksmP3vwUMkyV'
    b'3sWqCP+/UWzEU6j/uZg5MHwUufzi2zDvXqZc0ER2Jli5EJln/O6jvjPicSZgmOrzB4gjsXkfMU6bnyUW61Xat01MUYl/7dFn'
    b'VQdpvcreY2FW71XWmiRoTcrXldiTGvg+xZdFUBsHSFRQyqargY+RSCG1VfGSMn5xQFARzVIFfNrtzw2cYF6ig5iOE26VW4Ly'
    b'g4AyF8+/AM/HSdquYRglqRpQ6GjgesNjGCdsgTEzUIJwHwSTTrSdi0xG22+bfyQV698b8LZptz4RiTWmei8lCH0S5U1ldXmH'
    b'b3RHe4ezhbv51xpQaGeBZnNc/SESKqu5Xn48tCGfnH9hQNPInCtF5AL1dk0otagM2pHuuWgnumc64hVgBGxTWT3ieaU8k7jt'
    b'SISuP8ncEfR6L0WJ+V3bHssjk2r1IxGbs1FmwXxOeekkuX8alWUQj17snmZWGs+4I5Na47rkHSjLwHSqULAU5tkEXMGVYyZy'
    b'N4ya+b3opAEOvcacA3TZGtjkCDEzsa3HF9sZYs4DrHwrAzZlc0fSGfFtZfZJFF9HRTE0NvUtGZlCasV8mDHmP3jv3LSsTnc1'
    b'swAg7+n6jQ3l9Te13xzRIeUfM/q7vSNRm29CS3wfyHta/jgt4j0FjhlGv3BMytf6uwfuhHoz9x7jE7MOV/8YJTtaVWGUCYVy'
    b'U/3paaoWCMsOK8kxuYl56c7wjsBpsgZZ8Fmd9ElQL4yA2JHU3b8IO7aDEKv/XggLLmv1nNkzy+x2LsfqTnPVOkoXW2tRt9CK'
    b'EcttjjLn5qKKaqulzFjtLLW6XAvLuEyL27LGFDQrWWSrtJrczqo1VofbWj1zs6Xme3NUWqs3WCnHZpujspLgQrrDalcbgZak'
    b'82wl1Zbq2jTOaLfUmpyCoyyNGzViWWStrHJWW+w5dpu7tIL76U8TM5wOl1BpKbFbXWR9O9FVarHjKyS4oU2J1vsEWxUaw5yT'
    b'aCt1OjDaYnNYq8m/gFBVZa9dCNEcpn2v6Uw32StlnhXIfKljE/aSaywb5d+fYLVUl1YkLhWs1bVjpS+xuG1OR2KGpQr/xzRv'
    b'b7NW/1B6ht3icv1QBgYirdRtq7F+H4DvT6Xqvz8ZP1z4oS/PtTncYyUbq601Y7YWDQ5/N55bZq2wldrHMMrOzMqqNtmvdhXx'
    b'HTcROP4WR1mJ8/5coWQ0OW1hSFaAMGZPVDidrtAGjNmZDGnG9HuwcGzvD2hQ2zUKPsNZWQktDLMAjkMUFpFVWeWuDYsxOyw1'
    b'FhtNgrD4XOdmrhCt8YZGwsws3cTlCI48G6SkW9xuuzXXnJkIvzxLLcBKs9tri6yWSppdwdmTGBbNZTmslWPlCo/n6OkKJgMA'
    b'p+CGpcVtLXU7qxOvSk4sclYlBqYxaxnDsQzm6STRVOqstqZv4OzWcneiBRrEoFSjEeREK4JmEQw7yJnIwjKozBbSYRRLeO+o'
    b'DXdDEpaDOSEpcIwZW14eHp1pteAswWU0LD5tzNh0p9t1dcUUB9Ve7QMlUENwkmPG4EuepQS+NrCuwTelW8o2ADTyQhBc7tCJ'
    b'KKC/eWFBlaUUugKwrMrpgG4hy8noCoGZQ7ZBpkxbJQdbAtlItlXiSk7YCf+AH4Eg82qAWQS3s9Ba6qzBFU5NzLAjfuUiGuc6'
    b'hWrOardV2hy0DhVzLqGq2lppKa0t5jZUW9DtTjFXYtuwrsTpchVzlZaydRsslVYIQj6by+bYACEHVuC2lhVzqy2Vlc4EbrUb'
    b'8MuVwCXdBVFltvJyW6lgd9cmcFaLC+qrsFRD3jJruQViIUels8yagA5iaqwuLAxthL8S6Ef4cwAqArhw5LCiQ4TwgbTbsXe+'
    b'k212eBRi/3fyZZDnmavqg44Lj4FxKBsrVyX0XOlVUGgBuMqrDmuhyWqHmWUt49SWBN9XwlCQYe5sm92ufg0GAy1mUUHEUqNH'
    b'txbow+ALLt9GdH+C6zUFAm1BbGUrMb3m4aI2msigBl4DkNE7BLTEmnV/GjdKQ2Q7axiW0TPNUaYCT2SxrgqrPUBEmHKBdDFa'
    b'3BXZ1c7KhZl5Npd7eQgFkQEIVW1JtwMqVjshgwMQ3WInJ08h73mIHaERaYBqYRnwW3DIw3JlBrEvrHKbQ3CHV4fTNunqiNkU'
    b'kQvUlup1KuQ1pAoWcxUoFjla7ej7bA761w1zx4W7JGFOIWQooP5zhfQxLSWcqRRWVvsym3UzUFIYDC7HwVU3WCLfiXVgXyai'
    b'660N1UiuJWaV2XAxD6kYMpjstjK2CYdEGq3VpbTu/BMws21We1lBOWb+Hvvoq/H77yx3VlcWk/8nbeymjWH287kCLo9L5wq5'
    b'LC6NWwzPQm4dvRkhPo1bCW/ZlCeT0r5jf/8fKI9vSzkzPE1cER4nr9GNHxcbE81FRcdq43RcRGTMuPHXXPtP24cHivxf9g9W'
    b'SaN1Zwl0/A9W8Y+U/1f8mwXbf1Xh268qP2uWK2FLwqxZsxKyAlH1P+QXKJSaQQI39B1J1vDV125he+ms4Po1a9bMWaH1w9np'
    b'wfAW1eeMOz1tAQRSOG7fEfilvNP54pE5c3bBe33KxNfRgv7cDI7TZbTFTZlfeODmezmuAd63Z3D1z2S+05mXPGeOC/J2Z5SX'
    b'/+3edzp1KUZ5YnJ5+b+nDC49kNz+dUXKgZujU3Ye/freM/yJ1Lc/Lk15eFxMSuvDHiiTkLpmZ/q9zuu8AKMjHeClQlw65E1e'
    b's/Mo1NWJ7Uo2vJqb/FZCa8qcOXNSbvFtSplb/7P5ED4C4SPjTv8qGT4Jvqk+HdoCbauHX2uq2WyG/1Sor/6twaXzoC3zkqG+'
    b'5NO/qgK4D6VBGsb9wXldFMBuTfk/HgOVew=='
))

PREVIOUS_ENTRIES[PREVIOUS_SUPPLY_COMBAT_HUD_SHA256] = ENTRIES

PREVIOUS_ENTRIES[PREVIOUS_SUPPLY_TEAM_MARKER_SHA256] = {
    'sandbox_controls_page': 0x4b2a684,
    'sandbox_battle_fov': 0x4b2a349,
    'sandbox_marker_visible': 0x4b2a381,
    'sandbox_zoom_changed': 0x4b2a870,
    'sandbox_particle_update_queue': 0x4b291b5,
    'sandbox_tracer_update': 0x4b28e0e,
    'sandbox_tracer_position': 0x4b28e83,
    'sandbox_scene_shader_clock': 0x4b29233,
    'sandbox_load_keyboard': 0x4b289ef,
    'sandbox_save_keyboard': 0x4b28a34,
    'boss_stock_panel': 0x4b24537,
    'boss_screen_root': 0x4b244dd,
    'sandbox_boss_menu_open': 0x4b22300,
    'sandbox_keep_replay_markers': 0x4b20658,
    'sandbox_graphics_page': 0x4b2102f,
    'sandbox_blur_material': 0x4b2a3d9,
    'sandbox_scene_graded_blit': 0x4b2a618,
    'sandbox_scene_blit': 0x4b2a5ac,
    'sandbox_refresh_score': 0x4b201ca,
    'sandbox_message': 0x4b292c2,
    'sandbox_reset': 0x4b29e42,
    'sandbox_frame': 0x4b202ce,
    'sandbox_compute_marker': 0x4b2a1b1,
    'sandbox_draw': 0x4b206ba,
    'sandbox_mouse_hook': 0x4b1ea0c,
    'sandbox_binding_menu': 0x4b28b0d,
    'sandbox_binding_caption': 0x4b20019,
    'sandbox_binding_name': 0x4b1fb67,
    'sandbox_set_binding': 0x4b200aa,
    'sandbox_reset_bindings': 0x4b20054,
    'sandbox_controls_version': 0x4b28ab2,
    'sandbox_migrate_controls': 0x4b28a63,
    'sandbox_minimap_extent': 0x4b25617,
    'sandbox_scene_particles': 0x4b28fcc,
    'sandbox_open_replay_folder': 0x4b28c7c,
    'sandbox_scene_animation': 0x4b28f6c,
    'sandbox_scene_wind': 0x4b28f84,
    'sandbox_scene_wave': 0x4b28f9c,
    'sandbox_scene_trees': 0x4b28fb4,
    'sandbox_notice_attach': 0x4b20249,
    'sandbox_notice_detach': 0x4b20288,
    'sandbox_project_markers': 0x4b204fa,
    'sandbox_gun_marker': 0x4b29f6b,
    'sandbox_blur_slider': 0x4b21112,
    'sandbox_training_roster_added': 0x4b24483,
    'room_header_description': 0x4b20cd3,
    'room_load_description': 0x4b20b4f,
    'room_get_description': 0x4b20e51,
    'sandbox_move': 0x4b2037b,
    'sandbox_stop': 0x4b20484,
    'sandbox_start_healing_aura': 0x4b2a9f2,
    'sandbox_start_supply_aura': 0x4b2a9fb,
    'sandbox_zoom_migration': 0x4b255f4,
    'sandbox_particle_lifetime': 0x4b25560,
    'sandbox_spread_ring': 0x4b25596,
    'sandbox_setup_reply': 0x4b255b2,
}

PREVIOUS_ENTRIES[PREVIOUS_SUPPLY_ALIGNMENT_SHA256] = {
    'sandbox_controls_page': 0x4b2a6ae,
    'sandbox_battle_fov': 0x4b2a373,
    'sandbox_marker_visible': 0x4b2a3ab,
    'sandbox_zoom_changed': 0x4b2a89a,
    'sandbox_particle_update_queue': 0x4b29225,
    'sandbox_tracer_update': 0x4b28e7e,
    'sandbox_tracer_position': 0x4b28ef3,
    'sandbox_scene_shader_clock': 0x4b292a3,
    'sandbox_load_keyboard': 0x4b28a5f,
    'sandbox_save_keyboard': 0x4b28aa4,
    'boss_stock_panel': 0x4b24537,
    'boss_screen_root': 0x4b244dd,
    'sandbox_boss_menu_open': 0x4b22300,
    'sandbox_keep_replay_markers': 0x4b20674,
    'sandbox_graphics_page': 0x4b2104b,
    'sandbox_blur_material': 0x4b2a403,
    'sandbox_scene_graded_blit': 0x4b2a642,
    'sandbox_scene_blit': 0x4b2a5d6,
    'sandbox_refresh_score': 0x4b201d0,
    'sandbox_message': 0x4b29332,
    'sandbox_reset': 0x4b29e6c,
    'sandbox_frame': 0x4b202d4,
    'sandbox_compute_marker': 0x4b2a1db,
    'sandbox_draw': 0x4b206d6,
    'sandbox_mouse_hook': 0x4b1ea0c,
    'sandbox_binding_menu': 0x4b28b7d,
    'sandbox_binding_caption': 0x4b2001f,
    'sandbox_binding_name': 0x4b1fb6d,
    'sandbox_set_binding': 0x4b200b0,
    'sandbox_reset_bindings': 0x4b2005a,
    'sandbox_controls_version': 0x4b28b22,
    'sandbox_migrate_controls': 0x4b28ad3,
    'sandbox_minimap_extent': 0x4b25617,
    'sandbox_scene_particles': 0x4b2903c,
    'sandbox_open_replay_folder': 0x4b28cec,
    'sandbox_scene_animation': 0x4b28fdc,
    'sandbox_scene_wind': 0x4b28ff4,
    'sandbox_scene_wave': 0x4b2900c,
    'sandbox_scene_trees': 0x4b29024,
    'sandbox_notice_attach': 0x4b2024f,
    'sandbox_notice_detach': 0x4b2028e,
    'sandbox_project_markers': 0x4b20516,
    'sandbox_gun_marker': 0x4b29f95,
    'sandbox_blur_slider': 0x4b2112e,
    'sandbox_training_roster_added': 0x4b24483,
    'room_header_description': 0x4b20cef,
    'room_load_description': 0x4b20b6b,
    'room_get_description': 0x4b20e6d,
    'sandbox_move': 0x4b20397,
    'sandbox_stop': 0x4b204a0,
    'sandbox_start_healing_aura': 0x4b2aa1c,
    'sandbox_start_supply_aura': 0x4b2aa25,
    'sandbox_zoom_migration': 0x4b255f4,
    'sandbox_particle_lifetime': 0x4b25560,
    'sandbox_spread_ring': 0x4b25596,
    'sandbox_setup_reply': 0x4b255b2,
}

# Generated from sandbox_client.c by build_blob() with GCC 14.2.0.
ENTRIES = {
    'sandbox_controls_page': 0x4b2a6e8,
    'sandbox_battle_fov': 0x4b2a3ad,
    'sandbox_marker_visible': 0x4b2a3e5,
    'sandbox_zoom_changed': 0x4b2a8d4,
    'sandbox_particle_update_queue': 0x4b2925f,
    'sandbox_tracer_update': 0x4b28eb8,
    'sandbox_tracer_position': 0x4b28f2d,
    'sandbox_scene_shader_clock': 0x4b292dd,
    'sandbox_load_keyboard': 0x4b28a6f,
    'sandbox_save_keyboard': 0x4b28ab4,
    'boss_stock_panel': 0x4b24537,
    'boss_screen_root': 0x4b244dd,
    'sandbox_boss_menu_open': 0x4b22300,
    'sandbox_keep_replay_markers': 0x4b206cd,
    'sandbox_graphics_page': 0x4b210a4,
    'sandbox_blur_material': 0x4b2a43d,
    'sandbox_scene_graded_blit': 0x4b2a67c,
    'sandbox_scene_blit': 0x4b2a610,
    'sandbox_refresh_score': 0x4b20229,
    'sandbox_message': 0x4b2936c,
    'sandbox_reset': 0x4b29ea6,
    'sandbox_frame': 0x4b2032d,
    'sandbox_compute_marker': 0x4b2a215,
    'sandbox_draw': 0x4b2072f,
    'sandbox_mouse_hook': 0x4b1ea0c,
    'sandbox_binding_menu': 0x4b28bb7,
    'sandbox_binding_caption': 0x4b20078,
    'sandbox_binding_name': 0x4b1fbc6,
    'sandbox_set_binding': 0x4b20109,
    'sandbox_reset_bindings': 0x4b200b3,
    'sandbox_controls_version': 0x4b28b5c,
    'sandbox_migrate_controls': 0x4b28b0d,
    'sandbox_minimap_extent': 0x4b25627,
    'sandbox_scene_particles': 0x4b29076,
    'sandbox_open_replay_folder': 0x4b28d26,
    'sandbox_scene_animation': 0x4b29016,
    'sandbox_scene_wind': 0x4b2902e,
    'sandbox_scene_wave': 0x4b29046,
    'sandbox_scene_trees': 0x4b2905e,
    'sandbox_notice_attach': 0x4b202a8,
    'sandbox_notice_detach': 0x4b202e7,
    'sandbox_project_markers': 0x4b2056f,
    'sandbox_gun_marker': 0x4b29fcf,
    'sandbox_blur_slider': 0x4b21187,
    'sandbox_training_roster_added': 0x4b24483,
    'room_header_description': 0x4b20d48,
    'room_load_description': 0x4b20bc4,
    'room_get_description': 0x4b20ec6,
    'sandbox_move': 0x4b203f0,
    'sandbox_stop': 0x4b204f9,
    'sandbox_start_healing_aura': 0x4b2aab8,
    'sandbox_start_supply_aura': 0x4b2aac1,
    'sandbox_zoom_migration': 0x4b25604,
    'sandbox_options_loaded': 0x4b255f4,
    'sandbox_particle_lifetime': 0x4b25560,
    'sandbox_spread_ring': 0x4b25596,
    'sandbox_setup_reply': 0x4b255b2,
}

BLOB = zlib.decompress(base64.b64decode(
    b'eNrsvX1YVVX2OH4uXOSCV8+lyKgssWjCcpJbNuNNm1C4QuktFK/i62hJ+a6D54i9kODhIpvdMSZ8aaY3P6NNTjmTk6QolJeX'
    b'AMsKlUlUSiqqQ5cKpRDRvN+11jmXF7Om+f35e+J5OPectdfee+2111577be1NQH+0n4b8tW/zZWT/LLVL1s0ze/3p2hPDBUE'
    b'pco6vWXh7rPn3OzzVFYZUrh4qMlf5/FKVrUo/o8vC6x85mz/p3bvzNmVbnGaN6fCljnUxD6flqpmWVil6tSUVpsY4dT8v0/x'
    b'HxZtTo01iBHBanrnzD9CDEBkH0xNhYQXCQuygY5FwYuERaYF8JY92V8Yf2pZsNLpl812r8/Oqu1e5mxTnW2LhBQgctpUf9EG'
    b'QGA18BLdvizY45eOcqfF4WwTN3jF3V41/buZc4xcpmoDYgUhp/oKeKbmtDZABswTB6UMiau9wcQ2DodXpo7EpycWnp4D0qqS'
    b'EMCyH2BPvv04wie+nR2vdIry12pe9DZBUF8YuRUTiYEw9TGLuDuYb6R3dTU+zW+bIXYKp0y0yylhTH4GsO5KuzfnTcRKHTfB'
    b'DrTqIb6QBMc5eY/dq741BlKu8SQC0ESEjqLoY+gZj6knhTJPNL7kRccjwmB4F3cP4SqWg2/EPNWE2w3iPAvg6X8D37W0C36/'
    b'8iYChDTpD4tPRKmUONCJSZgqeYJNtAUrrVE8NZIlxtjYlJhIMcIcY6RMvNGT8tdxIiHJUSPnqi8kAslqwiXJul2PrHqSe4h7'
    b'4vZp2sEfkBYsusBVDEuTInnu98jsZKUzKzNUefz7bHHVEPthRpyFOhmi55ngqJRfDlQv9+jVhig1njRMDlhfcg9wTrkQLkWo'
    b'4+9lFXavcsEsbvYOq2B1zDMLkECYPHMpynx4hhF2f9laQ4Gp8OkbqFywrgpTx1+hR1DexBwE6UqDRh3KE7/P1hPKOYv5ysM4'
    b'wR2eifCUr+EU5vCk4NcA5c0pmJmYiyQv7gDup/XifjUfD9zvh9yfSlxH7mMt6AycZrC/rqUDahGlWhtzIwh1TTw8p6YqrVb+'
    b'TJv/T2bPCdFTjS3oU5OY+yY2KjOrXiDECcKC7YPhS/AXxpyGdlPp8Yq5z0O4uu69zSCr/k1Pti0L5uu92Kgq1HUNCJzM3Bpz'
    b'tfoPcbfGXa0sYZS6roUC/IdUV7u6uQlbQcIY1rbIBHjasPPAE1crivlAcbezfcz8zH5MKUQqTOrm+HGA3KaZAYlVpO38neew'
    b'NKDA2a6mNGR3jVkVtPN3+cpLgJqvbEO5fwFLA9XMGqii/VvOA31Q7qnsQ9AYk/yF33UsCwbpcH/n8ZKOGMqnjoEkv1dd300C'
    b'dQM0fOUvigPV4HB+F9AJnTPngEoImRvyqsA+99fZEesKpWQnZBgkW+2Hs0teRoUobgRJQZ1mGzcKcuQZE1P5jGS2IpLLg1ma'
    b'jc+OEiME0GcWNiN5JsuYOEcpSA4SBNNsMWLcqEo3qI3PUwsGh+eekELH3jnL4pdO2725J2bOBjJIUaJOYu+nsiNK62DmbEDV'
    b'1loDmguzjnA2Kl3z5QE1zlZs/9XORrsv1H5A6QpbNYQ7W/eHo146rCabWMOZM/bDZ84AUKmIy58S0khhrMF+uDpxwEc3njmj'
    b'jg2ChNU8oaVEIJQBjaq7kbsaJvvreutHVqPm1L28UJiqyo2p7F12CsgCFHZWVbKb3xNyKqMxEACngFj/Ee5s6KtdX7setese'
    b'eIIcDoY6uIXVQJvbNzEIC5R7GZQDi9jEnU2OJ9dG9xcEyeZ3NilZTf1ln93bcgrQ2kVbzixAFKcdEEeUrwwvwcK3HNVD1j8J'
    b'giGOqM1oOZb1RbuYltcJIvIQd8J7hLPhmLMh+6BVybIEP8SczceWNp/Maji29AsuN8gLIUtxd25QPFDiaJNmwGeNU8MqBvbi'
    b'D3dp5U0W4D19zG4Na0uBpsSsMXvhO5rNijFzZxu0QgvrZO4Gbc5t2CnauLsBO0E+u4m15edejalDyjx37UQoGzasP6DKAILk'
    b'/oAj7i4mFHaWndZ+AL3XMgS1YO8KODqVVadqD0KXm1O5HDveVgtztWlzOqGpnGJd6jOCEC+EDDv5bzNUKFDE5dZUdsL/IaRA'
    b'idTEDxeov4IGkRzH8ptREA6tS45fl5JY6d47Hz+hBz+ixTxEdaEkmlBStCpdFyZEsgQbS7CyBDNLsLCEWJYwkiVEs4TBLCGK'
    b'JTzOElYzJTkKoiiJ9JxIz+3X4HP4YHzuvAYTxg4zeD4EKt7BdyUHg0b8ukYpEfQ/CD4MCSAnlLIr8dlMTyslNpKexCcliZ4T'
    b'6VmFtCuRSK9io2cUPc30FOhZSzjn6f05en+GnhuwopViI39WNBIxiobTM5aeMfQcQ89R9OykZxs9V9BzAT23mzCtMpOe1kxD'
    b'9lMneQ6D9jnhW87K2YdqdtWQ7GBHkPwNf9QMFsmXak7aijXBjlD5I2XNYEE6uo+69FqsW0cX1C1oYamCgxS2gRKzzP+/GAwO'
    b'ns+vwBdHnfx3x2MWOcSx0iyJ7Dir1eyg+9ljFrbSPMPQi3oL/O0QbIF3DKEWOFxZHSmC5l4VxEFTlGKWWkYOdAmjBFYjByvv'
    b'QpXXOBuJFGcdc9Zj42xQ8w69gICDal7DC9g+mrC7Yc5a7j7IOrWbzkEfDJL9L+wykvqpmyYRdrM2kAKkIPsJ7mxWN80BsNbV'
    b'RbCQUlQABF6I4M8C4OAAOAPBBwNgcwD8OILfCIBDAuB1CH4hAO4H4ILQXKBpBhA6ZrYUnOT7Fj8noGGSfXe01NWC9hJ31wL9'
    b'D+vRLgfrSd30Z0zIjRXgbPCVqpuasCydWgLhqHnP6UUTc49gzu5mCIrVow+iolP0QRS9vuURbMubtuopmLrRIJdXEe3bs4hW'
    b'1zKZ0F7T0Y6fJbQ71CSruqnMYOTbAMT+rBHY7LkBCccyV2Air0BQPHM2tlgxlfuBhNoXdDlq1tafxT63+UwDKFjxLZOaUpfd'
    b'FSau+xRtvaymMeJTDfC22N0UPlZNDILabvIdYxVAw1SiQSTjo5v+sQYwtDe1ww3g6QtIExgCDeqmLzEo2cxdTSyKz25kyRZo'
    b'+slWlmzjrnqWNpglR3JXHUuOgvitnbroPKX3XEn9ANXdytxt4ls2dUZd9jkg92kUqxl1bHYz8Fud3cpAtUZy8a00k5qKBVoV'
    b'HO8btNjdHK54g9QpV9dxCle6rl0zU3wrat+dEB0sxJB9s7HdHJHHq5NM8XtRwpWuIHkzd7eComc1bJKVu9vYJBtIhwzi0qlu'
    b'+kYvYzLRKA3MXhMaLYUoNaG+YKXGolQNZ53UzLT9oN9yKo7AE1ocdEmzLfBwW+HhsomxlWLsp+3idPyvhP6pSoz9BF4/wdd2'
    b'cZJXHLE2H3qwVQPbxTkN8F8H/7W+geK0ExC/wIqdW+wR6MuiZsMjxQyPZAu1bC0Ns62ZBU/oIWBAFbAZmvm4KXxyGiMz0cxT'
    b'Z8GPBQRGS8VGW3tLQgySp4l76so1G7zOnAKPpa3t4s1eeHm5bRsN7uDzHZ4aB6QCmWm18PsU0gkY656h39nl8P6UQO/TD8E/'
    b'UJ82MxleWuDf1dYuzjoOGKlp8AWFmp4wC8JTJ8IjIQXC/gMvm5+j2LPKQVFChhEz58Ijdb5vMasdVheg72bI++avIIGDSJ2V'
    b'YqS9h/Rs0ekAVtomQMxZxwDYCIHHEDAfAIeMNKfXA/QQQhdgbpSJUTAsxOIl8HhQ8hyAgOsQawVZGPCVAPhpPvhvEhOBjIjx'
    b'wP+0d+BlqoW1sQnAnYhlSPhDQGfEfZF9TB+yRZXWWL42l7RpPV+bTy8NJVMgeb7pSdQg1iDPAeY6KNnVrEZ/cUg2tCO1KHtm'
    b'Dqrfaf7D3HVQLVpxbZ0A72oR2lrsrP9wGnfWzbgLU5FDS9Lgx/fvQNZKiQUVq2ThuYVDIKRS6bJmhvDEwvBKeNxZ6TYQoMuX'
    b'wtiThOMTEakfm1gY7jPD8069BwPyWa1yzlQaCvhXHVDKQz2HxcRjjoaVoeJrh0x1vv6LDw9SE22hptphDUanp1VGoVDWRKFQ'
    b'vk8MsEF3o65LeQYHEkU4kMD2rmCb3vynLYIwGaA0sHC2QiNbFhjuBwWG+/EwiI+n0TwM+KX7+gz1cUpimr+ovg3HJRA7ijvB'
    b'UIdxvjwQwNltOAiA3MBidzdP0+cCQIWAsPWHRBdQsO8KCAMzeVGYX9bAjsVwr9SEg4s6vS73XkfsmjZVfRNHd9pHV2J/+vmV'
    b'NF9AtgQNFO3e9lfZxlk0cAwM4XuNfufSiHc0V2d1j7zVabdP5hsxrnb8Gxjk5ujDbxwrXsk9S7Cx5v7wOI2uV+BH4g/Z+qAR'
    b'R7m7VMpl0ePq+rlbaT5hPullnIHQMi70sSGnctmSqg1Fuit/C091/HtK58BVl2lXQ7ZMtswMaVo81DRntr9psTdKzQ3GMToO'
    b'hqapj8dYlOY2f+Z5Y0JGaxqEhdfgSdpmInMWaxsXYx9czI5rj5xGTSnH2DtqEqL8Q4TBrIGtXM12oXlo0KM+3PnHloXfQwf0'
    b'2ChB+hDiafkUS3pHecwmyFN5QjR82FjXsIqcrk+AGWLeSbAJPH5qk2Cb0CDMWQNGiG7W1jibyYJLiF4EZDRydxNa6Ybyczaj'
    b'ge57kCeMUkpjdLNmu/TQokx/3UMe7yOzlVK09QRKW55kpA72fZBgpG+kXqMgHmL9ZCY6C9J+Q6OAlluCdWMao+khf+Dwlvp4'
    b'zjuQyOChdTwVrOeoM4eHgnDuzP40SLqeJwzmRTgAUdqCwLxWmoKUThPExaYXrC0YLwgdzp3mPng2wrP14IVo8YAn7kvfaV1p'
    b'Viasjoco0VJozoTVSDzCw1fGdCeQ/V02JHCjAC2uJ4lI7Qenjhq2kiLagG6w9stzPlEAkbl2bA+SohdFc+d2nYlmxbXDvCii'
    b'z7elI2GwTcxdDJkqj8XCQG8eGsqd0PfcNRsJWTcJ+ZIwHKQlnqdO4RPSgJ+qs4RNjDGDCRAZY3Rb2oudaFiUcHcZ9EksYQlL'
    b'XcGdXlC9LEGqSUBzHdi8LiEe1PbfS/T+6YWd1GlW6l3H9IPiiHczRYBvKiN4Rbv4x3KMkwgIdWLsu9g/iCOOEM4LZZTGH48T'
    b'3Ja6Qu9FbOuLKW6LOOIQ4a336t+A+hX2GBIiL6Ey1BmSA/aPGHvM6BeP651gxGwQHeiiZmEf4mqGcmKB0YzEsu46Azoi9j1g'
    b'n4064OnQy9ny9B4vYvEKveuyuerQbIBQLJwTEo+YsAS7Ksl3JTFUCoXBWyi0KXGaV4zVxNhaLu/ov3L1meoVQ8yCbPV0yKLy'
    b'2EhBDvM9WvJ7nM8KKXkF6U2NhuG5hZ0ddshRnvFHo8EhnY3Q3OB3aRMOqZtx8NcGQicF84TYFGgM7JTRHKAtwEjEHNPTILR7'
    b'bqDmgOZTzhcvNp1DK3blSJa6eho1Cu7aqdkXCkJaL+3Qo7GWX4Ya67HLemmsBS2GxhKWBDRWHGis+Lt0jeU2Zk+0kRQ1Hp7a'
    b'HS00UK4M2XnzDSZ/HTDnXoA42uQbwOirAGFr0NoRpQtexC79BWlp+VsuJhroztUsSyq7oJ2IwIS/jMBxeDQP5WsGM7BznY3a'
    b'+xoNGdRncN4YuKJotwPJmSFKp1keP020jTcrrVE0Yzo+kk+NCsyhgpT45Ub/EVaDZvTfsVVnNd4mrnuOhhdN3NmgXQ10tKCx'
    b'kHM3dQ5reJKZ5kFXKWssYuYKFSw+VxN3g5VfD2lpKlDySzJM8/jlUUYeg8iOl4f55fr/GnM/2g/YQZL5WxEt0MwbMH2/DXnz'
    b'Ljw175cG0wtNHwHT9bFtgzbXR6r+Hlahj2dhOHyX8laKiSwW9joW0mdz0K9sAfW5Ft+UfWgRCNLlyr4n6SUcK2h2y6YOv9+o'
    b'dMo+nrKfiNmPDWQfv/vjXtl/8hVlH6Z8Y2E7UQEa0VNTtWCKLNpQwcFY7Usab1Vqr32FI6hOGh1O6nQUajplhxm9zVCVuLc+'
    b'Ns0EOTRG/CC3PMuq5r334b/N08CcmAlMFnP/ipU5zcbatM++1Uf2Ym6eQDOe8T7Kydmmz1Twdfp8A02cpFoh3/vUTQ3frg12'
    b'2OREtXALjvEpkKeAHSP145OtgMazcSAHyEN58igY61zNx44ikjclPr0Go4ZBu2zTxo9ErdSGVQefJONXdfadbZqaqp0diJwI'
    b'EXUJd0J5bMylcTkKRxZOK00yRdKMHYw1GrkzGqSeO2NA+LR3PjcKo2W2ED2ZrNKo6GB5MYwPRyeYZeiLLTAo5fGxDhN0985W'
    b'pZTUOBek0LvAhrl71VhHQixpsbFfo/Jv5dPMHPr3WB7KUieyhGSeZGEJKbwfn2pmCVNYahofD4BZHPI9hS05IYa762EoyuQo'
    b'LjfhJB0UwR3Ds1qZHAn6N2RFmWLicjNzRbMsK47+ZAtzD1aqopEPgbrU2gYgI84PoCk3KDnULXO1ITucrdrJZkNCsLVBSWMC'
    b'EzM2+SoYR45OMcsRfKAjOVYOB7SUWE1uBcqybECEqtTNzjVBnlAXkP+MmXquF1lbQMByIuAxIgAGTzaRZW1hrm2okp/R5hAB'
    b'9hOsJiS7Yi2YNc/BUFVAJVQN5Izhzm3A4fl8ABE1UB4GwBsd463y9fyZaGC35wRYy8HqU2P+uTLYUStZ1adWHF+Lb0GQ5DF2'
    b'GhJz/QnR5CHcuQUHjM9AvjCC38adz/XS1v4mPh47neOsU83arv0JCTjNyiF62inogmzO7aRL8g7SRA324zV5aFFRi8xDcwt6'
    b'TLapiaa3QeNsQhBfj9+gc2wgqBNjIrX1uO4oPwNZAwH+Oki2LqCiQBDdzaSiOmlV5Lg2D5CVqrheRFaYhUDPwLMs2pVW5OsN'
    b'8NSiPsOEragrpoUIkTIuYfrlm5UsqyDF8DzUTDx+FE+eBa0qUlXmfgM8Msnhi0w5ldEpdYL/iJFLhUW4qP60vf1xJPRmf1yC'
    b'yWlFzcVc2eyc9tKneiPJDVkR/x8YPJCF78zVEr8gFTyIu8DMf7xnFljnslJCjYRVymFKSTwpzOHdTet6jN8B8YFd5awav75O'
    b'QX7nQsGOa2wyWmEWQRrRHeNGpfQ86lL5MqV0MBm/YUopzclL4RjtuJbqEIQAuuh5mIjMdiRYRc9MfOe1JppWMbBv+C1ml813'
    b'kmx1SNdwVy7vp/6ZxKsOxOvPJF51IF4dAbK+XkYmskfCJbwOMbcoyDAJJUkpJatbGiLaFJIchcSiiMTC2QRDNrBE6nyRWNIL'
    b'n+vlBjnSmr8hmUPhAGOS5AP6N1czidJpEqWEL3CsplRF1VDGxFQFc1NKC2lokdufpuxztZcgYRD8+5LhMTURDBwwwKaOgsd9'
    b'YxgaYuMnqs4d8Dk+ntFYDNqHuw5G5tg+60ED0QJEYIwAvTPOwhCi9s7XlHL6Dpws2tkzCw6fcjEvwqlpMAB7Zqcdu3CcKXpw'
    b'Zh7G4LnUR9QOq1NT/ErXA+I6FA2aaDqoTzLhVAlO2Uw6II54qhUt1bwwEyX/6g49G2U7Jhh7Hmj8p067baP+O70T0XYS2vQj'
    b'kM5RMfYCvP5AryM2t1Fy+yj8ZsTd/J0+BQT5zvqmXZxzFGBvGmlB+rPAdLTt1whnTrkY+wGAwQSfvq6T1m1qyJzef143uzsh'
    b'nNOiIGD8BwJew4jdM0Fo9a7D+Sl47xJH4BRSDYKEv1MEnKHhxVSw9yjZ14xkvwIAhOPED/EaJJURSxnfIAQWBiBw63b991md'
    b'SxG7dgq6KPz1M7InjqewGvyMSQOTFaT8SqV0ATXFgdMCQv3RFEGY3v31D2iF9HGcndJ2QDPUWzY0cX+d8qZEq+0zpN+AyJaQ'
    b'yOaz0yS0rlo++yCIq43NApEt/AwVWlQfGxk0yOfQOWsDP6Xu5wqeMhzsgYHcbW0zpcRztw1+Eo05mRGhqIluD9U1URwKj3oQ'
    b'LYlzWtTHoGc2avhRjckdAMOHq/itbm7cgnMbVTiz60F0bennGNjaDVA3twKKNpXA53uBf0Dw3QQW/D3gAf8H4FgCm3uBb0Bw'
    b'BIHbeiXiQHAX9HL8+e96gScCmB3TPsEATyeBZgNIfbM/zpGUM09tD8Fl2Ed697Zgbb4CxaPFj5pVIWjVjFI3UoxOLWMBtLAa'
    b'CRc//G9Q7I2UlUrhbanq83WY2FgYp6h5uBbKjvnfQLb46zjxUc0TsltMqf46NS9aD65LmxHoGPSuR3s1BOvgtRC9DrABozkR'
    b'qIY/N3ZXAzEcjLW7v+ipiWVYZo+XCvYdIZVdCBS/T4Hf/exiLmYhF4s/u5jnTyH4eZSrJyLFVUH8d3pNeQ7I09Xn9XIztQST'
    b'P65Nfhj4Uy3FZxOLBen39sOcwlTPTYi5EQmwH1YeM/nFjRWmQ/h6Lb4qlWYTBToa5JO+flwt60XYNqw0nbNXEHm1vQKLkbwL'
    b'nyKA2AEMx9KHIPdxfwkJJTEvNcQGvA/A2LGQaEK5iPu/NSP37fCcqr6RBtoX6mDnZdgOUr6mCrCdwATpwzMFniHxf9NMftmC'
    b'CeO3urkK6+DU5G4SEJcnm/XgqSG4GE6r4JU6hOhgnuSvSUyclpzVNpxIEdfdhVMiIIe6FALKREyInurmT7DcDSepSV/FXRa+'
    b'kbKhFLUls2AceAFXM06IuR2omXTS3liBZB+bGtK2c4+AeiUXvkX2RiL8rLJyDwV7Eimh7K9pD80T4jrczKAnrz7PuzOBlrVg'
    b'NhS0wu41HSl4ctSWvwlCvjU4Xum0ym16dP4mJqXOsIKZSFxQJZt12FF1YwG8O05J4WMLEsX2fHO47zSOhnRGbaRS3mczNajP'
    b'I96wClM5+8DRKYXHF0wM8kMWgL0RKYBSp6gepCglp6LtvkWC/zAnNqrqigAzL6rd+4OwdlODjM0uzNUKNfqHY7TfBAYjIYUj'
    b'3xeoLmmOWd/aguOgzaeA3fYOLfKksdxqI+j9UGZNOKmrxDYaO2ovN5KNsrGcppNzD0mzwIBOM2x+VrgFUywsJOtEg0jinnfK'
    b'v8IeqyLQY6mFtjkl2G8dYMf0ZYcIBfc0QOlw2azNiN2mdX5EY56+RYTBwAMmNFqXofS02mgoomkzGrCMGhQrJPqjPbgNA+2o'
    b'61G5jB9FxkGQuO5yjNKJ2w3cQFqrNlGG4PtGGV/ti2lXgudr6ula7Ye1MmgK/lWjMN0K7O5atdugk5iO41gcoW43iR6v0G0b'
    b'rttClsm/9P0SgA1RWZcWKsHoGNPdSAEwZNTUImLsyx/hPAlOsmcBUJx2APrpbNrdMaI8YxF88MCGjtnAJwV3cyhPjApuF4d7'
    b'853tskN1ti8yqXwLTXoDn4pwn5GWDf3WjOlgPofxdchIQMVYuNFI7scIJO52txMlzdqGxm7rGhjMzTGVPBL+rfA/GP5Hwv+Y'
    b'mErh179f/379+/Xv179f/379+/Xv179f/379+/Xv179f/379+//9n7FkyLMsqVrzt35/TmUbPLXPq/1+vn4+zqJXeg5IKdzk'
    b'p/kfVu7xSuO4oBbRRv86+Xf+FDOARhRkH4PgMTdn3jhmUGb4GJN0+RiLfJVvgKJduS9CsAji1oqV4aqyc+lJEzvlr2Nt7Lj2'
    b'xOWQYJZFVQqrNgC017o0ez81ld9rYZXVznY/Hxvn8cqhdm/LWwKuoLOjalHKJ89j7j61aOfm7CBHSrzcpLrblfLHVUVozA6a'
    b'vMi0aIi/LjurHSiW3wYCy5HmkhEvYKw3cipTvlgb5Egzy68s+o3/CBVqS40wZXzqb2vizRPHjvttdbwlNecCruDKFr4OFw99'
    b'l5+pFubSptN1nUCHL5gn2djYMJ4Uyd3WeJYUycYOwE0Df4pgY6/gTgubdC0bexV32qrH3mhiY4fSTqOebQjl6lqcytR33TTq'
    b'25qn+euUrDaRda4Kpv13rfYO9V6/ctacGa1abczVgBvG763LPhuWKS7uCI9XpUF13N0ARfpCP6PEztJirb7vgTZ9QMkGsMrJ'
    b'ag6u5OKkPZ99/oCxC0JpHeU5LP2RVbIPVXfVJDWb5v0PMXeZWqrPMHO+5Zs/mYGnLSUCd5cxpxeEYWiH02KSrlGVuEPPCurs'
    b'xsmpOCfMnV78PeY/6rNMxt1rUMuqq8p/tPfOC419DSJWo+JsMquGKp7FjngOyEMXmfUTelbB2nNCL2EWVgwdbUvKcaSOm3K7'
    b'dB1hqJs/foamEfdV4ZwdyAZPmGU/zGzwkzMKEeV3c1abcR9RZkXOaosQLQjiph8fiu1sBWKqBZwpV1pH0m6ucRZD1BpwfnFi'
    b'jIUdUTfF/kUQtPoDuOkCN3l9gnCeYFE3JUOA3a/thSCEqZsW/QX3aI6EQG1bN7CAgKMQ+FQ38FUCjkHgo93AdwkYj8D0bmAL'
    b'ARMRmNINtPwVgckIHN0NvJ6AExH4m27gWAKmITCiGzidgCkIPF+L+/HysrcJQk1izPDlq0dMZglT4DVueWacIEYkxgxWk+Io'
    b'2pSYwfmJMbdhrOpa3KtbGpmk+C3ySa6UWXCGVTZOrT0r6MxTN/0JMtoPNStoG2oDmeNOIWC2WcsBEGQUOS5j3jKmeC1EQdSD'
    b'C+Lwd2DCvIz5D8HLZXEC6zTyj7R3AAVXc4ydgCSYY9TxAeIGQtBl3ByjDcOQ3F3DwwRhvHIhRG5MUiojWeeYkfLuFlzXV6pG'
    b'9pKC01+hFHTBkxohzayXM2cbzrtuehJo1Y7V4Ax0m7rplb8ac9+t2ts6DA90TQkCnEI6+alH2oeRtvUgWPrD9/JeCO8ighJI'
    b'9dhf6WhXf5qb1pYEwJ8TONIAu3uSG4zJRWNy9AoSeUNB6hMQ6P0qGHTjpnZM/UbAV7404e6bLq39HC0T4Cah4yCvy8biZgPK'
    b'EFPU6jFYz4m+q87hiiIRMeBZOl5mEFFXTUToO82UFCz3M+doWawUUxOqFTP+sCLcZCENsHsfOpPwRPID4kYvq6Gya0DMQ3he'
    b'yi/mfiDgzgjEsMRTXlHP4sFTRCXatAf03CDK7RClIOEJwrodsLxavwAWlFFzdCOGE+IaQrwHEOu03ngR3XifdvVUxnzA0zre'
    b'BpFR0oKInaOU0hTaJTICOKZSYbR39FNe13JC4m7j/JpSEk6s0Q/rKVXW3nspnwO1Mp85C7mzkLk38HtttHhFSn6nCCo+6znu'
    b'2lFyN+TkKBeTau1eR+3KRQWRodlddfJ96gqT4/2VUwpmhZryZz+rVK7IPidmDihwP1udGFJcp1RE+wYVIHwuwkUDfkj5Kpq1'
    b'+a7Lzno2R44iyOt/BsAANWM/a88+d1VmMMTMnxJSHO97ujpxQDGeSezgWRsKAGQ/MWpDKGhLqIRKdjLsAoDzdUC8o3zlcSiF'
    b'6nquZ+nR6GSy7xTkftTsK7NHCXKw3Uv9jv2Afv43wjj/G4+BX4EqDyFcPEmBp4ShF5rM02ax/BWQDcuXLPrC3z8BJWc0anLR'
    b'83+oTCaY9QPm+kEpVq1UTrX7HWf1MxYPKY/tFqQV2Y/5BXlRdukbaNfI83jeXFJKkkXcnboX+sj7ed78HkgJQO7ieQt6IPsA'
    b'cou6CQvMGvCE4lDaxdAGwZE8D0lTU0xsE748xB4fPzcppxJ3eLXIeHi/z1HW91Pp0KHSGsmczTVObfySeQ8/VONsBcXm/GbK'
    b'IyvS4eN0nKAmxHFXs+rW8p2t4u7xwY4GcYM3Abop3P3TqT1QSQfbuLtJu60TWvO5cPk9SjcQ75t852mIZ74o3s098brOYLwQ'
    b'+T2lKrKXZLqatPOfo9Yzf2FovRTmrC1YiwyrcbYtXxYnKN446BUKt+Eq0+mCtcgmPnmkGOFsAvAWXK8ChAjnezXOxpUr4wDp'
    b'Y+6sXWTS/gY58iLks907XV0vP0ubeTZ4pXA18mn1yUHZd+Am7FEpdj/gaxJip45ZZFJd7+H3fPhOm8ETS+Pth7mrVikrRZLw'
    b'OHqSdiuWxR8sf8IT0ig0u3Q1BW6o0C7DdBSUofKmYOYswePXYKyoeddsocMQap4XFZlzGxgmPFGBaqnCNdI9qIIwqdGlWKvi'
    b'0xVabYffb3zRGVpxT+Jjc3nqrPImizoxCDqHYtUapCYGDeLu7dmPDLqBuXaKG6C7KOPOKnH3AebaAclpL5fjjjt4LWMVWK4n'
    b'O3C9cycw5Cget3OVibvjB44JzxygmrPV3H7IFEzCVcvdQGKV9jDEXyR0R3dhdHcVdxXj16Yf/P4Zfqc3ScnyWkTPMJRS6Mtd'
    b'taiHVxj80vzf62cKCOy1jFawTDxhChbyMwxLmKWuf+ZZkv5I3WpS1+fBt9RPhyvEBfrc+SxW2kS9hr0QOa3vdlo8AWXl2Y9D'
    b'h4sHG12auCfFIu6J76eOCcIzDlltjkctGSk5frTE1iSz8vJP+qlPhluhRQP75TZH28o7lK4QKU7c7eByq+OMfJ1yIUi2irsf'
    b'MY0uzYVk5QFKlga0cFlj1k3j4pXyeF81FKzKGjjBhNblLZ+hdTkCnlPtHWjeMmcjcx9U1+li4FXXvfWizmnnQWgE7LSGXkVw'
    b'F5KzdnF1pKnBfgIkAyqA5z6D1gNzNqCY1KEGctZyV6OjEtgHCmqDNwwqpiHfXS/uPqxt+M7vz86qF8Tcv+uYjsqVN/DE55uA'
    b'tddkr75bkK/IXh10g5ochO5OXHXUUut9NnXd289ig6s3TiJDBtztxZ3qD+9H+anHE6SQT6M2EXJIA6IJo8zx3M7sMBR8r54S'
    b'xrhjPzZ6CK3XQgBZuWCSB+O3s0HdfBR7uMgehOZ2vz8B1ILoiYBsxqNvEM9XFy7eI41qIZL2/Tdra97EyE2sOnBw6fSwCqXr'
    b'd5mhdn9LvYBlIJ8C0MEH3Aq4Ww2fAn7Z0vfYRJt+bKJZu+w0mmI2PBQg7fF0UL8AektMbONkU+Epimi+i7pfezs2cAuZKM1g'
    b'ogxt7zFZ8DuiPWAO6d8m+sZeHL713Q3fnKaj/qcC5+rRqAmcpe85XQ+EhXjv2WDSuzj97CsMkmJ4+LDynLPF63ODYbSxFjfE'
    b'Vdq9OWeb3gZAGF+brAMqabhVzuNxTGx21HZ3hzzN5jgih/D4SN8VjuNiUaW4+wQ3NxhYn+gehPA04rvaetxudHzmbN8u3T6d'
    b'3ISaegY8UyehWbq2yqT7WMgmfrXhCOUk1vBtUEnEzEVk/5xG2HVvGtbklc9hCQ/SASXNEoD+gaD1OvR0mRH/ZgrbCGHax2UG'
    b'5jbCbNQxaxFTaYaP7n4PlQCPj9LO6Xv0b+Kp0XxCjOOdldfy25QKs6NaboePcB4EH2xcp++00mJmE2K6z7Ok4hlKKN04M9jf'
    b'WLq3sXT5nbQBV9fU3MSO+FNiceu30dKyqcbcrZrngrHfQsxVseMtPUg7Fq9RSqltSZcppXTcXwpTSptpJ3A4GcPaX2hXl93P'
    b'3BrfcA5j6XaytlwvR6R+1mAAj0jxT44DMcfIMOgxy3WkkK5H2w9Eykqi07ZICElZ+h+TX2721+HBOARf1KrexX32WVYuY3EZ'
    b'nstuJYXieBc6MgtYKZ4OaQJ3Wxxd8gCeEAk/18PAaqBvME+wOYKkVuCf77OO+IlBUrhurQ9q8/vvwwPezrapvP80dGD1Z9Rq'
    b'My2gHX1b+rjZQG9Tyj5d3xyB/IEf+/rwg0Hf8hY1xA3tB/UyaT+QvxqdGegNZFE0nkjVhtNIynqfHPoWujPwvXexQ4/3aZ8S'
    b'Sixuo2YF9HS2AjtvVfYFKmhfoIL2BSqoN0FdWidkrq5DbxTqi3WUgOaQW6Vb+GiPX7qRp5436ms/4DlqZLF7eNKp/fAN7UG/'
    b'3O4HloqICime0jZicWocoyUz1BC6zYrsSAJuDtRHV51aNZ4XHQ2qTKm0OCrlP/c26pnuwIKclTyyRz/Vvwtzq+TYj4rdjitE'
    b'D+62VdZYg3SLtbd3Cz7NaveCTgnmSRaHgnNJsmV0Ee5Ul0Yy+uYcVSdPstYoFsjvDzTcOk/jJeBeGDvNarV9uJGN3H9wpZXs'
    b'GH23exA7hRaRQIXnyncY95QRNBMMAzwQ89nXeKgo0Gt+fwJ7zbPw1HeWuZEP5GVF27hbL2OLoWoqccS0eYMDNENVCTY5DUPf'
    b'JdXfSvvKch0BTar9rYT4T8oVmBOOgyYzUl2hD71YEbowUTfPxeTkEuNQR1hgr344NiBUz75rjKHa5jjEnICYFGBMDlkw4Vfx'
    b'5IkSbTLGsKxNKUUUMoW+azVGe1qASSZk0UetgVExmhHH6ahQy7ck1L2mB44cR/V74jhNEk0E84C5vI4C1MFi7kwzynUVbVTn'
    b'rirUxFufBxK376HRZBSVGwSrSt1UjPBCgs+Kwook6L7naSAdhfzzqqWr4UVbvAfJgsB3MNC5E0K0aRjRuQM5suMa3ZlQmZp3'
    b'nBC2c2eZ/fDecOqG/7NkYXpGjbMhIy5OOHOqxnkoVV6xAkz1fGdJvvOYOg5eivOdx+1eJWuHQKRx5w7VfUj7fjfmWlbjfC89'
    b'DocpB1LkJStZLo8bLAgFzhL7ARizgpX/fgHG/wA3EULMnar7gFa6G7ckA0n3n2ehIJ5/4M7t4jSv6m4EW+AyQffoRIeoqsAk'
    b'QEBIXMj7wiJhMnnSE7Gsf26+bjUe4QpioX5nmVIzWMkqu070XE8DsCrkzaavobBq6bYrgUP3QI7VzrI4MPTVvAHkPaRYzfPr'
    b'7CqA+FklAoywmrAcjalLlkv5zia5H1AY6ouk5EqAOC0Y6Q41ZKg/wt3F2jdvADDJzAEu6bCd2nGCWQimV2Yw+iSpJLC1F7ge'
    b'BgzaDgLblJrYmqRO9CBzwVmWnVU2UvQ80Ks0oS/QzOEaRC4dQ2YKJHAZlkUZRUczvNoDGKgkm3pJ0bWY8b0Ah7GzMpHaPoaD'
    b'vPORJPpVWuhXPbncjOjXUDIpvZNBnmnBBEf/Cna/mmRHhtmhhps44QLnJi9c9rDBBuTXkWKcVStFTwxJOA57FyoUeozYm4la'
    b'SvdOoj8bG/9LxXrjz6WTfoX0fJKe+Yb5wgSj1ElIjVxsSP1ESiOfyoaRtZnFdMq3R56Yggnp4s854vy8hF3Os6rUzYaEoTu2'
    b'7rQhQ+hA/6OhOwrskPZaSMeyo+2v9j77g8W86WwPW5tJ/+1C9rXqup10FepsX5QuCYjxN8JoE3orqiotSAvobRx5VhmaWdfh'
    b'oJWMTrQlXutrj2v3f4haOvVDXUtHGs7F0IbIahZz16ImOqJd/7phwg0Ak4aOOrUsMGNpjUkre4e29kvS2w6auZJCWLXyxd2q'
    b'bhKDCierGGvnBHZfF2xynL0jYHejWt2F4dpWPEBBNnqgu9UKAdTySTBGipBHintsnNdhLOUgPMs/iSxvsoXVcl5PX1H42kCv'
    b'g8Nqw+paijDiN5cpFy4X1z0H7/vR5RFrQ+9urFrNnovUHQUDz7FhF6Yn5mYG6zt5D8AYbvUp7PpF5cFglArEvY+VUYlkdMpD'
    b'eer2kfYhoLaMJipHyld0JKyJFz1BQH92KU1cyjN9IThyuj8wlAAKyBrSJzZN2it4XqHXzOlfv/gRI9YhSM8tHHnixp3JMJid'
    b'340HaQb1TJZqU7/oO/s6nr6jur9/90XP0Aa/f9ObBj3PywHU0ko1dpMc1ZvAs58HxkG+JOVCLAamBKjQGj8PpOS7WbkwTIKy'
    b'3y6P6B193+cBWiBcTAxQqef6PAT6HlHHf6h0hmZaUvaiizbfVOXCbXLYInQvIQT5kpHPI4ySBkZ1kIA27/O+jJz0eaCQvhfV'
    b'8e8qnSGZQ7B6pKswXSFet04fPEUuRMXcop460/0vGBxXvsK+SB1/jlUonUGZcWre5VjarGZ2CG2aJp5LchF/pvipFXeQzzry'
    b'kcQ2ENgXDpUvhXSUm0BPgn3iatam+YCurGblQrAcwZWycL1xoN2S7BsCA2f5Rh0ar0bigEUYXeQNx6mjT0lPYQi58PP4RQ/O'
    b'd6vj/UpnPzGvkt47gXHiuh3EGkRVE6s7Ryt6Apto7qk4YQfSX7odnuVfWJRSbImC9ICa+Hsr6ERjQYCm54m5YgS1Ny2ouWe4'
    b'bNTWt5/h8Df78d8PuoEXWfvT9IE68feDUpBvrZ91C+0uMByn+64W90AWKcR2qACLoH35re6+9RqcxSfl4bMZUV4GJrX89iKX'
    b'ftoLh1Bh/e0QKiycS4iG9suyGrRbabVBt9+kTO5u1r791O8fTbab9HDPTMJeXH390XTCIuEnZhOqPqHZBFwNgU+7n3M0Qo2x'
    b'PCslz3mlaIq2tGOL1NWu6Jmkj/lBuP5vh27r3k3dA2Zm72ByE/WAQOS9n6LeRBeO9g4H6W+p/1u6L8ozHexDnjoKdI2rEez6'
    b'O/bTJG1SXApz1/sPc3c9Ogy5iuY32NkjTWHORk+HHHYD2fZi4hnoTUNhOHmhH1j2Z0ACM0N9E/YPEQKGPRAwjbsbcMb36Srs'
    b'V+79Jw1NL0OqiqHUdAbCnHmbMbUOCclmU43vNtWcDT/XQF7XowMLyg7I1zuflu91VHEd5uEL2W/qM42zF2fqfsT8aT/B++Qm'
    b'g/fyppbnhQB3TaKnkEoRafT4aymxZs3fhLa+gzwYSit6Zxov/A81fvhkoMaHw6de32yXuafWoW0U0cxOkU33wElS10dIz76P'
    b'QvrD+3qvOpi5Gng+LnlDNc6Fzn8W+5BVqoWW6zzBjkHyfcoTMYKUvNjdEKVm0+L3hiuFOyHFrMbJtKrTKkhDuLMBjeWGSLVo'
    b'51Ufm8TN5Wquhbw0nkpB/1auRn2pvvtUtTExkMph4P4AklO5DJ50CN+qzX7JOIHf/x9U6VfyQiudj5UGjJ4aJVuw+T2BA1Y8'
    b'4t+mKm1aAx66n9HnjL+VUo16H33t0vF+rd9LNCLCQ+GVU0OyT+KxLn3YXMMatBe3Q+hAtCJotFkBoLbT1LoNbxgW/UhS2XvI'
    b'PO97xsCRy8appO3buk8lCZdXm6bSsSQ9eX1Y+YftqKbxaFgUDhg8J6Q78Ygea1sVxPupm4txDOnStGK9zNdxl6bs1ce2f8Hx'
    b'rGzVFV+DdvXJPueILD/e35K6dF6GNGP58qWX3P1yz7JV6RlS+vxLIwRCXcvllek/Ch0378HFmfMyfiIuxUlNX7ZyobRw1ULp'
    b'kZ8PvWdZ6rKFK1akZ7iWz++b0623zpq//EF5afoyaeWslcuXPJCRPm9xesZvVwI+/DwKmd/6wMJlP7m/56fiP7h8mZSxfMnK'
    b'W6WlK35uf9B/jW9kbtIfQSaTqS+Xli9fKdHb5PQly+ehI1Zh7MIAw8Y++KCcMe9B4M4UOSMjnRCT5SVL9NDEeUvnPUzsSE6f'
    b't0RaQOllQPZGelA7VC9JGQt/sgypy5ekpkvyislARnpGXxgODS/GS8lIX5kurQzApszLeDhdSln44GIjcjcMakpekk6IM5cs'
    b'XJYur4jG9zj7bbePvON3vx/lmPfAg/PTH0LYiAflldLypfYR8I49BvbhIX0EjR730AOe90zFOSaETb2HHvfQ4x7hnjT4TOsr'
    b'SQvnz1+SPmIqCOrCB+ctGbd89Ygelv8CvLFLl8vLpJ/F66k44RfgXZTgJfB6qv/n0wO8i6m7NF63EP0yvD6JXgKvRxR/Pj0d'
    b'77+Xt0egfz49xPtRgS+B19MsfgneL6Cvu3H9F/oI77+n19NE/4v8Id4vkr9AQxd+CV7fFC+Bd0l18RN4P6oPaP8JC+Ytezh9'
    b'yrxli6fOWyKn//z+SlCccuLCeUuWPzzi5ptH9Ik9Tpak5cv0NCenr1wxL3OZnuCP4hihgQhjH1i4BDqNlHnL0pcYNE1eviR9'
    b'IpS/93c3dfA9bvnKlb20WM/fxOVQ2hGpD5AyiBOEgTjuuBhu/zF8/JJHcFuXYP0x3H4peMK8pXE/Ab8k/kRQJRhhwCXg9kvA'
    b'U5FBl4C7lq9Kn38J+P2Zep/Z/yL4lDscl4RPmGq/JDzlUdLWP+bDwoz0S9GP8EvRn7Akfd6l6B9vKI+L08fGiAW7uF6Sls+/'
    b'JJ8Bfkk+T1mZlD4v48fpkLBcIv37lqPo/hg+dmEq6cwBP4K7Fq5ceSm5ypifnhFHsB/D7T8Bv+1H8ClLL53+lKXIoUvBJyxc'
    b'ckl40vJl6ZeC6zUQgAs/1356lf9Sf33bycKHF0g/ne7F+FjKhUvSu8v/3/B1I+WXp3+vrNuB1l+IHzAKfmn6U1J0WPgvxL8v'
    b'fbX0v9CD7ep/wcf2lvE/1JcuTb88fWhvffTFf+fnUtBUv5yfYx9Yctv/Qg/g3/5L8C9hP/exJy0GHsADIkx/YT3wgKj2qe9u'
    b'u/nH+AHRo7/QHngfu7MX/pT0JekrlmdIffgLcBQZXTn1hev5GgIyoAceEIGLyxWo6ovpCVQp/fXrTadedRfTaXTTt11MjwG/'
    b'/b/Kx8+NvxanP/LAchh9/n8dv3XH/7nB48/Ef2j5Ksr658IxaX57yqTJSiu6dDfHTJ2m/d8Y3CZr8aAXdnOMOj/GPGN6Grpb'
    b'O3+Or0c/VS0VF86fU1otECEyBh4TY8xTtUEu2lzbsn1C+A85WVacSMq4GV5q4CVz6FzutP52rb7XKMW/ezWuGn05iWLMa/ny'
    b'P7/7QcmyrhFzi/L9/pZV8JirzZoiCPOqnedvbXk54+3zc6dpq1IRnXbtVDu3CvOys7YGZsNaWgf/6fxzc7XDRX6/mv/GV5LJ'
    b'4TLL93C3wCfv9ByW7uZPR+tTMneo+XV5a4Id4fItfDJ6qopR88335iLg6oeUfbhet1i2UaIzciquEMj738h5z7fUtN70g7oK'
    b'vrMT8Z8mV/5YhpMrD5bpkyvDmbMOnaLhhQysrtsNo+ipwKnGSX72bk7XhTW4P/bfOHlGfj/RTcpWmlmrC6EZrH6ipwhn556I'
    b'EfTlN9X5oRi7LmUb7fpEKbQfYM5aWk1rMO7ZYa6DZ87wrNqxeH9OJF7CUal0hWWeVJ2N9sPxngNS/3sKpgw4mm973eRro/nH'
    b'XPTY6TyoeIOqE0Mao9WUYHYK3j5KhsfHKUAMc7eq7sYFV+BEHU6RXXQZz9RUbWYpTlg9DE+8B8bdxgvpbqad6EJdLR3/jCBM'
    b'g0RwarXV45WvVxXd8TpeZnS3WjT7GXK4/iF82afRCuDNatGiHuBgJastSC2KAUhmP7UoCH4XBAtB+nphn9nBE/uwDk7uC+wn'
    b'tChn5zNXq+g85Xgd3RMCadJ8Vqlmp9z8QBC6VW/jrtZcXA48wAoQwTde3FNe3mIDxJzKulUPBLWLN5f38u9Wm6K7yZm+7jsC'
    b'QBtZhAdgjkBSIL3Jcj9GGfX1uV/NalOVfbqrxCPSTbesxYtb9qJmvysY3jInLPam7TXTCuOZU3T3zbBy3+/4PvSsd8ta8qtX'
    b'7vFLQ+7aithRJfOppod1iq+V790GoDOnVOsoX4h+a07AiarPuHWLzu2U4IYc+wnHuZWjWeewhkOaqWFxrTV4Pd7Y5IiQr+EZ'
    b'FrvX8SezfB0fa3GsJc80tFvRN2BliJpm8r3Nanzldm8fz8Psw1Rt3l6s+aV7seajlX3JtBXpbuasF3Pp+Nk7fP1EY0sYJlry'
    b'IKYcq8wF7pXqOyBaUaM6KgK3SY2v2PdlsL5C7Dgqjj+6nwrlbgDWtCveOJRqXDhuyHd/hKuNuFcWIJ8C5Ew7O4pYahIAmrmz'
    b'PiRwjZT7M5DfyeikqZ6vRxIXmULIUWbdxTso+dPDddVwL1Yap0V6aDNWVjPsgxw/aq9VccMqmEKL96VxNEvtOfyEqK5Fovdq'
    b'wXodTmPl5Nv28IXeW29Dmv71Mh7X+hxazLAS5NsdJcg3vO7CjfrTqXE5Eq+90G/pQNeNrejiug2dN34HYlaHmK2IASBbPKKl'
    b'DUbc70AkP9J9GKZVInQ4fBzTP9LixwDkWfRZJI6oFPOwXtDPoyaOaBLznta/ouF/hc24EeR7iPQFAgA6/ZT+kTY3rl2c0ySO'
    b'2HoeElo1B4J3CeQT6btVkwANLwGZvgCon54MvUDaf/QrKdKSR+LNIeIIbsbrRGIhVpGFYh1adQ3gfgb/7wLaZ/pFGRG/gf85'
    b'Zl8w7h8w7j7Ddh28B9t16B5dtyYr+6ZE0eT0QeYqEXM/wfWhrBKB6zt7PhRzPzBErobaVIit8z1BfQFveWKbMKbqbkbNkYdb'
    b'c9BXpE130f5i5Eu0NQX5vhPdou/gE2yYTAbWdjDtNMYtAcPqQOneNQFPq5k9h+UhuC2tY+zEIDH3HlqxObhIMMSrZRQ5uLw5'
    b'vRaSd+5UXXU1eUgAtZIEM0+1MPSVPr2Kof/1tAS8tSPdi5LQNKm3K/8mXELBJHZwdwlkoO38gZZSELMM/XOWoVv1W9se7Sfm'
    b'vqBXqLOevLKrbrzlBA9HoRdOVyuUKGTLdx+g6kKMCFcdtosJkSDkC3Kyajn2z+ik0glUzFkXBQzxxQP85SCovRHcWXWL0xIy'
    b'0fwT3i/fCSjHwRgPCV6HfuIh78khca8GmUhfYjPES1OykGZazVULkVt2KECn+Fev6CwHIlPQBVmxUjnYUSl65Iv3OmvfFOMm'
    b'r45i2uQVz1xlRt07a7G+vsBq2EeXfR3x4D2G+7CmoQ99jySlTJCuUkrRX7Ug2aBKb6G7wO7CZcZVQXTOAQWEpAaIVQwp+Xv0'
    b'S+iREWuoREyoATnBXV0HuavY4Too5i7Rq57nKrgDCw9eesXc+1G9Zh0UlTxjR7r7IOeYcUhK7j6Tv7ioGNKmHm8Bzy7U1w7n'
    b'8PgxuISoJo/iKaOwrZcwVxVPHgNKEISPuRpxW8tk5O5Ys3hrHpL1bxNzN4l/rRBv1UTnodzD8lBUD6OM0N4BFmA6XoiIDo7J'
    b'6b8tL+YlclrW8COB4+4yPL6QeA738xwAcRNvLX80SHpTjG1A2aonRoF4pb0Qqztbxet1IpxVeKvBcKx3l9eQtTnosnVTnH6v'
    b'zjuoxFAqSbm56slD7WTSbdjCaiEv+2ESDGpFkCkWwHkIkgMsv/NgSz7uHi7FernIDjnyOmrVk6+jVh3OXLW8gLYzgSkGUnEe'
    b'D3ztI9eoqCO+DjIywEpcu0Jf3h7KsyzDanL82NGuisRbNQ7668A4WI/RWvYFId/q+abVut9aZRSxLk8i/3fd3Mt73EQHJoGB'
    b'tWA+acFd1Fjx2gNspdqjojyAr0fKFgkt82jzGLTTZtT0tXw97sYKCF+gHc9uBaYAabe8tcCku7XN8V+p07C01mjKNtIkTqoC'
    b'rB8Fm17m5WIs3lR0FOqgaIzB/72x4bjfVow9hH2VcU/SO2JsnXGtBE8kxJuhK5izNV6P1MQ3rdCzPmh48uXJeqW/A73leGhF'
    b've5GagLwVkMnnNa7jzlbJ+oJVYmxGIz/Sop+bZIy5aXulJ9N03Xx1pG6b96PxBGfZWI/t3WWfq8S9hhVxLB6nYfYt83Vb6Nw'
    b'1RryNh1vtihaoCf/7Hz9t2iJnk1j960XKHlNZBfU4TWTlNzkkLlnPsB2v75Q7/uvIOfJNldttw6zog7LwwbvqFl5p7jnaPm3'
    b'2IUXGSWuQU3YzYvjRq9cblz8gTryXXQ6TPqRKolnQW64gS6nZkX9B5jnjVRrEZjxdL4CUCYjwyW9lJA9ejOG9rv+SZ3EKGTm'
    b'apRFYLDy+EuGZeo/akiZicS4T1sB8037x2uoRP/9mnGkLBLUpL7m24yu9dfS/YFrA/cHcnH/F7iUG7K/WNB3B1SRnYq76sVc'
    b'9F/sOMtcTaLyT1Iurbxoi145eXojUZ7r20iUbd2NRMPNAR93BLQMXlFCiuYhvNIk+yXcnrBDv/VjDvWjqDaUYj11knelxMgq'
    b't/sOsJs/QHiZ3v2WI7/xFk68K0wKFaflrdCtd8V78f6Cv/wLLY3n/4Xn3T+0H6bt/4PxmF6t5mB0QR2U9iODA/+B315Du2q9'
    b'5y0so1tBoaXXYX+MIzqlZCdtlpfRc7cF2jqUMacy7tZ3ED9bLwo6gk7rp0tIhLMZXXnjbSvZetnS8JKvCFcrWYkYyUvgCDzC'
    b'sMi0KHiyWriTVB3YuUe4s7EmO1BxvtvU/fIzFKTm79RjuRvUorioIry/C5VxA94MopMoeqb32hek7KNbMMTcPwc8T5CkRPGC'
    b'KbrkSayar52v686b8IRhYN+nydhHbJj1YLPrt7pCa7P7k+yHHaXkq+IUzy3FpHB794W3jPOCuOl7PplItLOVnRI3dm+zPPZW'
    b'D3WBG82gmvCgjfbMOn1DEB4x7XWXRyafY+WrLKxBaVqjdJozH/Z0SA/uxyMQeAtKCG1dFHd/4Pggw8UftTkuSGawGcax1/Hi'
    b'UMSwsAK8PdQ3YrE3ttxnW3gCrXx1ZBDubFmP14JqEfl+f01eFbz66Vpq9oL3yl5HbaZpCTtQqpJ2kFSRTMUo+9J0G7ZBmuIo'
    b'wB3l0kTk3ti4S3IPWzkvwJ3o8DYQT4nBiIYGOLhthufR3vUT3NWA++eL3wRGnMBDsN8JxlZ+FwygtOfwGFGefhxJWug5IYcp'
    b'b2HOgjQL70jcvB73Qz+XT9dEAkYSAd9F4DoCoqFyGwBhHKVuPobw5fm4cwTSxiMxFdroN+kQg6sBSHHWISnD8IzTCylRPzpW'
    b'A2KUCBY1FYG5dvJ7bcxZghZVMRTwqtEFyH1ZrHEWkyDoNRBkP6Bv7n0Z74qkveUgm0+QD1r8sPvtHUpWsSAF85VReJ+Ue+ew'
    b'OuWCadWVHu8Tl4f0GaKBqegLwfygi64tb7KEtTkSosVcul41IZo2Gns6eDCWIR3PVCVY9O2/F4KxoJMJZCYzT3oYTNdpXqOu'
    b'aMcMTckkK50PZN6tZNWGrboKQHv1+Rmjds+conErjGRbjQDmLIvXI585xZ1lxg3JKqC4vGCelehudPHWPuUxqyA9gcdOB+X4'
    b'/ftCBWN+IFiddjfKyWQwE1UYJFydg5sED3I8qFg/x9fPfgAvtLV3gDHUTa64oTynCw9qM7kVCoZ05x6SrlBTvsBZowGKd5BB'
    b'MLZgoGWCVaclSamMVfxm0VPQ2zYvb7la+STUOB5mDSvAK9bEXHLqfG80eg4Be9ttGfaO0nW9mFdI81f64aUixDzyhee0tHLx'
    b'2VilbDS2K5NkPfPh0A/1m9p8MwL7ztyBM4vGfrNJ3NWKHcvEGPNeQYgW8J4udxtebACSMmdvYM9ZzJkPabprKCWnZFkE0em0'
    b'QF37wscqZ4NFT4b/4lFG/nbsIAu3Gx2kBTdv19LpuiD0MJLh6XbxgDtutbv2oVRG6Ztc6TgcbZjtPrjs70hYEy0NtB8w7pbB'
    b'c8gfUHIiJneDJ+Dt4Lu96L7dewftaKRzOrhxU8/kh1wdK3cXXktNrpDVlFgjsCmXHGnQpc5+abS4O/d2/R5nHKiBvgrR3T1H'
    b'rCMnz3XcQPVKNnH3BkLFvb79c/GQqbM1Ba+YX5s2Q+dI4BbwalaHO+96qaeei7+js7vmy/3hm/ZLOz+yvx4u7vby2a0dp6sT'
    b'r/24Ah4ndz7EnMfF3c7jHafF3VXYChKvbXyII6xeTTCD3OMV4DmkF07lT7n2I33upu9hNfthsPY//zta+6fw2TomGJ3Rl+BR'
    b'MbUMnhrP0TuDm9DsKGkkNxfVYi5uKOQexMhZbevCSlgXgqAkM1cxtlr0Bh6j3Kz4/Y48jCV6PhcCUchTf8Uqi/7FbfovDA9U'
    b'L37H2/ib+OLoBF1Nb0ABPAusd+Y/eVcVvPk+th9W9deC3KvnQwXnmyPGQUuTQYr2494jpWzTvTgxKIXsHwR0Qdhw2ccpGXZa'
    b'fTYFoqjFIZiAar6zoKC5P+JUB3lbzOLuAwXW/vn3hRYUfIb7vz8R6dPiqJCP6gnwjVhCTvxRE1eH6Z7MU1QPJgcD7j6GUOFL'
    b'2GVteAm7LDwYaGHuVv0WJXs2XQkTaj/c8qJ+lA5vS2qiHePxZkkDcWqmo2XESddaYIiCofL7dm/BhlGJWOrIfvFKpwVK7d3r'
    b'oFIrtw8AiZRC6FoECBuO96yr+7G8BRuCu4Al3q+giIcLIq/MnzLeYsCUT0UdEMYq4h3lcr06zmzyVif2C5qtppjhNzia1c2Y'
    b'3n3mVdu9DVv0W9uwRVeyOvYOO6a9SpIi2dgx3f0N3uK1GWAz7d45PccwtUyMWqls0+e46SiouqtpJE6rGsfjTidof8zRO8A2'
    b'xznQpkp1pBa7W/focCLQjgKXwd1E6d1O6eFtVSr/GPnl9hvdr5hbRodblLeG06XU0BcXPf0szctiq6/X2rOp7wV9UfUGyFNe'
    b'VBBNre7UVwfQyQPFef4vAd8PTfnO0xhxH0REDw5NeFa9QdvyBloFkRD7oRposnHVzpPCDKUzLHOgmgIfHwv57o/wAj+7X5U/'
    b'8vXXN0vvOvAc0YSmQFEWqq/5kOo0dkpPc+IbvSc+Fx8IR5G6ayuK1Nit5EvK7iWdalOfFOcCEwsiTbmHpVDo8prjfafVrGb7'
    b'YVMnd1kKrBH5Vtu43APyabxXnjVo59eQRu897G/8G7JS+xuyMp65DgL/VL4cD/CFXjDsFjF3PA20D6q7THgMqcSG3NodHwYG'
    b'gJpkAkvE4ayV+6m7fFSuehwSFn22GZJ4cg1yi51Sd8XhgbUK5ODSYr9/OlgDDhfFiXq+J84azDatO86M7jgOiLO4xspdB2dk'
    b'P266B/007BrfK2IhRhxiRNSj9MOTVLGKdxtZg81z7B3q+DiopGPYHX+ljrfnOxuqnScExxm5f7WzYWa+81i18/hsI0V383jt'
    b'gyfQL4UKUkIJvrEL6MZTEHtqnA2p0jzJ3oH+QJIyltc4m+QVcQI6Z3LVq+4GmlI/6NgZE0QSN54cF9BsxuNPoNjVc3etNnEX'
    b'Oi4Ilg9gubIO2jtMnXjOUcEKxbN+yhZy41AMYdAVXZdMN73Vj14XQ1VRJm5w1i7+MLwgMe4P+U7QIiWmCszgGj0DVgOdRC2e'
    b'38TLvz95HZ0QSddnZ9UK0mAIqQx0avUXd2p43VG9Xy5mp7S1P6AFhBdg1KjK88/TPFe9tuQHowRVWsHrhqOOesgj63V0ZoIH'
    b'jCmXgeJud6UecvZxcrvQX/TYexkJ2twtIHflK7boCy12mpxG1aDmNN1GlqCS1SZI4xR/iHQX9L48LQ6s8pvs3sVt16GvuAOm'
    b'DwsiB4LYW+6M7C+HjfWdyh7TX5CuAPXXTwYDui2Jx4+C5HwlSq2/W4sdItPk6xdRkX3/Yo9p0rooUt0UDSzWpmT6/X9EHzno'
    b'kSfBLo0GLYuDHHXTltuBrJPtr9YEYwCaDq72RSbthkz9qMhleDPBGFNmeE2CmWYCEix9ut0aHL1oyzDrykfhOYkGoNrCVcae'
    b'9ysfpTubnOiBJ8K4G0yy8PtjHclWyZpiasc6w4mJI5dI9kpK9gZMVrsSUuRrJKiKx0GVDaZzGLhsFz/2cRztDoZafqpEH4HO'
    b'VN1tqpLy9nIcWnKb57B0D/RC6n0m1XrPsLryziBH7eO/X9xhVZWds/4j8JG3LRL8u5YMedhMXg3RkeBVqmJb+glITq5XGrAI'
    b'hhJxHywTpvqPdN+Wo3eIa15A7aW80HtmIIo5m7Shj+iWBt3hlGLDVV+cAxk91SJ6tvWdIaB7J+6zMlczTkiu0x0l8cuZq1XN'
    b'p+lqt8ZTLfYTzNXIoFiFc6PIH8bocGkwjNYsyqNmQQ5iR7irUakY7HhH/gzkKdEHkJrs7mWF8VYWzIGsxx+hynDhbMG6Qn0K'
    b'DDqpBJxHmIBzTzRbm4BrCBOsSlVUL7u38HkUrmeepxtp6ED6RhzZMo+ZbnPGHlyrNUr9GllHFEBX9FAHzk7aT6gplp3+9lcK'
    b'wrPPzpacdv+dT/4ee3PJkqT4bfIp3yMF40z2A6Ny7ToUbHCEPsg6lYqg8iazqTY/91pMMCHnHCYp7/aFKOcc8jj9wh9TpiP7'
    b'ztnySOVNga7/uZzTi/pGNw3t29RxQdmPmqJ1sqUwdZxJf9XJzanCkvXU74vPYf1ufY6OP1XycWYsnQebDRky7H0wFbIfMY5r'
    b'rmAN+imtmEzjlpY5OKJgJWjorHaqheesONYEjJ3+t2iAdrT9lWoFbRZBOdsPRhFZFjEpy4pnkexeR5dY5D3TwHI5RgNODJSP'
    b'+waoJYhulKXbP6T27bPYTs7BE2Q9TtkbjTMZ0k3iCGUDVHLGdXzGcJCVK8XdT28TAqsys9jIYBKA8skhttfmdC/EGK4lU6Ed'
    b'DVKfocvwrsI77205w4PR55dPDdygnoO51nieJe68S556mtSn/vEiHi7twD62Edm1ne6XVkqjdYulSd1c8qJusVSjV5yxq3Wv'
    b'NKe1y/5JbwBUN9cACt+FUbToAIK9Q/t2B46mKCV5ICZKN8TraRkxj2L2rZmBRN+EGHpClHUTppu7K45OyuIUl1aeiTN4DYK4'
    b'sRxH92Ch2TuGvgPI2todeog0sJt89GzXnZMPc1obyEndE4bfLqJQv9m+n7qn4wXKmPDPYPjkTMMK2BP3om4FNGm398RJw0jX'
    b'vtgTqR/0ltq1mT0WQJNm7o1uKVCuwz0KwQWgl/dMh5igsSANZ680BmEax1bpadDYWk+o9FU8eNOkFuFhdW2oUVzoXdOk/rj2'
    b'4w0t14JZdYESG4Tm45f26BHR6ua4LWQU+uyYvuIFe+NLsBDynT7k5spVuq3bpFwwiZsr8KrV0a+SJ6NVEXQBZj1aHl9q8QBM'
    b'Q7bGdkvFDVt0/qIrpEbt5lW6MLjrta5X8KxhbKAKh29BX3Zt4tPkOIlk6Ac5UN3vv4KeRtBTFF63/jUeDiGXUWteJANYiosT'
    b'GPTezrICyAZSc39NUy6nMZU9lEo9DmgO6vmpI8uBD4DngGwOotOtZUiLs8FRLSp4/FPJOgjD+r00W0EypmC1YO1ihtq8Nego'
    b'A+xTG9qnpWSzg224Z9OLOIvolx7ichmoiT8qWVWCumcxQKVUVgEDmHvlCXzXBjpoK+7xMjd6kLrPzFy16n1WMIfALJVixD0m'
    b'R518WfYj9+BZKndd+acWVRo0yBfhd9bllKPe99XriRIfvbhEXC/1FqTSf0Al+J31Sla95UfOo2hSshKnNixKiS7PYdXZKGsm'
    b'n7k63mLihVYUG/cTdJndaSjll+foStUGWqfDEVP9aWO7Ca4s3L8ZO5Bpm2l5NoosIpQ76N7ATmFyE/89njMO3YtZ+ew8pxin'
    b'Mt5FDYL3aqpT25SuK8R1XuNI+xB7B/s3ouw16/M/6OXRmA+ejT6pLkTILjzBnlOCB2hZGR5Ub7KVfxKJx9a9PSfYqwIn2O0H'
    b'wuoYp1yPsdC+KeJNgso3l9G0sP0wDO7bzpxhR1k18rFVK3tdP7uOK/2sbBdmeB9dvVzk7T61HkjpKjSPS5NJmegTD/rx263b'
    b'u50fBXVD1SfOafI/cQY8KHOYcQza1YQC2shzycVE/Jnivfoh6Ea2gSA+Mx12BbLm/gtlNXDsebtx7Bn3diT7rkGD/zod2nPs'
    b'eQd8rZQYQX1LlG8syoXQzPnbTfJcHVM1V49WCOl+cU9uwjNITxGKKa5sgHFHPNZd7BEj4W0QL+oM15eb2rR7X0aKcOJKi0C7'
    b'mizQlrsvBM4tB5h0zWsXz7pdthGF5+qNJDzRDG8Qb8WGjO1T3XQHKrjOP+nGh9RPnwJrsB9Ao6mJOTU1r+Q5WuyghamNFcq5'
    b'y0DT5FZIw3DtRv4tOZVh7iYyrTXdw0Yrdzdq2/5E54UTfNX6Ik9EP/JYoHfzdy0P3JDdFUI1BoOClpdQidYHswrZrcY/i0fg'
    b'XXtvxMreWr4yoUYpvFJfgAHV17UI+y2leQDohGHQHPUJEek6Rr+q0m0tsBq0mQxDgVME6lrlOIqFE1LSjYx+VQUnf/biLBF6'
    b'T2x/BV0ntGIEjjmr+yaivyd/uLjun7T5oKHvrWbi2rgQWq5ab9xsJq4dAoBjWbhgm4ebhR7iztO0FeWYsyn7oBWL+hA05WNL'
    b'205mNR1belq+fLGC+VkLXE2mhvwnQ6+2Gq2zVV1Po2/2je6ISsytMqOrBxoOnsUL0jTtW8MzwCtm3YWXu0krAia3/NWMqrY+'
    b'WPQUYhwqKlSL0pUuhSEfPR8J3Xe3bUpEYfAtx36IahKELXUbfiXj7Espsk9gRZaBglDSjybVSsgWU6wAqVFsA/XtwmBHrQik'
    b'OHkL+XnZvJxOxKqb5tEIthHCNGU51nejwKqlASTDjdoXW9EetHs9HegtqZW1afVb0QbBjNWpg8GuSzrKijC3fdfqbqaSKhjl'
    b'i/6EQFNrTDEP1H31bgQzquVT3KPQ9bAcpYciPAo4tRdtvJZHcDfTAaXrITGXbtzrmi9fhwRJ1uxdKDCmFnRtlb0L5cLUgrPu'
    b'6rhnwPRROk2ZTtzX0jC6jIq+cginNT92Nkn7B5hcpIf1fiIDPn3/oVTDdDE0+eZWk6iZfNPUcSomFjVawQvIpSS7n9EbK8VS'
    b'+H6vjuMYDk/8Vrpk6SpehAjxqlXXO08SNzJCff1xSinZKH53YQu/ByZsxu54XD45W6AREyGpEyvy9cSMRERlGc0jNGqfoxGu'
    b'aAMChVDxG/tWpStICofeYxfemu4byirKNYv9QPlXZqVJpOBwMekQK8JQpdO8KqinVr4boNeKq9Vgj0Hg1+g6oYO4v1T0/L/O'
    b'nj4uiuvaAXZlMZhZEqskQUOr79U0RkBN6laRb0QDsvLpF9oVFl1ddunuDoRGGmB2xWEy0adR83xJn01skpq8X61NrVpfBLGC'
    b'LUkQaUKiNTSxzRD4/UqqrYh53XfOubPLQkxe+/7Y2Zlzv+89995z7/naE4KLaGta3Vil4c0pMgYdR2OrqjlVuBPgFwC7p+F+'
    b'cEzTsT+CHOifT2VIgJTxS2xp20ODTTA2oVX7i6Q7DXHyXiFnrNteDQDehd2dNscBvD5U0vfgKGSLow60H4KtQ7ffsJul3vyM'
    b'tXZwmkxNPKkfg1OTgyNRhA2dgpVLf1bsv+2ZJo5+T0gTO5EcxXZ4vj7wZ9yfR+2e6awMmXKAoxtQJ1HdYmc4y4ym+4GbkNub'
    b'FN8lTCaiYeAIEiFN6G4Y7ZF4Gkd3ofCZQaJFZVBoHEWms/B1eS9+88d//se7cNooK8JMb3si4DC3U0TIYG7jKA6DEKOtRg1v'
    b'RPwLoe2CxlGUnhYe1gLkethOlczIpZJRMusks2EwRmnaSsWH106TRG4cJv4I2j9oJLJ6qABg6oNo6pY4SIOAJ6HUk/rdZ3DH'
    b'2gLPwodbOCR02qVu8daDNV/njU1xiKQNSA/Ke+gskmGUCqfyMREDF5m8wB6kuJiUgvFUPL2v2XGYicG0RNP3+lF4Pzab3o0H'
    b'57D/I7Hs/0Udi/MZc5O9Bo71qzH+HiPBV3+G+UxlcT6ABf1JvAFwGyBmH4R+gDHnstCLELAumonHrEZJoJZEFvAWBBQamTPr'
    b'1W9h2XEsAOURHkehz19DwDn4iJD6UGpzgtv5EjVZwS7KUuhKYT0xaw4jT2PfIWTWrKwAqsqHr8LapMuFsoKviu9VjPGhvA9j'
    b'tn2iy1BzKtCTOsH5GG8ysjPWiLcXCG8pxPrZkoic+f39aXjRR/krzxyCD/WmG2/2xrmqpmt9qY2unp5/Go/Urz6N98fRSG2M'
    b'KHvrcWvZbWOT8TBZ91sUoKlwhu9F9xqq06YZ1fPU4zUL21vZQdwe6jV0Y9BraL0h4DWUP94tPKY5Do1PDzgOTYU3dZmbOQ71'
    b'RKN/0J37f4xYN5k/Ti87NY+h6s79WC910zW//054Wap2yXho75aZ2AEJslyRutXMQcT5iB9sQpEZVuXmV7HKqwCw63UmPgT0'
    b'AtQ7RWpXBDxZwiLTOMhu9/qk96k4NIxyjQ6deOsISTJfuKLs6l8AFODUEtXrCulyVp1kqk6azHxJKC8g20l6v3HIjOhAg8wG'
    b'8AAOoPrMpoDtINzIdiR2zgpT3oxftRV5ooQBckQyzjVhkvikTj94VzJysQUDfPygJnZwNdBMRfDOCSvFJw2ckCM+GR0mpJeo'
    b'TW502vs6cbzeA1zCNzykkIdzxtfbR9y2zNlGqWj2VFnBipXIVKS/e3W22G5Es0uNE0QPV7cgDlW0IA4lwqYrlZ2TLqmCJXg3'
    b'8iLKi4koNOWZxZgkn/ydDphAfNKCqIZvwu8rEkWCAP1w2GskHcp7rXhOyKnGW8O1+BrmN8drXKIVJHjaB8f0j5BfrDfP2INy'
    b'sEw4NQuvtvnj3klHXwQEU7I+AiTr9Hc3LAKigdm3+QyHsQttCgsXUX5Cqu8W/673xEPSpB7i9WDyzJdoh5Ta4KD/0MVLnwxG'
    b'JrWeQdfR0uiswu2eFSSEgOkiFPOCAjnvigKoUdynHvgu9Er9NRyaNcJsdCpc3GUqHhLuQ+/wWB+o3liVIqLqu7PRxo2vjmxk'
    b'G00iiYE4k/627fwc8XQESgXAuZlKA5orQilJCSnsW2OFrRXmYWH1Xab6IWEWFPbgFwqboqy8P4jHWGyEcJBJhJA84LjRRVMv'
    b'tTuJ/wdP9YmNaO3ZSNZY9MMDM8JK/N3yNKlDPBcNtGQkHI+j/yfE/ArD/hRM35GxkzFUG4cQ1aXb6lzICx106/sH48P83SEz'
    b'QOpTFJwiqncjzQQhik7ePxqdYLfpT82Y8afNEzK+tGHcfGJ5Se3qY1pukxvb4781C537hN7GAyY/g/m1H2wOWJ+5oe7cgH6m'
    b'PfOl9hKlofr3s8LkvBv+bqjL/g2aEdDpdPUxDUpg9rmwogs2YkVRiH/MX/R8ynspPodQCUtS+ulECBvtVHTBs68XP6FflT7y'
    b'In8FPbFHbcBJSSEM3KHnOlrDNLkV3zUACfeItyKEKfIG3cMzG29fQz2Nb8qUWsqbKkH2VI6UZZApuiREa232owH+d8o0g7nR'
    b'JzVTtLVQZAd5tYeljWu7HZ7UcwJJpQ7ybv8ovX2OPuTpDW+ek+kNL5bR+qvpA898+W55yb8pOWHSacoIjUbd1+FV8D0Vl7Sc'
    b'iA4vZZKGZlKkzsHfKPswUNE1SftUaj7eRShZNyTfMDm2R+DWiC3YbLP/F1eoQ6j/qFFj/uWNzNzPWz5EjIs+vLNtHJqNZ2Wl'
    b'9xZ5lj++HlIdHR52RMAC77sCwC3I8TErzRy6sPa/m5OMVxN8M4pPKL5rt7UIkq8P4kK01hcpmrwXVbyk80rzy3hQ2teNof69'
    b'qP0VMEOr7Dp2CJ26Y9Aqs79HOqtk+7XcL9DpiyXjvb9iGoGK+F1dOGpnEVjqWO3zozHQpJ7BNMU3BBMLzTJJPgws9e81+x0R'
    b'Mn3QGfA9mWpYKevMlSZvMUYX9Ommv7g+oblu+osAO4OnqFJmYZXwcX96pTiyXkhtHCX7VosqxdMUxgmPsK7Zym1B091bw7dy'
    b'WyPR7kYqNHH7XxwReK8XBe/x1x0Rg1NhOZCpfxvbUw3QAMEQnFmaASaYAEleDE/2khQB7qZGuR7m2JCM1+7ITItbpzHTfrNB'
    b'Y6ahwelWzz0BflpU41PxMNgpNfchFovm/5ofJtWT9pBx3QaG0kzU4Gx0oNDTIhbaKRJ9A+Uxw0/qz9ZSUVDohg10bMEhQ6K7'
    b'sY5K4JtJ2oyVy/ueoY8lVAkH8ygv/zvGUGM24hxWIQemrcb01Fb4LqNg+LBeXeuLMEUI34HTValOypgqR0qFcVJGrLwMxa/k'
    b'SXIJQOdIhXPlbAAkypEULVcqNFOMosHpKGoJda5HC9nr9Mb8pDBqp2b4l3q381TqlbOc9EfsMoOa97Hfz5adzlPVM34VhD8a'
    b'Am99YAw+IwQev+mnQbg+CNekQL7XhF1Z34RdOYfiYM93qdY1rC/71XtwMUEWKO/NCRvrPu9i3KeFYXnZHFN2NO9DqOnNETJL'
    b'jCuhssyMO8+yoofhpb1tMFwqU6X3TT+8AWHukuTS4uLi2vxtbdGa5y0z6ib0a463cAVegMPRMMRkO2O2cA2oXWCmOPEQh67i'
    b'hqWjQ0QtqFLTDWYsXEbJI+kE1kPaPcwCTTswkG+SmHFVFEBTTXlDnmqUJCwekjlZt3tbDxDK1+RUA12OXGPaK8RmCdSixzNH'
    b'WXFDWQjY3Ys8zLvdsbAibtBJ0UZpvVGHErkeo0Eu7h3sDeuWy67JwhXYxP1AfcdK1XQ824k2qsuGJXGYiXfndaFiCrKQ85Av'
    b'rT9a8FMuxG4ausQDzFbfbsAh+gCe6julOCrqU+tIwicuMIXuNVGDhbvWSX/BO8jfnWfSPqHiOTspl2cbcBesN6i+Uibd0q4/'
    b'Wv0kydzCDvdNlm+Klq/U7lko/tmsZf6QvFS6ZVqp88yQY5h7Gsd5zT2NoJemix06sU03eFX6gS6wSDA0K1SnUNH3NQTXiGha'
    b'I0iz44Z6u0RbIH6yli0QN5jLm+RA6xbKZiRDHmk8i3a5Te8Js8QTz5KF7ns6GvCFydLHNDzHupX+ya3f0Q0/IdI/eu26ddit'
    b'au1Tfr9+11NjN/tAKc+Rv42KdyPyUzp5tUES+uTqaDnHKAm96CSqGq+Oa6Mlodt0VbA2phRlFyYJZY1P6YoKCoqEIlNer5CP'
    b'97U96qdr2NnqHDpkyolG0hYlYUO45UcwZJlBMfsbR2F/e5Bvfg4hxX3mxrPcURiFnoFmLK401nRJsGllWaCswqK0It5XTp6e'
    b'sKintKLWjM9/xeQgwz4FXheXGnjfY5PxPqQld3p0w62KmvCkCzufNqJcZLo4epegDkyHYFNZN+9DyVNWIu9DcgNKTVueB6W+'
    b'xwVKjVrDiCPe+4coKJeJowNtewm+5I0G+U28wm+8TdquzW9GkdFR73H4N/0QDUzz3iPo0YTeYSW1ylldYyLEOi6oAs7Paeg+'
    b'jNTizc9IEby4F8WbW7J6idv14dF40oD9vXi7vOZupiGMurRB8WMUJJduBUTJqebyM4sCulG+y/y+swX+7oGZUTiuRtPV8U1H'
    b'OVxYrRtHCwuWZzJtdcpCyutWo1bT/ThOi1jUvM3rNrW57paFXqnzoeG2kXDpLBxYUXDc20aebozYVcfhdfEyGIj/MgT7LIL3'
    b'/acBr45m8rv2G2hpmaqIqDoHmSnReEXISR3XD0t7UYYCT1YNq/FCELX6BqyQAKpXbDYL38DaeOJgyRHPRpsuCveQoBQK0D1w'
    b'Fc0MG9gwpi/PFaYz+H+8A/BZADdd55tM+rF2N7MhzyzOW8P7YvUhrb63NHDnPRgZbEE4NJ73fQAAOZ2a+U6k1szz8PK39HoD'
    b'7z0dSRffeDUIbzBRePEnkdRE7C9xJI7f9e+RKO0MNftMvfoCHK8HdmLMq56YgRd02MqitJWP895HIzUczQ4bq/D8sMBAlaaZ'
    b'hVmQCWNsVJSwqbEUiyo1SLtxzRhIjMTscrLScoWZDCU2GlRTCR7X2dF18hnomMkUqyR/eYZQDxGUjL8rhR+KI2H8/lZxNJzf'
    b'j94xosTb+byvf1JgUtwoZuW9PWncVDwziYRHMeSNSaF+RF6exE67RSiqw3sPsIy2coV682s1cF4a8E1ineWLm4S1KcgvhElo'
    b'ZNFYExuLAyOyBsGhrh3CK+Qps5k7N98SDMw3YOsGn4fWzcWMAd0fjxjrxZQINkbQk7wXjUJDny/Py+J9x8IZMpYAXgFCoLHr'
    b'WoP4d4PgkZdFS2f5X/a1fWqU3o26CpsQdI3vHT3zmwYnGe4nn/uRvDqtD6nzW0WBOv9Y/xV13gmB0sEKdgOgruyCagsBZFSl'
    b'ogDPyqIPnUuFmGhY7L8N9AYazzZTWuwkEdWV+V+WRm/rqQjrlsS59LnsbklM1OyxLiS/O8/Sk2gG2puReutTH4JJNzCdNGy7'
    b'w4XvQ8LoJP+21gpJtGsVHMAa/aqa0m0hWK9s1smMwdIrFfejMtIVIiquMSXhPNSDajinSS9BeMxeD1NhkpkOZoy4ndnr5n1P'
    b'whxgqq3Z/4P332s1MXtPIpZdBWXLcg6VvYQsBpNBCDFT0/AnrNLUtlFCn+mJypiDJwszmIuVF7Hyg4+ik8rp2DPI+GV9gj00'
    b'sIduQSJ5358RA/YiR+8kmg0ZOB/+j7fWENra51nXYYMPaQ1GxTn1h4XEfxdfpYHB9h9AXxNaR6PGCoxCGO+rjGAQB8b/gHio'
    b'Ko+TNw/RejS7IG2ZYA+iXUlBAO3mRYwtXrwPZYw6mho0s6GwJ4unnqZVt8nL/J5ITTuJyL0ZzorbDUTwwKfhNIO8UjhbkLxO'
    b'OEYqpQbTJb4JueKBWYU7HO7a6fmreV9CeHAx7VLPrwpsoT8MD91CdyOb7AcGKHCHlrevnhjmXbAUeGLZMrqN9bnYqsOpUhZO'
    b'Fce8CsLZkuFNxu6q75UfvNme6jv6Au9NAsDibCOrxd/aUz33/S17u8Fzr7xfZTsbORxQXa/AcfXUxwY3BseHBqM1IbUQ2TMf'
    b'tv35LvGTSIg22X1f5c3s7a1hnphgRCV/sjqX5cJjLvXhobmgRwR1CgTfbOeA2PfMhGhTT+Ldl1t/chpGCkRVP3mZxWoIo1jT'
    b'T97HYsWOi9X2MiqE1U0T/bra0ErMUF/R0nNxvPc7ON1PfXz/yfvRXI8RXh84Gceye2Bcdi5INIBmjX9FGk/ZRqBvP5Deb1Nj'
    b'2j4ySB+K/WEXBxo/ouvBHaRQ1Sf+wdimhov9KOje+Ale23r0Z1opKOo3cl7fv/BczqaobumDtk/1UZ2QFmLQ52Bk26eTGj9G'
    b'c08A1SE0qi9qRMreDstRdvwAKdYLfVKOUdmf3vUzHW6XQJU+oZOAKgV4YuCe5yPT1YHF6EUUN8GC/FxYtH87QvevsM9fPOD3'
    b'Dy5ly2ZBvnYZNC+oQThbbopjB6v7YdMWvibn43Kh3ngWUhkA+wZG/kp3csxTZsi1YZnBL0QXKuKMt3+m084M11f6/Rs2Ihre'
    b'GqemyPsG6LilHEOhz5M9NLtwxkk3lWOo3CY1PU0wksdsGqbnED3RTrjU9Dm9j9AzjiBkEaEJdQalptX0NJMnm+uvSTdPzsGF'
    b'8hg60bj+WtIF6abUQhI6Lbnk+onWSVLylFpIB7NlNT3X0/O79CQFzhbyFNJCnkJadtKTVO5bGoIupGjOXH8Nr0P7SORjRsHY'
    b'DWYIo0ga0eQ/3CT/4aZ7+fXyah0ukXmn5RSprFW6LmWdUEeW4xH7nH53uTfML5zwC62lct5pFP1Gr47q1EKkMaSsN3jv72hB'
    b'PJd0Wa1aSfrFcvEbuAiegIWWpCB2IJ+VL9rRf5gJQ3T+GBU6+HmdfNMTlBbtXiXAbzOexDbq0CoKvi2ClVh4A790ctZp+bnP'
    b'w9iGjlf3poP4xftQIFjqfLgJkVkcqeCbXyFy/Xf8nHPX+fV7NBZaUzzpbfwWXlsYh29ND/zQrsYF2AY03XHjM12MlVRjVbI6'
    b'oTukYrQTIhyCR/1h1GZ/FS1TvI5GBI6qlR8jnwztTbRCx6CVgKN8TJOOiJQ+uR7NPmBUIyYyYnKjcEg6hjxC6RRyFQcfxb0J'
    b'DaEcYczFmBcZkzLmIGNIxpxizMWYPYyxGHMsVoOT7B71bz2lj9PSx2vpZ2vx5mrpGIfRCLjCMUjTQsyhqRM7jzoSfUxJv32o'
    b'XbxdUWPA8R1dE8Qf5OUF7rnw1N5TjUfnq9WkVBM4OpOBBLV9Gbuh6VOrH2eKM+1KY2vMH8LQaeRlz5wAgSTMNP0cixWmSZ3q'
    b't3NR4u1hEeuWjLciaLXGyI4NcCb/DO8ixq6SlforsA6OqJ/8we/3/3whiQeWQtSxm9ngPeBDVNFH4blKyTOIQ7FkzgMeyw2y'
    b'iQ09ooBxbyejBgAFViFKEBORn9PJF8kMZZFRN+8iT/uv+mG2xqLDlFcYC1nuhn/lKFo10BtvvMPJZ4wkEXuFsXNj0PDEBsQy'
    b'uZeZXJD7NGsKSKDI/Zj6PxvYlQEKk2NVYrKGlKx+sUNnlvM/97+rZCGX/wq+d5s+FK4p1uE1YwLLS53Y1BXwNEt5I+ribO3+'
    b'YmA5q6xBzhsh9sGMS37/2nV0D9KSNgOTRlBSHp7eVk+KvMpwNAwOf4/JBUvgD2elSPZN5qUv+n6ccD98r1iS1EqkDM7gg61o'
    b'OyTrbIgLY9b5rzsw2xOOQOfHQc5ymFyng8MzIshzWXif2Sud1w+veJUrKPULfbR6w6APq/OXk8cxkiMmy0AoEM57kV7UUAjo'
    b'v7XMBIA0jPJT6meY5AzekHFQ+V3oaQ5IzrmL86OFbwJ27XqWpMLLa7EFzW+wrkbyz9h8Qvu4Jp5htGzdw82MSO8cM78jaoYn'
    b'cLnoDBiVwIFEywtk1qPsIhmUWP8bfs5Fzd4H/NafxcRHNX4v6gmImomMNs0cgditBQ4NFsu7ljBS+fGHOtkFb/pYWWjaYoOs'
    b'mfjA5Upm2SKGEZaRGoJ8bQJwSMm7ovxHxyFi8Mbu5Qobz6NRBCmv1486y4BjzLqBeRXMV/+7sOU3P6/RLiEohkP6vh2H9I92'
    b'sqeFZpqEWLxVr59KF9Xk1TDLiJ5RT2cQ4dyOu8CwangTR/oaOj+onyrXD0tCrCImnn6ZQ55RsSrVR0vFBk3bLOieoYrKqvu/'
    b'yzKPK4u07yeWZf7RV5Sl3oUldfB2v6ZaRN4aRtOD3hp2L3ybI2cN6KYRkHAfc/unHLC+iLxgtTtH0074BkFzAKqezmEeQg+g'
    b'AIN0HubdEYoFVWSHgFXZyO3j9531XZY6mOxkqs/vWaKdP5sPEU+4+TBxjycoFu9gOlj88QOHNQ+EferZ9nE+HzReoCwYCtVZ'
    b'27AnE+Cpzk6nUr2DdJkjZ9NdwFUkUkgjV7qlRuQEzrNohy3gNPKlrMCR5WckpB3NCd9UjgZFIwFlbl4/As+DJEjYNIJCYk0o'
    b'TzV4r+k5hAnbYcxMFCB8D16TLrT1hyejscPar8llxkuDYpth5/PhmGOqeCteuCZT3FSWlzhyv0cvjmQLj/HHm1AeaYmuNqrh'
    b'FMnL1dyrHAytyIfXjwzqvMy1WFgOUG9TQqlF9f6tSPd8YyvRPbMRrwAjYJuCs+J1VZ9GggRIdvouMGccfeKtCCmvu+W5XLIh'
    b'2HA7rDYbxTGK+9V3L+AYd4+JaUhnb/bMKla9lz3hSa1R3cozKKbB1MVQZhbm2VRcwdW3zeTPG40O9KGLkvpevXnZCbodDmxy'
    b'hJguGyJmjY0h5iLAyopU2JSLO5MuS+fV0gsomY86cGhdLZOsqiG1UnyayRy8f6l/VlaXx8WMGyj7u1+xoSrCtvaZYeiW0ezv'
    b'EW9H1D6ApiffV/Yf/e2ssEsqHCrMfuGcnGfw9ww+AvlmvnCOT8g67UJTV7t0LzM5m6kFyo6G92ZpCi4sejd6eNtBLly6M8Tb'
    b'cHysQemCrC5qEuQb5Hw/uwXR8RA81X0pxCz/RQrd8N8H+xPOlEd/H8rgLkhFZYXtdVUohh0rp+Yg56Wx/fNf1EWYYoVIs3qR'
    b'mf8jO3ZSZ1LPwBQcuk5C3YEweBfcVteC+fMq7HZumdWT5q5zlD9urUPFTCsCSm2OCmdt0RaX1VJhdjnLrW738gou0+KxrC8M'
    b'Wm4tslVZCz3O6vVWh8fqmldrqfnSGFVW12Yrxai1OaqqqFwId1jtWiXQWHuubZPL4qpL48x2S12hU3BUpHFjdmKLrFXVTpfF'
    b'vsxu85Rv4b71rYQMp8MtVFk22a1uMnCf4C632PETAjxQpwTr9wRbNdqbXZBgK3c6EGyxOawucuEhVFfb65YDmMOwL7VO6yGT'
    b'wMx5CVkIdmzDXnLfyQ3AlwdYLa7yLQmrBKur7k7hKy0em9ORkGGpxv87epCwWV1fFZ5ht7jdXxWBFZFW7rHVWL+sgC8Ppey/'
    b'PBgbLnxVy3NsDs+dgs0ua80da4s2vb8I50qsW2zl9jv4PWCWmzW3BxO9sXzBEwuOv8VRscn5RI6waSw4bXlIVCjhjj2xxel0'
    b'h1bgjp3JkOaOrkWW39nBCtqsd48Vn+GsqoIajjOyj0M0DpBVVe2pGwcpdlhqLDaaBOPgOc5argANXocCYWaWb+OWCY5cG4Sk'
    b'WzweuzWnODMBfrmWOigrzW6vK7Jaqmh2BWdPwjgwl+WwVt0p1ng4R093MBgKcAoeWFo81nKP05UwITihyFmdEJjGrGYMxzKY'
    b'M6GEwnKny5q+mbNbKz0JFqgQK8WFdsYTrFg0AzDsIH89yysgM1tIhxGU8N5RN97Tz7gYzM9PvuOO0MrK8eBMqwVnCS6j4+Bp'
    b'd4SmOz3uiRkTDLKd6GYokENwkmPE4EeuZRO0NrCuQZvSLRWboTRy9BFc7tBTr4b+WjQcIK54eX61pRy6BrCu2umAbiJj5eh9'
    b'hFkgt0GiTFsVB1sEmSW3VeHKTtgK/4AvgVfmSASjCB5ngbXcWYMrnhaYYUd8y0G0znEKLs5qt1XZHLQulXFuodplrbKU15Vx'
    b'm10W9HRVxm2ybd64yel2l3FVloqNmy1VVniFeDa3zbEZ3hyYgcdaUcats1RVOeO5dR5ojjueS3oUQBW2ykpbuWD31MVzVosb'
    b'8tticUHcCmulBaAQo8pZYY1Hn0w1VjcmhjrC3yboV/hzAGpCceORxYo+SMYPrN2OvfOFaPPHg3A2fCFeBjl7mpAfdNx4CIxD'
    b'xZ1iVUHPlU8ohRaECY6sWA0LrXaYadYKTqtJ8HsNDAXZws+22e1aa/A1UGMGCiKaBh7baqAPgx+4nJvR4xCu3/QSqAtiL1uZ'
    b'6TMXF7mxQFZq4DNQMjpkgZpYs55I48ZoimxnDcMyeqY5KrTCExjUvcVqDxAVhTlAypgtni3ZLmfV8sxcm9tTGkJRZABCuSzp'
    b'dkBFlxMiOADRLXbyqxbynYvYEQpIA1QbFwHbgkM+LlZmEPvGZW5zCJ7x2eE0TpoImE+AHKC+NEdvIZ8hWTDIhKIYcCzbse/5'
    b'HPSvB+aOG3dNwpwCiJBP/ecO6WNaWrjCclhp7SU2ay1QVvgaXJ6Dq3AwRZ4T88C+TEBvd5tdSL4lZFXYcHEPyRgiFNptFWxT'
    b'DgGara5yWnf+iTKzbVZ7RX4lRibfatjYRyqdrqoy8q9miNy2dZx/Ci6fy+XSuQIui0vjHodnAbeRvswAT+PWwFc2xcmksC/4'
    b't/gH0uPXKq4YnoVcEZ5Wp0TfNTlykp6L0EcaoqK5sPBJk++acvc/7X8ByPH/t/+9KhqaRzZBL39lFv9I+v+P/8Bg/SckfnhC'
    b'+sREd/z2+MTExPisAKjhq/xuhZIySN2GfiO9On6ptVvYRpoYXKwSE+clhuYPR7OnxteoYdnk92YtgZcUjjt0Bn4pb3W9fmbB'
    b'gr3w3ZAy/ZervsNxCzM4LjqjLSpuMcB+zXGRmeiskONy4P9wesGJmUs5rgniPJ3BNbyY+VZXbvKCBW5I35NRWfmnpW91RaeY'
    b'lenJlZX/mjK06kRy+1+3pJyYqU/ZdfavSy/zF1LPXy1P2TN5UkrrnkZIE5+6flf6Uuc9IpTbmQ7lpQIsHeImr991FvLqwrom'
    b'm97ISf51fGvKggULUh70bUtZ2PDtxfB+Bt7PTH7vpWRoJrSzIR3qAnVrgF9ranFxMfynpg6tWgT1WJQMeSW/91I1lLkb2pKK'
    b'sP923hMB5bam/C/evop6'
))
