#include "double_recoil.h"
#include "log.h"
#include "patcher.h"
#include "symbols.h"

/*
 * Alternating left/right barrel recoil for imported Soviet twin-barrel heavy tanks
 * (IS-2-II, IS-3-II, ST-II).
 *
 * Hooks GunRecoilSystem::Process via vtable slot 9 (0x03719DA4 -> 0x0082BD00).
 * Twin-barrel vehicles split their gun mesh into:
 *   - gun_XX      (TankPartsComponent +0x20): LEFT barrel (child of gun_XX_mask)
 *   - gun_XX_mask (TankPartsComponent +0x1C): RIGHT barrel (pitched in turret space)
 * and mark GunRecoilComponent::durationBackward with sentinel 0.051337f.
 *
 * On odd shots (barrel == 0): native Process recoils gun_XX (LEFT) while gun_XX_mask
 * stays at its rest pivot.
 * On even shots (barrel == 1): after native Process writes recoilVec to gun_XX, we
 * move gun_XX_mask by quat_rotate(q_pitch, recoilVec) from its saved rest pivot and
 * counter-translate gun_XX by -recoilVec so the LEFT barrel stays rock-solid still
 * while the RIGHT barrel recoils smoothly along its pitched barrel axis.
 */

typedef void (__attribute__((thiscall)) *RecoilProcessFn)(void *self, float dt);
typedef void *(__attribute__((thiscall)) *RecoilMapLookupFn)(void *map, void *out_iter, void **ent_ptr);
typedef void *(__attribute__((thiscall)) *EntityGetCompFn)(void *entity, uint32_t comp_type, uint32_t index);

typedef struct {
    void *entity;
    uint32_t barrel;
    uint8_t was_active;
    uint8_t has_rest;
    float rest_x;
    float rest_y;
    float rest_z;
    float gun_rest_x;
    float gun_rest_y;
    float gun_rest_z;
} DoubleRecoilSlot;

#define DR_SLOTS 32u
#define DR_SENTINEL_BWD 0.051337f
#define DR_SENTINEL_EPS 0.0005f

static DoubleRecoilSlot g_dr_slots[DR_SLOTS];
static uint32_t g_dr_next = 0;
static int g_dr_logged = 0;

static float dr_fabs(float v) {
    return (v < 0.0f) ? -v : v;
}

static DoubleRecoilSlot *dr_get_slot(void *ent) {
    for (uint32_t i = 0; i < DR_SLOTS; i++) {
        if (g_dr_slots[i].entity == ent) {
            return &g_dr_slots[i];
        }
    }
    uint32_t idx = g_dr_next++ % DR_SLOTS;
    g_dr_slots[idx].entity = ent;
    g_dr_slots[idx].barrel = 1u; /* First toggle selects barrel 0 (left) */
    g_dr_slots[idx].was_active = 0u;
    g_dr_slots[idx].has_rest = 0u;
    g_dr_slots[idx].rest_x = 0.0f;
    g_dr_slots[idx].rest_y = 0.0f;
    g_dr_slots[idx].rest_z = 0.0f;
    g_dr_slots[idx].gun_rest_x = 0.0f;
    g_dr_slots[idx].gun_rest_y = 0.0f;
    g_dr_slots[idx].gun_rest_z = 0.0f;
    return &g_dr_slots[idx];
}

static uint32_t dr_joint_count(uint8_t *skel) {
    uint8_t *begin = *(uint8_t **)(skel + 0x54);
    uint8_t *end   = *(uint8_t **)(skel + 0x58);
    if (!begin || end <= begin) return 0u;
    return (uint32_t)((size_t)(end - begin) / 0x2Cu);
}

static void dr_set_joint_pos(uint8_t *skel, uint32_t jidx, float x, float y, float z) {
    uint32_t *dirty = *(uint32_t **)(skel + 0x48);
    uint8_t *joints = *(uint8_t **)(skel + 0x54);
    if (!dirty || !joints || jidx >= dr_joint_count(skel)) return;

    uint8_t *j = joints + (size_t)jidx * 0x2Cu;
    sb_memcpy(j + 0x10, &x, 4);
    sb_memcpy(j + 0x14, &y, 4);
    sb_memcpy(j + 0x18, &z, 4);
    j[0x28] |= 0x01u;

    dirty[jidx] |= 0x02000000u;
    uint32_t min_dirty = *(uint32_t *)(skel + 0x90);
    if (jidx < min_dirty) {
        *(uint32_t *)(skel + 0x90) = jidx;
    }
}

static void dr_quat_rotate(const uint8_t *joint, float vx, float vy, float vz,
                           float *ox, float *oy, float *oz)
{
    float qx, qy, qz, qw;
    sb_memcpy(&qx, joint + 0x00, 4);
    sb_memcpy(&qy, joint + 0x04, 4);
    sb_memcpy(&qz, joint + 0x08, 4);
    sb_memcpy(&qw, joint + 0x0C, 4);

    /* t = 2 * cross(q.xyz, v); v' = v + qw * t + cross(q.xyz, t) */
    float tx = 2.0f * (qy * vz - qz * vy);
    float ty = 2.0f * (qz * vx - qx * vz);
    float tz = 2.0f * (qx * vy - qy * vx);

    *ox = vx + qw * tx + (qy * tz - qz * ty);
    *oy = vy + qw * ty + (qz * tx - qx * tz);
    *oz = vz + qw * tz + (qx * ty - qy * tx);
}

