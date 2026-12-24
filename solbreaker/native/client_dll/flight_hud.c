#include "flight_hud.h"
#include "log.h"
#include "patcher.h"
#include "symbols.h"

/*
 * Flight HUD with Ka-50 Shkval optics and the A-10A Maverick TV sight.
 * Rendered in DX11 Present directly over the backbuffer when live TFS1FLHT telemetry
 * is arriving from the server. Automatically hidden in hangar and on ground vehicles.
 */

typedef struct {
    float x, y;
    float r, g, b, a;
} HudVertex;

typedef struct {
    float speed_kmh;
    float alt_agl;
    float vspeed_ms;
    float yaw_deg;
    float pitch_deg;
    float roll_deg;
    uint16_t cannon_ammo;
    uint16_t missile_ammo;
    uint16_t rocket_ammo;
    uint16_t seeker_range;
    uint8_t aircraft_flags; /* bit0 plane, bit1 jet, bit2 Maverick, bit3 tracking, bit4 point, bit5 brake */
    uint8_t flags;      /* bit0=hover, bit1=missile, bit2=flare_fire, bit3=flare_cd, bit4=inst, bit5=rocket, bit6=taxi, bit7=engine off */
    uint8_t coll_pct;
    uint8_t cd_tenths;
    DWORD last_tick;
} FlightTelemetry;

typedef struct {
    float yaw_deg;
    float sweep_deg;
    uint16_t range_m;
    uint8_t count;
    uint8_t locked_idx;
    float lock_dist_m;
    float lock_vrad_ms;
    float lock_alt_m;
    uint32_t contacts[12];
    DWORD last_tick;
} RadarTelemetry;

#define FLIGHT_TIMEOUT_MS 650u
static volatile FlightTelemetry g_telem;
static volatile RadarTelemetry g_radar;
static volatile float g_yaw_rate_dps = 0.0f;
static volatile float g_rotor_rpm = 1.0f;
static volatile int g_hud_visible = 1;
static volatile int g_sniper_hud = 0;
static volatile float g_track_x = -1.f, g_track_y = -1.f;

typedef struct {
    uint8_t  charges;
    uint8_t  max_charges;
    uint8_t  flags;      /* bit 0 = ready, bit 1 = bitflip */
    uint8_t  last_event; /* 0=none, 1=base(-50%), 2=deflect, 3=heal, 4=reflect */
    uint32_t cd_ms;
    uint32_t cd_total_ms;
    uint16_t event_val;
    uint16_t event_seq;
    DWORD    flash_tick;
    DWORD    last_tick;
} ApsTelemetry;

static volatile ApsTelemetry g_aps = {0};
static int g_hud_env_override = -2; /* -2=uninit, -1=auto, 0=RU, 1=EN */

static int hud_is_en(void) {
    if (g_hud_env_override == -2) {
        g_hud_env_override = -1;
        typedef DWORD (STDCALL *GetEnvAFn)(const char *, char *, DWORD);
        HMODULE k32 = GetModuleHandleA("kernel32.dll");
        GetEnvAFn get_env = k32 ? (GetEnvAFn)GetProcAddress(k32, "GetEnvironmentVariableA") : NULL;
        if (get_env) {
            char env[16];
            DWORD n = get_env("SOLBREAKER_HUD_LANG", env, (DWORD)sizeof(env));
            if (n > 0 && n < (DWORD)sizeof(env)) {
                if (env[0] == 'e' || env[0] == 'E') g_hud_env_override = 1;
                else if (env[0] == 'r' || env[0] == 'R') g_hud_env_override = 0;
            }
        }
    }
    if (g_hud_env_override >= 0) return g_hud_env_override;

    /* Read live Blitz in-game language from DAVA::LocalizationSystem::Instance()->currentLocale (+0x04) */
    uintptr_t base = sb_image_base();
    uint8_t *loc_sys = *(uint8_t **)(base + (SB_SYM_LOCALIZATION_SYS_PTR - SB_LINKED_IMAGE_BASE));
    if (loc_sys) {
        const uint8_t *s = loc_sys + 4u;
        uint32_t len = *(const uint32_t *)(s + 0x10u);
        uint32_t cap = *(const uint32_t *)(s + 0x14u);
        if (len >= 2u && len <= 16u && cap >= 15u && cap < 256u) {
            const char *cstr = (cap > 15u) ? *(const char *const *)s : (const char *)s;
            if (cstr) {
                char c0 = cstr[0] | 0x20;
                char c1 = cstr[1] | 0x20;
                if ((c0 == 'r' && c1 == 'u') || (c0 == 'u' && c1 == 'k') || (c0 == 'b' && c1 == 'e')) {
                    return 0; /* RU */
                }
                return 1; /* EN for all other in-game languages */
            }
        }
    }

    /* Fallback to Windows UI language if LocalizationSystem is not ready yet */
    typedef uint16_t (STDCALL *GetUILangFn)(void);
    HMODULE k32 = GetModuleHandleA("kernel32.dll");
    GetUILangFn fn = k32 ? (GetUILangFn)GetProcAddress(k32, "GetUserDefaultUILanguage") : NULL;
    if (fn) {
        uint16_t primary = (uint16_t)(fn() & 0x3FFu);
        return (primary == 0x19u || primary == 0x22u || primary == 0x23u) ? 0 : 1;
    }
    return 0;
}

/* DX11 resources */
#define HUD_MAX_VERTS 49152u
static void *g_dev = NULL;
static void *g_vs = NULL;
static void *g_ps = NULL;
static void *g_il = NULL;
static void *g_vb = NULL;
static void *g_cb = NULL;
static void *g_blend = NULL;
static void *g_ds = NULL;
static void *g_rs = NULL;
static void *g_rtv_sc = NULL;
static void *g_bb_rtv = NULL;
static UINT g_rtv_w = 0, g_rtv_h = 0;
static int g_init_tried = 0;
static int g_ready = 0;

static HudVertex g_verts[HUD_MAX_VERTS];
static UINT g_vcount = 0;

typedef struct {
    const char *SemanticName;
    UINT SemanticIndex;
    UINT Format;
    UINT InputSlot;
    UINT AlignedByteOffset;
    UINT InputSlotClass;
    UINT InstanceDataStepRate;
} D3D11_INPUT_ELEMENT_DESC;

typedef HRESULT (STDCALL *D3DCompileFn)(
    const void *src, size_t len, LPCSTR name, const void *defs, void *inc,
    LPCSTR entry, LPCSTR target, UINT f1, UINT f2, void **code, void **err);

static const char k_hud_hlsl[] =
    "cbuffer HudCB : register(b0) { float4 inv_res; };\n"
    "struct VSIn  { float2 pos : POSITION; float4 col : COLOR; };\n"
    "struct VSOut { float4 pos : SV_POSITION; float4 col : COLOR; };\n"
    "VSOut vs_main(VSIn i) {\n"
    "    VSOut o;\n"
    "    o.pos = float4(i.pos.x * inv_res.x * 2.0 - 1.0, 1.0 - i.pos.y * inv_res.y * 2.0, 0.0, 1.0);\n"
    "    o.col = i.col;\n"
    "    return o;\n"
    "}\n"
    "float4 ps_main(VSOut i) : SV_TARGET { return i.col; }\n";

void sb_flight_hud_update(const uint32_t *words) {
    if (!words) return;
    static int logged_rx = 0;
    if (!logged_rx) {
        logged_rx = 1;
        sb_log_str("[flight_hud] received first TFS1FLHT telemetry packet");
    }
    FlightTelemetry t;
    sb_memcpy(&t.speed_kmh, &words[0], 4);
    sb_memcpy(&t.alt_agl,   &words[1], 4);
    sb_memcpy(&t.vspeed_ms, &words[2], 4);
    sb_memcpy(&t.yaw_deg,   &words[3], 4);
    sb_memcpy(&t.pitch_deg, &words[4], 4);
    sb_memcpy(&t.roll_deg,  &words[5], 4);
    t.cannon_ammo  = (uint16_t)(words[6] & 0xFFFFu);
    t.missile_ammo = (uint16_t)((words[6] >> 16) & 0xFFFFu);
    t.flags        = (uint8_t)(words[7] & 0xFFu);
    t.coll_pct     = (uint8_t)((words[7] >> 8) & 0xFFu);
    t.cd_tenths    = (uint8_t)((words[7] >> 16) & 0xFFu);
    t.rocket_ammo  = (uint16_t)(words[8] & 0xFFFFu);
    t.seeker_range = (uint16_t)(words[8] >> 16);
    t.aircraft_flags = (uint8_t)(words[7] >> 24);
    DWORD prev_tick = g_telem.last_tick;
    float prev_yaw  = g_telem.yaw_deg;
    t.last_tick    = GetTickCount();
    if (prev_tick && (t.last_tick - prev_tick) > 0u && (t.last_tick - prev_tick) < 500u) {
        float dy = t.yaw_deg - prev_yaw;
        if (dy > 180.0f) dy -= 360.0f;
        if (dy < -180.0f) dy += 360.0f;
        float dt = (float)(t.last_tick - prev_tick) * 0.001f;
        float inst_rate = dy / dt;
        g_yaw_rate_dps = g_yaw_rate_dps * 0.55f + inst_rate * 0.45f;
    } else {
        g_yaw_rate_dps = 0.0f;
    }
    /* The chassis update can sleep indefinitely on the ground. Advance RPM
     * once per local flight packet, independently of wheel and sound LOD. */
    DWORD elapsed = t.last_tick - prev_tick;
    float rpm = g_rotor_rpm;
    if (t.aircraft_flags & 2u) {
        float target = (t.flags & 128u) ? 0.f : .32f + .0068f * (float)t.coll_pct;
        float step = .00072f * (float)elapsed;
        if (!prev_tick || elapsed > FLIGHT_TIMEOUT_MS || !(g_telem.aircraft_flags & 2u)) rpm = target;
        else if (target > rpm + step) rpm += step;
        else if (target < rpm - step) rpm -= step;
        else rpm = target;
    } else if (!prev_tick || elapsed > FLIGHT_TIMEOUT_MS) {
        rpm = (t.flags & 128u) ? 0.0f : 1.0f;
    } else {
        float dt = (float)elapsed * 0.001f;
        rpm = sb_rotor_step_rpm(rpm, t.flags & 128u, dt);
    }
    g_rotor_rpm = rpm;

    g_telem.speed_kmh    = t.speed_kmh;
    g_telem.alt_agl      = t.alt_agl;
    g_telem.vspeed_ms    = t.vspeed_ms;
    g_telem.yaw_deg      = t.yaw_deg;
    g_telem.pitch_deg    = t.pitch_deg;
    g_telem.roll_deg     = t.roll_deg;
    g_telem.cannon_ammo  = t.cannon_ammo;
    g_telem.missile_ammo = t.missile_ammo;
    g_telem.rocket_ammo  = t.rocket_ammo;
    g_telem.seeker_range = t.seeker_range;
    g_telem.aircraft_flags = t.aircraft_flags;
    g_telem.flags        = t.flags;
    g_telem.coll_pct     = t.coll_pct;
    g_telem.cd_tenths    = t.cd_tenths;
    g_telem.last_tick    = t.last_tick;
}

