#include "core_patches.h"
#include "log.h"
#include "patcher.h"

extern uint32_t g_sb_game_delta;

#define THISCALL __attribute__((thiscall))
#define FIELD(base, off) (*(const uint32_t *)((uintptr_t)(base) + (off)))

/* Helper: apply a byte patch if memory matches `before` (or already `after`). */
static int patch_checked(uint32_t rva, const void *before, const void *after, size_t len) {
    if (sb_verify_bytes(rva, after, len)) return 1;
    if (before && !sb_verify_bytes(rva, before, len)) return 0;
    return sb_patch_bytes(rva, after, len);
}

/* --------------------------------------------------------------------------
 * 1. TLS: CURLOPT_SSL_VERIFYPEER=1 + CURLOPT_CAINFO="Data/tfs-ca.pem"
 * -------------------------------------------------------------------------- */
static int __cdecl sb_curl_setopt_cainfo(void *handle, int option, void *value) {
    typedef int (__cdecl *SetOptFn)(void *, int, ...);
    SetOptFn setopt = (SetOptFn)(uintptr_t)(0x02398BD0u + g_sb_game_delta);
    int rc = setopt(handle, option, value);
    if (rc == 0) {
        static const char k_ca_bundle[] = "Data/tfs-ca.pem";
        rc = setopt(handle, 10065 /* CURLOPT_CAINFO */, k_ca_bundle);
    }
    return rc;
}

/* --------------------------------------------------------------------------
 * 2. Private Windows profile: GetUserDocumentsPath -> <exe_dir>/../documents/
 * -------------------------------------------------------------------------- */
static void *__cdecl sb_get_user_documents_path(void *out_fp) {
    uint16_t wide[260];
    DWORD len = GetModuleFileNameW(NULL, wide, 260);
    if (len == 0 || len >= 260) {
        return out_fp;
    }
    /* Strip two path components (<exe_dir>\wotblitz.exe -> <lab>\) */
    int sep_count = 2;
    int pos = (int)len;
    while (pos > 0 && sep_count > 0) {
        pos--;
        if (wide[pos] == '\\' || wide[pos] == '/') {
            sep_count--;
        }
    }
    if (sep_count != 0) {
        return out_fp;
    }
    pos++; /* keep trailing separator */
    static const uint16_t k_docs[] = { 'd','o','c','u','m','e','n','t','s','\\', 0 };
    for (int i = 0; k_docs[i] && pos < 259; i++) {
        wide[pos++] = k_docs[i];
    }
    wide[pos] = 0;

    char utf8[1024];
    int n = WideCharToMultiByte(65001u /* CP_UTF8 */, 0x80u /* WC_ERR_INVALID_CHARS */,
                                wide, -1, utf8, (int)sizeof(utf8), NULL, NULL);
    if (n <= 1) {
        return out_fp;
    }
    /* Initialize DAVA::FilePath (same layout as native/windows_profile.S) */
    uint32_t *fp = (uint32_t *)out_fp;
    fp[0] = 0;
    fp[1] = 0;
    fp[2] = 0;
    fp[3] = 0;
    fp[4] = 0;
    fp[5] = 0x0Fu;
    fp[6] = 0xFFFFFFFFu;
    typedef void (THISCALL *InitFilePathFn)(void *, const char *, uint32_t);
    ((InitFilePathFn)(uintptr_t)(0x009C9AB0u + g_sb_game_delta))(out_fp, utf8, (uint32_t)(n - 1));
    return out_fp;
}

/* --------------------------------------------------------------------------
 * 3. Marker ray bypass at RayTestBW (VA 0x07733b2)
 *    Replaces 7 bytes: 72 30 f3 0f 10 55 e8 (jb 0x770684; movss xmm2,[ebp-18h])
 * -------------------------------------------------------------------------- */
