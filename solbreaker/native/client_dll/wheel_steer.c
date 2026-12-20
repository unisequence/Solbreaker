#include "wheel_steer.h"
#include "flight_hud.h"
#include "log.h"
#include "patcher.h"
#include "symbols.h"

/*
 * Visual wheel steering for wheeled vehicles (4x4, 6x6, 8x8).
 *
 * Hooks the single call site (0x0086A4A1) to TankChassis::UpdateWheels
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

/* Full-range sin/cos without libm (error < 2e-5 across all angles). */
static void ws_sincos_full(float x, float *out_s, float *out_c) {
    const float PI = 3.14159265f;
    const float TWO_PI = 6.28318530f;
    const float HALF_PI = 1.57079632f;
    int k = (int)(x / TWO_PI);
    x -= (float)k * TWO_PI;
    if (x > PI) x -= TWO_PI;
    else if (x < -PI) x += TWO_PI;
    float sign_c = 1.0f;
    if (x > HALF_PI) { x = PI - x; sign_c = -1.0f; }
    else if (x < -HALF_PI) { x = -PI - x; sign_c = -1.0f; }
    float x2 = x * x;
    *out_s = x * (1.0f - x2 * (0.16666667f - x2 * (0.008333334f - x2 * 0.0001984127f)));
    *out_c = sign_c * (1.0f - x2 * (0.5f - x2 * (0.041666668f - x2 * 0.001388889f)));
}

