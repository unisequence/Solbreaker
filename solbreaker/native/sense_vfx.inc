/* DAVA presentation for server-owned Sense effects. Include after item attachments. */
#define VFX_CODE __attribute__((section(".sense_effects"), noinline))
#define SENSE_VFX_SLOTS 128u
#define SENSE_VFX_FRAMES 4u

#define SENSE_VFX_HEADER 7u
#define SENSE_VFX_FRAME_WORDS 11u
#define SENSE_VFX_MATERIALS 16u

typedef struct {
    uint32_t offset;
    Vector position, angles, scale;
    float opacity;
} SenseVfxKeyframe;

typedef struct {
    void *material;
    float color[4];
} SenseVfxMaterial;

typedef struct {
    uint32_t id, model, entity, mount, started, duration, count, retry;
    void *node;
    uint32_t last_sample;
    SenseAttachmentTransform last_pose;
    unsigned posed;
    unsigned materials_count;
    float last_opacity;
    SenseVfxMaterial materials[SENSE_VFX_MATERIALS];
    SenseVfxKeyframe frames[SENSE_VFX_FRAMES];
} SenseVfx;

typedef struct {
    SenseVfx rows[SENSE_VFX_SLOTS];
} SenseVfxScene;

static VFX_CODE void *sense_vfx_parent(uint32_t delta, Sandbox *s, uint32_t entity, uint32_t mount) {
    typedef void *(THISCALL *Repository)(void *);
    if (!s->scene || !s->avatar || mount > 4u) return 0;
    if (!mount) {
        /* GameScene and DAVA::Scene have different vtables. Both return this
         * from GetScene and inherit the Entity attachment methods. */
        uint32_t methods = FIELD(s->scene, 0);
        return methods && FIELD(s->scene, 0x3c) && FIELD(methods, 0x10) == 0x69d5e0u + delta
            && FIELD(methods, 0x14) == 0xd92170u + delta
            && FIELD(methods, 0x18) == 0xdc3470u + delta ? (void *)s->scene : 0;
    }
    if (mount == 4u) {
        SenseAttachments *attachments = s->sense_attachment;
        if (attachments) {
            for (unsigned i = 0; i < sizeof(attachments->rows)/sizeof(attachments->rows[0]); ++i) {
                SenseAttachment *row = &attachments->rows[i];
                if (row->entity == entity) return row->node;
            }
        }
        return 0;
    }
    void *context = (void *)FIELD(s->avatar, 0x1f8);
    if (!context) return 0;
    void *repository = ((Repository)FIELD(FIELD(context, 0), 0x30))(context);
    if (!repository) return 0;
    SenseAttachment reference = {.entity = entity, .mount = mount};
    return sense_attachment_parent(delta, repository, &reference);
}

/* Convert a local BigWorld point through the current DAVA world matrix.
 * TransformComponent updates the matrix at +0x60 (d72d70). Matrix4 translates
 * at indices 12-14 (d13800), and the native axes are X, Z, Y. */
static VFX_CODE __attribute__((unused)) Vector sense_vfx_world_position(void *parent, Vector local) {
    uint32_t transform = parent ? FIELD(parent, 0x3c) : 0;
    if (!transform) return local;
    const float *matrix = (const float *)(transform + 0x60u);
    return (Vector){
        matrix[0]*local.x + matrix[4]*local.z + matrix[8]*local.y + matrix[12],
        matrix[2]*local.x + matrix[6]*local.z + matrix[10]*local.y + matrix[14],
        matrix[1]*local.x + matrix[5]*local.z + matrix[9]*local.y + matrix[13],
    };
}

static VFX_CODE void sense_vfx_unload(uint32_t delta, SenseVfx *row) {
    if (row->node) {
        SenseAttachment model = {.node = row->node};
        sense_attachment_unload(delta, &model);
        row->node = 0;
        row->posed = 0;
        row->materials_count = 0;
    }
}

static VFX_CODE void sense_vfx_clear(uint32_t delta, Sandbox *s) {
    typedef int (STDCALL *ReleasePages)(void *, uint32_t, uint32_t);
    SenseVfxScene *scene = s->sense_vfx;
    if (!scene) return;
    for (unsigned i = 0; i < SENSE_VFX_SLOTS; ++i)
        sense_vfx_unload(delta, &scene->rows[i]);
    (*(ReleasePages *)(0x0376f274u + delta))(scene, 0, 0x8000);
    s->sense_vfx = 0;
}