void sb_radar_hud_update(const uint32_t *words, uint32_t nwords) {
    if (!words || nwords < 6u) return;
    static int s_logged_radar = 0;
    if (!s_logged_radar) {
        s_logged_radar = 1;
        sb_log_str("[flight_hud] received first TFS1RADR radar telemetry packet");
    }
    float yaw_d, sw_d, ldist, lvrad, lalt;
    sb_memcpy(&yaw_d, &words[0], 4);
    sb_memcpy(&sw_d,  &words[1], 4);
    sb_memcpy(&ldist, &words[3], 4);
    sb_memcpy(&lvrad, &words[4], 4);
    sb_memcpy(&lalt,  &words[5], 4);
    g_radar.yaw_deg      = yaw_d;
    g_radar.sweep_deg    = sw_d;
    uint32_t meta        = words[2];
    g_radar.range_m      = (uint16_t)(meta & 0xFFFFu);
    uint8_t cnt          = (uint8_t)((meta >> 16) & 0xFFu);
    if (cnt > 12u) cnt   = 12u;
    if ((uint32_t)cnt > nwords - 6u) cnt = (uint8_t)(nwords - 6u);
    g_radar.count        = cnt;
    g_radar.locked_idx   = (uint8_t)((meta >> 24) & 0xFFu);
    g_radar.lock_dist_m  = ldist;
    g_radar.lock_vrad_ms = lvrad;
    g_radar.lock_alt_m   = lalt;
    for (uint8_t i = 0; i < cnt; i++) {
        g_radar.contacts[i] = words[6u + i];
    }
    g_radar.last_tick = GetTickCount();
}

void sb_flight_hud_set_visible(int visible) {
    g_hud_visible = visible ? 1 : 0;
}

void sb_aps_hud_update(const uint32_t *words) {
    if (!words) return;
    static int s_logged_aps = 0;
    if (!s_logged_aps) {
        s_logged_aps = 1;
        sb_log_str("[flight_hud] received first TFS1APSH APS telemetry packet");
    }
    uint32_t meta = words[0];
    uint32_t cd_ms = words[1];
    uint32_t cd_tot = words[2];
    uint32_t evw = words[3];
    uint16_t ev_val = (uint16_t)(evw & 0xFFFFu);
    uint16_t ev_seq = (uint16_t)((evw >> 16) & 0xFFFFu);
    uint8_t ev_code = (uint8_t)((meta >> 24) & 0xFFu);
    DWORD now = GetTickCount();
    if (ev_seq != 0u && ev_seq != g_aps.event_seq && ev_code != 0u) {
        g_aps.flash_tick = now;
    }
    g_aps.charges     = (uint8_t)(meta & 0xFFu);
    g_aps.max_charges = (uint8_t)((meta >> 8) & 0xFFu);
    g_aps.flags       = (uint8_t)((meta >> 16) & 0xFFu);
    g_aps.last_event  = ev_code;
    g_aps.cd_ms       = cd_ms;
    g_aps.cd_total_ms = cd_tot;
    g_aps.event_val   = ev_val;
    g_aps.event_seq   = ev_seq;
    g_aps.last_tick   = now;
}

void sb_flight_hud_set_sniper(int sniper) {
    g_sniper_hud = sniper ? 1 : 0;
    if (!sniper) g_track_x = g_track_y = -1.f;
}

void sb_flight_hud_track(float x, float y) {
    g_track_x = x;
    g_track_y = y;
}

int sb_flight_hud_is_active(void) {
    DWORD last = g_telem.last_tick;
    return (last && (GetTickCount() - last) <= FLIGHT_TIMEOUT_MS) ? 1 : 0;
}

int sb_flight_hud_is_jet(void) {
    return sb_flight_hud_is_active() && (g_telem.aircraft_flags & 2u);
}

float sb_flight_hud_yaw_rate(void) {
    return sb_flight_hud_is_active() ? g_yaw_rate_dps : 0.0f;
}

float sb_flight_hud_rotor_rpm(void) {
    return g_rotor_rpm;
}

int sb_flight_hud_engine_off(void) {
    return (sb_flight_hud_is_active() && (g_telem.flags & 128u)) ? 1 : 0;
}

int sb_flight_hud_in_seeker(void) {
    return g_sniper_hud && sb_flight_hud_is_jet();
}

void sb_flight_hud_leave_seeker(void) {
    typedef void (STDCALL *KeybdEventFn)(uint8_t, uint8_t, DWORD, uintptr_t);
    HMODULE u32 = GetModuleHandleA("user32.dll");
    KeybdEventFn kb = u32 ? (KeybdEventFn)GetProcAddress(u32, "keybd_event") : NULL;
    if (kb && sb_flight_hud_in_seeker()) {
        kb(0x10u, 0x2au, 0u, 0u);
        kb(0x10u, 0x2au, 0x0002u, 0u);
    }
}

void sb_flight_hud_on_resize(void) {
    if (g_bb_rtv) {
        com_release(g_bb_rtv);
        g_bb_rtv = NULL;
    }
    g_rtv_sc = NULL;
    g_rtv_w = 0;
    g_rtv_h = 0;
}

/* Tiny freestanding trig & math */
static float hud_sqrt(float x) {
    if (x <= 0.0f) return 0.0f;
    float g = x;
    for (int i = 0; i < 8; i++) g = 0.5f * (g + x / g);
    return g;
}

static float hud_sin(float x) {
    const float PI = 3.14159265f;
    const float TWO_PI = 6.28318530f;
    while (x > PI)  x -= TWO_PI;
    while (x < -PI) x += TWO_PI;
    /* Keep the polynomial near zero on both sides of the wrap. */
    if (x > PI * 0.5f) x = PI - x;
    if (x < -PI * 0.5f) x = -PI - x;
    float x2 = x * x;
    return x * (1.0f - x2 * (0.16666667f - x2 * (0.00833333f - x2 * 0.00019841f)));
}

static float hud_cos(float x) {
    return hud_sin(x + 1.57079633f);
}

/* 2D geometry helpers */
static void push_tri(float x0, float y0, float x1, float y1, float x2, float y2,
                     float r, float g, float b, float a) {
    if (g_vcount + 3u > HUD_MAX_VERTS) return;
    HudVertex *v = &g_verts[g_vcount];
    v[0].x = x0; v[0].y = y0; v[0].r = r; v[0].g = g; v[0].b = b; v[0].a = a;
    v[1].x = x1; v[1].y = y1; v[1].r = r; v[1].g = g; v[1].b = b; v[1].a = a;
    v[2].x = x2; v[2].y = y2; v[2].r = r; v[2].g = g; v[2].b = b; v[2].a = a;
    g_vcount += 3u;
}

static void hud_rect(float x, float y, float w, float h, float r, float g, float b, float a) {
    push_tri(x, y, x + w, y, x + w, y + h, r, g, b, a);
    push_tri(x, y, x + w, y + h, x, y + h, r, g, b, a);
}

static void hud_line(float x0, float y0, float x1, float y1, float thick,
                     float r, float g, float b, float a) {
    float dx = x1 - x0, dy = y1 - y0;
    float len = hud_sqrt(dx * dx + dy * dy);
    if (len < 0.01f) return;
    float nx = (-dy / len) * (thick * 0.5f);
    float ny = ( dx / len) * (thick * 0.5f);
    push_tri(x0 + nx, y0 + ny, x1 + nx, y1 + ny, x1 - nx, y1 - ny, r, g, b, a);
    push_tri(x0 + nx, y0 + ny, x1 - nx, y1 - ny, x0 - nx, y0 - ny, r, g, b, a);
}

static void hud_line_shadow(float x0, float y0, float x1, float y1, float thick,
                            float r, float g, float b, float a) {
    hud_line(x0 + 1.0f, y0 + 1.0f, x1 + 1.0f, y1 + 1.0f, thick + 0.6f, 0.0f, 0.0f, 0.0f, a * 0.55f);
    hud_line(x0, y0, x1, y1, thick, r, g, b, a);
}

static void hud_circle(float cx, float cy, float rad, float thick, int segs,
                       float r, float g, float b, float a) {
    const float TWO_PI = 6.28318530f;
    float px = cx + rad, py = cy;
    for (int i = 1; i <= segs; i++) {
        float ang = TWO_PI * (float)i / (float)segs;
        float nx = cx + hud_cos(ang) * rad;
        float ny = cy + hud_sin(ang) * rad;
        hud_line_shadow(px, py, nx, ny, thick, r, g, b, a);
        px = nx; py = ny;
    }
}

/* Compact 5x7 bitmap font (ASCII + Russian uppercase mapped to custom codes 0x80..0x9F) */
typedef struct {
    uint8_t ch;
    uint8_t rows[7];
} Glyph5x7;

/* Cyrillic codepoint shorthands (UTF-8 decoded in hud_text):
 * 0x80=А 0x81=Б 0x82=В 0x83=Г 0x84=Д 0x85=Е 0x86=Ж 0x87=З 0x88=И 0x89=Й
 * 0x8A=К 0x8B=Л 0x8C=М 0x8D=Н 0x8E=О 0x8F=П 0x90=Р 0x91=С 0x92=Т 0x93=У
 * 0x94=Ф 0x95=Х 0x96=Ц 0x97=Ч 0x98=Ш 0x99=Щ 0x9A=Ы 0x9B=Ь 0x9C=Э 0x9D=Ю 0x9E=Я
 */
