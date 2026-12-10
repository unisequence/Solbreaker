#include "sandbox_bridge.h"
#include "log.h"
#include "patcher.h"

uint32_t g_sb_game_delta = 0;

/* External hook entry points compiled from ../sandbox_client.c (-DSOLBREAKER_DLL). */
extern void sandbox_controls_page(void);
extern void sandbox_battle_fov(void);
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
extern void sandbox_binding_caption(void);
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
    "pushl $0x182c390\n"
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
    const void *fn;
} CallHook;

typedef struct {
    uint32_t va;
    const void *fn;
    uint32_t site_len;
} JmpHook;

static const CallHook k_calls[] = {
    { 0x1C08309u, (const void *)&sandbox_controls_page },
    { 0x1BC21D6u, (const void *)&sandbox_battle_fov },
    { 0x1BCE0B7u, (const void *)&sandbox_arcade_camera },
    { 0x1BA8C8Eu, (const void *)&sandbox_camera_center_ray },
    { 0x1BA8E62u, (const void *)&sandbox_camera_corner_ray },
    { 0x082C50Bu, (const void *)&sandbox_marker_visible },
    { 0x0B7E690u, (const void *)&sandbox_zoom_changed },
    { 0x0B00531u, (const void *)&sandbox_particle_update_queue },
    { 0x17624E6u, (const void *)&sandbox_prepare_tracer_effects },
    { 0x1323FBBu, (const void *)&sandbox_tracer_update },
    { 0x1BC4C5Au, (const void *)&sandbox_tracer_position },
    { 0x0D540DDu, (const void *)&sandbox_scene_shader_clock },
    { 0x121FA7Du, (const void *)&sandbox_load_keyboard },
    { 0x1C279C6u, (const void *)&sandbox_save_keyboard },
    { 0x1DCB58Fu, (const void *)&boss_stock_panel },
    { 0x17449D6u, (const void *)&boss_screen_root },
    { 0x1DF6D08u, (const void *)&sandbox_boss_menu_open },
    { 0x177257Au, (const void *)&sandbox_keep_replay_markers },
    { 0x1BE0647u, (const void *)&sandbox_graphics_page },
    { 0x0EEA26Cu, (const void *)&sandbox_blur_material },
    { 0x0EEA337u, (const void *)&sandbox_scene_graded_blit },
    { 0x0EEA356u, (const void *)&sandbox_scene_blit },
    { 0x1DBD5ACu, (const void *)&sandbox_refresh_score },
    { 0x1DBD5CAu, (const void *)&sandbox_refresh_score },
    { 0x1DBD5F0u, (const void *)&sandbox_refresh_score },
    { 0x1DC0417u, (const void *)&sandbox_refresh_score },
    { 0x1DCB148u, (const void *)&sandbox_refresh_score },
    { 0x1DCB169u, (const void *)&sandbox_refresh_score },
    { 0x1E2303Eu, (const void *)&sandbox_compute_marker },
    { 0x07BC3A3u, (const void *)&sandbox_draw },
    { 0x0AB4D6Au, (const void *)&sandbox_mouse_hook },
    { 0x1C08FB0u, (const void *)&sandbox_binding_menu },
    { 0x1C33B6Bu, (const void *)&sandbox_binding_caption },
    { 0x1C1A825u, (const void *)&sandbox_binding_name },
    { 0x1C1A89Eu, (const void *)&sandbox_binding_name },
    { 0x1C1A851u, (const void *)&sandbox_set_binding },
    { 0x1C1A939u, (const void *)&sandbox_set_binding },
    { 0x1C27475u, (const void *)&sandbox_reset_bindings },
    { 0x1232A15u, (const void *)&sandbox_controls_version },
    { 0x14B8C28u, (const void *)&sandbox_migrate_controls },
    { 0x14B8C46u, (const void *)&sandbox_controls_version },
    { 0x1DB5AF7u, (const void *)&sandbox_minimap_extent },
    { 0x18451E1u, (const void *)&sb_unpredicted_shooting_stub },
};

