#include "wheel_steer.h"
#include "flight_hud.h"
#include "log.h"
#include "patcher.h"
#include "symbols.h"

/*
 * Visual wheel steering for wheeled vehicles (4x4, 6x6, 8x8).
 *
 * Hooks the single call site (0x00876311) to TankChassis::UpdateWheels
 * (0x007C4E20). After the native code computes each wheel's X-axis spin
 * quaternion in its runtime SkeletonComponent, we detect wheeled vehicles
 * by wheel count per side (2..4; tracked tanks have >= 5) and left-multiply
 * a smooth Z-axis steering quaternion onto the front axle (idx == 0) and,
 * on 8x8 vehicles (wheel_count == 4), counter-phase onto the rear axle
 * (idx == 3).
 */

typedef void (__attribute__((thiscall)) *WheelsUpdateFn)(
    void *self, float left_delta, float right_delta, float extra);
typedef void *(__attribute__((thiscall)) *EntityGetCompFn)(
    void *entity, uint32_t comp_type, uint32_t index);

typedef struct {
    void *self;
    float steer;
} SteerSlot;

#define STEER_SLOTS 32u
#define STEER_MAX_RAD 0.45f      /* ~25.8 deg */
#define STEER_GAIN 1.35f
#define STEER_SMOOTH 0.25f
#define STEER_EPS 0.025f

static SteerSlot g_slots[STEER_SLOTS];
static uint32_t g_next_slot = 0;
static int g_logged_active = 0;

