#include "shader_pack.h"
#include "log.h"

/* Constant buffer shared across all shader-pack passes (64 bytes, 16-byte aligned). */
typedef struct {
    float inv_res[2];      /* 1/width, 1/height */
    float bloom_thresh;    /* bright-pass threshold */
    float bloom_knee;      /* soft knee width */
    float bloom_intensity; /* final bloom strength */
    float ssao_strength;   /* ambient occlusion strength */
    float exposure;        /* pre-tonemap exposure */
    float contrast;        /* subtle S-curve contrast */
    float saturation;      /* color vibrance */
    float night_tint;      /* 0..1 cool shadow mood */
    float has_depth;       /* 1.0 when live depth SRV was captured this frame */
    float blur_radius;     /* per-pass Kawase/blur offset */
    float preset_id;       /* 0=Filmic, 1=Night Cyber, 2=Vanilla+ */
    float time_sec;        /* elapsed seconds */
    float depth_reversed;  /* 1.0 if Reverse-Z (cleared to 0.0), 0.0 if Standard-Z */
    float is_hdr_target;   /* 1.0 if target texture is linear float HDR (e.g. R16G16B16A16_FLOAT) */
    float cutscene_letterbox; /* 0..1 cinematic letterbox bars */
    float cutscene_rush;      /* 0..1 JoJo speedlines + dramatic grade */
    float cutscene_flash;     /* 0..1 final impact flash/invert */
    float cutscene_only;      /* 1.0 when shader pack is toggled off but cutscene FX is active */
} PostParams;

typedef HRESULT (STDCALL *D3DCompileFn)(
    const void *src_data, size_t src_len, LPCSTR source_name,
    const void *defines, void *include, LPCSTR entry, LPCSTR target,
    UINT flags1, UINT flags2, void **code, void **errors);

static char g_client_dir[512];
static D3DCompileFn g_d3d_compile = NULL;

static void *g_device = NULL;
static void *g_context = NULL;

static void *g_vs_quad = NULL;
static void *g_ps_ssao = NULL;
static void *g_ps_bloom_extract = NULL;
static void *g_ps_bloom_blur = NULL;
static void *g_ps_composite = NULL;
static void *g_cbuffer = NULL;
static void *g_samp_linear = NULL;
static void *g_samp_point = NULL;
static void *g_rs_state = NULL;
static void *g_ds_state = NULL;
static void *g_blend_state = NULL;

static UINT g_width = 0, g_height = 0, g_target_fmt = 0;
static void *g_scene_tex = NULL, *g_scene_srv = NULL;
static void *g_depth_copy = NULL, *g_depth_srv = NULL;
static UINT g_depth_fmt = 0, g_depth_w = 0, g_depth_h = 0;
static void *g_ssao_tex = NULL, *g_ssao_rtv = NULL, *g_ssao_srv = NULL;
static void *g_bloom_a_tex = NULL, *g_bloom_a_rtv = NULL, *g_bloom_a_srv = NULL;
static void *g_bloom_b_tex = NULL, *g_bloom_b_rtv = NULL, *g_bloom_b_srv = NULL;

static int g_enabled = 1;
static int g_preset = 0;
static int g_shaders_ready = 0;
static int g_applied_this_frame = 0;
static int g_depth_ready_this_frame = 0;
static int g_depth_reversed = 0;
static int g_last_logged_mode = -1;
static int g_trace_requested = 0;
static int g_prev_f9 = 0, g_prev_f10 = 0, g_prev_f11 = 0, g_prev_f12 = 0;
static DWORD g_start_tick = 0;
static float g_cutscene_letterbox = 0.0f;
static float g_cutscene_rush = 0.0f;
static float g_cutscene_flash = 0.0f;

static char g_hlsl_buf[65536];

static void release_ptr(void **p) {
    if (*p) {
        com_release(*p);
        *p = NULL;
    }
}

static size_t join_path(char *dst, size_t cap, const char *dir, const char *rel) {
    size_t a = sb_strlen(dir), b = sb_strlen(rel);
    if (a + b + 2 >= cap) return 0;
    sb_memcpy(dst, dir, a);
    if (a > 0 && dst[a - 1] != '\\' && dst[a - 1] != '/') dst[a++] = '\\';
    sb_memcpy(dst + a, rel, b + 1);
    return a + b;
}

static void ensure_compiler(void) {
    if (g_d3d_compile) return;
    HMODULE mod = GetModuleHandleA("d3dcompiler_47.dll");
    if (!mod) mod = LoadLibraryA("d3dcompiler_47.dll");
    if (mod) {
        g_d3d_compile = (D3DCompileFn)GetProcAddress(mod, "D3DCompile");
    }
    if (!g_d3d_compile) {
        sb_log_str("[shader_pack] WARNING: d3dcompiler_47.dll D3DCompile not found");
    }
}