static const Glyph5x7 k_font[] = {
    {'0', {0x0E,0x11,0x13,0x15,0x19,0x11,0x0E}},
    {'1', {0x04,0x0C,0x04,0x04,0x04,0x04,0x0E}},
    {'2', {0x0E,0x11,0x01,0x02,0x04,0x08,0x1F}},
    {'3', {0x1F,0x02,0x04,0x02,0x01,0x11,0x0E}},
    {'4', {0x02,0x06,0x0A,0x12,0x1F,0x02,0x02}},
    {'5', {0x1F,0x10,0x1E,0x01,0x01,0x11,0x0E}},
    {'6', {0x06,0x08,0x10,0x1E,0x11,0x11,0x0E}},
    {'7', {0x1F,0x01,0x02,0x04,0x08,0x08,0x08}},
    {'8', {0x0E,0x11,0x11,0x0E,0x11,0x11,0x0E}},
    {'9', {0x0E,0x11,0x11,0x0F,0x01,0x02,0x0C}},
    {'A', {0x0E,0x11,0x11,0x1F,0x11,0x11,0x11}},
    {'B', {0x1E,0x11,0x11,0x1E,0x11,0x11,0x1E}},
    {'C', {0x0E,0x11,0x10,0x10,0x10,0x11,0x0E}},
    {'D', {0x1C,0x12,0x11,0x11,0x11,0x12,0x1C}},
    {'E', {0x1F,0x10,0x10,0x1E,0x10,0x10,0x1F}},
    {'F', {0x1F,0x10,0x10,0x1E,0x10,0x10,0x10}},
    {'G', {0x0E,0x11,0x10,0x17,0x11,0x11,0x0E}},
    {'H', {0x11,0x11,0x11,0x1F,0x11,0x11,0x11}},
    {'I', {0x0E,0x04,0x04,0x04,0x04,0x04,0x0E}},
    {'J', {0x07,0x02,0x02,0x02,0x12,0x12,0x0C}},
    {'K', {0x11,0x12,0x14,0x18,0x14,0x12,0x11}},
    {'L', {0x10,0x10,0x10,0x10,0x10,0x10,0x1F}},
    {'M', {0x11,0x1B,0x15,0x15,0x11,0x11,0x11}},
    {'N', {0x11,0x19,0x15,0x13,0x11,0x11,0x11}},
    {'O', {0x0E,0x11,0x11,0x11,0x11,0x11,0x0E}},
    {'P', {0x1E,0x11,0x11,0x1E,0x10,0x10,0x10}},
    {'Q', {0x0E,0x11,0x11,0x11,0x15,0x12,0x0D}},
    {'R', {0x1E,0x11,0x11,0x1E,0x14,0x12,0x11}},
    {'S', {0x0E,0x11,0x10,0x0E,0x01,0x11,0x0E}},
    {'T', {0x1F,0x04,0x04,0x04,0x04,0x04,0x04}},
    {'U', {0x11,0x11,0x11,0x11,0x11,0x11,0x0E}},
    {'V', {0x11,0x11,0x11,0x11,0x11,0x0A,0x04}},
    {'W', {0x11,0x11,0x11,0x15,0x15,0x1B,0x11}},
    {'X', {0x11,0x11,0x0A,0x04,0x0A,0x11,0x11}},
    {'Y', {0x11,0x11,0x0A,0x04,0x04,0x04,0x04}},
    {'Z', {0x1F,0x01,0x02,0x04,0x08,0x10,0x1F}},
    {'-', {0x00,0x00,0x00,0x1F,0x00,0x00,0x00}},
    {'+', {0x00,0x04,0x04,0x1F,0x04,0x04,0x00}},
    {'.', {0x00,0x00,0x00,0x00,0x00,0x0C,0x0C}},
    {'/', {0x01,0x01,0x02,0x04,0x08,0x10,0x10}},
    {'%', {0x19,0x19,0x02,0x04,0x08,0x13,0x13}},
    {'>', {0x10,0x08,0x04,0x02,0x04,0x08,0x10}},
    {'<', {0x02,0x04,0x08,0x10,0x08,0x04,0x02}},
    {':', {0x00,0x0C,0x0C,0x00,0x0C,0x0C,0x00}},
    {'[', {0x0E,0x08,0x08,0x08,0x08,0x08,0x0E}},
    {']', {0x0E,0x02,0x02,0x02,0x02,0x02,0x0E}},
    {'(', {0x04,0x08,0x10,0x10,0x10,0x08,0x04}},
    {')', {0x04,0x02,0x01,0x01,0x01,0x02,0x04}},
    /* Cyrillic */
    {0x80, {0x0E,0x11,0x11,0x1F,0x11,0x11,0x11}}, /* А */
    {0x81, {0x1F,0x10,0x10,0x1E,0x11,0x11,0x1E}}, /* Б */
    {0x82, {0x1E,0x11,0x11,0x1E,0x11,0x11,0x1E}}, /* В */
    {0x83, {0x1F,0x10,0x10,0x10,0x10,0x10,0x10}}, /* Г */
    {0x84, {0x06,0x0A,0x0A,0x0A,0x0A,0x1F,0x11}}, /* Д */
    {0x85, {0x1F,0x10,0x10,0x1E,0x10,0x10,0x1F}}, /* Е */
    {0x87, {0x0E,0x11,0x01,0x06,0x01,0x11,0x0E}}, /* З */
    {0x88, {0x11,0x11,0x13,0x15,0x19,0x11,0x11}}, /* И */
    {0x8A, {0x11,0x12,0x14,0x18,0x14,0x12,0x11}}, /* К */
    {0x8B, {0x07,0x09,0x09,0x09,0x09,0x09,0x11}}, /* Л */
    {0x8C, {0x11,0x1B,0x15,0x15,0x11,0x11,0x11}}, /* М */
    {0x8D, {0x11,0x11,0x11,0x1F,0x11,0x11,0x11}}, /* Н */
    {0x8E, {0x0E,0x11,0x11,0x11,0x11,0x11,0x0E}}, /* О */
    {0x8F, {0x1F,0x11,0x11,0x11,0x11,0x11,0x11}}, /* П */
    {0x90, {0x1E,0x11,0x11,0x1E,0x10,0x10,0x10}}, /* Р */
    {0x91, {0x0E,0x11,0x10,0x10,0x10,0x11,0x0E}}, /* С */
    {0x92, {0x1F,0x04,0x04,0x04,0x04,0x04,0x04}}, /* Т */
    {0x93, {0x11,0x11,0x11,0x0F,0x01,0x02,0x0C}}, /* У */
    {0x95, {0x11,0x11,0x0A,0x04,0x0A,0x11,0x11}}, /* Х */
    {0x96, {0x12,0x12,0x12,0x12,0x12,0x1F,0x01}}, /* Ц */
    {0x97, {0x11,0x11,0x11,0x0F,0x01,0x01,0x01}}, /* Ч */
    {0x98, {0x15,0x15,0x15,0x15,0x15,0x15,0x1F}}, /* Ш */
    {0x9A, {0x11,0x11,0x19,0x15,0x15,0x19,0x19}}, /* Ы */
    {0x9B, {0x10,0x10,0x10,0x1E,0x11,0x11,0x1E}}, /* Ь */
    {0x9E, {0x0F,0x11,0x11,0x0F,0x05,0x09,0x11}}, /* Я */
};

static const uint8_t *find_glyph(uint8_t code) {
    for (size_t i = 0; i < sizeof(k_font) / sizeof(k_font[0]); i++) {
        if (k_font[i].ch == code) return k_font[i].rows;
    }
    return NULL;
}

static uint8_t decode_utf8_char(const char **pp) {
    const uint8_t *p = (const uint8_t *)(*pp);
    uint8_t c = p[0];
    if (c < 0x80) {
        *pp += 1;
        return (c >= 'a' && c <= 'z') ? (uint8_t)(c - 32) : c;
    }
    /* UTF-8 Cyrillic U+0410..U+044F */
    uint32_t cp = 0;
    if ((c & 0xE0) == 0xC0 && p[1]) {
        cp = ((uint32_t)(c & 0x1F) << 6) | (uint32_t)(p[1] & 0x3F);
        *pp += 2;
    } else {
        *pp += 1;
        return ' ';
    }
    if (cp >= 0x0430 && cp <= 0x044F) cp -= 0x20; /* lower -> upper */
    if (cp == 0x0401 || cp == 0x0451) cp = 0x0415; /* Ё -> Е */
    if (cp >= 0x0410 && cp <= 0x042F) {
        static const uint8_t map[32] = {
            0x80,0x81,0x82,0x83,0x84,0x85,0x86,0x87,0x88,0x89,0x8A,0x8B,0x8C,0x8D,0x8E,0x8F,
            0x90,0x91,0x92,0x93,0x94,0x95,0x96,0x97,0x98,0x99,0x9B,0x9A,0x9B,0x9C,0x9D,0x9E,
        };
        return map[cp - 0x0410];
    }
    return ' ';
}

static void hud_text(float x, float y, float scale, const char *s,
                     float r, float g, float b, float a) {
    float cx = x;
    const char *p = s;
    while (*p) {
        uint8_t code = decode_utf8_char(&p);
        if (code != ' ') {
            const uint8_t *rows = find_glyph(code);
            if (rows) {
                for (int ry = 0; ry < 7; ry++) {
                    uint8_t bits = rows[ry];
                    for (int rx = 0; rx < 5; rx++) {
                        if (bits & (0x10 >> rx)) {
                            float px = cx + (float)rx * scale;
                            float py = y + (float)ry * scale;
                            hud_rect(px + 1.0f, py + 1.0f, scale, scale, 0.0f, 0.0f, 0.0f, a * 0.6f);
                            hud_rect(px, py, scale, scale, r, g, b, a);
                        }
                    }
                }
            }
        }
        cx += 6.0f * scale;
    }
}

static char *append_str(char *dst, const char *src) {
    while (*src) *dst++ = *src++;
    *dst = '\0';
    return dst;
}

static char *append_int(char *dst, int val) {
    char tmp[16];
    int n = 0;
    if (val < 0) {
        *dst++ = '-';
        val = -val;
    }
    if (val == 0) {
        *dst++ = '0';
        *dst = '\0';
        return dst;
    }
    while (val > 0 && n < 15) {
        tmp[n++] = (char)('0' + (val % 10));
        val /= 10;
    }
    while (n > 0) *dst++ = tmp[--n];
    *dst = '\0';
    return dst;
}

static char *append_signed_1dec(char *dst, float val) {
    int tenths = (int)(val >= 0.0f ? (val * 10.0f + 0.5f) : (val * 10.0f - 0.5f));
    if (tenths >= 0) {
        *dst++ = '+';
    } else {
        *dst++ = '-';
        tenths = -tenths;
    }
    dst = append_int(dst, tenths / 10);
    *dst++ = '.';
    *dst++ = (char)('0' + (tenths % 10));
    *dst = '\0';
    return dst;
}

