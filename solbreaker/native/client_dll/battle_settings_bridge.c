#include "battle_settings_bridge.h"
#include "log.h"
#include "patcher.h"

extern uint32_t g_sb_game_delta;
extern void setup_receive(void *view, uint32_t code, uint32_t value);

#define THISCALL __attribute__((thiscall))
#define FIELD(base, off) (*(const uint32_t *)((uintptr_t)(base) + (off)))

typedef struct {
    uint32_t id;
    const char *key;
} MapKeyEntry;

static const MapKeyEntry k_map_keys[] = {
    { 1,   "#maps:karelia:17_karelia_ka/17_karelia_ka.sc2" },
    { 2,   "#maps:desert_train:02_desert_train_dt/02_desert_train_dt.sc2" },
    { 3,   "#maps:erlenberg:03_erlenberg_er/03_erlenberg_er.sc2" },
    { 4,   "#maps:karieri:23_karieri_kr/23_karieri_kr.sc2" },
    { 5,   "#maps:amigosville:05_amigosville_am/05_amigosville_am.sc2" },
    { 6,   "#maps:rudniki:06_rudniki_rd/06_rudniki_rd.sc2" },
    { 7,   "#maps:medvedkovo:04_medvedkovo_md/04_medvedkovo_md.sc2" },
    { 8,   "#maps:fort:07_fort_ft/07_fort_ft.sc2" },
    { 9,   "#maps:himmelsdorf:19_himmelsdorf_hm/19_himmelsdorf_hm.sc2" },
    { 10,  "#maps:mountain:21_mountain_mnt/21_mountain_mnt.sc2" },
    { 11,  "#maps:savanna:09_savanna_sv/09_savanna_sv.sc2" },
    { 12,  "#maps:plant:11_plant_pn/11_plant_pn.sc2" },
    { 13,  "#maps:idle:08_idle_id/08_idle_id.sc2" },
    { 14,  "#maps:holland:16_holland_hl/16_holland_hl.sc2" },
    { 15,  "#maps:port:14_port_pt/14_port_pt.sc2" },
    { 17,  "#maps:asia:10_asia_as/10_asia_as.sc2" },
    { 19,  "#maps:malinovka:12_malinovka_ma/12_malinovka_ma.sc2" },
    { 20,  "#maps:pliego:13_pliego_pl/13_pliego_pl.sc2" },
    { 21,  "#maps:canal:18_canal_cn/18_canal_cn.sc2" },
    { 22,  "#maps:ordeal:15_ordeal_ord/15_ordeal_ord.sc2" },
    { 23,  "#maps:italy:22_italy_it/22_italy_it.sc2" },
    { 24,  "#maps:lake:20_lake_lk/20_lake_lk.sc2" },
    { 25,  "#maps:milbase:24_milibase_mlb/24_milibase_mlb.sc2" },
    { 26,  "#maps:lagoon:15_lagoon_ln/15_lagoon_ln.sc2" },
    { 27,  "#maps:canyon:25_canyon_ca/25_canyon_ca.sc2" },
    { 30,  "#maps:rock:28_rock_rc/28_rock_rc.sc2" },
    { 31,  "#maps:grossberg:30_grossberg_sh/30_grossberg_sh.sc2" },
    { 35,  "#maps:skit:29_skit_sk/29_skit_sk.sc2" },
    { 38,  "#maps:lumber:31_lumber_lm/31_lumber_lm.sc2" },
    { 39,  "#maps:faust:32_faust_fa_night/32_faust_fa_night.sc2" },
    { 40,  "#maps:forgecity:34_forgecity_fc/34_forgecity_fc.sc2" },
    { 42,  "#maps:neptune:33_neptune_nt/33_neptune_nt.sc2" },
    { 43,  "#maps:rift:35_rift_rt/35_rift_rt.sc2" },
    { 83,  "#maps:erlenberg_old:erlenberg_old/erlenberg_old.sc2" },
    { 85,  "#maps:amigosville_old:amigosville_old/amigosville_old.sc2" },
    { 89,  "#maps:savanna_old:savanna_old/savanna_old.sc2" },
    { 100, "#maps:user_map:06_rudniki_rd/user_map.sc2" },
    { 101, "#maps:rudniki_evening:06_rudniki_rd/rudniki_evening.sc2" },
    { 102, "#maps:rudniki_fog:06_rudniki_rd/rudniki_fog.sc2" },
    { 103, "#maps:amigosville_evening:05_amigosville_am/amigosville_evening.sc2" },
    { 104, "#maps:amigosville_fog:05_amigosville_am/amigosville_fog.sc2" },
    { 105, "#maps:italy_evening:22_italy_it/italy_evening.sc2" },
    { 106, "#maps:italy_fog:22_italy_it/italy_fog.sc2" },
};

