#include "dx11_hook.h"
#include "log.h"
#include "patcher.h"
#include "shader_pack.h"
#include "flight_hud.h"
#include "fps_unlock.h"

typedef HRESULT (STDCALL *CreateTexture2DFn)(void *, const D3D11_TEXTURE2D_DESC *, const D3D11_SUBRESOURCE_DATA *, void **);
typedef HRESULT (STDCALL *CreateDSVFn)(void *, void *, const D3D11_DEPTH_STENCIL_VIEW_DESC *, void **);
typedef HRESULT (STDCALL *CreatePSFn)(void *, const void *, size_t, void *, void **);
typedef HRESULT (STDCALL *CreateDSSFn)(void *, const D3D11_DEPTH_STENCIL_DESC *, void **);
typedef void    (STDCALL *DrawIndexedFn)(void *, UINT, UINT, INT);
typedef void    (STDCALL *DrawFn)(void *, UINT, UINT);
typedef void    (STDCALL *DrawIndexedInstFn)(void *, UINT, UINT, UINT, INT, UINT);
typedef void    (STDCALL *DrawInstFn)(void *, UINT, UINT, UINT, UINT);
typedef void    (STDCALL *OMSetRTFn)(void *, UINT, void *const *, void *);
typedef void    (STDCALL *OMSetDSSFn)(void *, void *, UINT);
typedef void    (STDCALL *ClearDSVFn)(void *, void *, UINT, FLOAT, uint8_t);
typedef HRESULT (STDCALL *CreateSwapChainFn)(void *, void *, void *, void **);
typedef HRESULT (STDCALL *CreateSwapChainHwndFn)(void *, void *, HWND, const void *, const void *, void *, void **);
typedef HRESULT (STDCALL *PresentFn)(void *, UINT, UINT);
typedef HRESULT (STDCALL *ResizeBuffersFn)(void *, UINT, UINT, UINT, UINT, UINT);

static CreateTexture2DFn     g_orig_create_tex2d = NULL;
static CreateDSVFn           g_orig_create_dsv = NULL;
static CreatePSFn            g_orig_create_ps = NULL;
static CreateDSSFn           g_orig_create_dss = NULL;
static DrawIndexedFn         g_orig_draw_indexed = NULL;
static DrawFn                g_orig_draw = NULL;
static DrawIndexedInstFn     g_orig_draw_indexed_inst = NULL;
static DrawInstFn            g_orig_draw_inst = NULL;
static OMSetRTFn             g_orig_om_set_rt = NULL;
static OMSetDSSFn            g_orig_om_set_dss = NULL;
static ClearDSVFn            g_orig_clear_dsv = NULL;
static CreateSwapChainFn     g_orig_create_sc = NULL;
static CreateSwapChainHwndFn g_orig_create_sc_hwnd = NULL;
static PresentFn             g_orig_present = NULL;
static ResizeBuffersFn       g_orig_resize = NULL;

static void *g_context = NULL;
static void *g_swapchain = NULL;
/* Identity only. A failed replacement can leave the old chain in use.
 * Never touch the old COM object until it supplies a live call again. */
static void *g_previous_swapchain = NULL;
static int   g_shaders_enabled = 0;
static UINT  g_bb_w = 0, g_bb_h = 0;

/* Track main fullscreen 3D render target + depth target pair for pre-HUD injection */
static void *g_scene_rtv = NULL;
static void *g_scene_tex = NULL;
static void *g_depth_tex = NULL;
static UINT  g_depth_fmt = 0;
static int   g_in_3d_pass = 0;
static int   g_depth_enabled = 1;
static int   g_3d_depth_draws = 0;
static int   g_total_draws_pass = 0;
static int   g_pre_hud_done = 0;
static int   g_in_hook = 0;
static int   g_trace_frame = 0;
static int   g_trace_passes = 0;
static uint32_t g_frame_count = 0;

#define MAX_UPGRADED_DEPTH 16
static struct {
    void *tex;
    UINT  orig_dsv_fmt;
} g_upgraded_depth[MAX_UPGRADED_DEPTH];

#define MAX_DSS_CACHE 128
static struct {
    void *dss;
    int   depth_enable;
} g_dss_cache[MAX_DSS_CACHE];
static int g_dss_count = 0;

