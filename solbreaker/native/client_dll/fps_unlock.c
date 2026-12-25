#include "fps_unlock.h"
#include "log.h"
#include "patcher.h"

extern uint32_t g_sb_game_delta;

/* 11.22.0.1379_7407169 addresses (ImageBase 0x00400000) */
#define SB_FPS_REG_ENUM_RVA      0x004BDE40u /* GlobalEnumMap<eFPSLimit> static init */
#define SB_FPS_ADD_ENUM_VA       0x008BD970u /* EnumMap<eFPSLimit>::Register(int, const char*) */
#define SB_FPS_VALUE_SUPPORT_RVA 0x024D3EF0u /* ValueSupportT<eFPSLimit> check */
#define SB_FPS_SWITCH_RVA        0x002C2E70u /* GraphicsOptionsApplier::SwitchT<int, eFPSLimit> */
#define SB_FPS_SWITCH_JOIN_VA    0x006C2F84u /* mov [ebp-0x84], edi */
#define SB_FPS_SLEEP_CALL_RVA    0x006BE176u /* call 0xb34710 in Win32Platform::Run */
#define SB_FPS_ANALYTICS_MAP_RVA 0x00F6C51Du /* unordered_map<eFPSLimit,int>::at in GraphicsChangedV2 */
#define SB_FPS_VSYNC_HIDE_RVA    0x018226E4u /* test eax,eax; je +0x18 (hides VSync switch in UI) */
#define SB_FPS_IS_LIMIT_VA       0x00B34710u /* Renderer::IsFPSLimitEnabled() */
#define SB_FPS_ENUM_NAME_VA      0x037A3130u /* HIGHLOW relocation in the first push */

#define SB_FPS_UNCAP_SENTINEL    1000

typedef BOOL (STDCALL *QpcFn)(int64_t *);
typedef void (STDCALL *SleepFn)(DWORD);
typedef BOOL (STDCALL *SwitchToThreadFn)(void);
typedef UINT (STDCALL *TimerPeriodFn)(UINT);

static const struct { const char *name; int cap; } k_limits[] = {
    {"30", 30}, {"60", 60}, {"120", 120}, {"144", 144}, {"165", 165},
    {"180", 180}, {"240", 240}, {"360", 360}, {"MAX", 0}
};
#define SB_FPS_LIMIT_COUNT ((int)(sizeof(k_limits) / sizeof(k_limits[0])))

/* Options and the main loop can run on a different thread from Present.
 * -1 leaves stock timing in control. Only a successful Present publishes
 * the current cap (including 0 for MAX) to the main loop. */
static int g_installed;
static int g_fps_cap = -1;
static int g_active_cap = -1;
static DWORD g_fps_last_present_ms;

/* Private to the game's active DX11 swapchain. */
static int g_pacer_inited = 0;
static QpcFn g_qpc = NULL;
static SleepFn g_sleep = NULL;
static SwitchToThreadFn g_switch_thread = NULL;
static TimerPeriodFn g_begin_period, g_end_period;
static int g_period_active;
static int64_t g_qpc_freq = 0;
static uint64_t g_next_deadline = 0;
static int g_last_cap = -1;

/* Exact unsigned 64-by-32 division without CRT __udivdi3. */
static uint64_t udiv64_32(uint64_t n, uint32_t d) {
    if (d == 0) return 0;
    uint32_t hi = (uint32_t)(n >> 32);
    uint32_t lo = (uint32_t)n;
    uint32_t q_hi = 0, rem = 0, q_lo = 0;
    if (hi >= d) {
        q_hi = hi / d;
        rem = hi % d;
    } else {
        rem = hi;
    }
    __asm__("divl %2"
            : "=a"(q_lo), "=d"(rem)
            : "r"(d), "a"(lo), "d"(rem));
    return ((uint64_t)q_hi << 32) | (uint64_t)q_lo;
}