/* Helpers matching battle_settings_client.S */
static void bs_str_init(void *dst, const char *s) {
    typedef void (THISCALL *Fn)(void *, const char *);
    ((Fn)(uintptr_t)(0x0069CD90u + g_sb_game_delta))(dst, s);
}

static void bs_str_destroy(void *dst) {
    typedef void (THISCALL *Fn)(void *);
    ((Fn)(uintptr_t)(0x0069CCE0u + g_sb_game_delta))(dst);
}

static void bs_retain(void *obj) {
    if (!obj) return;
    typedef void (THISCALL *Fn)(void *);
    ((Fn)(uintptr_t)(0x00942010u + g_sb_game_delta))(obj);
}

static void bs_release(void *obj) {
    if (!obj) return;
    typedef void (THISCALL *Fn)(void *);
    ((Fn)(uintptr_t)(0x00941A80u + g_sb_game_delta))(obj);
}

static void bs_destroy_view(void *view) {
    if (!view) return;
    typedef void (THISCALL *DtorFn)(void *, uint32_t);
    ((DtorFn)FIELD(FIELD(view, 0), 0))(view, 1u);
}

void bs_set_int(void *view, const char *name, int32_t value) {
    uint32_t d = g_sb_game_delta;
    uint8_t any_buf[20];
    uint8_t str_buf[24];
    typedef void (THISCALL *AnyIntFn)(void *, const int32_t *, uint32_t);
    typedef void (THISCALL *SetParamFn)(void *, const void *, const void *);
    typedef void (THISCALL *AnyDtorFn)(void *);
    ((AnyIntFn)(uintptr_t)(0x006BA6D0u + d))(any_buf, &value, 1u);
    bs_str_init(str_buf, name);
    ((SetParamFn)(uintptr_t)(0x00736850u + d))(view, str_buf, any_buf);
    bs_str_destroy(str_buf);
    ((AnyDtorFn)(uintptr_t)(0x006A5C70u + d))(any_buf + 4);
}

static void bs_set_bool(void *view, const char *name, uint8_t value) {
    uint32_t d = g_sb_game_delta;
    uint8_t any_buf[20];
    uint8_t str_buf[24];
    typedef void (THISCALL *AnyBoolFn)(void *, const uint8_t *, uint32_t);
    typedef void (THISCALL *SetParamFn)(void *, const void *, const void *);
    typedef void (THISCALL *AnyDtorFn)(void *);
    ((AnyBoolFn)(uintptr_t)(0x007190f0u + d))(any_buf, &value, 1u);
    bs_str_init(str_buf, name);
    ((SetParamFn)(uintptr_t)(0x00736850u + d))(view, str_buf, any_buf);
    bs_str_destroy(str_buf);
    ((AnyDtorFn)(uintptr_t)(0x006A5C70u + d))(any_buf + 4);
}

static void bs_settings_get(void *form_ctrl) {
    uint32_t d = g_sb_game_delta;
    typedef void *(THISCALL *GetMgrFn)(void *);
    typedef void *(THISCALL *GetSvcFn)(void *);
    typedef void (THISCALL *SendReqFn)(void *, int32_t, int32_t, int32_t, const void *, const void *, int32_t, int32_t, int32_t);
    void *mgr = ((GetMgrFn)(uintptr_t)(0x00C82690u + d))(form_ctrl);
    void *svc = ((GetSvcFn)FIELD(FIELD(mgr, 0), 0x30))(mgr);
    uint8_t title[24], empty[24];
    bs_str_init(title, "SolbreakerBotV4!");
    bs_str_init(empty, "");
    ((SendReqFn)(uintptr_t)(0x0185df70u + d))(svc, -1, 0, 0x3FF, title, empty, 0, 1, 0);
    bs_str_destroy(title);
    bs_str_destroy(empty);
}

/* Reply handler called for codes 127, 128, and 130..199 */
__attribute__((used))
static void __cdecl bs_handle_reply(uint8_t *ctrl, uint32_t code, uint32_t value) {
    uint32_t d = g_sb_game_delta;
    void *view = (void *)FIELD(ctrl, 0x178);
    if (code >= 130u && code <= 199u) {
        setup_receive(view, code - 130u, value);
        return;
    }
    bs_set_int(view, "localRecipe", (int32_t)value);
    if (code == 128u) {
        bs_set_int(view, "localReturnLevels", 1);
        uint32_t map_id = (value & 0x1FFFFFu) / 10000u;
        if (map_id != 0) {
            for (size_t i = 0; i < sizeof(k_map_keys) / sizeof(k_map_keys[0]); i++) {
                if (k_map_keys[i].id == map_id) {
                    uint8_t str_buf[24];
                    bs_str_init(str_buf, k_map_keys[i].key);
                    typedef void (THISCALL *SetMapFn)(void *, const void *);
                    ((SetMapFn)(uintptr_t)(0x01E677B0u + d))(ctrl + 0x144, str_buf);
                    bs_str_destroy(str_buf);
                    break;
                }
            }
        }
    } else {
        bs_set_bool(view, "localSaved", 1);
    }
}

