/* Execute the production i386 code without a game, Wine, a display or libc.
 * Bind the three COFF names used in the inline assembly to their ELF names. */
#include "fps_unlock.c"
#include "dx11_hook.c"
__asm__(".set _sb_fps_map_enum, sb_fps_map_enum\n"
        ".set _g_sb_game_delta, g_sb_game_delta\n"
        ".set sb_fps_switch_stub, _sb_fps_switch_stub\n");

static void finish(int code) {
    __asm__ volatile ("int $0x80" :: "a"(1), "b"(code));
    __builtin_unreachable();
}
#define CHECK(expr) do { if (!(expr)) finish(__LINE__); } while (0)

uint32_t g_sb_game_delta = 0x10000000u;
void sb_log_str(const char *msg) { (void)msg; }
void sb_log_kv_hex(const char *key, uint32_t v) { (void)key; (void)v; }
void sb_log_kv_int(const char *key, int32_t v) { (void)key; (void)v; }
void *memcpy(void *dst, const void *src, size_t n) { sb_memcpy(dst, src, n); return dst; }

static DWORD ms;
static int64_t ticks;
static int calls, fail_qpc, frozen, periods, sleeps;
DWORD STDCALL GetTickCount(void) { return ms; }
static BOOL STDCALL counter(int64_t *value) {
    if (++calls == fail_qpc) return 0;
    if (!frozen) ticks += 100;
    *value = ticks;
    return 1;
}
static void STDCALL sleep_ms(DWORD duration) {
    CHECK(duration == 1);
    ++sleeps;
    ms += duration;
    if (!frozen) ticks += 10000;
}
static UINT STDCALL begin_period(UINT n) { CHECK(n == 1 && !periods); ++periods; return 0; }
static UINT STDCALL end_period(UINT n) { CHECK(n == 1 && periods); --periods; return 0; }
HMODULE STDCALL GetModuleHandleA(LPCSTR name) { (void)name; return NULL; }
void *STDCALL GetProcAddress(HMODULE mod, LPCSTR name) { (void)mod; (void)name; return NULL; }

static int mismatch, checked, writes, fail_write, installed;
static struct { uint32_t rva; size_t len; uint8_t bytes[16]; } saved[9];
int sb_verify_bytes(uint32_t rva, const void *data, size_t len) {
    CHECK(checked < 9 && len <= 16 && !writes);
    if (rva == SB_FPS_REG_ENUM_RVA) {
        const uint8_t relocated[] = {0x68, 0x30, 0x31, 0x7a, 0x13};
        CHECK(len == sizeof(relocated) && !sb_memcmp(data, relocated, len));
    }
    saved[checked].rva = rva;
    saved[checked].len = len;
    sb_memcpy(saved[checked].bytes, data, len);
    return ++checked != mismatch;
}
int sb_patch_bytes(uint32_t rva, const void *data, size_t len) {
    CHECK(checked == 9);
    if (fail_write && writes >= fail_write) {
        /* Every successful write must be undone in reverse order. */
        int index = 3 + --installed;
        CHECK(installed >= 0 && saved[index].rva == rva && saved[index].len == len);
        CHECK(!sb_memcmp(saved[index].bytes, data, len));
    } else {
        CHECK(saved[3 + writes].rva == rva && saved[3 + writes].len == len);
        CHECK((rva == SB_FPS_REG_ENUM_RVA) == (writes == 5));
        if (++writes == fail_write) return 0;
        ++installed;
    }
    return 1;
}
int sb_hook_call(uint32_t rva, const void *fn) { return sb_patch_bytes(rva, fn, 5); }
int sb_hook_jmp(uint32_t rva, const void *fn, size_t len) { return sb_patch_bytes(rva, fn, len); }

static int registered;
static void add_enum(int i, const char *name) {
    static const char *names[] = {"30", "60", "120", "144", "165", "180", "240", "360", "MAX"};
    CHECK(i == registered++ && i < 9 && !sb_memcmp(name, names[i], sb_strlen(names[i]) + 1));
}
static uint8_t stock(void) { return 1; }

