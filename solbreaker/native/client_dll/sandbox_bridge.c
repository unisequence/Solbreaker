#include "sandbox_bridge.h"
#include "log.h"
#include "patcher.h"

uint32_t g_sb_game_delta = 0;

/* External hook entry points compiled from ../sandbox_client.c (-DSOLBREAKER_DLL). */
extern void sandbox_controls_page(void);
extern void sandbox_battle_fov(void);
extern void sandbox_jet_view_axis(void);
extern void sandbox_jet_shake_axis(void);
extern void sandbox_arcade_camera(void);
extern void sandbox_camera_center_ray(void);
extern void sandbox_camera_corner_ray(void);
extern void sandbox_marker_visible(void);
extern void sandbox_zoom_changed(void);
extern void sandbox_particle_update_queue(void);
extern void sandbox_prepare_tracer_effects(void);
extern void sandbox_tracer_update(void);
extern void sandbox_tracer_position(void);
extern void sandbox_scene_shader_clock(void);
extern void sandbox_load_keyboard(void);
extern void sandbox_save_keyboard(void);
extern void boss_stock_panel(void);
extern void boss_screen_root(void);
extern void sandbox_boss_menu_open(void);
extern void sandbox_keep_replay_markers(void);
extern void sandbox_graphics_page(void);
extern void sandbox_blur_material(void);
extern void sandbox_scene_graded_blit(void);
extern void sandbox_scene_blit(void);
extern void sandbox_refresh_score(void);
extern void sandbox_compute_marker(void);
extern void sandbox_draw(void);
extern void sandbox_mouse_hook(void);
extern void sandbox_binding_menu(void);
extern void sandbox_caption_inline(void);
extern void sandbox_name_inline(void);
extern void sandbox_binding_name(void);
extern void sandbox_set_binding(void);
extern void sandbox_reset_bindings(void);
extern void sandbox_controls_version(void);
extern void sandbox_migrate_controls(void);
extern void sandbox_minimap_extent(void);

extern void sandbox_scene_particles(void);
extern void sandbox_open_replay_folder(void);
extern void sandbox_scene_animation(void);
extern void sandbox_scene_wind(void);
extern void sandbox_scene_wave(void);
extern void sandbox_scene_trees(void);
extern void sandbox_notice_attach(void);
extern void sandbox_notice_detach(void);
extern void sandbox_project_markers(void);
extern void sandbox_gun_marker(void);
extern void sandbox_blur_slider(void);
extern void sandbox_training_roster_added(void);
extern void room_header_description(void);
extern void room_load_description(void);
extern void room_get_description(void);
extern void sandbox_move(void);
extern void sandbox_stop(void);
extern void sandbox_start_healing_aura(void);
extern void sandbox_start_supply_aura(void);
extern void sandbox_stop_healing_aura(void);
extern void sandbox_stop_supply_aura(void);
extern void sense_timed_equipment_effect(void);
extern void sense_sacrifice_effect(void);

extern void sense_item_fire_hook(void);
extern void sense_lightning_effect(void);
extern void sense_hell_effects(void);
extern void sense_lunar_effects(void);
extern void sense_boss_effects(void);
extern void sandbox_optional_tracer_particle(void);
extern void sandbox_zoom_migration(void);
extern void sandbox_options_loaded(void);
extern void sandbox_particle_lifetime(void);
extern void sandbox_spread_ring(void);

/* Unpredicted Vehicle.showShooting stub (previously appended to .boss PE section). */
extern void sb_unpredicted_shooting_stub(void);
__asm__(
    ".text\n"
    ".globl _sb_unpredicted_shooting_stub\n"
    "_sb_unpredicted_shooting_stub:\n"
    "movl 4(%esp), %eax\n"
    "cmpl $0, (%eax)\n"
    "jne 1f\n"
    "movl $1, (%eax)\n"
    "movl $1, 8(%esp)\n"
    "1:\n"
    "pushl $0x16993f0\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl %eax, 8(%esp)\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n"
);

typedef struct {
    uint32_t va;
    uint32_t original_va;
    const void *fn;
} CallHook;