static float ws_clamp(float v, float lo, float hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

/* Taylor approximation for small angles |x| <= 0.5 rad (error < 1e-6). */
static void ws_sincos_small(float x, float *out_s, float *out_c) {
    float x2 = x * x;
    *out_s = x * (1.0f - x2 * (0.16666667f - x2 * 0.008333334f));
    *out_c = 1.0f - x2 * (0.5f - x2 * (0.041666668f - x2 * 0.001388889f));
}

static SteerSlot *ws_get_slot(void *self) {
    for (uint32_t i = 0; i < STEER_SLOTS; i++) {
        if (g_slots[i].self == self) {
            return &g_slots[i];
        }
    }
    uint32_t idx = g_next_slot++ % STEER_SLOTS;
    g_slots[idx].self = self;
    g_slots[idx].steer = 0.0f;
    return &g_slots[idx];
}

static void ws_set_joint_yaw(uint8_t *skel, uint32_t joint_idx, float angle_rad) {
    uint32_t *dirty_flags = *(uint32_t **)(skel + 0x48);
    uint8_t *joints = *(uint8_t **)(skel + 0x54);
    if (!dirty_flags || !joints) return;

    uint8_t *j = joints + (size_t)joint_idx * 0x2Cu;
    float sz = 0.0f, cz = 1.0f;
    ws_sincos_small(0.5f * angle_rad, &sz, &cz);
    float z0 = 0.0f;
    sb_memcpy(j + 0x00, &z0, 4);
    sb_memcpy(j + 0x04, &z0, 4);
    sb_memcpy(j + 0x08, &sz, 4);
    sb_memcpy(j + 0x0C, &cz, 4);
    j[0x28] |= 0x02u;

    dirty_flags[joint_idx] |= 0x02000000u;
    uint32_t min_dirty = *(uint32_t *)(skel + 0x90);
    if (joint_idx < min_dirty) {
        *(uint32_t *)(skel + 0x90) = joint_idx;
    }
}

static void ws_steer_joint(uint8_t *skel, uint32_t joint_idx, float angle_rad) {
    uint32_t *dirty_flags = *(uint32_t **)(skel + 0x48);
    uint8_t *joints = *(uint8_t **)(skel + 0x54);
    if (!dirty_flags || !joints) return;

    uint8_t *j = joints + (size_t)joint_idx * 0x2Cu;
    float qx, qy, qz, qw;
    sb_memcpy(&qx, j + 0x00, 4);
    sb_memcpy(&qy, j + 0x04, 4);
    sb_memcpy(&qz, j + 0x08, 4);
    sb_memcpy(&qw, j + 0x0C, 4);

    float sz = 0.0f, cz = 1.0f;
    ws_sincos_small(0.5f * angle_rad, &sz, &cz);

    /* q_out = q_steer(0, 0, sz, cz) * q_spin(qx, qy, qz, qw) */
    float ox = cz * qx - sz * qy;
    float oy = cz * qy + sz * qx;
    float oz = cz * qz + sz * qw;
    float ow = cz * qw - sz * qz;

    sb_memcpy(j + 0x00, &ox, 4);
    sb_memcpy(j + 0x04, &oy, 4);
    sb_memcpy(j + 0x08, &oz, 4);
    sb_memcpy(j + 0x0C, &ow, 4);
    j[0x28] |= 0x02u;

    dirty_flags[joint_idx] |= 0x02000000u;
    uint32_t min_dirty = *(uint32_t *)(skel + 0x90);
    if (joint_idx < min_dirty) {
        *(uint32_t *)(skel + 0x90) = joint_idx;
    }
}

static void __attribute__((thiscall)) sb_wheels_update_hook(
    void *self, float left_delta, float right_delta, float extra)
{
    uintptr_t base = sb_image_base();
    WheelsUpdateFn orig = (WheelsUpdateFn)(base + (SB_SYM_WHEELS_UPDATE_FN - SB_LINKED_IMAGE_BASE));
    orig(self, left_delta, right_delta, extra);

    if (!self) return;
    uint8_t *obj = (uint8_t *)self;

    uint8_t **sides_begin = *(uint8_t ***)(obj + 0x194);
    uint8_t **sides_end   = *(uint8_t ***)(obj + 0x198);
    if (!sides_begin || sides_end <= sides_begin) return;
    size_t num_sides = (size_t)(sides_end - sides_begin);
    if (num_sides > 4u) return;

    /* Quick wheeled check: every populated side must have 2..4 wheels. */
    size_t max_wheels = 0;
    for (size_t s = 0; s < num_sides; s++) {
        uint8_t *side = sides_begin[s];
        if (!side) continue;
        uint8_t *w_begin = *(uint8_t **)(side + 0x14);
        uint8_t *w_end   = *(uint8_t **)(side + 0x18);
        if (!w_begin || w_end <= w_begin) continue;
        size_t wcount = (size_t)(w_end - w_begin) / 0x18u;
        if (wcount > max_wheels) max_wheels = wcount;
    }
    if (max_wheels < 2u || max_wheels > 4u) return;

    if (!g_logged_active) {
        g_logged_active = 1;
        sb_log_kv_int("[wheel_steer] active wheeled vehicle wheels_per_side=", (int32_t)max_wheels);
    }

    /* FPS-independent Ackermann curvature estimate:
     * DAVA local axes: +X right, +Y forward, +Z up (+Z rotation turns left).
     * Turning right while moving forward has left_delta > right_delta (diff > 0),
     * so target Z angle is negative. */
    float diff = left_delta - right_delta;
    float fwd  = 0.5f * (left_delta + right_delta);
    float denom = (fwd >= 0.0f) ? (fwd + STEER_EPS) : (fwd - STEER_EPS);
    float target = ws_clamp(-STEER_GAIN * (diff / denom), -STEER_MAX_RAD, STEER_MAX_RAD);

    SteerSlot *slot = ws_get_slot(self);
    slot->steer += (target - slot->steer) * STEER_SMOOTH;
    float steer = slot->steer;

    EntityGetCompFn get_comp = (EntityGetCompFn)(base + (SB_SYM_ENTITY_GET_COMP - SB_LINKED_IMAGE_BASE));
    uint32_t skel_type = *(uint32_t *)(base + (SB_SYM_SKEL_COMP_TYPE_PTR - SB_LINKED_IMAGE_BASE));

    /* Helicopter tail rudder mode: deflect Ka-50 rudder (side 1, slot 1) from mouse yaw rate (+ subtle A/D)! */
    if (sb_flight_hud_is_active() && max_wheels == 2u) {
        static float s_rudder = 0.0f;
        /* Positive yaw_rate = turning right -> rudder trails right (negative Z in DAVA) */
        float yaw_dps = sb_flight_hud_yaw_rate();
        float r_target = ws_clamp(-yaw_dps * 0.014f, -0.52f, 0.52f);
        if (GetAsyncKeyState(0x41) & 0x8000) r_target = ws_clamp(r_target + 0.18f, -0.52f, 0.52f);
        if (GetAsyncKeyState(0x44) & 0x8000) r_target = ws_clamp(r_target - 0.18f, -0.52f, 0.52f);
        s_rudder += (r_target - s_rudder) * 0.22f;
        if (num_sides >= 2u && sides_begin[1]) {
            uint8_t *side = sides_begin[1];
            void *entity = *(void **)(side + 0x08);
            uint8_t *skel = entity ? (uint8_t *)get_comp(entity, skel_type, 0u) : NULL;
            uint8_t *w_begin = *(uint8_t **)(side + 0x14);
            uint8_t *w_end   = *(uint8_t **)(side + 0x18);
            if (skel && w_begin && w_end >= w_begin + 2u * 0x18u) {
                uint32_t rudder_joint = *(uint32_t *)(w_begin + 1u * 0x18u + 0x04);
                ws_set_joint_yaw(skel, rudder_joint, s_rudder);
            }
        }
        return;
    }

    for (size_t s = 0; s < num_sides; s++) {
        uint8_t *side = sides_begin[s];
        if (!side) continue;
        void *entity = *(void **)(side + 0x08);
        if (!entity) continue;
        uint8_t *skel = (uint8_t *)get_comp(entity, skel_type, 0u);
        if (!skel) continue;

        uint8_t *w_begin = *(uint8_t **)(side + 0x14);
        uint8_t *w_end   = *(uint8_t **)(side + 0x18);
        if (!w_begin || w_end <= w_begin) continue;
        size_t wcount = (size_t)(w_end - w_begin) / 0x18u;
        if (wcount < 2u || wcount > 4u) continue;

        /* Front axle (idx 0): steer into turn. */
        uint32_t front_joint = *(uint32_t *)(w_begin + 0x04);
        ws_steer_joint(skel, front_joint, steer);

        /* Rear axle on 8x8 (idx 3): counter-phase steering. */
        if (wcount == 4u) {
            uint32_t rear_joint = *(uint32_t *)(w_begin + 3u * 0x18u + 0x04);
            ws_steer_joint(skel, rear_joint, -steer);
        }
    }
}

void sb_wheel_steer_install(void) {
    static const uint8_t k_expected[5] = { 0xE8u, 0x0Au, 0xEBu, 0xF4u, 0xFFu };
    uint32_t call_rva = SB_SYM_WHEELS_UPDATE_CALL - SB_LINKED_IMAGE_BASE;
    if (!sb_verify_bytes(call_rva, k_expected, sizeof(k_expected))) {
        sb_log_str("[wheel_steer] call site bytes mismatch, skipping hook");
        return;
    }
    if (sb_hook_call(call_rva, (const void *)&sb_wheels_update_hook)) {
        sb_log_str("[wheel_steer] hooked wheel update call at 0x00876311");
    } else {
        sb_log_str("[wheel_steer] failed to hook wheel update call");
    }
}
