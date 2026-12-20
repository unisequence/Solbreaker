#include "patcher.h"
#include "log.h"

static uintptr_t g_base = 0;

uintptr_t sb_image_base(void) {
    if (!g_base) {
        g_base = (uintptr_t)GetModuleHandleA(NULL);
    }
    return g_base;
}

uint32_t sb_image_delta(void) {
    return (uint32_t)(sb_image_base() - (uintptr_t)SB_LINKED_IMAGE_BASE);
}

uint32_t sb_image_size(void) {
    const uint8_t *base = (const uint8_t *)sb_image_base();
    if (!base || base[0] != 'M' || base[1] != 'Z') return 0;
    uint32_t pe = 0;
    sb_memcpy(&pe, base + 0x3C, 4);
    if (pe > 0x1000u || sb_memcmp(base + pe, "PE\0\0", 4) != 0) return 0;
    uint32_t size = 0;
    sb_memcpy(&size, base + pe + 24 + 56, 4); /* OptionalHeader.SizeOfImage */
    return size;
}

int sb_is_wotblitz_process(char *client_dir_out, size_t dir_cap) {
    char path[512];
    DWORD len = GetModuleFileNameA(NULL, path, (DWORD)(sizeof(path) - 1));
    if (!len || len >= sizeof(path)) return 0;
    path[len] = '\0';

    /* Find last path separator */
    int last_sep = -1;
    for (DWORD i = 0; i < len; i++) {
        if (path[i] == '\\' || path[i] == '/') last_sep = (int)i;
    }
    const char *exe = path + (last_sep + 1);
    const char *want = "wotblitz.exe";
    for (size_t i = 0;; i++) {
        if (sb_tolower(exe[i]) != want[i]) return 0;
        if (!want[i]) break;
    }
    if (client_dir_out && dir_cap > 0) {
        size_t dlen = last_sep > 0 ? (size_t)last_sep : 0;
        if (dlen >= dir_cap) dlen = dir_cap - 1;
        sb_memcpy(client_dir_out, path, dlen);
        client_dir_out[dlen] = '\0';
    }
    return 1;
}

int sb_verify_bytes(uint32_t rva, const void *expected, size_t len) {
    uint32_t size = sb_image_size();
    if (rva >= size || len > size - rva) return 0;
    uintptr_t addr = sb_image_base() + (uintptr_t)rva;
    return sb_memcmp((const void *)addr, expected, len) == 0;
}

int sb_verify_jumps(const SbJumpHook *hooks, size_t count) {
    for (size_t i = 0; i < count; ++i) {
        const SbJumpHook *site = &hooks[i];
        if (site->site_len < 5 || site->site_len > 32 ||
            !sb_verify_bytes(site->va - SB_LINKED_IMAGE_BASE, site->before, site->site_len)) {
            sb_log_kv_hex("[patcher] inline hook mismatch at VA=", site->va);
            return 0;
        }
    }
    return 1;
}

int sb_patch_bytes(uint32_t rva, const void *data, size_t len) {
    void *addr = (void *)(sb_image_base() + (uintptr_t)rva);
    DWORD old_prot = 0;
    if (!VirtualProtect(addr, len, PAGE_EXECUTE_READWRITE, &old_prot)) {
        return 0;
    }
    sb_memcpy(addr, data, len);
    FlushInstructionCache(GetCurrentProcess(), addr, len);
    DWORD dummy = 0;
    VirtualProtect(addr, len, old_prot, &dummy);
    return 1;
}

int sb_patch_u32(uint32_t rva, uint32_t value) {
    return sb_patch_bytes(rva, &value, 4);
}

int sb_hook_call(uint32_t call_rva, const void *target_fn) {
    uintptr_t site = sb_image_base() + (uintptr_t)call_rva;
    uint8_t insn[5];
    int32_t rel = (int32_t)((uintptr_t)target_fn - (site + 5u));
    insn[0] = 0xE8u;
    sb_memcpy(insn + 1, &rel, 4);
    return sb_patch_bytes(call_rva, insn, 5);
}

int sb_hook_jmp(uint32_t jmp_rva, const void *target_fn, size_t site_len) {
    if (site_len < 5 || site_len > 32) return 0;
    uintptr_t site = sb_image_base() + (uintptr_t)jmp_rva;
    uint8_t insn[32];
    int32_t rel = (int32_t)((uintptr_t)target_fn - (site + 5u));
    insn[0] = 0xE9u;
    sb_memcpy(insn + 1, &rel, 4);
    for (size_t i = 5; i < site_len; i++) insn[i] = 0x90u;
    return sb_patch_bytes(jmp_rva, insn, site_len);
}

int sb_hook_vtable(void *com_obj, uint32_t slot, void *new_fn, void **orig_out) {
    if (!com_obj || !new_fn) return 0;
    void **vtbl = com_vtbl(com_obj);
    if (!vtbl) return 0;
    void **entry = &vtbl[slot];
    if (*entry == new_fn) return 1;
    DWORD old_prot = 0;
    if (!VirtualProtect(entry, sizeof(void *), PAGE_EXECUTE_READWRITE, &old_prot)) {
        return 0;
    }
    if (orig_out && !*orig_out) {
        *orig_out = *entry;
    }
    *entry = new_fn;
    DWORD dummy = 0;
    VirtualProtect(entry, sizeof(void *), old_prot, &dummy);
    return 1;
}