static const CallHook k_calls[] = {
    { 0x01C3D319u, 0x00BDCB30u, (const void *)&sandbox_controls_page },
    { 0x01CB3466u, 0x013546F0u, (const void *)&sandbox_battle_fov },
    { 0x01CBE9D1u, 0x01C912C0u, (const void *)&sandbox_jet_view_axis },
    { 0x01CBEAB6u, 0x01C912C0u, (const void *)&sandbox_jet_shake_axis },
    { 0x01CBEB87u, 0x01C98B30u, (const void *)&sandbox_arcade_camera },
    { 0x01C98E5Eu, 0x00772BD0u, (const void *)&sandbox_camera_center_ray },
    { 0x01C99032u, 0x00772BD0u, (const void *)&sandbox_camera_corner_ray },
    { 0x0082346Bu, 0x0078B9B0u, (const void *)&sandbox_marker_visible },
    { 0x00BE1480u, 0x00BEAE50u, (const void *)&sandbox_zoom_changed },
    { 0x00B0A641u, 0x007BE200u, (const void *)&sandbox_particle_update_queue },
    { 0x0168ABE6u, 0x01322240u, (const void *)&sandbox_prepare_tracer_effects },
    { 0x013240BAu, 0x0132BB40u, (const void *)&sandbox_tracer_update },
    { 0x01CB612Au, 0x013139A0u, (const void *)&sandbox_tracer_position },
    { 0x00C819ADu, 0x00A9AE20u, (const void *)&sandbox_scene_shader_clock },
    { 0x012281C2u, 0x011E4080u, (const void *)&sandbox_load_keyboard },
    { 0x01C60866u, 0x01C2BF10u, (const void *)&sandbox_save_keyboard },
    { 0x01E052AFu, 0x01D3C640u, (const void *)&boss_stock_panel },
    { 0x0166B6E6u, 0x00BD9410u, (const void *)&boss_screen_root },
    { 0x016566C8u, 0x019EFBC0u, (const void *)&sandbox_boss_menu_open },
    { 0x0169A55Au, 0x01678E80u, (const void *)&sandbox_keep_replay_markers },
    { 0x01C15C47u, 0x00BDCB30u, (const void *)&sandbox_graphics_page },
    { 0x00EEC78Cu, 0x00A89F90u, (const void *)&sandbox_blur_material },
    { 0x00EEC857u, 0x00A70230u, (const void *)&sandbox_scene_graded_blit },
    { 0x00EEC876u, 0x00A71D10u, (const void *)&sandbox_scene_blit },
    { 0x01DF8860u, 0x01E09D60u, (const void *)&sandbox_refresh_score },
    { 0x01DFB38Eu, 0x01E09D60u, (const void *)&sandbox_refresh_score },
    { 0x01E04E68u, 0x01E09D60u, (const void *)&sandbox_refresh_score },
    { 0x01E04E89u, 0x01E09D60u, (const void *)&sandbox_refresh_score },
    { 0x01E321DFu, 0x01E205D0u, (const void *)&sandbox_compute_marker },
    { 0x007C34D3u, 0x00C81940u, (const void *)&sandbox_draw },
    { 0x00AB98AAu, 0x00ABEB00u, (const void *)&sandbox_mouse_hook },
    { 0x01C3DFC0u, 0x01C3F7D0u, (const void *)&sandbox_binding_menu },
    { 0x01C4EC54u, 0x01C31840u, (const void *)&sandbox_binding_name },
    { 0x01C4EBF5u, 0x01C617B0u, (const void *)&sandbox_set_binding },
    { 0x01C4ECE3u, 0x01C617B0u, (const void *)&sandbox_set_binding },
    { 0x01C5AD05u, 0x01C5AFC0u, (const void *)&sandbox_reset_bindings },
    { 0x01239D65u, 0x0123FDB0u, (const void *)&sandbox_controls_version },
    { 0x014AF548u, 0x01239D70u, (const void *)&sandbox_migrate_controls },
    { 0x014AF566u, 0x0123FDB0u, (const void *)&sandbox_controls_version },
    { 0x01DF16A7u, 0x01DE2110u, (const void *)&sandbox_minimap_extent },
    { 0x016B2DB1u, 0x016993F0u, (const void *)&sb_unpredicted_shooting_stub },
};

