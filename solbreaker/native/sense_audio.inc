/* Wwise integration for the pinned 11.21 PE32 client. Wwise calls below are
 * public SoundEngine/Query exports with their PE link-time addresses. */
#define SENSE_AUDIO_CODE __attribute__((section(".sense_effects"), noinline))
#define SENSE_AUDIO_SOURCES 128u
#define SENSE_AUDIO_BANKS 16u
#define SENSE_AUDIO_BANK_BYTES (32u * 1024u * 1024u)
#define SENSE_AUDIO_BANK_FORMAT 135u
#define SENSE_AUDIO_GAIN_RTPC 0x53425201u
#define SENSE_AUDIO_PITCH_RTPC 0x53425202u
#define SENSE_AUDIO_MUSIC 1u
#define SENSE_AUDIO_NONSPATIAL 2u
#define SENSE_AUDIO_LOOP 4u

typedef struct {
    Vector front, top, position;
} SenseAudioTransform;

typedef struct {
    uint32_t id, event, entity, mount, flags, bank, started, duration, clip_duration, retry;
    Vector offset, last_position;
    float gain, pitch;
    uint32_t playing;
    unsigned registered, dirty, posed;
} SenseAudioSource;

typedef struct {
    uint32_t id;
    unsigned loaded;
} SenseAudioBank;

typedef struct {
    SenseAudioSource sources[SENSE_AUDIO_SOURCES];
    SenseAudioBank banks[SENSE_AUDIO_BANKS];
    float volume[2];
    uint32_t next_volume, next_frame, active;
} SenseAudio;

typedef uint8_t (*SenseAudioInitialized)(void);
typedef uint32_t (*SenseAudioReleaseBank)(uint32_t, const void *);
typedef int (STDCALL *SenseAudioFree)(void *, uint32_t, uint32_t);

static uint64_t sense_audio_object(uint32_t id) {
    return UINT64_C(0x53424f4c00000000) | id;
}

static SENSE_AUDIO_CODE void sense_audio_stop(uint32_t delta, SenseAudioSource *row) {
    typedef void (*StopPlaying)(uint32_t, int32_t, uint32_t);
    typedef uint32_t (*Unregister)(uint64_t);
    if (row->registered && ((SenseAudioInitialized)(0x2622a50u + delta))()) {
        if (row->playing)
            ((StopPlaying)(0x2628670u + delta))(row->playing, 0, 4);
        ((Unregister)(0x2629000u + delta))(sense_audio_object(row->id));
    }
    row->playing = row->registered = row->posed = 0;
}

static SENSE_AUDIO_CODE void sense_audio_stop_all(uint32_t delta, SenseAudio *audio) {
    for (unsigned i = 0; i < SENSE_AUDIO_SOURCES; ++i) {
        SenseAudioSource *row = &audio->sources[i];
        if (!row->id) continue;
        sense_audio_stop(delta, row);
        row->id = 0;
    }
    audio->active = 0;
}

static SENSE_AUDIO_CODE void sense_audio_clear(uint32_t delta, Sandbox *s) {
    SenseAudio *audio = s->sense_audio;
    if (!audio) return;
    sense_audio_stop_all(delta, audio);
    if (((SenseAudioInitialized)(0x2622a50u + delta))()) {
        for (unsigned i = 0; i < SENSE_AUDIO_BANKS; ++i) {
            SenseAudioBank *bank = &audio->banks[i];
            if (bank->loaded)
                ((SenseAudioReleaseBank)(0x2628be0u + delta))(bank->id, 0);
        }
    }
    (*(SenseAudioFree *)(0x036ef220u + delta))(audio, 0, 0x8000);
    s->sense_audio = 0;
}