extern void sb_marker_ray_stub(void);
__asm__(
    ".text\n"
    ".globl _sb_marker_ray_stub\n"
    "_sb_marker_ray_stub:\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl $0x01e20836, %eax\n"
    "cmpl %eax, 4(%ebx)\n"
    "popl %eax\n"
    "je 1f\n"
    "popfl\n"
    "jb 2f\n"
    "movss -0x18(%ebp), %xmm2\n"
    "pushl $0x007733b9\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl %eax, 8(%esp)\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n"
    "1:\n"
    "popfl\n"
    "2:\n"
    "pushl $0x007733e4\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl %eax, 8(%esp)\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n"
);

/* --------------------------------------------------------------------------
 * 4. Hold-fire at KeyboardMouseInputBattleController::Update (VA 0x1659AD0)
 * -------------------------------------------------------------------------- */
__attribute__((used))
static void __cdecl sb_hold_fire_tick(uint8_t *ctrl) {
    uint32_t d = g_sb_game_delta;
    typedef void *(__cdecl *GetWindowFn)(void);
    typedef void *(__cdecl *GetEngineFn)(void);
    typedef void *(THISCALL *GetUiInputFn)(void *);
    typedef uint32_t *(THISCALL *GetBindingFn)(void *, void *);
    typedef void *(THISCALL *GetEntityFn)(void *);
    typedef uint8_t *(THISCALL *GetKeyStateFn)(void *, uint8_t *, uint32_t);
    typedef uint8_t (THISCALL *IsPumpFn)(void *);
    typedef uint32_t *(THISCALL *GetClipFn)(void *);
    typedef void (THISCALL *PublishFireFn)(void *);

    void *win = ((GetWindowFn)(uintptr_t)(0x00AB4DB0u + d))();
    if (!win || FIELD(win, 0xB0) != 2u || *(const uint8_t *)((uintptr_t)win + 0xA7) == 0) {
        goto inactive;
    }
    void *eng = ((GetEngineFn)(uintptr_t)(0x00AB4A40u + d))();
    if (!eng) goto inactive;
    void *ui_mgr = (void *)FIELD(eng, 0x3C);
    void *ui_in = ui_mgr ? ((GetUiInputFn)(uintptr_t)(0x00BB69D0u + d))(ui_mgr) : NULL;
    if (!ui_in) goto inactive;
    void *kb_handler = (void *)FIELD(ui_in, 0x90);
    if (!kb_handler || FIELD(kb_handler, 0x08) != 0) {
        goto inactive;
    }

    uint32_t action = 0;
    uint32_t *binding = ((GetBindingFn)(uintptr_t)(0x01639920u + d))(ctrl + 0x30, &action);
    uint32_t dev = binding[0];
    uint32_t code = binding[1];
    if (dev == 0x100u || dev == 0x200u) {
        if (code >= 0x10u || ctrl[0x38 + code] == 0) return;
    } else if (dev == 0x400u) {
        void *eng2 = ((GetEngineFn)(uintptr_t)(0x00AB4A40u + d))();
        void *input_dev_mgr = (void *)FIELD(eng2, 0x70);
        typedef void *(THISCALL *GetKbFn)(void *);
        void *kb = ((GetKbFn)FIELD(FIELD(input_dev_mgr, 0), 0x20))(input_dev_mgr);
        if (!kb) return;
        uint8_t state_buf[8] = {0};
        uint8_t *st = ((GetKeyStateFn)(uintptr_t)(0x009244C0u + d))(kb, state_buf, code);
        if (!st || st[0] == 0) return;
    } else {
        return;
    }

    /* Check Avatar gun-ready state (mirrors 0x171cbdd..0x171cc60) */
    void *ctx = (void *)FIELD(ctrl, 0x08);
    if (!ctx) return;
    void *ent = ((GetEntityFn)(uintptr_t)(0x007355C0u + d))(ctx);
    if (!ent) return;
    typedef void *(THISCALL *GetAvatarFn)(void *);
    void *avatar = ((GetAvatarFn)FIELD(FIELD(ent, 0), 0xA0))(ent);
    if (!avatar) return;
    if (*(const uint8_t *)((uintptr_t)avatar + 0x5C2) != 0) return;
    uint32_t reload_state = FIELD(avatar, 0x5C4);
    if (reload_state != 0) {
        if (reload_state == 2u || reload_state == 5u || reload_state == 8u) return;
        void *gun_cfg = (void *)FIELD(avatar, 0x204);
        if (!gun_cfg || !((IsPumpFn)(uintptr_t)(0x009CA300u + d))(gun_cfg)) return;
        uint32_t *clip = ((GetClipFn)(uintptr_t)(0x016111E0u + d))((uint8_t *)avatar + 0x4B4);
        if (!clip || (int32_t)clip[3] <= 0) return;
    }
    void *publisher = (void *)FIELD(ctrl, 0x6C);
    if (publisher) {
        ((PublishFireFn)(uintptr_t)(0x0164DA50u + d))(publisher);
    }
    return;

inactive:
    *(uint32_t *)(ctrl + 0x38) = 0;
    *(uint32_t *)(ctrl + 0x3C) = 0;
    *(uint32_t *)(ctrl + 0x40) = 0;
    *(uint32_t *)(ctrl + 0x44) = 0;
}

