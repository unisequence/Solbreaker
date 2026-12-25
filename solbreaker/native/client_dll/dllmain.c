#include "battle_settings_bridge.h"
#include "core_patches.h"
#include "dx11_hook.h"
#include "log.h"
#include "patcher.h"
#include "recon_bridge.h"
#include "sandbox_bridge.h"
#include "shader_pack.h"
#include "wheel_steer.h"
#include "double_recoil.h"
#include "fps_unlock.h"
#include "win32_min.h"

/* Freestanding MSVC i386 runtime support symbols (zero CRT dependency). */
int _fltused = 0;

void *memcpy(void *dst, const void *src, size_t n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (size_t i = 0; i < n; i++) d[i] = s[i];
    return dst;
}

void *memset(void *dst, int val, size_t n) {
    uint8_t *d = (uint8_t *)dst;
    for (size_t i = 0; i < n; i++) d[i] = (uint8_t)val;
    return dst;
}

int memcmp(const void *a, const void *b, size_t n) {
    const uint8_t *pa = (const uint8_t *)a;
    const uint8_t *pb = (const uint8_t *)b;
    for (size_t i = 0; i < n; i++) {
        if (pa[i] != pb[i]) return (int)pa[i] - (int)pb[i];
    }
    return 0;
}

static HMODULE g_real_d3d11 = NULL;
static int g_is_game = 0;
static char g_client_dir[512];

static HMODULE load_real_d3d11(void) {
    if (g_real_d3d11) return g_real_d3d11;
    char sysdir[512];
    UINT n = GetSystemDirectoryA(sysdir, (UINT)(sizeof(sysdir) - 16));
    if (n && n + 12 < sizeof(sysdir)) {
        if (sysdir[n - 1] != '\\') sysdir[n++] = '\\';
        sb_memcpy(sysdir + n, "d3d11.dll", 10);
        g_real_d3d11 = LoadLibraryA(sysdir);
    }
    return g_real_d3d11;
}

static void *real_proc(const char *name) {
    HMODULE mod = load_real_d3d11();
    return mod ? GetProcAddress(mod, name) : NULL;
}

static int env_flag_set(const char *name) {
    typedef DWORD (STDCALL *GetEnvFn)(LPCSTR, char *, DWORD);
    HMODULE k32 = GetModuleHandleA("kernel32.dll");
    if (!k32) return 0;
    GetEnvFn fn = (GetEnvFn)GetProcAddress(k32, "GetEnvironmentVariableA");
    if (!fn) return 0;
    char buf[8];
    DWORD n = fn(name, buf, (DWORD)sizeof(buf));
    return n > 0 && buf[0] != '0';
}

/* HUD and pacing share Present. The fallback switch disables all DX11
 * hooks, while the shader pack still needs explicit opt-in. */
static int g_dx11_hooks;
static int dx11_shaders_enabled(void) {
    return g_dx11_hooks && env_flag_set("SOLBREAKER_DX11_SHADERS");
}

BOOL STDCALL DllMain(HMODULE inst, DWORD reason, void *reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(inst);
        if (sb_is_wotblitz_process(g_client_dir, sizeof(g_client_dir))) {
            g_is_game = 1;
            g_dx11_hooks = !env_flag_set("SOLBREAKER_NO_DX11_HOOK");
            sb_log_init(g_client_dir);
            sb_log_str("[solbreaker] d3d11.dll proxy loaded into wotblitz.exe");
            sb_log_kv_hex("[solbreaker] image_base=", (uint32_t)sb_image_base());
            sb_log_kv_hex("[solbreaker] image_delta=", sb_image_delta());
            if (sb_recon_bridge_verify() && sb_sandbox_bridge_install()) {
                sb_core_patches_install();
                sb_recon_bridge_install();
                sb_battle_settings_install();
                sb_wheel_steer_install();
                sb_double_recoil_install();
                if (g_dx11_hooks) sb_fps_unlock_install();
            }
            if (dx11_shaders_enabled()) {
                sb_shader_pack_init(g_client_dir);
            } else {
                sb_log_str("[solbreaker] dx11 shader hook disabled (opt-in via SOLBREAKER_DX11_SHADERS=1)");
            }
        }
    }
    return 1;
}

