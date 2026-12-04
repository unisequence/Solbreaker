#ifndef SOLBREAKER_WIN32_MIN_H
#define SOLBREAKER_WIN32_MIN_H

#include <stddef.h>
#include <stdint.h>

#define STDCALL __stdcall
#define DLLIMPORT __declspec(dllimport)

typedef int32_t HRESULT;
typedef uint32_t DWORD;
typedef uint32_t UINT;
typedef int32_t INT;
typedef int32_t BOOL;
typedef float FLOAT;
typedef void *HANDLE;
typedef void *HMODULE;
typedef void *HWND;
typedef const char *LPCSTR;
typedef const uint16_t *LPCWSTR;

#define S_OK ((HRESULT)0)
#define E_FAIL ((HRESULT)0x80004005u)
#define SUCCEEDED(hr) ((HRESULT)(hr) >= 0)
#define FAILED(hr) ((HRESULT)(hr) < 0)

#define DLL_PROCESS_ATTACH 1u
#define DLL_PROCESS_DETACH 0u

#define PAGE_EXECUTE_READWRITE 0x40u
#define GENERIC_READ  0x80000000u
#define GENERIC_WRITE 0x40000000u
#define FILE_SHARE_READ 1u
#define FILE_SHARE_WRITE 2u
#define CREATE_ALWAYS 2u
#define OPEN_EXISTING 3u
#define OPEN_ALWAYS 4u
#define FILE_ATTRIBUTE_NORMAL 0x80u
#define INVALID_FILE_ATTRIBUTES 0xFFFFFFFFu
#define INVALID_HANDLE_VALUE ((HANDLE)(uintptr_t)(-1))
#define FILE_END 2u

typedef struct {
    uint32_t Data1;
    uint16_t Data2;
    uint16_t Data3;
    uint8_t  Data4[8];
} GUID;

/* Minimal kernel32 & user32 imports */
DLLIMPORT BOOL STDCALL DisableThreadLibraryCalls(HMODULE hMod);
DLLIMPORT HANDLE STDCALL GetCurrentProcess(void);
DLLIMPORT HMODULE STDCALL GetModuleHandleA(LPCSTR lpModuleName);
DLLIMPORT DWORD STDCALL GetModuleFileNameA(HMODULE hModule, char *lpFilename, DWORD nSize);
DLLIMPORT DWORD STDCALL GetModuleFileNameW(HMODULE hModule, uint16_t *lpFilename, DWORD nSize);
DLLIMPORT UINT STDCALL GetSystemDirectoryA(char *lpBuffer, UINT uSize);
DLLIMPORT HMODULE STDCALL LoadLibraryA(LPCSTR lpLibFileName);
DLLIMPORT void *STDCALL GetProcAddress(HMODULE hModule, LPCSTR lpProcName);
DLLIMPORT BOOL STDCALL VirtualProtect(void *lpAddress, size_t dwSize, DWORD flNewProtect, DWORD *lpflOldProtect);
DLLIMPORT BOOL STDCALL FlushInstructionCache(HANDLE hProcess, const void *lpBaseAddress, size_t dwSize);
DLLIMPORT DWORD STDCALL GetTickCount(void);
DLLIMPORT DWORD STDCALL GetFileAttributesA(LPCSTR lpFileName);
DLLIMPORT HANDLE STDCALL CreateFileA(LPCSTR name, DWORD access, DWORD share, void *sec, DWORD disp, DWORD flags, HANDLE tmpl);
DLLIMPORT BOOL STDCALL ReadFile(HANDLE hFile, void *buf, DWORD nBytes, DWORD *nRead, void *ovl);
DLLIMPORT BOOL STDCALL WriteFile(HANDLE hFile, const void *buf, DWORD nBytes, DWORD *nWritten, void *ovl);
DLLIMPORT DWORD STDCALL SetFilePointer(HANDLE hFile, int32_t dist, int32_t *distHigh, DWORD method);
DLLIMPORT BOOL STDCALL CloseHandle(HANDLE hObject);
DLLIMPORT int32_t STDCALL MultiByteToWideChar(UINT cp, DWORD flags, LPCSTR src, int32_t cbSrc, uint16_t *dst, int32_t cchDst);
DLLIMPORT int32_t STDCALL WideCharToMultiByte(UINT cp, DWORD flags, LPCWSTR src, int32_t cchSrc, char *dst, int32_t cbDst, LPCSTR defChar, BOOL *usedDef);
DLLIMPORT int16_t STDCALL GetAsyncKeyState(int32_t vKey);