extern void sb_hold_fire_stub(void);
__asm__(
    ".text\n"
    ".globl _sb_hold_fire_stub\n"
    "_sb_hold_fire_stub:\n"
    "pushfl\n"
    "pushal\n"
    "pushl %ecx\n"
    "call _sb_hold_fire_tick\n"
    "addl $4, %esp\n"
    "popal\n"
    "popfl\n"
    "pushl %ebp\n"
    "movl %esp, %ebp\n"
    "subl $0x18, %esp\n"
    "pushl $0x01659ad6\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl %eax, 8(%esp)\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n"
);

/* --------------------------------------------------------------------------
 * 5. Replay controls: rewind (-10s), speed (1/16..8x), seek speed reset
 * -------------------------------------------------------------------------- */
static void THISCALL sb_replay_rewind(void *screen) {
    if (!screen) return;
    void *ctrl = (void *)FIELD(screen, 0x120);
    if (!ctrl) return;
    void *player = (void *)FIELD(ctrl, 0x1B0);
    if (!player) return;
    typedef void (THISCALL *SeekFn)(void *, float);
    ((SeekFn)(uintptr_t)(0x013E8C60u + g_sb_game_delta))(player, -10.0f);
}

static void THISCALL sb_replay_speed(void *screen, const void *any_arg) {
    if (!screen || !any_arg) return;
    uint32_t d = g_sb_game_delta;
    uint32_t float_type = FIELD(0x04728718u + d, 0);
    if (FIELD(any_arg, 0) != float_type) return;
    typedef const uint32_t *(THISCALL *GetFloatFn)(const void *);
    const uint32_t *ptr = ((GetFloatFn)(uintptr_t)(0x0078DFB0u + d))(any_arg);
    if (!ptr) return;
    uint32_t bits = *ptr;
    if (bits < 0x3D800000u /* 1/16 */ || bits > 0x41000000u /* 8.0 */) return;
    void *ctrl = (void *)FIELD(screen, 0x120);
    if (!ctrl) return;
    uint8_t *player = (uint8_t *)FIELD(ctrl, 0x1B0);
    if (!player) return;
    if (player[0x2D] != 0) {
        *(uint32_t *)(player + 0x30) = bits;
    } else {
        *(uint32_t *)(player + 0x14) = bits;
        typedef void (THISCALL *ApplyScaleFn)(void *);
        ((ApplyScaleFn)(uintptr_t)(0x01413D20u + d))(player);
    }
}

extern void sb_replay_seek_reset_stub(void);
__asm__(
    ".text\n"
    ".globl _sb_replay_seek_reset_stub\n"
    "_sb_replay_seek_reset_stub:\n"
    "pushfl\n"
    "cmpb $0, 0x2c(%ebx)\n"
    "movl 0x14(%ebx), %eax\n"
    "je 1f\n"
    "movl $0x3f800000, %eax\n"
    "1:\n"
    "movl %eax, 0x30(%ebx)\n"
    "popfl\n"
    "pushl $0x013e8d25\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl %eax, 8(%esp)\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n"
);