/* Lazy DX11 resource initialization */
static int ensure_dx11_resources(void *device) {
    if (g_ready && g_dev == device) return 1;
    if (g_init_tried && g_dev == device) return 0;
    g_init_tried = 1;
    g_dev = device;

    HMODULE mod = GetModuleHandleA("d3dcompiler_47.dll");
    if (!mod) mod = LoadLibraryA("d3dcompiler_47.dll");
    if (!mod) { sb_log_str("[flight_hud] FAIL: d3dcompiler_47.dll not found"); return 0; }
    D3DCompileFn compile = (D3DCompileFn)GetProcAddress(mod, "D3DCompile");
    if (!compile) { sb_log_str("[flight_hud] FAIL: D3DCompile not found"); return 0; }

    void *vs_blob = NULL, *ps_blob = NULL, *err = NULL;
    HRESULT hr = compile(k_hud_hlsl, sb_strlen(k_hud_hlsl), "flight_hud.hlsl",
                         NULL, NULL, "vs_main", "vs_4_0", 0, 0, &vs_blob, &err);
    if (err) com_release(err);
    if (FAILED(hr) || !vs_blob) { sb_log_kv_hex("[flight_hud] FAIL: VS compile hr=", (uint32_t)hr); return 0; }
    err = NULL;
    hr = compile(k_hud_hlsl, sb_strlen(k_hud_hlsl), "flight_hud.hlsl",
                 NULL, NULL, "ps_main", "ps_4_0", 0, 0, &ps_blob, &err);
    if (err) com_release(err);
    if (FAILED(hr) || !ps_blob) { sb_log_kv_hex("[flight_hud] FAIL: PS compile hr=", (uint32_t)hr); com_release(vs_blob); return 0; }

    typedef void *(STDCALL *BlobPtrFn)(void *);
    typedef size_t (STDCALL *BlobSizeFn)(void *);
    const void *vs_code = ((BlobPtrFn)com_vtbl(vs_blob)[3])(vs_blob);
    size_t vs_sz        = ((BlobSizeFn)com_vtbl(vs_blob)[4])(vs_blob);
    const void *ps_code = ((BlobPtrFn)com_vtbl(ps_blob)[3])(ps_blob);
    size_t ps_sz        = ((BlobSizeFn)com_vtbl(ps_blob)[4])(ps_blob);

    /* ID3D11Device vtable slots:
     * 3=CreateBuffer, 11=CreateInputLayout, 12=CreateVertexShader, 15=CreatePixelShader,
     * 20=CreateBlendState, 21=CreateDepthStencilState, 22=CreateRasterizerState
     */
    typedef HRESULT (STDCALL *CreateBufFn)(void *, const D3D11_BUFFER_DESC *, const D3D11_SUBRESOURCE_DATA *, void **);
    typedef HRESULT (STDCALL *CreateILFn)(void *, const D3D11_INPUT_ELEMENT_DESC *, UINT, const void *, size_t, void **);
    typedef HRESULT (STDCALL *CreateVSFn)(void *, const void *, size_t, void *, void **);
    typedef HRESULT (STDCALL *CreatePSFn)(void *, const void *, size_t, void *, void **);
    typedef HRESULT (STDCALL *CreateBlendFn)(void *, const D3D11_BLEND_DESC *, void **);
    typedef HRESULT (STDCALL *CreateDSFn)(void *, const D3D11_DEPTH_STENCIL_DESC *, void **);
    typedef HRESULT (STDCALL *CreateRSFn)(void *, const D3D11_RASTERIZER_DESC *, void **);

    void **vt = com_vtbl(device);
    hr = ((CreateVSFn)vt[12])(device, vs_code, vs_sz, NULL, &g_vs);
    if (SUCCEEDED(hr)) hr = ((CreatePSFn)vt[15])(device, ps_code, ps_sz, NULL, &g_ps);

    D3D11_INPUT_ELEMENT_DESC ied[2];
    sb_zero(ied, sizeof(ied));
    ied[0].SemanticName = "POSITION"; ied[0].Format = 16; /* R32G32_FLOAT */       ied[0].AlignedByteOffset = 0;
    ied[1].SemanticName = "COLOR";    ied[1].Format = 2;  /* R32G32B32A32_FLOAT */ ied[1].AlignedByteOffset = 8;
    if (SUCCEEDED(hr)) hr = ((CreateILFn)vt[11])(device, ied, 2, vs_code, vs_sz, &g_il);

    com_release(vs_blob);
    com_release(ps_blob);
    if (FAILED(hr)) return 0;

    D3D11_BUFFER_DESC vbd;
    sb_zero(&vbd, sizeof(vbd));
    vbd.ByteWidth = HUD_MAX_VERTS * (UINT)sizeof(HudVertex);
    vbd.Usage = D3D11_USAGE_DYNAMIC;
    vbd.BindFlags = D3D11_BIND_VERTEX_BUFFER;
    vbd.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
    if (FAILED(((CreateBufFn)vt[3])(device, &vbd, NULL, &g_vb))) return 0;

    D3D11_BUFFER_DESC cbd;
    sb_zero(&cbd, sizeof(cbd));
    cbd.ByteWidth = 16;
    cbd.Usage = D3D11_USAGE_DYNAMIC;
    cbd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
    cbd.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
    if (FAILED(((CreateBufFn)vt[3])(device, &cbd, NULL, &g_cb))) return 0;

    D3D11_BLEND_DESC bd;
    sb_zero(&bd, sizeof(bd));
    bd.RenderTarget[0].BlendEnable = 1;
    bd.RenderTarget[0].SrcBlend = 5;       /* SRC_ALPHA */
    bd.RenderTarget[0].DestBlend = 6;      /* INV_SRC_ALPHA */
    bd.RenderTarget[0].BlendOp = 1;        /* ADD */
    bd.RenderTarget[0].SrcBlendAlpha = 2;  /* ONE */
    bd.RenderTarget[0].DestBlendAlpha = 6; /* INV_SRC_ALPHA */
    bd.RenderTarget[0].BlendOpAlpha = 1;   /* ADD */
    bd.RenderTarget[0].RenderTargetWriteMask = D3D11_COLOR_WRITE_ENABLE_ALL;
    if (FAILED(((CreateBlendFn)vt[20])(device, &bd, &g_blend))) return 0;

    D3D11_DEPTH_STENCIL_DESC dsd;
    sb_zero(&dsd, sizeof(dsd));
    dsd.DepthEnable = 0;
    dsd.DepthWriteMask = 0;
    dsd.DepthFunc = D3D11_COMPARISON_ALWAYS;
    if (FAILED(((CreateDSFn)vt[21])(device, &dsd, &g_ds))) return 0;

    D3D11_RASTERIZER_DESC rsd;
    sb_zero(&rsd, sizeof(rsd));
    rsd.FillMode = D3D11_FILL_SOLID;
    rsd.CullMode = D3D11_CULL_NONE;
    rsd.DepthClipEnable = 1;
    if (FAILED(((CreateRSFn)vt[22])(device, &rsd, &g_rs))) return 0;

    g_ready = 1;
    sb_log_str("[flight_hud] DX11 WT helicopter HUD initialized");
    return 1;
}