static void record_dss(void *dss, int depth_enable) {
    if (!dss) return;
    for (int i = 0; i < g_dss_count; i++) {
        if (g_dss_cache[i].dss == dss) {
            g_dss_cache[i].depth_enable = depth_enable;
            return;
        }
    }
    int slot = (g_dss_count < MAX_DSS_CACHE) ? g_dss_count++ : (g_dss_count - 1);
    g_dss_cache[slot].dss = dss;
    g_dss_cache[slot].depth_enable = depth_enable;
}

static int query_dss_depth_enable(void *dss) {
    if (!dss) return 1; /* D3D11 default DepthStencilState has DepthEnable = TRUE */
    for (int i = 0; i < g_dss_count; i++) {
        if (g_dss_cache[i].dss == dss) return g_dss_cache[i].depth_enable;
    }
    /* Query ID3D11DepthStencilState::GetDesc (vtable slot 7) for states created before hook */
    typedef void (STDCALL *GetDSSDescFn)(void *, D3D11_DEPTH_STENCIL_DESC *);
    D3D11_DEPTH_STENCIL_DESC desc;
    sb_zero(&desc, sizeof(desc));
    ((GetDSSDescFn)com_vtbl(dss)[7])(dss, &desc);
    int en = desc.DepthEnable ? 1 : 0;
    record_dss(dss, en);
    return en;
}

static void record_upgraded_depth(void *tex, UINT orig_fmt) {
    for (int i = 0; i < MAX_UPGRADED_DEPTH; i++) {
        if (!g_upgraded_depth[i].tex || g_upgraded_depth[i].tex == tex) {
            g_upgraded_depth[i].tex = tex;
            g_upgraded_depth[i].orig_dsv_fmt = orig_fmt;
            return;
        }
    }
    g_upgraded_depth[0].tex = tex;
    g_upgraded_depth[0].orig_dsv_fmt = orig_fmt;
}

static UINT find_upgraded_dsv_fmt(void *tex) {
    for (int i = 0; i < MAX_UPGRADED_DEPTH; i++) {
        if (g_upgraded_depth[i].tex == tex) return g_upgraded_depth[i].orig_dsv_fmt;
    }
    return 0;
}

static void swap_com(void **slot, void *next) {
    if (*slot == next) return;
    if (*slot) com_release(*slot);
    *slot = next;
    if (*slot) com_addref(*slot);
}

static int is_texture2d(void *res) {
    if (!res) return 0;
    typedef void (STDCALL *GetTypeFn)(void *, UINT *);
    UINT dim = 0;
    ((GetTypeFn)com_vtbl(res)[7])(res, &dim);
    return dim == 3u; /* D3D11_RESOURCE_DIMENSION_TEXTURE2D */
}

static void clear_tracked_scene(void) {
    swap_com(&g_scene_rtv, NULL);
    swap_com(&g_scene_tex, NULL);
    swap_com(&g_depth_tex, NULL);
    g_depth_fmt = 0;
    g_in_3d_pass = 0;
    g_3d_depth_draws = 0;
    g_pre_hud_done = 0;
}

static void refresh_bb_size(void) {
    if (!g_swapchain) return;
    static const GUID iid_tex2d = { 0x6f15aaf2u, 0xd208u, 0x4e89u, {0x9a,0xb4,0x48,0x95,0x35,0xd3,0x4f,0x9c} };
    typedef HRESULT (STDCALL *GetBufFn)(void *, UINT, const GUID *, void **);
    typedef void (STDCALL *GetDescFn)(void *, D3D11_TEXTURE2D_DESC *);
    void *bb = NULL;
    if (SUCCEEDED(((GetBufFn)com_vtbl(g_swapchain)[9])(g_swapchain, 0, &iid_tex2d, &bb)) && bb) {
        D3D11_TEXTURE2D_DESC d;
        ((GetDescFn)com_vtbl(bb)[10])(bb, &d);
        g_bb_w = d.Width;
        g_bb_h = d.Height;
        com_release(bb);
    }
}