HRESULT STDCALL sb_D3D11CreateDevice(
    void *adapter, UINT driver_type, HMODULE sw, UINT flags,
    const UINT *levels, UINT num_levels, UINT sdk_ver,
    void **out_dev, UINT *out_level, void **out_ctx)
{
    typedef HRESULT (STDCALL *Fn)(void *, UINT, HMODULE, UINT, const UINT *, UINT, UINT, void **, UINT *, void **);
    Fn fn = (Fn)real_proc("D3D11CreateDevice");
    if (!fn) return E_FAIL;
    HRESULT hr = fn(adapter, driver_type, sw, flags, levels, num_levels, sdk_ver, out_dev, out_level, out_ctx);
    if (SUCCEEDED(hr) && g_is_game && g_dx11_hooks && out_dev && *out_dev) {
        sb_dx11_on_device_created(*out_dev, out_ctx ? *out_ctx : NULL, NULL, dx11_shaders_enabled());
    }
    return hr;
}

HRESULT STDCALL sb_D3D11CreateDeviceAndSwapChain(
    void *adapter, UINT driver_type, HMODULE sw, UINT flags,
    const UINT *levels, UINT num_levels, UINT sdk_ver,
    const void *sc_desc, void **out_sc, void **out_dev, UINT *out_level, void **out_ctx)
{
    typedef HRESULT (STDCALL *Fn)(void *, UINT, HMODULE, UINT, const UINT *, UINT, UINT,
                                  const void *, void **, void **, UINT *, void **);
    Fn fn = (Fn)real_proc("D3D11CreateDeviceAndSwapChain");
    if (!fn) return E_FAIL;
    HRESULT hr = fn(adapter, driver_type, sw, flags, levels, num_levels, sdk_ver,
                    sc_desc, out_sc, out_dev, out_level, out_ctx);
    if (SUCCEEDED(hr) && g_is_game && g_dx11_hooks && out_dev && *out_dev) {
        sb_dx11_on_device_created(*out_dev, out_ctx ? *out_ctx : NULL, out_sc ? *out_sc : NULL, dx11_shaders_enabled());
    }
    return hr;
}

HRESULT STDCALL sb_D3D11CoreCreateDevice(
    void *factory, void *adapter, UINT flags, const UINT *levels, UINT num_levels,
    void *a, void *b, void *c, void **out_dev)
{
    typedef HRESULT (STDCALL *Fn)(void *, void *, UINT, const UINT *, UINT, void *, void *, void *, void **);
    Fn fn = (Fn)real_proc("D3D11CoreCreateDevice");
    return fn ? fn(factory, adapter, flags, levels, num_levels, a, b, c, out_dev) : E_FAIL;
}

HRESULT STDCALL sb_D3D11CoreCreateLayeredDevice(const void *a, UINT b, const void *c, const GUID *d, void **e) {
    typedef HRESULT (STDCALL *Fn)(const void *, UINT, const void *, const GUID *, void **);
    Fn fn = (Fn)real_proc("D3D11CoreCreateLayeredDevice");
    return fn ? fn(a, b, c, d, e) : E_FAIL;
}

size_t STDCALL sb_D3D11CoreGetLayeredDeviceSize(const void *a, UINT b) {
    typedef size_t (STDCALL *Fn)(const void *, UINT);
    Fn fn = (Fn)real_proc("D3D11CoreGetLayeredDeviceSize");
    return fn ? fn(a, b) : 0;
}

HRESULT STDCALL sb_D3D11CoreRegisterLayers(const void *a, UINT b) {
    typedef HRESULT (STDCALL *Fn)(const void *, UINT);
    Fn fn = (Fn)real_proc("D3D11CoreRegisterLayers");
    return fn ? fn(a, b) : E_FAIL;
}

HRESULT STDCALL sb_CreateDirect3D11DeviceFromDXGIDevice(void *a, void **b) {
    typedef HRESULT (STDCALL *Fn)(void *, void **);
    Fn fn = (Fn)real_proc("CreateDirect3D11DeviceFromDXGIDevice");
    return fn ? fn(a, b) : E_FAIL;
}

HRESULT STDCALL sb_CreateDirect3D11SurfaceFromDXGISurface(void *a, void **b) {
    typedef HRESULT (STDCALL *Fn)(void *, void **);
    Fn fn = (Fn)real_proc("CreateDirect3D11SurfaceFromDXGISurface");
    return fn ? fn(a, b) : E_FAIL;
}