/* MarketData::Subscribe waits for CountryFetched from the platform store.
 * The stand-alone lab has no Steam storefront. Keep the client's own
 * one-shot fallback, but start the first local GGM sync during hangar load.
 * Only the timer argument changes. Authentication, purchase handling and
 * the recurring 120 s catalog / 60 s notification timers stay native. */
static int shorten_market_startup(void) {
    static const uint32_t delay_rva = 0x0113F7A3u;
    static const uint8_t setup[] = {
        0x8d, 0x8b, 0x88, 0x06, 0x00, 0x00, /* first-sync timer */
        0xc6, 0x43, 0x36, 0x01,             /* waiting for country */
        0x6a, 0x00, 0x51, 0xc7, 0x04, 0x24
    };
    static const float original = 30.0f, local = 0.25f;
    if (!sb_verify_bytes(delay_rva - sizeof(setup), setup, sizeof(setup))) return 0;
    return patch_checked(delay_rva, &original, &local, sizeof(local));
}

/* SessionContextImpl skips UpdateNewsUrl() at startup when the platform
 * storefront country flag is not yet set, waiting for a settings-changed
 * signal that never arrives without Steam/storefront.  Allow it to populate
 * newsRssReader from our local /news/<locale>/ endpoint immediately. */
static int enable_news_feed_startup(void) {
    static const uint32_t branch_rva = 0x00E98E01u;
    static const uint8_t before[] = {
        0x84, 0xc0,                         /* test al, al */
        0x74, 0x07,                         /* je +7 (skip UpdateNewsUrl) */
        0x8b, 0xcf,                         /* mov ecx, edi */
        0xe8, 0xd6, 0x56, 0x01, 0x00        /* call SessionContextImpl::UpdateNewsUrl */
    };
    static const uint8_t after[] = {
        0x84, 0xc0,
        0x90, 0x90,                         /* nop; nop */
        0x8b, 0xcf,
        0xe8, 0xd6, 0x56, 0x01, 0x00
    };
    return patch_checked(branch_rva - 2u, before, after, sizeof(before));
}

/* --------------------------------------------------------------------------
 * 6. Bulk container opening (x10 / all remaining when < 10)
 * --------------------------------------------------------------------------
 * ChestUsageContent's extra button triggers OnOpenAllAutoChests, which is
 * otherwise unused for normal containers.  Redirect that callback to set a
 * one-shot flag and invoke the native OnOpenRequested flow, then rewrite the
 * int64 count vector passed to Account::doCmdIntArrStrArr(cmd=126) from 1 to
 * 10 so the server opens up to 10 containers in one native 3D animation. */
static volatile uint32_t g_sb_bulk_open = 0;

static void THISCALL sb_open_chest_single(void *ctrl) {
    g_sb_bulk_open = 0;
    typedef void (THISCALL *OpenFn)(void *);
    ((OpenFn)(uintptr_t)(0x0194D630u + g_sb_game_delta))(ctrl);
}

static void THISCALL sb_open_chest_bulk(void *ctrl) {
    g_sb_bulk_open = 1;
    typedef void (THISCALL *OpenFn)(void *);
    ((OpenFn)(uintptr_t)(0x0194D630u + g_sb_game_delta))(ctrl);
}

typedef struct {
    int64_t *begin;
    int64_t *end;
    int64_t *cap;
} sb_i64_vec_t;

extern void *THISCALL sb_do_cmd_int_arr_str_arr_orig(
    void *account, uint32_t req_id, uint32_t cmd_id,
    sb_i64_vec_t *ints, uint32_t arg4, void *strs, uint32_t arg6);