static const CallHook k_slots[] = {
    { 0x037C2DB4u, 0x00AFEEE0u, (const void *)&sandbox_scene_particles },
    { 0x0383BB6Cu, 0x020023A0u, (const void *)&sandbox_open_replay_folder },
    { 0x037D7790u, 0x00C8ADE0u, (const void *)&sandbox_scene_animation },
    { 0x037C2464u, 0x00B01C60u, (const void *)&sandbox_scene_wind },
    { 0x037C240Cu, 0x00B01AB0u, (const void *)&sandbox_scene_wave },
    { 0x037C3674u, 0x00AFFE60u, (const void *)&sandbox_scene_trees },
    { 0x03865B70u, 0x0164A160u, (const void *)&sandbox_notice_attach },
    { 0x03865B74u, 0x0164AA00u, (const void *)&sandbox_notice_detach },
    { 0x037997A4u, 0x008231E0u, (const void *)&sandbox_project_markers },
    { 0x03870BD4u, 0x0173BF70u, (const void *)&sandbox_gun_marker },
    { 0x037CEEECu, 0x00BE0B10u, (const void *)&sandbox_blur_slider },
    { 0x038CE5C4u, 0x01DCDC40u, (const void *)&sandbox_training_roster_added },
    { 0x038DBE98u, 0x01E6E250u, (const void *)&room_header_description },
    { 0x038DBD88u, 0x01E6E240u, (const void *)&room_load_description },
    { 0x038DBDB8u, 0x01E60590u, (const void *)&room_get_description },
    { 0x03870C48u, 0x01735B90u, (const void *)&sandbox_move },
    { 0x03870C4Cu, 0x0173B980u, (const void *)&sandbox_stop },
    { 0x0166E253u, 0x0168DB60u, (const void *)&sandbox_start_healing_aura },
    { 0x0166E2F0u, 0x0168DB60u, (const void *)&sandbox_start_healing_aura },
    { 0x0166E38Du, 0x0168DB60u, (const void *)&sandbox_start_healing_aura },
    { 0x0166E42Au, 0x0168DB60u, (const void *)&sandbox_start_healing_aura },
    { 0x0166E4C7u, 0x0168DB60u, (const void *)&sandbox_start_supply_aura },
    { 0x0166E564u, 0x0168DB90u, (const void *)&sandbox_stop_healing_aura },
    { 0x0166E5D3u, 0x0168DB90u, (const void *)&sandbox_stop_healing_aura },
    { 0x0166E634u, 0x0168DB90u, (const void *)&sandbox_stop_healing_aura },
    { 0x0166E695u, 0x0168DB90u, (const void *)&sandbox_stop_healing_aura },
    { 0x0166E6F6u, 0x0168DB90u, (const void *)&sandbox_stop_supply_aura },
    { 0x03861744u, 0x008C43F0u, (const void *)&sense_timed_equipment_effect },
    { 0x038611B8u, 0x008C43F0u, (const void *)&sense_sacrifice_effect },
    { 0x038616CCu, 0x008C43F0u, (const void *)&sense_timed_equipment_effect },
    { 0x03861730u, 0x008C43F0u, (const void *)&sense_timed_equipment_effect },
};

static const SbJumpHook k_jmps[] = {
    /* The compiler inlined these two controls menu lookups in 11.22. */
    SB_JUMP_SITE(0x01C6CCEEu, sandbox_caption_inline, "\x83\xf8\x32\x77\x19"),
    SB_JUMP_SITE(0x01C4EBBBu, sandbox_name_inline, "\x83\xfb\x32\x77\x0c"),
    SB_JUMP_SITE(0x0171CA90u, sense_item_fire_hook, "\x55\x8b\xec\x83\xec\x0c"),
    SB_JUMP_SITE(0x01CA9E41u, sense_lightning_effect, "\x8d\x88\x5c\x01\x00\x00\xe8\x24\xa0\x96\xff\x84\xc0\x74\x2f"),
    SB_JUMP_SITE(0x01623618u, sense_hell_effects, "\x83\xb8\x94\x01\x00\x00\x02"),
    SB_JUMP_SITE(0x016246BCu, sense_lunar_effects, "\x83\xb8\x94\x01\x00\x00\x03"),
    SB_JUMP_SITE(0x0162479Du, sense_boss_effects, "\x68\xd1\xf8\xe4\x0a"),
    SB_JUMP_SITE(0x01324123u, sandbox_optional_tracer_particle, "\x8b\x4f\x0c\x6a\x00"),
    SB_JUMP_SITE(0x01C5F667u, sandbox_zoom_migration, "\x80\x7d\xa3\x00\xc7\x45\xe8\x00\x00\x00\x00"),
    SB_JUMP_SITE(0x016A6C73u, sandbox_options_loaded, "\xc6\x45\xfc\x2e\xe9\xef\xf1\xff\xff"),
    SB_JUMP_SITE(0x00AFF081u, sandbox_particle_lifetime, "\x8b\x31\x8b\x96\x94\x00\x00\x00"),
    SB_JUMP_SITE(0x01CBB038u, sandbox_spread_ring, "\x0f\x54\xc8\x0f\x54\xd0\xf3\x0f\x58\xd1"),
};

