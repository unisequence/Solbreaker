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

from .client_sandbox_history import (
    PREVIOUS_ENTRIES,
    SENSE_PREVIEW_SHA256,
    PREVIOUS_MINIMAP_SHA256,
    PREVIOUS_SANDBOX_SHA256,
    PREVIOUS_ROOM_DIFFICULTY_SHA256,
    PREVIOUS_CONTROLS_SHA256,
    PREVIOUS_SETTINGS_BACK_SHA256,
    PREVIOUS_DIRECT_HANGAR_SHA256,
    PREVIOUS_BATTLE_VOICE_SHA256,
    PREVIOUS_LINEUP_SHA256,
    PREVIOUS_SUPPLY_SHA256,
    PREVIOUS_SUPPLY_HUD_SHA256,
    PREVIOUS_SUPPLY_AURA_SHA256,
    PREVIOUS_SUPPLY_COMBAT_HUD_SHA256,
    PREVIOUS_SUPPLY_TEAM_MARKER_SHA256,
    PREVIOUS_SUPPLY_ALIGNMENT_SHA256,
    PREVIOUS_SENSE_VOTE_SHA256,
    PREVIOUS_SENSE_EFFECTS_SHA256,
    PREVIOUS_SHOOTING_SHA256,
    PREVIOUS_DUPLET_SHA256,
    PREVIOUS_SENSE_ITEM_SHA256,
    PREVIOUS_SENSE_MEDIA_SHA256,
    PREVIOUS_SENSE_MEDIA_GAIN_SHA256,
    PREVIOUS_TERRAIN_AIM_SHA256,
    PREVIOUS_GROUND_MARKER_SHA256,
    PREVIOUS_GROUND_CAMERA_SHA256,
    PREVIOUS_CAMERA_EXIT_SHA256,
    PREVIOUS_CAMERA_UPWARD_SHA256,
    PREVIOUS_CAMERA_PAVEMENT_SHA256,
    PREVIOUS_CAMERA_LOW_SHA256,
    PREVIOUS_PORTABLE_SHA256,
    PREVIOUS_SENSE_MEDIA_SCENE_SHA256,
    PREVIOUS_SENSE_SWING_BASE_SHA256,
    PREVIOUS_SENSE_FISH_SWING_SHA256,
    PREVIOUS_SENSE_BANHAMMER_SLAM_SHA256,
    PREVIOUS_SENSE_SLOT_COOLDOWN_SHA256,
)

INPUT_SHA256 = '2dc4ab995f04313d93b998b366067538b035d45a696b4ced046de356ca7b5a3d'
OUTPUT_SHA256 = '5c888f890675fa7327284c913cd71805f9336669fcba551d58dd8bdc24ba4911'
VA = 0x4B1EA00
RAW = 0x466E600
SECTION_USED = 0x2A00
# The sandbox occupies the final PE section, whose size is updated on patch.
SECTION_LIMIT = 0x16000
MAPS_OFFSET = 0x3000
BOSS_EXIT_OFFSET = 0x3900
CALLS = (
    (0x1C08309, 0xCE3490, 'sandbox_controls_page'),
    (0x1BC21D6, 0x15EAF10, 'sandbox_battle_fov'),
    (0x1BCE0B7, 0x1BA8960, 'sandbox_arcade_camera'),
    (0x1BA8C8E, 0x76FE70, 'sandbox_camera_center_ray'),
    (0x1BA8E62, 0x76FE70, 'sandbox_camera_corner_ray'),
    (0x82C50B, 0x7890D0, 'sandbox_marker_visible'),
    (0xB7E690, 0xB84750, 'sandbox_zoom_changed'),
    (0xB00531, 0x7B70B0, 'sandbox_particle_update_queue'),
    (0x17624E6, 0x1322150, 'sandbox_prepare_tracer_effects'),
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
    # Relocated native aura callback operands for modifiers 118–122.
    (0x17E739C, 0x180CC20, 'sandbox_start_healing_aura'),
    (0x17E7439, 0x180CC20, 'sandbox_start_healing_aura'),
    (0x17E74D6, 0x180CC20, 'sandbox_start_healing_aura'),
    (0x17E7573, 0x180CC20, 'sandbox_start_healing_aura'),
    (0x17E75E3, 0x180CC20, 'sandbox_start_supply_aura'),
    (0x17E7645, 0x180CC50, 'sandbox_stop_healing_aura'),
    (0x17E76A6, 0x180CC50, 'sandbox_stop_healing_aura'),
    (0x17E7707, 0x180CC50, 'sandbox_stop_healing_aura'),
    (0x17E7768, 0x180CC50, 'sandbox_stop_healing_aura'),
    (0x17E77C9, 0x180CC50, 'sandbox_stop_supply_aura'),
    # Short effect slots for FakeDeath, Sacrifice, Afterburning and Dash. Stock uses
    # their separate start/stop methods and leaves these slots empty.
    (0x384655C, 0x8C1FD0, 'sense_timed_equipment_effect'),
    (0x3845FA8, 0x8C1FD0, 'sense_sacrifice_effect'),
    (0x38464E4, 0x8C1FD0, 'sense_timed_equipment_effect'),
    (0x3846548, 0x8C1FD0, 'sense_timed_equipment_effect'),
)
INLINE_JUMPS = (
    (0x182C050, bytes.fromhex('558bec83ec0c'), 'sense_item_fire_hook'),
    (0x1BB9481, bytes.fromhex('8d885c010000e884c5190084c0742f'), 'sense_lightning_effect'),
    (0x1D64C04, bytes.fromhex('83b89401000002'), 'sense_hell_effects'),
    (0x1D65C03, bytes.fromhex('83b89401000003'), 'sense_lunar_effects'),
    (0x1D65CE4, bytes.fromhex('68d1f8e40a'), 'sense_boss_effects'),
    (0x1324024, bytes.fromhex('8b4f0c6a00'), 'sandbox_optional_tracer_particle'),
    (0x1237308, bytes.fromhex('807da300c745e800000000'), 'sandbox_zoom_migration'),
    (0x177D6B3, bytes.fromhex('c645fc2ee9eff1ffff'), 'sandbox_options_loaded'),
    (0xAF5450, bytes.fromhex('8b338b8e94000000'), 'sandbox_particle_lifetime'),
    (0x1BCA078, bytes.fromhex('0f54c80f54d0f30f58d1'), 'sandbox_spread_ring'),
    (0x4B1DE64, bytes.fromhex('837d0c7f7418'), 'sandbox_setup_reply'),
)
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
                          f'. = {BOSS_EXIT_OFFSET:#x}; *(.boss_exit) *(.boss_ui) *(.boss_rodata) *(.late_sandbox) *(.rodata*) *(.sense_effects) }} = 0x00 '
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


def _preview_entries(data, sections):
    """Read hook addresses from a hash-pinned Sense preview executable."""
    section_end = client_recon.BASE + client_recon.MKRAY_RVA + sections[-1][1]
    result = {}
    for address, target, name in CALLS:
        offset = client_recon._offset(sections, address-client_recon.BASE, 5)
        if data[offset] != 0xe8:
            raise ValueError('Invalid preview call site')
        entry = address+5+struct.unpack_from('<i', data, offset+1)[0]
        if entry != target and not VA <= entry < section_end:
            raise ValueError('Invalid preview call target')
        result[name] = entry
    for address, target, name in SLOTS:
        offset = client_recon._offset(sections, address-client_recon.BASE, 4)
        entry, = struct.unpack_from('<I', data, offset)
        if entry != target and not VA <= entry < section_end:
            raise ValueError('Invalid preview slot target')
        result[name] = entry
    cache = (0x12466cf, bytes.fromhex('8886a4000000'), 'sandbox_zoom_cache')
    for address, stock, name in (*INLINE_JUMPS, cache):
        offset = client_recon._offset(sections, address-client_recon.BASE, len(stock))
        code = data[offset:offset+len(stock)]
        if code != stock:
            entry = address+5+struct.unpack_from('<i', code, 1)[0]
            if code[0] != 0xe9 or not VA <= entry < section_end:
                raise ValueError('Invalid preview inline hook')
            result[name] = entry
    return result


def _patch_unpredicted_shooting(image, sections, stub_address, *, previous=None):
    """Let Vehicle.showShooting play one extra shot without a local Fire."""
    call = 0x18451E1
    play = 0x182C390
    offset = client_recon._offset(sections, call-client_recon.BASE, 5)
    old_target = {
        PREVIOUS_DUPLET_SHA256: 0x4b2cb21,
        PREVIOUS_SENSE_ITEM_SHA256: 0x4b2e050,
        PREVIOUS_SENSE_MEDIA_SHA256: 0x4b2f6f7,
        PREVIOUS_SENSE_MEDIA_GAIN_SHA256: 0x4b2f6fd,
        PREVIOUS_SENSE_MEDIA_SCENE_SHA256: 0x4b2f71f,
        PREVIOUS_PORTABLE_SHA256: 0x4b2f737,
        PREVIOUS_TERRAIN_AIM_SHA256: 0x4b2f7c1,
        PREVIOUS_GROUND_MARKER_SHA256: 0x4b2fac9,
        PREVIOUS_GROUND_CAMERA_SHA256: 0x4b2fd95,
        PREVIOUS_CAMERA_EXIT_SHA256: 0x4b2fe15,
        PREVIOUS_CAMERA_UPWARD_SHA256: 0x4b2fe15,
        PREVIOUS_CAMERA_PAVEMENT_SHA256: 0x4b2fde5,
        PREVIOUS_CAMERA_LOW_SHA256: 0x4b2fde5,
        PREVIOUS_SENSE_SWING_BASE_SHA256: 0x4b2fde5,
        PREVIOUS_SENSE_FISH_SWING_SHA256: 0x4b2ff5c,
        PREVIOUS_SENSE_BANHAMMER_SLAM_SHA256: 0x4b300fd,
        PREVIOUS_SENSE_SLOT_COOLDOWN_SHA256: 0x4b300fd,
    }.get(previous, play)
    if image[offset:offset+5] != b'\xe8'+struct.pack('<i', old_target-call-5):
        raise ValueError('Unexpected shooting effect call site')
    image[offset:offset+5] = b'\xe8'+struct.pack('<i', stub_address-call-5)
    stub = bytes.fromhex(
        '8b442404'        # mov eax, [esp+4] (the count pointer)
        '833800750e'      # cmp dword ptr [eax], 0; jne .play
        'c70001000000'    # mov dword ptr [eax], 1
        'c744240801000000'  # mov dword ptr [esp+8], 1 (bypass the local prediction gate)
        'e9'              # .play: jmp playShooting
    )
    return stub + struct.pack('<i', play-stub_address-len(stub)-4)


def patch(data, blob=None, entries=None):
    digest = hashlib.sha256(data).hexdigest()
    if digest not in PREVIOUS_ENTRIES and (digest != INPUT_SHA256 or len(data) != RAW):
        raise ValueError('Sandbox requires the pinned ATGM client')
    code = BLOB if blob is None else blob
    symbols = ENTRIES if entries is None else entries
    if (len(code) <= BOSS_EXIT_OFFSET or SECTION_USED+len(code) > SECTION_LIMIT
            or any(code[MAPS_OFFSET:BOSS_EXIT_OFFSET])
            or set(symbols) != {name for _, _, name in (*CALLS, *SLOTS, *INLINE_JUMPS)}
            or any(not VA <= value < VA+len(code) for value in symbols.values())):
        raise ValueError('Invalid sandbox code layout')
    image = bytearray(data[:RAW])
    sections = [struct.unpack_from('<8sIIIIIIHHI', data, 0x2D8+i*40) for i in range(7)]
    previous_entries = (_preview_entries(data, sections) if digest in SENSE_PREVIEW_SHA256
                        else PREVIOUS_ENTRIES.get(digest, {}))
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
    code += _patch_unpredicted_shooting(image, sections, VA+len(code),
                                        previous=digest)
    virtual_size = SECTION_USED+len(code)
    if virtual_size > SECTION_LIMIT:
        raise ValueError('Shooting effect overlaps the end of the sandbox section')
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


ENTRIES = {
    'sandbox_controls_page': 0x4b2bc6b,
    'sandbox_battle_fov': 0x4b2b930,
    'sandbox_arcade_camera': 0x4b2b4b2,
    'sandbox_camera_center_ray': 0x4b2b474,
    'sandbox_camera_corner_ray': 0x4b2b493,
    'sandbox_marker_visible': 0x4b2b968,
    'sandbox_zoom_changed': 0x4b2be57,
    'sandbox_particle_update_queue': 0x4b2a076,
    'sandbox_prepare_tracer_effects': 0x4b2c03b,
    'sandbox_tracer_update': 0x4b29ccf,
    'sandbox_tracer_position': 0x4b29d44,
    'sandbox_scene_shader_clock': 0x4b2a0f4,
    'sandbox_load_keyboard': 0x4b29886,
    'sandbox_save_keyboard': 0x4b298cb,
    'boss_stock_panel': 0x4b248b2,
    'boss_screen_root': 0x4b24858,
    'sandbox_boss_menu_open': 0x4b22300,
    'sandbox_keep_replay_markers': 0x4b20c13,
    'sandbox_graphics_page': 0x4b2162c,
    'sandbox_blur_material': 0x4b2b9c0,
    'sandbox_scene_graded_blit': 0x4b2bbff,
    'sandbox_scene_blit': 0x4b2bb93,
    'sandbox_refresh_score': 0x4b2076f,
    'sandbox_message': 0x4b2a183,
    'sandbox_reset': 0x4b2b0c3,
    'sandbox_frame': 0x4b20873,
    'sandbox_compute_marker': 0x4b2b75b,
    'sandbox_draw': 0x4b20c75,
    'sandbox_mouse_hook': 0x4b1ea0c,
    'sandbox_binding_menu': 0x4b299ce,
    'sandbox_binding_caption': 0x4b205be,
    'sandbox_binding_name': 0x4b20102,
    'sandbox_set_binding': 0x4b2064f,
    'sandbox_reset_bindings': 0x4b205f9,
    'sandbox_controls_version': 0x4b29973,
    'sandbox_migrate_controls': 0x4b29924,
    'sandbox_minimap_extent': 0x4b25a07,
    'sandbox_scene_particles': 0x4b29e8d,
    'sandbox_open_replay_folder': 0x4b29b3d,
    'sandbox_scene_animation': 0x4b29e2d,
    'sandbox_scene_wind': 0x4b29e45,
    'sandbox_scene_wave': 0x4b29e5d,
    'sandbox_scene_trees': 0x4b29e75,
    'sandbox_notice_attach': 0x4b207ee,
    'sandbox_notice_detach': 0x4b2082d,
    'sandbox_project_markers': 0x4b20ab5,
    'sandbox_gun_marker': 0x4b2b242,
    'sandbox_blur_slider': 0x4b2170f,
    'sandbox_training_roster_added': 0x4b247fe,
    'room_header_description': 0x4b212d0,
    'room_load_description': 0x4b2114c,
    'room_get_description': 0x4b2144e,
    'sandbox_move': 0x4b20936,
    'sandbox_stop': 0x4b20a3f,
    'sandbox_start_healing_aura': 0x4b2c07d,
    'sandbox_start_supply_aura': 0x4b2c08b,
    'sandbox_stop_healing_aura': 0x4b2c09c,
    'sandbox_stop_supply_aura': 0x4b2c0a7,
    'sense_timed_equipment_effect': 0x4b2ff6a,
    'sense_sacrifice_effect': 0x4b2ff6a,
    'sense_item_fire_hook': 0x4b2d2b8,
    'sense_lightning_effect': 0x4b2d226,
    'sense_hell_effects': 0x4b2d254,
    'sense_lunar_effects': 0x4b2d276,
    'sense_boss_effects': 0x4b2d298,
    'sandbox_optional_tracer_particle': 0x4b2d214,
    'sandbox_zoom_migration': 0x4b259e4,
    'sandbox_options_loaded': 0x4b259d4,
    'sandbox_particle_lifetime': 0x4b25940,
    'sandbox_spread_ring': 0x4b25976,
    'sandbox_setup_reply': 0x4b25992,
}