static void build_hud_geometry(const FlightTelemetry *t, float W, float H) {
    g_vcount = 0;
    const float R = 0.28f, G = 1.00f, B = 0.42f, A = 0.90f;       /* WT phosphor green #47FF6B */
    const float YR = 1.00f, YG = 0.85f, YB = 0.25f;               /* Warning / flare yellow */
    const float RR = 1.00f, RG = 0.28f, RB = 0.24f;               /* Sink-rate warning red */
    float min_dim = (W < H) ? W : H;
    float sc = (min_dim >= 900.0f) ? 1.85f : (min_dim >= 620.0f ? 1.45f : 1.15f);
    float cx = W * 0.5f;
    float cy = H * 0.5f;

    /* 1. Top compass tape (live yaw_deg) */
    {
        float comp_y = H * 0.042f;
        float comp_half = min_dim * 0.20f;
        if (comp_half > W * 0.34f) comp_half = W * 0.34f;
        float px_per_deg = comp_half / 20.0f;
        int center_deg = (int)(t->yaw_deg + 0.5f) % 360;
        if (center_deg < 0) center_deg += 360;
        int base5 = (center_deg / 5) * 5;
        for (int off = -25; off <= 25; off += 5) {
            int d = (base5 + off + 360) % 360;
            float diff = (float)d - t->yaw_deg;
            if (diff > 180.0f) diff -= 360.0f;
            if (diff < -180.0f) diff += 360.0f;
            float tx = cx + diff * px_per_deg;
            if (tx < cx - comp_half || tx > cx + comp_half) continue;
            int major = (d % 10 == 0);
            float th = major ? 9.0f : 5.0f;
            hud_line_shadow(tx, comp_y + 12.0f, tx, comp_y + 12.0f + th, 1.5f, R, G, B, A * 0.85f);
            if (major || d == 0 || d == 90 || d == 180 || d == 270) {
                char lbl[8];
                if (d == 0)        append_str(lbl, "N");
                else if (d == 90)  append_str(lbl, "E");
                else if (d == 180) append_str(lbl, "S");
                else if (d == 270) append_str(lbl, "W");
                else               append_int(lbl, d);
                float lw = (float)sb_strlen(lbl) * 6.0f * (sc * 0.85f);
                hud_text(tx - lw * 0.5f, comp_y - 4.0f, sc * 0.85f, lbl, R, G, B, A);
            }
        }
        /* Center caret ^ */
        hud_line_shadow(cx - 5.0f, comp_y + 28.0f, cx, comp_y + 22.0f, 1.6f, R, G, B, A);
        hud_line_shadow(cx + 5.0f, comp_y + 28.0f, cx, comp_y + 22.0f, 1.6f, R, G, B, A);
    }

    /* 2. Left telemetry & weapons block (compact around center, fits both 16:9 and 9:16 TikTok crop) */
    {
        float lx = cx - min_dim * ((t->aircraft_flags & 1u) ? .45f : (g_sniper_hud ? 0.34f : 0.42f));
        if (lx < W * 0.03f) lx = W * 0.03f;
        float ly = g_sniper_hud ? (H * 0.43f) : (H * 0.39f);
        float lh = 11.0f * sc;
        char buf[64], *p;

        int hover = (t->flags & 1) != 0;
        int missile_sel = (t->flags & 2) != 0;
        int flare_fire = (t->flags & 4) != 0;
        int flare_cd = (t->flags & 8) != 0;
        int inst_on = (t->flags & 16) != 0;
        int rocket_sel = (t->flags & 32) != 0;
        int taxi_mode = (t->flags & 64) != 0;
        int engine_off = (t->flags & 128) != 0;
        int cannon_sel = (!missile_sel && !rocket_sel);

        int en = hud_is_en();

        /* Collective / mode */
        int plane = (t->aircraft_flags & 1u) != 0;
        if (plane) {
            int rows = 3 + (cannon_sel || t->cannon_ammo) + (missile_sel || t->missile_ammo)
                       + (rocket_sel || t->rocket_ammo) + engine_off
                       + ((t->aircraft_flags & 64u) || (!engine_off && inst_on && t->alt_agl < 10.f));
            hud_rect(lx - 4.f*sc, ly - 3.f*sc, 119.f*sc, rows*lh + 6.f*sc, .01f, .04f, .03f, .54f);
        }
        p = append_str(buf, plane ? (en ? "THR   " : "ТЯГА  ") : (en ? "COL   " : "РШГ   "));
        p = append_int(p, (int)t->coll_pct);
        p = append_str(p, engine_off ? (en ? "%  OFF" : "%  СТОП")
                       : (taxi_mode ? (en ? "%  GEAR" : "%  ШАССИ")
                       : plane ? ((t->aircraft_flags & 32u) ? (en ? "%  BRK" : "%  ТОРМ") : "%")
                       : (hover ? (en ? "%  HVR" : "%  ВИС") : (en ? "%  FREE" : "%  СВОБ"))));
        hud_text(lx, ly, sc, buf, engine_off ? YR : R, engine_off ? YG : G, engine_off ? YB : B, A);
        ly += lh;

        /* Speed */
        p = append_str(buf, en ? "SPD   " : "СКОР  ");
        p = append_int(p, (int)(t->speed_kmh + 0.5f));
        append_str(p, en ? " KM/H" : " КМ/Ч");
        hud_text(lx, ly, sc, buf, R, G, B, A);
        ly += lh * 1.15f;

        /* Autocannon / main gun */
        if (t->cannon_ammo > 0 || cannon_sel) {
            p = append_str(buf, cannon_sel ? (en ? "> GUN  " : "> ПШК  ") : (en ? "  GUN  " : "  ПШК  "));
            p = append_int(p, (int)t->cannon_ammo);
            hud_text(lx, ly, sc, buf, cannon_sel ? YR : R, cannon_sel ? YG : G, cannon_sel ? YB : B,
                     cannon_sel ? 0.98f : A * 0.75f);
            ly += lh;
        }

        /* Guided missiles (ATGM) */
        if (t->missile_ammo > 0 || missile_sel) {
            p = append_str(buf, missile_sel ? (en ? "> ATGM " : "> ПТУР ") : (en ? "  ATGM " : "  ПТУР "));
            p = append_int(p, (int)t->missile_ammo);
            hud_text(lx, ly, sc, buf, missile_sel ? YR : R, missile_sel ? YG : G, missile_sel ? YB : B,
                     missile_sel ? 0.98f : A * 0.75f);
            ly += lh;
        }

        /* Unguided rockets (paired L+R pods) */
        if (t->rocket_ammo > 0 || rocket_sel) {
            p = append_str(buf, rocket_sel ? (en ? "> RKT  " : "> РКТ  ") : (en ? "  RKT  " : "  РКТ  "));
            p = append_int(p, (int)t->rocket_ammo);
            append_str(p, en ? " (L+R)" : " (Л+П)");
            hud_text(lx, ly, sc, buf, rocket_sel ? YR : R, rocket_sel ? YG : G, rocket_sel ? YB : B,
                     rocket_sel ? 0.98f : A * 0.75f);
            ly += lh;
        }
        ly += lh * 0.15f;

        /* Flares (ЛТЦ БКО) */
        if (flare_fire) {
            hud_text(lx, ly, sc, en ? "FLARES  FIRING" : "ЛТЦ БКО  ОТСТРЕЛ", YR, YG, YB, 1.0f);
        } else if (flare_cd) {
            p = append_str(buf, en ? "FLARES  CD " : "ЛТЦ БКО  КД ");
            p = append_int(p, (int)(t->cd_tenths / 10));
            *p++ = '.';
            *p++ = (char)('0' + (t->cd_tenths % 10));
            append_str(p, en ? "S" : "С");
            hud_text(lx, ly, sc, buf, R, G, B, A * 0.65f);
        } else {
            hud_text(lx, ly, sc, en ? "FLARES  READY [F]" : "ЛТЦ БКО  ГОТОВ [F]", R, G, B, A);
        }
        ly += lh;

        if (engine_off) {
            hud_text(lx, ly, sc * 0.95f, en ? "ENG   OFF [I]" : "ДВИГ  ВЫКЛ [I]", YR, YG, YB, 0.95f);
            ly += lh;
        }
        if (t->aircraft_flags & 64u) {
            hud_text(lx, ly, sc, en ? "AUTO TURN" : "РАЗВОРОТ", YR, YG, YB, 1.0f);
        } else if (inst_on && !engine_off && t->alt_agl < 10.0f) {
            hud_text(lx, ly, sc * 0.9f, en ? "INSTR  LEVEL" : "ИНСТР  ВЫРАВН", YR, YG, YB, 0.90f);
        }
    }

    /* 3. Right altitude tape + variometer (m/s) */
    {
        float rx = cx + min_dim * 0.24f;
        if (rx > W * 0.78f) rx = W * 0.78f;
        float ry_top = H * 0.37f;
        float ry_bot = H * 0.59f;
        float ry_mid = (ry_top + ry_bot) * 0.5f;
        float tape_h = ry_bot - ry_top;

        if (t->aircraft_flags & 1u)
            hud_rect(rx - 42.f*sc, ry_mid - 6.f*sc, 42.f*sc, 13.f*sc, .01f, .04f, .03f, .54f);
        /* Main vertical bar & ticks */
        hud_line_shadow(rx, ry_top, rx, ry_bot, 1.6f, R, G, B, A * 0.85f);
        for (int i = -4; i <= 4; i++) {
            float ty = ry_mid + (float)i * (tape_h * 0.125f);
            float tw = (i == 0 || i == -4 || i == 4) ? 14.0f : 8.0f;
            hud_line_shadow(rx - tw, ty, rx, ty, 1.5f, R, G, B, A * 0.85f);
        }

        int en = hud_is_en();
        /* AGL altitude readout on the left of the tape */
        char abuf[24], *ap = append_int(abuf, (int)(t->alt_agl + 0.5f));
        append_str(ap, en ? " M" : " М");
        hud_text(rx - 68.0f * (sc * 0.55f), ry_mid - 4.0f * sc, sc, abuf, R, G, B, A);

        /* Variometer pointer + readout on the right */
        float vnorm = t->vspeed_ms / 10.0f;
        if (vnorm > 1.0f) vnorm = 1.0f;
        if (vnorm < -1.0f) vnorm = -1.0f;
        float vy = ry_mid - vnorm * (tape_h * 0.48f);
        if (t->aircraft_flags & 1u)
            hud_rect(rx + 15.f, vy - 6.f*sc, 62.f*sc, 13.f*sc, .01f, .04f, .03f, .54f);
        int sink_warn = (t->vspeed_ms < -6.0f);
        float vr = sink_warn ? RR : R, vg = sink_warn ? RG : G, vb = sink_warn ? RB : B;
        hud_line_shadow(rx + 4.0f, vy, rx + 13.0f, vy - 5.0f, 1.6f, vr, vg, vb, A);
        hud_line_shadow(rx + 4.0f, vy, rx + 13.0f, vy + 5.0f, 1.6f, vr, vg, vb, A);
        hud_line_shadow(rx + 13.0f, vy - 5.0f, rx + 13.0f, vy + 5.0f, 1.6f, vr, vg, vb, A);

        char vbuf[24], *vp = append_signed_1dec(vbuf, t->vspeed_ms);
        append_str(vp, en ? " M/S" : " М/С");
        hud_text(rx + 19.0f, vy - 3.5f * sc, sc * 0.9f, vbuf, vr, vg, vb, A);
    }

    /* 4. Center sight: 3rd-person artificial horizon OR Shkval sniper cross */
    if (!g_sniper_hud) {
        /* Artificial horizon bar rotated by roll_deg and offset by pitch_deg */
        float roll_rad = -t->roll_deg * 0.01745329f;
        float cr = hud_cos(roll_rad), sr = hud_sin(roll_rad);
        float py_off = t->pitch_deg * 2.2f;
        if (py_off > H * 0.14f) py_off = H * 0.14f;
        if (py_off < -H * 0.14f) py_off = -H * 0.14f;
        float hcx = cx, hcy = cy + py_off;
        float inner = 26.0f, outer = 68.0f;
        hud_line_shadow(hcx - cr * outer, hcy - sr * outer, hcx - cr * inner, hcy - sr * inner, 1.6f, R, G, B, A * 0.8f);
        hud_line_shadow(hcx + cr * inner, hcy + sr * inner, hcx + cr * outer, hcy + sr * outer, 1.6f, R, G, B, A * 0.8f);

        /* Fixed center helicopter "bird" (--\/--) */
        hud_line_shadow(cx - 20.0f, cy, cx - 7.0f, cy, 1.8f, R, G, B, A);
        hud_line_shadow(cx - 7.0f,  cy, cx, cy + 6.0f, 1.8f, R, G, B, A);
        hud_line_shadow(cx, cy + 6.0f, cx + 7.0f, cy, 1.8f, R, G, B, A);
        hud_line_shadow(cx + 7.0f,  cy, cx + 20.0f, cy, 1.8f, R, G, B, A);

        /* Small nose-gun ring */
        hud_circle(cx, cy, 10.0f, 1.3f, 20, R, G, B, A * 0.65f);
    } else if ((t->flags & 2u) && (t->aircraft_flags & 4u)) {
        /* Only the Maverick has this seeker. Status comes from the same
         * world-space cone and cover test as the launch snapshot. */
        int tracking = (t->aircraft_flags & 8u) != 0;
        int point = (t->aircraft_flags & 16u) != 0;
        const float TR = 0.88f, TG = 0.92f, TB = 0.88f, TA = 0.92f;
        /* Subtle CRT TV vignette border & horizontal scanlines */
        hud_rect(0.0f, 0.0f, W, H * 0.08f, 0.03f, 0.04f, 0.03f, 0.45f);
        hud_rect(0.0f, H * 0.92f, W, H * 0.08f, 0.03f, 0.04f, 0.03f, 0.45f);
        for (float sy = H * 0.09f; sy < H * 0.91f; sy += 10.0f) {
            hud_rect(0.0f, sy, W, 1.0f, 0.0f, 0.0f, 0.0f, 0.08f);
        }

        /* Iconic Maverick full-screen crosshairs with central tracking gate */
        float gate = 12.0f * sc;
        float h_len = min_dim * .153f;
        float v_len = H * .24f;
        hud_line_shadow(cx - h_len, cy, cx - gate, cy, 2.2f, TR, TG, TB, TA);
        hud_line_shadow(cx + gate, cy, cx + h_len, cy, 2.2f, TR, TG, TB, TA);
        hud_line_shadow(cx, cy - v_len, cx, cy - gate, 2.2f, TR, TG, TB, TA);
        hud_line_shadow(cx, cy + gate, cx, cy + v_len, 2.2f, TR, TG, TB, TA);

        /* Inner seeker lock gate brackets [ + ] */
        float g2 = 8.5f * sc, gl = 3.8f * sc;
        hud_line_shadow(cx - g2, cy - g2, cx - g2 + gl, cy - g2, 1.8f, TR, TG, TB, TA);
        hud_line_shadow(cx - g2, cy - g2, cx - g2, cy - g2 + gl, 1.8f, TR, TG, TB, TA);
        hud_line_shadow(cx + g2 - gl, cy - g2, cx + g2, cy - g2, 1.8f, TR, TG, TB, TA);
        hud_line_shadow(cx + g2, cy - g2, cx + g2, cy - g2 + gl, 1.8f, TR, TG, TB, TA);
        hud_line_shadow(cx - g2, cy + g2, cx - g2 + gl, cy + g2, 1.8f, TR, TG, TB, TA);
        hud_line_shadow(cx - g2, cy + g2 - gl, cx - g2, cy + g2, 1.8f, TR, TG, TB, TA);
        hud_line_shadow(cx + g2 - gl, cy + g2, cx + g2, cy + g2, 1.8f, TR, TG, TB, TA);
        hud_line_shadow(cx + g2, cy + g2 - gl, cx + g2, cy + g2, 1.8f, TR, TG, TB, TA);
        hud_rect(cx - 1.5f, cy - 1.5f, 3.0f, 3.0f, TR, TG, TB, 1.0f);

        /* Amber corners follow the tracked hull. Keep the white cross on
         * the sight axis, even if several targets are inside the cone. */
        float tx = g_track_x, ty = g_track_y;
        if (tracking && tx > .02f && tx < .98f && ty > .10f && ty < .90f) {
            float radius = 15.f*sc;
            for (int i = -1; i <= 1; i += 2) {
                for (int j = -1; j <= 1; j += 2) {
                    float x = tx*W + i*radius, y = ty*H + j*radius;
                    hud_line_shadow(x, y, x-i*radius*.52f, y, 2.4f, YR, YG, YB, 1.f);
                    hud_line_shadow(x, y, x, y-j*radius*.52f, 2.4f, YR, YG, YB, 1.f);
                }
            }
        }

        float sx = cx - 56.f*sc, sy = H * .165f;
        hud_rect(sx - 4.f*sc, sy - 3.f*sc, 120.f*sc, 25.f*sc, .01f, .03f, .02f, .74f);
        hud_text(sx, sy, sc, "AGM-65D  TV SEEKER", TR, TG, TB, 1.f);
        hud_text(sx, sy + 11.f*sc, .9f*sc, "FIRE-AND-FORGET", TR, TG, TB, TA);
        char status[40], *end = append_str(status, tracking ? "LOCK" : point ? "POINT" : "SEARCH");
        if (tracking || point) {
            end = append_int(append_str(end, "   "), t->seeker_range);
            append_str(end, " M");
        }
        float width = ((float)sb_strlen(status)*6.f + 10.f)*sc;
        hud_rect(cx - .5f*width, H*.78f - 3.f*sc, width, 13.f*sc, .01f, .03f, .02f, .76f);
        hud_text(cx - .5f*width + 5.f*sc, H*.78f, sc, status,
                 tracking ? YR : TR, tracking ? YG : TG, tracking ? YB : TB, 1.f);
    } else {
        /* Shkval optics sniper sight (2nd screenshot): crisp green cross + lower lock box */
        float gap = 18.0f;
        float h_arm = W * 0.14f;
        float v_arm = H * 0.24f;
        hud_line(cx - h_arm, cy, cx - gap, cy, 1.8f, R, G, B, A * 0.92f);
        hud_line(cx + gap, cy, cx + h_arm, cy, 1.8f, R, G, B, A * 0.92f);
        hud_line(cx, cy - v_arm, cx, cy - gap, 1.8f, R, G, B, A * 0.92f);
        hud_line(cx, cy + gap, cx, cy + v_arm, 1.8f, R, G, B, A * 0.92f);

        /* Center reticle circle + dot */
        hud_circle(cx, cy, 12.0f, 1.6f, 24, R, G, B, A * 0.95f);
        hud_rect(cx - 1.5f, cy - 1.5f, 3.0f, 3.0f, R, G, B, 1.0f);

        /* Lower stabilization/lock brackets [  +  ] */
        float by = cy + H * 0.27f;
        float bw = W * 0.08f;
        float bh = 18.0f;
        float leg = 22.0f;
        hud_line_shadow(cx - bw, by - bh, cx - bw, by + bh, 1.6f, R, G, B, A * 0.85f);
        hud_line_shadow(cx - bw, by - bh, cx - bw + leg, by - bh, 1.6f, R, G, B, A * 0.85f);
        hud_line_shadow(cx - bw, by + bh, cx - bw + leg, by + bh, 1.6f, R, G, B, A * 0.85f);
        hud_line_shadow(cx + bw, by - bh, cx + bw, by + bh, 1.6f, R, G, B, A * 0.85f);
        hud_line_shadow(cx + bw - leg, by - bh, cx + bw, by - bh, 1.6f, R, G, B, A * 0.85f);
        hud_line_shadow(cx + bw - leg, by + bh, cx + bw, by + bh, 1.6f, R, G, B, A * 0.85f);
        hud_line_shadow(cx - 6.0f, by, cx + 6.0f, by, 1.5f, R, G, B, A * 0.9f);
        hud_line_shadow(cx, by - 6.0f, cx, by + 6.0f, 1.5f, R, G, B, A * 0.9f);
    }
}