/* DXGI formats we care about */
enum {
    DXGI_FORMAT_UNKNOWN             = 0,
    DXGI_FORMAT_R16G16B16A16_FLOAT  = 10,
    DXGI_FORMAT_R8G8B8A8_TYPELESS   = 27,
    DXGI_FORMAT_R8G8B8A8_UNORM      = 28,
    DXGI_FORMAT_R8G8B8A8_UNORM_SRGB = 29,
    DXGI_FORMAT_R32_TYPELESS        = 39,
    DXGI_FORMAT_D32_FLOAT           = 40,
    DXGI_FORMAT_R32_FLOAT           = 41,
    DXGI_FORMAT_R24G8_TYPELESS      = 44,
    DXGI_FORMAT_D24_UNORM_S8_UINT   = 45,
    DXGI_FORMAT_R24_UNORM_X8_TYPELESS = 46,
    DXGI_FORMAT_B8G8R8A8_UNORM      = 87,
    DXGI_FORMAT_B8G8R8A8_TYPELESS   = 90,
    DXGI_FORMAT_B8G8R8A8_UNORM_SRGB = 91,
    DXGI_FORMAT_R8_UNORM            = 61,
};

enum {
    D3D11_USAGE_DEFAULT   = 0,
    D3D11_USAGE_IMMUTABLE = 1,
    D3D11_USAGE_DYNAMIC   = 2,
};

enum {
    D3D11_BIND_VERTEX_BUFFER   = 0x1,
    D3D11_BIND_INDEX_BUFFER    = 0x2,
    D3D11_BIND_CONSTANT_BUFFER = 0x4,
    D3D11_BIND_SHADER_RESOURCE = 0x8,
    D3D11_BIND_RENDER_TARGET   = 0x20,
    D3D11_BIND_DEPTH_STENCIL   = 0x40,
};

enum {
    D3D11_CPU_ACCESS_WRITE = 0x10000,
    D3D11_MAP_WRITE_DISCARD = 4,
    D3D11_SRV_DIMENSION_TEXTURE2D = 4,
    D3D11_RTV_DIMENSION_TEXTURE2D = 4,
    D3D11_DSV_DIMENSION_TEXTURE2D = 3,
    D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST = 4,
    D3D11_FILTER_MIN_MAG_MIP_LINEAR = 0x15,
    D3D11_FILTER_MIN_MAG_MIP_POINT  = 0x0,
    D3D11_TEXTURE_ADDRESS_CLAMP = 3,
    D3D11_COMPARISON_NEVER = 1,
    D3D11_COMPARISON_ALWAYS = 8,
    D3D11_FILL_SOLID = 3,
    D3D11_CULL_NONE = 1,
    D3D11_COLOR_WRITE_ENABLE_ALL = 0x0F,
};

typedef struct { UINT Count; UINT Quality; } DXGI_SAMPLE_DESC;

typedef struct {
    UINT Width;
    UINT Height;
    UINT MipLevels;
    UINT ArraySize;
    UINT Format;
    DXGI_SAMPLE_DESC SampleDesc;
    UINT Usage;
    UINT BindFlags;
    UINT CPUAccessFlags;
    UINT MiscFlags;
} D3D11_TEXTURE2D_DESC;

typedef struct {
    UINT ByteWidth;
    UINT Usage;
    UINT BindFlags;
    UINT CPUAccessFlags;
    UINT MiscFlags;
    UINT StructureByteStride;
} D3D11_BUFFER_DESC;

typedef struct {
    const void *pSysMem;
    UINT SysMemPitch;
    UINT SysMemSlicePitch;
} D3D11_SUBRESOURCE_DATA;

typedef struct {
    UINT Format;
    UINT ViewDimension;
    union {
        struct { UINT MostDetailedMip; UINT MipLevels; } Texture2D;
        UINT raw[4];
    };
} D3D11_SHADER_RESOURCE_VIEW_DESC;

typedef struct {
    UINT Format;
    UINT ViewDimension;
    union {
        struct { UINT MipSlice; } Texture2D;
        UINT raw[4];
    };
} D3D11_RENDER_TARGET_VIEW_DESC;

typedef struct {
    UINT Format;
    UINT ViewDimension;
    UINT Flags;
    union {
        struct { UINT MipSlice; } Texture2D;
        UINT raw[4];
    };
} D3D11_DEPTH_STENCIL_VIEW_DESC;