void *sb_compile_hlsl_file(const char *path, const char *entry, const char *profile) {
    ensure_compiler();
    if (!g_d3d_compile) return NULL;
    HANDLE h = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return NULL;
    DWORD total = 0;
    while (total + 1 < sizeof(g_hlsl_buf)) {
        DWORD chunk = 0;
        if (!ReadFile(h, g_hlsl_buf + total, (DWORD)(sizeof(g_hlsl_buf) - 1 - total), &chunk, NULL) || chunk == 0) {
            break;
        }
        total += chunk;
    }
    CloseHandle(h);
    if (!total) return NULL;
    g_hlsl_buf[total] = '\0';

    void *code = NULL;
    void *errors = NULL;
    HRESULT hr = g_d3d_compile(g_hlsl_buf, total, path, NULL, (void *)(uintptr_t)1,
                               entry, profile, 0x00008000u, 0, &code, &errors);
    if (FAILED(hr) || !code) {
        sb_log_pair("[shader_pack] HLSL compile failed: ", path);
        if (errors) {
            typedef void *(STDCALL *GetPtrFn)(void *);
            const char *msg = (const char *)((GetPtrFn)com_vtbl(errors)[3])(errors);
            if (msg) sb_log_str(msg);
            com_release(errors);
        }
        if (code) com_release(code);
        return NULL;
    }
    if (errors) com_release(errors);
    return code;
}

static void *create_vs_from_file(const char *rel, const char *entry) {
    char path[512];
    if (!join_path(path, sizeof(path), g_client_dir, rel)) return NULL;
    void *blob = sb_compile_hlsl_file(path, entry, "vs_5_0");
    if (!blob) return NULL;
    typedef void *(STDCALL *GetPtrFn)(void *);
    typedef size_t (STDCALL *GetSzFn)(void *);
    typedef HRESULT (STDCALL *CreateVSFn)(void *, const void *, size_t, void *, void **);
    const void *bc = ((GetPtrFn)com_vtbl(blob)[3])(blob);
    size_t sz = ((GetSzFn)com_vtbl(blob)[4])(blob);
    void *vs = NULL;
    HRESULT hr = ((CreateVSFn)com_vtbl(g_device)[12])(g_device, bc, sz, NULL, &vs);
    com_release(blob);
    return SUCCEEDED(hr) ? vs : NULL;
}

static void *create_ps_from_file(const char *rel, const char *entry) {
    char path[512];
    if (!join_path(path, sizeof(path), g_client_dir, rel)) return NULL;
    void *blob = sb_compile_hlsl_file(path, entry, "ps_5_0");
    if (!blob) return NULL;
    typedef void *(STDCALL *GetPtrFn)(void *);
    typedef size_t (STDCALL *GetSzFn)(void *);
    typedef HRESULT (STDCALL *CreatePSFn)(void *, const void *, size_t, void *, void **);
    const void *bc = ((GetPtrFn)com_vtbl(blob)[3])(blob);
    size_t sz = ((GetSzFn)com_vtbl(blob)[4])(blob);
    void *ps = NULL;
    HRESULT hr = ((CreatePSFn)com_vtbl(g_device)[15])(g_device, bc, sz, NULL, &ps);
    com_release(blob);
    return SUCCEEDED(hr) ? ps : NULL;
}

static void reload_shaders(void) {
    if (!g_device) return;
    void *vs = create_vs_from_file("shaders\\post_vs.hlsl", "VSMain");
    void *ps_ssao = create_ps_from_file("shaders\\ssao.hlsl", "PSMain");
    void *ps_ext = create_ps_from_file("shaders\\bloom_extract.hlsl", "PSMain");
    void *ps_blur = create_ps_from_file("shaders\\bloom_blur.hlsl", "PSMain");
    void *ps_comp = create_ps_from_file("shaders\\composite.hlsl", "PSMain");
    if (vs && ps_ssao && ps_ext && ps_blur && ps_comp) {
        release_ptr(&g_vs_quad);
        release_ptr(&g_ps_ssao);
        release_ptr(&g_ps_bloom_extract);
        release_ptr(&g_ps_bloom_blur);
        release_ptr(&g_ps_composite);
        g_vs_quad = vs;
        g_ps_ssao = ps_ssao;
        g_ps_bloom_extract = ps_ext;
        g_ps_bloom_blur = ps_blur;
        g_ps_composite = ps_comp;
        g_shaders_ready = 1;
        sb_log_str("[shader_pack] Shaders compiled and active");
    } else {
        release_ptr(&vs);
        release_ptr(&ps_ssao);
        release_ptr(&ps_ext);
        release_ptr(&ps_blur);
        release_ptr(&ps_comp);
        sb_log_str("[shader_pack] Shader reload kept previous state due to missing/failed HLSL");
    }
}