static void hud_tri(float x0, float y0, float x1, float y1, float x2, float y2,
                    float r, float g, float b, float a) {
    if (g_vcount + 3u > HUD_MAX_VERTS) return;
    HudVertex *v = &g_verts[g_vcount];
    v[0].x = x0; v[0].y = y0; v[0].r = r; v[0].g = g; v[0].b = b; v[0].a = a;
    v[1].x = x1; v[1].y = y1; v[1].r = r; v[1].g = g; v[1].b = b; v[1].a = a;
    v[2].x = x2; v[2].y = y2; v[2].r = r; v[2].g = g; v[2].b = b; v[2].a = a;
    g_vcount += 3u;
}

static void hud_filled_circle(float cx, float cy, float rad, int segs,
                              float r, float g, float b, float a) {
    const float TWO_PI = 6.28318530f;
    float px = cx + rad, py = cy;
    for (int i = 1; i <= segs; i++) {
        float ang = TWO_PI * (float)i / (float)segs;
        float nx = cx + hud_cos(ang) * rad;
        float ny = cy + hud_sin(ang) * rad;
        hud_tri(cx, cy, px, py, nx, ny, r, g, b, a);
        px = nx; py = ny;
    }
}

static void build_radar_geometry(const RadarTelemetry *rt, float W, float H, int draw_compass) {
    const float R = 0.22f, G = 1.00f, B = 0.36f, A = 0.92f;
    const float YR = 1.00f, YG = 0.92f, YB = 0.25f;
    float min_dim = (W < H) ? W : H;
    float sc = min_dim / 540.0f;
    if (sc < 1.35f) sc = 1.35f;
    if (sc > 2.4f)  sc = 2.4f;
    int en = hud_is_en();

    if (draw_compass) {
        float cx = W * 0.5f;
        float comp_w = min_dim * 0.42f;
        if (comp_w > W * 0.65f) comp_w = W * 0.65f;
        float comp_y = H * 0.038f;
        float px_per_deg = comp_w / 56.0f;
        int center_deg = (int)(rt->yaw_deg + 0.5f) % 360;
        if (center_deg < 0) center_deg += 360;
        for (int d = center_deg - 32; d <= center_deg + 32; d++) {
            int norm = ((d % 360) + 360) % 360;
            if ((norm % 5) != 0) continue;
            float diff = (float)d - rt->yaw_deg;
            while (diff > 180.0f) diff -= 360.0f;
            while (diff < -180.0f) diff += 360.0f;
            float tx = cx + diff * px_per_deg;
            if (tx < cx - comp_w * 0.5f || tx > cx + comp_w * 0.5f) continue;
            int major = ((norm % 15) == 0);
            float tick_h = major ? 9.0f : 5.0f;
            hud_line_shadow(tx, comp_y + 13.0f, tx, comp_y + 13.0f + tick_h, major ? 1.6f : 1.1f, R, G, B, A);
            if (major) {
                char cbuf[8];
                if (norm == 0)        { cbuf[0] = 'N'; cbuf[1] = 0; }
                else if (norm == 90)  { cbuf[0] = 'E'; cbuf[1] = 0; }
                else if (norm == 180) { cbuf[0] = 'S'; cbuf[1] = 0; }
                else if (norm == 270) { cbuf[0] = 'W'; cbuf[1] = 0; }
                else                  { append_int(cbuf, norm); }
                float tw = (float)sb_strlen(cbuf) * 6.0f * (sc * 0.85f);
                hud_text(tx - tw * 0.5f, comp_y, sc * 0.85f, cbuf, R, G, B, A);
            }
        }
        hud_line_shadow(cx, comp_y + 24.0f, cx - 5.0f, comp_y + 31.0f, 1.6f, R, G, B, A);
        hud_line_shadow(cx, comp_y + 24.0f, cx + 5.0f, comp_y + 31.0f, 1.6f, R, G, B, A);
    }

    /* Circular WT-style SPAAG search/track radar screen (top-left, clear of menu button) */
    float rad = min_dim * 0.115f;
    if (rad < 58.0f) rad = 58.0f;
    if (rad > 125.0f) rad = 125.0f;
    /* Reserve the team column including a tier label and a long gun. */
    float gutter = W * 0.085f;
    if (gutter < 116.0f) gutter = 116.0f;
    if (gutter > 164.0f) gutter = 164.0f;
    float rcx = rad + gutter;
    float rcy = rad + H * 0.105f;

    hud_filled_circle(rcx, rcy, rad, 32, 0.04f, 0.25f, 0.08f, 0.58f);

    /* Match the azimuth wedge to the active seeker. */
    {
        float fov_rad = ((!draw_compass && (g_telem.aircraft_flags & 4u)) ? 15.f : 22.f) * 0.01745329f;
        float lx = rcx - hud_sin(fov_rad) * rad;
        float ly = rcy - hud_cos(fov_rad) * rad;
        float rx = rcx + hud_sin(fov_rad) * rad;
        float ry = rcy - hud_cos(fov_rad) * rad;
        hud_tri(rcx, rcy, lx, ly, rx, ry, 0.22f, 0.95f, 0.36f, 0.14f);
        hud_line(rcx, rcy, lx, ly, 1.1f, R, G, B, 0.45f);
        hud_line(rcx, rcy, rx, ry, 1.1f, R, G, B, 0.45f);
    }

    hud_circle(rcx, rcy, rad, 1.8f, 36, R, G, B, 0.85f);
    hud_circle(rcx, rcy, rad * 0.66f, 1.0f, 28, R, G, B, 0.35f);
    hud_circle(rcx, rcy, rad * 0.33f, 1.0f, 20, R, G, B, 0.35f);
    for (int i = 0; i < 8; i++) {
        float ang = (float)i * 0.78539816f;
        hud_line(rcx, rcy, rcx + hud_sin(ang) * rad, rcy - hud_cos(ang) * rad, 1.0f, R, G, B, 0.28f);
    }

    /* Rotating search beam + phosphor sweep trail */
    {
        float sw = rt->sweep_deg * 0.01745329f;
        float sw_prev = (rt->sweep_deg - 24.0f) * 0.01745329f;
        hud_tri(rcx, rcy,
                rcx + hud_sin(sw_prev) * rad, rcy - hud_cos(sw_prev) * rad,
                rcx + hud_sin(sw) * rad,      rcy - hud_cos(sw) * rad,
                0.22f, 1.00f, 0.36f, 0.20f);
        hud_line(rcx, rcy, rcx + hud_sin(sw) * rad, rcy - hud_cos(sw) * rad, 1.8f, R, G, B, 0.92f);
    }

    float lsc = sc * 0.90f;
    if (lsc < 1.45f) lsc = 1.45f;
    hud_text(rcx - 3.0f * lsc, rcy - rad - 10.0f * lsc, lsc, "0", R, G, B, 0.85f);
    hud_text(rcx + rad + 4.0f, rcy - 3.5f * lsc, lsc, "90", R, G, B, 0.85f);
    hud_text(rcx - 9.0f * lsc, rcy + rad + 3.0f, lsc, "180", R, G, B, 0.85f);
    hud_text(rcx - rad - 20.0f * lsc, rcy - 3.5f * lsc, lsc, "270", R, G, B, 0.85f);

    int has_lock = (rt->locked_idx < rt->count);
    if (has_lock) {
        hud_text(rcx + rad * 0.18f, rcy - rad - 10.0f * lsc, lsc * 1.05f, en ? "TRK" : "СПР", YR, YG, YB, 0.95f);
    }
    for (uint8_t i = 0; i < rt->count; i++) {
        uint32_t w = rt->contacts[i];
        float az_rad = ((float)(w & 0xFFFu) * 0.1f) * 0.01745329f;
        float d_frac = (float)((w >> 12) & 0xFFFu) / 4095.0f;
        int is_air = (w & (1u << 24)) != 0u;
        int is_locked = (w & (1u << 25)) != 0u;
        float rp = d_frac * rad * 0.93f;
        float tx = rcx + hud_sin(az_rad) * rp;
        float ty = rcy - hud_cos(az_rad) * rp;
        if (is_locked) {
            hud_line(rcx, rcy, tx, ty, 1.3f, YR, YG, YB, 0.75f);
            hud_rect(tx - 5.0f, ty - 5.0f, 10.0f, 1.5f, YR, YG, YB, 0.98f);
            hud_rect(tx - 5.0f, ty + 3.5f, 10.0f, 1.5f, YR, YG, YB, 0.98f);
            hud_rect(tx - 5.0f, ty - 5.0f, 1.5f, 10.0f, YR, YG, YB, 0.98f);
            hud_rect(tx + 3.5f, ty - 5.0f, 1.5f, 10.0f, YR, YG, YB, 0.98f);
        }
        if (is_air) {
            hud_tri(tx, ty - 4.5f, tx - 4.0f, ty + 3.5f, tx + 4.0f, ty + 3.5f,
                    is_locked ? YR : R, is_locked ? YG : G, is_locked ? YB : B, 1.0f);
        } else {
            float dot = 1.65f * sc;
            hud_rect(tx-dot-1.f, ty-dot-1.f, 2.f*dot+2.f, 2.f*dot+2.f, .01f, .04f, .03f, .88f);
            hud_rect(tx-dot, ty-dot, 2.f*dot, 2.f*dot,
                     is_locked ? YR : R, is_locked ? YG : G, is_locked ? YB : B, 1.f);
        }
    }

    float tx0 = rcx - rad;
    float ty0 = rcy + rad + 13.0f * lsc;
    float lh = 10.5f * lsc;
    float panel_w = 2.0f * rad;
    if (panel_w < 126.0f * lsc) panel_w = 126.0f * lsc;
    hud_rect(tx0, ty0, panel_w, (has_lock ? 3.0f : 1.0f) * lh + 3.0f * lsc,
             0.015f, 0.065f, 0.05f, 0.74f);
    tx0 += 3.0f * lsc;
    ty0 += 3.0f * lsc;
    char buf[64], *p;
    p = append_str(buf, en ? "SRC  " : "ПСК  ");
    p = append_int(p, (int)rt->range_m);
    append_str(p, en ? " M" : " М");
    hud_text(tx0, ty0, lsc, buf, R, G, B, A);
    if (has_lock) {
        ty0 += lh;
        p = append_str(buf, en ? "TRK  " : "СПР  ");
        p = append_int(p, (int)(rt->lock_dist_m + 0.5f));
        append_str(p, en ? " M" : " М");
        hud_text(tx0, ty0, lsc, buf, YR, YG, YB, 0.99f);
        ty0 += lh;
        p = append_signed_1dec(buf, rt->lock_vrad_ms);
        append_str(p, en ? " M/S" : " М/С");
        hud_text(tx0, ty0, lsc, buf, YR, YG, YB, 0.99f);
        p = append_str(buf, en ? "ALT " : "ВЫС ");
        p = append_int(p, (int)(rt->lock_alt_m + 0.5f));
        append_str(p, en ? " M" : " М");
        hud_text(tx0 + panel_w * 0.52f, ty0 - lh, lsc * 0.86f, buf, YR, YG, YB, 0.99f);
    }
}