extern void sb_settings_reply_stub(void);
__asm__(
    ".text\n"
    ".globl _sb_settings_reply_stub\n"
    "_sb_settings_reply_stub:\n"
    "cmpl $127, 12(%ebp)\n"
    "je 1f\n"
    "cmpl $128, 12(%ebp)\n"
    "je 1f\n"
    "cmpl $130, 12(%ebp)\n"
    "jb 2f\n"
    "cmpl $199, 12(%ebp)\n"
    "ja 2f\n"
    "1:\n"
    "pushal\n"
    "pushl 8(%ebp)\n"
    "pushl 12(%ebp)\n"
    "pushl %esi\n"
    "call _bs_handle_reply\n"
    "addl $12, %esp\n"
    "popal\n"
    "pushl $0x01e686cc\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl %eax, 8(%esp)\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n"
    "2:\n"
    "cmpl $15, 12(%ebp)\n"
    "jne 3f\n"
    "pushl $0x01e68617\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl %eax, 8(%esp)\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n"
    "3:\n"
    "pushl $0x01e686ad\n"
    "pushfl\n"
    "pushl %eax\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl %eax, 8(%esp)\n"
    "popl %eax\n"
    "popfl\n"
    "ret\n"
);

/* Standalone battle settings form (replaces 0x1AFC300) */
static void *bs_child(void *parent, const char *name) {
    uint8_t str_buf[24];
    bs_str_init(str_buf, name);
    typedef void *(THISCALL *FindFn)(void *, const void *);
    void *found = ((FindFn)(uintptr_t)(0x00D4A950u + g_sb_game_delta))(parent, str_buf);
    bs_str_destroy(str_buf);
    return found;
}

static void *bs_load_control(void *picker, const char *pkg_path, uint32_t pkg_len, const char *ctrl_name) {
    uint32_t d = g_sb_game_delta;
    uint8_t path_buf[32];
    void *pkg = NULL;
    typedef void (THISCALL *PathInitFn)(void *, const char *, uint32_t);
    typedef void (THISCALL *LoadPkgFn)(void *, void **, const void *);
    typedef void (THISCALL *PathDtorFn)(void *);
    typedef void *(THISCALL *GetCtrlFn)(void *, const void *);

    ((PathInitFn)(uintptr_t)(0x009A3460u + d))(path_buf, pkg_path, pkg_len);
    ((LoadPkgFn)(uintptr_t)(0x00736580u + d))(picker, &pkg, path_buf);
    ((PathDtorFn)(uintptr_t)(0x006AC470u + d))(path_buf);
    if (!pkg) return NULL;

    uint8_t str_buf[24];
    bs_str_init(str_buf, ctrl_name);
    void *ctrl = ((GetCtrlFn)(uintptr_t)(0x00BDCB30u + d))(pkg, str_buf);
    if (ctrl) bs_retain(ctrl);
    bs_str_destroy(str_buf);
    bs_release(pkg);
    return ctrl;
}

static void *THISCALL bs_settings_destroy(uint8_t *self, uint32_t flags) {
    uint32_t d = g_sb_game_delta;
    void *adapter = (void *)FIELD(self, 0x1B8);
    void *screen = (void *)FIELD(self, 0x1BC);
    void *picker_content = (void *)FIELD(self, 0x1C0);
    typedef void *(THISCALL *OrigDtorFn)(void *, uint32_t);
    void *res = ((OrigDtorFn)(uintptr_t)(0x01E57590u + d))(self, flags);
    bs_destroy_view(adapter);
    if (screen) {
        void *parent = (void *)FIELD(screen, 0x38);
        if (parent) {
            typedef void (THISCALL *RemoveFn)(void *, void *);
            ((RemoveFn)FIELD(FIELD(parent, 0), 0x30))(parent, screen);
        }
        bs_release(screen);
    }
    if (picker_content) {
        typedef void (THISCALL *SetVisFn)(void *, uint32_t);
        ((SetVisFn)(uintptr_t)(0x00D66EE0u + d))(picker_content, 1u);
        bs_release(picker_content);
    }
    return res;
}