static void create_fixed_states(void) {
    if (!g_device || g_cbuffer) return;
    typedef HRESULT (STDCALL *CreateBufFn)(void *, const D3D11_BUFFER_DESC *, const D3D11_SUBRESOURCE_DATA *, void **);
    typedef HRESULT (STDCALL *CreateSampFn)(void *, const D3D11_SAMPLER_DESC *, void **);
    typedef HRESULT (STDCALL *CreateRSFn)(void *, const D3D11_RASTERIZER_DESC *, void **);
    typedef HRESULT (STDCALL *CreateDSFn)(void *, const D3D11_DEPTH_STENCIL_DESC *, void **);
    typedef HRESULT (STDCALL *CreateBlendFn)(void *, const D3D11_BLEND_DESC *, void **);

    D3D11_BUFFER_DESC bd;
    sb_zero(&bd, sizeof(bd));
    bd.ByteWidth = sizeof(PostParams);
    bd.Usage = D3D11_USAGE_DYNAMIC;
    bd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
    bd.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
    ((CreateBufFn)com_vtbl(g_device)[3])(g_device, &bd, NULL, &g_cbuffer);

    D3D11_SAMPLER_DESC sd;
    sb_zero(&sd, sizeof(sd));
    sd.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
    sd.AddressU = sd.AddressV = sd.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
    sd.ComparisonFunc = D3D11_COMPARISON_NEVER;
    sd.MaxLOD = 3.402823466e+38f;
    ((CreateSampFn)com_vtbl(g_device)[23])(g_device, &sd, &g_samp_linear);

    sd.Filter = D3D11_FILTER_MIN_MAG_MIP_POINT;
    ((CreateSampFn)com_vtbl(g_device)[23])(g_device, &sd, &g_samp_point);

    D3D11_RASTERIZER_DESC rd;
    sb_zero(&rd, sizeof(rd));
    rd.FillMode = D3D11_FILL_SOLID;
    rd.CullMode = D3D11_CULL_NONE;
    rd.DepthClipEnable = 1;
    ((CreateRSFn)com_vtbl(g_device)[22])(g_device, &rd, &g_rs_state);

    D3D11_DEPTH_STENCIL_DESC dsd;
    sb_zero(&dsd, sizeof(dsd));
    dsd.DepthEnable = 0;
    dsd.DepthFunc = D3D11_COMPARISON_ALWAYS;
    ((CreateDSFn)com_vtbl(g_device)[21])(g_device, &dsd, &g_ds_state);

    D3D11_BLEND_DESC bld;
    sb_zero(&bld, sizeof(bld));
    bld.RenderTarget[0].RenderTargetWriteMask = D3D11_COLOR_WRITE_ENABLE_ALL;
    ((CreateBlendFn)com_vtbl(g_device)[20])(g_device, &bld, &g_blend_state);
}

static void release_targets(void) {
    release_ptr(&g_scene_srv);
    release_ptr(&g_scene_tex);
    release_ptr(&g_depth_srv);
    release_ptr(&g_depth_copy);
    g_depth_fmt = g_depth_w = g_depth_h = 0;
    release_ptr(&g_ssao_srv);
    release_ptr(&g_ssao_rtv);
    release_ptr(&g_ssao_tex);
    release_ptr(&g_bloom_a_srv);
    release_ptr(&g_bloom_a_rtv);
    release_ptr(&g_bloom_a_tex);
    release_ptr(&g_bloom_b_srv);
    release_ptr(&g_bloom_b_rtv);
    release_ptr(&g_bloom_b_tex);
    g_width = g_height = g_target_fmt = 0;
}

static UINT typeless_to_color_srv(UINT fmt) {
    if (fmt == DXGI_FORMAT_R8G8B8A8_TYPELESS) return DXGI_FORMAT_R8G8B8A8_UNORM;
    if (fmt == DXGI_FORMAT_B8G8R8A8_TYPELESS) return DXGI_FORMAT_B8G8R8A8_UNORM;
    return fmt;
}

static int is_linear_hdr_format(UINT fmt) {
    /* R16G16B16A16_FLOAT(10), R11G11B10_FLOAT(26), R32G32B32A32_FLOAT(2) */
    return fmt == 10 || fmt == 26 || fmt == 2;
}

static int create_rt_pair(UINT w, UINT h, UINT fmt, void **tex, void **rtv, void **srv) {
    typedef HRESULT (STDCALL *CreateTexFn)(void *, const D3D11_TEXTURE2D_DESC *, const D3D11_SUBRESOURCE_DATA *, void **);
    typedef HRESULT (STDCALL *CreateRTVFn)(void *, void *, const D3D11_RENDER_TARGET_VIEW_DESC *, void **);
    typedef HRESULT (STDCALL *CreateSRVFn)(void *, void *, const D3D11_SHADER_RESOURCE_VIEW_DESC *, void **);
    D3D11_TEXTURE2D_DESC td;
    sb_zero(&td, sizeof(td));
    td.Width = w;
    td.Height = h;
    td.MipLevels = 1;
    td.ArraySize = 1;
    td.Format = fmt;
    td.SampleDesc.Count = 1;
    td.Usage = D3D11_USAGE_DEFAULT;
    td.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    if (FAILED(((CreateTexFn)com_vtbl(g_device)[5])(g_device, &td, NULL, tex))) return 0;
    if (FAILED(((CreateRTVFn)com_vtbl(g_device)[9])(g_device, *tex, NULL, rtv))) return 0;
    if (FAILED(((CreateSRVFn)com_vtbl(g_device)[7])(g_device, *tex, NULL, srv))) return 0;
    return 1;
}