int sb_sandbox_bridge_install(void) {
    g_sb_game_delta = sb_image_delta();

    /* Fingerprint check: verify pinned Blitz 11.22 SmartZoom + battle graphics bytes */
    static const uint8_t zoom_before[9] = { 0x80, 0x38, 0x01, 0xC6, 0x45, 0xA3, 0x00, 0x74, 0x04 };
    static const uint8_t zoom_after[9]  = { 0x80, 0x38, 0x01, 0xC6, 0x45, 0xA3, 0x00, 0x76, 0x04 };
    static const uint8_t gfx_before[6]  = { 0x0F, 0x85, 0x8D, 0x00, 0x00, 0x00 };
    static const uint8_t gfx_after[6]   = { 0xE9, 0x8E, 0x00, 0x00, 0x00, 0x90 };

    uint32_t zoom_rva = 0x1C5F63Bu - SB_LINKED_IMAGE_BASE;
    uint32_t gfx_rva  = 0x1C4812Cu - SB_LINKED_IMAGE_BASE;
    if ((!sb_verify_bytes(zoom_rva, zoom_before, 9) && !sb_verify_bytes(zoom_rva, zoom_after, 9))
        || (!sb_verify_bytes(gfx_rva, gfx_before, 6) && !sb_verify_bytes(gfx_rva, gfx_after, 6))) {
        sb_log_str("[sandbox_bridge] Pinned Blitz 11.22 signature not matched; skipping runtime sandbox hooks");
        return 0;
    }

    /* Validate the whole bridge before changing the first instruction. E8
     * displacements are relative, but vtable and callback slots relocate. */
    for (size_t i = 0; i < sizeof(k_calls) / sizeof(k_calls[0]); ++i) {
        uint32_t rva = k_calls[i].va - SB_LINKED_IMAGE_BASE;
        uint32_t rel = k_calls[i].original_va - k_calls[i].va - 5u;
        if (!sb_verify_bytes(rva, "\xe8", 1) || !sb_verify_bytes(rva + 1u, &rel, sizeof(rel))) {
            sb_log_kv_hex("[sandbox_bridge] call mismatch at VA=", k_calls[i].va);
            return 0;
        }
    }
    for (size_t i = 0; i < sizeof(k_slots) / sizeof(k_slots[0]); ++i) {
        uint32_t ptr = k_slots[i].original_va + g_sb_game_delta;
        if (!sb_verify_bytes(k_slots[i].va - SB_LINKED_IMAGE_BASE, &ptr, sizeof(ptr))) {
            sb_log_kv_hex("[sandbox_bridge] slot mismatch at VA=", k_slots[i].va);
            return 0;
        }
    }
    if (!sb_verify_jumps(k_jmps, sizeof(k_jmps) / sizeof(k_jmps[0]))) return 0;

    sb_patch_bytes(zoom_rva, zoom_after, sizeof(zoom_after));
    sb_patch_bytes(gfx_rva, gfx_after, sizeof(gfx_after));

    /* Lift Blitz 11.22 hardcoded 30 MB (0x01E00000) data.wotreplay limit to 128 MB (0x08000000)
     * so 15v15 and long proving-ground replays do not fail with Replay Error 125. */
    static const uint8_t rpl_before[4] = { 0x00, 0x00, 0xE0, 0x01 };
    static const uint8_t rpl_after[4]  = { 0x00, 0x00, 0x00, 0x08 };
    uint32_t rpl_body_rva = 0x1403383u - SB_LINKED_IMAGE_BASE;
    uint32_t rpl_hdr_rva  = 0x1403406u - SB_LINKED_IMAGE_BASE;
    if (sb_verify_bytes(rpl_body_rva, rpl_before, 4))
        sb_patch_bytes(rpl_body_rva, rpl_after, 4);
    if (sb_verify_bytes(rpl_hdr_rva, rpl_before, 4))
        sb_patch_bytes(rpl_hdr_rva, rpl_after, 4);

    int calls_ok = 0, slots_ok = 0, jmps_ok = 0;
    for (size_t i = 0; i < sizeof(k_calls) / sizeof(k_calls[0]); i++) {
        uint32_t rva = k_calls[i].va - SB_LINKED_IMAGE_BASE;
        if (sb_hook_call(rva, k_calls[i].fn)) calls_ok++;
    }
    for (size_t i = 0; i < sizeof(k_slots) / sizeof(k_slots[0]); i++) {
        uint32_t rva = k_slots[i].va - SB_LINKED_IMAGE_BASE;
        if (sb_patch_u32(rva, (uint32_t)(uintptr_t)k_slots[i].fn)) slots_ok++;
    }
    for (size_t i = 0; i < sizeof(k_jmps) / sizeof(k_jmps[0]); i++) {
        uint32_t rva = k_jmps[i].va - SB_LINKED_IMAGE_BASE;
        if (sb_hook_jmp(rva, k_jmps[i].fn, k_jmps[i].site_len)) jmps_ok++;
    }

    sb_log_kv_int("[sandbox_bridge] Runtime calls hooked=", calls_ok);
    sb_log_kv_int("[sandbox_bridge] Runtime slots hooked=", slots_ok);
    sb_log_kv_int("[sandbox_bridge] Runtime inline jmps hooked=", jmps_ok);
    return 1;
}