static const CallHook k_slots[] = {
    { 0x3742660u + 0x24u, (const void *)&sandbox_scene_particles },
    { 0x37BAD30u,         (const void *)&sandbox_open_replay_folder },
    { 0x3753574u + 0x24u, (const void *)&sandbox_scene_animation },
    { 0x374CB8Cu + 0x24u, (const void *)&sandbox_scene_wind },
    { 0x374CAD4u + 0x24u, (const void *)&sandbox_scene_wave },
    { 0x3742F20u + 0x24u, (const void *)&sandbox_scene_trees },
    { 0x3851E20u,         (const void *)&sandbox_notice_attach },
    { 0x3851E24u,         (const void *)&sandbox_notice_detach },
    { 0x371A36Cu,         (const void *)&sandbox_project_markers },
    { 0x380203Cu,         (const void *)&sandbox_gun_marker },
    { 0x3749420u + 0x24u, (const void *)&sandbox_blur_slider },
    { 0x3847AE0u,         (const void *)&sandbox_training_roster_added },
    { 0x385E1B0u,         (const void *)&room_header_description },
    { 0x385E0A0u,         (const void *)&room_load_description },
    { 0x385E0D0u,         (const void *)&room_get_description },
    { 0x3801FC4u + 0xECu, (const void *)&sandbox_move },
    { 0x3801FC4u + 0xF0u, (const void *)&sandbox_stop },
    { 0x17E739Cu,         (const void *)&sandbox_start_healing_aura },
    { 0x17E7439u,         (const void *)&sandbox_start_healing_aura },
    { 0x17E74D6u,         (const void *)&sandbox_start_healing_aura },
    { 0x17E7573u,         (const void *)&sandbox_start_healing_aura },
    { 0x17E75E3u,         (const void *)&sandbox_start_supply_aura },
    { 0x17E7645u,         (const void *)&sandbox_stop_healing_aura },
    { 0x17E76A6u,         (const void *)&sandbox_stop_healing_aura },
    { 0x17E7707u,         (const void *)&sandbox_stop_healing_aura },
    { 0x17E7768u,         (const void *)&sandbox_stop_healing_aura },
    { 0x17E77C9u,         (const void *)&sandbox_stop_supply_aura },
    { 0x384655Cu,         (const void *)&sense_timed_equipment_effect },
    { 0x3845FA8u,         (const void *)&sense_sacrifice_effect },
    { 0x38464E4u,         (const void *)&sense_timed_equipment_effect },
    { 0x3846548u,         (const void *)&sense_timed_equipment_effect },
};

static const JmpHook k_jmps[] = {
    { 0x182C050u, (const void *)&sense_item_fire_hook, 6u },
    { 0x1BB9481u, (const void *)&sense_lightning_effect, 15u },
    { 0x1D64C04u, (const void *)&sense_hell_effects, 7u },
    { 0x1D65C03u, (const void *)&sense_lunar_effects, 7u },
    { 0x1D65CE4u, (const void *)&sense_boss_effects, 5u },
    { 0x1324024u, (const void *)&sandbox_optional_tracer_particle, 5u },
    { 0x1237308u, (const void *)&sandbox_zoom_migration, 11u },
    { 0x177D6B3u, (const void *)&sandbox_options_loaded, 9u },
    { 0x0AF5450u, (const void *)&sandbox_particle_lifetime, 8u },
    { 0x1BCA078u, (const void *)&sandbox_spread_ring, 10u },
};

