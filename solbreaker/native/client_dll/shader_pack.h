#ifndef SOLBREAKER_SHADER_PACK_H
#define SOLBREAKER_SHADER_PACK_H

#include "win32_min.h"

void sb_shader_pack_init(const char *client_dir);
void sb_shader_pack_attach_device(void *device, void *context);
void sb_shader_pack_on_resize(void);
void sb_shader_pack_set_depth_reversed(int reversed);
void sb_shader_pack_set_cutscene(float letterbox, float jojo_rush, float impact_flash);
void sb_shader_pack_capture_depth(void *context, void *depth_tex, UINT depth_fmt);
void sb_shader_pack_apply(void *swapchain, void *target_rtv, void *target_tex, int pre_hud);
void sb_shader_pack_end_frame(void);
int  sb_shader_pack_consume_trace_request(void);
int  sb_shader_pack_try_override_ps(void *device, const void *bytecode, size_t len, uint64_t hash, void **out_ps);
void *sb_compile_hlsl_file(const char *path, const char *entry, const char *profile);

#endif