static VFX_CODE int sense_vfx_decode(SenseVfx *row, const uint32_t *words, unsigned count) {
    if (count < SENSE_VFX_HEADER || !words[1] || words[1] > 65535u || words[2] >= (1u << 29)
            || words[3] > 4u || (words[3] && !words[2]) || words[4] > 600000u
            || words[5] > 600000u || (words[4] && words[5] >= words[4])
            || !words[6] || words[6] > SENSE_VFX_FRAMES
            || count != SENSE_VFX_HEADER + words[6] * SENSE_VFX_FRAME_WORDS)
        return 0;
    row->id = words[0];
    row->model = words[1];
    row->entity = words[2];
    row->mount = words[3];
    row->duration = words[4];
    row->count = words[6];
    for (unsigned i = 0; i < row->count; ++i) {
        const uint32_t *data = words + SENSE_VFX_HEADER + i*SENSE_VFX_FRAME_WORDS;
        if ((!i && data[0]) || (i && data[0] <= row->frames[i-1].offset)
                || data[0] > 600000u || (row->duration && data[0] > row->duration))
            return 0;
        float value[10];
        for (unsigned j = 0; j < 10u; ++j) {
            value[j] = sense_attachment_word(data[j+1]);
            if (j < 3u ? !(value[j] >= -65536.f && value[j] <= 65536.f)
                    : j < 6u ? !(value[j] >= -100.f && value[j] <= 100.f)
                    : j < 9u ? !(value[j] >= .01f && value[j] <= 100.f)
                    : !(value[j] >= 0.f && value[j] <= 1.f))
                return 0;
        }
        row->frames[i] = (SenseVfxKeyframe){
            data[0], {value[0], value[2], value[1]}, {-value[3], -value[5], -value[4]},
            {value[6], value[8], value[7]}, value[9],
        };
    }
    return 1;
}

static VFX_CODE void sense_vfx_state(uint32_t delta, Sandbox *s, const uint32_t *words, unsigned count) {
    if (!count) return;
    if (!words[0]) {
        if (count == 1u) sense_vfx_clear(delta, s);
        return;
    }
    SenseVfx incoming = {0};
    if (count != 1u && !sense_vfx_decode(&incoming, words, count)) return;
    SenseVfxScene *scene = s->sense_vfx;
    if (!scene) {
        if (count == 1u) return;
        typedef void *(STDCALL *Allocate)(void *, uint32_t, uint32_t, uint32_t);
        scene = (*(Allocate *)(0x0376f278u + delta))(0, sizeof(*scene), 0x3000, 4);
        if (!scene) return;
        s->sense_vfx = scene;
    }
    SenseVfx *row = 0, *free_row = 0;
    for (unsigned i = 0; i < SENSE_VFX_SLOTS; ++i) {
        SenseVfx *candidate = &scene->rows[i];
        if (candidate->id == words[0]) {
            row = candidate;
            break;
        }
        if (!candidate->id && !free_row) free_row = candidate;
    }
    if (count == 1u) {
        if (row) {
            sense_vfx_unload(delta, row);
            row->id = 0;
        }
        return;
    }
    if (!row) row = free_row;
    if (!row) return;
    /* Smooth in-place keyframe update when updating a live opaque world prop (e.g. football). */
    if (row->node && row->id == incoming.id && row->model == incoming.model
            && row->entity == incoming.entity && row->mount == incoming.mount) {
        row->started = clock_ms(delta) - words[5];
        row->duration = incoming.duration;
        row->count = incoming.count;
        row->last_sample = UINT32_MAX;
        __builtin_memcpy(row->frames, incoming.frames, sizeof(row->frames));
        return;
    }
    /* A start is a complete snapshot. Drop the old scene node with its authored
     * property values, so a resync never uses the sampled alpha as its base. */
    sense_vfx_unload(delta, row);
    incoming.started = clock_ms(delta) - words[5];
    incoming.last_sample = UINT32_MAX;
    *row = incoming;
}

static Vector sense_vfx_lerp(Vector from, Vector to, float t) {
    return (Vector){from.x+(to.x-from.x)*t, from.y+(to.y-from.y)*t, from.z+(to.z-from.z)*t};
}

static VFX_CODE void sense_vfx_materials(uint32_t delta, SenseVfx *row) {
    typedef void *(THISCALL *Component)(void *, uint32_t, int);
    typedef unsigned char (THISCALL *HasLocalProperty)(void *, const void *);
    typedef const float *(THISCALL *GetProperty)(void *, const void *);
    const void *flat_color = (const void *)(0x474eaa0u + delta);
    uint32_t begin = FIELD(row->node, 8), end = FIELD(row->node, 0xc);
    row->materials_count = 0;
    row->last_opacity = -1.f;
    /* Authored SC2 consists of a root and its meshes. On this client,
     * RenderComponent points to the object at +0x10. The object's
     * render batch vector is at +0x3c, and a batch's NMaterial is at +0x44. */
    for (uint32_t slot = begin; slot < end; slot += 4u) {
        void *node = (void *)FIELD(slot, 0);
        if (!node) continue;
        void *component = ((Component)(0xdb22e0u + delta))(node, FIELD(delta, 0x4728ba8), 0);
        if (!component || FIELD(component, 0) != 0x37ec12cu+delta) continue;
        void *object = (void *)FIELD(component, 0x10);
        if (!object) continue;
        uint32_t b = FIELD(object, 0x3c), e = FIELD(object, 0x40);
        for (; b < e && row->materials_count < SENSE_VFX_MATERIALS; b += 0xcu) {
            void *batch = (void *)FIELD(b, 4);
            void *material = batch ? (void *)FIELD(batch, 0x44) : 0;
            if (!material || FIELD(material, 0) != 0x37df82cu+delta) continue;
            if (!((HasLocalProperty)(0xce7e70u + delta))(material, flat_color)) continue;
            const float *rgba = ((GetProperty)(0xce5830u + delta))(material, flat_color);
            if (!rgba) continue;
            SenseVfxMaterial *sample = &row->materials[row->materials_count++];
            sample->material = material;
            __builtin_memcpy(sample->color, rgba, sizeof(sample->color));
        }
    }
}

