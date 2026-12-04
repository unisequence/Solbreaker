#include "log.h"

static char g_log_path[512];
static int g_log_ready = 0;

static void write_raw(const char *data, size_t len) {
    if (!g_log_ready || !len) return;
    HANDLE h = CreateFileA(g_log_path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return;
    SetFilePointer(h, 0, NULL, FILE_END);
    DWORD written = 0;
    WriteFile(h, data, (DWORD)len, &written, NULL);
    CloseHandle(h);
}

void sb_log_init(const char *client_dir) {
    size_t n = sb_strlen(client_dir);
    if (n + 32 >= sizeof(g_log_path)) return;
    sb_memcpy(g_log_path, client_dir, n);
    if (n > 0 && g_log_path[n - 1] != '\\' && g_log_path[n - 1] != '/') {
        g_log_path[n++] = '\\';
    }
    const char *fname = "solbreaker-dx11.log";
    size_t fn = sb_strlen(fname);
    sb_memcpy(g_log_path + n, fname, fn + 1);
    HANDLE h = CreateFileA(g_log_path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h != INVALID_HANDLE_VALUE) {
        CloseHandle(h);
        g_log_ready = 1;
    }
}

void sb_log_str(const char *msg) {
    if (!msg) return;
    write_raw(msg, sb_strlen(msg));
    write_raw("\r\n", 2);
}

static size_t fmt_hex64(char *out, uint64_t v, int digits) {
    static const char hex[] = "0123456789abcdef";
    for (int i = digits - 1; i >= 0; i--) {
        out[i] = hex[v & 0xFu];
        v >>= 4;
    }
    return (size_t)digits;
}

static size_t fmt_int(char *out, int32_t v) {
    char tmp[16];
    size_t n = 0, pos = 0;
    uint32_t u;
    if (v < 0) {
        out[pos++] = '-';
        u = (uint32_t)(-(int64_t)v);
    } else {
        u = (uint32_t)v;
    }
    do {
        tmp[n++] = (char)('0' + (u % 10u));
        u /= 10u;
    } while (u);
    while (n) out[pos++] = tmp[--n];
    return pos;
}

void sb_log_kv_hex(const char *prefix, uint32_t value) {
    char buf[256];
    size_t n = sb_strlen(prefix);
    if (n > 200) n = 200;
    sb_memcpy(buf, prefix, n);
    buf[n++] = '0';
    buf[n++] = 'x';
    n += fmt_hex64(buf + n, value, 8);
    buf[n++] = '\r';
    buf[n++] = '\n';
    write_raw(buf, n);
}

void sb_log_kv_u64(const char *prefix, uint64_t value) {
    char buf[256];
    size_t n = sb_strlen(prefix);
    if (n > 200) n = 200;
    sb_memcpy(buf, prefix, n);
    n += fmt_hex64(buf + n, value, 16);
    buf[n++] = '\r';
    buf[n++] = '\n';
    write_raw(buf, n);
}

void sb_log_kv_int(const char *prefix, int32_t value) {
    char buf[256];
    size_t n = sb_strlen(prefix);
    if (n > 200) n = 200;
    sb_memcpy(buf, prefix, n);
    n += fmt_int(buf + n, value);
    buf[n++] = '\r';
    buf[n++] = '\n';
    write_raw(buf, n);
}

void sb_log_pair(const char *prefix, const char *value) {
    char buf[512];
    size_t a = sb_strlen(prefix), b = sb_strlen(value);
    if (a + b + 4 >= sizeof(buf)) {
        write_raw(prefix, a);
        write_raw(value, b);
        write_raw("\r\n", 2);
        return;
    }
    sb_memcpy(buf, prefix, a);
    sb_memcpy(buf + a, value, b);
    buf[a + b] = '\r';
    buf[a + b + 1] = '\n';
    write_raw(buf, a + b + 2);
}