static void pacer_init_once(void) {
    if (g_pacer_inited) return;
    g_pacer_inited = 1;
    HMODULE k32 = GetModuleHandleA("kernel32.dll");
    if (k32) {
        g_qpc = (QpcFn)GetProcAddress(k32, "QueryPerformanceCounter");
        QpcFn qpf = (QpcFn)GetProcAddress(k32, "QueryPerformanceFrequency");
        g_sleep = (SleepFn)GetProcAddress(k32, "Sleep");
        g_switch_thread = (SwitchToThreadFn)GetProcAddress(k32, "SwitchToThread");
        if (qpf) {
            int64_t f = 0;
            if (qpf(&f) && f > 0) g_qpc_freq = f;
        }
    }
    /* The pinned client already imports winmm. Never load a second module
     * or take an unpaired timer-resolution request. */
    HMODULE winmm = GetModuleHandleA("winmm.dll");
    if (winmm) {
        g_begin_period = (TimerPeriodFn)GetProcAddress(winmm, "timeBeginPeriod");
        g_end_period = (TimerPeriodFn)GetProcAddress(winmm, "timeEndPeriod");
    }
}

/* Replacement for GlobalEnumMap<DAVA::eFPSLimit> static registration (0x008BDE40). */
static void __cdecl sb_fps_register_enum(void) {
    typedef void (__cdecl *AddEnumFn)(int, const char *);
    AddEnumFn add_enum = (AddEnumFn)(uintptr_t)(SB_FPS_ADD_ENUM_VA + g_sb_game_delta);
    for (int i = 0; i < SB_FPS_LIMIT_COUNT; i++) {
        add_enum(i, k_limits[i].name);
    }
    sb_log_str("[fps_unlock] registered 9 eFPSLimit options (30..360, MAX)");
}

/* Maps DAVA::eFPSLimit enum value -> desiredFPS for GraphicsOptionsApplier.
 * Never returns 0 because 0x00EDA8B8 divides a float by GetDesiredFPS(). */
__attribute__((used))
static int __cdecl sb_fps_map_enum(int enum_val) {
    int cap = enum_val >= 0 && enum_val < SB_FPS_LIMIT_COUNT ? k_limits[enum_val].cap : 60;
    __atomic_store_n(&g_fps_cap, cap, __ATOMIC_RELEASE);
    sb_log_kv_int("[fps_unlock] selected target FPS=", cap);
    return (cap > 0) ? cap : SB_FPS_UNCAP_SENTINEL;
}

extern void sb_fps_switch_stub(void);
__asm__(
    ".text\n"
    ".globl _sb_fps_switch_stub\n"
    "_sb_fps_switch_stub:\n"
    "pushl %ecx\n"
    "pushl %edx\n"
    "pushl %eax\n"
    "call _sb_fps_map_enum\n"
    "addl $4, %esp\n"
    "popl %edx\n"
    "popl %ecx\n"
    "movl %eax, %edi\n"
    "pushl $0x006C2F84\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl %eax, 8(%esp)\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n"
);

/* Replaces call to Renderer::IsFPSLimitEnabled() at Win32Platform::Run (0x00ABE176).
 * Returns 0 when our DX11 Present pacer is actively ticking, bypassing DAVA's
 * coarse Sleep(max(1, 1000/fps - elapsed)). Falls back to stock when minimized. */
static uint8_t __cdecl sb_fps_should_sleep(void) {
    int active = __atomic_load_n(&g_active_cap, __ATOMIC_ACQUIRE);
    if (active >= 0 && active == __atomic_load_n(&g_fps_cap, __ATOMIC_ACQUIRE)) {
        DWORD last = __atomic_load_n(&g_fps_last_present_ms, __ATOMIC_RELAXED);
        if (GetTickCount() - last < 250u) return 0u;
    }
    typedef uint8_t (__cdecl *IsLimitFn)(void);
    return ((IsLimitFn)(uintptr_t)(SB_FPS_IS_LIMIT_VA + g_sb_game_delta))();
}

void sb_fps_unlock_reset(void) {
    __atomic_store_n(&g_active_cap, -1, __ATOMIC_RELEASE);
    g_next_deadline = 0;
    g_last_cap = -1;
    if (g_period_active) {
        g_end_period(1u);
        g_period_active = 0;
    }
}