static VFX_CODE void sense_vfx_opacity(uint32_t delta, SenseVfx *row, float opacity) {
    typedef void (THISCALL *SetProperty)(void *, const void *, const float *);
    if (row->last_opacity == opacity) return;
    row->last_opacity = opacity;
    const void *flat_color = (const void *)(0x474eaa0u + delta);
    for (unsigned i = 0; i < row->materials_count; ++i) {
        SenseVfxMaterial *sample = &row->materials[i];
        float rgba[4] = {sample->color[0], sample->color[1], sample->color[2], sample->color[3]*opacity};
        ((SetProperty)(0xd09760u + delta))(sample->material, flat_color, rgba);
    }
}

static VFX_CODE int sense_vfx_pose(uint32_t delta, SenseVfx *row, uint32_t elapsed) {
    typedef void (THISCALL *TransformSet)(void *, const SenseAttachmentTransform *);
    SenseVfxKeyframe *from = &row->frames[0], *to = from;
    float t = 0.f;
    for (unsigned i = 1; i < row->count; ++i) {
        to = &row->frames[i];
        if (elapsed < to->offset) {
            t = (float)(elapsed-from->offset)/(float)(to->offset-from->offset);
            break;
        }
        from = to;
    }
    SenseAttachmentTransform pose;
    pose.position = sense_vfx_lerp(from->position, to->position, t);
    pose.scale = sense_vfx_lerp(from->scale, to->scale, t);
    sense_attachment_rotation(&pose, sense_vfx_lerp(from->angles, to->angles, t));
    sense_vfx_opacity(delta, row, from->opacity+(to->opacity-from->opacity)*t);
    /* Repeated snapshots of a resting prop need no scene graph updates. */
    if (row->posed && !__builtin_memcmp(&pose, &row->last_pose, sizeof(pose))) return 0;
    row->last_pose = pose;
    row->posed = 1;
    ((TransformSet)(0xdc9820u + delta))((void *)FIELD(row->node, 0x3c), &pose);
    return 1;
}

static VFX_CODE void sense_vfx_frame(uint32_t delta, Sandbox *s, uint32_t now) {
    typedef void (THISCALL *Add)(void *, void *);
    typedef void (THISCALL *Remove)(void *);
    SenseVfxScene *scene = s->sense_vfx;
    if (!scene) return;
    for (unsigned i = 0; i < SENSE_VFX_SLOTS; ++i) {
        SenseVfx *row = &scene->rows[i];
        if (!row->id) continue;
        uint32_t elapsed = now - row->started;
        if (row->duration && elapsed >= row->duration) {
            sense_vfx_unload(delta, row);
            row->id = 0;
            continue;
        }
        void *parent = sense_vfx_parent(delta, s, row->entity, row->mount);
        if (!parent) {
            sense_vfx_unload(delta, row);
            continue;
        }
        if (!row->node) {
            if (row->retry && (int32_t)(now - row->retry) < 0) continue;
            row->retry = now + 250u;
            row->node = sense_attachment_load(delta, row->model);
            if (!row->node) continue;
            sense_vfx_materials(delta, row);
            row->last_sample = UINT32_MAX;
        }
        void *previous = (void *)FIELD(row->node, 0x18);
        uint32_t last = row->frames[row->count-1].offset;
        uint32_t sample = elapsed < last ? elapsed : last;
        int moved = 0;
        if (row->last_sample != sample) {
            moved = sense_vfx_pose(delta, row, sample);
            row->last_sample = sample;
        }
        /* The static scene root does not propagate local pose changes to
         * attached world props. Reattach the same node without reloading. */
        if (previous != parent || (!row->mount && moved)) {
            if (previous) ((Remove)(0xdc3370u + delta))(row->node);
            ((Add)FIELD(FIELD(parent, 0), 0x14))(parent, row->node);
        }
    }
}

#undef SENSE_VFX_FRAME_WORDS
#undef SENSE_VFX_HEADER
#undef SENSE_VFX_MATERIALS
#undef SENSE_VFX_FRAMES
#undef SENSE_VFX_SLOTS
#undef VFX_CODE
