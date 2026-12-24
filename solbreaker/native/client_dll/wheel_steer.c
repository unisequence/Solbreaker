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
    *out_c = 1.0f - x2 * (0.5f - x2 * (0.041666668f - x2 * (0.001388889f - x2 * (0.000024801587f - x2 * 0.0000002755732f))));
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
    *out_s = x * (1.0f - x2 * (0.16666667f - x2 * (0.008333334f - x2 * (0.0001984127f - x2 * 0.000002755732f))));
    *out_c = sign_c * (1.0f - x2 * (0.5f - x2 * (0.041666668f - x2 * (0.001388889f - x2 * (0.000024801587f - x2 * 0.0000002755732f)))));
}

static void ws_set_joint_axis(uint8_t *skel, uint32_t joint_idx, float x, float y, float z, float angle_rad) {
    uint32_t *dirty_flags = *(uint32_t **)(skel + 0x48);
    uint8_t *joints = *(uint8_t **)(skel + 0x54);
    if (!dirty_flags || !joints) return;

    uint8_t *j = joints + (size_t)joint_idx * 0x2Cu;
    float s = 0.0f, c = 1.0f;
    ws_sincos_full(0.5f * angle_rad, &s, &c);
    float q[4] = { x*s, y*s, z*s, c };
    sb_memcpy(j + 0x00, q, 16);
    j[0x28] |= 0x02u;

    dirty_flags[joint_idx] |= 0x02000000u;
    uint32_t min_dirty = *(uint32_t *)(skel + 0x90);
    if (joint_idx < min_dirty) {
        *(uint32_t *)(skel + 0x90) = joint_idx;
    }
}

static void ws_set_joint_yaw(uint8_t *skel, uint32_t joint_idx, float angle_rad) {
    ws_set_joint_axis(skel, joint_idx, 0.f, 0.f, 1.f, angle_rad);
}

static void ws_set_joint_pitch(uint8_t *skel, uint32_t joint_idx, float angle_rad) {
    ws_set_joint_axis(skel, joint_idx, 1.f, 0.f, 0.f, angle_rad);
}

static void ws_set_joint_pitch_z(uint8_t *skel, uint32_t joint_idx, float angle_rad, float z_val) {
    uint32_t *dirty_flags = *(uint32_t **)(skel + 0x48);
    uint8_t *joints = *(uint8_t **)(skel + 0x54);
    if (!dirty_flags || !joints) return;

    uint8_t *j = joints + (size_t)joint_idx * 0x2Cu;
    float s = 0.0f, c = 1.0f;
    ws_sincos_full(0.5f * angle_rad, &s, &c);
    float q[4] = { s, 0.0f, 0.0f, c };
    sb_memcpy(j + 0x00, q, 16);
    sb_memcpy(j + 0x18, &z_val, 4);
    j[0x28] |= 0x03u;

    dirty_flags[joint_idx] |= 0x03000000u;
    uint32_t min_dirty = *(uint32_t *)(skel + 0x90);
    if (joint_idx < min_dirty) {
        *(uint32_t *)(skel + 0x90) = joint_idx;
    }
}

static void ws_set_joint_pose(uint8_t *skel, uint32_t joint_idx,
                              float qx, float qy, float qz, float qw,
                              float px, float py, float pz) {
    uint32_t *dirty_flags = *(uint32_t **)(skel + 0x48);
    uint8_t *joints = *(uint8_t **)(skel + 0x54);
    if (!dirty_flags || !joints) return;

    uint8_t *j = joints + (size_t)joint_idx * 0x2Cu;
    float q[4] = { qx, qy, qz, qw };
    float p[3] = { px, py, pz };
    sb_memcpy(j + 0x00, q, 16);
    sb_memcpy(j + 0x10, p, 12);
    j[0x28] |= 0x03u;

    dirty_flags[joint_idx] |= 0x03000000u;
    uint32_t min_dirty = *(uint32_t *)(skel + 0x90);
    if (joint_idx < min_dirty) {
        *(uint32_t *)(skel + 0x90) = joint_idx;
    }
}