static int pace_frame(int cap) {
    pacer_init_once();
    if (!g_qpc || !g_sleep || g_qpc_freq < cap) return 0;
    int64_t counter;
    if (!g_qpc(&counter) || counter < 0) return 0;
    uint64_t now = (uint64_t)counter;
    uint64_t freq = (uint64_t)g_qpc_freq;
    uint64_t step = udiv64_32(freq + (uint32_t)cap / 2u, (uint32_t)cap);
    if (!g_period_active && g_begin_period && g_end_period) {
        g_period_active = g_begin_period(1u) == 0;
    }
    /* Drop accumulated debt after a stall. A discontinuity must never
     * request a wait longer than a frame, even if a clock moves backwards. */
    if (!g_next_deadline || now >= g_next_deadline + step) {
        g_next_deadline = now + step;
        return 1;
    }
    if (g_next_deadline > now + step) return 0;
    uint64_t margin = udiv64_32(freq, 500u);
    DWORD started = GetTickCount();
    unsigned polls = 0;
    while (now < g_next_deadline) {
        uint64_t remain = g_next_deadline - now;
        if (remain > margin) {
            g_sleep(1u);
        } else if (g_switch_thread && remain > (margin >> 3)) {
            g_switch_thread();
        } else {
            __asm__ __volatile__("pause");
        }
        /* The slowest selectable frame is 33.4 ms. Bound even a stalled
         * QPC (or two broken clocks), and abort promptly on a rate change. */
        ++polls;
        if (!g_qpc(&counter) || counter < 0 || (uint64_t)counter < now ||
            __atomic_load_n(&g_fps_cap, __ATOMIC_ACQUIRE) != cap ||
            polls >= 500000u || ((remain > margin || !(polls & 127u)) &&
                                 GetTickCount() - started > 70u)) return 0;
        now = (uint64_t)counter;
    }
    g_next_deadline += step;
    if (g_next_deadline <= now) g_next_deadline = now + step;
    return 1;
}

void sb_fps_unlock_on_present(UINT flags, HRESULT result) {
    if (!g_installed) return;
    int cap = __atomic_load_n(&g_fps_cap, __ATOMIC_ACQUIRE);
    /* DXGI_STATUS_OCCLUDED is positive, so SUCCEEDED is insufficient.
     * No known option, no working counter, or no real frame: let DAVA wait. */
    if (result != S_OK || (flags & (SB_PRESENT_TEST | SB_PRESENT_DO_NOT_WAIT)) || cap < 0) {
        sb_fps_unlock_reset();
        return;
    }
    if (cap != g_last_cap) {
        sb_fps_unlock_reset();
        g_last_cap = cap;
    }
    if (cap > 0 && !pace_frame(cap)) {
        sb_fps_unlock_reset();
        return;
    }
    __atomic_store_n(&g_fps_last_present_ms, GetTickCount(), __ATOMIC_RELAXED);
    __atomic_store_n(&g_active_cap, cap, __ATOMIC_RELEASE);
}