static int ensure_targets(UINT w, UINT h, UINT target_fmt) {
    if (w < 64 || h < 64) return 0;
    if (g_width == w && g_height == h && g_target_fmt == target_fmt && g_scene_srv) return 1;
    release_targets();

    typedef HRESULT (STDCALL *CreateTexFn)(void *, const D3D11_TEXTURE2D_DESC *, const D3D11_SUBRESOURCE_DATA *, void **);
    typedef HRESULT (STDCALL *CreateSRVFn)(void *, void *, const D3D11_SHADER_RESOURCE_VIEW_DESC *, void **);

    D3D11_TEXTURE2D_DESC sd;
    sb_zero(&sd, sizeof(sd));
    sd.Width = w;
    sd.Height = h;
    sd.MipLevels = 1;
    sd.ArraySize = 1;
    sd.Format = target_fmt;
    sd.SampleDesc.Count = 1;
    sd.Usage = D3D11_USAGE_DEFAULT;
    sd.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    if (FAILED(((CreateTexFn)com_vtbl(g_device)[5])(g_device, &sd, NULL, &g_scene_tex))) {
        release_targets();
        return 0;
    }
    D3D11_SHADER_RESOURCE_VIEW_DESC srvd;
    sb_zero(&srvd, sizeof(srvd));
    srvd.Format = typeless_to_color_srv(target_fmt);
    srvd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D;
    srvd.Texture2D.MostDetailedMip = 0;
    srvd.Texture2D.MipLevels = 1;
    if (FAILED(((CreateSRVFn)com_vtbl(g_device)[7])(g_device, g_scene_tex, &srvd, &g_scene_srv))) {
        release_targets();
        return 0;
    }

    UINT hw = w / 2u ? w / 2u : 1u;
    UINT hh = h / 2u ? h / 2u : 1u;
    if (!create_rt_pair(hw, hh, DXGI_FORMAT_R8_UNORM, &g_ssao_tex, &g_ssao_rtv, &g_ssao_srv)
        || !create_rt_pair(hw, hh, DXGI_FORMAT_R16G16B16A16_FLOAT, &g_bloom_a_tex, &g_bloom_a_rtv, &g_bloom_a_srv)
        || !create_rt_pair(hw, hh, DXGI_FORMAT_R16G16B16A16_FLOAT, &g_bloom_b_tex, &g_bloom_b_rtv, &g_bloom_b_srv)) {
        release_targets();
        return 0;
    }
    g_width = w;
    g_height = h;
    g_target_fmt = target_fmt;
    sb_log_kv_int("[shader_pack] Render targets ready width=", (int32_t)w);
    sb_log_kv_int("[shader_pack] Render targets ready height=", (int32_t)h);
    sb_log_kv_int("[shader_pack] Target format=", (int32_t)target_fmt);
    return 1;
}

void sb_shader_pack_init(const char *client_dir) {
    size_t n = sb_strlen(client_dir);
    if (n >= sizeof(g_client_dir)) n = sizeof(g_client_dir) - 1;
    sb_memcpy(g_client_dir, client_dir, n);
    g_client_dir[n] = '\0';
    g_start_tick = GetTickCount();
}

static void release_device_objects(void) {
    release_ptr(&g_vs_quad);
    release_ptr(&g_ps_ssao);
    release_ptr(&g_ps_bloom_extract);
    release_ptr(&g_ps_bloom_blur);
    release_ptr(&g_ps_composite);
    release_ptr(&g_cbuffer);
    release_ptr(&g_samp_linear);
    release_ptr(&g_samp_point);
    release_ptr(&g_rs_state);
    release_ptr(&g_ds_state);
    release_ptr(&g_blend_state);
    g_shaders_ready = 0;
    g_last_logged_mode = -1;
}

void sb_shader_pack_attach_device(void *device, void *context) {
    if (g_device == device && g_context == context) return;
    release_targets();
    release_device_objects();
    g_device = device;
    g_context = context;
    create_fixed_states();
    reload_shaders();
}

void sb_shader_pack_on_resize(void) {
    release_targets();
}

void sb_shader_pack_set_depth_reversed(int reversed) {
    if (g_depth_reversed != reversed) {
        g_depth_reversed = reversed;
        sb_log_kv_int("[shader_pack] Depth polarity reversed=", reversed);
    }
}