static void trigger_pre_hud_if_ready(void *ctx, const char *reason) {
    if (g_pre_hud_done || !g_scene_rtv || !g_scene_tex || g_3d_depth_draws < 12) return;
    if (g_trace_frame) {
        sb_log_pair("[trace] PRE-HUD trigger via ", reason);
        sb_log_kv_int("  3d_depth_draws=", g_3d_depth_draws);
        sb_log_kv_int("  depth_fmt=", (int32_t)g_depth_fmt);
    }
    g_in_hook = 1;
    if (g_depth_tex) {
        sb_shader_pack_capture_depth(ctx, g_depth_tex, g_depth_fmt);
    }
    sb_shader_pack_apply(g_swapchain, g_scene_rtv, g_scene_tex, 1);
    g_pre_hud_done = 1;
    g_in_hook = 0;
}

static HRESULT STDCALL hook_create_tex2d(void *self, const D3D11_TEXTURE2D_DESC *desc,
                                         const D3D11_SUBRESOURCE_DATA *init, void **out_tex) {
    if (!g_in_hook && desc && !init
        && (desc->BindFlags & D3D11_BIND_DEPTH_STENCIL)
        && desc->SampleDesc.Count == 1
        && desc->Width >= 640 && desc->Height >= 360) {
        UINT typeless = 0, orig_dsv = 0;
        if (desc->Format == DXGI_FORMAT_D24_UNORM_S8_UINT || desc->Format == DXGI_FORMAT_R24G8_TYPELESS) {
            typeless = DXGI_FORMAT_R24G8_TYPELESS;
            orig_dsv = DXGI_FORMAT_D24_UNORM_S8_UINT;
        } else if (desc->Format == DXGI_FORMAT_D32_FLOAT || desc->Format == DXGI_FORMAT_R32_TYPELESS) {
            typeless = DXGI_FORMAT_R32_TYPELESS;
            orig_dsv = DXGI_FORMAT_D32_FLOAT;
        }
        if (typeless) {
            D3D11_TEXTURE2D_DESC mod = *desc;
            mod.Format = typeless;
            mod.BindFlags |= D3D11_BIND_SHADER_RESOURCE;
            HRESULT hr = g_orig_create_tex2d(self, &mod, init, out_tex);
            if (SUCCEEDED(hr) && out_tex && *out_tex) {
                record_upgraded_depth(*out_tex, orig_dsv);
                sb_log_kv_int("[dx11] Depth texture upgraded for SRV width=", (int32_t)desc->Width);
                return hr;
            }
        }
    }
    return g_orig_create_tex2d(self, desc, init, out_tex);
}

static HRESULT STDCALL hook_create_dsv(void *self, void *res,
                                       const D3D11_DEPTH_STENCIL_VIEW_DESC *desc, void **out_dsv) {
    if (!g_in_hook && res && !desc) {
        UINT dsv_fmt = find_upgraded_dsv_fmt(res);
        if (dsv_fmt) {
            D3D11_DEPTH_STENCIL_VIEW_DESC fixed;
            sb_zero(&fixed, sizeof(fixed));
            fixed.Format = dsv_fmt;
            fixed.ViewDimension = D3D11_DSV_DIMENSION_TEXTURE2D;
            return g_orig_create_dsv(self, res, &fixed, out_dsv);
        }
    }
    return g_orig_create_dsv(self, res, desc, out_dsv);
}

static HRESULT STDCALL hook_create_dss(void *self, const D3D11_DEPTH_STENCIL_DESC *desc, void **out_dss) {
    HRESULT hr = g_orig_create_dss(self, desc, out_dss);
    if (!g_in_hook && SUCCEEDED(hr) && desc && out_dss && *out_dss) {
        record_dss(*out_dss, desc->DepthEnable ? 1 : 0);
    }
    return hr;
}

static HRESULT STDCALL hook_create_ps(void *self, const void *bc, size_t len, void *linkage, void **out_ps) {
    if (!g_in_hook && bc && len >= 32) {
        uint64_t hash = sb_fnv1a64(bc, len);
        void *override_blob = NULL;
        g_in_hook = 1;
        int replaced = sb_shader_pack_try_override_ps(self, bc, len, hash, &override_blob);
        g_in_hook = 0;
        if (replaced && override_blob) {
            typedef void *(STDCALL *GetPtrFn)(void *);
            typedef size_t (STDCALL *GetSzFn)(void *);
            const void *obc = ((GetPtrFn)com_vtbl(override_blob)[3])(override_blob);
            size_t osz = ((GetSzFn)com_vtbl(override_blob)[4])(override_blob);
            HRESULT hr = g_orig_create_ps(self, obc, osz, linkage, out_ps);
            com_release(override_blob);
            if (SUCCEEDED(hr)) return hr;
        }
    }
    return g_orig_create_ps(self, bc, len, linkage, out_ps);
}