void sb_fps_unlock_install(void) {
    if (g_installed) return;
    uint8_t k_reg_before[5] = { 0x68, 0, 0, 0, 0 };
    uint32_t first_name = SB_FPS_ENUM_NAME_VA + g_sb_game_delta;
    sb_memcpy(k_reg_before + 1, &first_name, sizeof(first_name));
    static const uint8_t k_add_call[] = { 0x6A, 0x00, 0xE8, 0x24, 0xFB, 0xFF, 0xFF };
    static const uint8_t k_join[] = { 0x89, 0xBD, 0x7C, 0xFF, 0xFF, 0xFF };
    static const uint8_t k_limit_end[] = { 0xD1, 0xE8, 0x24, 0x01, 0xC3 };
    static const uint8_t k_sup_before[6] = { 0x55, 0x8B, 0xEC, 0x8B, 0x45, 0x08 };
    static const uint8_t k_sup_after[6]  = { 0xB8, 0x02, 0x00, 0x00, 0x00, 0xC3 };
    static const uint8_t k_sw_before[12] = {
        0x85, 0xC0, 0x75, 0x08, 0x8D, 0x78, 0x1E, 0xE9, 0x08, 0x01, 0x00, 0x00
    };
    static const uint8_t k_slp_before[5] = { 0xE8, 0x95, 0x65, 0x07, 0x00 };
    static const uint8_t k_ana_before[11] = {
        0x85, 0xC9, 0x0F, 0x84, 0x7C, 0x06, 0x00, 0x00, 0x8B, 0x49, 0x0C
    };
    /* test ecx,ecx; je +5; mov ecx,[ecx+0xc]; jmp +2; mov cl,2 (fallback when > 120) */
    static const uint8_t k_ana_after[11] = {
        0x85, 0xC9, 0x74, 0x05, 0x8B, 0x49, 0x0C, 0xEB, 0x02, 0xB1, 0x02
    };
    static const uint8_t k_vsync_before[4] = { 0x85, 0xC0, 0x74, 0x18 };
    static const uint8_t k_vsync_after[4]  = { 0x85, 0xC0, 0xEB, 0x18 };

    /* Verify every site before the first write. The enum is the last
     * patch so no extra settings are exposed without all dependencies. */
    const struct { uint32_t rva; const uint8_t *before, *after; size_t len; } sites[] = {
        {SB_FPS_ANALYTICS_MAP_RVA, k_ana_before, k_ana_after, sizeof(k_ana_before)},
        {SB_FPS_VALUE_SUPPORT_RVA, k_sup_before, k_sup_after, sizeof(k_sup_before)},
        {SB_FPS_VSYNC_HIDE_RVA, k_vsync_before, k_vsync_after, sizeof(k_vsync_before)},
        {SB_FPS_SWITCH_RVA, k_sw_before, NULL, sizeof(k_sw_before)},
        {SB_FPS_SLEEP_CALL_RVA, k_slp_before, NULL, sizeof(k_slp_before)},
        {SB_FPS_REG_ENUM_RVA, k_reg_before, NULL, sizeof(k_reg_before)}
    };
    const size_t count = sizeof(sites) / sizeof(sites[0]);
    if (!sb_verify_bytes(SB_FPS_REG_ENUM_RVA + 5, k_add_call, sizeof(k_add_call)) ||
        !sb_verify_bytes(SB_FPS_SWITCH_JOIN_VA - SB_LINKED_IMAGE_BASE, k_join, sizeof(k_join)) ||
        !sb_verify_bytes(SB_FPS_IS_LIMIT_VA - SB_LINKED_IMAGE_BASE + 5, k_limit_end, sizeof(k_limit_end))) {
        sb_log_str("[fps_unlock] call target mismatch - skipped");
        return;
    }
    for (size_t i = 0; i < count; ++i) {
        if (!sb_verify_bytes(sites[i].rva, sites[i].before, sites[i].len)) {
            sb_log_kv_hex("[fps_unlock] signature mismatch at RVA=", sites[i].rva);
            return;
        }
    }
    for (size_t i = 0; i < count; ++i) {
        uint32_t rva = sites[i].rva;
        int ok;
        if (rva == SB_FPS_REG_ENUM_RVA)
            ok = sb_hook_jmp(rva, (const void *)sb_fps_register_enum, sites[i].len);
        else if (rva == SB_FPS_SWITCH_RVA)
            ok = sb_hook_jmp(rva, (const void *)sb_fps_switch_stub, sites[i].len);
        else if (rva == SB_FPS_SLEEP_CALL_RVA)
            ok = sb_hook_call(rva, (const void *)sb_fps_should_sleep);
        else
            ok = sb_patch_bytes(rva, sites[i].after, sites[i].len);
        if (!ok) {
            sb_log_kv_hex("[fps_unlock] write failed at RVA=", rva);
            while (i) {
                --i;
                if (!sb_patch_bytes(sites[i].rva, sites[i].before, sites[i].len))
                    sb_log_kv_hex("[fps_unlock] rollback failed at RVA=", sites[i].rva);
            }
            return;
        }
    }
    g_installed = 1;
    sb_log_str("[fps_unlock] installed=1");
}