void sb_shader_pack_capture_depth(void *context, void *depth_tex, UINT depth_fmt) {
    if (!g_device || !context || !depth_tex) return;
    UINT srv_fmt = 0;
    if (depth_fmt == DXGI_FORMAT_R24G8_TYPELESS || depth_fmt == DXGI_FORMAT_D24_UNORM_S8_UINT) {
        srv_fmt = DXGI_FORMAT_R24_UNORM_X8_TYPELESS;
    } else if (depth_fmt == DXGI_FORMAT_R32_TYPELESS || depth_fmt == DXGI_FORMAT_D32_FLOAT) {
        srv_fmt = DXGI_FORMAT_R32_FLOAT;
    } else {
        return;
    }

    typedef void (STDCALL *GetDescFn)(void *, D3D11_TEXTURE2D_DESC *);
    D3D11_TEXTURE2D_DESC desc;
    ((GetDescFn)com_vtbl(depth_tex)[10])(depth_tex, &desc);
    if (desc.Width < 640 || desc.Height < 360 || desc.SampleDesc.Count != 1) return;

    if (!g_depth_copy || g_depth_fmt != desc.Format || g_depth_w != desc.Width || g_depth_h != desc.Height) {
        release_ptr(&g_depth_srv);
        release_ptr(&g_depth_copy);
        typedef HRESULT (STDCALL *CreateTexFn)(void *, const D3D11_TEXTURE2D_DESC *, const D3D11_SUBRESOURCE_DATA *, void **);
        typedef HRESULT (STDCALL *CreateSRVFn)(void *, void *, const D3D11_SHADER_RESOURCE_VIEW_DESC *, void **);
        D3D11_TEXTURE2D_DESC td = desc;
        td.Usage = D3D11_USAGE_DEFAULT;
        td.BindFlags = D3D11_BIND_SHADER_RESOURCE;
        td.CPUAccessFlags = 0;
        td.MiscFlags = 0;
        if (FAILED(((CreateTexFn)com_vtbl(g_device)[5])(g_device, &td, NULL, &g_depth_copy))) return;
        D3D11_SHADER_RESOURCE_VIEW_DESC srvd;
        sb_zero(&srvd, sizeof(srvd));
        srvd.Format = srv_fmt;
        srvd.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D;
        srvd.Texture2D.MostDetailedMip = 0;
        srvd.Texture2D.MipLevels = 1;
        if (FAILED(((CreateSRVFn)com_vtbl(g_device)[7])(g_device, g_depth_copy, &srvd, &g_depth_srv))) {
            release_ptr(&g_depth_copy);
            return;
        }
        g_depth_fmt = desc.Format;
        g_depth_w = desc.Width;
        g_depth_h = desc.Height;
        sb_log_kv_int("[shader_pack] Live depth SRV captured fmt=", (int32_t)desc.Format);
        sb_log_kv_int("[shader_pack] Live depth width=", (int32_t)desc.Width);
    }

    typedef void (STDCALL *CopyResFn)(void *, void *, void *);
    ((CopyResFn)com_vtbl(context)[47])(context, g_depth_copy, depth_tex);
    g_depth_ready_this_frame = 1;
}

static void poll_hotkeys(void) {
    /* VK_F9=0x78, VK_F10=0x79, VK_F11=0x7A, VK_F12=0x7B */
    int f9 = (GetAsyncKeyState(0x78) & 0x8000) != 0;
    int f10 = (GetAsyncKeyState(0x79) & 0x8000) != 0;
    int f11 = (GetAsyncKeyState(0x7A) & 0x8000) != 0;
    int f12 = (GetAsyncKeyState(0x7B) & 0x8000) != 0;
    if (f9 && !g_prev_f9) {
        g_enabled = !g_enabled;
        sb_log_kv_int("[shader_pack] F9 toggle enabled=", g_enabled);
    }
    if (f10 && !g_prev_f10) {
        sb_log_str("[shader_pack] F10 hot-reloading HLSL shaders...");
        reload_shaders();
    }
    if (f11 && !g_prev_f11) {
        g_preset = (g_preset + 1) % 3;
        sb_log_kv_int("[shader_pack] F11 preset=", g_preset);
    }
    if (f12 && !g_prev_f12) {
        g_trace_requested = 1;
        sb_log_str("[shader_pack] F12 capturing 1-frame render-pass trace...");
    }
    g_prev_f9 = f9;
    g_prev_f10 = f10;
    g_prev_f11 = f11;
    g_prev_f12 = f12;
}

int sb_shader_pack_consume_trace_request(void) {
    if (!g_trace_requested) return 0;
    g_trace_requested = 0;
    return 1;
}

static void update_cbuffer(float blur_radius) {
    typedef HRESULT (STDCALL *MapFn)(void *, void *, UINT, UINT, UINT, D3D11_MAPPED_SUBRESOURCE *);
    typedef void (STDCALL *UnmapFn)(void *, void *, UINT);
    D3D11_MAPPED_SUBRESOURCE mapped;
    if (FAILED(((MapFn)com_vtbl(g_context)[14])(g_context, g_cbuffer, 0, D3D11_MAP_WRITE_DISCARD, 0, &mapped))) {
        return;
    }
    PostParams *p = (PostParams *)mapped.pData;
    sb_zero(p, sizeof(*p));
    p->inv_res[0] = 1.0f / (float)g_width;
    p->inv_res[1] = 1.0f / (float)g_height;
    p->has_depth = (g_depth_ready_this_frame && g_depth_srv && g_depth_w == g_width && g_depth_h == g_height) ? 1.0f : 0.0f;
    p->blur_radius = blur_radius;
    p->preset_id = (float)g_preset;
    p->time_sec = (float)(GetTickCount() - g_start_tick) * 0.001f;
    p->depth_reversed = g_depth_reversed ? 1.0f : 0.0f;
    p->is_hdr_target = is_linear_hdr_format(g_target_fmt) ? 1.0f : 0.0f;
    p->cutscene_letterbox = g_cutscene_letterbox;
    p->cutscene_rush = g_cutscene_rush;
    p->cutscene_flash = g_cutscene_flash;
    p->cutscene_only = g_enabled ? 0.0f : 1.0f;

    if (g_preset == 0) {
        /* 0: Balanced Filmic (ACES + crisp Bloom + Depth SSAO) */
        p->bloom_thresh = 0.78f;
        p->bloom_knee = 0.35f;
        p->bloom_intensity = 0.34f;
        p->ssao_strength = 0.48f;
        p->exposure = 1.04f;
        p->contrast = 1.06f;
        p->saturation = 1.08f;
        p->night_tint = 0.0f;
    } else if (g_preset == 1) {
        /* 1: Night Cyber (deep shadows, cool mood, strong neon glow) */
        p->bloom_thresh = 0.58f;
        p->bloom_knee = 0.30f;
        p->bloom_intensity = 0.75f;
        p->ssao_strength = 0.62f;
        p->exposure = 0.84f;
        p->contrast = 1.18f;
        p->saturation = 1.16f;
        p->night_tint = 0.65f;
    } else {
        /* 2: Crisp Vanilla+ (gentle ACES + SSAO, restrained bloom) */
        p->bloom_thresh = 0.88f;
        p->bloom_knee = 0.25f;
        p->bloom_intensity = 0.14f;
        p->ssao_strength = 0.42f;
        p->exposure = 1.01f;
        p->contrast = 1.03f;
        p->saturation = 1.03f;
        p->night_tint = 0.0f;
    }
    ((UnmapFn)com_vtbl(g_context)[15])(g_context, g_cbuffer, 0);
}

