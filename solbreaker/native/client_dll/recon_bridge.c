#include "recon_bridge.h"
#include "log.h"
#include "patcher.h"

extern void tfs_hook_message(void);
extern void tfs_hook_control(void);
extern void tfs_hook_markers(void);
extern void tfs_hook_minimap(void);
extern void tfs_hook_reset(void);
extern void tfs_hook_ray(void);
extern void tfs_hook_aim_begin(void);
extern void tfs_hook_aim_end(void);
extern void tfs_hook_lamp_bind(void);
extern void tfs_hook_lamp_unbind(void);
extern void tfs_hook_silhouette(void);
extern void tfs_hook_armor(void);
extern void tfs_hook_armor_unbind(void);
extern void tfs_hook_armor_destroy(void);

static const SbJumpHook k_recon_hooks[] = {
    SB_JUMP_SITE(0x016A7995u, tfs_hook_message, "\x3b\xf0\x74\x1d\x8b\x0e"),
    SB_JUMP_SITE(0x016B2E80u, tfs_hook_control, "\x55\x8b\xec\x51\x8d\x45\xff"),
    SB_JUMP_SITE(0x01CBA3C0u, tfs_hook_markers, "\x55\x8b\xec\x6a\xff"),
    SB_JUMP_SITE(0x01659D80u, tfs_hook_minimap, "\x55\x8b\xec\x6a\xff"),
    SB_JUMP_SITE(0x01C8A060u, tfs_hook_reset, "\x55\x8b\xec\x6a\xff"),
    SB_JUMP_SITE(0x01E20836u, tfs_hook_ray, "\x84\xc0\x0f\x85\xc2\x01\x00\x00"),
    SB_JUMP_SITE(0x01E32080u, tfs_hook_aim_begin, "\x55\x8b\xec\x81\xec\x18\x01\x00\x00"),
    SB_JUMP_SITE(0x01E321E4u, tfs_hook_aim_end, "\x80\x7e\x15\x00\x8d\x56\x50"),
    SB_JUMP_SITE(0x01DC5F89u, tfs_hook_lamp_bind, "\x89\x86\x50\x01\x00\x00"),
    SB_JUMP_SITE(0x01DBA3E0u, tfs_hook_lamp_unbind, "\x55\x8b\xec\x6a\xff"),
    SB_JUMP_SITE(0x00789AC0u, tfs_hook_silhouette, "\x55\x8b\xec\x8a\x45\x08"),
    SB_JUMP_SITE(0x01E30B70u, tfs_hook_armor, "\x55\x8b\xec\x6a\xff"),
    SB_JUMP_SITE(0x01E24CE0u, tfs_hook_armor_unbind, "\x56\x8b\xf1\x8b\x4e\x04"),
    SB_JUMP_SITE(0x01C8DD10u, tfs_hook_armor_destroy, "\x55\x8b\xec\x6a\xff"),
};

int sb_recon_bridge_verify(void) {
    return sb_verify_jumps(k_recon_hooks, sizeof(k_recon_hooks) / sizeof(k_recon_hooks[0]));
}

void sb_recon_bridge_install(void) {
    int count = 0;
    for (size_t i = 0; i < sizeof(k_recon_hooks) / sizeof(k_recon_hooks[0]); i++) {
        uint32_t rva = k_recon_hooks[i].va - SB_LINKED_IMAGE_BASE;
        if (sb_hook_jmp(rva, k_recon_hooks[i].fn, k_recon_hooks[i].site_len)) {
            count++;
        }
    }
    sb_log_kv_int("[recon_bridge] Runtime recon jmps hooked=", count);
}