/* Fake DXGI calls, real hook and pacing state. */
static UINT sync_interval, present_flags, hud_calls;
static HRESULT present_result;
void sb_shader_pack_on_resize(void) {}
void sb_flight_hud_on_resize(void) {}
void sb_flight_hud_render(void *ctx, void *chain, UINT w, UINT h) { ++hud_calls; }
void sb_shader_pack_apply(void *chain, void *rtv, void *tex, int pre) {}
void sb_shader_pack_capture_depth(void *ctx, void *tex, UINT fmt) {}
void sb_shader_pack_end_frame(void) {}
int sb_shader_pack_consume_trace_request(void) { return 0; }
int sb_hook_vtable(void *obj, uint32_t slot, void *fn, void **orig) { return 1; }
static HRESULT STDCALL get_buffer(void *self, UINT index, const GUID *iid, void **out) { return E_FAIL; }
static HRESULT STDCALL present(void *self, UINT sync, UINT flags) {
    sync_interval = sync;
    present_flags = flags;
    return present_result;
}
static HRESULT STDCALL resize(void *s, UINT n, UINT w, UINT h, UINT fmt, UINT flags) { return E_FAIL; }
static HRESULT STDCALL create_failure(void *factory, void *dev, void *desc, void **out) { return E_FAIL; }
static HRESULT STDCALL hwnd_failure(void *f, void *d, HWND h, const void *desc,
                                    const void *fs, void *restrict_out, void **out) { return E_FAIL; }
static void check_dxgi(void) {
    static void *table[10] = { [9] = get_buffer };
    void **first = table, **other = table;
    g_orig_present = present;
    g_orig_resize = resize;
    g_orig_create_sc = create_failure;
    g_orig_create_sc_hwnd = hwnd_failure;
    hook_swapchain(&first);
    CHECK(hook_present(&other, 2, 0) == S_OK && sync_interval == 2 && !hud_calls && sb_fps_should_sleep() && !periods);
    CHECK(hook_present(&first, 1, 0) == S_OK && sync_interval == 1 && hud_calls == 1 && !sb_fps_should_sleep() && periods);
    CHECK(hook_present(&first, 0, SB_PRESENT_TEST) == S_OK && present_flags == SB_PRESENT_TEST);
    CHECK(hud_calls == 1 && sb_fps_should_sleep() && !periods);
    CHECK(hook_present(&first, 0, 0) == S_OK && !sb_fps_should_sleep() && periods);
    CHECK(hook_resize(&first, 2, 10, 10, 0, 0) == E_FAIL && sb_fps_should_sleep() && !periods);
    CHECK(hook_present(&first, 0, 0) == S_OK && !sb_fps_should_sleep() && periods);
    CHECK(hook_create_sc(NULL, NULL, NULL, NULL) == E_FAIL && sb_fps_should_sleep() && !periods);
    CHECK(hook_present(&other, 0, 0) == S_OK && sb_fps_should_sleep() && !periods);
    CHECK(hook_present(&first, 0, 0) == S_OK && !sb_fps_should_sleep() && periods);
    CHECK(hook_create_sc_hwnd(NULL, NULL, NULL, NULL, NULL, NULL, NULL) == E_FAIL && sb_fps_should_sleep() && !periods);
    CHECK(hook_present(&first, 1, 0) == S_OK && !sb_fps_should_sleep() && periods);
    prepare_swapchain_change(1);
    hook_swapchain(&other);
    CHECK(hook_present(&first, 0, 0) == S_OK && sb_fps_should_sleep() && !periods);
    CHECK(hook_present(&other, 0, 0) == S_OK && !sb_fps_should_sleep() && periods);
    present_result = 0x087a0001;
    CHECK(hook_present(&other, 0, 0) == present_result && sb_fps_should_sleep() && !periods);
}

/* Enter the real jump stub with an enum in EAX, then run its relocated
 * continuation. Both scratch registers and the caller's stack must survive. */
extern int through_switch(int value);
extern void switch_join(void);
__asm__(".text\n"
        "through_switch:\n"
        "pushl %edi\n"
        "movl 8(%esp), %eax\n"
        "movl $0x11223344, %ecx\n"
        "movl $0x55667788, %edx\n"
        "jmp _sb_fps_switch_stub\n"
        "switch_join:\n"
        "xorl %eax, %eax\n"
        "cmpl $0x11223344, %ecx\n"
        "jne 1f\n"
        "cmpl $0x55667788, %edx\n"
        "jne 1f\n"
        "movl %edi, %eax\n"
        "1: popl %edi\n"
        "ret\n");