__asm__(
    ".text\n"
    ".globl _sb_do_cmd_int_arr_str_arr_orig\n"
    "_sb_do_cmd_int_arr_str_arr_orig:\n"
    "pushl %ebp\n"
    "movl %esp, %ebp\n"
    "subl $0x14, %esp\n"
    "pushl $0x0145a8e6\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl %eax, 8(%esp)\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n"
);

static void *THISCALL sb_open_chest_cmd126(
    void *account, uint32_t req_id, uint32_t cmd_id,
    sb_i64_vec_t *ints, uint32_t arg4, void *strs, uint32_t arg6)
{
    int64_t bulk_buf[2] = {10, 0};
    sb_i64_vec_t bulk_vec;
    if (g_sb_bulk_open && cmd_id == 126u && ints) {
        g_sb_bulk_open = 0;
        size_t n = (ints->begin && ints->end > ints->begin)
            ? (size_t)(ints->end - ints->begin) : 0u;
        if (n == 0u) n = 1u;
        if (n > 2u) n = 2u;
        for (size_t i = 1u; i < n; ++i) bulk_buf[i] = ints->begin[i];
        bulk_vec.begin = bulk_buf;
        bulk_vec.end = bulk_buf + n;
        bulk_vec.cap = bulk_buf + n;
        ints = &bulk_vec;
    } else if (cmd_id == 126u) {
        g_sb_bulk_open = 0;
    }
    return sb_do_cmd_int_arr_str_arr_orig(account, req_id, cmd_id, ints, arg4, strs, arg6);
}

static int enable_bulk_chest_open(void) {
    static const uint8_t single_op[] = {0xc7, 0x85, 0xd0, 0xfe, 0xff, 0xff};
    static const uint8_t bulk_op[]   = {0xc7, 0x85, 0x30, 0xfe, 0xff, 0xff};
    static const uint8_t fn_prolog[] = {0x55, 0x8b, 0xec, 0x83, 0xec, 0x14};
    if (!sb_verify_bytes(0x0155DBAAu, single_op, sizeof(single_op))) return 0;
    if (!sb_verify_bytes(0x0155E21Cu, bulk_op, sizeof(bulk_op))) return 0;
    if (!sb_verify_bytes(0x0105A8E0u, fn_prolog, sizeof(fn_prolog))) return 0;
    if (!sb_patch_u32(0x0155DBB0u, (uint32_t)(uintptr_t)&sb_open_chest_single)) return 0;
    if (!sb_patch_u32(0x0155E222u, (uint32_t)(uintptr_t)&sb_open_chest_bulk)) return 0;
    return sb_hook_jmp(0x0105A8E0u, (const void *)&sb_open_chest_cmd126, 6);
}

/* --------------------------------------------------------------------------
 * Master installer
 * -------------------------------------------------------------------------- */