int sb_sandbox_bridge_install(void) {
    g_sb_game_delta = sb_image_delta();
    uint32_t img_size = sb_image_size();

    /* Fingerprint check: verify pinned Blitz 11.21 SmartZoom + battle graphics bytes */
    static const uint8_t zoom_before[9] = { 0x80, 0x38, 0x01, 0xC6, 0x45, 0xA3, 0x00, 0x74, 0x04 };
    static const uint8_t zoom_after[9]  = { 0x80, 0x38, 0x01, 0xC6, 0x45, 0xA3, 0x00, 0x76, 0x04 };
    static const uint8_t gfx_before[6]  = { 0x0F, 0x85, 0x8D, 0x00, 0x00, 0x00 };
    static const uint8_t gfx_after[6]   = { 0xE9, 0x8E, 0x00, 0x00, 0x00, 0x90 };

    uint32_t zoom_rva = 0x12372DCu - SB_LINKED_IMAGE_BASE;
    uint32_t gfx_rva  = 0x1C130ACu - SB_LINKED_IMAGE_BASE;
    if ((!sb_verify_bytes(zoom_rva, zoom_before, 9) && !sb_verify_bytes(zoom_rva, zoom_after, 9))
        || (!sb_verify_bytes(gfx_rva, gfx_before, 6) && !sb_verify_bytes(gfx_rva, gfx_after, 6))) {
        sb_log_str("[sandbox_bridge] Pinned Blitz 11.21 signature not matched; skipping runtime sandbox hooks");
        return 0;
    }

    sb_patch_bytes(zoom_rva, zoom_after, sizeof(zoom_after));
    sb_patch_bytes(gfx_rva, gfx_after, sizeof(gfx_after));

    /* Lift Blitz 11.21 hardcoded 30 MB (0x01E00000) data.wotreplay limit to 128 MB (0x08000000)
     * so 15v15 and long proving-ground replays do not fail with Replay Error 125. */
    static const uint8_t rpl_before[4] = { 0x00, 0x00, 0xE0, 0x01 };
    static const uint8_t rpl_after[4]  = { 0x00, 0x00, 0x00, 0x08 };
    uint32_t rpl_body_rva = 0x13FFB73u - SB_LINKED_IMAGE_BASE;
    uint32_t rpl_hdr_rva  = 0x13FFBF6u - SB_LINKED_IMAGE_BASE;
    if (sb_verify_bytes(rpl_body_rva, rpl_before, 4))
        sb_patch_bytes(rpl_body_rva, rpl_after, 4);
    if (sb_verify_bytes(rpl_hdr_rva, rpl_before, 4))
        sb_patch_bytes(rpl_hdr_rva, rpl_after, 4);

    int calls_ok = 0, slots_ok = 0, jmps_ok = 0;
    for (size_t i = 0; i < sizeof(k_calls) / sizeof(k_calls[0]); i++) {
        uint32_t rva = k_calls[i].va - SB_LINKED_IMAGE_BASE;
        if (rva + 5u > img_size) continue;
        if (sb_hook_call(rva, k_calls[i].fn)) calls_ok++;
    }
    for (size_t i = 0; i < sizeof(k_slots) / sizeof(k_slots[0]); i++) {
        uint32_t rva = k_slots[i].va - SB_LINKED_IMAGE_BASE;
        if (rva + 4u > img_size) continue;
        if (sb_patch_u32(rva, (uint32_t)(uintptr_t)k_slots[i].fn)) slots_ok++;
    }
    for (size_t i = 0; i < sizeof(k_jmps) / sizeof(k_jmps[0]); i++) {
        uint32_t rva = k_jmps[i].va - SB_LINKED_IMAGE_BASE;
        if (rva + k_jmps[i].site_len > img_size) continue;
        if (sb_hook_jmp(rva, k_jmps[i].fn, k_jmps[i].site_len)) jmps_ok++;
    }

    sb_log_kv_int("[sandbox_bridge] Runtime calls hooked=", calls_ok);
    sb_log_kv_int("[sandbox_bridge] Runtime slots hooked=", slots_ok);
    sb_log_kv_int("[sandbox_bridge] Runtime inline jmps hooked=", jmps_ok);
    return 1;
}
