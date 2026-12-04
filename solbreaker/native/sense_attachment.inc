/* Native DAVA 11.21 item presentation. Include once in sandbox_client.c.
 * Network data can select a numeric local prefab, never an arbitrary path. */

#define SENSE_ATTACHMENT_SLOTS 18u
#define ATTACHMENT_CODE __attribute__((section(".sense_effects"), noinline))

typedef struct {
    Vector position, scale;
    float x, y, z, w;
} SenseAttachmentTransform;

typedef struct {
    uint32_t entity, generation, item, model, mount, animation, duration;
    uint32_t animation_at, next_lookup;
    SenseAttachmentTransform local;
    void *node;
    unsigned dirty, posed;
} SenseAttachment;

typedef struct {
    SenseAttachment rows[SENSE_ATTACHMENT_SLOTS];
} SenseAttachments;

static ATTACHMENT_CODE void sense_attachment_unload(uint32_t delta, SenseAttachment *row) {
    typedef void (THISCALL *EntityCall)(void *);
    if (row->node) {
        ((EntityCall)(0xd65d20u + delta))(row->node);  /* Entity::RemoveFromParent */
        ((EntityCall)(0x93e4c0u + delta))(row->node);  /* Release owned reference */
        row->node = 0;
    }
}

static ATTACHMENT_CODE void sense_attachment_clear(uint32_t delta, Sandbox *s) {
    SenseAttachments *attachments = s->sense_attachment;
    if (!attachments) return;
    for (unsigned i = 0; i < SENSE_ATTACHMENT_SLOTS; ++i) {
        sense_attachment_unload(delta, &attachments->rows[i]);
        attachments->rows[i].entity = 0;
    }
}

static float sense_attachment_word(uint32_t word) {
    float number;
    __builtin_memcpy(&number, &word, sizeof(number));
    return number;
}

static void sense_attachment_sincos(float angle, float *sine, float *cosine) {
    __asm__ volatile ("fsincos" : "=t"(*cosine), "=u"(*sine) : "0"(angle));
}

static ATTACHMENT_CODE void sense_attachment_rotation(SenseAttachmentTransform *transform, Vector angles) {
    float sx, cx, sy, cy, sz, cz;
    sense_attachment_sincos(angles.x * .5f, &sx, &cx);
    sense_attachment_sincos(angles.y * .5f, &sy, &cy);
    sense_attachment_sincos(angles.z * .5f, &sz, &cz);
    transform->x = sx*cy*cz - cx*sy*sz;
    transform->y = cx*sy*cz + sx*cy*sz;
    transform->z = cx*cy*sz - sx*sy*cz;
    transform->w = cx*cy*cz + sx*sy*sz;
}

static ATTACHMENT_CODE void sense_attachment_state(uint32_t delta, Sandbox *s, uint32_t entity,
        const uint32_t *words, unsigned count) {
    if (!entity || entity >= (1u << 29) || (count && count != 17u)) return;
    if (count && (!words[1] || !words[2] || words[2] > 65535u || words[3] < 1u || words[3] > 3u
                  || words[13] > 255u || words[14] > 60000u || words[15] > words[14]))
        return;
    Vector position = {0}, scale = {0}, angles = {0};
    if (count) {
        float values[9];
        for (unsigned i = 0; i < 9u; ++i) {
            float value = sense_attachment_word(words[i+4]);
            if (i < 6u ? !(value >= -100.f && value <= 100.f) : !(value >= .01f && value <= 20.f))
                return;
            values[i] = value;
        }
        /* BigWorld Y-up -> DAVA Z-up. The axis swap also reverses handedness. */
        position = (Vector){values[0], values[2], values[1]};
        angles = (Vector){-values[3], -values[5], -values[4]};
        scale = (Vector){values[6], values[8], values[7]};
    }
    SenseAttachments *attachments = s->sense_attachment;
    if (!attachments) {
        if (!count) return;
        typedef void *(STDCALL *Allocate)(void *, uint32_t, uint32_t, uint32_t);
        attachments = (*(Allocate *)(0x036ef224u + delta))(0, sizeof(*attachments), 0x3000, 4);
        if (!attachments) return;
        s->sense_attachment = attachments;
    }
    SenseAttachment *row = 0, *free_row = 0;
    for (unsigned i = 0; i < SENSE_ATTACHMENT_SLOTS; ++i) {
        SenseAttachment *candidate = &attachments->rows[i];
        if (candidate->entity == entity) {
            row = candidate;
            break;
        }
        if (!candidate->entity && !free_row)
            free_row = candidate;
    }
    if (!count) {
        if (row) {
            sense_attachment_unload(delta, row);
            row->entity = 0;
        }
        return;
    }
    if (!row) row = free_row;
    if (!row || (row->entity && words[0] < row->generation)) return;
    if (!row->entity || row->generation != words[0] || row->model != words[2] || row->mount != words[3]) {
        sense_attachment_unload(delta, row);
        row->next_lookup = 0;
    }
    row->entity = entity;
    row->generation = words[0];
    row->item = words[1];
    row->model = words[2];
    row->mount = words[3];
    row->animation = words[13];
    row->duration = words[14];
    row->animation_at = clock_ms(delta) - words[15];
    row->local.position = position;
    row->local.scale = scale;
    sense_attachment_rotation(&row->local, angles);
    row->dirty = 1;
}