BLOB = zlib.decompress(base64.b64decode(
    b'eNrsvX1cVNXWOD4DgwyInqGosLCo6AnNkim7MWk3FAaonEJxBF/TklJ8vXgO2AsJHgbZbI9xw5e6vVzvU/de782K8g3FangJsOw'
    b'2IiUqJhbVwaHCl6v4kvNda50zvJh1e35//P66fPTMOWvvvfbaa6+99tpva6sG+Mu8PejYu6baCT4pzCeZVdXn86WpA241GOS6sC'
    b'kd87adPe9k36Sz2qCy+TcafR6XWwxTyhMe/buBVU+b4fvK6p42o9YpZLgLayx5NxrZNxnpSr6Z1Sp2Ve60COF21XdPmq9JsNhV1'
    b'iKEBypZ3dMehRSAM9swtwAIgFyzDdnGCRN9ZQnHFwXyGRd2Y3DGZPavHRBckA6ZZweqHwNhj8rdPslkdXutrMHqZvYuxd6VbUgD'
    b'DJMzfOVrIDWrh5fok4sCXafF/dxuttm7hDVuYZtbyTo1baaWcYa68naDobCBw3MyIAc6mVNljk5l5e0bDYCufFUXIHCL+cr6ewE'
    b'wESBuxN0AsHnZAdzZiYQlsBb1biBqKqsHssS0fgQhLyf7ypsBEauBZJHcHmZtAmqkwQAuALC1yeUW1tYwZ/tkjWLubHc1SYN8Uq'
    b'evfC5F8EZAaHaIT1IRuB8juMUjUBLm0cqy43qgA1mlvP8sUKK+OQLKVb8ZnumFnS9imGsOwK3uk2+ytdPhrcG1DJ7p4x6yKq/t2'
    b'mowKInBzDULQMK20VzBGIprLj4z7prI12JaNfqiz5dZ+D5CDSaDQbqGuxbAOyv6CbPkriX4kfRTASc8ibZaabNCuWQ/q6xugTzS'
    b'OBGhrHtxm8GgPgvo+tXF+duwLny3YV3InWH8xS7fH0yuQ4KrHiv/K6NQ9D68ZJtY/VxDnMEwd9IN8GXwlcWcANbWAg+LXoVwZWU'
    b'yVd06rDq+mqqrRlk5AYETtdr17eVOlTs6WWK8svIxCvDtVRwnlfWZQBhLHMO6so0QT13+E5TL0TkVmD1Y2GY/OWZO3gAmlyEVRm'
    b'X9iwkQuUudCpFYTWbF71xN4qBS+0klraXg3JjcgIrflch/hagl8hvI/9ewNFhjLVRi34YLQB+UezL7AiRvgq/s1GmsaeY85XKTZ'
    b'N/IJ48BlP9WHKcmQLsBGo75yuNAPGz2U35J7p42E5gXNCvoTah8nwclSbxKrqyADAMkELOCyr9jy0bp8mDjjG1k35wULFlh8LBH'
    b'wmOGBR5O80lhet1JYUr1SSGzDYOiAFB7UgifZdKhtRg3YgaADwI4ARJM+QTAH8OHGfBaxsVDSXjO+HQ+NZUtieBSFMu08BmRQrg'
    b'B0JnZ1NRpLGf8TLk0NcBgMM4QwsfF1zqtu6Htl0aFFh0Sg8feO93sE09Y3UWHps2A4pEm0dp+Otsnd0Yxewu2q84GaMdYpHB7q3'
    b'xujjSowd5phO96e6vVG2zdLZ8Lyb2B2zs/DAWgtUlJNbKWM2esTWfOAFCuiSuZFNRKYazF2lSfNOjwLWfOKGMDALFSbOioNFCUQ'
    b'a2Ks5U7Wib6PH0llDUohZ6/zzNMVqTWdPYJOw5kQRR2VpEL2j81FNZGYyAAjgOxvn3c3tI39WT16mHYKK+HJ8h3FNTtbai85J2T'
    b'ArBARVdAObCIbdzeZlu1InagwSBafPY2Ob9toOS1ujuOQzSoh8LpEFHI2C2MrF4aWomF79ivhayeXgkhIxtzOg7kfwvVU7xlu8H'
    b'wBLfDe7i95YC9pWBPmJxvDnyC2dsPLGw/kt9yYOG3XGqR5kGWwraiAKwdW5c4FT4b7CqKDrAXf7hDrW4zA+/pY0ZnSFcaNFEWFo'
    b'P6L5pNjzFxexdLijGzbuZsURPvwl7Dwp0t2EvwGW2sq6ToWsQOmHnRiklQNmywvwd1gARJAyGOsG0LRWFn2Qn1J2hVHTf4elWEU'
    b'tJ8y0uBwLRhQeKtLwXaAqSrmYdPjAGIyRYqhvCEWGymrMbqtoVKA/i4UbVWt1Zt+yez+nR1DfRkhbUbsD/rNDNHlxp8FhrucXZO'
    b'Af2YYAgaduRdE4gBlINLnenskO8LyJeybkgYgcW27obmmRrHStpRfPauTE1YmZakV+1oRF6feCtV7Qh5WYQAqiY3gIMIVmENqfe'
    b'sBh0Wb2ANUqD8CejhBnsrwpndw+zNWOstSvGsCgTsUYqfrEDGt/lQodobuXMP61b/dcHnQ5a1oo5LGaCsq3sHY7erWylADLAe4v'
    b'Z2Zd1eAKt/0WBBVShZBG5FcKkfHOgHf4PgpX6wyQ/+EcHT/eAgP/gcgu1+8AA/2ATkqnf4wcF+8JUIvsYPNgO4NLgISjACijVmh'
    b'hiY4v0RP4fCZ0rB/dHiuY4rsB9xNkJp285TsiuVlGBlXTQi+td5ZEaLt0pZtxj51K3uojhK8W3EtnahaB/m7GyHoL9oya8mRlHy'
    b'5yl5c8dT1AHdqWF4uica5HIvRptL0TwdEyna77Vo6Vq0u5WUMGXdQ1pu6u8BiOq6FSrFdTMSjmWegEhuhqAEZm/tCEMsjwAJGZi'
    b'okTna1eDz2KW0n2mBdi58YFTSPAXnQoSVX13EhtA2Rni+Bd7mO9tCxypJASAbbd4DrAZo+OwcVb8rqi/9O3VgcF9q/6oDT1xEmq'
    b'Cfa1HW5WJQqok72lgkSzWD4k0NY6kW7mhmqRHc4WGpkdzRylKjIH2Wlr7oeU2BpgyA2M5O5uwSPrAoUz0F54HcF1AIp3rYjHbgt'
    b'zKjk0ELj+DCB5lGJR0LlBuY4L16vrM9VHYHKJOu9XAKl88NXT5N+CBy572Q3LVbDNo5A15s+6RkZYIxYQe2B/lcgLQezCrQN6yB'
    b'TQjjzi42wQLSIYG4dCvr8rUyVp+lGhlcsDw4WgySG4K9gXKDWa4bwbqpxap/vhnaY81meDqpx5thxn4Ouz2HRYitFWK/gh4M/0P'
    b'HllknxB6F16P4elKY4BZGrkgCRZo7+KQwswX+e+B/o3ewkHEI0pc2gk4VYveBSo2E/jA8DbrI8FSzZsLEY7YNY+AJKgcMX3/X1c'
    b'7HTeITM5kphk0CVZk+HX7MIDBqOjbxxtsSY5A8VdjuqVaxR542CR4LO08Kw93w8veN28kIh8+PeXockApkZjbC7/NIJ8RYGbYDf'
    b'2dAV215ftd2fJ+yF/4D9ZnTUuGlA/47urTu25KeCV9QqCmJ0yE8fTw8EtMg7HN4WW8hTNOrwQKFDMOnzYJH+hzvfNY4zOOnbzjk'
    b'PfwYINiD1DVSfpmfIj0RGh3ASstDkHL6AQC2QuABBMwBwF4d55RmgO5F6FzMjTLRC4aFmL8AHo+Lrt0QcD3GWkIdHXwlQvxMLxo'
    b'qQhKQEZ5s0u2QyWbWxR4C7oQvQsKfADrDH47o1wOTqSV3xvIVRaR7m/mKEnppqZwE6Pm6VahBwgJcu5ljj2hV8lt9W4IK0E4tL5'
    b'hWiMo6w9fEHXuU8iVDPQZ4V8qxy2dnfU2Z3O6Zeh9ikYIrM+HH+64/a7nSjGpYNPOishsgpFY+F5YXxJPKQmvhcW+tU48AxpAYw'
    b'lZRHK+AkQaw8WWhXhM8751GRcCOjO1Td0E3zA6C7WnpAHrLW64nQzQn2Aj2w445BgqUVYTK7VrYljlkW8hJRrR81OFncSzAEiNY'
    b'ooUlhrFEE0s0s8RYljiKJUazxCiWGMkSn2WJy5hsGIJ4LkTic8lQfC6jZyzhH0FPCz3D6Gmi+LOiKHd6zo3CzEGNrAqMgkDZHXV'
    b'fKvRA0vcNcqVB+4PgJiaPx95f3nMNZUjPEZTtdHquoucuenbSk6wF+RF6TqJnHRZejjASUfSMpKeJngZ6NlKcU1SITo1kSht/Az'
    b'67CPIKxaGBk7wGzSB5i04pKx+FWMpH0DOWnjH0HEPPeHoaEGN5N70voedcem40Iq5dRg0XWe8omOkToLmZrIe8i1k1+0IpqLuhA'
    b'C2cH/jTJpdP/E4pzFyyPNAWLB2Wl0cZxP07yXRoRCOm5gQoEBj8iDUcjLQuGDuY5/wlBoMD5/Cr8MXmkf5me8YsBdmWmkQBJKNR'
    b'fQ+HLM+Y2VLTVH04oo3sWaN83kgd+JDdcnWwq0lIOmBrWRosvLPX6PEOnN90tZJkCTY2DmsBcVTvAU4FPXI9asO2Plq2IHIHGqE'
    b'1eYPwI4o+PKhLcYgxHZr9zBovxdP0hqUsmqLso/hlMfRxMDdc0xXTDwix0LhnfkJJSrQkM6oh9x1Qf0F7h2JsyjHnVkyuZ5dzrT'
    b'CyBPHmhGNOiNQKar1aKHejVZihPBtjltu7fHkXNPPt2aFovhXBM52dZ/vlzvHMvoUHMnsdh6Yh7WL/YnY3hyZir+CJYM/uYvZNa'
    b'sMPZAHYK9X7jmtdJjRAg5/rFsHVjR3aMguY9j/gWyWKFnwcJQNpFxD2KBZqwywy2luFFf/SrPh74P8jJiG2Xr3Gp1WuULRVC3oO'
    b'E1wN/5NNwsjvcvOFWNCE049MgAd0FuGmGEgF3PKqj2LnP5jPNMmdEYq9kY2PCQMj3cJBSU6KgZ6aP2oC4/1dI1nuGQgEzDNUIfY'
    b'j9YvjaDeg1SnXRfIZdSyQpYN17wENwe3uBgMNOEJxCBLbKMTWsIPqkovUGw+BYOCHpcOLDfqQtQnGY4dIVLm9kju2MOfGoCUXc0'
    b'GNVvqkCp/k9kl1kzN8Hu7cWORm1ULRehznfw3j/NWUBsTFkgB57oIaRh7lPK3BUkHjWwzquZ8o1yzm3OXLNel8eQRfgtVZP/Utf'
    b'mtP8R82w2tP8anwjyDIrLZ1Aa+lCiBTJywNiEbadrFq4IPLuUkcUrRbvBLKKMcbnkJZTTYLI1PMOQHW3Tisb8R2pDzZ/ajeotWY'
    b'63C8EYfPzlcCcQZmAdjCQXGNNxvZ2rnwypQl+NzL12IAc825gJMuIjyzg9XNnTilgh9ToJC33IczLoJrI8rR+8sAOkxwvUwfz8I'
    b'HhKymD0RoEG+cGwf5ccpPKY9PAFtNqYN39R1AOhVUxMIG15YL2iyO9XSDqxLeb0SVsXXXBZwZcsMzBAct33iRlqA2mu9T1mKaic'
    b'B60L4oazwtgidYUJ5g4GfhylyinFM5fJ5H/dQ8VRlEgye26qNGLOeqj/bAT4LcLUjHFBmngpTNm7Yif2Yhvc+ZhW0D+Fp6J6oV0'
    b'0c4LknTyqN6vcgrRI3TMtdY3YXvYyycyRLWuLUQb1Cy7aK0XanaslUrYRkAjTRwCmZbi4jbOLpR5GW/x2KXIGTrKoJnXsA5sHu0'
    b'4mhVoyTfpRNHbPNtxXc1HAiR3yc+ThF/P/90pOJCzEAnojDW82SLYBkAvOKTiUHIKGKbhlljE6ECMSNyUmwNUpGymabjkoP7kai'
    b'Tdb1OkGsNoiBEyjN3ZaiuY4gRgTrXNXqnitfwosPI9VS5Oz8vVN51GHkv5F5v3S2/P4uqZ4iWd7KtXvqz32LhJJkNrjd0Ial8AK'
    b'XrfKgYriQ+iCNs+bxJWO8eVsM8zLXxAtkSrk2UpEKXHfn8QCmsgQLT4dM7WD4flhuiJF6lJQDr/1qdNA0AH3voA9EUarThJOMwT'
    b'sE214vwlK7jFG5zvYJfg+T3N2B2QlE8MHH+IaiBN/rUQC1PhBoIxBpIJ873F9UMv6R2nAP9hcYVl8zp6sJrsNk+dQ3Wwady9+Dc'
    b'K9QvVSBMMk+jhjBzhq9tvjtSKQrEisEe/JLehH02WR2BSOpHXYP9yT6tN1Hn70WltgX05f0F/rcLXtRhUgzIaGKk7wZDFGthS5e'
    b'xzWhz6ZWBKqXj6R+hZp+JN4hfQDp1YCdpvo/lZywGaTJPjIYPCzs3rKbw3FFUE8VHoPm7fGQxN9hbaQbQ3tBgb9NmMRrs7WTIJE'
    b'ZnAxmt3NmGUzn60MTejrM43sd5YrxcFaNNUWwUn8jO83mecLmfmiFXocljINzSBB07dK8BBh2/jr1BxngY6xcz0VgQeSNNFXXcF'
    b'qhZqJhMCxHA8OLpzxZ+DEiibvTwdDBJI8803VjDnBUFXwWIN/HEKF6Os1RyVwDYrHJbgNxthLRovASqryYZDKftFaZ+8SwUz9Ib'
    b'L0iVIJ6wM6sibKlJfmhZAiSJFoMLH1qGxCM8dGlMD4KCUwWA4BYDVGAvigj1Th1FyFJKaAG6wYSuLjwqQ0Tm2LQxQIzOjub2jRo'
    b'TTbJjkyk7vN+3+XRilEUomg+Zys/EgpUwG+3FbhgZ3jcDCVk5AfmSOAKkJYGnT+IPZQI/FXsldF4m0K0RMfqgUjVS910JHReMGF'
    b'niApa+BPosGBixRLEhEa1WYPPKxATowP4WT6M1y2txaDXF1moDuyl7hJGf5AkAXzeG4DUnhUerMU0SRPAIsZ/g6A0NNozz2hjC8'
    b'ehBglvSl2h2m2X1KErbIYzcS/FWJ2jfEPUYjudEjLyAyuDRJYc72oTYA/qo9aA2RA2fAaIDA8jpOMJztEM5scA4yYNlvQo6bSH2'
    b'U2CfhYbHU2AMainWjMTw+Uu0gaXF4cFBPYRi4eyAPPyhBTiQFL3XEEPFYBgRRUKbEjLcQizYQI1c2jRw6bIz9UtuMBmkMNdpSZC'
    b'fGWWQQrxPV96Dyiyo8p9Ib3q0q0k0s7PD9tqqcx7VGxzS2QrNDX4XtuG8azuOqLpA6MRAnhgLZkUrO643B2gLYI9Dl9DTINSQ66'
    b'k54ORG4bd/bjuPFubSUSx9WQY1Cu6oUP+0wGDI7KMdant017tXoO56/4o+uuumdl13GRb4dVcc6K4XR/cZfbB/pau5lHQFPNUfv'
    b'6Z50dqgiuE3Q78PzDEBEluXdDNrAOW/GwBDzkCUc/Aif6O9IC0dwychUv9gW8k3p7OL6lBCPOwKnHaN5sF8eRRztDF7q1ryNU3o'
    b'KS+iRQRckdW7gOS8ILnbJCVnoInrtzOSI/jkSH8XClLik1p9+3ANTnD9DVt1fuudwspXaPKvjdtb1P+FHqcDh/KF91MfspynmKg'
    b'DzJWXm4W8JYq9HbBwZwuzNwMuNQUo+S0ZZrp8UryeR2k7ae5hPqn5P6b8EEf3aCPS5FRNtIFG8sB0YzjyZhA81ae/0pleZjwMTN'
    b'dGeC3q15SN+ACr0UZ1MCi8T/4gzUjzCew9LKTXYqNfyQzqcwW+yTtxNdUgXinvXEUvoVhBMzq6YcCiVzplv8KC2a+Gp3r+qJ59w'
    b'rYv+2Q/R8s+RP7BzCrU3hFrerpqp8QTLKjgutWqozQWqlXvbMf5zW6au53QbStTNcqaGL1NVeS4D740TgM51Me9ILc8P0wp/vSL'
    b'd00Zk32eacBkoehPWJkZFtalHu7yD4GKDTSTUduujbq6tIE8X6kNu2mmIT0M8n1YWdfy44pAm0VKUso2QNeuBfK0dmitA/jEMIj'
    b'GC1q0McuNPDWebJGx8UTyuqQXlmPSEJpeeWkkaqUurDr4JBkXuvuvWoKhP1pATqQImoTboTwW5lC5FInzfvYwWlOIoGWdKJB7bo'
    b'8Gqef2GBA+tahNL4x67iuiJ4/V6hUdKM3ndnV0okmCvtjMHe08IdZmhO7e3ilXkRrnBjH4PjBg7s8da0uMJS028TtU/p08w8Shf'
    b'4/lwSx9PEtM5SlmlpjGB/DJJpY4iaVn8mQATOeQr4itMDGGO5u5o4VJkVxqw5UcKIIzhud3MikC9G/Qkl2ykUvtzBHN8sNwblYy'
    b'M2eUXBeNfPDXpXrnYGTE7wfTCguUHOqWObqQHfZO9aUjuoRYtJLG9AyUpSHc2TU6zSSF88G21FgpFKKlxarF3wJl+RYgQpE9M4q'
    b'MkCfUBeQ/dZqW66WjeNB/g0j/DUICpoPmF1j+BuZ4A1Xyi2okEWA9xBqCCmpWgFnzCutWZZT7eiBnDLe/ARyewwcRUYOlYTjssi'
    b'WHSTfxF6OB3a5DYiQPVJ4f89bSQFujGKY8v+TgCnwLAJQH2AlAlpyL0aQbuH0DTue+CPlauOMNbn+lj7b2tfFk7HQOsm4lf6N6C'
    b'gk4wapxNr8DuiCLfSPpkuI9+rjZuauhGC0qapHFtPoDY/F1bbQGChpnHYL4avwGnWMBQYURrjrvKxzOvghZAwE+D6D1+FUUCKKz'
    b'nVRUNxnEB9UxEFmui+tDZI3J4O8ZeL5ZnRKGfM2Cp9p0GBGHoa7ICDJESLgRxCcNl/PDDGIML0bNxBPieep0aFURijzrB+CRUQr'
    b'NNhbWRqd5DL59ei41ZsMl9aeeH0jr/wNx/b+wEzUXcxSw8+qjh7VGUhS0JOFzGNnQbgN7kdpwhFTw1dxRwAnYj8tyJTUSViuFyJ'
    b'UJpDBH9DStmzD9U9D4gF3VrB6/YtOQ30VQsINq3QS0wswGcWRPilvkqguoS6Ur5KooMn5D5CpauBVDMdlB9cu7DQZ/dMH1JBFZY'
    b'EsME1zT8J17jLToocfOjcXsCngFydZp8TruKOIDlD+SeHlAvP5I4uUB8TrtJ+vbpWQiu0TA5zotFJUH6CahKMpVZHWLNwgWmSRH'
    b'JrEoJ7GwtzFnO1giHm8ElrTwiFZukCM1+TuSORQOMCZJPqB/c7STKJ0gUboedZRbrotsoIyJqTLmJleV0dCiaCCt6wILATEI/sO'
    b'p8JicBAYOGGCT4+Hx8BiGhljyeMW+CT6TExjtC4H24fRwO5p5jmbQQLRK7R8jQO+MayQUUR3xLWHO2oSTjBW908bwKW3h5ThDCw'
    b'Zg7yStbTNO3QounO52NQlF1Ec0DvMoaT753GPCyhE0fVUrxO7RloBwIQMXVCbsFkY+vwQt1eIQI6F/c5OWjYxTL0LsBaDxLY12y'
    b'1rtd0o3RqugaFP2AZ79QuxFeP2JXkeuFwndTgofjnHXLyOTGfOd/sNJYeZ+gL2v4wL808F0tHy4gOLMrBZiPwMwmOBTVj5Lc5sN'
    b'ZE5/WKCZ3d0QzmlHCsT4HALewYQ96zRo9a7cSPbw8HPCSFzgaUBQkUYBrp/wLVSwTwntOzraYwDQdn6EE69BUhmxlPE1Bv/8OAS'
    b'+vlH7fVnjUvjmCoMmCkMPkz1xMI014Oc/p4DJClJ+jVw1l5ri4Ay/UD8+GYJ6vkZONBh6Pu4Ee3LqFEgWiZCzANlyRGuk+L6rrf'
    b'f94td9kgVP7w34+zGcCCON4SjweeT3UYQNmeL/gNBXktCXsBMk9o5GPmMPCLyFTQehH3YYVWJkPysbdNA30L2rjxyiDuwqnjYCL'
    b'IrB3BnWZUxL4E4L/CTpe5lGBqMuuytY02VxKH7KHrRFzqtlLaCp1qr4UY/oqo7gVA5+K+vz3sO5njqcvHVhdHUMBXb2AJT1KyGK'
    b'eguBL/QBv4jgwQQ2+HrBGxF85ksEm/qAP0BwG4G7+iBpRvBuBL96qg/4O6TqgFqBAa5uAnUDSHl/IM5PVzNXYy/B/EvUFjs6UB7'
    b'+CcWjrRANuUFoF8UraylFtzpsIbTRBhG3Qvi2Uuq1lJVC4V3pyqseRNYN0ZRi3HLDDvi2Ilt8Hk58VIoNBR3GdJ9HKY7Wgj2ZU/'
    b'1di9Z5qW8GYR28E6TVAaoANEj81RCyv6caiOFg7lm/7K2JkM1YE24q2CmKtOuiv/j9Cvynw5dyMRKSqvLhS3k+HMELUK6eixByA'
    b'/jvtJpy7ZamKK9q5WZKJaI/qIbAEM9WLyYUEIsN4j3WJk5hiutWjLkWCbA2yc8YfcLaGuNefB2Kr3KtyUiBthbpiHcAV3b1Iex+'
    b'oEDnbHsrktfYJ/ARJO9TBGvsAIZj6YOQ+zhBSUJJzEsPsgDv/TB2ICiaolzC/dtNyH0rPCcrWzO/h2SFnRVXYDtI+54qoORzREg'
    b'frknwDEr4X9Xok8yIGL+V9Y9iHRyf2EMCxuWpJi14chDuuaLNVrUahOhgrtTvSUzs5sJlFpyKEVbeh5MqIIeaFEKU8YiInsr6Z7'
    b'Hcfzigr2A4zHwtZUMY1dJZMJK8iLsVDglFp1G3aaRtXYJkH5gc1FWx3YBqpQi+BbY1CX5yw7iLgl1JhKjge5p+fU5YiXvxNPTKq'
    b'7wnE2hZxbOhoDVWt3Ff6ar4LaCQS8ICE+TuMKlLS87fR1TK1DAwNIkLimgJG7ZfWVsK77bjYujY0iThZIkp1HsCx1Mao9ZSKR+2'
    b'GFuUVzHesBpjNfvM1i2GJpSOD/BBFhB7LVIApU5TXEhRWmFN18PZBl8TJzYqyhI/My+pXVxzLWxID9D3ajJHJ9Totn20XRKGM0F'
    b'lo/5loLoE09+/MxNHUutXbcYZefWtFn3Z0kLQY1gJL7VoKrGLRp+q+jlZOWuraXds0V5xOpjgmfqogZVtQIxlZWTfqJBI2P5x9T'
    b'Hs82r8fZ5SZplZiT3fbnZA21YQLuPWOSgdbovp0lN3qX/cT6Om/kWE4cRjRjR7F6H0dFpoMKOqTU1YRhWKFRR9eDvu9kNL7CZUL'
    b'snxZF4ECCuvxCTduKvNCaR1qjuzIPjheP2rU6TNb67vqa/stDapPzUDl3PjEW8Ndpid6if7ceEHRsI4xt1oFFxuQ491uXID2TZv'
    b'a9vyIDYkZefUi9DtTUW8aykABp2qUk6MTdiPMy24ZTgfgELGblwTpU2EI6tzsuGD+/cNzgA+ybhpUH4uPvCkMMJdYj8p2RT7yWy'
    b'jwiO34SoM8Kkct8mqu4AT0Du7pRC+EhkJUTEV7pOVBjACCducJ4mSdvX2L3rsc2AwN8XU8gj4Hwb/o+D/KPg/JqbW8N+///799+'
    b'+/f//9++/ff//++/ffv//+/f/wp09283xzurrg3z5fYe0yeKrf1IOxv3oOzt7UunaLk7nRR+MOBmMSMZUblHLaqOmRxvjSTHhCo'
    b'LTgAASPGZ5325iIvNAxAXlXFbmlq7xDZfWqnXZDtEF4vSZngHfwGLMUqsgVC48Y2XEYInXBiD88AtDmmxW5rG4NQPusq7B/pafz'
    b'B82stt5+0sfHxoHFHWx1d3xAK0Bsv1KedvRVpMGrlFesLwiwpSVIbYrzpFz9rCIbWgsCJmYbs2/weQryTwLd0kdAZjVSXjnyNUy'
    b'1tbA27dsVAbZMk/TP7P/x7aOibWgwTEpOv70hwTR+7Ljb6xPM6YUXcQUCxpYrcfLbe+WZesMs2tK8Ejc5egN5ioWNDeEpEdwZls'
    b'BSItjYQbjo9YdwNvYqGD2yCUPZ2CHcbqkfe4uRjb2RVsp7l9GqlRU4kNZWjVu1TfMZMKzO7xJYd24g7R/ptJ5WHvTJZ0150UqYh'
    b'Tla8DjCg56CsyF5wvzToQmKeLWHO1ugSN9qB7HYWVps0NbtaNESSjaI1U5UCnElAqeMek+YwiA23tUkPspq2ReKs26CUkCzTnuZ'
    b'c5dSpc1vcL7hhz+YgKcdlQbcFmh3g0jceNpuNorXKXLc3pcNyozWiek4I8Htbvw94NvvNU/E3RdQy4qjzrffX+SCew1iCE+1yGc'
    b'H5wbUEnHjlClGlmkpneoriTJjuFkP/3aaPqd46AQIZsMReGob2fkKXNcEcRjCi+twotstRrMDyvqn/gGjs/G7fT5vOH6uws/7dt'
    b'MExxcwjnu+4h8428Ba1AAYdWb2O4K5jLJ4lrKoB6mbzva5dks3Zpu0E5dhhrDeE5eJ01FW6KhiSqEtfdyku8TrKYayvv4fNK5Oq'
    b'KPdi1IwT5yOG0PhpzAeI0qfFC4z4dJ8Xk3hMjO0C4Ow7tKjuZPV744DMfU/whNqZxRtkBhn1qW/BQfc42PMbJ+yzvJPPKzUiOuY'
    b'uG/iKMJ5ollZFwcBVp86FoIQpqyb+E/c9jQKAtURPcAcAsYj8JoeYDkBxyAwoAe4mYAJCPy+wQ/cS8AkBLb0ALsImIrA2h5g6Js'
    b'IHI/At3uAwwiYicCXeoBjCZiGwKIG3OJS3A0j7oakmBGLl42cyBInwWvc4rw4gxCeFBOlpMRRskkxUSVJMXdiqocb8ChuVUSK7D'
    b'NLR7i8y0yCop8WxI2jWkZTIKMP43C2Jaon8wWYeVKMSQ0BEGQUMS5n9iImu81EQeTjc+Pwd3Di7Jw5T8DLFXEG1q3nH2E9DRRcy'
    b'zH1J6A7mSlGSfYTNxiCroCBv/ouhhRtHhFiMCTLF4Ok1hS5NoJ1jxklbevApTK5blQfKTj6I0pBBzxJL9BUUzWzd+FExDoRaFVn'
    b'o5Z2dCnrXnhTnwzqVB0aDA8VTA+AOD/RsSst0f9iohG9ESwD4bu1T4TNGGGgH2v1m3SMYCBN1qinPtLBnxI4Sgcf/qgHXQyiUxA'
    b'dvYJE3lya/hwEuo8FgrpedwixvwXx5e+MuKB9Tp1FeePJQ3YQ5PXlB3D9jjJEjOpYwhXV823Fk2duIuLfRIRHJyJTI0LbvCFnYr'
    b'mD6JSaXIXYDPVy2EA6wYDrluIgq/uJM4nPpT4mrHWzBiq7CsTsw+NfPqHoM9oohjHMCZSXYRMeJMaoRJt6rI5ygyQbIElp4nMU6'
    b'zqI5VYH+GNBGdXqnoh5FHE5RbRCRI/aN95LPfEeOddbGeMhnvocBDF5VgCxM16uyqSF15HAMYUKo36sHdEbyikSd3apf8PTnbI7'
    b'lFijHQ+R68L6bk96BdTKHGYv4/Yy5lzDH7TQbC71OxUC9Dr5r3DHpsr7ccqtWkhptLptjUuzSyOCC855pIeVJUbbv5ZOKp0ebCy'
    b'Z8bJcu6TgvJA3qNT5cn1S0BaPXBPtvboU4bMQLujwvfKxaNblvb4g/+VCKZIg7/0RAIOUnA/ZyYLzQ/ICIWXJpKAtCd4X6pMGbc'
    b'FzMad5/ppSAFkPxa8JBm0JlVDLjoRcBHCJBkiwVS89CKVQHK/0zsXr/R70JNIAava1BfEGKVA7E5tu3a2duw7Xz10nYOAxUOVBF'
    b'Be7HDydDR3jRJ45nZUsgWxYiWjWZsLfwr1Vo1GTC66/oDJ5yFR4lnao08lAVi/XTrb6bGeFIhk+n5Cf2WYQlxQ84zNI2QVVW2kZ'
    b'fTYvnkVKSTQL29J3QLf9CC+e0wupBMh9vHhuL2QnQG5T1mGBWQsefbmRVvW6IDiCFyNpSpqRrcOXJ9izybNSCmtx00SHhL1c7xn'
    b'u/WhQ0ZlcuTOC2dsb7GrygtlPPtFg7wTFZv9h0lNLsuDjRJxBSYzjjnbFqZbYO4VtyYG2FmGNOxG6KVxQ71aPVdNJTu5sU/98Bl'
    b'rz+VDpU8LrT/dDif0EpDNdku693nRPUrog6VO5LqKPZDraVO8x1Honj+laL43ZG0tXIMMa7F2LF8UZZHcc9Arm7TjteqJ0BbKJT'
    b'xwlhNvbAByJE7gQIdz+aYO9denSOIj0Jbc3ZhtVAXLk5chnq3uKsnrGJlofX+MWQ5WIF5RVVy+7C/c1xqdZ8QiIevQ0xE4fA0aD'
    b'41P83gvfmVN5UlWCtYk7GuVdVUgSuhdIUV+GMNkXKB3liZkUWlC1jALX1KjLEY+MMlTdFsjslZrPDrdS7H2X9hcrxRs34csbYCv'
    b'xJBmqpQ4XDbbTCVRANboKa1V4oUa9GzDpX3Q6S9ie9Mwsnj69us2sjA+AzmGLEhagJAVczZ0bC566+mbmqBDWQHexi9vrhG27mW'
    b'MToFNHunETC7zuYjVYrrP/xgWACmDIE3i+1LFL2JYweExo3iDFVKAUDUCmIApHI3cCiXXqjx/6fNmGnuQ7Mbmzjju24Ne6n3y+q'
    b'T67O0XOd5sF1zCUUujLHY2oh5fo/KJRBh2LQbDbPFrGMvHESVjINAxLnK6sLthE0h+hWU3K6kXwLQ7Q4DJxgT5f3ISVNl6r4dv/'
    b'fYlRpzk2CeMFz0KHiyd5HaqwPc0sbE8YoIwJwG3D+V22p805aYU+tMSWp7Lq6qMDlFWhYdCigf1Sl61r6d3yuSAxTthm41Kn7Yx'
    b'0vXwxQAoTtj1lHF1VBGilQXK+CrRwSWVh68YlyNUJ3nooWF2Y30EJWpfXqmhdXg/PydbTaHEzeytz7lFWamLgVlauflfjtH0PNA'
    b'J2Qh2DzJuxB6R/fn2EscV6CE9kwb+iF9F6YPYWFBMPraM0ckerrRbYBwpqjTsEKqalxNksbGtSjad8voL8ZoNQ9Dctpq126c086'
    b'dU2YO11BcvuN0hXFSwLuFlJDcADJA4PtdRmr0VZ+dYmbHDN+kF9yIA73bj588f3UX6a8eA05NOq7jgJPAeiKcYu2ysVBSEo+G4N'
    b'E6Z4/31s9BDarOZAZPmiUYrCb3uLsv5D7OFe6Y0wASIkgloQXOGQDZhIJsF17OKl2w5RLUTQVtp29Z0qTNzG6v1nAU4Mq5HP/S4'
    b'v2OrraKY9+eTLATp4vzsHZ6fuy8EnmfvvRO7SdiK3q8uPoylmIV83212nqV8AvSUkdXGyqXBjcjTfTN3vayewgVvIRGkHE2X1iV'
    b'6TBb+fO+E3h7TvRfSNvTh8a8t9007QMZLj/pOcaNT4T2/2nucEwoLcD6wxal2cdtgbxm0xPHRYdeHZLauLAmG0sQL3mNRa3YVn2'
    b'z4CQAhfkaoBamkEWM0TcLBusjX2dIc802LbJwXxhAjvVbaDQnmtsO0QN7XosY5qro3wiOQn6mpcfz84bYZ3s2afjv0GNfUD8Eyf'
    b'gGbpCm0oJhQVaEueOEJpwBreCZVEzMwm++cgwv5WpVuTPtR/cjPt+VfL/ND/eQuhrRr0aX/64RSWD2HqE/6YqyhmuxYzDWPK6Ba'
    b'lp99DJcATItXz2rbXW3l6NH8oxvbx0qH8TrnGZKuXTsJHKA+ADzau23tC7jCxh2J6D6iiayQo3TgT2N9Yuo+wdCXdtKdN09TcyP'
    b'b50mJxN6Xe0gqoxpydquuivgApFCm0cYyalHidXEVOMMQr5Kp2egmRq8ibixRKxrD6Em1zsPqYU+VrzmMqzU5WF2vliNC27w7i4'
    b'Wm+iXEg5pgYBj0myUMK6Sa0/UCkwkh0urINQWkLPzf6pHafB8+aIPiSVvUJbl3ND+MSFpehI4JOUii2T6AjM4OV4jotPsSdZts5'
    b'aRBPjICfm2BgNdgbxRMttgCxE/jn/fp0wvgAMVSz1mUYuTyMHg3sXZP5wAz0rPVH1GrTzKAdvRv6+Zf5bHJ6urxTcwyyD/IHfuz'
    b'sxw8GfcsH1BDXnGzWyqT+hMemajRmoBeW7GjII0MdQSOpsIel4A/Q24f30345kRWEDR8lFncmslJ62juBnXfIO/0VtNNfQTv9Fd'
    b'SXoHNqN55AW4lioPy5hRCoNqlTvI2PdvnEW3j6Bb2+PsRTWw2S0DM86VazteOzV1p9wFIBowLG4+paLE6DbbRoghoKBCwRp1OAm'
    b'4O10VW3ehckY6NBlcm1Zlut9Me+Rj3TTkaTu5d/bNXO5G6mTaAc+1Gh50S04MINbPLysADNYu17bJpnhFndoFMCeYrZJnfT/vXR'
    b'5bj5UxzF6JtzVJ08JaxBNkN+v6fh1gUaLwH3QtgJ1qjeijs76MA5lzvJjtE2kAaw42gRLfweC8/lU5j2uB40DQwD3GOO2zd6e83'
    b'2Nuw1VXhqWy2cyAfyU6N+tEUrY4euampxxLR+1T04/7Mdm5yKoZ9o+wxoo8Wz9/g1qTp8O/GflCswJxQHTX/oRFnShl6sHA/NK+'
    b'szEd1P2/R90iH+7a+h2IBQPXuv04dq62Mx5j6MSQH65JAZEePxGiZHG/UxLOuCIalRN4Vmd+qjPdXPJCOy6MFO/6gYzYiDtPsep'
    b'wH6VjjtAS5s+OSIxpw4NCgczSy/xVaKalgoKgtC0a6jptIKqviF7qFA47Uf4XcL9LdK2eG38b1ZvY7onjWUmBHO8yl0/TEIVQ0U'
    b'NGcoVjBAkWniUKxYjE3TJ8rmNUPxzNsCeKLXnga5RH9TZS8aei1KQf3bmruf7gZ7R9rsOXEwqtAw1Nu/R14NAIYO8IZjts4OdRW'
    b'ILxugs3AgWQYeNQ+BySY+gEh0EokvoPGkzqCQsP4hF5D4RAqx+ClPNlvBMq2PZskXeHJbQ3I3EfnlMdyWNwaGczNo33KLFY0RVr'
    b'UHJaAs8B2NRd1bkA+WIf1ZFIFOgQ5TUMQQPF+IyU8zbh6Cld1q9Sll1+oItm8hI4eBpQQcKRuugzdg4s1z8ASHHczhHeSeC9j0/'
    b'YJ5WTlnjoOlkhOHY7OOdGnJEhjYKDnAPE+J/TjrgtGP1S3nNxpQQYA51Yi8S0N8RVUqICy1e6xNDfZvsgCBnL8HBkLfsq4G+9E0'
    b'acHSEvt3uP2oFa1N51H1WkxVM/9MFEhKCltz14ghOG96K5BSdFccuq3wXS+4ZmrswYJv3nQNTi8qZffqxTiwWS+dh0o3XgfXbMa'
    b'WSCUuKCCfTY30PoPe67BYCxaLrBsGnd8Dkb7A3EAl5QIUE15L7N9zu0dIse8Bjg/UReMPm6nhDmCTI3Qodzaq0zb3yoYGq1NTCG'
    b'buLxWzsb5up5DI/iELMORKConqH5KLIWffu4yMLcbZ5SMQkgJCJtfH6RIl+4IF1409zLKeVsqe1vnxHqLZnES2XyuTE2jzOPDLp'
    b'Ye/gOFyqrG/lJUhBXkQZN3N5PGkVjEK8IGPIq3Sqg5Re+qm7FUdmZ2QpV2CDKtBHU5B6LEFqEu2IvutBmQ4RYdqmThv0ZN92H7u'
    b'XZq2RN8uYJMHSp+gRjmonruDcqKyFBj1srylZ1//rqZji+iMUhk9V9GzRCMp00/STiRpPUTXAEwuoTIWkQr+EAOfxsBywiSv0hS'
    b'a+lqM1sYgi7Ke+KrlOzz3j134DjP1Smz/yTf7HkBAuv99ppdbrfdo5F7zLhmOWodICh47OlDwOpF7UMGfqMBIXYa+Cr5Vvedbf3'
    b'+HI/ZWvUfT+j7Q5nJdHClw6Vs6atKrwAccRAUeelBT4BG6Mzy0vfLbhaIVJrSE1Gvf0U3fQWAK0qmLjrkmUsDaZJ/1tLr9G+rvb'
    b'DTjJwaxevnb+xVtKIF61qM7nDuE3f5FixRnPe0fr2B3tBnD1ZZvcFQynSRT34T4EYA6jgZionBplLDdwnkLppKb4Vl9NKK6zRLS'
    b'yHkrfUXiaxu9RoU0hng6yjHhD1fIF68UVqILiA+DaMMheiNk9UoBUs/2g2FsW7MZ8QlFeYHalsDdMPZN6EKTSZAfD8RN0Bj3Yba'
    b'LSiShAy/KU7Mr1dcgasdoonKUdNXpxOUJgisA6C+ooglfaZo3CEecj/iHYEABWZHahLBRPYKH9vrMOH/W/jNG7EKQllsT8sSJWx'
    b'wvBkhzeuIBzoDeSWaVt/eftX6GvqN7vue39w4J8XtaXxq0PFMB1NFJNXarFNmXwDva/eNHb4p8MRYDM/1UqOE9mLzD5YvDRCj7X'
    b'dLIvsnxhKtGC4QLSX4qtVybIND7lJL8hdwdnGdO24HOAb2T5Yt3SiHZeNLdEOBNRT6P1EvqHw0DAnXd1/0ZWfy1v5DePyvJn8jd'
    b'QXk3YPWIQ9LIcaxm1d/WRc4shKLy3jrTjoLrHH+oA/fZK8nnWY3cHZAXpxRfiaXNb2d70RZs40UkFwlntjw/9y7ysUjO1NgaAnt'
    b'DofLFoNPVRugkwa5ztKs3oL+I/HZUY+FcrgvVGgfae6neG+SLJukWDZqgROBAzzC6vDEUp9y+IlMXQ8jlpMsnuHCdQEn2yd0DhO'
    b'Jaeu8GxgkrNxFrMKqSVN89WtYQrKM5uy2JW5D+qgp4Vn9rlquwJRrEx5Ske8KEDLe+kELLGsRcIZzam3rPV73TDHptxXyF0wYFz'
    b'95z9c28PGIgTbso4++5Og35duNXPUL7DNjUU7zXCtshizRiO1SA2aC+84PmSOQ6XP0g5eG16EkWA5M6bvdd4qXW+TkqrCmfo8LC'
    b'OZhoaL9gcKp30CqNZveKedzZrsYc9flGk80rPtk7A7MDF9J/Ng2TbfiFWZizR2gWBleR4BPMMo7Guz4HwqrIx1UVmvAdJ7FFamp'
    b'XcE3Q5kpwCP0PbYxwP/UPmBkYZ1IbdWxA5HI8BEcuR62nbaS/xYEfaL5Tz5xmX/D0eNA1jlYYD939oeZBJS6NOZt9TdzZjL4Lht'
    b'C8EDu7ry3E3uo6LYXcTGMiIekMDMODYRh+cQCMiM6ABOYFex/68AaDf0AEBGSQEdGuvLAL+5U//ZOG9FcgVR1QatpMbcq7U1+SA'
    b'ESSydjgvVMxFcDPdZDXTdiTUXZAvtb5dPxbiyqs7KSD+h8a+01/7cAZzp8xP+MXeJ//pc57aV3HqwY/d42Cq4xKEaFP9KzQ3E6q'
    b'o/BcXb2NfI2JS/pmmmD4P9R4sD9XcQR8avXNNpt6ax3aRjnNiJVbNI+xJHX9hLSiCYV0SxMKaTr7hDvMhec0D0KFRm0J5ylEUH+'
    b'6OkgMV9a/TrPeXWrWERqJFRwNFQcp6zdW0Cp+Gkrg+SF5Q7VNG+vjt8AIukWQT8LXuIKnfQbpbIL3B/l8at4VPNmCazCTLaVrbv'
    b'gSonlvks9n5N2irH9bQxWE+PvEWQjgkogBpOOVxI1y98C865X171Fk2Zuhfo6sOB8iFL+Ly9arKdYa0DR5V/TGelR9B2J5Rfn8k'
    b'+J98vm5YoJ8fp6YKJ/PFpPl8/PFB5T1Wyjqh+gYT13xJR2KsDYpY41gsaJzYDC1S0yDQbDWuyCiFyhYjb9XK+vX4O9gZf2f8HeA'
    b'sv7P8DtFPwhuQ0TPWXbofoZTdGzHod0cRyfCEb+HbPxeiHvzwpDBmX3sn71k/+zV7J8o5mjhJbjPBBrcLDDWprMvWK1SZr7eFWi'
    b'7WnpYfi7GIKbOd7ZEKgW042TNNd3QdpT81om0btlpEG/A4dduOb8lQimvGPKlUVhfrRSZyfPd8TR0Weho1fbH9BzF1ae+0rlkVh'
    b'd7cPPTM/Ckk9th6ld/0Y9tT3mDmuc1vCyMDlWKg0ZPjpTMqChfQZdMeC68S5G71BY8qT2138HwIYT1Fg/65qEz4Sr/C0kaniSun'
    b'RxUcARP8mgTQw2sRf3+dXTfhfYezafgXpXBXaSHdRcKZu0Uyu7PkHmffqZPjXBJP4hy+196DqIYrqw3TqaTKBp6beJk1evYoeJp'
    b'oEjI4feuQ+K9eCqLdeUGcKjnTThL4lDVqX+lMl/PHaq8Q5u9eQlnbKQwrYtqUf96qN/REfMv7C9LXzg7R5y6ePHCy4Y+sCg3K0f'
    b'MmnP5CP5Qx2JpadbPQsfNfnx+3uycX0hLadKzFi2dJ87LnSc+9euhDyxKXzRvyZKsHMfiOf1zuuOO6XMWPy4tzFokLp2+dPGCx3'
    b'KyZs/Pyrl9KcSHn6ch8zsem7foF/fX/VL6xxcvEnMWL1h6h7hwya/tz/uP6fXMjdojwGg09ufS4sVLRXqbmLVg8WzUBIax8/wMG'
    b'/v441LO7MeBO5OknJwsipgqLVighSbNXjj7SWJHatbsBeJcwpcD2ev4oHaoXlJy5v1iGdIXL0jPEqUlE4GMrJz+MBz9XxovLSdr'
    b'aZa41A+bNDvnySwxbd7j8/XEPTCoKWlBFkWctmDeoixpSTS+x1nvvGvU3b+7J942+7HH52Q9gbCRj0tLxcULrSPhHdUSmlxB/QS'
    b'NHg/QA54PTMapVIRNfoAeD9DjAcMDmXhZRH9JmjdnzoKskZNBUOc9PnvBuMXLRvay/DfEG7twsbRI/NV4vRVn+A3xLkF4mXi91f'
    b'/r+CDepdRdPl6PEP22eP2QXiZeryj+Oj4t3n8ub69A/zo+jPezAl8mXm+z+C3xfgN9PY3rP9BH8f4zvt4m+h/kD+P9JvnzN3TDb'
    b'4nXH+Nl4l1WXfxCvJ/VB7T/xLmzFz2ZNWn2ovmTZy+Qsn59fzMoTilp3uwFi58cOXz4yH6px0miuHiRhnNi1tIls/MWaQh/lkYP'
    b'9ScY+9i8BdBppM1elLVAp2ni4gVZ46H8fb97qIPvcYuXLu2jxXr/xi+G0o5Mf4yUQZzBMBiHiZfCrT+HJy94CqffDWE/h1svB0+'
    b'cvTDuF+CXjT8eVAkmGHQZuPUy8HRk0GXgjsW5WXMuA38kT+szB14Cn3S37bLwhyZbLwtPe5q09c/5MC8n63L0I/xy9CcuyJp9Of'
    b'qTdeVxKX5sjFiwS+slZfGcy/IZ4Jfl86SlKVmzc36Oh4TlMvgfXoyi+3P42HnppDMH/QzumLd06eXkKmdOVk4cwX4Ot/4C/M6fw'
    b'SctvDz+SQuRQ5eDPzRvwWXhKYsXZV0OrtXAJfB5GbPniZfh57xx0tKnLgcfr3ehl8I16nvhhl9rn334e7m//u1w3pNzxV66/1N8'
    b'pGPegqwe/v6n+JoR9NvxPyhpdmbYb4zvNzp+K/5JaRos9DfGfzhrmfh/oQfb7f8lPrbnnP9DfWnS+tvxQ3vup4/+Mz8Xgib87fw'
    b'c+9iCO/8v9ED8u35L/MvY5/3sVbMeD+B+Eaa/kF64X1T71XePXf7z+H7Ro7/gXng/u7ZP/ElZC7KWLM4R+/EX4CgymvLrD9fy1Q'
    b'VkUC/cLwKXlstf1ZfS469S+hvQl06t6i6lUzcD7ryUHh1+13+Uj18b383PeuqxxTC6/f86PuxJ/2uD019J/8TiXMr618IRNb8rb'
    b'cJEudNEPtgnZ6gtybjb3OzC2ztMMcqcGNPUKZmC65nzF87z1ehBqeOrcxfOy51mSBARA4/xMabJ6o6ZtEe9ozEl9KfC/DCcV8wZ'
    b'Di8N8JJ34yxuD7t9hbZlL823bRmu9JU+TilmdwQ3/e4nOT9suVC0ucjn61gHj1mqD6prdr39wh0dDYs+ujArQx2ShdFp81u9/XX'
    b'D7IL81/2Tox1hQ/5w4ZVZ6onnfT6lZOsx0WhzmKQHuNPAJ1a4msT7+QvR2rzP3UqJp3h5oC1Uuo1PRA9IMUqJ6cEiBFz7hLwT12'
    b'bnSxZCOrWw5ioD+aUbNfvVju/UW39ScuG7IAn//8wJ/5n3cSed731yFTOdPKajO2e2Fp08qwXPo99nfJWmWg+lc2UDOcJG59DsC'
    b'F+LMau/MyWqTz+PHs0ILoQX3Ye+zafI5++SPlXIzzm5RlfWoVP0NE74ldXd9wMrv38e9zZf4lY1Q30CiWrIfl+bYhrB7B70J4Y3'
    b'DTFPH1f/NTg3OcHHPik8d3E57oPHGUtOLjPRP8jrNBPsCaJ5vAGCqxxnk5+LMQhFDBPavxBiVzZuo93d2Eysu5m9EW84Yy36DCJ'
    b'z7Dlzhuc3jqUJRLzFoVY+F5J3RLG3WpsSXLvFgQ+UThq0v8TyntHbRRO1Rejs0r5HdgfUJwW1Ritpgew4vB1OhceXaejP39mpOF'
    b'vnXoUTyzhReMllZ+j/ZBdO2y2CJ96Y5eziZXSnXgXeqadUfbjRYMgAJLgU0OlySzcpsnZpIl5Cd79Svlu7MPEL+LJm0HWRw5XyL'
    b'3qBUXJ+V4BS/ipA8gYo5c/A79xAQ4Ah23AJJepXVVgH31b59w2b5bNzmKNTsB+3vYee/YA0cQ6rVQrShj8WgD77u7ijswhXsHez'
    b'UozgTRa2V1d3WCBiYa0n97GAk8Lw6j6u0RrTNP8wU1Zu0nwHm2Ky8aDbPkAFzStVGsAoo/6XydSzxnR5p+ZlcJ94620r8OqPHdj'
    b'13BcIb3kPzXdn7jDRiviZ43Qty7Bq7+/4TnRKd9sKcklX7fKJN9z3OsaOrJxDNT2sW3inescbADpzXAmL9wb5L3TRpp29mq/yDD'
    b'qfV4kb76yHbOeXjmbdw1r2qsaW+Y1hgatPAdgWLl3Hc8xWt+0PJul6PtZsW0EuWWhXsnfQ0iAl0+j9iDV4q63ufk572Rfp6tydW'
    b'PPiTqz5aHlnKm05vJ/Zm4UiOv/6MV89Xt/6iUgrH0fMsXILiHBVKK24dKLKt9X4b+tLrtn5XaB2a59tv5C8nybjmbMFWHMSt7qA'
    b'VKNr1JYS52FcHcc98QD5CiBnTrL9GEtJAUA7tzcH+a/pc34N8jsRvRM189VIYrYxiHxMei7dKc1fGKHprgex0jjtGIE2E8Yahn1'
    b'W6EP1mhs3rIbJtJOkKo5WVVxNzwnKCiR6hxqo1WEGqya3sE0XL91ir47egborcQee16iVOyNvK8UrfeSzN+TeKFhWxNAapoGvGI'
    b'XLni/E47p/ooWlR3TgfTV8Z2wAiWEHOaRrBTl8uwLkkL+H6dizMRYmxoTx0hH4hddXvBeGaHZaEGvsR2xUDMQx8dIILdysRqzGe'
    b'gNUeJ8Hfy+OYmPWiAfx8dL4HlyRFBqF3zqiF6IDSGeb1U8UnN0m5+11cSwQFxTTTdDa6SoQlaXj3UG4cpUY0XuxpTOo7e2/48nZ'
    b'b0CDRFeiHI2oRHr8N02G21UuReD9Vtp1XOgFEi8vWdiFfiBPQbPzYMxOjNGFV4BgtMwojHsKWHNYc4dIN1JmjoCPA9pHZsIYgLy'
    b'MzouEkbVCMcopuoxUhZFtQvEL2lc0/F9i0a/++jck+hYBAJ1yXPvInBV3UpjZJox8vRIQ5c6E4M27COWp3AkQDW/7mjIXqJ+SCt'
    b'125ufa3VOZqaPwijBhJHdjqlhIVV5HqfbmXgdxv9avy/xauxEr/H/g/0yTN1DI6LnD0+8xmxaUm3kwtA3saPCwFMTCPWzUkEDfY'
    b'hvCxdMPxuB3I63T1haezYBKy71aX7rVL8U8c5qaUe+Fl1zqPHOmPunuw/eyRuW5ALrs8u5WwkR49npDrKflsyG511h9rJGaspJn'
    b'1BtpSdJ9rUqy0d8j2TuhKTla8GLN3jYJ2LRG2b95RG3D5hGzjY7yRtJdR27v71kt2wuFA2KvwIyKj0IXAKmxgFDcK2i5plWR44L'
    b'+pXUKUOrGwtr265cF2iKlD/p1ER9uxS6idqvWTafKO8OGUPI9zFEpFB3FpfH8SgOnnaDsC6HoM117NZB6DrJ0f2pQXsPLqdg6TK'
    b'k427EMxbgnET127tGuKvqzZzsi3YIiW4HO6TfxhyyIJgcVB10XZDdzZ90wD/Tf9z2EB5xNUNgbcCfz6bHjA4SiB2ixek+2QddUH'
    b'fHkZnR4ViNeu1qhODwNxUgAKdxEE083M/RYP6WOoRf8zES82SzLjY2obULfCxXacPUYUWzizkrIQJUu0CoyxsSbhqRd6Nz+jq6n'
    b'BwhFr2ltwd5MvvEVJ94Eh+dp0ReqoxNKFLTh1GfYC2KMcIcHVexDEaAv5xbmN3K0RdFVqB2omLmyGRjiTQD431H8RnJ73W12c9B'
    b'40y/4IP3Y38+2YDokeCV664e8JwbFvRlgpK4XNTpeLJePNNNGFqUMuWWFAnQLf3IL9mogMg3duG2Ra6NstYJLuvR4jPrPzShx72'
    b'0miUtgjl163dsbsb6+xWrYSXeU7XPhRSI7sabBHPuUJGWXQRwiV+HpeoNogSq9ja4wuw93WOQG0NE4FBCSGiBW1qXkb63b0asl1'
    b'lClkNgAcoKn3PZwxxabY49QtECrel4kq7TT1Y17Bx7Bnjp/jyAX64eYnHs4x4yD0op2Gn1byhfAO0n+XF5Qpm2bmMkTxqACUFLj'
    b'eVo8qslK5qjjqWNAZ4DwMUcrh8+JyN2xJuGOYiTrXSNztgl/qhHuUAX73qIm6UbUrPF6aN8AMzC9Yz1ZpR66esFS3LadHL+1/Ez'
    b'guHMXnngLOYd3J+wGcRPuqH46QHxfiG1B2WomRoF4Zb7Wrt1JiFcQhtMlTutUrHeHW5e1meg4d10nxcK7HiwkldQvOJrJT/BE6h'
    b'awhTVCXtYmEgxqRZApFsC+F9BBLJ99T0cJHjipwnq5xKR9/l3skF5+FzukEczRyEtpQyVY9SAVF7DL3kkOalFHfB+gZ4CVuGKJt'
    b'rPnRp5vHtZQ6EObLTcC7zbZ4/OAnbkak3XsDEC+NfN1yzTvwfIpYl2xSD4Ee7hX/KyRztgDAxvBElcbu6mx4uUT2ErVpwVpEF+N'
    b'lGUbOmbTBllop+3YSTby1bjL1C98/nY8oxOYAqTd9sFco+ZcuNB3jUbDwka9KVtIk9ipCrB+ZGx6eVcKsXib436og/Junf87YkN'
    b'xB7YQuxfNHv0uyY+FWI9+uQc30LWTw6EXnfn6BS1RG1+3RMt6j+5PmZso1pSPwfBKhlbU5/7INgC/ruuEE1rPO/N1M0WfXifEYj'
    b'D+l8MIlClbKnswvxyhXXn5ehcln3lYGPl1HpoIr0dSwAzsbOuIYc0aD9EsiKrUbuZo1OVtCt4vUh6joX85Wvstj9Wyae25ewQlr'
    b'41MTA/eCE3oJgbNOvMZtvvVZZoZeRW5sLY4Gnt0WBjqsGJs8LaGpfcK2/dX/4jWT7le4gbUhD28OKgbNNX69SuoIz9B18+kH6mS'
    b'eD7khhuCCxuWNH+Ged5CtRaOGU/hI4DsicjwOK2UkD36lIb2u3qVRmIkMnMUhOI1n3J8pT7I8e3XpcxIYtyvrYAxoma9jUp04dv'
    b'6KeQIeecmbRNFO15wsIIuM1zhv8yQCx9+i3sjgj7cYtA2RtXRkAcPYglF6EXadpY52gT5LVIunbx8g1Y5xVojkV/p30jkN3oaiY'
    b'r7ol7/t1/L4EUxpGiewItlxlTizqxN2t0rM6kfRbUhb9Gwk7zLlXpWCZX+e1KHf4bwXVr3W438xguz8T5VMVjIKFa3EY9k96Vbq'
    b'5xv0f6/t8gLi7WJToxF4cnuRvV3hXSJL5T2sM6Bzw39LgSs13resl10gTe0dA/2xzg5IFdW0PkqCf2nm6GtQxkLa+Pu+BjjF2hF'
    b'oYvYB2gSEm5vR4fqeOdNgVa2TLwINdzRSQY2JnITOBxPvWUbswMnKmUVpOrAOtsHRn1Dgb/ivHcqH57aqBlbJRVaKmeLUh4XWY5'
    b'3nKIybsH7WTQSBdeUPlsi5Z10F4lQ9Ee/FyWSlEheOkmTPJHV8xVzNN15Kx5KB5PX2arbp7qlh4YtWKnaBezQ2qy+FGuTrYr8Lh'
    b'3nRVWICk8ExVfqR8zxnNAcMpForz47Lqyt0SnquLKylzrdFnjtTRTjv73Ze5i+DlQlc1Qwyc3fQ7PA9h7eaSrGQIdNb2zFs/Qso'
    b'+cqPNuzomAo3nKlzeecpt2AeBuqQcyVq1YN1Q8vYnyDNGd0FSZfNl1ZeY5OZtUxGQHc7lbKBmm+cTYV0kkre5168BRuVoIoq/xR'
    b'rtKisJ4o20/hkSI/AUzGbHg5Zm8rR6g4j3NMDfy+CQ+6Z7hJE4HpOZBLbv+dSJP91hUv0+Le2ieuXpp+CSb6E+j3vhb0HHpC2T4'
    b'X4CeCczwOBbmFuHZLIR1H8RL5j8UoKJTq2kYn/ym5qCesxoTyXDxOdXpYt8v9nCWo3zCb1ds240EqcQgvn0M8qcs2suNqC151Si'
    b'EzAYRthCMtShWeveqxxux40ayjEsrw4nitp9iQpum7GRvRNHsD73W0V8r3g7xvkq6VG6JhZBAodXC5iKjEg1sd1xOJCLARQLyDS'
    b'5VQHhDLLp5iQWF8cysd4Md933U2ispTwvA42wtb8aa+lAhm3wU/kVzaZevSb7RJMRMOdfFW8sqSv+vxBnuLY/YSGNYdyh3C7bt2'
    b'aHNAH+CFh2eO0+DtkPcKiBjSYN+Cxzhzb6LTnDAM2+Efhm2BdL3bDifd3YJ49B28x8FEhiwpIKiFByvOFvXO5SRv2na4FLP6FR7'
    b'KeiTC9kikGI4XxwC3DdUdFnXecTzUnoIjdekNuqJrQwKD8uAVDuFSa6qcX2HQzXv7RrIppGDr6Y560u5gyLZe3mS0uzmOnSwFp8'
    b'jwr1M/+bG/9VglLzeT4tolYjwHDgWcYEc2kv1IV4CCYegfo2BwuLNxIheo7lHh43inZFJlT3dQkKp5N6ZhS1kmBTy6V4itISnyU'
    b'Df6gX51FwxlsXcndKPzooSi1p+IWzAgP6FW4tGovKiOxp8u2RM+9u/YJ9j/rnvmgh4hRt5p0UagLeIkWymehRPHo+4bG3dZ3Yd9'
    b'NC/F83PwNhjPEMEomkbVuN+XF9Ohu0Mw3EYJiwM6XIfQ68kpg3520wGDezUSD6D5XYHNcx2SQuQPMGeDOB1vgV8/DM9q3ZWPG76'
    b'bIUYKAZ9A4PUExGHGnQCEAb2yXkT4gHwsPeDGM9A16vb36NSqowVIsXuQlL/iIarXzEP6dJLVHdfKR4P9h8ZDSun+aHu7UFSFTW'
    b'BcNIy43Oj+Dq95tu723sWdZvRWcFNeZ8dLqFbjjeI9vArvrYaRWeyZL9iZG/ezKsQyFmcKzwaKknYEuhxh+751nZA+8baPXhYm7'
    b'fsVPwcTdhgM0b+05XpNhX/L9bWs64znRrrzWs43a9ccCna7mSVG9x9fPvhX7FMm/lXvU8x4YqmRjuIfQ8Z9+kyPPyg8ZqLm44ij'
    b'Klo72UFn5+mUSI+XE9/pxOXR4mDrbv1uJ3Ra8hmhO4PonnvG7xpp1Lt4+UHlXbSNnw714mkFLZNMPVbR5lh0noCOxJW0WD1w9DN'
    b'0fG0S5uoTRwvbiu6i67PPYhsGXgRpztLDV5KLdA/Xo7pFi7BtDUXFAy5PPI0eKeydafLFgdKKzKkaR0Cw9RlxD25i7iPaurDX21'
    b'ujC87NkQbCNx0Ssh+2vhcqbHPzGZ2nT9QnDf2yBh5HKp5g9oPCNvvB0yeEbXU05TS09QmOsGYl0QRqDIqsFGKzYMdLJg09/PO5J'
    b'vYZq8ZGqP71dRzpvfs6jvTwDi7WrZS/ij4T7nxaOxDxBmnkeHx9gXrpTqW8AiOEP60fnRbzcYJCc5Qu0w3EC/o6S3+0x1l6vtnv'
    b'LF3Y5pF+p/tLX5bg95f+IrypqyTNX7oYhm7RS9b9FU0v4AG9lOiO0tWSdUiX+g8YwJLweQOs7v4n961NMI5t+F8s3T58do6hpbJ'
    b'KulEYL/BV387VSngrGtSV7eTzq14owlMC3IUxCpdZ0DARVgYhKMXElUq6Krgei3/FUz6frRhTCa5vDP4kdI9HTa5Z++IW7Re6Wg'
    b'VvC+YJFv4+vti6QY/Rm4+uES4Nu7dk1X14Qa/3S2uTor2WFl07HQS4xBQ+Tj4XIkEr+RB3qMq71k3E1RMx6MOrgS4IGyF5OaFhJ'
    b'5SXUyGJsiVIuxL43tJSXGEYJ9cHuDtMwrbdpWEDSx4OLi314qGuowJ9mm010n4NAV9bSTfmItFK0rIQ7Z6DNMWF6NJ8Tf3Uec5f'
    b'UJ3n/gXVOXpJMDNnp3ZL2ySJrpwKtjZ1/FnzK4C3sal0DCzBJKLMtNM5e+JkYx4wRMZQ6V9Wd+ma+DF30XmHBLnbDKV277BRqeX'
    b'Rg6DFiUF0aQqEQamhzj/E8pauCQyAQPcxKGJTacQ1JZOSzTpM/krQACGsJsFWLTUr40xGd33SgIAZSpoJfgOjmWfqlB4HIOqLG1'
    b'BjbdhASxTMwz5mB9T/yaMN7hZ2QPMFiLcEXgGwaVb3zF6fFOoUTFqbtUFbCCS/GMrmljtx7Un3FXAiUT2Yq3UOXbbzeOCzPkIt2'
    b'aS5tzrk1xP+yyZDCN9VhA9vw1P4j8gvp0/vmoSiXXRuVf4A1zwM2E+VP72JFq9QqzWri3KpXwJ9GAN5lBZH0lKIHLudllDR4xWl'
    b'cf3T7wirrcR+AhPeDQnRnVUbGtYtqmET9pi4cPJEA6ikuHr7EcNUuTskb7CSBh9fQrs8jBeEWn2KdNg7UDsBtfngW0QTdpPlWeh'
    b'88giIRQY7ruHc9Gbf1aH5u0NRpG74M4rUzX8mx5pWN/UZFmWVkAlMLI0wFjWJwWChtSd4Tyj57dYmYzd3mEvDwkvCLOOKdksnAD'
    b'fetpknUT/Vd0Lrg9eQlR+/hqxMYI49wD+FF+DB/+CLep8uFCXTFNIeZfMV6OygkhaOtiWEMHsjnlux19nsjdIAZfMFKlczTnaUT'
    b'9+IKCTkFjuubB6LzgtqkIOf/tPnm4I2r4PSDHu7N00ZZrtP9KeZ35PmJUgzvyGMO/ZMLXjW+AA6rdqc0SfhXzDhn/SEWpIn/ol+'
    b'L+X47WQptc/EM9pxUEkH0Fw6piRbS+wt9fZDBtsZaWC9vWVaif1Avf3gDB2jsz1ZfRDxGRSQEkJ4FdKNRxu3g82dLs4WrafROVp'
    b'KzmKwbaUlcQb0VOloBguZ1h332Cpo1W6NO5m8ONE83ZmlKHbNeNx+0z/Qi1OgtBvLlb/HetrYDQa/ImOFMnulIrvfoqUCCIOu9v'
    b'qEO6m0o1fGUFXsEtbYG+d/EVqaFPf7EjtokUpjDWawTsuANUAn2AgVw2pYtzoWT/D5xJsK0M1BFITU+jvt5ks7bbxOrdknbYHR0'
    b'go0XJ14PU6DIr/9NnVFzeqCn/QS1KnHNupey5ohj8MbcfcDeluhXAZDF1WrhYg55INqoOCy9hn3q+NeAbmrnviKthptpWUXVA1K'
    b'YUscHbOR87sM4jjZFyTeB9YFz4wDi/VWq3t+1/Xoy3e38YvSiMEg9uZ7IwZKIWO9xwvGDDSIV4H6GyCBcdmVwhPiAZ23Um709Wi'
    b'xvWR6ffYyKrL9L/eaXp3ZEcq6yDvR7lro8z2KDgPRPWGiVRwNWhYPOSjrXrQCWUdOvtkQiAHYLTugl1ZfWaid/7wC7y0ZY8wLbU'
    b'g00cgo0dyvT5iJmTY89rJm4tOUTyvzqHg1lNwd+NxjOGbWLIWVc9BSmACA5+dqA097C5oL97NaBS/XbIWRhFW7Qc7ewg5QL4+nJ'
    b'9shSFmPpYAkSa+2Ks+3AMnZEZPViQv7bE3RtHID2TjVf8LG/yk8J9BMjzpqgX5a681FWgboHTFcvwpRNPNHYm2pYWJYmvEkihAO'
    b'7vddBm02oc39k6buHZ3q4fl4Ww9PEQHbclCwUeT8qVKb4VmkOLsUOe2jxTh1wy2uJhhtJJiUh41K2APDPNXdAbbGZx+cfzoMmoR'
    b'nkYGPujPbOFk7qzblUdGaDZacIldM/9zg27zghidNPg95oB6iyP+vs28BjKK6+p9NNrDAwmw0YrQIaU1rEASi9JOVV16bBElgIV'
    b'kSMKgBAoRHoMkODzWaZBJgGEepEbVqW7V+X6laRaEaHmpeTYJSGyGVILSNLdWJG214VMJD939+587mgbbf//+vZTNz7537vueee'
    b'+45v+Na+wlN6cpa//BVUnnDpD8WSQuCRwd2g9nyM4zK4Z/1F8ZFa54O8+W1ggVi53VeF65SIXacusAhV704UCjH7nLmOLXMU7gD'
    b'2CrgLPWrqd3GNr4h8pl6liP+hJZ5UqOW7ohmXJNTU4f6R9ERy6HeZ5eUMO0oQA/qR7nfU/5OEz0lQCHNZb03ealO3J53mIPEsGR'
    b'CQLf1cSF1pt0zGaK72RD38gVJMq7tZjvVxuh+B47jT2HWf/IUa0cxbNBOAMxoVfAxZjwB1sJ8qUi0+jVm2ziCPYsxZ6H9Nf6E4X'
    b'XsDp59afvQsguL/Z744B0P3w42w+9IU4Mu5XRg8/YkW/yhKZXxIjRRvYDQpVqPWh9W12G3tWyrvAEZJpdfQpbKm4EI9ZJbSRJ+y'
    b'mwb3WV3LFYmq29L7LXsap0fjN/11uHsi0ZSWNl9thhRbf8QI8kmHkV1yxvRsr7xNZ/E+HY9ycbWDXqSHa2rYjNUcFjaB8TDLCmy'
    b'wCHWa+3CJvzV1ZZzqbtxhtNqwIFt8hg7wodDykQpdgffgcajduzsS00qmClJvTCIjm+lDjmt1Imb8Pha90W5uvZ8u1ap4zPqiRH'
    b'Kx4HhRg2SW23pBRY3p6CeDSn0S9N/krovBkIa/02hY8NofdF4mivXym8+9qIUugjN0yaH8wSomx/heu3u3rtPC5M8i5bWSOMp9g'
    b'J6nYILjvLx4UBmDRh3hVgpEKIM2ptYUKB5dulJLqiK1Wi+vYC7cm+5HN2HQ7hX39IiRANT9dIaFrzdqr7TyJRhrL7lsIhzahfH1'
    b'pdfZJ2Yq2lf0s5oHIV7vg2/Asevlu4F0uMj9us4lKgZ/Eqr7wAOhw63SwGGQDMVr1rpwfggpw/XH4zRU2P1xTVj29WgTX7Ss4fK'
    b'v66sdA9NkyvEf57aQAQtt8W0wdXWdTiG9LhT4+TKSxD0psYxHmhVUB8E6cNNL0DgfjBcrvyS2cQWPTUq/ojpeoFPJnOigGP8C15'
    b'/4y1I0R2WekQHjCFp/4eWqub7u9qzdMNIS/h2wNEnfPs7hG+NQ5o9rwxm4duBwWyD3Cd8e0X3NPYTvt1wkt77Cd+ANiqEbyf1QX'
    b'RYNX+3GvtvixC+pUaZBc+zRbSAAX0wisXc8zgsWoQFGQtrxvOQKfr26KmjGL+UUzgECGswHClGcZCdm+lfGl/LehVCZQQmr7U4k'
    b'6erPUs2TlVLa4dA2Fh7YKCuyFmhK0In8pBNc7JNfNvbOMODq2ViJHbB669/tfqgU/IXYGr8rYBHQtrP66oOqocHDe9MiLXmE7tk'
    b'eA6bnxSA3zisZ4JHuSswKL42/lD8ESi3nAjVdHGXsZjVP7zE7N4GnNw5TiosK9h6T9BzUG2aREUMlqt2XSF/E2diRihkdItXVwg'
    b'yGMk27pbXtEFylY1Pu049x0EHIE+3+veZ6iW7vPVzSTiJBbhFDRYuhSoRNRECVE1+82t3j1zxe1a2+SFAHdVPiNE2/SP3hQvpW8'
    b'Q+HFLc78vqc7yVuNzv+R20l1ThTkR7AmsQOTq0d7BkAg+ql8L9N+JWTBmp1ccfKjtTVvd5hO3j1UcmaQ+PhFSM8gxXG+zEo6w+M'
    b'ck8skLYKp+iTfsAojW1/VqG/mtW264VKGN1pquwFgvI1qKprRRIJyde2JE4oDa6tDN8N9J0aeD5wdz2GOjrw48xfX2fEVk7jEc3'
    b'A1Gs5TSODyfRj7vC+TB2IEYcxjqMJ7e9Lg5jTQAh+mSlQB89Yz75C35iRuZJSqLvwSdmbShB/Fem/xcsCENOyghkCj05Ky/ry1+'
    b'j+Id7M01CppwRF70b+VbumcTIPriXMvNXYu61S/LOuvgjVV/Raoj/6vvvUWJz8C9EjH9Eb/WBYN5b0gGU9INQScZbx3cD/+XnqC'
    b'FXi84pbzXt5oI5fTPSn1lhHXDekl4XB5wOs6bvm1x89EW/jz7CR2+v6DvcdJha/+SO7epo6KiGbyeW862xlJp4Hsrjmtf78vgUe'
    b'Wy28mDpp8go4ee4hOgwqqHPZ7qt5hIRyPUPg/S9dnCdGa41bVehYdjs+Sw+ZmKM8aT0Bp93A/HIX62lo9RndPjZ5gmgN69eIY7x'
    b'Heo3RKbr4aW+9llGrN0Qyb7D23Co+sz8PQXmolvjemfF2ddF/wLy9qT53nIxGXxt5kPP4hYoLjSEl18HZnm3/BhvTDyHfr48NNx'
    b'ZzwJREqB28YeaPV8wNhqggee+zmd7/6RJEiD+PAe3A3Srw/B9wXTrDHLJ4VzaQJgPi/KMyXUMctXhpmIOA1z57DOMe+VuklXA1Q'
    b'AUToY7ZEmv5jmmYlgwuijQPLUed3BEjW4vwpCxOIKOvW8tfx0eHoP+5bpykJbrPbRLSMZbUynUn6XVq3+T71Rm63seZ2Ag+a1az'
    b'Qek4Dl2LbPFAElrpRO3P1Z+y+ZuVa4q2zwLiAK+1rq/OQz/yJGByKCntbwOnGOgTWTK/VgLvS5/Qf+JlECNyQ162tTSNse3QIKF'
    b'lxBIpR1qjZjPQ5rKMNdsAXtTgsOm74AiqfnAWvbie4Za+dkl9kbfzso1EAZd+MJSN4Y6wIJHwILe/YjQ4uPDHuuR+uAOU6Ozze3'
    b'ARRrM5DAQr5fvhRT6fVAQuCQ3FnSrF6+Rt9ZaEFxj4r/SXkeSfXaW1MOJZ+gSt+ILzLhIJROIW+U1APzRDgJYq8NV90kUYLZq+x'
    b'C3GkOIW/GHhrRqOpd6XBs8MEe4UFa/vIoRuOKPEHfQff68dkxrQj92mW0vCqwtqOdpB/egwDmKA0Artb0oW6Gc4v8bMyGdiYmQq'
    b'Qq4oANP94LchvWGGg9eMo1f4to6bONYC7YpswMT9KReqU4RoE37BGjTSe1xDgnYGZyHqrXpOczVEEzTLgumCdLq9MD3IMsYLUL7'
    b'YJpeobcSv8ahgTXqlw71m8Ebl+2yKfeKlIa9aarKiebKb1UmP8V3uJimUEeggyL3sYBS546kp5F6dc9QoSPSbf7xKdQIdw7mWOq'
    b'zXD5cd878JoSzFOqk256/UiHvuocxeb7/ME+eGM3Xzpt1G3a2duOJCHiefmqJ2Lf9g8TtRTsxCCcY4to0thxiecpJ1ibZWa9euo'
    b'ooTWW9fywULpRbGDxU83Ww1ABi2BEQpxPDlbKE8Y2SA01CMyNyECOsiYNC1T3ioCBXXozgEdN6zKInQUTbwrV6xWckPAPIrsx9P'
    b'8Rg/6quJLlZfepaoTVBpO/iKuxbahedCJSxtByFrNc/WuO/htp73tCaceqyjho6f8BbqzKJv4Ks3f9Djf8aKuTa+yAAB0r+2ZcA'
    b'9XYOH+go2difweiKQ+Wtv+WbrvaB7lzlikkRfOn9iHVLIVeMoYDjpdCy2oLLiuW65wzrjx73dJQddqKpy2kpH1/b/dfSjuNrzyh'
    b'Xr1ZRnnN7ZoetfdvDg3/gtFZnl/EICxZf7RSAw3Jlox1quyzpuoCbDnN4wEIye8kuoJp9HeZt9waDnU/bQWrbwuWqHfiGm0rDol'
    b'4s8A9BP1b9Wep1WvtEFCaDfi/2IR5JmmztO/GWDsHyAXQfwI9GELs2iO8LapjrVKNGAIM1eoSwZ6OT2PpQjj94gz0B3X4v48IYT'
    b'8S/wSNAceaN92K8TxKj6B/Oc/ikuXonTpTxtVVfARW3S+s2F+4ED4KCjQWj6GSYdkyrRmn7bxBwwmn1GpcLlFWi1KamOkcInyw7'
    b'v6LW/w2KhRdXKNEiFuHTP6cjMRjITiAx0anq4nK5kl0NX1ymjEaF/M6yPZgwtk5AGJftwbywdcKHtJH0FLE+ao9towfKqO1TD3L'
    b'TS8borKijXUgzx6+i7MN6+YSf0aYe+BPnOkRMQ1vg3iaearZAjpFkILPoqaqdsvGnxQc1ftIOoBWB240kHfH0i3f1ogLNDCRIMJ'
    b'yC7jzMvVE8ODAM0vJ0q/m9jd3xL+qEJ7EdJ21jcDiWuXAiI6N+m8jMykRWi8IEuOXKQgaaHB5qxN7lmHe0t6oXw/xDaffY00Nxg'
    b'e9r9XWmI/5Q3ed2tUPm6KFy2odaNWLVHvuGsL5RuTxcjErxZ1b3WBW8it47v+LeXytXPdZvLsKnkBlcbM2bF9jfTiyPrWmai7ET'
    b'4A08+UjsB29YmGAvQW1szygxCYiruXmnIG2P2QRCLoWJBW1WPs4IQpSm4GfshV59OhTwJe3uvDl24mbESHoMo5CqXiwC3iFat28'
    b'Y72YJdGjm1gZG6tzEfRF94dzk3pHY/Ck1dDgql/S42nHJP1K9+BMlUW2hdmA9Sf7vd/4T+/PFNf5rRRk651DXYSfuZEir2hImMu'
    b'Pl/uR5yu0dTl+sDGWmofMlMCEVflCpnsEb/eUXH4XGuENjohJQyi/iVKR8X6/Gu/zmni+GYdkYd9rcH/jDjSTbNhUhgYzyixgGJ'
    b'dKiRmV7w29xYrbeVn4R1nPKOCtCL6Xt1EgZPENzaV675nUEIo2KVVx82MaRmuoYMBObqP0BF7PVXXQwNc0x1ITcb920fss28a4q'
    b'7F5Lqyz7njwYaOyCTCXNDvmGpryieXbLlQpP3b36T5yAo9rs0r12nV1HePZqvjY9Adr8dIgOWdrMi2Izmzn5GPFdaqPTrXaNxr2'
    b'rsBfcPU49NxpzeJm89aeW0j4UsjNZN3b8GKR5BQqgk8YIQRLiTiFgshUgTyyLI952wwKKsdG/eXbof8ZwbF51LP91zXLQix7HLw'
    b'uhznOE/tGmkmtppbq2tbAtS8sGmabEaAGl27ldSECqERBfG3iQFU6hqtOGIi6PFkVIoojMdhRh763xt0qhimLD2vA74r+Rqto5B'
    b'hvGblB1vKuuMaD50WPY6Rb9hjQzdmtcJV1p1UvbiP5pynPansscslsrfVE7gBqMbdKqUThVfIX6zcKNS/RSqsXNTbryHNtJ1cCU'
    b'Yfw+KNq+yDZS2bFRbCd1AAXqe1AFDBiNm16N0nnYfpsrXLj4DqqN0XrpXm2wBvWpWi3NEXAAlo8rRrOBJ4FoF80Dbpo+z47ZwM2'
    b'iodd43HWbxmNCu6bGg6QnOrTqSdzmuDGCRbSG/ZSmTuYHaj/myLfsVl+twMn+jQrhyc/4Oe65tePlXV4oC7C1rLCEfRKWsOYT2S'
    b'EEUjbEmdRyo814J2beKiiZsCmtHj4duofKIPV+e0Rg2HSACSoOenlwQ3QglziZbHqWlDnq/Q5JSVfvd9qUpAXmr2kdGsYrfMV+T'
    b'HZV4QlHB0g6LUWCnXy9nxLrQp/rBiq2QOcig625qWqDC+Ct5Vdo8R8qh7j1T1C3BeZ7u7a4UTtq3p3VK7F4ATqdKvSP/TeKW9nP'
    b'vhFwx76TTKbEURH92SjYqIhu28tsaCFXFoB7T1+P24BFeLQFvTHWtfSdAuCZDs9/gwJOhPeGxxiznO08PLhLk9+sHHRyryR5Dc/'
    b'fiEa2BFvLptBWLlAyT+Oe5zA8uigfxgepb0tb1W8i/DH0afwRvlzG5wd/x/uWVkfH77EfHv0sMDi+9l3JRd9fvDHrAf+dLGPDd+'
    b'GG97b5AGb2nKKZb5bNp14pPYWhWajE0gal+w67fV3KdTTtr0F9qHp9VQofUtqaCqTMqs3socjlViGpUtbFf7W6aZJ6MByiJjrNc'
    b'mnECYUbC2b2K+zqvsIWKRNQWOlhd2mXciMVNuZbhQ035lzfe9HVyvDZTwci0G2sWj9gdAFDaD6EAT5Hv2b+PPjacTFSYER35w24'
    b'PNJHas1ELYnDG0yHVufX/aABLfzLhxj/8iGhwVHehamuXTKvobzo6NwQ0RGIsQVb+60Ard0wsETMh+fxSlCG8Hk4t+4KTb8czvi'
    b'uKzM+6B2wnkReWoM5w8ptaHlDzM03wttr//s2msnBB9HQYQ+FkBHPmT+hrKi7b9UaFhhl6/98o03PPBdspbo85LVcMFzLAomRVI'
    b'JA+UVFty1FRWFKWG+39LDNX3Her+G3C7b7mtHB5zTa/qLgk3VnG16pX412qApUnaRf88xcLEqOEcHNEVJzrU3Ah2pVpyhIuUq9E'
    b'K4M1++2jxtdfukUBOM36fy1lhmlUfZcjuZx6JxcU5xWm4Nwf1Yz13JX4txnOQI5TEe05ircpE6mgLpLYfFHWPjaXNVDYT/mp8v0'
    b'5OYnyDun8xMujOB7w/2x/1Z9hD7tp0a6TTvIGQF69rrmSgPPCSBp6eHNlZxJItD7tJbAe8ZORBr2Cm2nyc2HhMDwnNOquvFQhcB'
    b'V4SvRbG/wdye5Q7j/uFG9Smf1LgFFOaMUEyOpFJLU8q5YnGCNNrggvGT+cg59tbu7uyhcazCqTlLgSlwxe42tm36HzD9Knw6Bgb'
    b'wV+lpG1alLVgKtqp3SUrIpIpleDcN7rcnYmojjy85WxAarYZMfcgJiPJpJUTpHzfMGj2j1RmrQyv0Qn4nEZ0IZM6g4DPVeexhs5'
    b'jlYa86tCsIRRfyRQKJR1UULC5ChWhUic4LV3mBRuM4vfDI7pnMNl+t273J3pQ/JlYgk95niz3itu88otDP4s5frIm459CuTlqs9'
    b'eUpC+UVGyZ2yXD3IcXSEF12zSloJGfuqsFXSqsGAg0ugJj5wpigc0rYh9Bxztig8EEXkQOf+LW9IcFADFEfvyrLAQWkBvHA/4l+'
    b'9n++xwZ+4WO2/S8d1Gq7LIzKt6/IH5lrX5XD3U+u/KnRjPqT8oRga7JkbrsMsVr2/vdWmlbINs+uuu8WUFrpN9c5QobdwoW4ulJ'
    b'hThwAlNZ/O4KKoUNdcPkxgyMDUlW/mEuStlWwGIrQ/qx7hl2lciSL2adqt/wwpzAZ8TsxsZpfAEBDoAXdWnYCNVXeEuagq3B2u3'
    b'EFnnhy7lhxFjGrWKC05Wk+DDqs+SF9AoXFa1ng9lQIm6YM5WYaW5eUU2YFroRdLdS6Ff6K7Ilxz423cTsvtCvduy/6Ek/WS9g90'
    b'mcNc/ddgUJCdlv3rbzjQG57VL7z2e33hU/uFxyx5rTf8xt5wS+3sb5vRlV9uRlfGcRr0/GFzzmzRlx1mYyYITTf6Mt3W132VU7F'
    b'PK916Wpw71SlXIdT9DhgYuRKU0EjzYudJyx5HDw11gTBtsakdd//iMsWVLJie4/P5Ns5dXee0/B57YebXYbk9BgW+DcNRds7yKr'
    b'FSKoOhnpfTxFAaFpB1a7vPMbdgahWXhasmHaqOWg3qoe3oEZHuLYiUKzThqAEavaY7s8u/Xof5ZZcu6fYdq484Ndp1cXo4CUhoN'
    b'gTly49QLY7444w7zxmTaXa3QTdhREk0UcS77ZrTpeW57PoGh+Z3OXRfW6DN1qovPqUrJ2kTD9IpM1pbz4embfAQtLibmFZhKZV5'
    b'GAr7UBLJhCJMxO75r0n9MH3hKZ1mtjlzE4ZoNv2aNbMwKmZ8BqsUjgotoavd3GBl2F3aGUgGZ74t1Av76wNe2IhcIjZhFyx1mEW'
    b'zhDpdQ8Tu9fezAjztcMdnc74zrXy1Bv9k9Z9eK/Ox+gztgnuO3X+DHimcg7YftJyDKhHatWqzXa2zB/6iPWgPEQkxzbLMB7no7R'
    b't7aYSTaQQbSZ4zT6VbBOKu2YJAnBMOR6eHWjdZ94INuaW8Hl6R3MeUG9Wax9k/0lXNZXiw7ArKnhLdyn/Zz/vuu3/DukHORXfdh'
    b'W41zQ3BYIS0sU/enqVdIvZWL3Hqs11QQBusP2THqCc7wI0SDYc8isbUSKPp0epuVZaVz8xOzYpX8sofsmfPn5+tZLk/UOZCjnrE'
    b'fPpOIYBowXE43Qnm9u0RA/RgXh3BFiqGN1h+kXa4MfLWZxHia/eW10u7aRyOdOoQ2KRFuz1tSqFVVj6VlZWdmC1XLWVhB8qaYJW'
    b'VN7CAzBG9ujhJkPfkOOQqN4RmR7ZnXOssu7BsQ1j8oW0PuyBaT1IvDlPMzuu5Bm1uX6tcBTV+UahcBaaDCk6clUkFH5NCBf9ulm'
    b'CR5MpPqGv6Ln6PoqPucejvwNlM+SVGItn6znB2YFD5Jv11/yKFicNLEDbxM9FTXGzv670jt0u98DxyXNk2AAG0nz/NID2+Ntz2b'
    b'/e08U3UX3fHMDrJn9VLSzeMEOgt7awhUGuBnBi+k9qFkHUH11x/JCFkbFx1Qt5ZPz/Y2jka0sY0F58s2tyew3LVh/16gF1+pdmn'
    b'Z82flSJXbQt1Aa1/87V0lmp/5b+KeHD36eJhWsvY7rqeMK0+EMaWHJUNEOnCWbpcWUOPU9NoJF5z9vZYuFz1vBNCndHyo085mbx'
    b'EGios0Q0nJHeS1nz2Ra0aylE4WsWj19lCvnOVU9jHVQ6jjSnL5/XS6QJC7VSnu06uKmI/1e1QZjWnfwyXJc6+4b3a2du4ynmcUD'
    b'T6mvC+RuMZjZ6V7cnU6uXHPc30ODdHfrx2qKdZcZZfnJU9p/+EQG88n8b85ldw9YTeGGL1BsQ9mIpvDcMkHc4NHypX7RrGU8W9i'
    b'Cbss3iey2vlpxxsr6rVFrfJjzeUl7ahKOUm9YJd3uqnyErq1jVI9JgpSlfrvm9e/wI1cgE00nsi/Q4kmUUv/PHcHGVM/CHc9Otz'
    b'7O7tMHfxQ8nsaXM0PJbhnYr2LkAHPxRPJ7q7OocPY/UFGrUqeCMov7ggNTfLT61O9KVkyVVa/1a/nBqS0R8b2juuYXLVIfjDTuK'
    b'RB1QIj/zvhopB++1Q1lF1fyCrL8D+m/ppOi7u5Eer6ZW6jFYcilQivTyKZhLx4Ys6NwwV6AAUsCdJknI7C4aicinzE3OUH1G/D7'
    b'+i072hKfDmeKS+nVMnJs3KkKt+TMSxznRNn7sAPNBHlrHlB1LvDBozJLTU3/Pg0hLt+GpIbwNtcpWJFIncwD/j8R5n+d+DtGjda'
    b'On7Q7D8ZUiZt747hMX1UVvKLwaDV1HAqxRQ9mlQrvrvIayGH678TR+EG6ryXTDuS7Vr5S384NDKTfYFp87AdXfhCSheaOXrhQlg'
    b'nelUO8K1crYIpMG7OpXvpG0N2s9g8tiZRrkTWY7k6y3qhal/pjly6xDR1JuHoKn23qaOKL8QZEONSNFwSj8M6cPwitN9m1wxI6J'
    b'vgZQLupjiy1woV10X0W9CPJ0SmhBNjr4JAYFF1e8cvXPiJYc1J56nh6+SSh1y5ZMOUbVHHai3rG51iKmh9oySH72PXuaJsZ9qBI'
    b'O5nYWO0Mr1uzpfJJo5PTtxzmy5Mji4b6V7bH0VvsVmkbGcRK9yI+UkLua6ksUOcj2yy3FoO7C7djrpbXq6JzFDGS2o5j0Osz4Zc'
    b'i0h45n9BnXNZ1TS9AVzZyUrpRRvJH9jZP2VmBr5iVr1Ypj8BHx4DlEvzZWroAIo5tKDVmlQ8uq3X/18MFt1sNh+cH9vp5WDhVQo'
    b'W0xARWS0SsqK8L68wUakeynqMH9uFtGiTwZxt1Ud53tHq3nDk0OD4ca3/d1PhoVoEU2BUYic60DT0h6mpjkH95HF7H5kMd0ii9m'
    b'zMj1yVW2YGLCasN5lcxMnANsAyxM/zVKinm+1133u0j4a8hfi1ahnql4dJDyD/A/9/c3lIFbgM/0rnZsUqnTloP9Q6RU4+j69TA'
    b'jKzJN1VO/sQaGejkoKXbgmDOq/3dzKKdrUjktqaZuNuBkFVMI8huQqIHLkt3Kcq48ss7Vq6nh+TRuhqZMs9yeT2Sfa4/zLzDUzs'
    b'TjmtJsJtPw6xzCqS2uYotCHztW1yzR1jVVBPxexknOissM0FSgW4pxEmzUtdl8HpNonwYF7WiwJu6ssZZ9Q3qXIyGq/MJrXBepH'
    b'pAp4D7lqMa2/TrYyo5aZ4bi8WWSZ9/knoeyeRCINejrXexq752E0OzXFgifjSWUBBcUH1QMCmYRz8IOtM99KROVR4cBMqnyEci0'
    b'6BjdjokvQQYzlQpGD5arDuJSttvanfUBmNDc9Q92z1/5/0+LGt/q1+FnRfWj0c1ajAddg/hBN8rVp6q7eHpWfpCF6xeruF17DbW'
    b'srEeqZdhFyNgH+lFkNwMzAAv4RqEbq/MQ0paR37p2cGZp7Dnv/7exiOFvmW54faIqr+x9mBqWiUnho1Sq28YHww3BR2r+IV+lsD'
    b'O9dR5UZ4b2EqXLFpWDQSHMQeytX7AjrW1+VYUxVs5Lm5spVG8N6qephM2VmaD6vD+8/n5fAF9v9Dio4N1xsqplE+LiszMPuD/xX'
    b'Y4FOD+8l9reKBcpGe3jMchHNEIhB/1X+DWBblTh4rV1qdeM7M6HhGvGcDL2AKXxBcA6by+dUufNNCVW7fy5X3mYTnm4/EmGYddd'
    b'9lfyAw3913xyAqqvp/1kwKO//1FGC6Jj+0YB5NX24ljxf989h6meDKdnQkuuWn09+oNbmj+xNaMwdak4QucjIpTSsfy4A8jJlij'
    b'7fJNFx2j+akkXtg3S5JGLfSKnfnDQ7nxKpymyc6tp914lU0QNSNTwFEenmkWrQvrF/JW4wf2N9L42SK/+CRbj/0+v3XQ8cVRc9f'
    b'm/fKJHd9wZk56ePOoFt8Y7Mt/n+EbjXwoWMVs19m+zSurXz2uk6M/LDf2pn1A5bXWeY+plLU2Nt7ITokxje9W2a2o2vuus6HD+E'
    b'wL78byBH/oj9wOIY0qOdL/9MltKXDOkZ0kK5dUaUf4J4fvlycF3noPJPMdQUakfokO4hrVryA0ThkmM6hfPzdo2OgnQgVNq0++0'
    b'RSYdft2slDl1p127rFbFis9mHe9lnzvNS5C33wDk65T5kT5ubSFzWC+f4KkSsrIppoRn8KntEdkyTt74onITtPmzNNu90rL7CNA'
    b'drmLbSalVbrKilSjAY2CgWU2fxBcqY9qH5czNoHwrr4WKIZcnfQonmix3gqmmW+DcptIqVKXrFKCFKmUC8B53l54LymZUqfTUqx'
    b'OUsu0xNuqa3SZ09p1kyX2PrtRegQbOuD/RSp9Zt7ppqWQGMDa1LZQzDNz54u8DTNI9MxDRo5yEzJ8+RpBxjyw0fvG5fEGy9Jxdb'
    b'IfaNvkUdySTNqAboBGsEaWoZWxEY1T0MHfEwh7FtBjtaE640hYcy4SBa+I/W1FEc0sgZnn1ZO7ZvCh8z6bEaPbvvCGu4AA5Aq3b'
    b'xL5vYV8P2BOVBuZ6/ywZvzK4+z75M7OQxapeOo6SmA59TE5uLns2/DJWi5/JvHv/ey7+Ms6Kzc1KdnZPq2/iXkbH0Mv5tDTkTPf'
    b'syrloEFulqT9/tSL8bc61H3JnftBx35hOX851fhp7LN56ZB/WZ2uJa7azmqTGrbof4rjFix9JKW1CpCSq1OXrmQdixHQQyxCep4'
    b'Ms0z165so7nW2P8CbPhDoaL0H17sWcA54P1nrY8iOWeveUpgdT3SPo+WKfKE1rkCsGLABriWvr3EKQ8G+30cy+eooEJshdvdt1z'
    b'UH/qsuUfbTcG/Wk7pAJsMKS1jKtgSE9cxlezEOBzOa75rJz3Uiyjd+ZVxLER6gf0yFCdZ+WFX1hX3bjm/r11mf5Ixj5xmT7P8LR'
    b'Qd2g+wPkV7GI4QQYWNH/zMiCMgaFRS92BvXi3HFnBoJ9Ku14KFQAkdRXs0t5g4M790FwN/BhgX8AmfMzJxUcyQij9fSNK/H06Wv'
    b'x9aZT4+0KMFT+e9zT0pcLfx1rfx1nfTbLSTba+m8J/XXROdYiQimnIoaIFHcWdBk/h2vtjG9RLyzY4MJbHMnrnCi6pWV7eov1jl'
    b'U3PdOo+R1CJDipRQcVl3kuDfqg+yoqWroxOtKLNfUuDwYgPl4bQcD9gvYzxEN55us3xPxYXfTkR92r7hcs8gCmbj98uOP1F6LX6'
    b'Pj7iTozsfTSTKhMYAw5kXAJiXqVouuud3eEC469V/P1Fm/j7RDv/jSwFXOk7e0Ug8KfyBstvbtnGuniRAHeMLDUtw6+8uZh878D'
    b'SAEBajO6IwT8sQEIjS4FIAi2K3Do57o9I77BQwerYltCsux1UsEPYD2JKlbZqDeO2TxsDHCPesDI7lJ+UX3hCqIz4GB8OKCoFLR'
    b'sX0dKh5VJM1BjYqtu81mRMwth3cQ3luH9SoW+kCyWR7Rni70teoR/ylZjOmNq5NNVz/yBP3JYNFZPhDLZMiTpfZ4bzFMp+I2UMr'
    b'uCpMLEwtrUIrcQNrqoTlgZHg1aBr3T+pWmzQZ7YJG9R0f/H5ZwvxtapF+ZucHF1b14LxZdduagz4M/ykOUfKJE88Q8bJlDUJ/Re'
    b'Z0HC3iRg63Lvod7OzcHNAYVE4i0yxxH4ESqoxNDeyuUGRuLd/61ahYBoF5ua6Nmnp3Fo5GOieyKfFt0TuV90T2RFitDTGChmXpB'
    b'ljsyHnPkH+ZAzxwo5M+572xl9xnzgVnGj0WbU1EZ+YjO7JgtxMxBZZK0htAcRI+kfqdEGl9mu9bDwuO9mVcDBmS/+2PqStfDb3S'
    b'pWo3IT7dDjWLN9Ou4LNl4LS2flJO+CU3/NX6hYwvMEgD3lHzym3k8LvNn/PfUArwb/VUHiOk57tXZc/5/42DJJHeCQj9o54V608'
    b'w76nWdkOtSuaEahZC0j3W3NHZDi6vR9IZ2leSCRDKRBoypn64KEw2p2wocy8+9mXrxlL4svl/GXLh1zydgNuJ4I17k/Svq7LrYJ'
    b'AXofOgN4iXdDuUjP4w/u1u/dJ0AAsXT0Mnz9yzIhnse6FMury/B0qM12rz73cvAjwwM9t5N4bnX/VTllFHQv7DP6S74HTZ1Lv14'
    b'ts8esmWTdFUy8TVSWhqmHr+qPNweDi+7iybA98QZ86uBPo+i3stY/U5/n2G2rOuL/L33+NPozEaPBsJwTkqbcN0q5nt7vnBZfyw'
    b'wbdrSnawF56am3PKPe1asX8/rdyPbtu0OdP4py1m36ZrtGRzKiHNdMEqezpojuO3dJ83OCSrugje00DzbdCuMgJ1vSMKAtjCrly'
    b'pV9PBAdIRcJ5DqtGxrE5u3UUvVd3EZJVPlHn5X43Dp+6lyncpNWN+7Rx9myculGtGDrXgthCb2/tcZ6OaW+Kw7Em8dtFef8lj7U'
    b'WNXCS8T22RLCQsRAnuO5QnRy8YeCELwnx31owVTSv7x6fDxJjDaD4akWsmOdhaKntliW2V0Bn/7oNHHenj22RVymJvWVBUTGu3U'
    b'LmRK0VhfZYobxLGNTXn3lFYFdRuZJ45klb7AyVXS1lFXeBCw/LbONmBtaep4OAcrnnYel9hGRoa3PWqeYflMMQ/qXPAzp53mMoA'
    b'10YSUaN9ilUXwp7NQA3OuifcR0T2DTjQZwRd3mvNcw0qfgBLM0Si/t1pRoQ5108H8k6Gf4TI04ZJ/DMgXrddNZzGU9+L+X9Ydb+'
    b'pf1j1e/oyzv8/+hLNOFkpqj8oIWbgB77dx4S6/Xzh2TP5DYaafm4YvyncIWz3hS2oujiVl0q8Xb/4BD/76HaMSiW/nGz3gSID5a'
    b'E627dE5FVRRHnScn4tgo76yvOqE1C+uBhKqgf5olxNr6HOtf8elHO30FKtIWAbAgv/nki6IqlH3EWwN8f1qknsh6lhl3F3pyMv2'
    b'az4/nUisDfG+ip7I88S/MtrMJ8wXz+fjQEQxWt/strZjOCSGRh9hPnUTFjd29xgE0Zc6ffYl+n2ZV+gq41NEqoFEcuNr9FMKUB2'
    b'jM3Byh/IQe4w/VdYRNh7uHjdfoi11HA2qdY9uzYcgxQb0Qo5zSOW2CyEvtud4fofakKv8lv1kBjdxp9o1DyvazxviGq42n+1fkr'
    b'2dfCtgraxnU25auVUAvt5/lx5hFOAfctIjPAbGYVzQjaAfztGlnzYpxrLSHA9+ut4WhY7t6IVzLbN3+VAZ7USi7ZNuYii3V12Fe'
    b'eBtj3NqHmaDVnz9yo8+sPOEPi68d0mo8AswEgQUBqxFaZ1Gg4KY8HvsVaDkVXOrUS9sivGk1fBMb2kF5Ym5ciIl5/0IxMafQrPz'
    b'kZmJcfS3xJ7Qm8763YZsGgAuAggMEV8O5ItJ3UOj3HT/acaPnsL+Y7WRrjSdaf10IY7zVDaNtLTCcDR5RL4Vv/B6cbxw3ntj9/o'
    b'22o6baYfMGlUY90xE8EriF8k35eaM80XOwGAjNj24T/Flx1HxjS9mxGy0jcZGcKEmjsYVd+bYmq5cGyVUboMnnOcxNonx7tcx+l'
    b'ovp+N/0a151Myum3Xoz36ZfR/sTVsqhP/VXJps6HeZ6D2xeC0OkaD0hHVoO5Q2Xf7cZwOuDveaHwgFCCLme7/B/zGUkooxXxwru'
    b'2yjzfv9W4r7LG8puuNWmnV4VHjxKv3b+jYDCDucADHuhO74JM0AYR4uAFRwAe63OvL44eptDb6sLiosK1tx264Rla9ZI8LCXWri'
    b'mwLMpUVJKCoqt4LQCf2LJ5qKlsws2A/OlAAE5hUXL1m3MXllckL/MW7xuaUFJyaxlUkq+Pz8vq9e1T3bh2oIs/7r1eQVF/oLiCR'
    b'vzN/zbFGsLilcUcIqNhUVr13K5cLSWUbikOL94c6LkXZO/OWudUrQsUfLNmrs+f2mhf3PyurXr1xVR5lKfO6HsAgorzl+TtqbQv'
    b'3SldPPNExPXrl2Hv8nrikqUtflL1hSUCH+L3xE2sWRp/hq8UoSfMp5Y8BOlcD1cFt02sXDpuiIE5xcWFRSzl1ll/fo1m2dRsIQ4'
    b'KSnf719TkO5LmUj/MvI3FxRPTCpYvq64QEQkw/8kdVoRlbp2Sb6fnV/RZ5bfrYKikoKJc5esKljqL9xQ8G+9JfnZRZVw1sseq4p'
    b'WY1BKvsvt5b+PKMgvXrpy4jyloHjzd8XPyfdTzSYm56/H3+/0mFpIrfsP8clr8ktK/lMCUUSiaOy/KeDfx3L2/z4aDVf+U8vTC2'
    b'nSfEe0t7hgw3fWFj7mvh0uLShYWbh0zXf4+RSexCw3n1d6H/6W52FMpvyiZUvWbUpXlvRFJ87ql5RK+M6eWLluXUn/CnxnZ4pJ8'
    b'52udGd9t0Nh+Ggs6SuepuxaquEAp5IYogEBnrXr/ZsHhPiK8jfkF/KKGhCevm6jNB8O2PoHEiFYulpKU4oyCinm26tJSlyzZnN2'
    b'Qf5aXqq9S3HigGDJU1Sw9rtSDQyX+LekN5oKWKf4iZL5af2tK554RfTE7HXrJ4ZogqiZmGPJwnn2xKylWOcrpDUFy/0T86lCopR'
    b'i+L2bWICiRUAf6Utdt0G4deXfxKJl1mKZKELFNGJH1rOWUamF/XqWQ3mBFG0e6AJ7QArhAHtu0XeGLl8+MDilIB/LCeR9QHjid4'
    b'YmrfOXXJkxh1G2V/rfDuXQSw2QsPclI3+J6BYmgCnF+Rspftlmiaml+J2IXaJYml/QL+ECGihpVlGJv1hZyr0m0tC21J84Uxcl5'
    b'S9bQZVnh7q9NNurrCmxlp2VDBODPfTBpa9wu1dopUBxXiI3RGtKpJTCtVSR/GWbU4vz1xZI8BEqnmhzZI99hWtRE1449JembuhR'
    b'DCuSKP518wuW0l5bvDkUmbwGUz8dKyx9nVIsFawpXFtYxCRysVSirC8uWJu/dPNiaUVxPpzML5aWFK64Z8m6kpLF0tr8ZfesoBr'
    b'QI6UrLCksWkGfoNL3rKGJlr+iIPS6MZ92REpVhMz9BcsWS3fl094YI93lp9aXxEjxP6agZYXLlxcuVdb4N8dIBfklVNbK/GJKu6'
    b'xgeT6FUoq165YVxMBVOnUIPqb6058lNKr0p4gGhqoyR1nrwaYveYv9WUulrJWFy2k0/cVraBH78W8cv41DQilVmt3P2/rNE8fdM'
    b'uGKuV4A38ID5+WaNRigbyW7dWAQVv230iWzE/cr8qNRGRhCU2HZd6VaS8Oy9IpSmPBd4aBe1DCrYA1RlIJlklWT3veFNM7sg5I4'
    b'rjVWa/AYqrEI6l0nVnDflkqD0PuCbcsLT+LYp/ghVJdEXh29rxkg5n2RotTQa6jkkpUFa0IsYVY6MXvefP/K1OJ1a2elZBSW+HP'
    b'6cVvJNPGK85PW0JQtXkcJimjZ5K9B3fq/Z/DS6RfALFn/BKgWRm9AqpTemTgg88IixT8wOxCU+CsDbuWAdFqrBcW9FbJe+2UhQq'
    b'4oSgT2Zdv3fqtEXeWnNVaCjZ4nwXxKMJfHoaQfeWciJ2Utpc1hzYLCgo3EWeKxd0fp3Th6v8hchzzQl7TDLF29ohjc7kTPskLsR'
    b'/0ypgRZawqXCTLXL9BbULwUvPD/S5mphQVrls1djsSSp2SphIKl7Pwlkli8WcRnF1y5eJPXLuN/zJF48+mgINE8LOGVLMqWvCt8'
    b'6+knpYioGRFDD5E1otVSCtHgDNogJYqdzx5hU9YJ5913oZdvIV557eIYvI+fPW7GNcnX3Tnhh9FQHpfi6B8cbDkGr1717/yP9lG'
    b'QxKTkFE9qWvqsO2dnZM6Z6503PyvbtyAnd+Gie2+ZnnfX4qk3jZ8w8dv+a6W5UoaUJM2XPFIiUSQPPd3Db14KT5QW0lsqp0nhuP'
    b'+f7/E2T/LRb5aEa0d5uHPY0MGDIqTwiMGOIU7JFjZo6LDhI/6f/bPSaazk/9e/61qed7csoSn0H7P4v/n+P7mI/V/rf8XH464c3'
    b'0klMQ/ETJo0KcYTCirrH38lG9uftcRpo/87zg8Dt4Q1+YJfmdRLVB+k9zv6rRVmBGb5C9aWiLlzxVGWoxOVZYXr8kL1nTCpf/2C'
    b'weBDA1tUljb02I2Y1rDFmilJz71L/2b+4fAr7952WzW9l8289q15d0jS5GRJcibXDRk1lcJ+L0mDUyh9oiSl098Xk+bXjJ4hSRW'
    b'U5uFkqeyFlD8czph+220l9P2R5OXLP53xh8POmV7j2unLl/9oZte8mukN/1o5s2Z0xMxH6/8144R8KKHpL0tnPjZ00Mzax8rpm5'
    b'iEvEeTZqy7Sr1j+tAn6b2WynEmSVJC0piqAJXTQs8xSe696dN/H1NL8S31VOdEKvPdocd+NeP+qAkUlpAwNu/RmfRvBrXj3bF5M'
    b'tqS8GraJ1SXV1CHGa+m5dPfKTOo/TN+Mn3ozOlDj828P+rVGVGvptF38oxP7nuc0mZQeWXNUsKoJvqXKkkjqe0jafBr69++fcvt'
    b'dbtqE6isxGvf+nCKJOVR+71U12epfpX07wl6n5FMbZye92g95XV4mlTW2ED/qI+aKe7Pya+2P0T12pt02223zRxTtXrm5LLbp9L'
    b'zu/SMtkyn4aLxKqO80im9K4n6hMaqjOpUm+Dz+WZQ/dGG6ZT39GO/Wk957aDyExD29rqrwmncamdams8/KHro8iqpM5z+qDVQHr'
    b'hGGS5sHGxyZXa942tjG2Sj5qGtP/i6EopQFNQ5jX6+nfrXm2/8WryEde7k5ytTVGqhFOGdxdp3pVi3/cavV37Yc2poZzw9zZtnl'
    b't3CPo0BrG6DMErtcnaqX/wRdvuMc60/do6dk/jTxr5XdeShofFHtB0ICdyuex1l+49LyH8cbLQfuyxMaUaXN3TMqwp3X69Ele2/'
    b'hY053lveXIF7Cpst8O5d/bBS449kAV0+s8u84zpxs5yMi5OGPqURaGHpCxzQNI+zsda9u94PRa+q62ws5z17HUs9U51sx6TM0FM'
    b'dbtXJKADn2cuMazRrsH3OL3H8wmgpzSpeWGinj6KnzhaWEzsGyVWAZNBLu/SZRk6w/OLWq6FB/FJItgxDH/sOzWOmT/+GdYtxf5'
    b'OkXhyk/IMq6q5G2VCw7Z6qomjlasMuT1Wj6XFzocZ/A/mwEeOE+gJnszreqkddz5gfrjxPzanGhxHbrob/KzmtB5CShn2opkbBU'
    b't3uFrlAczOO/+pKV4IetWXb4+ETGe4gQvnCsjZroOGI8mkfsosa7R8hhzSHGhDxfUTADQgG3WH4epo9PZK0PQn3OpfncyoLJlN7'
    b'j7UDoizZs8esSZj+ANxLRNQkJD4A/8G2du30KimomOw+WGs3je9BLs2XD38FLiAQaquC/oia7uf/JK2SkD64J3YOA9YKAzSGml3'
    b'v0hOigAL1lf923XPK3VQyCbBf7dp7WmaHOeV7Aicps8Pd6o9Qm6IDx3QbcqWPAsVUvjc64Kf39bq+N3OFveqQf7laarpqas8VAZ'
    b'HQ/q8iux5p7HnleyvstvYF3uB8J5ujJfIt44nrKfPSLnePEmNU575+td1Q773zqDQ/uCfjBxvCF+iZ3dS2QVRtb5Sh1p6qBshZS'
    b'PYd0uLR78yAc7Fe8DCjLGbxRxIkuPhAn5MRPErDlpoBsW2DeUdSMFhePyeJdTBoHUB9ADo1FXvfCl2HRWZePu65fPzScYAUZTqP'
    b'L76MK/XL/FfE9xz39Ij4hR7X8cU90FPo4b+RnnPH6f/i27WIoMwWn8N1/Dnx1wOHsJ9bjuHa5Lh/0Z+AHHfBuorrpn+XWEchDol'
    b'M+nf0rJx3nrJOZ3+yqEQmSlofLcd9YjlqxX3iP4Rf18h7Y5A29lCff1YzMxFy7oWJuCTL1jy1Wot+ezrUmh6yTxdmU3vC2HXJHf'
    b'G1zZ7drI3qadQA53242YNLUKnZ86L4s0v8eUX8qWE/7EAUUx+004pfHcbWBrRMoYy9NY9fnelqT5i8dS5UUh+cLIwDkjhmyvR7P'
    b'8cblHSmpk6TK8aFsXqZ7NKFV2tX9fqafpXhqJQtLiBcXS9PVNdANaPiK8thnoCPag84GVSqg9GlWuWKY0LZN6WqNUHtGaK8jUGA'
    b'dnABoD+eEU7TXGvbWX+Yr2ZdfN+rtLFXTOiq4L60oFvOeV/OOQqHhlBkWtsl5zTAqxC0oHyN7KiPTT2hDvOipaEVuXa3XtHO8CP'
    b'KbZrvOdhupQvVLstOc+WkQTDEFIaaWJJjGYftOY0/0+qNMiSIP6F5ntPD9MyD7hZ/5JB23fOcnPKxWp/rrlfMwA3sEPQmwHj4Dp'
    b'pdgKjwHYw/pA3tPCkJe7E2SWiIwTRGnSr5b9CT7e5BcgVcFigukO9kp+KgkXInu/wyMvrYBKwF63HqnoNaOK3CZDsMSpIdbIXrB'
    b'PVPpk8nw2A3dQrMdT215vGrWY9AqRmXOk2srlJL6yt5lJEMJZK16JuSWF1pDKlu3R+nl6LXS+Gedul4+lk9CWkmI25KCHfGd5gB'
    b'TKZSrZqT2YEb0dsBOAfrZuAerGSGwDnAPhqMN6qlxDKbVscO3gfr6f6qQ3zlN26VFELw7rkeBJGiTX2BS3/8ycM033U7HOscUzd'
    b'Nk/wfXuFi8HCW+fV0rKchM7CepmmeGoZsbjXWx2rvsfHd2f+WKxewP9n36j7v50XRtWeTcEJZr3ujoSQQSnDz8X4OFd/r71BRnt'
    b'i9YQjrDdz9UQB+rarFJX8eQqofwIyP+zikG6J7KUUunDMeYYqSR5Rk4UX1YpgCj84HKoVvMUDe5Daz6k2npSK2mNdDt6U6FLm4h'
    b'fWHMIkb1YvEEcwXK+zlbbzCzA00kHf/Xo4jMrSQ/uXSqswD8QIRO/Awpel8WuhxHdhhOb4UaDw9APXJ+z0ipglfV5SJKchcKBOX'
    b'KjDGFxIF7BKqD3mdIu+8A0KffyHlsLAJev3CEVZgIsVRg+5Wn+L+wHI98KzIpV/OCzsFlVwIev4ri95/xs6Jj3tqQbOPL661vAS'
    b'7MlvES0GtqCGodUD42cz9Axb7KU5k0d7jctxhMWoLC1gxDlVYDK9f7dbAvg93oyFnhwXdnbcLHb21oEEFbepFu1y1RHTynudEnx'
    b'3YxZ0Nq97S2g0p1LwmhL7ITewWW0Vvp6HO8AeObln4Df3b84rQ/0D7P5Xj/tDZbY3I7hoxEmsokhLf7an9Vm7IyKWLgi7Icchyz'
    b'16R3TeooHBBii/y4Hgv91+YGjW9/e1SX6kJaZVCg7QjsBFfPWA1q6avWdATPeAHhhIWCdRG8+AoOvcPAY9VO3XTdzbX0nRZ+IGl'
    b'4YJPMRN5C/XUijFCfy88IMY5MhNTpaAt4MXXB0Vdm4WKK3skdam1fYGNIe+zamNfYKhMVtY6EFLGOcnDM2D+sF/sTDytbeybUZh'
    b'9cBCb+w85rtNiAbhOp4TvWGzj7CcOpAATK5emat5R0cDIAjPkct7TrSdkGL7Devo03VMzP8LVAmZnIBwNGMdcPckJ379Em+zaB/'
    b'qd9o0jiU26CqRKuY1dHgwCeWNq+JChe18rlNx3upTThr4j/Sg9RimfljdMIk7KvShaORHIQz7KD/THeDc74j8UX7u6Jdc9eagyS'
    b'E8ZmhGYRnvrVUpX4HVdEyZn/l/D3GwS680/G19rlD7H1jua8uzZl4mnNTKf1TyvEAuYeBEqXLlW7ev0pGkWtgJ6EhuIj638dDF9'
    b'0++ln9z11kh/LBaW6ymhErfwJHetK32lFZ+wjBIE8MUmeti1Q6QCffT6Q59u40AgerEP3ecqxfv7chwmwHNPiVeQzB2Pswo1pvQ'
    b'nrLpoW0w/+dDOnOdo6HMkmqvPj6EeulFrMkqp5WwucvZlIM52G75nzYx/WfuqlhzX13Dhes6h7z/JTuT8M7Wj9P2jkssmaRe1bm'
    b'gb+brhWoD2diB+lNfHsMtK5e8WlENO8AngOOCEcnL0t3xIz74dO1bO7dixpqgXBslbYKGq30dTw5gbLL8g2LX9HOYoBzw3MYUv4'
    b'/VOJ9sL/5I5CYUxwqs53FV+ofamIZIAAdHviyoP4nXj5lnuC8V+/c5oYzMcn24sXH1omFo32H1auUcfCsJrMXY6GC/NQRNTS7fr'
    b'dzq0dHp2aulO/T6XtilKL44mxmVnSmx4BEzLtN2A99H8sXajeBQdhwXgmYOB/9wOueI8Q1F04lSvZ8c61QdiHZI+VDlF2z0oUjV'
    b'Yw/gjOn0GBvIJjFnK4y7YEG75mLEAI+QtJj8MkasuYJxzjsgT64tfDu24akqsc7xaO544yuInkEcssdmuNbEuDRM1Lxa8eXZsrJ'
    b'yD1brSznHQ00+I5sRxcs5xOefDIHu8j0wYxYHgclY6OGkUQmM4FAzQSoC9JMTyO9igXHjX8HKiOGqfw50dSxvGVTRMgRWhYfgac'
    b'EN/lNXhFFr2QGy41GmjJ2KSDzOT/JdvmDN7BpxI4Jpe3rnZCu7HOzfKFa9/gy+Jd95FD0mdjSHPbmrjlH6zqryLlfAXO7Sq1q/h'
    b'ye3w13DyKFdCTKC6Je0j5brZctUw9uHW2geA3zkcz2+30e++bZKwJ1Ev2RSnvuWk4JXnBkbpO5GbdtyoQjpz8tfsxezPnW8z2L1'
    b'NrsSxJMREY5mssgrpY6UBxqhxlvrbnFkTTQHZqEFqfRBx0vcOaZVTPipv4qV0XgnM9i+hhXu3yEfbyT4zf8fFjwZTzcHmVw565P'
    b'y48s1VPSiU/jcuLUp/G99oVafo9+x/B6Jma2eU163vTlzidT9owMrkE2vE3kcK7XTUh8piUoy+yaEnOJuTxktS2bt0LKdvSru1p'
    b'Dg985Q7s1tWeVXSLkBLURmkerrtgX/0MbO7Eyxm9lOj+vFfbwh3u5STegKY2T/p3ml6QoLm69I8HXpph7u0q6ROfTBO3ngA0hXY'
    b'DPsz9U0pRHtSDTXjl0q4e7AyLaiYhvrclBZJu8B+bcZxQK1LBDBxj9ZT44x02+raKG1OnK1b2zRJdoXRRJ2serqcgZ3f9tUDb4s'
    b'TksbfF+ZfbWxF02lap4437p5EFYuvnZoaV5JFM3K23cg8BcjYhijeZ40na297TwpxXrPPhfRYZ/cwV8UHt4WzL+Ole15Q6dBndw'
    b'WPsLmny3MyIbBrwFEh5VYcFaBruSDLeHo9O/FOADRmUjSx81rpQe2YJXeqcdeX5OjJ442S8e66kvRxw8aFa+/Jbx0SbPshtnW5u'
    b'T7kGN31U0v9N+QgvcVSC8Zzg/DtGpl5MDAiSTsbeKHZc5CP2n8xPIf1BQ7GJ6/BGSubyArRGxyxUmKj6KymZzlCLmmTEcaoLwep'
    b'dubJQTQbF4zS58QwKmQ7pXFqGbEufUEsoxNmjdJnx2hRsRRGuSBMfGv+ij906XOi1Eb6sLbvw2jxoUufHdX7YXTfh6vwITziNoY'
    b'8k8IvaYvwS1pjPv0lDOpi1MZYTDjP3qBSo31ocSkYLoAipcZpFynKsnyA89vcOvPEQA8ZtB3elyFpR/1TaB8s8968JIwn4M16Ml'
    b'T7XKvsxhPrtywJWyVBQ7HRqYfvz5iblFXeJO1YEjbfG/xo0UJsstnAiUpO79P7yzH2S7SyMA9ps4ZHDToOj4Bs8GNzS5B9sAxTG'
    b'3Ldl5RP6fstOyhtP0eAWVn6Gx2jGVswlw6Yx7Qz5i7A3Kq99RsXf0Q9+JF9PJuuYl126BSz9yMUSjt4sHUR7d8Lk9SLLuWYtXMv'
    b'CFZbO/fWjoE7N59jj2rvmcB5A+0I6qjQXf39HP5kInb20om8s7PSM4yhRTXVHpv/e2rPcP9ItWeEXHVLOON1Eu1InEyEJbBAl+O'
    b'PpGu+U1pmtzILCr/D2GsGEZYbACRccM7ywQH6nzC9jGW6JtFK4vyoFe6oEUqnSGc7baVMA4htaTelg0m/+hBkQm/y03h6egXbRY'
    b'4Tp52tz4Wx+fB0wWo8FsZcJVsTb+EYOCtj3GUYL5eXnhKb3CqOg0tVPS2O4aS60qe/y1FzGae+y53ZLqvJ4nS1AktSb+Wt7RO54'
    b'hYRqrZxAG1zwqbMdU+UPPG4XDECtnATG+SKCBGcEy1P/JBYC5Yj1csVX4rz2dwY4M4DpfzPIoAPrCxyOiwC0mJpe23n7XW/dXA+'
    b'KQ7OcsVvwBx/pfhB03qFRj4IjRaLE0poS3t8POYGdW8fhpdcudrKThxFXMiBD6EuzmFX5XhxmheHSoSUjQcR69B2dwjp9RlIkjr'
    b'0oTTh3XXKrNWejlxbt77R7l5P/AQwlvWN493royy/M5ldzQleCw3q3jgNAsjIXPAnXrAu6QngR1I6gXky5Lic8nHQ06HW55aXdm'
    b'CmKE+zP2w0sTYkIYNcIbLgMFiE54XPY3MXMSl6jkMwyVRr2Hyx+MHXyHBndkxpgEV16Gnjtb9qnjZwC1ivWQ7dB1OkpXHwU4bz0'
    b'V3jIaOi1iY7AZOa7NI9bZBOeVrHtrJ8qktLHgUc2mSISLMmhY5pnoOWRAkuzNCo5JQgr/xez4GO8fAcGE2/voj1v1wSxqLjZs9l'
    b'8ZHrpxgPI/PyPCOzZ94qaVVwVRBifx+2Jt85pnu+c0Rm0+W4euUaFNsj55yQJ75f7KApVhwux9UJca358jhsTK/R7wJjd9nmJWH'
    b's4sZFq9bXzQSO9m8I+6lTEl1qB/CRKyvKeNgXJibIE7eewml6AtSwTeuE2n0cdmi0bR73nKIjKs72W7so7vhiCl7s6Q6Arm/tqM'
    b'F0W2XHhUIXbfJevrZYaZuflBX8qH9EsCRlZRiHEhue5SWO8Apz2p4QALVRetg8djP06P96MzCo32fbfEigfXuttryi0e7QxCMar'
    b't/vava04haWHbeD99mlfhbmz4o/ZPgO0l7Jjky37HiGuj+zVstsnG/4aucHlVeCyq5gq9roSperPuDrpINEagCRS6dkY8vup2k/'
    b'CCqNQaUWqZyduFSiXZQanYW9KHk8dqVJtKfcr8OdXWTmc7oPYkkfBJWe3V6t2/yfblys7GW04U8tC8UXMXF20zQwhLzoOXxCu2I'
    b'tr2w9Uyzu0AZKTxm0P/r2mtGnmeH28cRrpArxEmZLVjb/Iq5GzikTUulIT5d6f7bk94RE1j7YYibTiSAvawq+g9Hm7Gn88XfiU3'
    b'fTqJYMZpTewCTiMsqbdm9cEua1Ou0jWgvNydk2gSmvJU9mx0tOLWuKljwtcKjXUo4Rmk37WKyBqLEh61X2XdhgeGh+5spx5elAF'
    b'/PhlAohOAXksmPbF7/HlwnPMehYtwVNppe+eP60nvlc0POi5nlW97wI8LEom3ZGV56lE9jGj2rwlbuHBrAkant2xOHtGdMPb8uI'
    b'OJywLXv64bmBf+iZLxrKK8SZ1hdKtg+bbRNKlt7alGiXtNNwre3bBT9dNH2IU739I2kBwtTdr8FtI7DLdoFpZdGuQ9/kdG9yKE5'
    b'xV6TV4apo4MkZgJhPsyje0w26dQbNadXn23E7ClfT6iYnTbcTCP5A3x6C23lfEnA7k6z7OECXGipE+bR0ieWQK5+RQv5WtOPmtE'
    b'7hD5COQMyJxP2DTnYP6MkZFHSLnhxDNba7mzatMraYDLXhZLF8t7nim15puIbE/vSpm6KpWddqF7zB+cQ5Rmmn44PjZo9KV3vCN'
    b'w4l7np2tPxYrdas9QxL9gIZm2ZXVI4odFQnMxn3E8/kXUQUFWxQg1w1J3iFW5QsPqp06xU4WRGvYTVRxjH9j9TvDVrmKW7iZ2wV'
    b'NC7ZBXJFdDjTTHe3lFwtSjv8JZseXt1Zx94raW10BEvQfHPKFziq5dIuKYukz38Jbxzo6/tjJGWqnjwK3lLdzfI2dqu4FX7B9Sw'
    b'7E/duMwsnMO6yVeLz6jPopFgc0YgX1hOj3U3+aIrGJhgh7gr5jrEkJuilLosu9J1ir0qKmb66dryNIS0rw3BIcHtMOa3bXRLr55'
    b'qdpsx/e5ZKK4kNek6VN8QIToX5pKqL/RwbmS0/xNpp/6FYO9qxBbxyGtSuDFooK3nl7G727AXqB6gHBW5CoOcVyCHZzQ3tWj2h1'
    b'aPsxep5JejZC/+Jnr3W6rmol+4Sqwf5uLsNXyOvnsbtGT9upNXTSKvnx41zsHr2au28bJYUrcaygSupslXhZuz5b4CnqwJsd7Cw'
    b'k/LUGJ4ab06wOv10UbhaWiNp9f5htLy+wgI7GEg1Erqmd8GNZsBiXOYTdae9ohpMSzxDHjTBKwkl9l9neA4Svz5/AWX3+Gkrmqb'
    b'OzjrsBJl7cwRSLhhRhhY9RHSe6lp1yD9L970Sf8jtO6jMLJ+RNDs9Rbmdzklqz7ANE437etzNxXHlDzrgBlUZo3t2u1OdyrVGZi'
    b'2x5ROWhM2bvyDYGn+ICFu6/HgdFTOQ7RYFjAJuQelugQF80S/DfSs49/lw33oFTeC7eeMRcPRZYKe642t1t/uYMkSvbALjH/j+k'
    b'L/KKccT1DqH2uNS/k7NP+EfrmHem2d4ctoXDVhN0YJbF07K0fofg2N+BxwIraI4tvMHIz2an0BuAI6gb3kYZ4o/8lqok7dJDIjQ'
    b'HRE6isiVXzJs7Pc1Tqhv2TaejdV54WwXQoT98ijnUvOG8+wgaf8zRc9ms4GrOey88Pl6CsEjjv10ROjmu8Ps/kpEQWbtOSVPeAT'
    b'cx33DlWHyhC3gP+lYH0spORjXtZEc2pwySNzZ1eZOR8cpX4plq3GtjC18PDoLozqW3PwItOTCuNnRWmbH1NmjZPWPvMRjcURwH5'
    b'O3DcKJ/f4MgBE0e0zwEsoUOq5iUZ4xc74Rai3PiDaCZ1FORUxagG5ZtDBd+bFFMZuTM2wDiPB5FjHFqvenS36XoB0ltFt/leyy+'
    b'+cZWxkpIjm2U2NK5JX8TKyPU4mJ1Cf4CjaL3avAR0kR9/4XDqf4T1QgWAK1i+R0rY6OxlTMiNDHUUSeAlO4kFuJ1LNMBZ6ZiLLG'
    b'HzmvdFCbr6e0xFfOj+i+lxrRlx18ONApSdDp+m++Tadh+YqNaocktiUhbcMdQLPnC5g4aB81ezqhf89eQmkG+omt7UzNX+o/YBe'
    b'G0BuueZfhQFuoMucBB5pyQ2dyIEK9MGTDte8O7Y3hWPa42ZncG6xnnjp/vinlhs8BOCQiDV+nuYzIDFAVB7iF56Ou8McdUnnpct'
    b'8ZrUS47xvl9xPDpmd2xx8xzfEM/C9eTuAly4GNHYtrEHwLJzsXwndOl/sDOtYjDjE4Py/S+DNhq1oSDUHK/aPMp3rzQ99xJM6x5'
    b'eOv7EzTEcP27zGWAweTfe/S4VmtDdN90Kei1tZ1RNhaGP20ix/VTelwGUX8AMz8W6ha8pspjinbPCfg9OGIf0Th6RuALNj0Jm3r'
    b'geGFStdaft0yCHxsV5i8BQoW7vNyxfYwoQXFZagP2HIl5Q46Z9AZ7SQclNJJ6k32FnGKdlkhukpwmQfGsavFvqAEc9c4GJWOPV8'
    b'ehG7AhpHIUxF5DsoLylU/ACqLy08L/ma+UT1HFeATAl9/ITNvCkq79gT1RhBsj7zlS5uo2+JTsNeN0DLC8zo/xnZ5vniNrtDqOl'
    b'X3aYStW92UR/u6XAl2dGDVL33N9UQpXXyNnYHQP3wsau9NAOIKO76KZVfwJtFyyxttdkik3HozyNLNx951CmfFuDxsDVXbMrgXz'
    b'DHLnNQePpBzcSB5LSU3HC89c9zTAldjZYedve7FWo+vPaOXtlK/G1HvGnsa90rSak9XeHhiNDsysrWy+99WzUcPau0gONBtld+0'
    b'D9J8jVM8J8DPtbJTIwobyZ4jGhGLqEi43e11hoT4qiDxFcpJNeiUPUqrprRikeR44X1W9NNReGjokd86JvAG3uuPOcA9lcEHYQY'
    b'eAAqesP63FAYgH9Uv83UqwwlYTc88aS47TnNC9zCUykk4vQFDQKNJY7lIzw73ChkPfcY9/V/Hr/AvcX4UzqyXRgn742hmDRlcKt'
    b'MEGV4YxrdF2tH4I7TRRk3VWVnPSd1lqQnurNf3QLmOBnbsB5rSRevihqqvHrzO0hz0T9LeG1cNbcHyixD+b4hRD8RyxFBBBf4Ux'
    b'3yrisDOAGMSung7PVVnjlEPjGdcHM/JEMt9CuSh29gzBWlYD1BXpdHQTYwZLTzTnj9S9/kY88E4WBQ7uGIopkgUQ92catGivDjL'
    b'ETJe5vJLlHhJ4rQggN1aapRa2hGmpbrkJ+rVphgttUtLvayl9uipHeb1lA5Sk9KOCGUXMZzj9kDdUM45Uf7NOCHq2YrR23i1HNd'
    b'Og/0BTepH7YzbkHe8vLSLl19cy0PDKQ5nwbsfxXIN9dsMGrdxKjouJJ6+mVbEwictEfXfaBLgivPXFkLFkw6RMYUv/kSOoyPcUb'
    b'36MiPCdgstNNZEqw9BUphRx9iVGMpSbtBVDHmIvpqJNxHPzSNis5B1NuF0aTnMZufZtGya3dzn7JptNNw1CnCGXy2laX4AMQvLG'
    b'5BtfDConMR+eUH7eEGaufoiaJgajFDMgf4aC6+HtOEn10PacNS4P0HcqYDumsYTe+EHsLP7m2D8oebkyUw+wrV6IzlBmz1+XxzP'
    b'kQ5IIrBfHrWkU2eWMr0xnqh7FXu/XQ83f005sMtMZQjNhvDOXYytYBKRM55oepVd9lVSEv7qMH/loDhzfSgs+zXid95s5xgnYha'
    b'IGDoL0TYUbg7+ERW5uMNIm7S82XNmEvI2fF+ys1jidb5Mzi9eZt6IOoQzp3Ajqjl7KXOVajBsA1Ux4ER9wom1uPRPSpfsSFMbYt'
    b'BbL6uNUSEN1ZuFLBwnUjhb0o4CV4c4CfO3H4nr6V3uS0qAU/eKvktdZvh12ARl+tUHq2YYQGq37uKzr7nm828ElszfabelHVG/q'
    b'vzzSyMBKBj8J1XP161E6HPsgUiq9GZx3VQcgqf1rxRn5ToKXKz7HIYKra3grcQwIehOPcFPf5IhWNavJS6p1LkvknHFL11Dcy9i'
    b'n4tvbsP0DXb58Xr5zSPzoVw6Tztt7m7DTAkM0QfRWzB7R08I+IJdX9Cmfls02jMzmj1fmL/p5CY0mTHUBK0BjLs4ioQQdq9WHtQ'
    b'zHe7ZdmWDeuAUr7K1wBzyr9C6zT+j3dWm0I9wanVjPyy/gGvzDR5NRSgtrwTiu4Cvh+2y2dPNT77uZg/w94hTDF2ofMxXKudwpU'
    b'L5vvQD9oDNZxPrIuP/AMJsEik='
))