static void build_aps_geometry(const ApsTelemetry *ap, float W, float H, DWORD now) {
    if (!ap || ap->max_charges == 0u) return;
    int en = hud_is_en();

    /* Scale proportionally to screen height so placement stays consistent across 16:9 and 21:9 */
    float sc = H / 1080.0f;
    if (sc < 0.72f) sc = 0.72f;
    if (sc > 1.55f) sc = 1.55f;

    float pill_h = 22.0f * sc;
    float pad_x  = 8.0f * sc;
    float gap    = 4.0f * sc;
    float txt_sc = 1.55f * sc;
    float cell_w = 13.0f * sc;
    float cell_h = 9.0f * sc;

    unsigned max_c = ap->max_charges > 6u ? 6u : (unsigned)ap->max_charges;
    unsigned cur_c = ap->charges > max_c ? max_c : (unsigned)ap->charges;

    /* Interpolate cooldown smoothly between 4 Hz server packets */
    DWORD age = now - ap->last_tick;
    uint32_t cd_ms = (ap->cd_ms > age) ? (ap->cd_ms - age) : 0u;
    int on_cd = (cur_c > 0u && cd_ms > 0u);
    int ready = (cur_c > 0u && cd_ms == 0u);
    int depleted = (cur_c == 0u);
    int bitflip = (ap->flags & 2u) ? 1 : 0;
    int flashing = (ap->flash_tick != 0u && (now - ap->flash_tick) < 2400u && ap->last_event != 0u);

    const char *lbl = en ? "APS" : "\xD0\x9A\xD0\x90\xD0\x97"; /* APS / КАЗ */
    float lbl_w = 3.0f * 6.0f * txt_sc;

    char cd_buf[16];
    cd_buf[0] = 0;
    float cd_w = 0.0f;
    if (on_cd) {
        int secs = (int)((cd_ms + 999u) / 1000u);
        char *p = append_int(cd_buf, secs);
        append_str(p, en ? "s" : "\xD1\x81"); /* s / с */
        int nch = (secs >= 10 ? 3 : 2);
        cd_w = (float)nch * 6.0f * txt_sc + 6.0f * sc;
    }

    float cells_w = (float)max_c * cell_w + (float)(max_c > 0u ? max_c - 1u : 0u) * gap;
    float pill_w = pad_x + lbl_w + 8.0f * sc + cells_w + cd_w + pad_x;

    /* Position directly to the right of the bottom-center HP bar (mirrors speed on the left) */
    float hp_half = H * 0.168f;
    float x0 = W * 0.5f + hp_half + 12.0f * sc;
    float y0 = H - 28.0f * sc - (pill_h - 14.0f * sc) * 0.5f;
    if (x0 + pill_w > W - 8.0f) x0 = W - pill_w - 8.0f;

    /* Accent palette: universal clean cyan-green when ready, muted amber on CD, dim grey when empty */
    float ar, ag, ab;
    if (flashing) {
        if (bitflip) { ar = 0.72f; ag = 0.88f; ab = 1.00f; }
        else         { ar = 1.00f; ag = 0.78f; ab = 0.25f; }
    } else if (ready) {
        ar = 0.36f; ag = 0.92f; ab = 0.68f;
    } else if (on_cd) {
        ar = 0.96f; ag = 0.70f; ab = 0.22f;
    } else {
        ar = 0.50f; ag = 0.54f; ab = 0.58f;
    }

    /* Dark translucent backing plate + thin 1px border */
    hud_rect(x0, y0, pill_w, pill_h, 0.06f, 0.08f, 0.10f, flashing ? 0.84f : 0.70f);
    float bdr_a = flashing ? 0.95f : (depleted ? 0.35f : 0.65f);
    float bw = 1.0f;
    hud_rect(x0, y0, pill_w, bw, ar, ag, ab, bdr_a);
    hud_rect(x0, y0 + pill_h - bw, pill_w, bw, ar, ag, ab, bdr_a);
    hud_rect(x0, y0, bw, pill_h, ar, ag, ab, bdr_a);
    hud_rect(x0 + pill_w - bw, y0, bw, pill_h, ar, ag, ab, bdr_a);

    /* Label */
    float ty = y0 + (pill_h - 7.0f * txt_sc) * 0.5f;
    hud_text(x0 + pad_x, ty, txt_sc, lbl, ar, ag, ab, depleted ? 0.55f : 0.95f);

    /* Charge cells */
    float cx = x0 + pad_x + lbl_w + 8.0f * sc;
    float cy = y0 + (pill_h - cell_h) * 0.5f;
    for (unsigned i = 0; i < max_c; i++) {
        float ux = cx + (float)i * (cell_w + gap);
        if (i < cur_c) {
            hud_rect(ux, cy, cell_w, cell_h, ar, ag, ab, on_cd ? 0.45f : 0.92f);
        } else {
            hud_rect(ux, cy, cell_w, cell_h, 0.14f, 0.17f, 0.20f, 0.55f);
            hud_rect(ux, cy, cell_w, 1.0f, 0.45f, 0.50f, 0.55f, 0.45f);
            hud_rect(ux, cy + cell_h - 1.0f, cell_w, 1.0f, 0.45f, 0.50f, 0.55f, 0.45f);
            hud_rect(ux, cy, 1.0f, cell_h, 0.45f, 0.50f, 0.55f, 0.45f);
            hud_rect(ux + cell_w - 1.0f, cy, 1.0f, cell_h, 0.45f, 0.50f, 0.55f, 0.45f);
        }
    }

    /* Cooldown timer text + thin bottom progress bar */
    if (on_cd) {
        float tx = cx + cells_w + 6.0f * sc;
        hud_text(tx, ty, txt_sc, cd_buf, 0.98f, 0.80f, 0.34f, 0.96f);
        if (ap->cd_total_ms > 0u) {
            float frac = 1.0f - (float)cd_ms / (float)ap->cd_total_ms;
            if (frac < 0.0f) frac = 0.0f;
            if (frac > 1.0f) frac = 1.0f;
            hud_rect(x0 + 1.0f, y0 + pill_h - 2.5f * sc, (pill_w - 2.0f) * frac, 2.0f * sc, ar, ag, ab, 0.92f);
        }
    }

    /* Brief outcome badge directly above the pill on APS intercept */
    if (flashing) {
        char ev_buf[24];
        ev_buf[0] = 0;
        float er = 1.0f, eg = 0.84f, eb = 0.32f;
        if (ap->last_event == 1u) {
            append_str(ev_buf, "-50%");
            er = 1.0f; eg = 0.78f; eb = 0.26f;
        } else if (ap->last_event == 2u) {
            append_str(ev_buf, "DEFLECT");
            er = 0.55f; eg = 0.92f; eb = 1.00f;
        } else if (ap->last_event == 3u) {
            char *p = append_str(ev_buf, "+");
            append_int(p, (int)ap->event_val);
            er = 0.40f; eg = 0.98f; eb = 0.56f;
        } else if (ap->last_event == 4u) {
            char *p = append_str(ev_buf, "REFLECT ");
            append_int(p, (int)ap->event_val);
            er = 1.00f; eg = 0.48f; eb = 0.42f;
        }
        if (ev_buf[0]) {
            float b_sc = 1.35f * sc;
            float tw = (float)sb_strlen(ev_buf) * 6.0f * b_sc;
            float bh = 16.0f * sc;
            float bw_box = tw + 10.0f * sc;
            float bx = x0 + (pill_w - bw_box) * 0.5f;
            float by = y0 - bh - 4.0f * sc;
            DWORD elapsed = now - ap->flash_tick;
            float fade = elapsed > 1800u ? (1.0f - (float)(elapsed - 1800u) / 600.0f) : 1.0f;
            if (fade < 0.0f) fade = 0.0f;
            hud_rect(bx, by, bw_box, bh, 0.06f, 0.08f, 0.11f, 0.78f * fade);
            hud_text(bx + 5.0f * sc, by + (bh - 7.0f * b_sc) * 0.5f, b_sc, ev_buf, er, eg, eb, 0.98f * fade);
        }
    }
}