static ATTACHMENT_CODE void *sense_attachment_parent(uint32_t delta, void *repository,
        const SenseAttachment *row) {
    typedef void *(THISCALL *FindVehicle)(void *, uint32_t);
    typedef void *(THISCALL *Component)(void *, uint32_t, int);
    void *logic = ((FindVehicle)(0x1804100u + delta))(repository, row->entity);
    void *tank = logic ? (void *)FIELD(logic, 0x74) : 0;
    if (!tank) return 0;
    void *parts = ((Component)(0xd55cb0u + delta))(tank, FIELD(delta, 0x4671af8), 0);
    if (!parts) return 0;
    /* Same hull/turret entities used by the stock armor/visual setup.
     * The muzzle is the node that parents the native muzzle flash (7be140). */
    static const unsigned offsets[] = {0x30, 0x28, 0x3c};
    void *parent = (void *)FIELD(parts, offsets[row->mount - 1]);
    return parent && FIELD(parent, 0x3c) ? parent : 0;
}

static ATTACHMENT_CODE void *sense_attachment_load(uint32_t delta, unsigned model) {
    typedef void *(THISCALL *PathConstruct)(void *, const char *);
    typedef void (THISCALL *PathDestroy)(void *);
    typedef void * (THISCALL *Load)(void *, void **, const void *);
    typedef void (THISCALL *Release)(void *);
    char path[40] = "~res:/SolbreakerSenseItems/";
    unsigned length = sizeof("~res:/SolbreakerSenseItems/") - 1;
    unsigned start = length;
    do {
        path[length++] = '0' + model % 10u;
        model /= 10u;
    } while (model);
    for (unsigned left = start, right = length - 1; left < right; ++left, --right) {
        char digit = path[left];
        path[left] = path[right];
        path[right] = digit;
    }
    __builtin_memcpy(&path[length], ".sc2", 5);
    uint32_t native_path[8];
    ((PathConstruct)(0x69c2a0u + delta))(native_path, path);
    void *node = 0;
    /* EntityCache::LoadEntityUnsafe fills an owning native RefPtr. This is
     * the stock path used for small reusable SC2 objects. */
    ((Load)(0xd637c0u + delta))(0, &node, native_path);
    ((PathDestroy)(0x6aafb0u + delta))(native_path);
    if (!node) return 0;
    if (!FIELD(node, 0x3c) || FIELD(node, 8) == FIELD(node, 0xc)) {
        ((Release)(0x93e4c0u + delta))(node);
        return 0;
    }
    return node;
}