static void draw_fullscreen_pass(void *rtv, void *ps, void *const *srvs, UINT num_srvs, UINT w, UINT h, float blur_radius) {
    typedef void (STDCALL *SetRTFn)(void *, UINT, void *const *, void *);
    typedef void (STDCALL *SetVPFn)(void *, UINT, const D3D11_VIEWPORT *);
    typedef void (STDCALL *SetPSFn)(void *, void *, void *const *, UINT);
    typedef void (STDCALL *SetSRVFn)(void *, UINT, UINT, void *const *);
    typedef void (STDCALL *DrawFn)(void *, UINT, UINT);

    void *null_srvs[4] = { NULL, NULL, NULL, NULL };
    ((SetSRVFn)com_vtbl(g_context)[8])(g_context, 0, 4, null_srvs);

    update_cbuffer(blur_radius);
    D3D11_VIEWPORT vp = { 0.0f, 0.0f, (float)w, (float)h, 0.0f, 1.0f };
    ((SetVPFn)com_vtbl(g_context)[44])(g_context, 1, &vp);
    ((SetRTFn)com_vtbl(g_context)[33])(g_context, 1, &rtv, NULL);
    ((SetPSFn)com_vtbl(g_context)[9])(g_context, ps, NULL, 0);
    ((SetSRVFn)com_vtbl(g_context)[8])(g_context, 0, num_srvs, srvs);
    ((DrawFn)com_vtbl(g_context)[13])(g_context, 3, 0);
    ((SetSRVFn)com_vtbl(g_context)[8])(g_context, 0, 4, null_srvs);
}

void sb_shader_pack_set_cutscene(float letterbox, float jojo_rush, float impact_flash) {
    g_cutscene_letterbox = letterbox;
    g_cutscene_rush = jojo_rush;
    g_cutscene_flash = impact_flash;
}