void sb_core_patches_install(void) {
    int ok = 0;

    /* Region picker */
    static const uint8_t picker_b[6] = {0x0f, 0x84, 0x7b, 0x01, 0x00, 0x00};
    static const uint8_t picker_a[6] = {0xe9, 0x7c, 0x01, 0x00, 0x00, 0x90};
    ok += patch_checked(0x10BC998u, picker_b, picker_a, 6);

    if (shorten_market_startup()) ++ok;
    else sb_log_str("[market] Keeping original storefront wait");

    if (enable_news_feed_startup()) ++ok;
    else sb_log_str("[news] Keeping original news feed startup gate");

    /* VehicleUIObjectDamageView timings */
    static const uint8_t t_zero_b[4] = {0xb8, 0x1e, 0x05, 0x3e};
    static const uint8_t t_zero_a[4] = {0x00, 0x00, 0x00, 0x00};
    static const uint8_t t_hold_b[4] = {0x00, 0x00, 0xc0, 0x3f};
    static const uint8_t t_hold_a[4] = {0x00, 0x00, 0x60, 0x40};
    ok += patch_checked(0x18B68BBu, t_zero_b, t_zero_a, 4);
    ok += patch_checked(0x18B68F9u, t_zero_b, t_zero_a, 4);
    ok += patch_checked(0x18B6950u, t_zero_b, t_zero_a, 4);
    ok += patch_checked(0x18B6AC4u, t_hold_b, t_hold_a, 4);
    ok += patch_checked(0x18B6AD6u, t_hold_b, t_hold_a, 4);

    /* Battle statistics HUD */
    static const uint8_t stats_b[2] = {0x72, 0x1a};
    static const uint8_t stats_a[2] = {0x90, 0x90};
    ok += patch_checked(0x19F2202u, stats_b, stats_a, 2);

    /* ATGM autoaim */
    static const uint8_t atgm1_b[6] = {0x0f, 0x85, 0xe1, 0x00, 0x00, 0x00};
    static const uint8_t nop6[6]    = {0x90, 0x90, 0x90, 0x90, 0x90, 0x90};
    static const uint8_t atgm2_b[6] = {0x0f, 0x84, 0x02, 0x01, 0x00, 0x00};
    static const uint8_t atgm2_a[6] = {0xe9, 0x03, 0x01, 0x00, 0x00, 0x90};
    ok += patch_checked(0x1258E5Bu, atgm1_b, nop6, 6);
    ok += patch_checked(0x133CFEAu, atgm2_b, atgm2_a, 6);

    /* Replay timeline */
    static const uint8_t rtl_b[6] = {0x0f, 0x82, 0xfa, 0x00, 0x00, 0x00};
    ok += patch_checked(0x1A262C1u, rtl_b, nop6, 6);

    /* Custom active consumable slot 32 (remove legacy HealingKit HP-gate) */
    static const uint8_t slot32_b[5] = {0x83, 0xf8, 0x20, 0x74, 0x04};
    static const uint8_t slot32_a[5] = {0x83, 0xf8, 0x20, 0x90, 0x90};
    static const uint8_t slot32_use_b[6] = {0x0f, 0x85, 0x38, 0x02, 0x00, 0x00};
    static const uint8_t slot32_use_a[6] = {0xe9, 0x39, 0x02, 0x00, 0x00, 0x90};
    ok += patch_checked(0x00440205u, slot32_b, slot32_a, 5);
    ok += patch_checked(0x00440230u, slot32_b, slot32_a, 5);
    ok += patch_checked(0x012FD17Cu, slot32_use_b, slot32_use_a, 6);

    /* TLS VERIFYPEER=1 + CAINFO hooks */
    static const uint8_t tls_b[4] = {0x6a, 0x00, 0x6a, 0x40};
    static const uint8_t tls_a[4] = {0x6a, 0x01, 0x6a, 0x40};
    ok += patch_checked(0x0FBA8F0u, tls_b, tls_a, 4);
    ok += patch_checked(0x04F41BEu, tls_b, tls_a, 4);
    ok += sb_hook_call(0x0FBA909u, (const void *)&sb_curl_setopt_cainfo);
    ok += sb_hook_call(0x04F41C3u, (const void *)&sb_curl_setopt_cainfo);

    /* Private Windows documents path */
    ok += sb_hook_jmp(0x05C1BB0u, (const void *)&sb_get_user_documents_path, 5);

    /* Marker ray + Hold-fire */
    ok += sb_hook_jmp(0x03733B2u, (const void *)&sb_marker_ray_stub, 7);
    ok += sb_hook_jmp(0x1259AD0u, (const void *)&sb_hold_fire_stub, 6);

    /* Replay rewind/speed/seek-reset */
    ok += sb_patch_u32(0x1A18E7Bu, (uint32_t)(uintptr_t)&sb_replay_rewind);
    ok += sb_patch_u32(0x1A18D69u, (uint32_t)(uintptr_t)&sb_replay_speed);
    ok += sb_hook_jmp(0x0FE8D1Fu, (const void *)&sb_replay_seek_reset_stub, 6);

    /* Bulk container opening (x10 / all) */
    if (enable_bulk_chest_open()) ++ok;
    else sb_log_str("[chests] Keeping original single-container open flow");

    sb_log_kv_int("[core_patches] Applied core runtime patches=", ok);
}