void sb_flight_hud_render(void *context, void *swapchain, UINT width, UINT height) {
    if (!context || !swapchain || width < 320 || height < 240) return;

    DWORD now = GetTickCount();
    DWORD last_f = g_telem.last_tick;
    DWORD last_r = g_radar.last_tick;
    DWORD last_a = g_aps.last_tick;
    int has_flight = (last_f && (now - last_f) <= 1200u);
    int has_radar  = (last_r && (now - last_r) <= 1200u);
    int has_aps    = (last_a && (now - last_a) <= 1500u && g_aps.max_charges > 0u);
    if (!has_flight && !has_radar && !has_aps) {
        g_sniper_hud = 0;
        return;
    }
    if (!g_hud_visible) return;

    typedef void (STDCALL *GetDevFn)(void *, void **);
    void *device = NULL;
    ((GetDevFn)com_vtbl(context)[3])(context, &device);
    if (!device) return;

    if (!ensure_dx11_resources(device)) { com_release(device); return; }

    g_vcount = 0;
    if (has_flight) {
        FlightTelemetry snap;
        snap.speed_kmh    = g_telem.speed_kmh;
        snap.alt_agl      = g_telem.alt_agl;
        snap.vspeed_ms    = g_telem.vspeed_ms;
        snap.yaw_deg      = g_telem.yaw_deg;
        snap.pitch_deg    = g_telem.pitch_deg;
        snap.roll_deg     = g_telem.roll_deg;
        snap.cannon_ammo  = g_telem.cannon_ammo;
        snap.missile_ammo = g_telem.missile_ammo;
        snap.rocket_ammo  = g_telem.rocket_ammo;
        snap.seeker_range = g_telem.seeker_range;
        snap.aircraft_flags = g_telem.aircraft_flags;
        snap.flags        = g_telem.flags;
        snap.coll_pct     = g_telem.coll_pct;
        snap.cd_tenths    = g_telem.cd_tenths;
        snap.last_tick    = last_f;
        build_hud_geometry(&snap, (float)width, (float)height);
    }
    if (has_radar) {
        RadarTelemetry rsnap;
        rsnap.yaw_deg      = g_radar.yaw_deg;
        /* Interpolate the 10 Hz sweep at presentation rate, cap late packets. */
        DWORD age = now - last_r;
        rsnap.sweep_deg    = g_radar.sweep_deg + (float)(age > 150u ? 150u : age) * 0.18f;
        rsnap.range_m      = g_radar.range_m;
        rsnap.count        = g_radar.count;
        rsnap.locked_idx   = g_radar.locked_idx;
        rsnap.lock_dist_m  = g_radar.lock_dist_m;
        rsnap.lock_vrad_ms = g_radar.lock_vrad_ms;
        rsnap.lock_alt_m   = g_radar.lock_alt_m;
        for (uint8_t i = 0; i < rsnap.count && i < 12u; i++) {
            rsnap.contacts[i] = g_radar.contacts[i];
        }
        rsnap.last_tick = last_r;
        build_radar_geometry(&rsnap, (float)width, (float)height, !has_flight);
    }
    if (has_aps) {
        ApsTelemetry asnap;
        asnap.charges     = g_aps.charges;
        asnap.max_charges = g_aps.max_charges;
        asnap.flags       = g_aps.flags;
        asnap.last_event  = g_aps.last_event;
        asnap.cd_ms       = g_aps.cd_ms;
        asnap.cd_total_ms = g_aps.cd_total_ms;
        asnap.event_val   = g_aps.event_val;
        asnap.event_seq   = g_aps.event_seq;
        asnap.flash_tick  = g_aps.flash_tick;
        asnap.last_tick   = last_a;
        build_aps_geometry(&asnap, (float)width, (float)height, now);
    }
    if (g_vcount == 0) { com_release(device); return; }

    /* Lazily cache backbuffer RTV across frames (released in sb_flight_hud_on_resize!) */
    if (!g_bb_rtv || g_rtv_sc != swapchain || g_rtv_w != width || g_rtv_h != height) {
        if (g_bb_rtv) { com_release(g_bb_rtv); g_bb_rtv = NULL; }
        static const GUID k_iid_tex2d = {0x6f15aaf2u, 0xd208, 0x4e89, {0x9a,0xb4,0x48,0x95,0x35,0xd3,0x4f,0x9c}};
        typedef HRESULT (STDCALL *GetBufFn)(void *, UINT, const GUID *, void **);
        typedef HRESULT (STDCALL *CreateRTVFn)(void *, void *, const void *, void **);
        void *bb = NULL;
        if (FAILED(((GetBufFn)com_vtbl(swapchain)[9])(swapchain, 0, &k_iid_tex2d, &bb)) || !bb) {
            com_release(device);
            return;
        }
        HRESULT hr = ((CreateRTVFn)com_vtbl(device)[9])(device, bb, NULL, &g_bb_rtv);
        com_release(bb);
        if (FAILED(hr) || !g_bb_rtv) {
            g_bb_rtv = NULL;
            com_release(device);
            return;
        }
        g_rtv_sc = swapchain;
        g_rtv_w = width;
        g_rtv_h = height;
    }
    com_release(device);
    void *rtv = g_bb_rtv;

    void **cvt = com_vtbl(context);
    typedef HRESULT (STDCALL *MapFn)(void *, void *, UINT, UINT, UINT, D3D11_MAPPED_SUBRESOURCE *);
    typedef void (STDCALL *UnmapFn)(void *, void *, UINT);
    typedef void (STDCALL *OMSetRTFn)(void *, UINT, void *const *, void *);
    typedef void (STDCALL *OMSetBlendFn)(void *, void *, const FLOAT[4], UINT);
    typedef void (STDCALL *OMSetDSFn)(void *, void *, UINT);
    typedef void (STDCALL *RSSetStateFn)(void *, void *);
    typedef void (STDCALL *RSSetVPFn)(void *, UINT, const D3D11_VIEWPORT *);
    typedef void (STDCALL *VSSetShaderFn)(void *, void *, void *const *, UINT);
    typedef void (STDCALL *PSSetShaderFn)(void *, void *, void *const *, UINT);
    typedef void (STDCALL *VSSetCBFn)(void *, UINT, UINT, void *const *);
    typedef void (STDCALL *IASetILFn)(void *, void *);
    typedef void (STDCALL *IASetVBFn)(void *, UINT, UINT, void *const *, const UINT *, const UINT *);
    typedef void (STDCALL *IASetTopoFn)(void *, UINT);
    typedef void (STDCALL *DrawFn)(void *, UINT, UINT);

    /* Upload CB & VB */
    D3D11_MAPPED_SUBRESOURCE ms;
    if (SUCCEEDED(((MapFn)cvt[14])(context, g_cb, 0, D3D11_MAP_WRITE_DISCARD, 0, &ms))) {
        float *cb = (float *)ms.pData;
        cb[0] = 1.0f / (float)width;
        cb[1] = 1.0f / (float)height;
        cb[2] = (float)width;
        cb[3] = (float)height;
        ((UnmapFn)cvt[15])(context, g_cb, 0);
    }
    if (SUCCEEDED(((MapFn)cvt[14])(context, g_vb, 0, D3D11_MAP_WRITE_DISCARD, 0, &ms))) {
        sb_memcpy(ms.pData, g_verts, (size_t)g_vcount * sizeof(HudVertex));
        ((UnmapFn)cvt[15])(context, g_vb, 0);
    }

    D3D11_VIEWPORT vp = {0.0f, 0.0f, (float)width, (float)height, 0.0f, 1.0f};
    UINT stride = (UINT)sizeof(HudVertex), offset = 0;
    FLOAT bf[4] = {0.0f, 0.0f, 0.0f, 0.0f};

    ((OMSetRTFn)cvt[33])(context, 1, &rtv, NULL);
    ((OMSetBlendFn)cvt[35])(context, g_blend, bf, 0xFFFFFFFFu);
    ((OMSetDSFn)cvt[36])(context, g_ds, 0);
    ((RSSetStateFn)cvt[43])(context, g_rs);
    ((RSSetVPFn)cvt[44])(context, 1, &vp);
    ((IASetILFn)cvt[17])(context, g_il);
    ((IASetVBFn)cvt[18])(context, 0, 1, &g_vb, &stride, &offset);
    ((IASetTopoFn)cvt[24])(context, D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    ((VSSetShaderFn)cvt[11])(context, g_vs, NULL, 0);
    ((VSSetCBFn)cvt[7])(context, 0, 1, &g_cb);
    ((PSSetShaderFn)cvt[9])(context, g_ps, NULL, 0);
    ((DrawFn)cvt[13])(context, g_vcount, 0);

    /* Unbind cached backbuffer RTV immediately so DXGI ResizeBuffers never sees an active reference. */
    ((OMSetRTFn)cvt[33])(context, 0, NULL, NULL);
}