static void on_draw(void *ctx) {
    if (g_in_hook) return;
    g_total_draws_pass++;
    if (!g_in_3d_pass) return;
    if (g_depth_enabled) {
        g_3d_depth_draws++;
    } else if (g_3d_depth_draws >= 12 && !g_pre_hud_done) {
        /* First DepthEnable=0 draw right after 3D scene -> this is the start of 2D HUD! */
        trigger_pre_hud_if_ready(ctx, "first_2d_draw");
    }
}

static void STDCALL hook_draw_indexed(void *self, UINT ic, UINT si, INT bv) {
    on_draw(self);
    g_orig_draw_indexed(self, ic, si, bv);
}

static void STDCALL hook_draw(void *self, UINT vc, UINT sv) {
    on_draw(self);
    g_orig_draw(self, vc, sv);
}

static void STDCALL hook_draw_indexed_inst(void *self, UINT ic, UINT inst, UINT si, INT bv, UINT sinst) {
    on_draw(self);
    g_orig_draw_indexed_inst(self, ic, inst, si, bv, sinst);
}

static void STDCALL hook_draw_inst(void *self, UINT vc, UINT inst, UINT sv, UINT sinst) {
    on_draw(self);
    g_orig_draw_inst(self, vc, inst, sv, sinst);
}

static void STDCALL hook_om_set_dss(void *self, void *dss, UINT stencil_ref) {
    if (!g_in_hook) {
        int en = query_dss_depth_enable(dss);
        if (g_trace_frame && g_in_3d_pass && en != g_depth_enabled) {
            sb_log_kv_int("[trace] OMSetDSS depth_enable=", en);
            sb_log_kv_int("  3d_depth_draws=", g_3d_depth_draws);
        }
        g_depth_enabled = en;
    }
    g_orig_om_set_dss(self, dss, stencil_ref);
}

static void STDCALL hook_clear_dsv(void *self, void *dsv, UINT flags, FLOAT depth, uint8_t stencil) {
    if (!g_in_hook && dsv && (flags & 1u)) {
        typedef void (STDCALL *GetResFn)(void *, void **);
        typedef void (STDCALL *GetDescFn)(void *, D3D11_TEXTURE2D_DESC *);
        void *dtex = NULL;
        ((GetResFn)com_vtbl(dsv)[7])(dsv, &dtex);
        if (dtex) {
            D3D11_TEXTURE2D_DESC dd;
            ((GetDescFn)com_vtbl(dtex)[10])(dtex, &dd);
            if (g_bb_w && dd.Width == g_bb_w && dd.Height == g_bb_h) {
                sb_shader_pack_set_depth_reversed(depth < 0.5f ? 1 : 0);
            }
            com_release(dtex);
        }
    }
    g_orig_clear_dsv(self, dsv, flags, depth, stencil);
}