static int dr_is_double_barrel(void *ent, EntityGetCompFn get_comp, uint32_t rc_type) {
    uint8_t *rc = (uint8_t *)get_comp(ent, rc_type, 0u);
    if (!rc) return 0;
    float dur_bwd = 0.0f;
    sb_memcpy(&dur_bwd, rc + 0x14, 4);
    return dr_fabs(dur_bwd - DR_SENTINEL_BWD) < DR_SENTINEL_EPS;
}

static void __attribute__((thiscall)) sb_gun_recoil_process_hook(void *self, float dt) {
    uintptr_t base = sb_image_base();
    RecoilProcessFn orig = (RecoilProcessFn)(base + (SB_SYM_GUN_RECOIL_PROCESS - SB_LINKED_IMAGE_BASE));
    if (!self) {
        orig(self, dt);
        return;
    }

    uint8_t *sys = (uint8_t *)self;
    void **ent_begin = *(void ***)(sys + 0x34);
    void **ent_end   = *(void ***)(sys + 0x38);
    if (!ent_begin || ent_end <= ent_begin) {
        orig(self, dt);
        return;
    }

    EntityGetCompFn get_comp = (EntityGetCompFn)(base + (SB_SYM_ENTITY_GET_COMP - SB_LINKED_IMAGE_BASE));
    RecoilMapLookupFn lookup = (RecoilMapLookupFn)(base + (SB_SYM_GUN_RECOIL_LOOKUP - SB_LINKED_IMAGE_BASE));
    uint32_t rc_type = *(uint32_t *)(base + (SB_SYM_GUN_RECOIL_COMP_TYPE - SB_LINKED_IMAGE_BASE));
    uint32_t tp_type = *(uint32_t *)(base + (SB_SYM_TANK_PARTS_COMP_TYPE - SB_LINKED_IMAGE_BASE));
    void *state_map = (void *)(sys + 0x60);

    /* Phase 1 (pre-Process): detect newly triggered shots (active==1 && elapsed==0)
     * and toggle left/right barrel parity. */
    for (void **it = ent_begin; it < ent_end; it++) {
        void *ent = *it;
        if (!ent || !dr_is_double_barrel(ent, get_comp, rc_type)) continue;

        uint8_t iter_buf[16];
        void *ent_copy = ent;
        uint8_t **st_ptr = (uint8_t **)lookup(state_map, iter_buf, &ent_copy);
        if (!st_ptr || !*st_ptr) continue;
        uint8_t *st = *st_ptr;
        uint8_t active = st[0x0C];
        float elapsed = 0.0f;
        sb_memcpy(&elapsed, st + 0x10, 4);

        DoubleRecoilSlot *slot = dr_get_slot(ent);
        uint8_t *tp = (uint8_t *)get_comp(ent, tp_type, 0u);
        uint8_t *skel = tp ? *(uint8_t **)(tp + 0x10) : NULL;
        uint32_t mask_idx = tp ? *(uint32_t *)(tp + 0x1C) : 0xFFFFFFFFu;
        uint32_t gun_idx  = tp ? *(uint32_t *)(tp + 0x20) : 0xFFFFFFFFu;
        uint32_t jcnt = skel ? dr_joint_count(skel) : 0u;

        if (skel && mask_idx < jcnt && gun_idx < jcnt && !slot->has_rest && !active && !slot->was_active) {
            uint8_t *joints = *(uint8_t **)(skel + 0x54);
            uint8_t *mj = joints + (size_t)mask_idx * 0x2Cu;
            uint8_t *gj = joints + (size_t)gun_idx  * 0x2Cu;
            sb_memcpy(&slot->rest_x, mj + 0x10, 4);
            sb_memcpy(&slot->rest_y, mj + 0x14, 4);
            sb_memcpy(&slot->rest_z, mj + 0x18, 4);
            sb_memcpy(&slot->gun_rest_x, gj + 0x10, 4);
            sb_memcpy(&slot->gun_rest_y, gj + 0x14, 4);
            sb_memcpy(&slot->gun_rest_z, gj + 0x18, 4);
            slot->has_rest = 1u;
        }

        if (active && elapsed == 0.0f) {
            slot->barrel ^= 1u;
            if (!g_dr_logged) {
                g_dr_logged = 1;
                sb_log_kv_int("[double_recoil] active twin-barrel tank, barrel=", (int32_t)slot->barrel);
            }
            /* If switching back to left barrel while right was mid-recoil, snap right to rest. */
            if (slot->barrel == 0u && slot->has_rest && skel && mask_idx < jcnt) {
                dr_set_joint_pos(skel, mask_idx, slot->rest_x, slot->rest_y, slot->rest_z);
            }
        }
        slot->was_active = active;
    }

    /* Phase 2: run native GunRecoilSystem::Process (animates gun_XX joint). */
    orig(self, dt);

    /* Phase 3 (post-Process): when barrel == 1 (right), transfer recoil delta from gun_XX
     * to gun_XX_mask and hold gun_XX (left barrel) rock-solid at its rest position. */
    for (void **it = ent_begin; it < ent_end; it++) {
        void *ent = *it;
        if (!ent || !dr_is_double_barrel(ent, get_comp, rc_type)) continue;

        DoubleRecoilSlot *slot = dr_get_slot(ent);
        if (slot->barrel != 1u || !slot->has_rest) continue;

        uint8_t iter_buf[16];
        void *ent_copy = ent;
        uint8_t **st_ptr = (uint8_t **)lookup(state_map, iter_buf, &ent_copy);
        if (!st_ptr || !*st_ptr) continue;
        uint8_t active = (*st_ptr)[0x0C];

        uint8_t *tp = (uint8_t *)get_comp(ent, tp_type, 0u);
        if (!tp) continue;
        uint8_t *skel = *(uint8_t **)(tp + 0x10);
        uint32_t mask_idx = *(uint32_t *)(tp + 0x1C);
        uint32_t gun_idx  = *(uint32_t *)(tp + 0x20);
        uint32_t jcnt = skel ? dr_joint_count(skel) : 0u;
        if (!skel || mask_idx >= jcnt || gun_idx >= jcnt) continue;

        if (active) {
            uint8_t *joints = *(uint8_t **)(skel + 0x54);
            uint8_t *gj = joints + (size_t)gun_idx * 0x2Cu;
            uint8_t *mj = joints + (size_t)mask_idx * 0x2Cu;
            float rx, ry, rz;
            sb_memcpy(&rx, gj + 0x10, 4);
            sb_memcpy(&ry, gj + 0x14, 4);
            sb_memcpy(&rz, gj + 0x18, 4);

            float dx = rx - slot->gun_rest_x;
            float dy = ry - slot->gun_rest_y;
            float dz = rz - slot->gun_rest_z;
            /* Sanity clamp so stale/uninitialized joint coords can never teleport a barrel. */
            if (dr_fabs(dx) > 1.2f || dr_fabs(dy) > 1.2f || dr_fabs(dz) > 1.2f) {
                dr_set_joint_pos(skel, mask_idx, slot->rest_x, slot->rest_y, slot->rest_z);
                dr_set_joint_pos(skel, gun_idx, slot->gun_rest_x, slot->gun_rest_y, slot->gun_rest_z);
                continue;
            }
            /* If gun_XX is a child of gun_XX_mask, gun_rest is near (0,0,0) and recoil is
             * in gun-local space; if sibling, gun_rest is at gunPosition in turret space. */
            int is_child = (dr_fabs(slot->gun_rest_x) + dr_fabs(slot->gun_rest_y) + dr_fabs(slot->gun_rest_z)) < 0.05f;
            if (is_child) {
                float tx, ty, tz;
                dr_quat_rotate(mj, dx, dy, dz, &tx, &ty, &tz);
                dr_set_joint_pos(skel, mask_idx, slot->rest_x + tx, slot->rest_y + ty, slot->rest_z + tz);
                dr_set_joint_pos(skel, gun_idx, slot->gun_rest_x - dx, slot->gun_rest_y - dy, slot->gun_rest_z - dz);
            } else {
                dr_set_joint_pos(skel, mask_idx, slot->rest_x + dx, slot->rest_y + dy, slot->rest_z + dz);
                dr_set_joint_pos(skel, gun_idx, slot->gun_rest_x, slot->gun_rest_y, slot->gun_rest_z);
            }
        } else {
            dr_set_joint_pos(skel, mask_idx, slot->rest_x, slot->rest_y, slot->rest_z);
            dr_set_joint_pos(skel, gun_idx, slot->gun_rest_x, slot->gun_rest_y, slot->gun_rest_z);
            slot->was_active = 0u;
        }
    }
}

void sb_double_recoil_install(void) {
    uintptr_t base = sb_image_base();
    uint32_t slot_rva = SB_SYM_GUN_RECOIL_VT_PROC - SB_LINKED_IMAGE_BASE;
    uint32_t expected_va = (uint32_t)(base + (SB_SYM_GUN_RECOIL_PROCESS - SB_LINKED_IMAGE_BASE));
    if (!sb_verify_bytes(slot_rva, &expected_va, 4u)) {
        sb_log_str("[double_recoil] vtable slot 9 mismatch, skipping hook");
        return;
    }
    if (sb_patch_u32(slot_rva, (uint32_t)(uintptr_t)&sb_gun_recoil_process_hook)) {
        sb_log_str("[double_recoil] hooked GunRecoilSystem::Process vtable slot 9 at 0x03719DA4");
    } else {
        sb_log_str("[double_recoil] failed to patch GunRecoilSystem::Process vtable slot");
    }
}