static void ws_set_joint_z(uint8_t *skel, uint32_t joint_idx, float z_val) {
    uint32_t *dirty_flags = *(uint32_t **)(skel + 0x48);
    uint8_t *joints = *(uint8_t **)(skel + 0x54);
    if (!dirty_flags || !joints) return;

    uint8_t *j = joints + (size_t)joint_idx * 0x2Cu;
    float q[4] = { 0.0f, 0.0f, 0.0f, 1.0f };
    sb_memcpy(j + 0x00, q, 16);
    sb_memcpy(j + 0x18, &z_val, 4);
    j[0x28] |= 0x03u;

    dirty_flags[joint_idx] |= 0x03000000u;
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

typedef struct {
    uint8_t *skel_l;
    uint8_t *skel_r;
    uint32_t l[15];
    uint32_t r[15];
    uint32_t count;
} A10Joints;

typedef struct {
    uint32_t entity;
    DWORD last_frame;
    float fan_angle;
    float gun_angle;
    float gun_rpm;
    float aileron;
    float elevator;
    float rudder;
    float flaps;
    float airbrake;
    float gear_retract;
    float gear_comp;
    float gear_vel;
    float taxi_phase;
    int was_airborne;
    float sink;
    float wheel_ang_main;
    float wheel_ang_nose;
    float wheel_spd;
    uint32_t count;
    float bind[2][15][3];    /* saved once per rig, never from a hidden or displaced joint */
    DWORD detached_at[4];   /* packet time, including time spent outside the camera */
    uint32_t old_damage;
    uint32_t old_racks;
    uint32_t detached_rails;
    float fan_rpm;
    DWORD received;
    uint32_t axes;       /* i8 pitch, roll, yaw and u8 throttle */
    uint32_t devices;    /* flags/sink rate, missiles, damage mask, signed travel (+128) */
    uint8_t *skeleton[2];
} A10State;

#define A10_SLOTS 64u
#define JET_STOPPED 1u
#define JET_FLAPS 2u
#define JET_GEAR 4u
#define JET_BRAKE 8u
#define JET_FIRING 16u
static A10State g_a10[A10_SLOTS];

static A10State *ws_a10_slot(uint32_t entity, DWORD now) {
    A10State *oldest = g_a10;
    DWORD max_age = 0;
    for (uint32_t i = 0; i < A10_SLOTS; ++i) {
        A10State *s = &g_a10[i];
        if (s->entity == entity) return s;
        DWORD age = s->entity ? now - (s->received ? s->received : s->last_frame) : 0xFFFFFFFFu;
        if (age > max_age) { max_age = age; oldest = s; }
    }
    *oldest = (A10State){ .entity = entity };
    return oldest;
}

static int ws_extract_a10_wheels(uint8_t *side, EntityGetCompFn get_comp, uint32_t type,
                                 uint8_t **out_skel, uint32_t out_j[15], uint32_t *out_count) {
    if (!side) return 0;
    uint8_t *w = *(uint8_t **)(side + 0x14);
    uint8_t *end = *(uint8_t **)(side + 0x18);
    void *entity = *(void **)(side + 0x08);
    if (!w || !entity) return 0;
    uint32_t n = 0u;
    if (end == w + 15u * 0x18u) n = 15u;
    else if (end == w + 10u * 0x18u) n = 10u;
    else return 0;
    uint8_t *skel = (uint8_t *)get_comp(entity, type, 0u);
    if (!skel) return 0;
    uint8_t *begin = *(uint8_t **)(skel + 0x54);
    uint8_t *limit = *(uint8_t **)(skel + 0x58);
    if (!begin || limit <= begin) return 0;
    size_t count = (size_t)(limit - begin) / 0x2Cu;
    for (uint32_t i = 0; i < n; ++i) {
        uint32_t ji = *(uint32_t *)(w + i * 0x18u + 0x04);
        if (ji >= count) return 0;
        out_j[i] = ji;
    }
    *out_skel = skel;
    *out_count = n;
    return 1;
}

static int ws_is_a10_jet(uint8_t *side_l, uint8_t *side_r, EntityGetCompFn get_comp,
                         uint32_t type, A10Joints *out) {
    uint32_t nl = 0u, nr = 0u;
    if (!ws_extract_a10_wheels(side_l, get_comp, type, &out->skel_l, out->l, &nl)) return 0;
    if (!ws_extract_a10_wheels(side_r, get_comp, type, &out->skel_r, out->r, &nr)) return 0;
    if (nl != nr) return 0;
    out->count = nl;
    uint8_t *jl = *(uint8_t **)(out->skel_l + 0x54);
    uint8_t *jr = *(uint8_t **)(out->skel_r + 0x54);
    const float *pl0 = (const float *)(jl + out->l[0] * 0x2Cu + 0x10);
    const float *pr0 = (const float *)(jr + out->r[0] * 0x2Cu + 0x10);
    /* A-10A Late ailerons sit at x = +-4.98 m (far wider than any tank chassis). */
    if (pl0[0] < -4.2f && pl0[0] > -5.8f && pr0[0] > 4.2f && pr0[0] < 5.8f) return 1;
    /* Detached ailerons leave the recognition window. Fan hubs stay
     * attached to the fuselage throughout the breakup and respawn. */
    if (nl != 15u) return 0;
    const float *fl = (const float *)(jl + out->l[3] * 0x2Cu + 0x10);
    const float *fr = (const float *)(jr + out->r[3] * 0x2Cu + 0x10);
    return fl[0] > -1.42f && fl[0] < -1.39f && fr[0] > 1.39f && fr[0] < 1.42f
        && fl[1] > -2.18f && fl[1] < -2.14f && fr[1] > -2.18f && fr[1] < -2.14f;
}

/* TFS1JET1 and chassis processing run on the game thread. The observer
 * has no local flight HUD, and may see several aircraft at once. */
void sb_jet_state(uint32_t entity, uint32_t axes, uint32_t devices) {
    if (!entity || (devices & 0x00F00000u) || ((devices >> 8) & 0x3Fu) > 6u || (axes >> 24) > 100u)
        return;
    DWORD now = GetTickCount();
    A10State *st = ws_a10_slot(entity, now);
    uint32_t changed = (devices ^ st->devices) >> 16;
    for (unsigned k = 0; k < 4; ++k) {
        if (changed & (1u << k)) st->detached_at[k] = now;
    }
    st->received = now;
    st->axes = axes;
    st->devices = devices;
}

static float ws_move_to(float value, float target, float step) {
    return value + ws_clamp(target - value, -step, step);
}

static float ws_axis(uint32_t v) {
    return ws_clamp((float)(int8_t)(v & 255u) * .01f, -1.f, 1.f);
}

static int ws_rail_present(unsigned i, unsigned damage, unsigned racks) {
    /* Restoring a panel alone must not move missiles across the aircraft. */
    unsigned remaining = racks & 0x3Fu;
    damage |= (racks >> 6) & 3u;
    if (damage & (1u << (i & 1u))) return 0;
    return remaining >= ((damage & 3u) ? 3u - i/2u : 6u - i);
}

/* Rigid debris: use one transform per detached structure. Rotate the local
 * offsets as well as the child orientations, including cross-side joints
 * L14/15 (pods) and R15 (left flap). Never resurrect a spent missile. */
static void ws_detach(A10State *st, const A10Joints *rig, unsigned k, DWORD now) {
    unsigned side = k & 1u;
    const float *pivot = st->bind[side][k < 2 ? 10 : 11];
    float t = ws_clamp((float)(now - st->detached_at[k]) * .001f, 0.f, 3.6f);
    float dir = side ? 1.f : -1.f;
    float sx, cx, sy, cy;
    ws_sincos_full(t * 1.55f, &sx, &cx);
    ws_sincos_full(t * 2.2f * dir, &sy, &cy);
    float x = sx*cy, y = sy*cx, z = sx*sy, w = cx*cy;
    for (unsigned s = 0; s < 2; ++s) {
        uint8_t *skel = st->skeleton[s];
        uint8_t *base = *(uint8_t **)(skel + 0x54);
        const uint32_t *idx = s ? rig->r : rig->l;
        for (unsigned j = 0; j < 15; ++j) {
            int member;
            if (k >= 2) member = s == side && (j == 11 || j == 2);
            else member = (s == side && (j == 0 || j == 4 || (j >= 6 && j <= 10) || j == 12))
                        || (!s && j == 13 + side)
                        || (s && j == (side ? 1u : 14u));
            if (!member) continue;
            float q[7];
            sb_memcpy(q, base + idx[j]*0x2Cu, sizeof(q));
            if (q[6] < -100.f) continue;
            if (t >= 3.6f) {
                ws_set_joint_z(skel, idx[j], -500.f);
                continue;
            }
            float a = q[4]-pivot[0], b = q[5]-pivot[1], c = q[6]-pivot[2];
            float u = 2.f*(y*c-z*b), v = 2.f*(z*a-x*c), r = 2.f*(x*b-y*a);
            ws_set_joint_pose(skel, idx[j],
                w*q[0]+x*q[3]+y*q[2]-z*q[1], w*q[1]+y*q[3]+z*q[0]-x*q[2],
                w*q[2]+z*q[3]+x*q[1]-y*q[0], w*q[3]-x*q[0]-y*q[1]-z*q[2],
                q[4]+w*u+y*r-z*v + dir*(5.f+2.f*t)*t,
                q[5]+w*v+z*u-x*r - (7.f+4.f*t)*t,
                q[6]+w*r+x*v-y*u + (3.f-7.5f*t)*t);
        }
    }
}

static void ws_update_a10_surfaces(uint32_t id, const A10Joints *a10, DWORD now, float dt) {
    A10State *st = ws_a10_slot(id, now);
    int current = st->received && now - st->received <= 800u;
    int replaced = st->skeleton[0] != a10->skel_l || st->skeleton[1] != a10->skel_r
                   || st->count != a10->count;
    int fresh = replaced || !st->last_frame || now - st->last_frame > ROTOR_TIMEOUT_MS;
    st->last_frame = now;
    uint32_t axes = current ? st->axes : 0u;
    /* A lost update must not revive the wings, reload missiles or lower the gear. */
    uint32_t devices = current ? st->devices :
        (st->received && !replaced ? st->devices & 0x000FFF0Fu : JET_GEAR | JET_FLAPS | (6u << 8));
    float pitch = ws_axis(axes), roll = ws_axis(axes >> 8), yaw = ws_axis(axes >> 16);
    float throttle = (float)(axes >> 24) * .01f;
    float gear = (devices & JET_GEAR) ? 0.f : 1.f;
    float flaps = (devices & JET_FLAPS) ? .46f : 0.f;
    float rpm = (devices & JET_STOPPED) ? 0.f : .32f + .68f * throttle;
    if (fresh) {
        st->skeleton[0] = a10->skel_l;
        st->skeleton[1] = a10->skel_r;
        st->gear_retract = gear;
        st->gear_comp = (devices >> 24) ? .085f : 0.f;
        st->gear_vel = st->taxi_phase = st->sink = 0.f;
        st->was_airborne = !(devices >> 24);
        if (replaced) {
            st->count = a10->count;
            st->old_damage = (devices >> 16) & 15u;
            st->old_racks = (devices >> 8) & 255u;
            st->detached_rails = 0;
            for (unsigned side = 0; side < 2; ++side) {
                uint8_t *joints = *(uint8_t **)(st->skeleton[side] + 0x54);
                const uint32_t *idx = side ? a10->r : a10->l;
                for (unsigned j = 0; j < st->count; ++j)
                    sb_memcpy(st->bind[side][j], joints + idx[j]*0x2Cu + 0x10, 12);
            }
        }
        st->wheel_ang_main = st->wheel_ang_nose = st->wheel_spd = 0.f;
        st->flaps = flaps;
        st->fan_rpm = rpm;
        st->gun_rpm = st->airbrake = 0.f;
        st->aileron = st->elevator = st->rudder = 0.f;
    }

    /* Integrate at render rate, with finite travel times. A 12 Hz server tick
     * is not a frame delta and must never be used to differentiate attitude. */
    st->aileron = ws_move_to(st->aileron, roll * .44f, 3.8f * dt);
    st->elevator = ws_move_to(st->elevator, -pitch * .49f, 4.f * dt);
    st->rudder = ws_move_to(st->rudder, yaw * .49f, 3.4f * dt);
    st->flaps = ws_move_to(st->flaps, flaps, .62f * dt);
    st->airbrake = ws_move_to(st->airbrake, (devices & JET_BRAKE) ? .68f : 0.f, 1.8f * dt);

    /* Each aileron is a split speed brake on a 6.5 degree dihedral hinge.
     * Positive X moves an aft edge down. A right roll lifts the right edge.
     * 01L/R drive the left lower/right upper, 05L/R the opposite leaves. */
    uint32_t dmg_mask = (devices >> 16) & 0x0Fu;
    uint32_t racks = (devices >> 8) & 0xFFu;
    float a = st->aileron * (1.f - .48f * st->airbrake);
    float b = st->airbrake;
    /* Chassis animation rewrites rotations only. Restore translations
     * before composing the new frame or a repaired airframe. */
    if (st->count == 15u && (st->old_damage || dmg_mask)) {
        for (unsigned side = 0; side < 2; ++side) {
            const uint32_t *idx = side ? a10->r : a10->l;
            for (unsigned j = 0; j < 15; ++j) {
                const float *p = st->bind[side][j];
                ws_set_joint_pose(st->skeleton[side], idx[j], 0, 0, 0, 1, p[0], p[1], p[2]);
            }
        }
    }
    ws_set_joint_axis(a10->skel_l, a10->l[0], .993572f, 0.f, -.113203f,  a + b);
    ws_set_joint_axis(a10->skel_l, a10->l[4], .993572f, 0.f, -.113203f,  a - b);
    ws_set_joint_axis(a10->skel_r, a10->r[0], .993572f, 0.f,  .113203f, -a - b);
    ws_set_joint_axis(a10->skel_r, a10->r[4], .993572f, 0.f,  .113203f, -a + b);
    ws_set_joint_pitch(a10->skel_l, a10->l[1], st->elevator);
    ws_set_joint_pitch(a10->skel_r, a10->r[1], st->flaps);
    ws_set_joint_axis(a10->skel_l, a10->l[2], 0.f, .06105f, .998135f, st->rudder);
    ws_set_joint_axis(a10->skel_r, a10->r[2], 0.f, .06105f, .998135f, st->rudder);
    /* Respect the installed inclination of TF34 shafts and gun barrels. */
    st->fan_rpm = ws_move_to(st->fan_rpm, rpm, dt * .72f);
    st->fan_angle += 31.f * st->fan_rpm * dt;
    if (st->fan_angle >= 6.28318530f) st->fan_angle -= 6.28318530f;
    ws_set_joint_axis(a10->skel_l, a10->l[3], 0.f, .997564f, .069756f, st->fan_angle);
    ws_set_joint_axis(a10->skel_r, a10->r[3], 0.f, .997564f, .069756f, -st->fan_angle);
    st->gun_rpm = (devices & JET_FIRING) ? 1.f : ws_move_to(st->gun_rpm, 0.f, dt * 2.4f);
    st->gun_angle += 36.f * st->gun_rpm * dt;
    if (st->gun_angle >= 6.28318530f) st->gun_angle -= 6.28318530f;
    ws_set_joint_axis(a10->skel_l, a10->l[5], 0.f, .999657f, -.026177f, st->gun_angle);

    /* Exactly invert the pack's -88/-78 degree deployed bind transforms,
     * with hydraulic stagger and damped oleo strut suspension on touchdown/taxi. */
    st->gear_retract = ws_move_to(st->gear_retract, gear, dt * 0.95f);
    float t = st->gear_retract;
    float tn = ws_clamp(t * 1.15f, 0.f, 1.f);
    float tl = ws_clamp((t - 0.05f) / 0.95f, 0.f, 1.f);
    float tr = ws_clamp((t - 0.11f) / 0.89f, 0.f, 1.f);
    float travel_n = tn*tn*(3.f - 2.f*tn);
    float travel_l = tl*tl*(3.f - 2.f*tl);
    float travel_r = tr*tr*(3.f - 2.f*tr);

    uint32_t travel = devices >> 24;
    int on_ground = travel != 0u;
    float speed_ms = on_ground ? ((float)travel - 128.f) * .5f : 0.f;
    float speed_kmh = (speed_ms < 0.f ? -speed_ms : speed_ms) * 3.6f;
    if (on_ground && st->was_airborne)
        st->gear_vel += ws_clamp(st->sink * .24f, .40f, 1.75f);
    if (!on_ground) st->sink = (float)((devices >> 5) & 7u);
    st->was_airborne = !on_ground;

    /* The pack is already in its loaded stance. Subtract the static sag
     * so a parked aircraft doesn't end up hovering 8.5 cm over the floor. */
    float comp_target = on_ground ? .085f : 0.f;
    unsigned steps = 1u + (unsigned)(dt * 120.f);
    float h = dt / steps;
    for (unsigned i = 0; i < steps; ++i) {
        st->gear_vel += (182.25f * (comp_target - st->gear_comp) - 12.96f * st->gear_vel) * h;
        st->gear_comp = ws_clamp(st->gear_comp + h * st->gear_vel, -.04f, .28f);
    }
    float bump_n = 0.f, bump_l = 0.f, bump_r = 0.f;
    if (on_ground && speed_kmh > 3.5f) {
        st->taxi_phase += dt * (4.0f + speed_kmh * 0.18f);
        if (st->taxi_phase > 628.31853f) st->taxi_phase -= 628.31853f;
        float amp = ws_clamp(speed_kmh / 65.f, 0.2f, 1.f);
        float s1 = 0.f, c1 = 0.f, s2 = 0.f, c2 = 0.f;
        ws_sincos_full(st->taxi_phase, &s1, &c1);
        ws_sincos_full(st->taxi_phase * 1.37f, &s2, &c2);
        bump_n = 0.020f * amp * s2;
        bump_l = 0.024f * amp * s1;
        bump_r = 0.024f * amp * c1;
    }
    float nose_extra = 0.f;
    if (on_ground) {
        if (devices & JET_BRAKE) nose_extra += 0.11f;
        else if (throttle > 0.72f) nose_extra -= 0.05f;
    }
    float dz_n = (1.f - travel_n) * ws_clamp(st->gear_comp - .085f + nose_extra + bump_n, -0.05f, 0.36f);
    float dz_l = (1.f - travel_l) * ws_clamp(st->gear_comp - .085f + bump_l, -0.04f, 0.34f);
    float dz_r = (1.f - travel_r) * ws_clamp(st->gear_comp - .085f + bump_r, -0.04f, 0.34f);
    ws_set_joint_pitch_z(a10->skel_r, a10->r[5], travel_n * 1.535890f, st->bind[1][5][2] + dz_n);
    ws_set_joint_pitch_z(a10->skel_l, a10->l[6], travel_l * 1.361357f, st->bind[0][6][2] + dz_l);
    ws_set_joint_pitch_z(a10->skel_r, a10->r[6], travel_r * 1.361357f, st->bind[1][6][2] + dz_r);

    /* 30-axis M103 rig: spinning landing gear wheels + ballistic wing/tail detachment. */
    if (a10->count >= 15u) {
        if (on_ground) st->wheel_spd = speed_ms;
        else st->wheel_spd = ws_move_to(st->wheel_spd, 0.f, dt * 8.f);
        /* DAVA +Y is forward and +Z is up. At the bottom of the tire
         * omega x (0,0,-r) must be -Y. Retraction itself remains +X. */
        st->wheel_ang_main -= st->wheel_spd * dt / .43556f;
        st->wheel_ang_nose -= st->wheel_spd * dt / .29270f;
        st->wheel_ang_main -= (int)(st->wheel_ang_main / 6.2831853f) * 6.2831853f;
        st->wheel_ang_nose -= (int)(st->wheel_ang_nose / 6.2831853f) * 6.2831853f;

        uint8_t *w_skels[3] = { a10->skel_r, a10->skel_l, a10->skel_r };
        uint32_t w_idx[3]   = { a10->r[13],  a10->l[12],  a10->r[12]  };
        float w_ang[3]      = { st->wheel_ang_nose, st->wheel_ang_main, st->wheel_ang_main };
        float w_retract[3]  = { travel_n * 1.535890f, travel_l * 1.361357f, travel_r * 1.361357f };
        float w_dz[3]       = { dz_n, dz_l, dz_r };
        for (int wi = 0; wi < 3; ++wi) {
            float sa = 0.f, ca = 1.f, sw = 0.f, cw = 1.f;
            ws_sincos_full(w_retract[wi], &sa, &ca);
            ws_sincos_full(0.5f * (w_ang[wi] + w_retract[wi]), &sw, &cw);
            unsigned side = wi != 1;
            const float *hub = st->bind[side][wi == 0 ? 13 : 12];
            const float *pivot = st->bind[side][wi == 0 ? 5 : 6];
            float dy = hub[1] - pivot[1], dz = hub[2] - pivot[2];
            float wy = pivot[1] + dy * ca - dz * sa;
            float wz = pivot[2] + dy * sa + dz * ca + w_dz[wi];
            ws_set_joint_pose(w_skels[wi], w_idx[wi], sw, 0.f, 0.f, cw, hub[0], wy, wz);
        }

        /* M103 uses real wheel joints for otherwise fixed geometry. Never
         * let the native tread animator roll a wing, fin or launcher. */
        for (unsigned side = 0; side < 2; ++side) {
            uint32_t const *idx = side ? a10->r : a10->l;
            ws_set_joint_pitch(st->skeleton[side], idx[10], 0.f);
            ws_set_joint_pitch(st->skeleton[side], idx[11], 0.f);
        }
        ws_set_joint_pitch(a10->skel_l, a10->l[13], 0.f);
        ws_set_joint_pitch(a10->skel_l, a10->l[14], 0.f);
        ws_set_joint_pitch(a10->skel_r, a10->r[14], st->flaps);
    }

    for (unsigned i = 0; i < 6; ++i) {
        unsigned side = i & 1u, j = 7u + i/2u;
        uint32_t idx = (side ? a10->r : a10->l)[j];
        if ((dmg_mask & ~st->old_damage) & (1u << side)) {
            if (ws_rail_present(i, st->old_damage, st->old_racks))
                st->detached_rails |= 1u << i;
        }
        if (!(dmg_mask & (1u << side))) st->detached_rails &= ~(1u << i);
        int visible = ws_rail_present(i, dmg_mask, racks) || (st->detached_rails & (1u << i));
        ws_set_joint_z(st->skeleton[side], idx, visible ? st->bind[side][j][2] : -500.f);
    }
    if (a10->count == 15u) {
        for (unsigned k = 0; k < 4; ++k)
            if (dmg_mask & (1u << k)) ws_detach(st, a10, k, now);
    }
    st->old_damage = dmg_mask;
    st->old_racks = racks;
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
        A10Joints a10;
        if (ws_is_a10_jet(sides[0], sides[1], get_comp, type, &a10)) {
            ws_update_a10_surfaces(id, &a10, now, dt);
            continue;
        }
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
static AkSetRtpcFn ws_set_rtpc;

/* The pilot hears a native gun prediction for every shell type. The launch
 * parameter exists exclusively on the A-10 1P gun clone. Let Wwise release
 * it even if the viewer leaves battle immediately after the final launch. */
void sb_a10_weapon_mix(int launch) {
    if (!ws_set_rtpc) return;
    static const char control[] = "sol_a10_launch";
    if (launch) ws_set_rtpc(control, 1.f, UINT64_MAX, 0, 4, 0);
    /* A real cannon round clears the gate immediately when switching back. */
    ws_set_rtpc(control, 0.f, UINT64_MAX, launch ? 620 : 0, 4, 0);
}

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
    static const char tf34[] = "tanks_pc_engine_usa_a10";
    const char *name = *(const char **)(event + 0x34);
    int jet = sb_flight_hud_is_jet();
    const char *expected = jet ? tf34 : engine;
    size_t size = jet ? sizeof(tf34) : sizeof(engine);
    if (!name || sb_strlen(name) != size - 1 || sb_memcmp(name, expected, size) != 0)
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
        ws_set_rtpc(jet ? "sol_a10_spool_down" : "sol_ka50_spool_down",
                    1.0f - rpm, id, playing ? 220 : 0, 4, 0);
    }
    if (rpm <= 0.0f && sb_flight_hud_engine_off()) {
        if (playing) {
            ((DavaSoundStopFn)(*(void ***)hybrid)[6])(hybrid, 0);
            sb_log_str(jet ? "[flight_audio] TF34 stopped" : "[flight_audio] Ka-50 rotor stopped");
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
    if (sb_verify_bytes(SB_SYM_AK_SET_RTPC_VALUE - SB_LINKED_IMAGE_BASE,
                        k_set_rtpc_expected, sizeof(k_set_rtpc_expected)))
        ws_set_rtpc = (AkSetRtpcFn)(sb_image_base() + (SB_SYM_AK_SET_RTPC_VALUE - SB_LINKED_IMAGE_BASE));
    if (ws_set_rtpc && sb_verify_bytes(playing_rva, k_playing_expected, sizeof(k_playing_expected)) &&
        sb_hook_call(playing_rva, (const void *)&sb_engine_playing_hook)) {
        sb_log_str("[flight_audio] hooked engine playback check at 0x0086E719");
    } else {
        sb_log_str("[flight_audio] engine playback hook unavailable");
    }
}