static void STDCALL hook_om_set_rt(void *self, UINT num_views, void *const *rtvs, void *dsv) {
    if (!g_in_hook) {
        typedef void (STDCALL *GetResFn)(void *, void **);
        typedef void (STDCALL *GetDescFn)(void *, D3D11_TEXTURE2D_DESC *);

        void *rtex = NULL, *dtex = NULL;
        D3D11_TEXTURE2D_DESC rd, dd;
        sb_zero(&rd, sizeof(rd));
        sb_zero(&dd, sizeof(dd));
        if (num_views >= 1 && rtvs && rtvs[0]) {
            ((GetResFn)com_vtbl(rtvs[0])[7])(rtvs[0], &rtex);
            if (rtex && is_texture2d(rtex)) ((GetDescFn)com_vtbl(rtex)[10])(rtex, &rd);
        }
        if (dsv) {
            ((GetResFn)com_vtbl(dsv)[7])(dsv, &dtex);
            if (dtex && is_texture2d(dtex)) ((GetDescFn)com_vtbl(dtex)[10])(dtex, &dd);
        }

        if (g_trace_frame && g_trace_passes < 32) {
            g_trace_passes++;
            sb_log_kv_int("[trace] OMSetRT pass#", g_trace_passes);
            sb_log_kv_int("  prev_draws_any=", g_total_draws_pass);
            sb_log_kv_int("  rt_w=", (int32_t)rd.Width);
            sb_log_kv_int("  rt_h=", (int32_t)rd.Height);
            sb_log_kv_int("  rt_fmt=", (int32_t)rd.Format);
            sb_log_kv_int("  rt_msaa=", (int32_t)rd.SampleDesc.Count);
            sb_log_kv_int("  dsv_w=", (int32_t)dd.Width);
            sb_log_kv_int("  dsv_h=", (int32_t)dd.Height);
            sb_log_kv_int("  dsv_fmt=", (int32_t)dd.Format);
            sb_log_kv_int("  dsv_msaa=", (int32_t)dd.SampleDesc.Count);
            sb_log_kv_int("  bb_w=", (int32_t)g_bb_w);
            sb_log_kv_int("  bb_h=", (int32_t)g_bb_h);
            sb_log_kv_int("  prev_3d_depth_draws=", g_3d_depth_draws);
        }
        g_total_draws_pass = 0;

        if (!g_bb_w || !g_bb_h) refresh_bb_size();

        /* Capture DAVA's 1x Z-prepass depth buffer (pass#7: rt=0, dsv=bb_w x bb_h, msaa=1, R32_TYPELESS) */
        if (!rtex && dtex && g_bb_w && g_bb_h
            && dd.Width == g_bb_w && dd.Height == g_bb_h && dd.SampleDesc.Count == 1) {
            swap_com(&g_depth_tex, dtex);
            g_depth_fmt = dd.Format;
        }

        /* Fullscreen 3D scene pass: supports BOTH 1x and MSAA (e.g. 4x MSAA in hangar/battle)! */
        int is_fullscreen_3d = (
            rtex && dtex && g_bb_w && g_bb_h
            && rd.Width == g_bb_w && rd.Height == g_bb_h
            && dd.Width == g_bb_w && dd.Height == g_bb_h
        );

        if (is_fullscreen_3d) {
            if (g_scene_tex != rtex) {
                swap_com(&g_scene_rtv, rtvs[0]);
                swap_com(&g_scene_tex, rtex);
            }
            /* Only replace depth if this pass's depth is single-sample; keep 1x Z-prepass depth for MSAA passes */
            if (dd.SampleDesc.Count == 1 && g_depth_tex != dtex) {
                swap_com(&g_depth_tex, dtex);
                g_depth_fmt = dd.Format;
            }
            g_in_3d_pass = 1;
        } else {
            if (g_in_3d_pass && !dsv) {
                trigger_pre_hud_if_ready(self, "rt_switch");
            }
            g_in_3d_pass = 0;
        }

        if (rtex) com_release(rtex);
        if (dtex) com_release(dtex);
    }
    g_orig_om_set_rt(self, num_views, rtvs, dsv);
}

static int active_swapchain(void *self) {
    if (!g_swapchain && self == g_previous_swapchain) {
        g_swapchain = self;
        g_previous_swapchain = NULL;
    }
    return self == g_swapchain;
}

static HRESULT STDCALL hook_present(void *self, UINT sync, UINT flags) {
    /* A COM vtable can be shared by other swapchains or an old device. */
    if (g_in_hook || !active_swapchain(self)) return g_orig_present(self, sync, flags);
    if (!(flags & SB_PRESENT_TEST)) {
        g_in_hook = 1;
        refresh_bb_size();
        if (g_shaders_enabled) {
            if (!g_pre_hud_done) {
                if (g_depth_tex && g_context) {
                    sb_shader_pack_capture_depth(g_context, g_depth_tex, g_depth_fmt);
                }
                sb_shader_pack_apply(self, NULL, NULL, 0);
            }
            sb_shader_pack_end_frame();
        }
        sb_flight_hud_render(g_context, self, g_bb_w, g_bb_h);
        g_frame_count++;
        if (g_shaders_enabled) {
            if (g_trace_frame) {
                sb_log_kv_int("[trace] frame end, last_pass_draws=", g_total_draws_pass);
                sb_log_kv_int("[trace] frame end, 3d_depth_draws=", g_3d_depth_draws);
                sb_log_kv_int("[trace] frame end, pre_hud_done=", g_pre_hud_done);
                sb_log_str("[trace] === end frame ===");
                g_trace_frame = 0;
                g_trace_passes = 0;
            }
            if (sb_shader_pack_consume_trace_request() || g_frame_count == 240u) {
                g_trace_frame = 1;
                g_trace_passes = 0;
            }
        }
        g_total_draws_pass = 0;
        clear_tracked_scene();
        g_in_hook = 0;
    }
    HRESULT hr = g_orig_present(self, sync, flags);
    if (self == g_swapchain) sb_fps_unlock_on_present(flags, hr);
    return hr;
}