void _start(void) {
    for (mismatch = 1; mismatch <= 9; ++mismatch) {
        checked = 0;
        sb_fps_unlock_install();
        sb_fps_unlock_on_present(0, S_OK);
        CHECK(!g_installed && !writes && g_active_cap == -1);
    }
    mismatch = 0;
    for (fail_write = 1; fail_write <= 6; ++fail_write) {
        checked = writes = 0;
        sb_fps_unlock_install();
        CHECK(!g_installed && !installed && writes == fail_write);
    }
    fail_write = checked = writes = 0;
    sb_fps_unlock_install();
    sb_fps_unlock_install();
    CHECK(g_installed && installed == 6);
    g_sb_game_delta = (uintptr_t)add_enum - SB_FPS_ADD_ENUM_VA;
    sb_fps_register_enum();
    CHECK(registered == 9);
    g_sb_game_delta = (uintptr_t)stock - SB_FPS_IS_LIMIT_VA;
    sb_fps_unlock_on_present(0, S_OK);
    CHECK(sb_fps_should_sleep() && !g_pacer_inited);
    CHECK(sb_fps_map_enum(-1) == 60 && sb_fps_map_enum(9) == 60);
    sb_fps_unlock_on_present(0, S_OK); /* no QPC */
    CHECK(sb_fps_should_sleep() && !periods);

    g_sb_game_delta = (uintptr_t)switch_join - SB_FPS_SWITCH_JOIN_VA;
    CHECK(through_switch(3) == 60 && g_fps_cap == 144);
    CHECK(through_switch(8) == 60 && g_fps_cap == 0);
    CHECK(through_switch(0) == 30 && g_fps_cap == 30);
    g_sb_game_delta = (uintptr_t)stock - SB_FPS_IS_LIMIT_VA;
    CHECK(udiv64_32(0x123456789abcdef0ULL, 360) == 0x123456789abcdef0ULL / 360);

    g_qpc_freq = 10000000;
    g_qpc = counter;
    g_sleep = sleep_ms;
    g_begin_period = begin_period;
    g_end_period = end_period;
    const int fps[] = {30, 60, 120, 144, 165, 180, 240, 360};
    for (int i = 0; i < 8; ++i) {
        int expected_dava = fps[i] < 60 ? fps[i] : 60;
        CHECK(sb_fps_map_enum(i) == expected_dava && g_fps_cap == fps[i] && sb_fps_should_sleep());
        sb_fps_unlock_on_present(0, S_OK);
        CHECK(!sb_fps_should_sleep() && periods == 1);
        uint64_t frame = (10000000u + fps[i] / 2) / fps[i];
        uint64_t due = g_next_deadline;
        CHECK(due == (uint64_t)ticks + frame);
        sb_fps_unlock_on_present(0, S_OK);
        CHECK(!sb_fps_should_sleep());
        CHECK((uint64_t)ticks >= due && (uint64_t)ticks - due < 100);
        CHECK(g_next_deadline == due + frame);
    }
    CHECK(sleeps > 0);
    ticks += 10000000;
    sb_fps_unlock_on_present(0, S_OK);
    CHECK(!sb_fps_should_sleep());
    CHECK(g_next_deadline == (uint64_t)ticks + 27778);
    int before = calls;
    CHECK(sb_fps_map_enum(8) == 60 && g_fps_cap == 0 && sb_fps_should_sleep());
    ms = 0xfffffff0u;
    sb_fps_unlock_on_present(0, S_OK);
    ms += 30;
    CHECK(!sb_fps_should_sleep() && !periods && calls == before);
    ms += 220;
    CHECK(sb_fps_should_sleep() && !periods);

    sb_fps_map_enum(0);
    const UINT flags[] = {SB_PRESENT_TEST, SB_PRESENT_DO_NOT_WAIT, 0, 0};
    const HRESULT results[] = {S_OK, S_OK, E_FAIL, 0x087a0001}; /* occluded */
    for (int i = 0; i < 4; ++i) {
        sb_fps_unlock_on_present(0, S_OK);
        CHECK(!sb_fps_should_sleep());
        before = calls;
        sb_fps_unlock_on_present(flags[i], results[i]);
        CHECK(sb_fps_should_sleep() && !periods && calls == before && !g_next_deadline);
    }
    sb_fps_unlock_on_present(0, S_OK);
    CHECK(!sb_fps_should_sleep());
    fail_qpc = calls + 1;
    sb_fps_unlock_on_present(0, S_OK);
    CHECK(sb_fps_should_sleep() && !periods);
    sb_fps_unlock_on_present(0, S_OK);
    CHECK(!sb_fps_should_sleep());
    frozen = 1;
    sb_fps_unlock_on_present(0, S_OK);
    CHECK(sb_fps_should_sleep() && !periods);
    frozen = 0;
    sb_fps_unlock_on_present(0, S_OK);
    CHECK(!sb_fps_should_sleep());
    ticks -= 10000;
    sb_fps_unlock_on_present(0, S_OK);
    CHECK(sb_fps_should_sleep() && !periods);
    check_dxgi();
    finish(0);
}

_Static_assert(__LINE__ < 256, "The runner reports the failed line via an 8-bit exit code");