static ATTACHMENT_CODE void sense_attachment_pose(uint32_t delta, SenseAttachment *row,
        uint32_t elapsed, unsigned animated) {
    typedef void (THISCALL *TransformSet)(void *, const SenseAttachmentTransform *);
    SenseAttachmentTransform pose = row->local;
    /* Motion 1 is a generic retract/thrust/recover action. It changes local
     * position, rotation and scale together, leaving the tank hierarchy alone. */
    if (animated) {
        float t = (float)elapsed / (float)row->duration;
        float thrust = t < .32f ? t/.32f : (1.f-t)/.68f;
        thrust = thrust*thrust*(3.f-2.f*thrust);
        if (row->animation == 2u) {
            pose.position.y += 1.12f*thrust;
        } else if (row->animation == 3u) {
            /* Z-axis slap sweep: wind back to the right, whip across the front, recover. */
            float yaw;
            if (t < .28f) {
                float u = t / .28f;
                u = u*u*(3.f-2.f*u);
                yaw = -1.15f*u;
            } else if (t < .56f) {
                float u = (t - .28f) / .28f;
                u = u*u*(3.f-2.f*u);
                yaw = -1.15f + 2.50f*u;
                float snap = 4.f*u*(1.f-u);
                pose.position.y += .32f*snap;
            } else {
                float u = (t - .56f) / .44f;
                u = u*u*(3.f-2.f*u);
                yaw = 1.35f*(1.f-u);
            }
            float sine, cosine;
            sense_attachment_sincos(.5f*yaw, &sine, &cosine);
            float x = pose.x, y = pose.y, z = pose.z, w = pose.w;
            pose.x = x*cosine + y*sine;
            pose.y = y*cosine - x*sine;
            pose.z = z*cosine + w*sine;
            pose.w = w*cosine - z*sine;
        } else if (row->animation == 4u) {
            /* Vertical overhead ground slam around X: wind up (+pitch), slam down (-pitch), hold, recover. */
            float pitch;
            if (t < .36f) {
                float u = t / .36f;
                u = u*u*(3.f-2.f*u);
                pitch = .88f*u;
                pose.position.y -= .18f*u;
                pose.position.z += .16f*u;
            } else if (t < .54f) {
                float u = (t - .36f) / .18f;
                u = u*u*(3.f-2.f*u);
                pitch = .88f - 1.68f*u;
                pose.position.y += -.18f + .52f*u;
                pose.position.z += .16f - .34f*u;
            } else if (t < .68f) {
                pitch = -.80f;
                pose.position.y += .34f;
                pose.position.z -= .18f;
            } else {
                float u = (t - .68f) / .32f;
                u = u*u*(3.f-2.f*u);
                pitch = -.80f*(1.f-u);
                pose.position.y += .34f*(1.f-u);
                pose.position.z -= .18f*(1.f-u);
            }
            float sine, cosine;
            sense_attachment_sincos(.5f*pitch, &sine, &cosine);
            float x = pose.x, y = pose.y, z = pose.z, w = pose.w;
            pose.x = x*cosine + w*sine;
            pose.y = y*cosine + z*sine;
            pose.z = z*cosine - y*sine;
            pose.w = w*cosine - x*sine;
        } else {
            pose.position.y += .78f*thrust;
            pose.position.z += .14f*thrust;
            pose.scale.y *= 1.f+.29f*thrust;
            float sine, cosine;
            sense_attachment_sincos(.20f*thrust, &sine, &cosine);
            float x = pose.x, y = pose.y, z = pose.z, w = pose.w;
            pose.x = x*cosine + w*sine;
            pose.y = y*cosine + z*sine;
            pose.z = z*cosine - y*sine;
            pose.w = w*cosine - x*sine;
        }
    }
    ((TransformSet)(0xd6c810u + delta))((void *)FIELD(row->node, 0x3c), &pose);
}

static ATTACHMENT_CODE void sense_attachment_draw(uint32_t delta, Sandbox *s, uint32_t now) {
    typedef void *(THISCALL *Repository)(void *);
    typedef void (THISCALL *Add)(void *, void *);
    SenseAttachments *attachments = s->sense_attachment;
    if (!attachments || !s->avatar || !s->scene) return;
    void *context = (void *)FIELD(s->avatar, 0x1f8);
    if (!context) return;
    void *repository = ((Repository)FIELD(FIELD(context, 0), 0x30))(context);
    if (!repository) return;
    for (unsigned i = 0; i < SENSE_ATTACHMENT_SLOTS; ++i) {
        SenseAttachment *row = &attachments->rows[i];
        if (!row->entity) continue;
        void *parent = sense_attachment_parent(delta, repository, row);
        if (!parent) {
            sense_attachment_unload(delta, row);
            continue;
        }
        if (!row->node) {
            if (row->next_lookup && (int32_t)(now - row->next_lookup) < 0) continue;
            row->next_lookup = now + 1000u;
            row->node = sense_attachment_load(delta, row->model);
            row->dirty = 1;
            if (!row->node) continue;
        }
        if ((void *)FIELD(row->node, 0x18) != parent)
            ((Add)FIELD(FIELD(parent, 0), 0x14))(parent, row->node);
        uint32_t elapsed = now - row->animation_at;
        unsigned active = row->animation && row->animation <= 4u && row->duration && elapsed < row->duration;
        if (row->dirty || active || row->posed) {
            sense_attachment_pose(delta, row, elapsed, active);
            row->posed = active;
            row->dirty = 0;
        }
    }
}

#undef ATTACHMENT_CODE
#undef SENSE_ATTACHMENT_SLOTS