static void prepare_swapchain_change(int unbind_rt) {
    sb_fps_unlock_reset();
    sb_shader_pack_on_resize();
    sb_flight_hud_on_resize();
    clear_tracked_scene();
    if (unbind_rt && g_context) {
        typedef void (STDCALL *OMSetRTFn)(void *, UINT, void *const *, void *);
        typedef void (STDCALL *FlushFn)(void *);
        ((OMSetRTFn)com_vtbl(g_context)[33])(g_context, 0, NULL, NULL);
        ((FlushFn)com_vtbl(g_context)[111])(g_context);
    }
    if (!unbind_rt) g_previous_swapchain = NULL; /* device change */
    else if (g_swapchain) g_previous_swapchain = g_swapchain;
    g_swapchain = NULL;
    g_bb_w = 0;
    g_bb_h = 0;
}

static HRESULT STDCALL hook_resize(void *self, UINT count, UINT w, UINT h, UINT fmt, UINT flags) {
    if (g_in_hook || !active_swapchain(self)) return g_orig_resize(self, count, w, h, fmt, flags);
    g_in_hook = 1;
    prepare_swapchain_change(1);
    HRESULT hr = g_orig_resize(self, count, w, h, fmt, flags);
    /* A failed ResizeBuffers leaves the original swapchain usable. */
    g_swapchain = self;
    g_previous_swapchain = NULL;
    if (SUCCEEDED(hr)) {
        refresh_bb_size();
    } else {
        sb_log_kv_hex("[dx11] ResizeBuffers failed hr=", (uint32_t)hr);
    }
    g_in_hook = 0;
    return hr;
}

static void hook_swapchain(void *sc) {
    if (!sc) return;
    g_swapchain = sc;
    g_previous_swapchain = NULL;
    refresh_bb_size();
    if (sb_hook_vtable(sc, 8, (void *)hook_present, (void **)&g_orig_present)) {
        sb_log_str("[dx11] Hooked IDXGISwapChain::Present");
    }
    sb_hook_vtable(sc, 13, (void *)hook_resize, (void **)&g_orig_resize);
}

static HRESULT STDCALL hook_create_sc(void *self, void *dev, void *desc, void **out_sc) {
    g_in_hook = 1;
    prepare_swapchain_change(1);
    g_in_hook = 0;
    HRESULT hr = g_orig_create_sc(self, dev, desc, out_sc);
    if (SUCCEEDED(hr) && out_sc && *out_sc) {
        sb_log_str("[dx11] Captured swapchain via IDXGIFactory::CreateSwapChain");
        hook_swapchain(*out_sc);
    } else if (FAILED(hr)) {
        sb_log_kv_hex("[dx11] CreateSwapChain failed hr=", (uint32_t)hr);
    }
    return hr;
}

static HRESULT STDCALL hook_create_sc_hwnd(void *self, void *dev, HWND hwnd, const void *desc,
                                           const void *fs, void *restrict_out, void **out_sc) {
    g_in_hook = 1;
    prepare_swapchain_change(1);
    g_in_hook = 0;
    HRESULT hr = g_orig_create_sc_hwnd(self, dev, hwnd, desc, fs, restrict_out, out_sc);
    if (SUCCEEDED(hr) && out_sc && *out_sc) {
        sb_log_str("[dx11] Captured swapchain via IDXGIFactory2::CreateSwapChainForHwnd");
        hook_swapchain(*out_sc);
    } else if (FAILED(hr)) {
        sb_log_kv_hex("[dx11] CreateSwapChainForHwnd failed hr=", (uint32_t)hr);
    }
    return hr;
}

