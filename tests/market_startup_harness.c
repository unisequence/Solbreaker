/* Run the production startup patch against a small 11.22 instruction fixture. */
#include "core_patches.c"

static void finish(int code) {
    __asm__ volatile ("int $0x80" :: "a"(1), "b"(code));
    __builtin_unreachable();
}
#define CHECK(expr) do { if (!(expr)) finish(__LINE__); } while (0)

static const uint32_t base = 0x0113F793u;
static uint8_t window[] = {
    0x8d, 0x8b, 0x88, 0x06, 0x00, 0x00, 0xc6, 0x43,
    0x36, 0x01, 0x6a, 0x00, 0x51, 0xc7, 0x04, 0x24,
    0x00, 0x00, 0xf0, 0x41, 0xcc
};
static int writable, attempts;

int sb_verify_bytes(uint32_t rva, const void *expected, size_t len) {
    CHECK(len <= sizeof(window) && rva - base <= sizeof(window) - len);
    return sb_memcmp(window + (rva - base), expected, len) == 0;
}

int sb_patch_bytes(uint32_t rva, const void *data, size_t len) {
    CHECK(rva == base + 16 && len == 4);
    ++attempts;
    if (!writable) return 0;
    sb_memcpy(window + 16, data, len);
    return 1;
}

void _start(void) {
    static const float shortened = 0.25f;
    window[0] ^= 1;
    CHECK(!shorten_market_startup() && attempts == 0);
    window[0] ^= 1;
    window[18] ^= 1;
    CHECK(!shorten_market_startup() && attempts == 0);
    window[18] ^= 1;
    CHECK(!shorten_market_startup() && attempts == 1);
    writable = 1;
    CHECK(shorten_market_startup() && attempts == 2);
    CHECK(sb_verify_bytes(base + 16, &shortened, 4) && window[20] == 0xcc);
    CHECK(shorten_market_startup() && attempts == 2);
    finish(0);
}