static SENSE_AUDIO_CODE unsigned sense_audio_open_bank(uint32_t delta, uint32_t id) {
    typedef uint32_t (STDCALL *Size)(void *, uint32_t *);
    typedef int (STDCALL *Read)(void *, void *, uint32_t, uint32_t *, void *);
    typedef int (STDCALL *Close)(void *);
    typedef void *(STDCALL *Allocate)(void *, uint32_t, uint32_t, uint32_t);
    typedef uint32_t (*LoadBank)(const void *, uint32_t, uint32_t *);
    char path[48] = "Data\\SolbreakerSenseAudio\\";
    unsigned start = sizeof("Data\\SolbreakerSenseAudio\\") - 1, end = start;
    uint32_t number = id;
    do {
        path[end++] = '0' + number % 10u;
        number /= 10u;
    } while (number);
    for (unsigned left = start, right = end - 1; left < right; ++left, --right) {
        char digit = path[left];
        path[left] = path[right];
        path[right] = digit;
    }
    __builtin_memcpy(path + end, ".bnk", 5);
    void *file = open_binding_file(delta, path, 0x80000000u, 3);
    if (file == (void *)UINT32_MAX) return 0;
    uint32_t high = 0;
    uint32_t length = (*(Size *)(0x036ef148u + delta))(file, &high);
    uint32_t *buffer = 0;
    if (!high && length >= 20u && length <= SENSE_AUDIO_BANK_BYTES)
        buffer = (*(Allocate *)(0x036ef224u + delta))(0, length, 0x3000, 4);
    uint32_t count = 0;
    int read = buffer && (*(Read *)(0x036ef194u + delta))(file, buffer, length, &count, 0);
    (*(Close *)(0x036ef320u + delta))(file);
    if (!buffer) return 0;
    uint32_t loaded_id = 0;
    unsigned loaded = read && count == length &&
        buffer[0] == 0x44484b42u && buffer[1] >= 12u && buffer[1] <= length - 8u &&
        buffer[2] == SENSE_AUDIO_BANK_FORMAT && buffer[3] == id &&
        ((LoadBank)(0x2622e50u + delta))(buffer, length, &loaded_id) == 1u;
    (*(SenseAudioFree *)(0x036ef220u + delta))(buffer, 0, 0x8000);
    if (loaded && id != loaded_id) {
        ((SenseAudioReleaseBank)(0x2628be0u + delta))(loaded_id, 0);
        return 0;
    }
    return loaded;
}

static SENSE_AUDIO_CODE unsigned sense_audio_bank(uint32_t delta, SenseAudio *audio, uint32_t id) {
    SenseAudioBank *slot = 0;
    for (unsigned i = 0; i < SENSE_AUDIO_BANKS; ++i) {
        SenseAudioBank *bank = &audio->banks[i];
        if (bank->id == id) return bank->loaded;
        if (!bank->id && !slot) slot = bank;
    }
    if (!slot) return 0;
    /* Cache missing assets too. A missing pack must never cause recurring file IO. */
    slot->id = id;
    slot->loaded = sense_audio_open_bank(delta, id);
    return slot->loaded;
}

static SENSE_AUDIO_CODE void sense_audio_remove(uint32_t delta, SenseAudio *audio,
        SenseAudioSource *row) {
    sense_audio_stop(delta, row);
    row->id = 0;
    --audio->active;
}

static SENSE_AUDIO_CODE void sense_audio_state(uint32_t delta, Sandbox *s,
        const uint32_t *words, unsigned count) {
    SenseAudio *audio = s->sense_audio;
    if (count != 1u && count != 13u && count != 14u) return;
    uint32_t id = words[0];
    if (count == 1u) {
        if (!audio) return;
        if (!id) {
            sense_audio_stop_all(delta, audio);
            return;
        }
        for (unsigned i = 0; i < SENSE_AUDIO_SOURCES; ++i) {
            SenseAudioSource *row = &audio->sources[i];
            if (row->id != id) continue;
            sense_audio_remove(delta, audio, row);
            return;
        }
        return;
    }
    uint32_t flags = words[7], duration = words[12], elapsed = words[10];
    uint32_t clip_duration = count == 14u ? words[13] : 0;
    if (!id || !words[1] || !words[11] || words[3] > 4u || words[2] >= (1u << 29) ||
            (words[3] && !words[2]) || (flags & ~7u) ||
            clip_duration > 600000u ||
            !duration || duration > 600000u || elapsed >= duration)
        return;
    Vector offset = {sense_attachment_word(words[4]), sense_attachment_word(words[5]),
                     sense_attachment_word(words[6])};
    float gain = sense_attachment_word(words[8]), pitch = sense_attachment_word(words[9]);
    if (!(offset.x >= -10000.f && offset.x <= 10000.f &&
          offset.y >= -10000.f && offset.y <= 10000.f &&
          offset.z >= -10000.f && offset.z <= 10000.f &&
          gain >= 0.f && gain <= 4.f && pitch >= -2400.f && pitch <= 2400.f))
        return;
    if (!audio) {
        typedef void *(STDCALL *Allocate)(void *, uint32_t, uint32_t, uint32_t);
        audio = (*(Allocate *)(0x036ef224u + delta))(0, sizeof(*audio), 0x3000, 4);
        if (!audio) return;
        audio->volume[0] = audio->volume[1] = 1.f;
        s->sense_audio = audio;
    }
    SenseAudioSource *free_row = 0;
    for (unsigned i = 0; i < SENSE_AUDIO_SOURCES; ++i) {
        SenseAudioSource *row = &audio->sources[i];
        if (row->id == id) {
            if (row->event != words[1] || row->bank != words[11]) return;
            row->offset = offset;
            row->gain = gain;
            row->pitch = pitch;
            row->duration = duration;
            row->dirty = 1;
            return;
        }
        if (!row->id && !free_row)
            free_row = row;
    }
    if (!free_row) return;
    uint32_t now = clock_ms(delta);
    *free_row = (SenseAudioSource){
        .id = id, .event = words[1], .entity = words[2], .mount = words[3], .flags = flags,
        .bank = words[11], .started = now - elapsed, .duration = duration,
        .clip_duration = clip_duration, .offset = offset,
        .gain = gain, .pitch = pitch, .dirty = 1,
    };
    ++audio->active;
}