static void hook_factory_from_device(void *device) {
    static const GUID iid_dxgi_dev = { 0x54ec77fau, 0x1377u, 0x44e6u, {0x8c,0x32,0x88,0xfd,0x5f,0x44,0xc8,0x4c} };
    static const GUID iid_factory  = { 0x7b7166ecu, 0x21c7u, 0x44aeu, {0xb2,0x1a,0xc9,0xae,0x32,0x1a,0xe3,0x69} };
    static const GUID iid_factory2 = { 0x50c83a1cu, 0xe072u, 0x4c48u, {0x87,0xb0,0x36,0x30,0xfa,0x36,0xa6,0xd0} };

    void *dxgi_dev = NULL, *adapter = NULL, *factory = NULL, *factory2 = NULL;
    if (FAILED(com_qi(device, &iid_dxgi_dev, &dxgi_dev)) || !dxgi_dev) return;

    typedef HRESULT (STDCALL *GetAdapterFn)(void *, void **);
    typedef HRESULT (STDCALL *GetParentFn)(void *, const GUID *, void **);
    if (SUCCEEDED(((GetAdapterFn)com_vtbl(dxgi_dev)[7])(dxgi_dev, &adapter)) && adapter) {
        if (SUCCEEDED(((GetParentFn)com_vtbl(adapter)[6])(adapter, &iid_factory, &factory)) && factory) {
            if (sb_hook_vtable(factory, 10, (void *)hook_create_sc, (void **)&g_orig_create_sc)) {
                sb_log_str("[dx11] Hooked IDXGIFactory::CreateSwapChain");
            }
            if (SUCCEEDED(com_qi(factory, &iid_factory2, &factory2)) && factory2) {
                sb_hook_vtable(factory2, 15, (void *)hook_create_sc_hwnd, (void **)&g_orig_create_sc_hwnd);
                com_release(factory2);
            }
            com_release(factory);
        }
        com_release(adapter);
    }
    com_release(dxgi_dev);
}

void sb_dx11_on_device_created(void *device, void *context, void *swapchain, int shaders_enabled) {
    if (!device) return;
    if (!context) {
        typedef void (STDCALL *GetImmFn)(void *, void **);
        ((GetImmFn)com_vtbl(device)[40])(device, &context);
        if (context) com_release(context);
    }
    g_shaders_enabled = shaders_enabled;
    prepare_swapchain_change(0);
    g_dss_count = 0;
    sb_zero(g_upgraded_depth, sizeof(g_upgraded_depth));
    g_context = context;
    if (g_shaders_enabled) {
        sb_log_str("[dx11] Attaching full shader-pack hooks to D3D11 device/context");
        sb_hook_vtable(device, 5, (void *)hook_create_tex2d, (void **)&g_orig_create_tex2d);
        sb_hook_vtable(device, 10, (void *)hook_create_dsv, (void **)&g_orig_create_dsv);
        sb_hook_vtable(device, 15, (void *)hook_create_ps, (void **)&g_orig_create_ps);
        sb_hook_vtable(device, 21, (void *)hook_create_dss, (void **)&g_orig_create_dss);
        if (context) {
            sb_hook_vtable(context, 12, (void *)hook_draw_indexed, (void **)&g_orig_draw_indexed);
            sb_hook_vtable(context, 13, (void *)hook_draw, (void **)&g_orig_draw);
            sb_hook_vtable(context, 20, (void *)hook_draw_indexed_inst, (void **)&g_orig_draw_indexed_inst);
            sb_hook_vtable(context, 21, (void *)hook_draw_inst, (void **)&g_orig_draw_inst);
            sb_hook_vtable(context, 33, (void *)hook_om_set_rt, (void **)&g_orig_om_set_rt);
            sb_hook_vtable(context, 36, (void *)hook_om_set_dss, (void **)&g_orig_om_set_dss);
            sb_hook_vtable(context, 53, (void *)hook_clear_dsv, (void **)&g_orig_clear_dsv);
        }
        sb_shader_pack_attach_device(device, context);
    } else {
        sb_log_str("[dx11] Attaching lightweight Present hook for flight HUD and frame pacing");
    }
    if (swapchain) {
        hook_swapchain(swapchain);
    } else {
        hook_factory_from_device(device);
    }
}