static void THISCALL sb_settings_open(uint8_t *picker) {
    uint32_t d = g_sb_game_delta;
    bs_retain(picker);
    void *screen = NULL;
    void *adapter = NULL;
    void *header_ctrl = NULL;
    void *right_ctrl = NULL;
    void *form_view = NULL;
    uint8_t *form_ctrl = NULL;

    void *picker_root = (void *)FIELD(picker, 0x110);
    if (!picker_root) goto done;
    void *scroll = bs_child(picker_root, "**/GameTypesScrollView");
    void *picker_content = scroll ? (void *)FIELD(scroll, 0x38) : NULL;
    if (!picker_content) goto done;

    static const char k_screen_pkg[] = "~res:/UI/Screens/Lobby/Training/SolbreakerBattleSettings.yaml";
    static const char k_right_pkg[]  = "~res:/UI/Screens/Lobby/Training/RoomList.yaml";
    screen = bs_load_control(picker, k_screen_pkg, sizeof(k_screen_pkg) - 1, "Screen");
    if (!screen) goto done;
    void *header_ui = bs_child(screen, "Header");
    if (!header_ui) goto done;
    typedef void (__cdecl *MakeHeaderFn)(void **, void *, uint32_t);
    ((MakeHeaderFn)(uintptr_t)(0x019B7300u + d))(&header_ctrl, header_ui, FIELD(picker, 0x120));
    if (!header_ctrl) goto done;

    void *content_ui = bs_child(screen, "Content");
    if (!content_ui) goto done;
    typedef void (__cdecl *MakeAdapterFn)(void **, void **);
    ((MakeAdapterFn)(uintptr_t)(0x01270C20u + d))(&adapter, &content_ui);
    if (!adapter) goto done;

    right_ctrl = bs_load_control(picker, k_right_pkg, sizeof(k_right_pkg) - 1, "HeaderRight");
    if (!right_ctrl) goto done;
    typedef void (__cdecl *MakeFormViewFn)(void **, uint32_t);
    ((MakeFormViewFn)(uintptr_t)(0x01E49DC0u + d))(&form_view, FIELD(picker, 0x120) + 0x14u);
    if (!form_view) goto done;

    typedef void *(__cdecl *NewFn)(uint32_t);
    form_ctrl = (uint8_t *)((NewFn)(uintptr_t)(0x02611D2Eu + d))(0x22Cu);
    if (!form_ctrl) goto done;

    void *moved_view = form_view;
    form_view = NULL;
    typedef void *(THISCALL *FormCtorFn)(void *, void *, void *, void *, void **, void **, uint32_t);
    ((FormCtorFn)(uintptr_t)(0x01E50510u + d))(
        form_ctrl, moved_view, adapter, picker + 0x120, &header_ctrl, &right_ctrl, 0u);

    *(void **)(form_ctrl + 0x1B8) = adapter;
    *(void **)(form_ctrl + 0x1BC) = screen;
    *(void **)(form_ctrl + 0x1C0) = picker_content;
    adapter = NULL;
    screen = NULL;

    /* Copy RTTI + 25 vtable slots into per-instance table and override deleting dtor */
    const uint32_t *orig_vtbl = (const uint32_t *)FIELD(form_ctrl, 0);
    uint32_t *custom_rtti_vtbl = (uint32_t *)(form_ctrl + 0x1C4);
    sb_memcpy(custom_rtti_vtbl, orig_vtbl - 1, 26u * sizeof(uint32_t));
    custom_rtti_vtbl[1] = (uint32_t)(uintptr_t)&bs_settings_destroy;
    *(uint32_t **)form_ctrl = custom_rtti_vtbl + 1;

    bs_retain(picker_content);
    typedef void (THISCALL *SetVisFn)(void *, uint32_t);
    ((SetVisFn)(uintptr_t)(0x00D66EE0u + d))(picker_content, 0u);

    typedef void (THISCALL *AddCtrlFn)(void *, void *);
    ((AddCtrlFn)FIELD(FIELD(picker_root, 0), 0x2C))(picker_root, (void *)FIELD(form_ctrl, 0x1BC));

    bs_retain(form_ctrl);
    typedef void (THISCALL *PushCtrlFn)(void *, void *);
    ((PushCtrlFn)FIELD(FIELD(picker, 0), 0x44))(picker, form_ctrl);
    bs_settings_get(form_ctrl);

done:
    bs_release(form_ctrl);
    bs_destroy_view(form_view);
    bs_release(right_ctrl);
    bs_release(header_ctrl);
    bs_destroy_view(adapter);
    bs_release(screen);
    bs_release(picker);
}

void sb_battle_settings_install(void) {
    int ok = 0;
    ok += sb_hook_jmp(0x1AFC300u - SB_LINKED_IMAGE_BASE, (const void *)&sb_settings_open, 5u);
    ok += sb_hook_jmp(0x1E6860Du - SB_LINKED_IMAGE_BASE, (const void *)&sb_settings_reply_stub, 10u);
    sb_log_kv_int("[battle_settings] Runtime hooks installed=", ok);
}