void sb_shader_pack_apply(void *swapchain, void *target_rtv, void *target_tex, int pre_hud) {
    int cutscene_active = (g_cutscene_letterbox > 0.001f || g_cutscene_rush > 0.001f || g_cutscene_flash > 0.001f);
    if (g_applied_this_frame || !g_device || !g_context || !g_shaders_ready || (!g_enabled && !cutscene_active)) return;

    void *owned_tex = NULL;
    void *owned_rtv = NULL;
    if (!target_tex && swapchain) {
        static const GUID iid_tex2d = { 0x6f15aaf2u, 0xd208u, 0x4e89u, {0x9a,0xb4,0x48,0x95,0x35,0xd3,0x4f,0x9c} };
        typedef HRESULT (STDCALL *GetBufFn)(void *, UINT, const GUID *, void **);
        if (FAILED(((GetBufFn)com_vtbl(swapchain)[9])(swapchain, 0, &iid_tex2d, &owned_tex))) return;
        target_tex = owned_tex;
    }
    if (!target_tex) return;

    typedef void (STDCALL *GetDescFn)(void *, D3D11_TEXTURE2D_DESC *);
    D3D11_TEXTURE2D_DESC desc;
    ((GetDescFn)com_vtbl(target_tex)[10])(target_tex, &desc);
    if (!ensure_targets(desc.Width, desc.Height, desc.Format)) {
        release_ptr(&owned_tex);
        return;
    }

    if (!target_rtv) {
        typedef HRESULT (STDCALL *CreateRTVFn)(void *, void *, const D3D11_RENDER_TARGET_VIEW_DESC *, void **);
        D3D11_RENDER_TARGET_VIEW_DESC rtvd;
        sb_zero(&rtvd, sizeof(rtvd));
        rtvd.Format = typeless_to_color_srv(desc.Format);
        rtvd.ViewDimension = D3D11_RTV_DIMENSION_TEXTURE2D;
        if (FAILED(((CreateRTVFn)com_vtbl(g_device)[9])(g_device, target_tex, &rtvd, &owned_rtv))) {
            release_ptr(&owned_tex);
            return;
        }
        target_rtv = owned_rtv;
    }

    typedef void (STDCALL *OMGetRTFn)(void *, UINT, void **, void **);
    typedef void (STDCALL *OMGetBlendFn)(void *, void **, float[4], UINT *);
    typedef void (STDCALL *OMGetDSFn)(void *, void **, UINT *);
    typedef void (STDCALL *RSGetStateFn)(void *, void **);
    typedef void (STDCALL *RSGetVPFn)(void *, UINT *, D3D11_VIEWPORT *);
    typedef void (STDCALL *VSGetFn)(void *, void **, void **, UINT *);
    typedef void (STDCALL *PSGetFn)(void *, void **, void **, UINT *);
    typedef void (STDCALL *PSGetSRVFn)(void *, UINT, UINT, void **);
    typedef void (STDCALL *PSGetSampFn)(void *, UINT, UINT, void **);
    typedef void (STDCALL *PSGetCBFn)(void *, UINT, UINT, void **);
    typedef void (STDCALL *IAGetILFn)(void *, void **);
    typedef void (STDCALL *IAGetTopoFn)(void *, UINT *);

    void *old_rtvs[4] = {0}, *old_dsv = NULL, *old_blend = NULL, *old_ds = NULL, *old_rs = NULL;
    void *old_vs = NULL, *old_ps = NULL, *old_srvs[4] = {0}, *old_samps[2] = {0}, *old_cb = NULL, *old_il = NULL;
    float old_bf[4] = {0};
    UINT old_sm = 0xFFFFFFFFu, old_stref = 0, old_nvp = 1, old_topo = 0, zero_ci = 0;
    D3D11_VIEWPORT old_vp;
    sb_zero(&old_vp, sizeof(old_vp));

    ((OMGetRTFn)com_vtbl(g_context)[89])(g_context, 4, old_rtvs, &old_dsv);
    ((OMGetBlendFn)com_vtbl(g_context)[91])(g_context, &old_blend, old_bf, &old_sm);
    ((OMGetDSFn)com_vtbl(g_context)[92])(g_context, &old_ds, &old_stref);
    ((RSGetStateFn)com_vtbl(g_context)[94])(g_context, &old_rs);
    ((RSGetVPFn)com_vtbl(g_context)[95])(g_context, &old_nvp, &old_vp);
    ((VSGetFn)com_vtbl(g_context)[76])(g_context, &old_vs, NULL, &zero_ci);
    zero_ci = 0;
    ((PSGetFn)com_vtbl(g_context)[74])(g_context, &old_ps, NULL, &zero_ci);
    ((PSGetSRVFn)com_vtbl(g_context)[73])(g_context, 0, 4, old_srvs);
    ((PSGetSampFn)com_vtbl(g_context)[75])(g_context, 0, 2, old_samps);
    ((PSGetCBFn)com_vtbl(g_context)[77])(g_context, 0, 1, &old_cb);
    ((IAGetILFn)com_vtbl(g_context)[78])(g_context, &old_il);
    ((IAGetTopoFn)com_vtbl(g_context)[83])(g_context, &old_topo);

    if (desc.SampleDesc.Count > 1) {
        typedef void (STDCALL *ResolveFn)(void *, void *, UINT, void *, UINT, UINT);
        ((ResolveFn)com_vtbl(g_context)[57])(g_context, g_scene_tex, 0, target_tex, 0, typeless_to_color_srv(desc.Format));
    } else {
        typedef void (STDCALL *CopyResFn)(void *, void *, void *);
        ((CopyResFn)com_vtbl(g_context)[47])(g_context, g_scene_tex, target_tex);
    }

    typedef void (STDCALL *SetILFn)(void *, void *);
    typedef void (STDCALL *SetTopoFn)(void *, UINT);
    typedef void (STDCALL *SetVSFn)(void *, void *, void *const *, UINT);
    typedef void (STDCALL *SetSampFn)(void *, UINT, UINT, void *const *);
    typedef void (STDCALL *SetCBFn)(void *, UINT, UINT, void *const *);
    typedef void (STDCALL *SetRSFn)(void *, void *);
    typedef void (STDCALL *SetDSFn)(void *, void *, UINT);
    typedef void (STDCALL *SetBlendFn)(void *, void *, const float[4], UINT);

    float zero_bf[4] = {0, 0, 0, 0};
    void *samps[2] = { g_samp_linear, g_samp_point };
    ((SetILFn)com_vtbl(g_context)[17])(g_context, NULL);
    ((SetTopoFn)com_vtbl(g_context)[24])(g_context, D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    ((SetVSFn)com_vtbl(g_context)[11])(g_context, g_vs_quad, NULL, 0);
    ((SetSampFn)com_vtbl(g_context)[10])(g_context, 0, 2, samps);
    ((SetCBFn)com_vtbl(g_context)[16])(g_context, 0, 1, &g_cbuffer);
    ((SetRSFn)com_vtbl(g_context)[43])(g_context, g_rs_state);
    ((SetDSFn)com_vtbl(g_context)[36])(g_context, g_ds_state, 0);
    ((SetBlendFn)com_vtbl(g_context)[35])(g_context, g_blend_state, zero_bf, 0xFFFFFFFFu);

    UINT hw = g_width / 2u ? g_width / 2u : 1u;
    UINT hh = g_height / 2u ? g_height / 2u : 1u;

    int depth_active = (g_depth_ready_this_frame && g_depth_srv && g_depth_w == g_width && g_depth_h == g_height);
    if (depth_active) {
        void *ssao_in[1] = { g_depth_srv };
        draw_fullscreen_pass(g_ssao_rtv, g_ps_ssao, ssao_in, 1, hw, hh, 1.0f);
    }

    void *ext_in[1] = { g_scene_srv };
    draw_fullscreen_pass(g_bloom_a_rtv, g_ps_bloom_extract, ext_in, 1, hw, hh, 1.0f);
    void *blur_a[1] = { g_bloom_a_srv };
    void *blur_b[1] = { g_bloom_b_srv };
    draw_fullscreen_pass(g_bloom_b_rtv, g_ps_bloom_blur, blur_a, 1, hw, hh, 1.5f);
    draw_fullscreen_pass(g_bloom_a_rtv, g_ps_bloom_blur, blur_b, 1, hw, hh, 3.0f);
    draw_fullscreen_pass(g_bloom_b_rtv, g_ps_bloom_blur, blur_a, 1, hw, hh, 5.0f);

    void *comp_in[3] = { g_scene_srv, g_bloom_b_srv, g_ssao_srv };
    draw_fullscreen_pass(target_rtv, g_ps_composite, comp_in, 3, g_width, g_height, 1.0f);

    typedef void (STDCALL *OMSetRTFn)(void *, UINT, void *const *, void *);
    typedef void (STDCALL *RSSetVPFn)(void *, UINT, const D3D11_VIEWPORT *);
    typedef void (STDCALL *PSSetFn)(void *, void *, void *const *, UINT);
    typedef void (STDCALL *PSSetSRVFn)(void *, UINT, UINT, void *const *);

    ((OMSetRTFn)com_vtbl(g_context)[33])(g_context, 4, old_rtvs, old_dsv);
    ((SetBlendFn)com_vtbl(g_context)[35])(g_context, old_blend, old_bf, old_sm);
    ((SetDSFn)com_vtbl(g_context)[36])(g_context, old_ds, old_stref);
    ((SetRSFn)com_vtbl(g_context)[43])(g_context, old_rs);
    if (old_nvp) ((RSSetVPFn)com_vtbl(g_context)[44])(g_context, 1, &old_vp);
    ((SetVSFn)com_vtbl(g_context)[11])(g_context, old_vs, NULL, 0);
    ((PSSetFn)com_vtbl(g_context)[9])(g_context, old_ps, NULL, 0);
    ((PSSetSRVFn)com_vtbl(g_context)[8])(g_context, 0, 4, old_srvs);
    ((SetSampFn)com_vtbl(g_context)[10])(g_context, 0, 2, old_samps);
    ((SetCBFn)com_vtbl(g_context)[16])(g_context, 0, 1, &old_cb);
    ((SetILFn)com_vtbl(g_context)[17])(g_context, old_il);
    ((SetTopoFn)com_vtbl(g_context)[24])(g_context, old_topo);

    for (int i = 0; i < 4; i++) {
        release_ptr(&old_rtvs[i]);
        release_ptr(&old_srvs[i]);
    }
    release_ptr(&old_dsv);
    release_ptr(&old_blend);
    release_ptr(&old_ds);
    release_ptr(&old_rs);
    release_ptr(&old_vs);
    release_ptr(&old_ps);
    release_ptr(&old_samps[0]);
    release_ptr(&old_samps[1]);
    release_ptr(&old_cb);
    release_ptr(&old_il);
    release_ptr(&owned_rtv);
    release_ptr(&owned_tex);

    g_applied_this_frame = 1;
    int mode_tag = (pre_hud ? 2 : 0) | (depth_active ? 1 : 0);
    if (g_last_logged_mode != mode_tag) {
        g_last_logged_mode = mode_tag;
        sb_log_kv_int("[shader_pack] Active mode pre_hud=", pre_hud);
        sb_log_kv_int("[shader_pack] Active mode ssao_depth=", depth_active);
    }
}

void sb_shader_pack_end_frame(void) {
    poll_hotkeys();
    g_applied_this_frame = 0;
    g_depth_ready_this_frame = 0;
}

int sb_shader_pack_try_override_ps(void *device, const void *bytecode, size_t len, uint64_t hash, void **out_ps) {
    (void)device;
    (void)bytecode;
    (void)len;
    static const char hex[] = "0123456789abcdef";
    char rel[64] = "shaders\\overrides\\ps_";
    size_t pos = sb_strlen(rel);
    for (int i = 15; i >= 0; i--) {
        rel[pos + (size_t)(15 - i)] = hex[(hash >> (i * 4)) & 0xFu];
    }
    pos += 16;
    sb_memcpy(rel + pos, ".hlsl", 6);

    char path[512];
    if (!join_path(path, sizeof(path), g_client_dir, rel)) return 0;
    if (GetFileAttributesA(path) == INVALID_FILE_ATTRIBUTES) return 0;

    void *blob = sb_compile_hlsl_file(path, "PSMain", "ps_5_0");
    if (!blob) return 0;
    *out_ps = blob;
    sb_log_kv_u64("[shader_pack] Active DXBC PS override hash=", hash);
    return 1;
}
