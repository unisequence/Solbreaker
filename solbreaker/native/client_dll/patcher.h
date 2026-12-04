#ifndef SOLBREAKER_PATCHER_H
#define SOLBREAKER_PATCHER_H

#include "win32_min.h"

/* Runtime in-memory patcher foundation for eliminating PE section mutations. */

#define SB_LINKED_IMAGE_BASE 0x00400000u

int sb_is_wotblitz_process(char *client_dir_out, size_t dir_cap);
uintptr_t sb_image_base(void);
uint32_t sb_image_delta(void);
uint32_t sb_image_size(void);

int sb_verify_bytes(uint32_t rva, const void *expected, size_t len);
int sb_patch_bytes(uint32_t rva, const void *data, size_t len);
int sb_patch_u32(uint32_t rva, uint32_t value);
int sb_hook_call(uint32_t call_rva, const void *target_fn);
int sb_hook_jmp(uint32_t jmp_rva, const void *target_fn, size_t site_len);
int sb_hook_vtable(void *com_obj, uint32_t slot, void *new_fn, void **orig_out);

#endif