static SENSE_AUDIO_CODE float sense_audio_slider(uint32_t delta, uint32_t parameter) {
    typedef uint32_t (*GetRtpc)(uint32_t, uint64_t, uint32_t, float *, uint32_t *);
    float value = 1.f;
    uint32_t scope = 1; /* RTPCValue_Global */
    if (((GetRtpc)(0x2629f70u + delta))(parameter, UINT64_MAX, 0, &value, &scope) != 1u ||
            !(value >= 0.f && value <= 1.f))
        return 1.f;
    return value;
}

static SENSE_AUDIO_CODE void sense_audio_parameters(uint32_t delta, const SenseAudio *audio,
        SenseAudioSource *row) {
    typedef uint32_t (*SetRtpc)(uint32_t, float, uint64_t, int32_t, uint32_t, uint8_t);
    SetRtpc set = (SetRtpc)(0x2627980u + delta);
    uint64_t object = sense_audio_object(row->id);
    float gain = row->gain * audio->volume[!!(row->flags & SENSE_AUDIO_MUSIC)];
    float db = -96.f;
    if (gain > .000016f) {
        /* 20*log10(ratio), with no libm or CRT dependency in the bridge. */
        const float db_per_octave = 6.0205999f;
        __asm__ volatile ("fyl2x" : "=t"(db) : "0"(gain), "u"(db_per_octave) : "st(1)");
        if (db > 12.f) db = 12.f;
    }
    set(SENSE_AUDIO_GAIN_RTPC, db, object, 0, 4, 0);
    set(SENSE_AUDIO_PITCH_RTPC, row->pitch, object, 0, 4, 0);
    row->dirty = 0;
}

static SENSE_AUDIO_CODE unsigned sense_audio_pose(uint32_t delta, Sandbox *s,
        SenseAudioSource *row) {
    typedef uint32_t (*SetPosition)(uint64_t, const SenseAudioTransform *);
    typedef uint32_t (*Listeners)(uint64_t, uint64_t *, uint32_t *);
    typedef uint32_t (*ListenerPosition)(uint64_t, SenseAudioTransform *);
    SenseAudioTransform pose = {.front = {0, 1, 0}, .top = {0, 0, -1}};
    uint64_t object = sense_audio_object(row->id);
    if (row->flags & SENSE_AUDIO_NONSPATIAL) {
        /* Author non-spatial events as 2D. If a 3D-configured event is used,
         * centering it on the default listener suppresses positional offsets. */
        uint64_t listener = 0;
        uint32_t count = 1;
        if (((Listeners)(0x2629b90u + delta))(object, &listener, &count) == 1u && count)
            ((ListenerPosition)(0x2629ab0u + delta))(listener, &pose);
    } else {
        Vector position = row->offset;
        if (row->mount) {
            void *parent = sense_vfx_parent(delta, s, row->entity, row->mount);
            if (!parent) return 0;
            position = sense_vfx_world_position(parent, position);
        }
        /* Blitz maps DAVA up to negative Wwise Z, as for the stock listener. */
        pose.position = (Vector){position.x, position.z, -position.y};
    }
    Vector step = {pose.position.x - row->last_position.x,
                   pose.position.y - row->last_position.y,
                   pose.position.z - row->last_position.z};
    if (!row->posed || step.x*step.x + step.y*step.y + step.z*step.z >= .0001f) {
        ((SetPosition)(0x26277b0u + delta))(object, &pose);
        row->last_position = pose.position;
        row->posed = 1;
    }
    return 1;
}

