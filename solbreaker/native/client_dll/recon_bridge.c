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

typedef struct {
    uint32_t va;
    const void *fn;
    uint32_t site_len;
} ReconHook;

static const ReconHook k_recon_hooks[] = {
    { 0x0177E3D5u, (const void *)&tfs_hook_message,       6u },
    { 0x01786630u, (const void *)&tfs_hook_control,       7u },
    { 0x01BC9370u, (const void *)&tfs_hook_markers,       5u },
    { 0x01D9D410u, (const void *)&tfs_hook_minimap,       5u },
    { 0x01B9AC00u, (const void *)&tfs_hook_reset,         5u },
    { 0x01E11426u, (const void *)&tfs_hook_ray,           8u },
    { 0x01E22F10u, (const void *)&tfs_hook_aim_begin,     9u },
    { 0x01E23043u, (const void *)&tfs_hook_aim_end,       7u },
    { 0x01D867E9u, (const void *)&tfs_hook_lamp_bind,     6u },
    { 0x01D7A380u, (const void *)&tfs_hook_lamp_unbind,   5u },
    { 0x00786F90u, (const void *)&tfs_hook_silhouette,    6u },
    { 0x01E21A30u, (const void *)&tfs_hook_armor,         5u },
    { 0x01E16180u, (const void *)&tfs_hook_armor_unbind,  6u },
    { 0x01B9E750u, (const void *)&tfs_hook_armor_destroy, 5u },
};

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