static void ws_set_joint_yaw(uint8_t *skel, uint32_t joint_idx, float angle_rad) {
    uint32_t *dirty_flags = *(uint32_t **)(skel + 0x48);
    uint8_t *joints = *(uint8_t **)(skel + 0x54);
    if (!dirty_flags || !joints) return;

    uint8_t *j = joints + (size_t)joint_idx * 0x2Cu;
    float sz = 0.0f, cz = 1.0f;
    ws_sincos_full(0.5f * angle_rad, &sz, &cz);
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

/* TankChassis::UpdateWheels is skipped at rest and supplies X-axis spin
 * during motion. Correct the rotor joints once after the whole chassis
 * pass, including hovering aircraft seen from a ground vehicle. */
typedef void (__attribute__((thiscall)) *ChassisProcessFn)(void *system, float dt);

typedef struct {
    uint32_t entity;
    uint32_t flags;
    DWORD received;
    DWORD last_frame;
    float angle;
    float rpm;
    float rudder;
} RotorSlot;

#define ROTOR_SLOTS 64u
#define ROTOR_OWN 1u
#define ROTOR_STOPPED 2u
#define ROTOR_TIMEOUT_MS 3500u

static RotorSlot g_rotors[ROTOR_SLOTS];

static RotorSlot *ws_rotor_slot(uint32_t entity, DWORD now) {
    RotorSlot *oldest = g_rotors;
    DWORD max_age = 0;
    for (uint32_t i = 0; i < ROTOR_SLOTS; ++i) {
        RotorSlot *slot = &g_rotors[i];
        if (slot->entity == entity) return slot;
        DWORD age = slot->entity ? now - slot->last_frame : 0xFFFFFFFFu;
        if (age > max_age) {
            oldest = slot;
            max_age = age;
        }
    }
    *oldest = (RotorSlot){ .entity = entity, .rpm = 1.0f };
    return oldest;
}

/* Sandbox messages and chassis processing run on the game thread. The
 * server sends engine transitions plus a 1 Hz refresh, never joint data. */
void sb_rotor_state(uint32_t entity, uint32_t flags) {
    if (!entity || (flags & ~(ROTOR_OWN | ROTOR_STOPPED))) return;
    DWORD now = GetTickCount();
    RotorSlot *slot = ws_rotor_slot(entity, now);
    slot->received = now;
    slot->flags = flags;
}

typedef struct {
    uint8_t *skel;
    uint32_t first, second;
} JointPair;

static int ws_joint_pair(uint8_t *side, EntityGetCompFn get_comp, uint32_t type, JointPair *pair) {
    if (!side) return 0;
    uint8_t *w = *(uint8_t **)(side + 0x14);
    uint8_t *end = *(uint8_t **)(side + 0x18);
    void *entity = *(void **)(side + 0x08);
    if (!w || end != w + 2u * 0x18u || !entity) return 0;
    uint8_t *skel = (uint8_t *)get_comp(entity, type, 0u);
    if (!skel) return 0;
    uint8_t *begin = *(uint8_t **)(skel + 0x54);
    uint8_t *limit = *(uint8_t **)(skel + 0x58);
    if (!begin || limit <= begin) return 0;
    size_t count = (size_t)(limit - begin) / 0x2Cu;
    pair->skel = skel;
    pair->first = *(uint32_t *)(w + 0x04);
    pair->second = *(uint32_t *)(w + 0x18 + 0x04);
    return pair->first < count && pair->second < count && pair->first != pair->second;
}

/* R3 also has two wheels per side. Ka-50 L_01/L_02 share a mast at
 * (0,-0.03), 1.027 m apart. Suspension shifts both Z values together. */
static int ws_coaxial(const JointPair *pair) {
    uint8_t *joints = *(uint8_t **)(pair->skel + 0x54);
    const float *upper = (const float *)(joints + pair->first * 0x2Cu + 0x10);
    const float *lower = (const float *)(joints + pair->second * 0x2Cu + 0x10);
    float dz = upper[2] - lower[2];
    return upper[0] > -0.05f && upper[0] < 0.05f && upper[1] > -0.08f && upper[1] < 0.02f &&
           lower[0] > -0.05f && lower[0] < 0.05f && lower[1] > -0.08f && lower[1] < 0.02f &&
           lower[2] > 2.5f && dz > 0.85f && dz < 1.20f;
}

static void ws_spin_rotors(uint32_t id, const JointPair *rotors, const JointPair *gear,
                           DWORD now, float dt) {
    RotorSlot *slot = ws_rotor_slot(id, now);
    int current = slot->received && now - slot->received <= ROTOR_TIMEOUT_MS;
    int own = current && (slot->flags & ROTOR_OWN) && sb_flight_hud_is_active();
    int stopped = current && (slot->flags & ROTOR_STOPPED);
    if (!slot->last_frame || now - slot->last_frame > ROTOR_TIMEOUT_MS) {
        slot->rpm = stopped ? 0.0f : 1.0f;
        slot->rudder = 0.0f;
    }
    slot->last_frame = now;
    if (own && stopped == sb_flight_hud_engine_off())
        slot->rpm = sb_flight_hud_rotor_rpm();
    else
        slot->rpm = sb_rotor_step_rpm(slot->rpm, stopped, dt);
    slot->angle += slot->rpm * 26.0f * dt;
    if (slot->angle >= 6.28318530f) slot->angle -= 6.28318530f;
    ws_set_joint_yaw(rotors->skel, rotors->first, slot->angle);
    ws_set_joint_yaw(rotors->skel, rotors->second, -slot->angle);

    /* R_01 really is a wheel. Leave its spin to the original code.
     * R_02 is the rudder and must never inherit wheel roll or another pilot's input. */
    float target = 0.0f;
    if (own) {
        target = ws_clamp(-sb_flight_hud_yaw_rate() * 0.014f, -0.52f, 0.52f);
        if (GetAsyncKeyState(0x41) & 0x8000) target += 0.18f;
        if (GetAsyncKeyState(0x44) & 0x8000) target -= 0.18f;
    }
    slot->rudder += (ws_clamp(target, -0.52f, 0.52f) - slot->rudder) * 0.22f;
    ws_set_joint_yaw(gear->skel, gear->second, slot->rudder);
}

static void __attribute__((thiscall)) sb_chassis_process_hook(uint8_t *system, float dt) {
    uintptr_t base = sb_image_base();
    ChassisProcessFn orig = (ChassisProcessFn)(base + (SB_SYM_CHASSIS_PROCESS - SB_LINKED_IMAGE_BASE));
    orig(system, dt);
    uint8_t **begin = *(uint8_t ***)(system + 0x30);
    uint8_t **end = *(uint8_t ***)(system + 0x34);
    if (!begin || end <= begin || end - begin > 128 || !(dt >= 0.0f)) return;
    if (dt > 0.1f) dt = 0.1f;
    DWORD now = GetTickCount();
    EntityGetCompFn get_comp = (EntityGetCompFn)(base + (SB_SYM_ENTITY_GET_COMP - SB_LINKED_IMAGE_BASE));
    uint32_t type = *(uint32_t *)(base + (SB_SYM_SKEL_COMP_TYPE_PTR - SB_LINKED_IMAGE_BASE));
    uint32_t visible_type = *(uint32_t *)(base + (SB_SYM_CHASSIS_VISIBLE_TYPE - SB_LINKED_IMAGE_BASE));
    uint32_t motion_type = *(uint32_t *)(base + (SB_SYM_CHASSIS_MOTION_TYPE - SB_LINKED_IMAGE_BASE));
    for (uint8_t **it = begin; it < end; ++it) {
        uint8_t *obj = *it;
        if (!obj) continue;
        uint8_t **sides = *(uint8_t ***)(obj + 0x194);
        if (!sides || *(uint8_t ***)(obj + 0x198) != sides + 2) continue;
        uint32_t id = *(uint32_t *)(obj + 0x58);
        if (!id) continue;
        /* Same active model guards as TankChassisSystem::Process. */
        uint8_t *visible = (uint8_t *)get_comp(obj, visible_type, 0u);
        if (!visible || !visible[0x2D]) continue;
        uint8_t *motion = (uint8_t *)get_comp(obj, motion_type, 0u);
        if (!motion || !motion[0x101]) continue;
        JointPair rotors, gear;
        if (!ws_joint_pair(sides[0], get_comp, type, &rotors) || !ws_coaxial(&rotors)) continue;
        if (!ws_joint_pair(sides[1], get_comp, type, &gear)) continue;
        ws_spin_rotors(id, &rotors, &gear, now, dt);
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

    JointPair pair;
    if (num_sides == 2u && max_wheels == 2u &&
        ws_joint_pair(sides_begin[0], get_comp, skel_type, &pair) && ws_coaxial(&pair)) return;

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

typedef uint8_t (__attribute__((thiscall)) *SoundIsPlayingFn)(void *sound_ev);
typedef void (__attribute__((thiscall)) *DavaSoundStopFn)(void *event, int force);
typedef int (__attribute__((cdecl)) *AkSetRtpcFn)(
    const char *name, float value, uint64_t game_object, int transition_ms, int curve, int bypass);

/* The client wraps the player event in WwiseHybridSoundEvent. Its Wwise child
 * (+0x28) holds the normalized event name at +0x34. Never keep a borrowed
 * event pointer between updates, or act on another vehicle's engine. */
static uint8_t __attribute__((thiscall)) sb_engine_playing_hook(void *sound_ev) {
    uintptr_t base = sb_image_base();
    SoundIsPlayingFn orig = (SoundIsPlayingFn)(base + (SB_SYM_SOUND_IS_PLAYING_FN - SB_LINKED_IMAGE_BASE));
    uint8_t playing = orig(sound_ev);
    if (!sb_flight_hud_is_active()) return playing;

    uint8_t *hybrid = *(uint8_t **)((uint8_t *)sound_ev + 8);
    if (!hybrid || *(uintptr_t *)hybrid != base + (SB_SYM_WWISE_HYBRID_VT - SB_LINKED_IMAGE_BASE))
        return playing;
    uint8_t *event = *(uint8_t **)(hybrid + 0x28);
    if (!event || *(uintptr_t *)event != base + (SB_SYM_WWISE_EVENT_VT - SB_LINKED_IMAGE_BASE))
        return playing;
    static const char engine[] = "tanks_pc_engine_ussr_ka50";
    const char *name = *(const char **)(event + 0x34);
    if (sb_strlen(name) != sizeof(engine) - 1 || sb_memcmp(name, engine, sizeof(engine)) != 0)
        return playing;

    /* The native sound update runs at ~4 Hz even at 60 fps. Use the same
     * per-object AK call as WwiseGameObjectAkRequesterValid::SetParameter
     * (0x025EEF1D), with linear interpolation instead of 250 ms pitch steps.
     * Prime a stopped voice immediately, before the native Trigger. */
    float rpm = sb_flight_hud_rotor_rpm();
    uint8_t *object = *(uint8_t **)(event + 0x30);
    void *requester = object ? *(void **)(object + 0x48) : NULL;
    if (requester && *(uintptr_t *)requester == base + (SB_SYM_WWISE_REQUESTER_VT - SB_LINKED_IMAGE_BASE)) {
        uint64_t id;
        sb_memcpy(&id, object + 0x10, sizeof(id));
        AkSetRtpcFn set_rtpc = (AkSetRtpcFn)(base + (SB_SYM_AK_SET_RTPC_VALUE - SB_LINKED_IMAGE_BASE));
        set_rtpc("sol_ka50_spool_down", 1.0f - rpm, id, playing ? 220 : 0, 4, 0);
    }
    if (rpm <= 0.0f && sb_flight_hud_engine_off()) {
        if (playing) {
            ((DavaSoundStopFn)(*(void ***)hybrid)[6])(hybrid, 0);
            sb_log_str("[flight_audio] Ka-50 rotor stopped");
        }
        /* Suppress the native Trigger at 0x007D304B until spool-up. On
         * restart the normal false result triggers exactly one new loop. */
        return 1;
    }
    return playing;
}

void sb_wheel_steer_install(void) {
    int32_t rel_w = (int32_t)(SB_SYM_WHEELS_UPDATE_FN - (SB_SYM_WHEELS_UPDATE_CALL + 5u));
    uint8_t k_expected[5] = { 0xE8u, (uint8_t)rel_w, (uint8_t)(rel_w >> 8), (uint8_t)(rel_w >> 16), (uint8_t)(rel_w >> 24) };
    uint32_t call_rva = SB_SYM_WHEELS_UPDATE_CALL - SB_LINKED_IMAGE_BASE;
    if (!sb_verify_bytes(call_rva, k_expected, sizeof(k_expected))) {
        sb_log_str("[wheel_steer] call site bytes mismatch, skipping hook");
        return;
    }
    if (sb_hook_call(call_rva, (const void *)&sb_wheels_update_hook)) {
        sb_log_str("[wheel_steer] hooked wheel update call at 0x0086A4A1");
    } else {
        sb_log_str("[wheel_steer] failed to hook wheel update call");
    }

    uint32_t slot = SB_SYM_CHASSIS_VT_PROC - SB_LINKED_IMAGE_BASE;
    uint32_t expected = (uint32_t)(sb_image_base() + (SB_SYM_CHASSIS_PROCESS - SB_LINKED_IMAGE_BASE));
    if (sb_verify_bytes(slot, &expected, sizeof(expected)) &&
        sb_patch_u32(slot, (uint32_t)(uintptr_t)&sb_chassis_process_hook)) {
        sb_log_str("[wheel_steer] hooked per-vehicle rotor update");
    } else {
        sb_log_str("[wheel_steer] chassis process hook unavailable");
    }

    int32_t rel_p = (int32_t)(SB_SYM_SOUND_IS_PLAYING_FN - (SB_SYM_ENGINE_PLAYING_CALL + 5u));
    uint8_t k_playing_expected[5] = { 0xE8u, (uint8_t)rel_p, (uint8_t)(rel_p >> 8), (uint8_t)(rel_p >> 16), (uint8_t)(rel_p >> 24) };
    static const uint8_t k_set_rtpc_expected[7] = { 0x55, 0x8B, 0xEC, 0xFF, 0x75, 0x08, 0xE8 };
    uint32_t playing_rva = SB_SYM_ENGINE_PLAYING_CALL - SB_LINKED_IMAGE_BASE;
    if (sb_verify_bytes(playing_rva, k_playing_expected, sizeof(k_playing_expected)) &&
        sb_verify_bytes(SB_SYM_AK_SET_RTPC_VALUE - SB_LINKED_IMAGE_BASE,
                        k_set_rtpc_expected, sizeof(k_set_rtpc_expected)) &&
        sb_hook_call(playing_rva, (const void *)&sb_engine_playing_hook)) {
        sb_log_str("[flight_audio] hooked engine playback check at 0x0086E719");
    } else {
        sb_log_str("[flight_audio] engine playback hook unavailable");
    }
}