static SENSE_AUDIO_CODE void sense_audio_frame(uint32_t delta, Sandbox *s, uint32_t now) {
    typedef uint32_t (*Register)(uint64_t);
    typedef uint32_t (*Post)(uint32_t, uint64_t, uint32_t, void *, void *, uint32_t, void *, uint32_t);
    typedef uint32_t (*Seek)(uint32_t, uint64_t, int32_t, uint8_t, uint32_t);
    SenseAudio *audio = s->sense_audio;
    if (!audio || !audio->active || !s->avatar || !s->scene ||
            (audio->next_frame && (int32_t)(now - audio->next_frame) < 0) ||
            !((SenseAudioInitialized)(0x2622a50u + delta))())
        return;
    audio->next_frame = now + 33u;
    if (!audio->next_volume || (int32_t)(now - audio->next_volume) >= 0) {
        float main = sense_audio_slider(delta, 0x630c1c0fu);
        float effect = main * sense_audio_slider(delta, 0x549c6e9bu);
        float music = main * sense_audio_slider(delta, 0x0e91d70eu);
        if (effect != audio->volume[0] || music != audio->volume[1]) {
            audio->volume[0] = effect;
            audio->volume[1] = music;
            for (unsigned i = 0; i < SENSE_AUDIO_SOURCES; ++i)
                audio->sources[i].dirty = 1;
        }
        audio->next_volume = now + 250u;
    }
    for (unsigned i = 0; i < SENSE_AUDIO_SOURCES; ++i) {
        SenseAudioSource *row = &audio->sources[i];
        if (!row->id) continue;
        uint32_t elapsed = now - row->started;
        if (elapsed >= row->duration) {
            sense_audio_remove(delta, audio, row);
            continue;
        }
        if (row->retry && (int32_t)(now - row->retry) < 0) continue;
        uint64_t object = sense_audio_object(row->id);
        if (!row->registered) {
            if (!sense_audio_bank(delta, audio, row->bank)) {
                sense_audio_remove(delta, audio, row);
                continue;
            }
            if (((Register)(0x2625630u + delta))(object) != 1u) {
                row->retry = now + 200u;
                continue;
            }
            row->registered = row->dirty = 1;
        }
        if (!sense_audio_pose(delta, s, row)) {
            if (row->playing) {
                sense_audio_stop(delta, row);
                if (!(row->flags & SENSE_AUDIO_LOOP)) {
                    sense_audio_remove(delta, audio, row);
                    continue;
                }
            }
            row->retry = now + 200u;
            continue;
        }
        if (row->dirty) sense_audio_parameters(delta, audio, row);
        if (row->playing) continue;
        row->playing = ((Post)(0x2623660u + delta))(row->event, object, 0, 0, 0, 0, 0, 0);
        if (!row->playing) {
            sense_audio_remove(delta, audio, row);
            continue;
        }
        if ((row->flags & SENSE_AUDIO_LOOP) && row->clip_duration) {
            uint32_t clip_position = elapsed % row->clip_duration;
            if (clip_position)
                ((Seek)(0x26260f0u + delta))(row->event, object, clip_position, 0, row->playing);
        }
    }
}

#undef SENSE_AUDIO_CODE
#undef SENSE_AUDIO_SOURCES
#undef SENSE_AUDIO_BANKS
#undef SENSE_AUDIO_BANK_BYTES
#undef SENSE_AUDIO_BANK_FORMAT
#undef SENSE_AUDIO_GAIN_RTPC
#undef SENSE_AUDIO_PITCH_RTPC
#undef SENSE_AUDIO_MUSIC
#undef SENSE_AUDIO_NONSPATIAL
#undef SENSE_AUDIO_LOOP