typedef struct {
    FLOAT TopLeftX;
    FLOAT TopLeftY;
    FLOAT Width;
    FLOAT Height;
    FLOAT MinDepth;
    FLOAT MaxDepth;
} D3D11_VIEWPORT;

typedef struct {
    UINT Filter;
    UINT AddressU;
    UINT AddressV;
    UINT AddressW;
    FLOAT MipLODBias;
    UINT MaxAnisotropy;
    UINT ComparisonFunc;
    FLOAT BorderColor[4];
    FLOAT MinLOD;
    FLOAT MaxLOD;
} D3D11_SAMPLER_DESC;

typedef struct {
    UINT FillMode;
    UINT CullMode;
    BOOL FrontCounterClockwise;
    INT DepthBias;
    FLOAT DepthBiasClamp;
    FLOAT SlopeScaledDepthBias;
    BOOL DepthClipEnable;
    BOOL ScissorEnable;
    BOOL MultisampleEnable;
    BOOL AntialiasedLineEnable;
} D3D11_RASTERIZER_DESC;

typedef struct {
    BOOL DepthEnable;
    UINT DepthWriteMask;
    UINT DepthFunc;
    BOOL StencilEnable;
    uint8_t StencilReadMask;
    uint8_t StencilWriteMask;
    UINT FrontFace[4];
    UINT BackFace[4];
} D3D11_DEPTH_STENCIL_DESC;

typedef struct {
    BOOL BlendEnable;
    UINT SrcBlend;
    UINT DestBlend;
    UINT BlendOp;
    UINT SrcBlendAlpha;
    UINT DestBlendAlpha;
    UINT BlendOpAlpha;
    uint8_t RenderTargetWriteMask;
} D3D11_RENDER_TARGET_BLEND_DESC;

typedef struct {
    BOOL AlphaToCoverageEnable;
    BOOL IndependentBlendEnable;
    D3D11_RENDER_TARGET_BLEND_DESC RenderTarget[8];
} D3D11_BLEND_DESC;

typedef struct {
    void *pData;
    UINT RowPitch;
    UINT DepthPitch;
} D3D11_MAPPED_SUBRESOURCE;

typedef struct { int32_t left, top, right, bottom; } D3D11_RECT;

/* Generic COM call helper: fetch vtable slot index */
static inline void **com_vtbl(void *obj) {
    return *(void ***)obj;
}

static inline uint32_t com_release(void *obj) {
    if (!obj) return 0;
    typedef uint32_t (STDCALL *ReleaseFn)(void *);
    return ((ReleaseFn)com_vtbl(obj)[2])(obj);
}

static inline uint32_t com_addref(void *obj) {
    if (!obj) return 0;
    typedef uint32_t (STDCALL *AddRefFn)(void *);
    return ((AddRefFn)com_vtbl(obj)[1])(obj);
}

static inline HRESULT com_qi(void *obj, const GUID *iid, void **out) {
    typedef HRESULT (STDCALL *QIFn)(void *, const GUID *, void **);
    return ((QIFn)com_vtbl(obj)[0])(obj, iid, out);
}

/* Freestanding tiny memory/string helpers (avoid CRT dependency) */
static inline void sb_zero(void *dst, size_t n) {
    uint8_t *p = (uint8_t *)dst;
    for (size_t i = 0; i < n; i++) p[i] = 0;
}

static inline void sb_memcpy(void *dst, const void *src, size_t n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (size_t i = 0; i < n; i++) d[i] = s[i];
}

static inline size_t sb_strlen(const char *s) {
    size_t n = 0;
    while (s && s[n]) n++;
    return n;
}

static inline int sb_memcmp(const void *a, const void *b, size_t n) {
    const uint8_t *pa = (const uint8_t *)a, *pb = (const uint8_t *)b;
    for (size_t i = 0; i < n; i++) {
        if (pa[i] != pb[i]) return (int)pa[i] - (int)pb[i];
    }
    return 0;
}

static inline char sb_tolower(char c) {
    return (c >= 'A' && c <= 'Z') ? (char)(c + 32) : c;
}

static inline uint64_t sb_fnv1a64(const void *data, size_t len) {
    const uint8_t *p = (const uint8_t *)data;
    uint64_t h = 14695981039346656037ULL;
    for (size_t i = 0; i < len; i++) {
        h ^= (uint64_t)p[i];
        h *= 1099511628211ULL;
    }
    return h;
}

#endif
