/* Solbreaker sandbox bridge for the pinned PE32 client. Game addresses are
 * link-time virtual addresses. The DLL owns the state pointer and allocates
 * the state itself RW/NX. */
#include <stdint.h>
#include "client_dll/symbols.h"

extern int tfs_recon_message(uint32_t delta, const uint32_t *first, const uint32_t *first_end,
                             const uint32_t *second, const uint32_t *second_end);
extern void tfs_recon_reset(uint32_t delta, uint32_t *layer);
extern void tfs_recon_aim_end(uint32_t delta, uint32_t *rotator);
#ifdef SOLBREAKER_DLL
extern uint32_t g_sb_game_delta;
extern void sb_shader_pack_set_cutscene(float letterbox, float jojo_rush, float impact_flash);
#define SB_ASM_USED __attribute__((used))
/* Register- and EFLAGS-preserving jump into relocated wotblitz.exe VA. */
#define SB_JMP_ATT(va) \
    "pushl $" #va "\n" \
    "pushfl\n" \
    "pushl %eax\n" \
    "movl _g_sb_game_delta, %eax\n" \
    "addl %eax, 8(%esp)\n" \
    "popl %eax\n" \
    "popfl\n" \
    "ret\n"
#define SB_JMP_INTEL(va) \
    "push " #va "\n" \
    "pushfd\n" \
    "push eax\n" \
    "mov eax, dword ptr [_g_sb_game_delta]\n" \
    "add dword ptr [esp+8], eax\n" \
    "pop eax\n" \
    "popfd\n" \
    "ret\n"
#else
#define SB_ASM_USED
#endif

#define FIELD(p, o) (*(uint32_t *)((uintptr_t)(p) + (o)))
#define STDCALL __attribute__((stdcall))
#define THISCALL __attribute__((thiscall))
#define HEAT_ARC_SEGMENTS 40u
#define BOOST 1u
#define FLIGHT 2u
#define ASCEND 4u
#define DESCEND 8u
#define MISSILE_VIEW 16u
#define SPAWN_TARGET 32u
#define GRAVITY_JUMP 64u
#define FAST_RELOAD 128u
#define TELEPORT 256u
#define NEXT_TARGET 512u
#define TOGGLE_TARGET_FIRE 1024u
#define CLEAR_TARGETS 2048u
#define RESTORE_HP 4096u
#define BOSS_PICK_ROLE 8192u
#define BOSS_RESPAWN 16384u
#define CHANGE_TANK 65536u
#define TIME_STOP (1u << 17)
#define BRANCH_SHOT_BASE (1u << 30)
#define GOD_MODE 32768u
#define REMOVE_TARGET (1u << 18)
#define PICK_TARGET (1u << 19)
#define USE_ABILITY (1u << 21)
#define TARGET_SELECTED (1u << 20)
#define TARGET_UNAVAILABLE (1u << 21)
#define TARGET_AI (1u << 22)
#define TARGET_AI_CHANGED (1u << 23)
#define TARGET_AI_MISSING (1u << 24)
#define TOGGLE_MAP_BORDER (1u << 25)
#define TANK_STATS (1u << 29)
#define PRACTICE_MENU (1u << 30)
#define QUICK_TARGETS_CAP 0x2000u
#define SMOOTH_GROUND_MARKER 0x1000u
#define PRACTICE_FEEDBACK (1u << 31)
#define MAP_BORDER_OPEN (1u << 26)
#define MAP_BORDER_CLOSED (1u << 27)
#define MAP_BORDER_OUTSIDE (1u << 28)
#define MAP_BORDER_NOTICES (MAP_BORDER_OPEN | MAP_BORDER_CLOSED | MAP_BORDER_OUTSIDE)
#define PRACTICE_ACTIONS (NEXT_TARGET | TOGGLE_TARGET_FIRE | CLEAR_TARGETS | REMOVE_TARGET)
#define ONE_SHOT_ACTIONS (SPAWN_TARGET | GRAVITY_JUMP | TELEPORT | PRACTICE_ACTIONS | RESTORE_HP)

/* Protocol v2 wire layout (TFS-SBX2\0): disjoint held-state bits and u8 opcodes. */
#define SBX2_HELD_BOOST        (1u << 0)
#define SBX2_HELD_FLIGHT       (1u << 1)
#define SBX2_HELD_ASCEND       (1u << 2)
#define SBX2_HELD_DESCEND      (1u << 3)
#define SBX2_HELD_MISSILE_VIEW (1u << 4)
#define SBX2_HELD_FAST_RELOAD  (1u << 5)
#define SBX2_HELD_GOD_MODE     (1u << 6)
#define SBX2_HELD_SALVO        (1u << 7)
#define SBX2_HELD_FLARE        (1u << 8)
#define SBX2_HELD_ENGINE_TOGGLE (1u << 9)
#define SBX2_HELD_RUDDER_LEFT  (1u << 10)
#define SBX2_HELD_RUDDER_RIGHT (1u << 11)
#define SBX2_HELD_AIRBRAKE     (1u << 12)
#define SBX2_HELD_FREE_LOOK    (1u << 13)
#define SBX2_HELD_FIRE         (1u << 14)

#define SBX2_OP_STATE              0u
#define SBX2_OP_SPAWN_TARGET       1u
#define SBX2_OP_GRAVITY_JUMP       2u
#define SBX2_OP_TELEPORT           3u
#define SBX2_OP_NEXT_TARGET        4u
#define SBX2_OP_TOGGLE_TARGET_FIRE 5u
#define SBX2_OP_CLEAR_TARGETS      6u
#define SBX2_OP_RESTORE_HP         7u
#define SBX2_OP_BOSS_PICK_ROLE     8u
#define SBX2_OP_BOSS_RESPAWN       9u
#define SBX2_OP_CHANGE_TANK        10u
#define SBX2_OP_TIME_STOP          11u
#define SBX2_OP_REMOVE_TARGET      12u
#define SBX2_OP_PICK_TARGET        13u
#define SBX2_OP_USE_ABILITY        14u
#define SBX2_OP_ITEM_TRIGGER       15u
#define SBX2_OP_TARGET_AI          16u
#define SBX2_OP_TOGGLE_MAP_BORDER  17u
#define SBX2_OP_TANK_STATS         18u
#define SBX2_OP_PRACTICE_MENU      19u
#define SBX2_OP_AUTOCANNON         20u
/* The pinned keyboard registry uses 0 through 0x32 for stock actions. */
#define FIRST_SANDBOX_ACTION 0x33u
#define SANDBOX_ACTION_COUNT 15u
#define PLACE_TARGET_KEY (1u << 3)
#define TELEPORT_KEY (1u << 5)
#define RESTORE_HP_KEY (1u << 9)
#define GOD_MODE_KEY (1u << 10)
#define REMOVE_TARGET_KEY (1u << 11)
#define JUMP_KEY (1u << 12)
#define SANDBOX_KEYS (JUMP_KEY - 1u)
#define ABILITY_ONE_ACTION 7u /* Native Consumables4 / ABILITY 1. */
#define ABILITY_TWO_ACTION (FIRST_SANDBOX_ACTION + 13u)
#define ABILITY_SHIFT 26u
#define ABILITY_KEYS (7u << ABILITY_SHIFT)

typedef struct { char text[16]; uint32_t size, capacity; } NativeString;
typedef struct { uint32_t device, key, modifiers, phase; } KeyBinding;
typedef struct { const uint32_t *begin, *end, *capacity; } ActionVector;
typedef int (THISCALL *NativeBind)(void *, uint32_t, NativeString, const KeyBinding *);
typedef struct { uint32_t key, modifiers; } SavedKey;
/* Keep the old fifth entry, reserved for jump, in the on-disk layout. */
typedef struct { uint32_t magic; SavedKey keys[SANDBOX_ACTION_COUNT]; } SavedBindings;
#define BINDINGS_MAGIC 0x314b4253u  /* SBK1 */

/* The launcher runs the executable from the prepared client's client/ directory. */
static const char bindings_path[] = "..\\documents\\solbreaker-keybinds.bin";
static const char blur_path[] = "..\\documents\\solbreaker-motion-blur.bin";
static const char fov_path[] __attribute__((section(".boss_rodata"))) = "..\\documents\\solbreaker-fov.bin";
static const char fov_temp[] __attribute__((section(".boss_rodata"))) = "..\\documents\\solbreaker-fov.tmp";
static const char blur_temp[] = "..\\documents\\solbreaker-motion-blur.tmp";
static const char bindings_temp[] = "..\\documents\\solbreaker-keybinds.tmp";
__attribute__((section(".boss_rodata")))
static const char keyboard_path[] = "..\\documents\\solbreaker-keyboard.bin";
__attribute__((section(".boss_rodata")))
static const char keyboard_temp[] = "..\\documents\\solbreaker-keyboard.tmp";

__attribute__((section(".boss_rodata")))
static const NativeString binding_names[] = {
    {"SolBoost", 8, 15}, {"SolFlight", 9, 15}, {"SolMissile", 10, 15},
    {"SolTarget", 9, 15}, {"SolJump", 7, 15}, {"SolReload", 9, 15},
    {"SolTeleport", 11, 15},
    {"SolNextTank", 11, 15}, {"SolTargetFire", 13, 15}, {"SolClear", 8, 15},
    {"SolHeal", 7, 15}, {"SolGod", 6, 15}, {"SolRemove", 9, 15},
    {"SolAbility2", 11, 15}, {"SolAbility3", 11, 15},
};
__attribute__((section(".boss_rodata")))
static const NativeString binding_captions[][2] = {
    {{"Local/SbBoost", 13, 15}, {"", 0, 15}},
    {{"Local/SbFlight", 14, 15}, {"", 0, 15}},
    {{"Local/SbMissile", 15, 15}, {"", 0, 15}},
    {{"Local/SbTarget", 14, 15}, {"", 0, 15}},
    {{"Local/SbJump", 12, 15}, {"", 0, 15}},
    {{"Local/SbReload", 14, 15}, {"", 0, 15}},
    {{"Local/SbTP", 10, 15}, {"", 0, 15}},
    {{"Local/SbNext", 12, 15}, {"", 0, 15}},
    {{"Local/SbFire", 12, 15}, {"", 0, 15}},
    {{"Local/SbClear", 13, 15}, {"", 0, 15}},
    {{"Local/SbHeal", 12, 15}, {"", 0, 15}},
    {{"Local/SbGod", 11, 15}, {"", 0, 15}},
    {{"Local/SbRemove", 14, 15}, {"", 0, 15}},
    {{"Local/SbAbl2", 12, 15}, {"", 0, 15}},
    {{"Local/SbAbl3", 12, 15}, {"", 0, 15}},
};
static const uint8_t visible_bindings[] = {1, 2, 3, 6, 10, 11, 13, 14};
#define VISIBLE_SANDBOX_ACTIONS (sizeof(visible_bindings) - 2u)

typedef struct { float x, y, z; } Vector;
typedef struct { Vector origin, velocity; } AimRay;
typedef struct { float x, y; } Point;
typedef struct { float x, y, width, height; } Rect;
typedef struct { Vector position, target; } CameraPose;
typedef struct { void *control, *hidden_row; } TeamPanel;
typedef struct { uint32_t effect, entity, renderer; } ParticleIdentity;
typedef struct { void **begin, **end; } ParticleVector;
typedef struct {
    void *row, *time, *dim, *key, *icon, *assigned_icon;
    void *ready_frame, *busy_frame;
    uint32_t state, ends, shown, ident;
} AbilitySlot;
enum { PICKER_RECORDS = 1024, PICKER_ROWS = 8, PICKER_MODULES = 8192, PICKER_SLOTS = 4, MODULE_COLUMNS = 5, TANK_STAT_COUNT = 11 };
#define PICKER_MAGIC 0x34544253u  /* SBT4 */
#define PICKER_MAGIC_V3 0x33544253u
typedef struct {
    uint16_t id;
    uint8_t tier, nation, kind, reserved;
    uint16_t modules_start, modules_count;
    char key[64], search[182];
} PickerEntry;
typedef struct { uint8_t slot, turret; char key[62]; } PickerModule;
typedef struct {
    uint32_t magic, count, modules_count;
    PickerEntry entry[PICKER_RECORDS];
    PickerModule module[PICKER_MODULES];
} PickerCatalog;
_Static_assert(sizeof(PickerEntry) == 256, "picker index record size");
_Static_assert(sizeof(PickerModule) == 64, "picker module record size");
typedef struct {
    void *menu, *stock, *panel, *command, *search;
    void *row[PICKER_ROWS], *filter[3], *marker[3], *status, *previous, *next, *hint;
    PickerCatalog *catalog;
    uint16_t matches[PICKER_RECORDS];
    unsigned selected[3], last, page, count;
    char query[64];
    uint8_t open;
    void *modules_panel, *module_vehicle;
    void *hub, *ai, *stats, *target_menu, *stat_slider[TANK_STAT_COUNT], *stat_amount[TANK_STAT_COUNT];
    void *module_card[PICKER_SLOTS][MODULE_COLUMNS];
    const PickerEntry *module_entry;
    unsigned module_selected[PICKER_SLOTS];
} TargetPicker;

typedef struct {
    void *root, *dock, *panel, *command;
    void *selected, *aimed, *choose, *place, *repair, *remove, *fire, *fire_label;
    void *capture_window;
    unsigned last, serial, open, hotkey, shown, ready, dirty;
    unsigned model, target, returns_fire;
    uint32_t requested_at;
} QuickTargets;
enum { QUICK_OPEN = 6, QUICK_SPAWN, QUICK_HEAL, QUICK_REMOVE, QUICK_RETURN_FIRE };
#define LEGACY_PROFILE_BYTES 102
#define LEGACY_ROOM_BYTES 57
#define EXTRA_TEAM_SLOTS 22u
#define LINEUP_PAGE_SIZE 8u

typedef struct __attribute__((packed)) {
    uint8_t custom, active;
    uint32_t slots[13];
    uint8_t values[4][TANK_STAT_COUNT+1];
    uint32_t extra[2*EXTRA_TEAM_SLOTS];
} SetupProfile;
typedef struct __attribute__((packed)) {
    uint8_t custom;
    uint32_t slots[14];
    uint32_t extra[2*EXTRA_TEAM_SLOTS];
} RoomLineup;
_Static_assert(__builtin_offsetof(RoomLineup, extra) == LEGACY_ROOM_BYTES, "legacy room lineup envelope");

typedef struct {
    void *identity, *room_identity;
    SetupProfile profile;
    RoomLineup lineup;
    unsigned room;
    uint32_t slot, preset, tier, kind, received, team, stat_group;
    unsigned page, large, limits[2];
    TargetPicker picker;
} SetupEditor;
_Static_assert(__builtin_offsetof(SetupProfile, extra) == LEGACY_PROFILE_BYTES, "legacy prebattle setup envelope");
_Static_assert((sizeof(SetupProfile)+3)/4 == 70, "prebattle setup response range");
#define SUPPLY_PULSES 30
typedef struct {
    uint32_t entity, started;
    Vector position;
    void *control, *opacity;
} SupplyPulse;

typedef struct {
    void *control, *count, *map, *caption, *winner;
    uint32_t choice, shown, visible;
} VotePad;

typedef struct {
    void *control, *timer;
    uint32_t deadline, seconds, active, visible;
    void *equipment_root;
    uint32_t equipment_retry, hidden, selected, previous_selection;
    void *equipment_opacity[2];
    VotePad pads[3];
} LobbyVote;

typedef struct {
    void *control, *opacity, *reel, *icon, *previous, *fact;
    unsigned shown, step;
} DrawCard;

typedef struct {
    void *control, *opacity, *count, *timer, *passive_title;
    uint32_t token, generation, started, deadline, fade_started;
    unsigned seconds, visible, closing, pending;
    uint8_t ids[5];
    DrawCard cards[5];
} SenseDraw;

typedef struct {
    uint32_t thread, avatar, owner, scene, token, sequence, previous_keys;
    uint32_t toggles, last_report, missile_tick, shot, active_view, view_tick;
#ifdef SOLBREAKER_DLL
    uint32_t jet_launch_id, seeker_exit, jet_has_target, jet_pending, jet_fire_sent;
    Vector jet_target, jet_sight, jet_native;
    uint32_t jet_adjusted, jet_mouse_tick;
    uint32_t jet_sight_tick, jet_scoped, jet_maverick;
    float jet_yaw_cos, jet_yaw_sin, jet_pitch_bias;
    float jet_pitch_wanted, jet_pitch_scale, jet_drag_start;
    int32_t jet_mouse_y, jet_drag_y;
    uint32_t jet_drag_tick;
#endif
    uint32_t sent_flags, key_state, window_process;
    int32_t mouse_x, mouse_y;
    Vector position, velocity, view, heading;
    uint32_t pending_actions, allowed_keys;
    uint32_t score_active, ally_kills, enemy_kills;
    void *score_panel;
    uint32_t blur_percent, blur_tick, blur_camera, blur_scene;
    uint32_t settings_thread;
    uint8_t fov, saved_fov;
    Vector blur_direction;
    float blur_offset[4];
    void *bindings_layout;
    uint32_t aim_frame_tick;
    CameraPose marker_pose;
    uint32_t marker_pose_ready;
    void *notice_controller;
    void *role_picker, *role_value, *stock_boss_panel;
    uint32_t role_token, role_state, role_sent, respawn_sent, role_keys;
    uint32_t training_refresh_entity;
    void *respawn_menu, *respawn_value;
    void *swap_value;
    uint32_t swap_token, swap_sent;
    uint32_t temporal_enabled, temporal_key, temporal_end, temporal_energy, temporal_hud;
    uint32_t temporal_started, temporal_merge;
    uint32_t temporal_gain, temporal_release_gain;
    void *temporal_panel, *temporal_label;
    void *recovery_panel, *recovery_label, *recovery_rings[3];
    uint32_t recovery_seconds;
    uint32_t peer_started, peer_duration, peer_merge;
    Vector peer_origin;
    void *peer_root, *peer_clock, *peer_hand, *peer_hour, *peer_opacity;
    uint32_t temporal_scene_sampled;
    float temporal_scene_time;
    Vector temporal_transition_position;
    uint32_t temporal_transition_tick, temporal_returning, temporal_glitch_property;
    float temporal_glitch[4];
    void *battle_controls_root;
    uint8_t hud_cycle_mode, hud_cycle_key, hud_cycle_prev;
    uint32_t sense_objective_end, sense_objective_tick;
    uint32_t peer_hidden_entity;
    TeamPanel team_panels[4];
    ParticleIdentity *temporal_particles;
    uint32_t temporal_particle_count, temporal_particle_capacity;
    void *temporal_particle_system;
    void *marker_rotator;
    uint32_t marker_tick;
    AimRay marker_from, marker_ray;
    float marker_dispersion;
    void *aim_time_label;
    uint32_t aim_tenths;
    void *salvo_arc;
    void *salvo_steps[55];
    uint32_t salvo_start, salvo_duration, salvo_lit, salvo_playing, salvo_fx_playing, salvo_fx_fired;
    void *autocannon_hud, *autocannon_fill[2], *autocannon_bars[2][HEAT_ARC_SEGMENTS];
    uint32_t autocannon_active, autocannon_status, autocannon_held, autocannon_report;
    uint32_t autocannon_heat_started;
    float autocannon_heat_from, autocannon_heat_drawn[2];
    void *magazine_hud, *magazine_fill, *magazine_count, *magazine_stock;
    uint32_t magazine_status, magazine_applied, magazine_checked;
    void *hydro_hud, *hydro_active_layer, *hydro_idle_layer, *hydro_left_deg, *hydro_right_deg;
    uint32_t hydro_status, hydro_applied;
    uint8_t stats[TANK_STAT_COUNT];
    uint8_t replay_hud_mode, replay_hud_seen, replay_hud_last;
    TargetPicker picker;
    SetupEditor setup;
    QuickTargets quick;
    AbilitySlot abilities[7];
    uint32_t ability_token, pending_abilities;
    unsigned supply_level, supply_displayed, supply_pulse_activity;
    void *supply_badge, *supply_badge_level;
    SupplyPulse supply_pulses[SUPPLY_PULSES];
    unsigned supplier_count, supplier_drawn, supplier_time;
    uint32_t supplier_entities[SUPPLY_PULSES], battle_layer;
    void *supplier_controls[SUPPLY_PULSES];
    LobbyVote vote;
    uint32_t resume_aim_until;
    SenseDraw draw;
    void *sense_attachment;
    void *sense_vfx, *sense_audio;
    uint32_t sense_item_own, sense_item_last_trigger;
    void *ground_marker_rotator;
    uint32_t ground_marker_enabled, ground_marker_tick, ground_marker_started;
    Vector ground_marker_raw, ground_marker_drawn, ground_marker_from;
    Vector ground_marker_origin, ground_marker_direction;
    void *ground_camera;
    uint32_t ground_camera_tick, ground_camera_contact;
    float ground_camera_distance;
    Vector ground_camera_pivot;
#ifdef SOLBREAKER_DLL
    uint32_t cutscene_start, cutscene_end, cutscene_kind;
    float cutscene_launch_yaw;
    Vector cutscene_attacker, cutscene_target;
#endif
} Sandbox;

extern uint32_t sandbox_delta(void);
extern void sandbox_mouse_hook(void);

const NativeString *sandbox_binding_name(uint32_t action) {
    uint32_t index = action-FIRST_SANDBOX_ACTION;
    if (index < SANDBOX_ACTION_COUNT) return &binding_names[index];
    typedef const NativeString *(*Original)(uint32_t);
    return ((Original)(0x01c31840u + sandbox_delta()))(action);
}

#ifdef SOLBREAKER_DLL
/* Only extended actions need a caption table outside the stock map. */
SB_ASM_USED static const NativeString *sandbox_binding_caption(uint32_t action) {
    uint32_t index = action - FIRST_SANDBOX_ACTION;
    return index < SANDBOX_ACTION_COUNT ? binding_captions[index] : 0;
}

__asm__(
    ".text\n"
    ".globl _sandbox_caption_inline\n"
    "_sandbox_caption_inline:\n"
    "cmpl $0x32, %eax\n"
    "ja 1f\n"
    SB_JMP_ATT(0x1c6ccf3)
    "1: pushl %eax\n"
    "call _sandbox_binding_caption\n"
    "addl $4, %esp\n"
    "testl %eax, %eax\n"
    "jz 2f\n"
    "movl %eax, %esi\n"
    SB_JMP_ATT(0x1c6cd11)
    "2:\n"
    SB_JMP_ATT(0x1c6cd0c)
    ".globl _sandbox_name_inline\n"
    "_sandbox_name_inline:\n"
    "pushl %ebx\n"
    "call _sandbox_binding_name\n"
    "addl $4, %esp\n"
    SB_JMP_ATT(0x1c4ebd1)
);
#endif

static void *keyboard_layout(uint32_t delta) {
    typedef void *(*Options)(void);
    typedef void *(THISCALL *Layout)(void *);
    void *options = ((Options)(0x0121ee40u + delta))();
    return options ? ((Layout)(0x00a7bf10u + delta))(options) : 0;
}

static KeyBinding get_binding(uint32_t delta, void *layout, uint32_t action) {
    typedef KeyBinding *(THISCALL *Lookup)(void *, KeyBinding *, uint32_t);
    KeyBinding binding = {0, 0, 0, 0};
    ((Lookup)(0x01c320b0u + delta))(layout, &binding, action);
    return binding;
}

static void *open_binding_file(uint32_t delta, const char *path, uint32_t access, uint32_t mode) {
    typedef void *(STDCALL *Open)(const char *, uint32_t, uint32_t, void *, uint32_t, uint32_t, void *);
    return (*(Open *)(0x0376f140u + delta))(path, access, 1, 0, mode, 0x80, 0);
}

static int read_setting(uint32_t delta, const char *path, void *data, uint32_t size) {
    typedef int (STDCALL *Read)(void *, void *, uint32_t, uint32_t *, void *);
    typedef int (STDCALL *Close)(void *);
    void *file = open_binding_file(delta, path, 0x80000000u, 3);
    if (file == (void *)UINT32_MAX) return 0;
    uint32_t count = 0;
    int ok = (*(Read *)(0x0376f210u + delta))(file, data, size, &count, 0);
    (*(Close *)(0x0376f328u + delta))(file);
    return ok && count == size;
}

static int read_bindings(uint32_t delta, SavedBindings *data) {
    static const uint8_t saved_counts[] = {SANDBOX_ACTION_COUNT, 13, 12, 11, 10, 7, 6, 5};
    for (unsigned index = 5; index < SANDBOX_ACTION_COUNT; index++)
        data->keys[index] = (SavedKey){0};
    for (unsigned index = 0; index < sizeof(saved_counts); index++) {
        if (read_setting(delta, bindings_path, data,
                         sizeof(data->magic) + saved_counts[index]*sizeof(SavedKey)))
            return data->magic == BINDINGS_MAGIC;
    }
    return 0;
}

static int write_setting(uint32_t delta, const char *path, const char *temp,
                         const void *data, uint32_t size) {
    typedef int (STDCALL *Write)(void *, const void *, uint32_t, uint32_t *, void *);
    typedef int (STDCALL *Flush)(void *);
    typedef int (STDCALL *Close)(void *);
    typedef int (STDCALL *Delete)(const char *);
    typedef void *(STDCALL *Module)(const char *);
    typedef void *(STDCALL *Procedure)(void *, const char *);
    typedef int (STDCALL *Move)(const char *, const char *, uint32_t);
    void *kernel = (*(Module *)(0x0376f13cu + delta))("kernel32.dll");
    if (!kernel) return 0;
    Move move = (Move)(*(Procedure *)(0x0376f238u + delta))(kernel, "MoveFileExA");
    if (!move) return 0;
    void *file = open_binding_file(delta, temp, 0x40000000u, 2);
    if (file == (void *)UINT32_MAX) return 0;
    uint32_t count = 0;
    int ok = (*(Write *)(0x0376f0d4u + delta))(file, data, size, &count, 0)
             && count == size && (*(Flush *)(0x0376f12cu + delta))(file);
    (*(Close *)(0x0376f328u + delta))(file);
    if (ok && move(temp, path, 9)) return 1;
    (*(Delete *)(0x0376f174u + delta))(temp);
    return 0;
}

/* Storage design:
 * - save_bindings() persists Solbreaker custom actions (FIRST_SANDBOX_ACTION..+14)
 *   in a versioned SavedBindings file (BINDINGS_MAGIC).
 * - save_keyboard() persists stock game actions (0..FIRST_SANDBOX_ACTION-1) so
 *   switching accounts does not wipe the user's stock keyboard layout.
 */
static int save_bindings(uint32_t delta, void *layout) {
    SavedBindings data = {.magic = BINDINGS_MAGIC};
    for (unsigned index = 0; index < sizeof(visible_bindings); index++) {
        uint32_t binding = visible_bindings[index];
        KeyBinding key = get_binding(delta, layout, FIRST_SANDBOX_ACTION + binding);
        if (key.device == 0x400) data.keys[binding] = (SavedKey){key.key, key.modifiers};
    }
    return write_setting(delta, bindings_path, bindings_temp, &data, sizeof(data));
}

/* Keep the keyboard/mouse layout in the local profile across account sessions. */
__attribute__((section(".late_sandbox"), noinline))
static void restore_keyboard(uint32_t delta, void *layout) {
    KeyBinding saved[FIRST_SANDBOX_ACTION];
    if (!read_setting(delta, keyboard_path, saved, sizeof(saved))) return;
    typedef void (THISCALL *CopyString)(NativeString *, const NativeString *);
    CopyString copy_string = (CopyString)(SB_SYM_STRING_COPY + delta);
    NativeBind bind = (NativeBind)(SB_SYM_BIND_ACTION + delta);
    for (uint32_t action = 0; action < FIRST_SANDBOX_ACTION; action++) {
        const KeyBinding *key = &saved[action];
        if ((key->device == 0x200 && key->key < 6)
                || (key->device == 0x400 && key->key < 0x7f)
                || (!key->device && !key->key && !key->modifiers && key->phase == 1)) {
            /* NativeBind destroys its by-value string, so give it an owned copy. */
            NativeString name;
            copy_string(&name, sandbox_binding_name(action));
            bind(layout, action, name, key);
        }
    }
}

__attribute__((section(".late_sandbox"), noinline))
void **sandbox_load_keyboard(void **output, void *source, const NativeString *name) {
    typedef void **(*Create)(void **, void *, const NativeString *);
    uint32_t delta = sandbox_delta();
    void **result = ((Create)(SB_SYM_LOAD_KEYBOARD + delta))(output, source, name);
    if (*output) restore_keyboard(delta, *output);
    return result;
}

__attribute__((section(".late_sandbox"), noinline))
static void save_keyboard(uint32_t delta, void *layout) {
    if (layout != keyboard_layout(delta)) return;
    KeyBinding bindings[FIRST_SANDBOX_ACTION];
    for (uint32_t action = 0; action < FIRST_SANDBOX_ACTION; action++)
        bindings[action] = get_binding(delta, layout, action);
    write_setting(delta, keyboard_path, keyboard_temp, bindings, sizeof(bindings));
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_save_keyboard(void *layout) {
    typedef void (THISCALL *Save)(void *);
    uint32_t delta = sandbox_delta();
    ((Save)(SB_SYM_SAVE_KEYBOARD + delta))(layout);
    /* Closing or rebuilding the settings page also invokes Save. Only an
     * explicit rebind/reset should replace an existing local layout. */
    KeyBinding saved[FIRST_SANDBOX_ACTION];
    if (!read_setting(delta, keyboard_path, saved, sizeof(saved)))
        save_keyboard(delta, layout);
}

/* Default DAVA keycodes per sandbox slot (matching solbreaker/sandbox_bindings.py). */
static const uint8_t DEFAULT_KEYS_NUMPAD[SANDBOX_ACTION_COUNT] = {
    0x4Au, 0x4Bu, 0x4Cu, 0x4Du, 0x4Eu, 0x4Eu, 0x4Fu, 0x50u,
    0x51u, 0x52u, 0x49u, 0x53u, 0x54u, 34u,   35u,
};
static const uint8_t DEFAULT_KEYS_LAPTOP[SANDBOX_ACTION_COUNT] = {
    0x3Bu, 0x3Cu, 0x3Du, 0x3Eu, 0x3Fu, 0x3Fu, 0x40u, 0x41u,
    0x42u, 0x42u, 0x43u, 0x44u, 0x45u, 34u,   35u,
};

static int use_laptop_preset(uint32_t delta) {
    typedef void *(STDCALL *GetMod)(const char *);
    typedef void *(STDCALL *GetProc)(void *, const char *);
    typedef uint32_t (STDCALL *GetEnv)(const char *, char *, uint32_t);
    GetMod get_mod = *(GetMod *)(SB_SYM_IAT_GET_MODULE_HANDLE + delta);
    GetProc get_proc = *(GetProc *)(SB_SYM_IAT_GET_PROC_ADDRESS + delta);
    if (!get_mod || !get_proc) return 0;
    void *k32 = get_mod("kernel32.dll");
    if (!k32) return 0;
    GetEnv fn = (GetEnv)get_proc(k32, "GetEnvironmentVariableA");
    if (!fn) return 0;
    char buf[16];
    uint32_t n = fn("SOLBREAKER_KEY_PRESET", buf, (uint32_t)sizeof(buf));
    return n == 6 && buf[0] == 'l' && buf[1] == 'a' && buf[2] == 'p'
        && buf[3] == 't' && buf[4] == 'o' && buf[5] == 'p';
}

static void seed_bindings(uint32_t delta, void *layout, int restore) {
    NativeBind bind = (NativeBind)(SB_SYM_BIND_ACTION + delta);
    KeyBinding primary = get_binding(delta, layout, ABILITY_ONE_ACTION);
    if (!primary.device || (primary.device == 0x400 && primary.key == 41 && !primary.modifiers)) {
        KeyBinding previous[FIRST_SANDBOX_ACTION];
        if (!restore || !read_setting(delta, keyboard_path, previous, sizeof(previous))) {
            const KeyBinding seven = {0x400, 33, 0, 9};
            bind(layout, ABILITY_ONE_ACTION, *sandbox_binding_name(ABILITY_ONE_ACTION), &seven);
        }
    }
    SavedBindings saved;
    int have_saved = restore && read_bindings(delta, &saved);
    const uint8_t *defaults = use_laptop_preset(delta) ? DEFAULT_KEYS_LAPTOP : DEFAULT_KEYS_NUMPAD;

    for (uint32_t index = 0; index < sizeof(visible_bindings); index++) {
        uint32_t binding = visible_bindings[index];
        uint32_t action = FIRST_SANDBOX_ACTION + binding;
        KeyBinding current = get_binding(delta, layout, action);
        int saved_key = have_saved && saved.keys[binding].key && saved.keys[binding].key < 0x7f
            && saved.keys[binding].modifiers < 16;
        if (!saved_key && current.device) continue;
        KeyBinding key = {0x400, defaults[binding], 0, 9};
        if (saved_key) {
            key.key = saved.keys[binding].key;
            key.modifiers = saved.keys[binding].modifiers;
        }
        if (current.device != key.device || current.key != key.key
                || current.modifiers != key.modifiers || current.phase != key.phase)
            bind(layout, action, binding_names[binding], &key);
    }
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_migrate_controls(void *options) {
    typedef void (THISCALL *Reset)(void *);
    uint32_t delta = sandbox_delta();
    KeyBinding saved[FIRST_SANDBOX_ACTION];
    /* The stock post-login migration resets the local controls at version 0.
       On an existing private profile the layout already belongs to the user. */
    if (!read_setting(delta, keyboard_path, saved, sizeof(saved)))
        ((Reset)(SB_SYM_CONTROLS_MIGRATE + delta))(options);
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_controls_version(void *controls, uint32_t version) {
    typedef void (THISCALL *SetVersion)(void *, uint32_t);
    uint32_t delta = sandbox_delta();
    /* Login transitions and disconnects both supply zero. It is a session
       sentinel, never a new keyboard schema; applying it can reset the
       already restored user layout before the next account snapshot. The
       explicit Reset button has its own sandbox_reset_bindings hook. */
    if (!version) return;
    ((SetVersion)(SB_SYM_CONTROLS_SET_VERSION + delta))(controls, version);
    void *layout = version ? keyboard_layout(delta) : 0;
    if (layout) {
        restore_keyboard(delta, layout);
        seed_bindings(delta, layout, 1);
    }
}

void THISCALL sandbox_reset_bindings(void *layout) {
    typedef void (THISCALL *Reset)(void *);
    uint32_t delta = sandbox_delta();
    ((Reset)(SB_SYM_CONTROLS_RESET + delta))(layout);
    if (layout == keyboard_layout(delta)) {
        seed_bindings(delta, layout, 0);
        save_bindings(delta, layout);
        save_keyboard(delta, layout);
    }
}

int THISCALL sandbox_set_binding(void *layout, uint32_t action, NativeString name, const KeyBinding *key) {
    uint32_t delta = sandbox_delta();
    NativeBind bind = (NativeBind)(SB_SYM_BIND_ACTION + delta);
    uint32_t index = action - FIRST_SANDBOX_ACTION;
    if (index >= SANDBOX_ACTION_COUNT) {
        int result = bind(layout, action, name, key);
        if (!result && action < FIRST_SANDBOX_ACTION) save_keyboard(delta, layout);
        return result;
    }
    if (key->device != 0x400 || !key->key || key->key >= 0x7f || key->modifiers >= 16)
        return 2; /* Keep the native keyboard capture open for a key event. */
    KeyBinding previous = get_binding(delta, layout, action);
    int result = bind(layout, action, name, key);
    if (result || save_bindings(delta, layout)) return result;
    bind(layout, action, name, &previous);
    return 2;
}

__attribute__((section(".late_sandbox"), noinline))
static uint32_t binding_keys(uint32_t delta, Sandbox *s) {
    typedef void *(*Context)(void);
    typedef void *(THISCALL *GetKeyboard)(void *);
    typedef uint16_t *(THISCALL *DigitalState)(void *, uint16_t *, uint32_t);
    void *layout = keyboard_layout(delta);
    if (!layout) return 0;
    if (layout != s->bindings_layout) {
        /* The battle input layout is attached after the account options reply. */
        restore_keyboard(delta, layout);
        seed_bindings(delta, layout, 1);
        s->bindings_layout = layout;
    }
    void *context = ((Context)(0x00ab4a40u + delta))();
    if (!context) return 0;
    void *manager = (void *)FIELD(context, 0x70);
    if (!manager) return 0;
    void *keyboard = ((GetKeyboard)FIELD(FIELD(manager, 0), 0x20))(manager);
    if (!keyboard) return 0;
    DigitalState down = (DigitalState)(0x009244c0u + delta);
    static const uint8_t modifier_keys[] = {8, 7, 0x6b, 0x6a};
    uint32_t modifiers = 0, pressed = 0;
    uint16_t value = 0;
    for (unsigned index = 0; index < sizeof(modifier_keys); index++)
        if ((uint8_t)*down(keyboard, &value, modifier_keys[index])) modifiers |= 1u << index;
    for (unsigned index = 0; index <= VISIBLE_SANDBOX_ACTIONS; index++) {
        uint32_t binding = index == VISIBLE_SANDBOX_ACTIONS ? 0 : visible_bindings[index];
        uint32_t bit = index == VISIBLE_SANDBOX_ACTIONS ? JUMP_KEY : 1u << (binding-(binding>4));
        if (!(s->allowed_keys & bit)) continue;
        uint32_t action = index == VISIBLE_SANDBOX_ACTIONS ? ABILITY_ONE_ACTION
                          : FIRST_SANDBOX_ACTION + binding;
        KeyBinding key = get_binding(delta, layout, action);
        if (key.device == 0x400 && key.modifiers == modifiers && key.key
                && (uint8_t)*down(keyboard, &value, key.key)) pressed |= bit;
    }
    if (s->ability_token == s->token) {
        for (unsigned slot = 0; slot < 3; slot++) {
            if (!s->abilities[slot].state) continue;
            unsigned action = slot ? ABILITY_TWO_ACTION + slot - 1 : ABILITY_ONE_ACTION;
            KeyBinding key = get_binding(delta, layout, action);
            if (key.device == 0x400 && key.modifiers == modifiers && key.key
                    && (uint8_t)*down(keyboard, &value, key.key))
                pressed |= 1u << (ABILITY_SHIFT + slot);
        }
    }
    return pressed;
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_binding_menu(void *controller, void *page, const ActionVector *actions,
                                  uint32_t device, uint32_t columns) {
    typedef void (THISCALL *Original)(void *, void *, const ActionVector *, uint32_t, uint32_t);
    uint32_t delta = sandbox_delta();
    Original original = (Original)(0x01c3f7d0u + delta);
    uint32_t ids[64];
    unsigned count = actions->end - actions->begin;
    if (device != 0x400 || columns != 3 || count > 64 - sizeof(visible_bindings)) {
        original(controller, page, actions, device, columns);
        return;
    }
    void *layout = keyboard_layout(delta);
    if (layout) seed_bindings(delta, layout, 1);
    for (unsigned index = 0; index < VISIBLE_SANDBOX_ACTIONS; index++)
        ids[index] = FIRST_SANDBOX_ACTION + visible_bindings[index];
    unsigned length = VISIBLE_SANDBOX_ACTIONS;
    for (unsigned index = 0; index < count; index++) {
        unsigned action = actions->begin[index];
        ids[length++] = action;
        if (action == ABILITY_ONE_ACTION) {
            ids[length++] = ABILITY_TWO_ACTION;
            ids[length++] = ABILITY_TWO_ACTION + 1;
        }
    }
    ActionVector combined = {ids, ids+length, ids+64};
    original(controller, page, &combined, device, columns);
}

static uint32_t thread_id(void) {
    uint32_t thread;
    __asm__ volatile("movl %%fs:0x24, %0" : "=r"(thread));
    return thread;
}

static Sandbox *state(uint32_t delta, int allocate) {
    static Sandbox *instance;
    Sandbox *value = instance;
    if (!value && allocate) {
        typedef void *(STDCALL *Allocate)(void *, uint32_t, uint32_t, uint32_t);
        value = (*(Allocate *)(0x0376f278u + delta))(0, sizeof(*value), 0x3000, 4);
        if (value) {
            typedef void *(STDCALL *Module)(const char *);
            typedef void *(STDCALL *Procedure)(void *, const char *);
            void *user32 = (*(Module *)(0x0376f13cu + delta))("user32.dll");
            Procedure address = *(Procedure *)(0x0376f238u + delta);
            value->key_state = (uint32_t)address(user32, "GetAsyncKeyState");
            value->window_process = (uint32_t)address(user32, "GetWindowThreadProcessId");
            uint8_t percent;
            if (read_setting(delta, blur_path, &percent, sizeof(percent)) && percent <= 100)
                value->blur_percent = percent;
            value->fov = value->saved_fov =
                read_setting(delta, fov_path, &percent, sizeof(percent)) && percent >= 40 && percent <= 100
                ? percent : 54;
            instance = value;
        }
    }
    return value;
}

static uint32_t clock_ms(uint32_t delta) {
    typedef uint32_t (STDCALL *Tick)(void);
    return (*(Tick *)(0x0376f0fcu + delta))();
}

static int foreground(uint32_t delta, Sandbox *s) {
    typedef void *(STDCALL *Window)(void);
    typedef uint32_t (STDCALL *WindowProcess)(void *, uint32_t *);
    typedef uint32_t (STDCALL *Process)(void);
    void *window = (*(Window *)(0x0376f734u + delta))();
    uint32_t pid = 0;
    return window && s->window_process && ((WindowProcess)s->window_process)(window, &pid)
           && pid == (*(Process *)(0x0376f338u + delta))();
}

static void *battle_window(uint32_t delta) {
    typedef void *(*CurrentWindow)(void);
    return ((CurrentWindow)(0x00ab4db0u + delta))();
}

static int battle_input_active(uint32_t delta) {
    void *window = battle_window(delta);
    return window && FIELD(window, 0xb0) == 2 && *(uint8_t *)((uintptr_t)window + 0xa7);
}

static void quick_targets_close(uint32_t delta, Sandbox *s, int recapture);
static void quick_targets_update(uint32_t delta, Sandbox *s);
static void bind_quick_targets(uint32_t delta, Sandbox *s, void *root);

static void clear_view(Sandbox *s) {
    __atomic_store_n(&s->active_view, 0, __ATOMIC_RELAXED);
    s->view_tick = 0;
    s->marker_pose_ready = 0;
    __atomic_exchange_n(&s->mouse_x, 0, __ATOMIC_RELAXED);
    __atomic_exchange_n(&s->mouse_y, 0, __ATOMIC_RELAXED);
}

static void boss_picker_update(uint32_t delta, Sandbox *s);
static void boss_picker_message(uint32_t delta, const uint32_t *message);
static void boss_respawn_menu(void *menu, uint32_t delta);
static void range_ability_message(uint32_t delta, const uint32_t *words, uint32_t ident);
static void range_ability_hud(uint32_t delta, Sandbox *s, uint32_t now);
static void send_range_abilities(uint32_t delta, Sandbox *s, uint32_t changes, uint32_t now);
static void *find_control(void *root, const char *name, uint32_t delta);
static void bind_battle_controls(uint32_t delta, Sandbox *s, void *root);
static void sense_draw_message(uint32_t delta, const uint32_t *words,
                               const uint32_t *values, unsigned count);
static void sense_attachment_state(uint32_t delta, Sandbox *s, uint32_t entity,
                                   const uint32_t *words, unsigned count);
static void sense_attachment_draw(uint32_t delta, Sandbox *s, uint32_t now);
static void sense_attachment_clear(uint32_t delta, Sandbox *s);
static void sense_vfx_state(uint32_t delta, Sandbox *s, const uint32_t *words, unsigned count);
static void sense_vfx_frame(uint32_t delta, Sandbox *s, uint32_t now);
static void sense_vfx_clear(uint32_t delta, Sandbox *s);
static void sense_audio_state(uint32_t delta, Sandbox *s, const uint32_t *words, unsigned count);
static void sense_audio_frame(uint32_t delta, Sandbox *s, uint32_t now);
static void sense_audio_clear(uint32_t delta, Sandbox *s);
static void sense_draw_bind(uint32_t delta, SenseDraw *draw, void *root);
static void sense_draw_hud(uint32_t delta, Sandbox *s, uint32_t now);
static void sense_objective(uint32_t delta, Sandbox *s);
static void boss_visible(void *control, uint32_t visible, uint32_t delta);
static void update_blur_label(void *label, uint32_t percent, uint32_t delta);
static void bind_stats(uint32_t delta, Sandbox *s, void *menu);
static int setup_slider(uint32_t delta, void *slider, unsigned phase);
static void setup_save_description(uint32_t delta, void *view, NativeString *description);
static const char *setup_read_room_tag(const char *text, RoomLineup *lineup);
static void setup_load_room(uint32_t delta, void *view, const RoomLineup *lineup, int bots1, int bots2);
static unsigned setup_room_tag(uint32_t delta, void *view, char *output);
static void temporal_audio_gain(uint32_t delta, Sandbox *s, uint32_t percent);
static void temporal_roster(uint32_t delta, Sandbox *s, uint32_t entity);
static void practice_roster(uint32_t delta, Sandbox *s, const uint32_t *ids, const uint32_t *end);
static void refresh_training_row(uint32_t delta, Sandbox *s, uint32_t entity);

static void reset(uint32_t delta, Sandbox *s) {
    sense_audio_clear(delta, s);
    sense_vfx_clear(delta, s);
    sense_attachment_clear(delta, s);
    s->sense_item_own = s->sense_item_last_trigger = 0;
    s->autocannon_active = s->autocannon_status = s->autocannon_held = s->autocannon_report = 0;
    boss_visible(s->autocannon_hud, 0, delta);
    s->hydro_status = 0;
    s->hydro_applied = UINT32_MAX;
    boss_visible(s->hydro_hud, 0, delta);
    // The countdown snapshot can precede the first Avatar binding. Preserve
    // it on that first bind only. Teardown clears it even for aborted loads.
    if (s->avatar || s->owner) {
        s->magazine_status = s->magazine_applied = 0;
        boss_visible(s->magazine_hud, 0, delta);
    }
    quick_targets_close(delta, s, 0);
    boss_visible(s->quick.root, 0, delta);
    s->quick.shown = 0;
    temporal_audio_gain(delta, s, 100u);
    s->temporal_release_gain = 0;
    clear_view(s);
    s->owner = s->avatar = s->scene = s->token = s->sequence = 0;
#ifdef SOLBREAKER_DLL
    s->jet_launch_id = s->seeker_exit = 0;
    s->jet_has_target = s->jet_pending = s->jet_fire_sent = 0;
    s->jet_sight_tick = s->jet_scoped = s->jet_maverick = 0;
    s->jet_adjusted = s->jet_mouse_tick = 0;
    s->jet_pitch_scale = 0.f;
    s->jet_mouse_y = s->jet_drag_y = s->jet_drag_tick = 0;
#endif
    s->previous_keys = s->toggles = s->last_report = s->sent_flags = s->shot = 0;
    s->pending_actions = s->allowed_keys = 0;
    s->ability_token = s->pending_abilities = 0;
    s->vote.active = 0;
    s->vote.equipment_root = 0;
    s->draw.token = s->draw.generation = s->draw.pending = s->draw.closing = 0;
    s->supply_level = 0;
    s->supplier_count = 0;
    s->supplier_time = s->battle_layer = 0;
    for (unsigned i = 0; i < SUPPLY_PULSES; ++i) s->supply_pulses[i].started = 0;
    for (unsigned slot = 0; slot < 7; slot++) s->abilities[slot].state = 0;
    __builtin_memset(s->stats, 0, sizeof(s->stats));
    s->replay_hud_mode = s->replay_hud_seen = s->replay_hud_last = 0;
    s->picker.menu = 0;
    s->bindings_layout = 0;
    s->respawn_menu = s->respawn_value = 0;
    s->swap_value = 0;
    s->role_sent = s->respawn_sent = 0;
    s->aim_frame_tick = 0;
    s->resume_aim_until = 0;
    s->marker_rotator = s->ground_marker_rotator = 0;
    s->ground_camera = 0;
    s->ground_marker_enabled = 0;
    s->blur_tick = s->blur_camera = s->blur_scene = 0;
    s->blur_offset[0] = s->blur_offset[1] = 0;
    s->temporal_enabled = s->temporal_key = s->temporal_end = s->temporal_hud = 0;
    s->temporal_started = s->temporal_merge = 0;
    s->temporal_particle_system = 0;
    s->temporal_particle_count = 0;
    s->peer_started = s->peer_merge = 0;
    s->temporal_transition_tick = 0;
    s->temporal_glitch[2] = 0;
}

static float limit(float value, float bound) {
    if (value > bound) return bound;
    if (value < -bound) return -bound;
    return value;
}

static float root(float value) {
    __asm__("sqrtss %0, %0" : "+x"(value));
    return value;
}

static Vector normalized(Vector value) {
    float length = root(value.x*value.x + value.y*value.y + value.z*value.z);
    if (!(length > .001f)) return (Vector){0, 0, 1};
    return (Vector){value.x/length, value.y/length, value.z/length};
}

__attribute__((section(".boss_ui"), noinline))
static int send_control_op(uint32_t delta, Sandbox *s, uint8_t op, uint16_t held, Vector direction, uint32_t arg) {
    typedef uint32_t *(THISCALL *Begin)(uint32_t *, uint32_t, uint32_t, uint8_t *);
    typedef uint8_t *(THISCALL *Reserve)(uint32_t *, uint32_t);
    uint8_t status = 0xff;
    uint32_t *mailbox = (uint32_t *)(s->owner + 0x7c);
    uint32_t channel = FIELD(s->owner, 0x30);
    if (!channel || FIELD(channel, 0) != SB_SYM_CHANNEL_VTABLE + delta
            || FIELD(FIELD(channel, 0), 0x40) != SB_SYM_CHANNEL_SEND + delta)
        return 0;
    uint32_t *stream = ((Begin)(SB_SYM_MAILBOX_BEGIN + delta))(mailbox, 31, 1, &status);
    if (status || !stream || FIELD(stream, 0) != SB_SYM_STREAM_VTABLE + delta
            || FIELD(FIELD(stream, 0), 4) != SB_SYM_STREAM_RESERVE + delta)
        return 0;
    uint8_t *body = ((Reserve)(SB_SYM_STREAM_RESERVE + delta))(stream, 38);
    if (!body) return 0;
    FIELD(body, 0) = 0x2d534654u;  /* TFS- */
    FIELD(body, 4) = 0x32584253u;  /* SBX2 */
    body[8] = 0;
    FIELD(body, 9) = op == SBX2_OP_CHANGE_TANK ? s->swap_token :
        (op == SBX2_OP_BOSS_PICK_ROLE || op == SBX2_OP_BOSS_RESPAWN) ? s->role_token : s->token;
    FIELD(body, 13) = ++s->sequence;
    body[17] = op;
    body[18] = 0;
    *(uint16_t *)(body + 19) = held;
    FIELD(body, 21) = arg;
    *(Vector *)(body + 25) = direction;
    body[37] = 1;
    return 1;
}

static uint16_t pack_held_v2(uint32_t flags) {
    uint16_t held = 0;
    if (flags & BOOST)        held |= SBX2_HELD_BOOST;
    if (flags & FLIGHT)       held |= SBX2_HELD_FLIGHT;
    if (flags & ASCEND)       held |= SBX2_HELD_ASCEND;
    if (flags & DESCEND)      held |= SBX2_HELD_DESCEND;
    if (flags & MISSILE_VIEW) held |= SBX2_HELD_MISSILE_VIEW;
    if (flags & FAST_RELOAD)  held |= SBX2_HELD_FAST_RELOAD;
    if (flags & GOD_MODE)     held |= SBX2_HELD_GOD_MODE;
    return held;
}

static uint8_t flag_to_op_v2(uint32_t flags, uint32_t *consumed_bit) {
    if (consumed_bit) *consumed_bit = 0;
    if (flags == TIME_STOP)         return SBX2_OP_TIME_STOP;
    if (flags == CHANGE_TANK)       return SBX2_OP_CHANGE_TANK;
    if (flags == BOSS_PICK_ROLE)    return SBX2_OP_BOSS_PICK_ROLE;
    if (flags == BOSS_RESPAWN)      return SBX2_OP_BOSS_RESPAWN;
    if (flags == PICK_TARGET)       return SBX2_OP_PICK_TARGET;
    if (flags == USE_ABILITY)       return SBX2_OP_USE_ABILITY;
    if (flags == TARGET_AI)         return SBX2_OP_TARGET_AI;
    if (flags == TOGGLE_MAP_BORDER) return SBX2_OP_TOGGLE_MAP_BORDER;
    if (flags == TANK_STATS)        return SBX2_OP_TANK_STATS;
    if (flags == PRACTICE_MENU)     return SBX2_OP_PRACTICE_MENU;
    static const struct { uint32_t bit; uint8_t op; } oneshots[] = {
        { SPAWN_TARGET,       SBX2_OP_SPAWN_TARGET },
        { GRAVITY_JUMP,       SBX2_OP_GRAVITY_JUMP },
        { TELEPORT,           SBX2_OP_TELEPORT },
        { NEXT_TARGET,        SBX2_OP_NEXT_TARGET },
        { TOGGLE_TARGET_FIRE, SBX2_OP_TOGGLE_TARGET_FIRE },
        { CLEAR_TARGETS,      SBX2_OP_CLEAR_TARGETS },
        { RESTORE_HP,         SBX2_OP_RESTORE_HP },
        { REMOVE_TARGET,      SBX2_OP_REMOVE_TARGET },
    };
    for (unsigned i = 0; i < sizeof(oneshots) / sizeof(oneshots[0]); i++) {
        if (flags & oneshots[i].bit) {
            if (consumed_bit) *consumed_bit = oneshots[i].bit;
            return oneshots[i].op;
        }
    }
    return SBX2_OP_STATE;
}

static int send_control_value(uint32_t delta, Sandbox *s, uint32_t flags, Vector direction, uint32_t value) {
    uint8_t op = flag_to_op_v2(flags, 0);
    uint16_t held = (op == SBX2_OP_STATE || (flags & ONE_SHOT_ACTIONS)) ? pack_held_v2(flags) : 0;
    return send_control_op(delta, s, op, held, direction, value);
}

static int send_control(uint32_t delta, Sandbox *s, uint32_t flags, Vector direction) {
    return send_control_value(delta, s, flags, direction, flags & MISSILE_VIEW ? s->shot : 0);
}

/* Native battle HUD refresh, with an override scoped to the current arena. */
static void apply_kill_score(uint32_t delta, Sandbox *s) {
    typedef void (*Format)(NativeString *, uint32_t);
    typedef void (THISCALL *SetText)(void *, const NativeString *);
    typedef void (THISCALL *Destroy)(NativeString *);
    if (!s->score_active) return;
    /* Goals can arrive before the first stock kill-score callback. */
    void *panel = s->score_panel;
    if (!panel && s->battle_controls_root)
        panel = find_control(s->battle_controls_root,
            "BattleHUD/HUDLayer/PanelsContainerLayoutProtector/PanelsContainer/Top/Content/BattleStatusControl", delta);
    if (!panel || FIELD(panel, 0) != SB_SYM_BATTLE_STATUS_VTABLE + delta) return;
    const uint32_t scores[] = {s->ally_kills, s->enemy_kills};
    for (unsigned i = 0; i < 2; ++i) {
        /* 11.22 removed the cached score table. RefreshScore now uses
         * +0x150/+0x154. The next pointer (+0x158) is a ShortTeamPanel. */
        void *text = (void *)FIELD(panel, 0x150 + 4*i);
        if (!text || FIELD(text, 0) != SB_SYM_UI_TEXT_COMPONENT_VTABLE + delta) continue;
        NativeString label;
        ((Format)(0x7aab70u + delta))(&label, scores[i]);
        ((SetText)(0xd63f60u + delta))(text, &label);
        ((Destroy)(0x69cce0u + delta))(&label);
    }
}

void THISCALL sandbox_refresh_score(void *panel) {
    typedef void (THISCALL *Refresh)(void *);
    uint32_t delta = sandbox_delta();
    ((Refresh)(0x1e09d60u + delta))(panel);
    Sandbox *s = state(delta, 1);
    if (s && s->thread == thread_id()) {
        if (FIELD(panel, 0x144))
            s->score_panel = panel;
        else if (s->score_panel == panel)
            s->score_panel = 0;
        apply_kill_score(delta, s);
    }
}

/* TextNotificationController's battle attach/detach interface lives at +8. */
void THISCALL sandbox_notice_attach(void *listener) {
    typedef void (THISCALL *Attach)(void *);
    uint32_t delta = sandbox_delta();
    ((Attach)(0x164a160u + delta))(listener);
    Sandbox *s = state(delta, 1);
    if (s) s->notice_controller = (char *)listener - 8;
}

void THISCALL sandbox_notice_detach(void *listener) {
    typedef void (THISCALL *Detach)(void *);
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    if (s && s->notice_controller == (char *)listener - 8)
        s->notice_controller = 0;
    ((Detach)(0x164aa00u + delta))(listener);
}

__attribute__((section(".boss_ui"), noinline))
static void sandbox_notice(uint32_t delta, Sandbox *s, uint32_t index) {
    static const NativeString keys[] __attribute__((section(".boss_rodata"))) = {
        {"Local/SbBoost0", 14, 15}, {"Local/SbBoost1", 14, 15},
        {"Local/SbFly0", 12, 15}, {"Local/SbFly1", 12, 15},
        {"Local/SbCam0", 12, 15}, {"Local/SbCam1", 12, 15},
        {"Local/SbLoad0", 13, 15}, {"Local/SbLoad1", 13, 15},
        {"Local/SbSpawn", 13, 15},
        {"Local/SbMoved", 13, 15},
        {"Local/SbOwn", 11, 15}, {"Local/SbT59", 11, 15},
        {"Local/SbKV1", 11, 15}, {"Local/SbPzIV", 12, 15},
        {"Local/SbFire0", 13, 15}, {"Local/SbFire1", 13, 15},
        {"Local/SbClean", 13, 15}, {"Local/SbFull", 12, 15},
        {"Local/SbHealed", 14, 15}, {"Local/SbGod0", 12, 15}, {"Local/SbGod1", 12, 15},
        {"Local/SbTsGear", 14, 15},
        {"Local/SbPicked", 14, 15}, {"Local/SbNoTank", 14, 15},
        {"Local/SbAiSet", 13, 15}, {"Local/SbAiMiss", 14, 15},
        {"Local/SbBorder0", 15, 15}, {"Local/SbBorder1", 15, 15}, {"Local/SbBorder2", 15, 15},
        {"Local/SbTmMiss", 14, 15}, {"Local/SbTmHeal", 14, 15}, {"Local/SbTmKill", 14, 15},
        {"Local/SbTmGone", 14, 15}, {"Local/SbTmFull", 14, 15},
        {"Local/SiWait", 12, 15}, {"Local/SiBusy", 12, 15},
        {"Local/SiLoad", 12, 15}, {"Local/SiMiss", 12, 15},
        {"Local/SbQBlock", 14, 15}, {"Local/SbQFixed", 14, 15},
    };
    void *controller = s->notice_controller;
    void *localization = (void *)FIELD(0x47d4138u + delta, 0);
    if (!controller || !localization || FIELD(controller, 0) != 0x3865b58u + delta ||
            !FIELD(controller, 0x24)) return;
    typedef void (THISCALL *Localize)(void *, NativeString *, const NativeString *);
    typedef void (THISCALL *Show)(void *, const NativeString *, uint32_t);
    typedef void (THISCALL *Destroy)(NativeString *);
    NativeString text;
    ((Localize)(0x9c5620u + delta))(localization, &text, &keys[index]);
    if (text.size) {
        /* The adjacent 0x115 is the live +HP notice. */
        uint32_t notice = 0x100 + index + (index >= 21);
        ((Show)(0x163e320u + delta))(controller, &text, notice);
    }
    ((Destroy)(0x69cce0u + delta))(&text);
}

__attribute__((section(".late_sandbox"), noinline))
static void healed_amount(uint32_t delta, Sandbox *s, uint32_t amount) {
    if (!s || s->thread != thread_id() || !amount || amount > 32767) return;
    void *controller = s->notice_controller;
    if (!controller || FIELD(controller, 0) != 0x3865b58u + delta || !FIELD(controller, 0x24)) return;
    NativeString text = {{'+'}, 1, 15};
    char reversed[5];
    unsigned digits = 0;
    while (amount) {
        reversed[digits++] = '0' + amount % 10;
        amount /= 10;
    }
    while (digits) text.text[text.size++] = reversed[--digits];
    text.text[text.size++] = ' ';
    text.text[text.size++] = 'H';
    text.text[text.size++] = 'P';
    typedef void (THISCALL *Show)(void *, const NativeString *, uint32_t);
    ((Show)(0x163e320u + delta))(controller, &text, 0x115);
}

static void crew_voice(uint32_t delta, Sandbox *s, uint32_t cue) {
    if (!s || s->thread != thread_id() || !s->avatar) return;
    void *context = (void *)FIELD(s->avatar, 0x1f8);
    if (!context) return;
    typedef void *(THISCALL *SoundController)(void *);
    typedef void (THISCALL *Play)(void *, uint32_t, uint32_t);
    void *sound = ((SoundController)FIELD(FIELD(context, 0), 0x54))(context);
    if (sound) ((Play)(0x1cadd90u + delta))(sound, cue, 0);
}

__attribute__((section(".late_sandbox"), noinline))
static void temporal_sound(uint32_t delta, uint32_t status) {
    typedef void *(STDCALL *Module)(const char *);
    typedef void *(STDCALL *Procedure)(void *, const char *);
    typedef int (STDCALL *Play)(const char *, void *, uint32_t);
    Procedure resolve = *(Procedure *)(0x0376f238u + delta);
    Module module = *(Module *)(0x0376f13cu + delta);
    void *audio = module("winmm.dll");
    if (!audio) {
        void *kernel = module("kernel32.dll");
        Module load = kernel ? (Module)resolve(kernel, "LoadLibraryA") : 0;
        audio = load ? load("winmm.dll") : 0;
    }
    Play play = audio ? (Play)resolve(audio, "PlaySoundA") : 0;
#ifdef SOLBREAKER_DLL
    if (play) {
        if (status == 0)
            play(0, 0, 0);
        else
            play(status < 3 ? "Data\\SolbreakerTimeStop\\enter.wav"
                            : "Data\\SolbreakerTimeStop\\merge.wav", 0, 0x20003u);
    }
#else
    if (play) play(status < 3 ? "Data\\SolbreakerTimeStop\\enter.wav"
                              : "Data\\SolbreakerTimeStop\\merge.wav", 0, 0x20003u);
#endif
}

__attribute__((section(".late_sandbox"), noinline))
static void salvo_sound(uint32_t delta, Sandbox *s, uint32_t active) {
    typedef uint8_t (*IsInit)(void);
    typedef uint32_t (*Register)(uint64_t);
    typedef uint32_t (*Post)(uint32_t, uint64_t, uint32_t, void *, void *, uint32_t, void *, uint32_t);
    typedef uint32_t (*SetRtpc)(uint32_t, float, uint64_t, int32_t, uint32_t, uint8_t);
    typedef void (*StopPlaying)(uint32_t, int32_t, uint32_t);
    typedef uint32_t (*Unregister)(uint64_t);
    const uint64_t obj = UINT64_C(0x53424f4c00007777);
    const uint32_t ev_salvo_charge = 0x2b189320u; /* FNV1-32("salvo_charge_start") in reload.bnk */
    const uint32_t ev_salvo_click  = 0xd5e3ff8cu; /* FNV1-32("salvo_charge_click") in reload.bnk */
    const uint32_t rtpc_progress   = 0xde884346u; /* WoT PC ext_gun_rld_dual_charge_progress */
    if (!s || !((IsInit)(0x265e5a0u + delta))()) return;
    if (s->salvo_playing) {
        ((StopPlaying)(0x26641e0u + delta))(s->salvo_playing, 0, 4);
        ((Unregister)(0x2664b70u + delta))(obj);
        s->salvo_playing = 0;
    }
    if (active == 2u) {
        /* Early cancel / teardown: hard-stop 05 (salvo_charge_fx) too.
         * Normal shot completion (active == 0) lets 05 finish its 0.8-1.0s climax naturally,
         * matching WoT PC dualgun_sounds.pyc. */
        if (s->salvo_fx_playing) {
            ((StopPlaying)(0x26641e0u + delta))(s->salvo_fx_playing, 0, 4);
            s->salvo_fx_playing = 0;
        }
        return;
    }
    if (active == 1u) {
        if (s->salvo_fx_playing) {
            ((StopPlaying)(0x26641e0u + delta))(s->salvo_fx_playing, 0, 4);
            s->salvo_fx_playing = 0;
        }
        if (((Register)(0x2661190u + delta))(obj) == 1u) {
            ((SetRtpc)(0x26634e0u + delta))(rtpc_progress, 0.0f, obj, 0, 0, 0);
            ((Post)(0x265f1b0u + delta))(ev_salvo_click, obj, 0, 0, 0, 0, 0, 0);
            s->salvo_playing = ((Post)(0x265f1b0u + delta))(ev_salvo_charge, obj, 0, 0, 0, 0, 0, 0);
            if (!s->salvo_playing)
                ((Unregister)(0x2664b70u + delta))(obj);
        }
    }
}

__attribute__((section(".late_sandbox"), noinline))
static uint32_t salvo_sound_cue(uint32_t delta, uint32_t event_id) {
    typedef uint8_t (*IsInit)(void);
    typedef uint32_t (*Register)(uint64_t);
    typedef uint32_t (*Post)(uint32_t, uint64_t, uint32_t, void *, void *, uint32_t, void *, uint32_t);
    const uint64_t obj = UINT64_C(0x53424f4c00007778);
    if (!((IsInit)(0x265e5a0u + delta))()) return 0;
    ((Register)(0x2661190u + delta))(obj);
    return ((Post)(0x265f1b0u + delta))(event_id, obj, 0, 0, 0, 0, 0, 0);
}

__attribute__((section(".late_sandbox"), noinline))
static void salvo_sound_progress(uint32_t delta, Sandbox *s, float pct) {
    typedef uint8_t (*IsInit)(void);
    typedef uint32_t (*SetRtpc)(uint32_t, float, uint64_t, int32_t, uint32_t, uint8_t);
    const uint64_t obj = UINT64_C(0x53424f4c00007777);
    const uint32_t rtpc_progress = 0xde884346u;
    if (!s || !s->salvo_playing || !((IsInit)(0x265e5a0u + delta))()) return;
    ((SetRtpc)(0x26634e0u + delta))(rtpc_progress, pct, obj, 0, 0, 0);
}

/* The primary Wwise output gain multiplies the in-game volume settings. */
__attribute__((section(".late_sandbox"), noinline))
static void temporal_audio_gain(uint32_t delta, Sandbox *s, uint32_t percent) {
    uint32_t stored = percent == 100u ? 0 : percent;
    if (s->temporal_gain == stored) return;
    typedef uint8_t (*Initialized)(void);
    typedef uint32_t (*SetOutputVolume)(uint64_t, float);
    if (!((Initialized)(0x265e5a0u + delta))()) {
        s->temporal_gain = 0;
        return;
    }
    if (((SetOutputVolume)(0x2663230u + delta))(0, (float)percent * .01f) == 1u)
        s->temporal_gain = stored;
}

__attribute__((section(".late_sandbox"), noinline))
static void temporal_audio_update(uint32_t delta, Sandbox *s, uint32_t now) {
    if (s->temporal_end) {
        uint32_t elapsed = now - s->temporal_started;
        temporal_audio_gain(delta, s, elapsed < 260u ? 100u - 88u * elapsed / 260u : 12u);
    } else {
        uint32_t elapsed = now - s->temporal_merge;
        uint32_t start = s->temporal_release_gain;
        temporal_audio_gain(delta, s, start && elapsed < 420u
            ? start + (100u - start) * elapsed / 420u : 100u);
    }
}

/* Wine's Explorer can fail to show the selected replay. Send a request only
 * for the prepared client's replay directory, using paths set by the launcher. */
__attribute__((section(".late_sandbox")))
void THISCALL sandbox_open_replay_folder(void *platform, const void *folder, const void *items) {
    typedef void (THISCALL *Open)(void *, const void *, const void *);
    typedef uint32_t (STDCALL *Environment)(const uint16_t *, uint16_t *, uint32_t);
    typedef void *(STDCALL *Module)(const char *);
    typedef void *(STDCALL *Procedure)(void *, const char *);
    typedef int (STDCALL *PidPath)(const void *, uint16_t *);
    typedef void (STDCALL *Free)(void *);
    typedef void *(STDCALL *Create)(const uint16_t *, uint32_t, uint32_t, void *,
                                    uint32_t, uint32_t, void *);
    typedef int (STDCALL *Close)(void *);
    static const uint16_t request_key[] = {
        'S','O','L','B','R','E','A','K','E','R','_','R','E','P','L','A','Y','_','R','E','Q','U','E','S','T',0
    };
    static const uint16_t folder_key[] = {
        'S','O','L','B','R','E','A','K','E','R','_','R','E','P','L','A','Y','_','F','O','L','D','E','R',0
    };
    uint32_t delta = sandbox_delta();
    Environment environment = *(Environment *)(0x0376f0f0u + delta);
    uint16_t request[260], expected[260], path[260];
    uint32_t size = environment(request_key, request, 260);
    if (size && size < 260) {
        size = environment(folder_key, expected, 260);
        Module module = *(Module *)(0x0376f13cu + delta);
        Procedure resolve = *(Procedure *)(0x0376f238u + delta);
        void *shell = module("shell32.dll");
        PidPath get_path = shell ? (PidPath)resolve(shell, "SHGetPathFromIDListW") : 0;
        if (size && size < 260 && get_path) {
            void *pid = ((void *(*)(const void *))(0x2001fc0u + delta))(folder);
            int valid = pid && get_path(pid, path);
            if (pid) (*(Free *)(0x0376ffbcu + delta))(pid);
            uint32_t index = 0;
            if (valid) {
                while (index < size && path[index] == expected[index]) ++index;
            }
            if (valid && index == size && (!path[index] ||
                    (index+1 < 260 && path[index] == '\\' && !path[index+1]))) {
                Create create = *(Create *)(0x0376f2b8u + delta);
                void *file = create(request, 0x40000000u, 7, 0, 2, 0x80u, 0);
                if (file != (void *)-1) {
                    (*(Close *)(0x0376f328u + delta))(file);
                    return;
                }
            }
        }
    }
    ((Open)(0x20023a0u + delta))(platform, folder, items);
}

/* TracerComponent +0x20 stores the server shot ID. Keep the retained
 * trajectory for world shots and advance newly fired private shots. */
__attribute__((section(".late_sandbox")))
void THISCALL sandbox_tracer_update(void *system, void *tracer, void *node, float dt) {
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    if (s && s->temporal_end && FIELD(tracer, 0x20) < BRANCH_SHOT_BASE)
        return;
    typedef void (THISCALL *Update)(void *, void *, void *, float);
    ((Update)(0x132bb40u + delta))(system, tracer, node, dt);
}

__attribute__((section(".late_sandbox")))
void THISCALL sandbox_tracer_position(void *tracer, const Vector *position, const Vector *velocity) {
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    if (s && FIELD(tracer, 0x20) < BRANCH_SHOT_BASE) {
        if (s->temporal_end) return;
        void *path = (void *)FIELD(tracer, 0x84);
        if (s->temporal_merge && clock_ms(delta)-s->temporal_merge < 420u &&
                path && FIELD(path, 0) == 0x3836d1cu + delta) {
            /* Rebase the ballistic path and discard queued interpolation
             * targets from before the fork. Retain its storage and lifetime. */
            FIELD(path, 0x14) = 0;
            *(Vector *)((uintptr_t)path + 0x18) = *position;
            *(Vector *)((uintptr_t)path + 0x28) = *velocity;
            *(Vector *)((uintptr_t)path + 0x4c) = *position;
            return;
        }
    }
    typedef void (THISCALL *Update)(void *, const Vector *, const Vector *);
    ((Update)(0x13139a0u + delta))(tracer, position, velocity);
}

__attribute__((section(".late_sandbox"), noinline))
static void temporal_scene_process(void *system, float dt, uint32_t address) {
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    /* SceneSystem's scene pointer is at +0x28. Leave other scenes running. */
    if (s && s->temporal_end && s->scene == FIELD(system, 0x28)) return;
    typedef void (THISCALL *Process)(void *, float);
    ((Process)(address + delta))(system, dt);
}

#define SCENE_PROCESS(name, address) \
    __attribute__((section(".late_sandbox"))) \
    void THISCALL name(void *system, float dt) { temporal_scene_process(system, dt, address); }
SCENE_PROCESS(sandbox_scene_animation, 0xc8ade0u)
SCENE_PROCESS(sandbox_scene_wind, 0xb01c60u)
SCENE_PROCESS(sandbox_scene_wave, 0xb01ab0u)
SCENE_PROCESS(sandbox_scene_trees, 0xaffe60u)
#undef SCENE_PROCESS

/* Rendering keeps its registered objects. The expiry loop and both job
 * queues skip only emitters that were active at the owner scene's fork. */
__attribute__((section(".late_sandbox")))
void THISCALL sandbox_scene_particles(void *system, float dt) {
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    if (s && s->temporal_end && s->scene == FIELD(system, 0x28) &&
            s->temporal_particle_system != system) {
        const ParticleVector *active = (const ParticleVector *)((uintptr_t)system + 0x50);
        uint32_t count = ((uintptr_t)active->end - (uintptr_t)active->begin) / sizeof(void *);
        if (count > s->temporal_particle_capacity && count <= UINT32_MAX / sizeof(ParticleIdentity)) {
            typedef void *(STDCALL *Allocate)(void *, uint32_t, uint32_t, uint32_t);
            typedef int (STDCALL *Free)(void *, uint32_t, uint32_t);
            ParticleIdentity *storage = (*(Allocate *)(0x0376f278u + delta))(
                0, count * sizeof(*storage), 0x3000, 4);
            if (storage) {
                if (s->temporal_particles)
                    (*(Free *)(0x0376f274u + delta))(s->temporal_particles, 0, 0x8000);
                s->temporal_particles = storage;
                s->temporal_particle_capacity = count;
            }
        }
        s->temporal_particle_system = system;
        s->temporal_particle_count = 0;
        if (count <= s->temporal_particle_capacity) {
            for (uint32_t i = 0; i < count; ++i) {
                void *effect = active->begin[i];
                ParticleIdentity entry = {(uintptr_t)effect, FIELD(effect, 8), FIELD(effect, 0x90)};
                uint32_t j = i;
                while (j && s->temporal_particles[j-1].effect > entry.effect) {
                    s->temporal_particles[j] = s->temporal_particles[j-1];
                    --j;
                }
                s->temporal_particles[j] = entry;
            }
            s->temporal_particle_count = count;
        }
    }
    typedef void (THISCALL *Process)(void *, float);
    ((Process)(0xafeee0u + delta))(system, dt);
}

__attribute__((section(".late_sandbox"), noinline))
static int temporal_particle_in_snapshot(const Sandbox *s, const void *effect) {
    uint32_t first = 0, end = s->temporal_particle_count;
    while (first < end) {
        uint32_t middle = first + (end-first)/2;
        const ParticleIdentity *entry = &s->temporal_particles[middle];
        if (entry->effect == (uintptr_t)effect)
            return entry->entity == FIELD(effect, 8) && entry->renderer == FIELD(effect, 0x90);
        if (entry->effect < (uintptr_t)effect) first = middle+1;
        else end = middle;
    }
    return 0;
}

__attribute__((section(".late_sandbox"), used, noinline))
SB_ASM_USED static int temporal_particle_frozen(void *system, const void *effect) {
    const Sandbox *s = state(sandbox_delta(), 0);
    return s && s->temporal_end && s->temporal_particle_system == system &&
           temporal_particle_in_snapshot(s, effect);
}

__attribute__((section(".late_sandbox")))
void THISCALL sandbox_particle_update_queue(ParticleVector *queue, const ParticleVector *active) {
    uint32_t delta = sandbox_delta();
    typedef void (THISCALL *Assign)(ParticleVector *, const ParticleVector *);
    ((Assign)(0x7be200u + delta))(queue, active);
    const Sandbox *s = state(delta, 0);
    /* Filter the copy before the engine dispatches its worker. */
    if (s && s->temporal_end && s->temporal_particle_system == (const char *)active - 0x50) {
        void **write = queue->begin;
        for (void **read = queue->begin; read != queue->end; ++read)
            if (!temporal_particle_in_snapshot(s, *read)) *write++ = *read;
        queue->end = write;
    }
}

#ifdef SOLBREAKER_DLL
__asm__(
    ".text\n"
    ".intel_syntax noprefix\n"
    ".globl _sandbox_particle_lifetime\n"
    "_sandbox_particle_lifetime:\n"
    "mov esi, [ecx]\n"
    "push eax\n"
    "push ecx\n"
    "push edx\n"
    "sub esp, 4\n"
    "movss [esp], xmm0\n"
    "push esi\n"
    "push edi\n"
    "call _temporal_particle_frozen\n"
    "add esp, 8\n"
    "test eax, eax\n"
    "movss xmm0, [esp]\n"
    "lea esp, [esp+4]\n"
    "pop edx\n"
    "pop ecx\n"
    "pop eax\n"
    "jz 1f\n"
    SB_JMP_INTEL(0xaff120)
    "1: mov edx, [esi+0x94]\n"
    SB_JMP_INTEL(0xaff089)
    ".att_syntax prefix\n"
);
#else
__asm__(
    ".pushsection .late_sandbox,\"ax\"\n"
    ".intel_syntax noprefix\n"
    ".globl sandbox_particle_lifetime\n"
    "sandbox_particle_lifetime:\n"
    /* The stock expiry loop keeps its system in EDI, its iterator in
     * EBX, its end in EAX, and its timestep in XMM0. */
    "mov esi, [ecx]\n"
    "push eax\n"
    "push ecx\n"
    "push edx\n"
    "sub esp, 4\n"
    "movss [esp], xmm0\n"
    "push esi\n"
    "push edi\n"
    "call temporal_particle_frozen\n"
    "add esp, 8\n"
    "test eax, eax\n"
    "movss xmm0, [esp]\n"
    "lea esp, [esp+4]\n"
    "pop edx\n"
    "pop ecx\n"
    "pop eax\n"
    "jnz 0xaff120\n"
    "mov edx, [esi+0x94]\n"
    "jmp 0xaff089\n"
    ".att_syntax prefix\n"
    ".popsection\n"
);
#endif

__attribute__((section(".late_sandbox")))
void THISCALL sandbox_scene_shader_clock(void *bindings, void *material, float time) {
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    /* Scene::Draw passes the address of its material field and copies time
     * into the shader bindings. The simulation clock can continue advancing. */
    if (s && s->temporal_end && s->scene && (uint32_t)material == s->scene + 0x11cu) {
        if (!s->temporal_scene_sampled) {
            s->temporal_scene_time = time;
            s->temporal_scene_sampled = 1;
        }
        time = s->temporal_scene_time;
    }
    typedef void (THISCALL *Apply)(void *, void *, float);
    ((Apply)(0xa9ae20u + delta))(bindings, material, time);
}

__attribute__((section(".late_sandbox"), noinline))
static void temporal_notice(uint32_t delta, Sandbox *s, uint32_t seconds, uint32_t energy) {
    if (!s->temporal_panel || !s->temporal_label) return;
    if (seconds > 99) seconds = 99;
    if (energy > 999) energy = 999;
    NativeString text = {{"00s | 000 E"}, 11, 15};
    text.text[0] += seconds / 10;
    text.text[1] += seconds % 10;
    text.text[6] += energy / 100;
    text.text[7] += energy / 10 % 10;
    text.text[8] += energy % 10;
    typedef void (THISCALL *SetText)(void *, const NativeString *);
    typedef void (THISCALL *SetVisible)(void *, uint32_t);
    ((SetText)(SB_SYM_UI_SET_TEXT + delta))(s->temporal_label, &text);
    ((SetVisible)(0xd66ee0u + delta))(s->temporal_panel, 1);
}

__attribute__((section(".late_sandbox"), noinline))
static void temporal_update_hud(uint32_t delta, Sandbox *s, uint32_t now) {
    if (!s->temporal_end || (s->temporal_hud && now-s->temporal_hud < 200u)) return;
    s->temporal_hud = now;
    int32_t remaining = (int32_t)(s->temporal_end-now);
    temporal_notice(delta, s, remaining > 0 ? ((uint32_t)remaining+999u)/1000u : 0u,
                    s->temporal_energy);
}

__attribute__((section(".late_sandbox"), noinline))
static void update_recovery_warning(uint32_t delta, Sandbox *s) {
    if (!s->recovery_panel || !s->recovery_label) return;
    if (s->recovery_seconds) {
        NativeString text = {{'0' + s->recovery_seconds}, 1, 15};
        typedef void (THISCALL *SetText)(void *, const NativeString *);
        ((SetText)(SB_SYM_UI_SET_TEXT + delta))(s->recovery_label, &text);
    }
    for (unsigned i = 0; i < 3; ++i)
        boss_visible(s->recovery_rings[i], s->recovery_seconds == i + 1, delta);
    boss_visible(s->recovery_panel, !!s->recovery_seconds, delta);
}

__attribute__((section(".late_sandbox"), noinline))
static void supplier_pulse_message(uint32_t delta, const uint32_t *first, const uint32_t *position) {
    Sandbox *s = state(delta, 0);
    if (!s || !s->token || s->token != first[2] || s->thread != thread_id() || !first[3]) return;
    Vector point;
    __builtin_memcpy(&point, position, sizeof(point));
    SupplyPulse *available = 0;
    for (unsigned i = 0; i < SUPPLY_PULSES; ++i) {
        SupplyPulse *pulse = &s->supply_pulses[i];
        if (pulse->entity == first[3]) {
            available = pulse;
            break;
        }
        if (!available && !pulse->started) available = pulse;
    }
    if (available) {
        s->supply_pulse_activity = 1;
        available->entity = first[3];
        available->started = clock_ms(delta);
        available->position = (Vector){point.x, point.z, point.y + 4.f};
    }
}

static float autocannon_segment_fill(float level, unsigned index) {
    float fill = level - (float)index;
    return fill < 0.f ? 0.f : fill > 1.f ? 1.f : fill;
}

static void autocannon_hud_frame(uint32_t delta, Sandbox *s, uint32_t now) {
    if (!s->autocannon_hud || !s->autocannon_active) return;
    unsigned locked = (s->autocannon_status & 0x100u) != 0;
    float target = (s->autocannon_status & 0x0fu) * (HEAT_ARC_SEGMENTS / 10u);
    uint32_t elapsed = now - s->autocannon_heat_started;
    float level = target;
    if (elapsed < 150u) {
        float remaining = 1.f - elapsed / 150.f;
        level += (s->autocannon_heat_from - target) * remaining * remaining;
    }
    float previous = s->autocannon_heat_drawn[locked];
    if (level == previous) return;

    typedef void (THISCALL *SetPoint)(void *, const Point *);
    SetPoint set_scale = (SetPoint)(0xd616f0u + delta);
    for (unsigned i = 0; i < HEAT_ARC_SEGMENTS; ++i) {
        void *segment = s->autocannon_bars[locked][i];
        float before = autocannon_segment_fill(previous, i);
        float after = autocannon_segment_fill(level, i);
        if (!segment || before == after) continue;
        if (after > 0.f) set_scale(segment, &(Point){after, 1.f});
        if ((before > 0.f) != (after > 0.f)) boss_visible(segment, after > 0.f, delta);
    }
    s->autocannon_heat_drawn[locked] = level;
}

static void autocannon_hud(uint32_t delta, Sandbox *s) {
    if (!s->autocannon_hud) return;
    unsigned locked = (s->autocannon_status & 0x100u) != 0;
    autocannon_hud_frame(delta, s, clock_ms(delta));
    boss_visible(s->autocannon_fill[0], !locked, delta);
    boss_visible(s->autocannon_fill[1], locked, delta);
    boss_visible(s->autocannon_hud, s->autocannon_active, delta);
}

static void magazine_hud(uint32_t delta, Sandbox *s, uint32_t now) {
    if (!s->magazine_hud || !s->magazine_fill || !s->magazine_count) return;
    unsigned capacity = s->magazine_status >> 8;
    unsigned count = s->magazine_status & 0xffu;
    if (capacity <= 1u && !s->magazine_stock) return;

    // The reticle can rebuild Shells after a settings change. Reacquire the live
    // control before touching it and keep its stock layout and reload handlers.
    void *stock = find_control(s->battle_controls_root, "**/Shells", delta);
    typedef void (THISCALL *SetPoint)(void *, const Point *);
    SetPoint set_scale = (SetPoint)(0xd616f0u + delta);
    s->magazine_checked = now;
    if (capacity <= 1u) {
        if (stock && stock == s->magazine_stock) set_scale(stock, &(Point){1.f, 1.f});
        boss_visible(s->magazine_hud, 0, delta);
        s->magazine_stock = 0;
        s->magazine_applied = 0;
        return;
    }
    // The reticle can attach a frame after the overlay. The count is
    // authoritative even while the stock control is still being built.
    if (!stock) s->magazine_stock = 0;
    else if (stock != s->magazine_stock) {
        set_scale(stock, &(Point){.001f, .001f});
        s->magazine_stock = stock;
        s->magazine_applied = 0;
    }
    if (s->magazine_applied != s->magazine_status) {
        boss_visible(s->magazine_hud, 1, delta);
        boss_visible(s->magazine_fill, count != 0, delta);
        if (count) set_scale(s->magazine_fill, &(Point){(float)count / capacity, 1.f});
        NativeString text = {{0}, 0, 15};
        if (count >= 100u) text.text[text.size++] = '0' + count / 100u;
        if (count >= 10u) text.text[text.size++] = '0' + count / 10u % 10u;
        text.text[text.size++] = '0' + count % 10u;
        ((void (THISCALL *)(void *, const NativeString *))(SB_SYM_UI_SET_TEXT + delta))(s->magazine_count, &text);
        s->magazine_applied = s->magazine_status;
    }
}

static void hydro_hud(uint32_t delta, Sandbox *s) {
    if (!s->hydro_hud) return;
    if (s->hydro_applied == s->hydro_status) return;
    s->hydro_applied = s->hydro_status;
    unsigned present = s->hydro_status & 1u;
    boss_visible(s->hydro_hud, present, delta);
    if (!present) return;
    unsigned active = (s->hydro_status & 2u) != 0u;
    if (s->hydro_active_layer) boss_visible(s->hydro_active_layer, active, delta);
    if (s->hydro_idle_layer) boss_visible(s->hydro_idle_layer, !active, delta);
    int deg = (int)(int8_t)((s->hydro_status >> 8) & 0xffu);
    NativeString text = {{0}, 0, 15};
    if (deg > 0) text.text[text.size++] = '+';
    else if (deg < 0) {
        text.text[text.size++] = '-';
        deg = -deg;
    }
    if (deg >= 10) text.text[text.size++] = (char)('0' + (deg / 10) % 10);
    text.text[text.size++] = (char)('0' + deg % 10);
    text.text[text.size++] = (char)0xc2;
    text.text[text.size++] = (char)0xb0;
    typedef void (THISCALL *SetText)(void *, const NativeString *);
    if (s->hydro_left_deg) ((SetText)(SB_SYM_UI_SET_TEXT + delta))(s->hydro_left_deg, &text);
    if (s->hydro_right_deg) ((SetText)(SB_SYM_UI_SET_TEXT + delta))(s->hydro_right_deg, &text);
}

#ifdef SOLBREAKER_DLL
static void jet_weapon_sound(uint32_t delta, uint32_t shot, uint32_t flags, Vector origin);
extern void sb_a10_weapon_mix(int launch);
extern int sb_flight_hud_in_seeker(void);
extern void sb_flight_hud_leave_seeker(void);
#endif

__attribute__((section(".late_sandbox"), noinline))
int sandbox_message(uint32_t delta, const uint32_t *first, const uint32_t *end,
                    const uint32_t *second, const uint32_t *second_end) {
#ifdef SOLBREAKER_DLL
extern void sb_flight_hud_update(const uint32_t *words);
extern void sb_rotor_state(uint32_t entity, uint32_t flags);
extern void sb_jet_state(uint32_t entity, uint32_t axes, uint32_t devices);
extern void sb_radar_hud_update(const uint32_t *words, uint32_t nwords);
extern void sb_aps_hud_update(const uint32_t *words);
#endif
    if (first && end == first+4 && first[0] == 0x31534654u && first[1] == 0x52544f52u
            && second == second_end) {
#ifdef SOLBREAKER_DLL
        sb_rotor_state(first[2], first[3]);
#endif
        return 1;
    }
    if (first && end == first+5 && first[0] == 0x31534654u && first[1] == 0x3154454au
            && second == second_end) {
#ifdef SOLBREAKER_DLL
        sb_jet_state(first[2], first[3], first[4]);
#endif
        return 1;
    }
    if (first && end == first+7 && first[0] == 0x31534654u && first[1] == 0x53303141u
            && second == second_end) {
#ifdef SOLBREAKER_DLL
        Sandbox *s = state(delta, 0);
        uint32_t shot = first[2], flags = first[3];
        if (s && s->avatar && s->thread == thread_id() && shot && shot != s->jet_launch_id
                && (flags <= 3u || flags == 5u)) {
            s->jet_launch_id = shot;
            Vector origin;
            __builtin_memcpy(&origin, first + 4, sizeof(origin));
            if (__builtin_isfinite(origin.x + origin.y + origin.z))
                jet_weapon_sound(delta, shot, flags, origin);
            if (flags == 1u && sb_flight_hud_in_seeker())
                s->seeker_exit = clock_ms(delta);
        }
#endif
        return 1;
    }
    if (first && end == first+11 && first[0] == 0x31534654u && first[1] == 0x54484c46u) {
#ifdef SOLBREAKER_DLL
        sb_flight_hud_update(first + 2);
        Sandbox *s = state(delta, 0);
        if (s && s->thread == thread_id()) {
            s->jet_maverick = !!(first[9] & 0x04000000u);
            s->jet_has_target = second && second_end == second+3 && (first[9] & 0x08000000u);
            if (s->jet_has_target) {
                Vector p;
                __builtin_memcpy(&p, second, sizeof(p));
                s->jet_target = (Vector){p.x, p.z, p.y}; /* BigWorld -> DAVA */
            }
        }
#endif
        return 1;
    }
    if (first && end >= first+8 && end <= first+20 && first[0] == 0x31534654u && first[1] == 0x52444152u) {
#ifdef SOLBREAKER_DLL
        sb_radar_hud_update(first + 2, (uint32_t)(end - (first + 2)));
#endif
        return 1;
    }
    if (first && end == first+6 && first[0] == 0x31534654u && first[1] == 0x48535041u) {
#ifdef SOLBREAKER_DLL
        sb_aps_hud_update(first + 2);
#endif
        return 1;
    }
    if (first && end == first+6 && first[0] == 0x31534654u && first[1] == 0x47525451u) {
        Sandbox *s = state(delta, 0);
        if (s && s->thread == thread_id() && s->token && first[2] == s->token
                && s->quick.open && first[3] == s->quick.serial) {
            s->quick.model = first[4] & 65535u;
            s->quick.target = first[4] >> 16;
            s->quick.returns_fire = !!first[5];
            s->quick.ready = s->quick.dirty = 1;
        }
        return 1;
    }
    if (first && end == first+3 && first[0] == 0x31534654u && first[1] == 0x54525254u
            && second == second_end) {
        Sandbox *s = state(delta, 0);
        uint32_t entity = first[2];
        if (s && s->scene && s->thread == thread_id() && entity && entity < (1u << 29)) {
            typedef void (THISCALL *AttachTurret)(void *, uint32_t);
            ((AttachTurret)(0x7c2130u + delta))((void *)s->scene, entity);
        }
        return 1;
    }
    if (first && end == first+6 && first[0] == 0x31534654u && first[1] == 0x54415453u) {
        Sandbox *s = state(delta, 0);
        if (s && s->thread == thread_id() && s->token && first[2] == s->token) {
            const uint8_t *values = (const uint8_t *)(first+3);
            for (unsigned i = 0; i < TANK_STAT_COUNT; ++i)
                s->stats[i] = values[i] <= 100 ? values[i] : 0;
        }
        return 1;
    }
    if (first && end == first+3 && first[0] == 0x31534654u && first[1] == 0x544d4941u) {
        Sandbox *s = state(delta, 0);
        uint32_t tenths = first[2];
        if (s && s->thread == thread_id() && s->aim_time_label
                && tenths <= 999u && tenths != s->aim_tenths) {
            s->aim_tenths = tenths;
            if (tenths) {
                NativeString text = {{"00.0"}, 4, 15};
                text.text[0] += tenths / 100u;
                text.text[1] += tenths / 10u % 10u;
                text.text[3] += tenths % 10u;
                if (tenths < 100u) text.text[0] = ' ';
                ((void (THISCALL *)(void *, const NativeString *))(SB_SYM_UI_SET_TEXT + delta))(s->aim_time_label, &text);
            }
            ((void (THISCALL *)(void *, uint32_t))(0xd66ee0u + delta))(s->aim_time_label, !!tenths);
        }
        return 1;
    }
    if (first && end == first+3 && first[0] == 0x31534654u && first[1] == 0x4f564c53u) {
        Sandbox *s = state(delta, 0);
        uint32_t dur_ms = first[2];
        if (s && s->thread == thread_id()) {
            if (dur_ms > 0u && dur_ms <= 10000u) {
                s->salvo_start = clock_ms(delta);
                s->salvo_duration = dur_ms;
                s->salvo_lit = 0;
                s->salvo_fx_fired = 0;
                if (s->salvo_arc) boss_visible(s->salvo_arc, 1, delta);
                for (unsigned i = 0; i < 55u; ++i)
                    if (s->salvo_steps[i]) boss_visible(s->salvo_steps[i], 0, delta);
                salvo_sound(delta, s, 1);
            } else {
                uint32_t now = clock_ms(delta);
                int cancelled_early = s->salvo_duration && (now - s->salvo_start + 150u < s->salvo_duration);
                if (s->salvo_duration || s->salvo_playing || s->salvo_fx_playing)
                    salvo_sound(delta, s, cancelled_early ? 2u : 0u);
                if (cancelled_early) salvo_sound_cue(delta, 0x5e45ab7au); /* salvo_charge_cancel */
                s->salvo_duration = 0;
                s->salvo_lit = 0;
                s->salvo_fx_fired = 0;
                if (s->salvo_arc) boss_visible(s->salvo_arc, 0, delta);
                for (unsigned i = 0; i < 55u; ++i)
                    if (s->salvo_steps[i]) boss_visible(s->salvo_steps[i], 0, delta);
            }
        }
        return 1;
    }
    if (first && end == first+3 && first[0] == 0x31534654u && first[1] == 0x54414548u
            && second == second_end) {
        uint32_t status = first[2];
        int magazine = (status >> 31) && !(status & ~0x8000ffffu);
        Sandbox *s = state(delta, magazine);
        if (magazine && s) {
            unsigned capacity = (status >> 8) & 0xffu;
            if ((status & 0xffu) > capacity) return 1;
            if (!s->thread) s->thread = thread_id();
            if (s->thread == thread_id()) {
                s->magazine_status = status & 0xffffu;
                magazine_hud(delta, s, clock_ms(delta));
            }
        } else if (s && s->token && s->thread == thread_id()
                && !(status & ~0x10fu) && (status & 0x0fu) <= 10u) {
            uint32_t now = clock_ms(delta);
            unsigned locked = (s->autocannon_status & 0x100u) != 0;
            autocannon_hud_frame(delta, s, now);
            s->autocannon_heat_from = s->autocannon_active
                ? s->autocannon_heat_drawn[locked]
                : (status & 0x0fu) * (HEAT_ARC_SEGMENTS / 10u);
            s->autocannon_heat_started = now;
            s->autocannon_active = 1u;
            s->autocannon_status = status;
            autocannon_hud(delta, s);
        }
        return 1;
    }
    if (first && end == first+3 && first[0] == 0x31534654u && first[1] == 0x4f524448u
            && second == second_end) {
        Sandbox *s = state(delta, 1);
        if (s) {
            if (!s->thread) s->thread = thread_id();
            if (s->thread == thread_id()) {
                s->hydro_status = first[2];
                hydro_hud(delta, s);
            }
        }
        return 1;
    }
    if (first && end == first+4 && first[0] == 0x31534654u && first[1] == 0x44495253u) {
        Sandbox *s = state(delta, 0);
        unsigned count = second && second_end >= second ? second_end-second : 0;
        if (s && s->token && s->token == first[2] && s->thread == thread_id()
                && count <= SUPPLY_PULSES) {
            if (count) __builtin_memcpy(s->supplier_entities, second, count*sizeof(uint32_t));
            s->supplier_count = count;
            s->supplier_time = clock_ms(delta);
        }
        return 1;
    }
    if (first && end == first+4 && first[0] == 0x31534654u && first[1] == 0x50505553u
            && second && second_end == second+3) {
        supplier_pulse_message(delta, first, second);
        return 1;
    }
#ifdef SOLBREAKER_DLL
    if (first && end == first+4 && first[0] == 0x31534654u && first[1] == 0x43545543u
            && second && second_end == second+6) {
        Sandbox *s = state(delta, 0);
        uint32_t kind = first[3] & 0xffu;
        uint32_t dur = (first[3] >> 8) & 0xffffu;
        uint32_t yaw_byte = (first[3] >> 24) & 0xffu;
        if (s && s->thread == thread_id() && s->token && first[2] == s->token
                && kind == 1u && dur >= 200u && dur <= 10000u) {
            float coords[6];
            __builtin_memcpy(coords, second, sizeof(coords));
            int ok = 1;
            for (unsigned i = 0; i < 6u; ++i)
                if (!__builtin_isfinite(coords[i]) || coords[i] < -10000.f || coords[i] > 10000.f) ok = 0;
            if (ok) {
                uint32_t now = clock_ms(delta);
                s->cutscene_kind = kind;
                s->cutscene_start = now;
                s->cutscene_end = now + dur;
                s->cutscene_launch_yaw = (float)yaw_byte * (6.2831853f / 256.f);
                s->cutscene_attacker = (Vector){coords[0], coords[1], coords[2]};
                s->cutscene_target = (Vector){coords[3], coords[4], coords[5]};
            }
        }
        return 1;
    }
#endif
    if (first && end == first+3 && first[0] == 0x31534654u && first[1] == 0x4c414f47u) {
        Sandbox *s = state(delta, 1);
        if (s && first[2] <= 60) {
            s->sense_objective_tick = 0;
            s->sense_objective_end = clock_ms(delta) + 1000u * first[2];
            sense_objective(delta, s);
        }
        return 1;
    }
    if (first && end == first+4 && first[0] == 0x31534654u
            && (first[1] == 0x4d455449u || first[1] == 0x574f5449u || first[1] == 0x544e5449u)) {
        Sandbox *s = state(delta, 0);
        unsigned count = second && second_end >= second ? second_end-second : 0;
        if (!s || s->thread != thread_id() || s->token != first[2] || !first[3]) return 1;
        if (first[1] == 0x544e5449u) {
            if (!count && first[3] <= 4) sandbox_notice(delta, s, 33 + first[3]);
        } else if (!count || count == 17) {
            if (first[1] == 0x574f5449u) {
                unsigned ident = count ? second[1] : 0;
                if (s->sense_item_own != ident) s->sense_item_last_trigger = 0;
                s->sense_item_own = ident;
            }
            sense_attachment_state(delta, s, first[3], second, count);
        }
        return 1;
    }
    if (first && end == first+4 && first[0] == 0x31534654u && !first[3]
            && (first[1] == 0x53584656u || first[1] == 0x53445541u)) {
        Sandbox *s = state(delta, 0);
        if (!s || s->thread != thread_id() || !s->token || s->token != first[2]
                || !second || second_end <= second || second_end - second > 51) return 1;
        unsigned count = second_end - second;
        if (first[1] == 0x53584656u) sense_vfx_state(delta, s, second, count);
        else sense_audio_state(delta, s, second, count);
        return 1;
    }
    if (first && end == first+4 && first[0] == 0x31534654u && first[1] == 0x57415244u) {
        unsigned count = second && second_end >= second ? second_end-second : 0;
        sense_draw_message(delta, first, second, count);
        return 1;
    }
    if (first && end == first+4 && first[0] == 0x31534654u && first[1] == 0x4c494241u) {
        if ((first[3] >> 16) == 0x564f && second && second_end == second+3) {
            Sandbox *s = state(delta, 0);
            unsigned seconds = first[3] & 0xfffu;
            if (!s || s->thread != thread_id() || !s->token || s->token != first[2] || seconds > 3599)
                return 1;
            for (unsigned i = 0; i < 3; i++)
                if ((second[i] >> 16) > 18 || (second[i] & 0xffffu) > 255) return 1;
            for (unsigned i = 0; i < 3; i++) s->vote.pads[i].choice = second[i];
            s->vote.active = !!second[0];
            s->vote.selected = (first[3] >> 12) & 3u;
            s->vote.deadline = clock_ms(delta) + seconds * 1000u;
            return 1;
        }
        if (second == second_end)
            range_ability_message(delta, first, 0);
        else if (second && second_end == second+1 && second[0] <= 255)
            range_ability_message(delta, first, second[0]);
        return 1;
    }
    if (first && end >= first+4 && first[0] == 0x31534654u && first[1] == 0x594d5544u) {
        Sandbox *s = state(delta, 0);
        if (s && s->thread == thread_id() && s->token && first[2] == s->token
                && (s->allowed_keys & REMOVE_TARGET_KEY)
                && second && second_end > second && second_end - second <= 7)
            practice_roster(delta, s, second, second_end);
        return 1;
    }
    if (first && end == first+4 && first[0] == 0x31534654u && first[1] == 0x454c4f52u) {
        boss_picker_message(delta, first);
        return 1;
    }
    if (first && end == first+4 && first[0] == 0x31534654u && first[1] == 0x4b4e4154u) {
        Sandbox *s = state(delta, 0);
        if (s && s->thread == thread_id() && s->swap_token && first[2] == s->swap_token)
            refresh_training_row(delta, s, first[3]);
        return 1;
    }
    if (first && end == first+3 && first[0] == 0x31534654u && first[1] == 0x50415753u) {
        Sandbox *s = state(delta, 1);
        if (s) s->swap_token = first[2];
        return 1;
    }
    if (first && end == first+3 && first[0] == 0x31534654u && first[1] == 0x4c414548u) {
        healed_amount(delta, state(delta, 0), first[2]);
        return 1;
    }
    if (first && end == first+3 && first[0] == 0x31534654u && first[1] == 0x43494f56u) {
        uint32_t cue = first[2];
        /* Stock spotting, fire, kill and track-damage cues. */
        if (cue == 2 || cue == 3 || (cue >= 0x21 && cue <= 0x23) || cue == 0x4f)
            crew_voice(delta, state(delta, 0), cue);
        return 1;
    }
    if (first && end == first+3 && first[0] == 0x31534654u && first[1] == 0x54534f52u
            && second == second_end) {
        Sandbox *s = state(delta, 1);
        if (s) {
            if (!s->thread) s->thread = thread_id();
            if (s->thread == thread_id()) temporal_roster(delta, s, first[2]);
        }
        return 1;
    }
    if (first && end == first+4 && first[0] == 0x31534654u && first[1] == 0x454d4954u
            && second && second_end == second+3) {
        uint32_t status = first[2];
        if (status == 8) {
            uint32_t kind = first[3] >> 16, seconds = first[3] & 65535u;
            if ((kind == 0 && !seconds) || (kind == 2 && seconds && seconds <= 3)) {
                Sandbox *s = state(delta, 1);
                if (s && !s->thread) s->thread = thread_id();
                if (s && s->thread == thread_id()) {
                    s->recovery_seconds = seconds;
                    update_recovery_warning(delta, s);
                }
            }
            return 1;
        }
        Sandbox *s = state(delta, 0);
        if (s && s->thread == thread_id()) {
#ifdef SOLBREAKER_DLL
            int was_own = s->temporal_end != 0;
#endif
            if (status == 1) {
                s->temporal_started = clock_ms(delta);
                s->temporal_end = s->temporal_started+(first[3] & 65535u)*100u;
                s->temporal_energy = first[3] >> 16;
                s->temporal_hud = 0;
                s->temporal_scene_sampled = 0;
                s->temporal_particle_system = 0;
                s->temporal_particle_count = 0;
                s->shot = 0;
#ifdef SOLBREAKER_DLL
                s->sense_item_own = 0;
                s->sense_item_last_trigger = 0;
                if (s->owner)
                    sense_attachment_state(delta, s, s->owner, 0, 0);
#endif
                clear_view(s);
            } else if (status == 2 || status == 6) {
                s->peer_duration = (first[3] & 65535u)*100u;
                s->peer_started = clock_ms(delta);
                s->peer_merge = 0;
                Vector point;
                __builtin_memcpy(&point, second, sizeof(point));
                s->peer_origin = (Vector){point.x, point.z, point.y + .08f};
            } else if (status == 3 || status == 4) {
                if (s->temporal_end) {
                    s->temporal_merge = clock_ms(delta);
                    s->temporal_release_gain = s->temporal_gain;
                    typedef void (THISCALL *SetVisible)(void *, uint32_t);
                    if (s->temporal_panel)
                        ((SetVisible)(0xd66ee0u + delta))(s->temporal_panel, 0);
                }
                s->temporal_end = 0;
                if (s->peer_started) s->peer_merge = clock_ms(delta);
            } else if (status == 5) {
                s->temporal_energy = first[3] >> 16;
                s->temporal_hud = 0;
            } else if (status == 7) {
                sandbox_notice(delta, s, 21);
            }
            if (status >= 1 && status <= 4) {
                Vector point;
                __builtin_memcpy(&point, second, sizeof(point));
                s->temporal_transition_position = (Vector){point.x, point.z, point.y + 1.15f};
                s->temporal_transition_tick = clock_ms(delta);
                s->temporal_returning = status >= 3;
#ifdef SOLBREAKER_DLL
                if (status == 1 || (status >= 3 && was_own))
                    temporal_sound(delta, status);
#else
                temporal_sound(delta, status);
#endif
            }
            if (status == 1 || status == 5)
                temporal_update_hud(delta, s, clock_ms(delta));
        }
        return 1;
    }
    if (first && end == first+4 && first[0] == 0x31534654u && first[1] == 0x47415246u) {
        Sandbox *s = state(delta, 1);
        if (s && s->thread == thread_id()) {
            s->score_active = 1;
            s->ally_kills = first[2];
            s->enemy_kills = first[3];
            apply_kill_score(delta, s);
        }
        return 1;
    }
    if (first && end >= first+2 && first[0] == 0x31534654u && first[1] == 0x584f4253u) {
        Sandbox *s = state(delta, 0);
        if (s && s->thread == thread_id() && s->owner && end == first+3
                && (second == second_end || (second && second_end == second+1)) && first[2]) {
            uint32_t capabilities = second == second_end ? 15 : second[0];
            if (capabilities == 0x800u && s->token == first[2]) {
                s->resume_aim_until = clock_ms(delta) + 4000u;
                s->ground_camera = 0;
                return 1;
            }
            if (capabilities & (64 | 256 | 1024 | 0x8000 | TARGET_SELECTED | TARGET_UNAVAILABLE |
                                TARGET_AI_CHANGED | TARGET_AI_MISSING | MAP_BORDER_NOTICES | PRACTICE_FEEDBACK)) {
                if (s->token == first[2]) {
                    if ((capabilities & 64) && (s->allowed_keys & 8))
                        sandbox_notice(delta, s, 8);
                    if ((capabilities & 256) && (s->allowed_keys & TELEPORT_KEY))
                        sandbox_notice(delta, s, 9);
                    if ((capabilities & 1024) && (s->allowed_keys & 0x1c0))
                        sandbox_notice(delta, s, 10 + ((capabilities >> 11) & 7));
                    if ((capabilities & 0x8000) && (s->allowed_keys & RESTORE_HP_KEY))
                        sandbox_notice(delta, s, 18);
                    if (capabilities & (TARGET_SELECTED | TARGET_UNAVAILABLE))
                        sandbox_notice(delta, s, (capabilities & TARGET_SELECTED) ? 22 : 23);
                    if (capabilities & (TARGET_AI_CHANGED | TARGET_AI_MISSING))
                        sandbox_notice(delta, s, (capabilities & TARGET_AI_CHANGED) ? 24 : 25);
                    unsigned feedback = (capabilities >> 11) & 7;
                    if ((capabilities & PRACTICE_FEEDBACK) && feedback < 5)
                        sandbox_notice(delta, s, 29 + feedback);
                    else if ((capabilities & PRACTICE_FEEDBACK) && feedback < 7)
                        sandbox_notice(delta, s, 38 + feedback - 5);
                    if (capabilities & MAP_BORDER_NOTICES)
                        sandbox_notice(delta, s, (capabilities & MAP_BORDER_OPEN) ? 26 :
                                       (capabilities & MAP_BORDER_CLOSED) ? 27 : 28);
                }
                return 1;
            }
            if (s->token != first[2]) {
                s->ground_marker_rotator = 0;
                s->ground_camera = 0;
                s->autocannon_held = s->autocannon_report = 0;
            }
            s->token = first[2];
            // A gun report follows the arena advertisement for automatic guns.
            if (s->autocannon_active) {
                s->autocannon_active = 0;
                autocannon_hud(delta, s);
            }
            s->temporal_enabled = !!(capabilities & TIME_STOP);
            s->ground_marker_enabled = !!(capabilities & SMOOTH_GROUND_MARKER);
            s->allowed_keys = (capabilities & 15) | ((capabilities & 16) ? JUMP_KEY : 0)
                              | ((capabilities & 32) ? 16 : 0)
                              | ((capabilities & 128) ? TELEPORT_KEY : 0)
                              | ((capabilities & 512) ? 0x1c0 : 0)
                              | ((capabilities & 0x4000) ? RESTORE_HP_KEY : 0)
                              | ((capabilities & 0x10000) ? GOD_MODE_KEY : 0)
                              | ((capabilities & REMOVE_TARGET) ? REMOVE_TARGET_KEY : 0)
                              | (capabilities & (PICK_TARGET | TARGET_AI | TOGGLE_MAP_BORDER |
                                                 TANK_STATS | PRACTICE_MENU | QUICK_TARGETS_CAP));
            s->last_report = 0;
        }
        return 1;
    }
    return tfs_recon_message(delta, first, end, second, second_end);
}

__attribute__((section(".late_sandbox"), noinline))
void sandbox_reset(uint32_t delta, uint32_t *layer) {
    Sandbox *s = state(delta, 0);
    if (s && s->thread == thread_id()) {
        sense_audio_clear(delta, s);
        sense_vfx_clear(delta, s);
        sense_attachment_clear(delta, s);
    }
    tfs_recon_reset(delta, layer);
    if (s && s->thread == thread_id()) {
        s->score_active = 0;
        s->score_panel = 0;
        s->role_picker = s->role_value = s->stock_boss_panel = 0;
        s->role_token = s->role_state = s->role_keys = 0;
        s->swap_token = 0;
        s->battle_controls_root = 0;
        s->hud_cycle_mode = s->hud_cycle_key = s->hud_cycle_prev = 0;
        if (s->quick.open && s->picker.menu == s->quick.root) s->picker.menu = 0;
        __builtin_memset(&s->quick, 0, sizeof(s->quick));
        __builtin_memset(&s->vote, 0, sizeof(s->vote));
        __builtin_memset(&s->draw, 0, sizeof(s->draw));
        s->sense_objective_end = 0;
#ifdef SOLBREAKER_DLL
        s->cutscene_end = 0;
        sb_shader_pack_set_cutscene(0.f, 0.f, 0.f);
        if (s->temporal_end) temporal_sound(delta, 0);
#endif
        s->supply_badge = s->supply_badge_level = 0;
        s->supply_displayed = 0;
        __builtin_memset(s->supply_pulses, 0, sizeof(s->supply_pulses));
        __builtin_memset(s->abilities, 0, sizeof(s->abilities));
        s->aim_time_label = 0;
        if (s->salvo_duration || s->salvo_playing || s->salvo_fx_playing) salvo_sound(delta, s, 2u);
        s->salvo_arc = 0;
        __builtin_memset(s->salvo_steps, 0, sizeof(s->salvo_steps));
        s->salvo_start = s->salvo_duration = s->salvo_lit = s->salvo_playing = s->salvo_fx_playing = s->salvo_fx_fired = 0;
        s->autocannon_hud = 0;
        __builtin_memset(s->autocannon_fill, 0, sizeof(s->autocannon_fill));
        __builtin_memset(s->autocannon_bars, 0, sizeof(s->autocannon_bars));
        __builtin_memset(s->autocannon_heat_drawn, 0, sizeof(s->autocannon_heat_drawn));
        s->magazine_hud = s->magazine_fill = s->magazine_count = s->magazine_stock = 0;
        s->magazine_status = s->magazine_applied = 0;
        s->hydro_hud = s->hydro_active_layer = s->hydro_idle_layer = s->hydro_left_deg = s->hydro_right_deg = 0;
        s->hydro_status = 0;
        s->hydro_applied = UINT32_MAX;
        s->temporal_panel = s->temporal_label = 0;
        s->recovery_panel = s->recovery_label = 0;
        __builtin_memset(s->recovery_rings, 0, sizeof(s->recovery_rings));
        s->recovery_seconds = 0;
        s->peer_root = s->peer_clock = s->peer_hand = s->peer_hour = s->peer_opacity = 0;
        s->peer_hidden_entity = 0;
        __builtin_memset(s->team_panels, 0, sizeof(s->team_panels));
        reset(delta, s);
    }
}

static Sandbox *battle_state(uint32_t delta, uint32_t avatar) {
    if (!avatar || FIELD(avatar, 0) != 0x03870b5cu + delta) return 0;
    uint32_t owner = FIELD(avatar, 4);
    if (!owner || FIELD(owner, 0) != 0x03867c78u + delta || !FIELD(owner, 0x1c)) return 0;
    Sandbox *s = state(delta, 1);
    if (!s) return 0;
    if (!s->thread) s->thread = thread_id();
    if (s->thread != thread_id()) return 0;
    if (s->owner != owner || s->avatar != avatar) {
        reset(delta, s);
        s->owner = owner;
        s->avatar = avatar;
    }
    return s;
}

__attribute__((section(".sense_effects"), noinline))
static void resume_sense_aim(uint32_t delta, Sandbox *s, uint32_t now) {
    if (!s->resume_aim_until) return;
    if ((int32_t)(s->resume_aim_until - now) <= 0) {
        s->resume_aim_until = 0;
        return;
    }
    if (*(const uint8_t *)(s->owner + 0xd9) != 21) return;
    uint8_t *rotator = (uint8_t *)FIELD(s->avatar, 0x1fc);
    if (rotator && FIELD(rotator, 0) == 0x38d73a0u + delta) {
        /* Respawn leaves both native aim input gates disabled. Restore the
         * same two flags that the next free-look release would restore. */
        if (!rotator[0x12d]) {
            rotator[0x12c] = 1;
            rotator[0x12d] = 1;
        }
        s->resume_aim_until = 0;
    }
}

static void report_autocannon(uint32_t delta, Sandbox *s, uint32_t now, uint32_t held) {
    if (s->token && s->autocannon_active
            && (held != s->autocannon_held || (held && now - s->autocannon_report >= 72u))
            && send_control_op(delta, s, SBX2_OP_AUTOCANNON, 0, (Vector){0, 0, 0}, held)) {
        s->autocannon_held = held;
        s->autocannon_report = now;
    }
}

static int flare_vk_code(uint32_t delta) {
    static int cached = 0;
    if (cached) return cached;
    int vk = 0x46; /* 'F' default; override with SOLBREAKER_FLARE_KEY (e.g. G, V, C, 0x47) */
    typedef void *(STDCALL *GetMod)(const char *);
    typedef void *(STDCALL *GetProc)(void *, const char *);
    typedef uint32_t (STDCALL *GetEnv)(const char *, char *, uint32_t);
    GetMod get_mod = *(GetMod *)(SB_SYM_IAT_GET_MODULE_HANDLE + delta);
    GetProc get_proc = *(GetProc *)(SB_SYM_IAT_GET_PROC_ADDRESS + delta);
    void *k32 = (get_mod && get_proc) ? get_mod("kernel32.dll") : 0;
    GetEnv fn = k32 ? (GetEnv)get_proc(k32, "GetEnvironmentVariableA") : 0;
    if (fn) {
        char buf[16];
        uint32_t n = fn("SOLBREAKER_FLARE_KEY", buf, (uint32_t)sizeof(buf));
        if (n == 1 && ((buf[0] >= 'A' && buf[0] <= 'Z') || (buf[0] >= 'a' && buf[0] <= 'z'))) {
            vk = (buf[0] >= 'a') ? (buf[0] - 32) : buf[0];
        } else if (n > 2 && buf[0] == '0' && (buf[1] == 'x' || buf[1] == 'X')) {
            int val = 0;
            for (uint32_t i = 2; i < n && i < 6; ++i) {
                char c = buf[i];
                int d = (c >= '0' && c <= '9') ? (c - '0')
                      : (c >= 'a' && c <= 'f') ? (c - 'a' + 10)
                      : (c >= 'A' && c <= 'F') ? (c - 'A' + 10) : -1;
                if (d < 0) { val = 0; break; }
                val = (val << 4) | d;
            }
            if (val > 0 && val < 255) vk = val;
        }
    }
    cached = vk;
    return vk;
}

#ifdef SOLBREAKER_DLL
extern void sb_flight_hud_set_visible(int visible);
#endif
static void update_hud_cycle(uint32_t delta, Sandbox *s) {
    if (!s->battle_controls_root) {
        s->hud_cycle_mode = s->hud_cycle_key = s->hud_cycle_prev = 0;
        return;
    }
    if (!s->quick.open && foreground(delta, s) && s->key_state
            && (!s->token || battle_input_active(delta))) {
        typedef int16_t (STDCALL *Key)(int);
        Key key = (Key)s->key_state;
        /* 'H' (0x48) without Ctrl/Alt cycles: 0=Full HUD, 1=3D markers only (no aim/HUD), 2=Completely clean. */
        uint8_t held = (key(0x48) < 0 && key(0x11) >= 0 && key(0x12) >= 0) ? 1u : 0u;
        if (held && !s->hud_cycle_key)
            s->hud_cycle_mode = (uint8_t)((s->hud_cycle_mode + 1u) % 3u);
        s->hud_cycle_key = held;
    } else {
        s->hud_cycle_key = 0;
    }
    if (!s->hud_cycle_mode && !s->hud_cycle_prev) return;
    void *root = s->battle_controls_root;
    void *hud_layer = find_control(root, "BattleHUD/HUDLayer", delta);
    void *battle_ui = find_control(root, "BattleHUD/BattleUILayer", delta);
    void *aim_cont = battle_ui ? find_control(battle_ui, "AimContainer", delta) : 0;
    void *replay_layer = find_control(root, "HUDReplayLayer", delta);
    if (!replay_layer) replay_layer = find_control(root, "**/HUDReplayLayer", delta);
    void *replay_bar = replay_layer ? find_control(replay_layer, "HUDReplay", delta)
                                    : find_control(root, "**/HUDReplay", delta);
    if (s->hud_cycle_mode == 0) {
        if (battle_ui) boss_visible(battle_ui, 1, delta);
        if (aim_cont) boss_visible(aim_cont, 1, delta);
        if (hud_layer) boss_visible(hud_layer, 1, delta);
        if (replay_layer) boss_visible(replay_layer, 1, delta);
        if (replay_bar) boss_visible(replay_bar, 1, delta);
    } else if (s->hud_cycle_mode == 1) {
        if (battle_ui) boss_visible(battle_ui, 1, delta);
        if (aim_cont) boss_visible(aim_cont, 0, delta);
        if (hud_layer) boss_visible(hud_layer, 0, delta);
        if (replay_layer) boss_visible(replay_layer, 0, delta);
        if (replay_bar) boss_visible(replay_bar, 0, delta);
    } else {
        if (battle_ui) boss_visible(battle_ui, 0, delta);
        if (hud_layer) boss_visible(hud_layer, 0, delta);
        if (replay_layer) boss_visible(replay_layer, 0, delta);
        if (replay_bar) boss_visible(replay_bar, 0, delta);
    }
    if (s->hud_cycle_mode != 0) {
        if (s->aim_time_label) boss_visible(s->aim_time_label, 0, delta);
        if (s->autocannon_hud) boss_visible(s->autocannon_hud, 0, delta);
        if (s->magazine_hud) boss_visible(s->magazine_hud, 0, delta);
        if (s->salvo_arc) boss_visible(s->salvo_arc, 0, delta);
        if (s->hydro_hud) boss_visible(s->hydro_hud, 0, delta);
    }
    s->hud_cycle_prev = s->hud_cycle_mode;
}

#ifdef SOLBREAKER_DLL
extern int sb_flight_hud_is_jet(void);
static uint32_t battle_camera(uint32_t delta, uint32_t scene);

/* The native sniper camera starts by looking at a tank-map intersection.
 * Outside the red line that point can be behind the aircraft. Preserve
 * the incoming view at that transition and apply native mouse/zoom deltas
 * from there. Use the same ray for the pilot, the lock gate and the scene.
 * All directions here are BigWorld (Y up), not DAVA (Z up). */
static Vector jet_camera_ray(const CameraPose *p) {
    Vector v = {p->target.x - p->position.x, p->target.z - p->position.z,
                p->target.y - p->position.y};
    float n2 = v.x*v.x + v.y*v.y + v.z*v.z;
    if (__builtin_isfinite(n2) && n2 > 1e-6f) return normalized(v);
    return (Vector){0, 0, 0};
}

static float jet_pitch(float y, float horizontal) {
    float angle;
    __asm__ ("fpatan" : "=t"(angle) : "0"(horizontal), "u"(y) : "st(1)");
    return angle;
}

/* On exiting the TV view the orbit solver may already be at -50 degrees.
 * Continue that drag in the corrected frame only if the stock camera runs
 * out of travel. Measure sensitivity on unconstrained arcade drags, never
 * use zoomed mouse deltas to calibrate the normal view. */
static float jet_orbit_pitch(Sandbox *s, float raw, int32_t dy, uint32_t now, int reset) {
    const float stop = .872665f;  /* stock 50 degree down limit */
    if (reset) {
        s->jet_drag_tick = 0;
        s->jet_drag_y = 0;
    } else if (s->jet_drag_tick && now - s->jet_drag_tick > 180u) {
        if (s->jet_drag_y && (raw > -stop + .005f && raw < .85f)) {
            float scale = (s->jet_drag_start - raw) / s->jet_drag_y;
            if (scale > .0001f && scale < .01f) s->jet_pitch_scale = scale;
        }
        s->jet_drag_tick = 0;
        s->jet_drag_y = 0;
    }
    if (!reset && dy) {
        if (!s->jet_drag_tick) {
            Vector last = s->jet_native;
            s->jet_drag_start = jet_pitch(last.y, root(last.x*last.x + last.z*last.z));
            s->jet_pitch_wanted = s->jet_drag_start + s->jet_pitch_bias;
        }
        s->jet_drag_tick = now;
        s->jet_drag_y += dy;
        s->jet_pitch_wanted -= dy * (s->jet_pitch_scale > 0.f ? s->jet_pitch_scale : .001365f);
    }
    float pitch = raw + s->jet_pitch_bias;
    if (s->jet_drag_tick && raw < -stop + .001f && s->jet_pitch_bias > 0.f &&
            s->jet_pitch_wanted < pitch) {
        pitch = s->jet_pitch_wanted < -stop ? -stop : s->jet_pitch_wanted;
        s->jet_pitch_bias = pitch - raw;
    }
    return pitch;
}

static Vector jet_rotate_ray(const Sandbox *s, Vector raw, float h, float angle) {
    float up, flat;
    __asm__ ("fsincos" : "=t"(flat), "=u"(up) : "0"(limit(angle, 1.55334f)));
    float k = flat / h;
    return (Vector){(raw.x*s->jet_yaw_cos + raw.z*s->jet_yaw_sin)*k, up,
                    (raw.z*s->jet_yaw_cos - raw.x*s->jet_yaw_sin)*k};
}

static Vector jet_seeker_direction(Sandbox *s, Vector raw, int orbit, uint32_t now) {
    int32_t dy = __atomic_exchange_n(&s->jet_mouse_y, 0, __ATOMIC_RELAXED);
    float h = root(raw.x*raw.x + raw.z*raw.z);
    if (!(h > .001f)) return raw;
    int fresh = s->jet_sight_tick && now - s->jet_sight_tick < 180u;
    unsigned scoped = !orbit && (s->jet_maverick || s->jet_adjusted);
    Vector last = s->jet_native;
    float same = last.x*raw.x + last.y*raw.y + last.z*raw.z;
    /* The orbit solver resumes before the zoom animation finishes.
     * Rebase on both transitions, including the accepted launch. Do not
     * feed a native 180 degree fallback into the aircraft controller. */
    uint32_t last_mouse = __atomic_load_n(&s->jet_mouse_tick, __ATOMIC_RELAXED);
    int rebase = !fresh || scoped != s->jet_scoped ||
                 ((scoped || s->jet_adjusted) && same < .96f && now - last_mouse > 70u);
    if (rebase) {
        s->jet_adjusted = 0;
        s->jet_pitch_bias = 0.f;
    }
    if (fresh && rebase) {
        Vector prev = s->jet_sight;
        float g = root(prev.x*prev.x + prev.z*prev.z);
        /* Ignore changes below 0.1 degrees. */
        if (g > .001f && prev.x*raw.x + prev.y*raw.y + prev.z*raw.z < .9999985f) {
            s->jet_yaw_cos = (prev.x*raw.x + prev.z*raw.z) / (g*h);
            s->jet_yaw_sin = (prev.x*raw.z - prev.z*raw.x) / (g*h);
            s->jet_pitch_bias = jet_pitch(prev.y*h - g*raw.y, g*h + prev.y*raw.y);
            s->jet_adjusted = 1;
        }
    }
    float angle = jet_pitch(raw.y, h);
    angle = orbit ? jet_orbit_pitch(s, angle, dy, now, rebase) : angle + s->jet_pitch_bias;
    s->jet_scoped = scoped;
    s->jet_native = raw;
    s->jet_sight_tick = now;
    s->jet_sight = s->jet_adjusted ? jet_rotate_ray(s, raw, h, angle) : raw;
    return s->jet_sight;
}

/* GameCamera computes an aim axis, then optionally a second one for shake.
 * Correct the first ray BEFORE native placement, culling and UI updates.
 * A late pose swap leaves GameCamera::GetDirection and the cached frustum
 * looking away from the rendered scene, especially after closing the TV.
 * Apply the same offset to shake without consuming mouse input twice. */
static Vector *jet_view_axis(void *camera, Vector *out, float yaw, float pitch, int shake) {
    typedef Vector *(THISCALL *Direction)(void *, Vector *, float, float);
    uint32_t delta = sandbox_delta();
    Vector *result = ((Direction)(0x1c912c0u + delta))(camera, out, yaw, pitch);
    Sandbox *s = state(delta, 0);
    if (!s || s->thread != thread_id() || !s->scene || !s->token ||
            (uint32_t)camera != battle_camera(delta, s->scene)) return result;
    uint32_t mode = FIELD(camera, 0x320);
    if (mode > 1 || !sb_flight_hud_is_jet() || s->cutscene_end ||
            __atomic_load_n(&s->active_view, __ATOMIC_RELAXED)) {
        s->jet_sight_tick = s->jet_scoped = s->jet_adjusted = 0;
        return result;
    }
    Vector ray = {result->x, result->z, result->y};
    if (!shake) {
        ray = jet_seeker_direction(s, ray, mode == 1, clock_ms(delta));
    } else {
        float h = root(ray.x*ray.x + ray.z*ray.z);
        if (!s->jet_adjusted || !(h > .001f)) return result;
        ray = jet_rotate_ray(s, ray, h, jet_pitch(ray.y, h) + s->jet_pitch_bias);
    }
    *result = (Vector){ray.x, ray.z, ray.y};
    return result;
}

Vector *THISCALL sandbox_jet_view_axis(void *camera, Vector *out, float yaw, float pitch) {
    return jet_view_axis(camera, out, yaw, pitch, 0);
}

Vector *THISCALL sandbox_jet_shake_axis(void *camera, Vector *out, float yaw, float pitch) {
    return jet_view_axis(camera, out, yaw, pitch, 1);
}

static Vector jet_camera_direction(uint32_t delta, Sandbox *s) {
    if ((s->jet_maverick || s->jet_adjusted) && s->jet_sight_tick &&
            clock_ms(delta) - s->jet_sight_tick < 180u)
        return s->jet_sight;
    uint32_t camera = s->scene ? battle_camera(delta, s->scene) : 0;
    return camera ? jet_camera_ray((const CameraPose *)(camera + 0x38)) : (Vector){0, 0, 0};
}
#endif

static void poll_controls(uint32_t delta, Sandbox *s, uint32_t now) {
    resume_sense_aim(delta, s, now);
    range_ability_hud(delta, s, now);
    update_hud_cycle(delta, s);
    int in_battle_view = (!s->quick.open && battle_input_active(delta));
#ifdef SOLBREAKER_DLL
    /* Hide DX11 HUD when the quick menu is open or user cycled into clean HUD modes (1/2). */
    sb_flight_hud_set_visible(!s->quick.open && s->hud_cycle_mode == 0);
#endif
    if (!in_battle_view || !foreground(delta, s) || !s->key_state) {
#ifdef SOLBREAKER_DLL
        s->seeker_exit = s->jet_pending = 0;
        /* Stop the last pilot trigger when chat, a menu, or focus takes
         * the mouse away. Respect the shared SBX2 report interval. */
        if (s->jet_fire_sent && s->token && now - s->last_report >= 40u &&
                send_control_op(delta, s, SBX2_OP_STATE, 0, s->jet_sight, 0)) {
            s->last_report = now;
            s->jet_fire_sent = 0;
        }
#endif
        report_autocannon(delta, s, now, 0);
        s->previous_keys = SANDBOX_KEYS | JUMP_KEY | ABILITY_KEYS;
        s->pending_actions = 0;
        s->pending_abilities = 0;
        clear_view(s);
        return;
    }
    if (!s->token) {
        if (!s->last_report || now-s->last_report >= 1250) {
            s->last_report = now ? now : 1;
            send_control(delta, s, 0, (Vector){0, 0, 0});
        }
        return;
    }
    typedef int16_t (STDCALL *Key)(int);
    Key key = (Key)s->key_state;
#ifdef SOLBREAKER_DLL
    if (s->seeker_exit) {
        uint32_t age = now - s->seeker_exit;
        if (age > 350u || !sb_flight_hud_in_seeker()) {
            s->seeker_exit = 0;
        } else if (key(0x10) >= 0) {
            s->seeker_exit = 0;
            sb_flight_hud_leave_seeker();
        }
    }
#endif
    int jet = 0;
#ifdef SOLBREAKER_DLL
    jet = sb_flight_hud_is_jet();
#endif
    /* Pilot frames already carry the trigger. A simultaneous generic
     * autocannon report consumes the shared 25 ms rate limit and can
     * discard the pilot's entire click, including its camera vector. */
    int fire = !s->sense_item_own && !s->temporal_end && key(1) < 0;
    report_autocannon(delta, s, now, !jet && fire);
    uint32_t temporal_pressed = s->temporal_enabled && key(0x77) < 0; /* F8 */
    if (temporal_pressed && !s->temporal_key) {
        s->temporal_key = 1;
        send_control(delta, s, TIME_STOP, (Vector){0, 0, 0});
        return;
    }
    s->temporal_key = temporal_pressed;
    uint32_t pressed = binding_keys(delta, s) & (s->allowed_keys | ABILITY_KEYS);
    uint32_t changes = pressed & ~s->previous_keys;
    s->previous_keys = pressed;
    if (changes & 2) {
        s->toggles ^= FLIGHT;
        sandbox_notice(delta, s, 2 + !!(s->toggles & FLIGHT));
    }
    if (changes & 4) {
        s->toggles ^= MISSILE_VIEW;
        sandbox_notice(delta, s, 4 + !!(s->toggles & MISSILE_VIEW));
    }
    if (changes & JUMP_KEY) s->pending_actions |= GRAVITY_JUMP;
    if (changes & PLACE_TARGET_KEY) s->pending_actions |= SPAWN_TARGET;
    if (changes & TELEPORT_KEY) s->pending_actions |= TELEPORT;
    if (changes & GOD_MODE_KEY) {
        s->toggles ^= GOD_MODE;
        sandbox_notice(delta, s, 19 + !!(s->toggles & GOD_MODE));
    }
    if (changes & RESTORE_HP_KEY) s->pending_actions |= RESTORE_HP;
    uint32_t flags = s->toggles & (BOOST | FLIGHT | FAST_RELOAD | GOD_MODE);
    if (key(0x20) < 0) flags |= ASCEND;
    /* A lone Ctrl can release the mouse under Proton. X is also available
     * for nose down on jets, which have no double-barrel salvo. */
    if (key(0x11) < 0 || key(jet ? 'X' : 'Q') < 0) flags |= DESCEND;
    uint16_t salvo_held = (!jet && key('X') < 0) ? SBX2_HELD_SALVO : 0;
    uint16_t flare_held = (key(flare_vk_code(delta)) < 0) ? SBX2_HELD_FLARE : 0; /* 'F' or SOLBREAKER_FLARE_KEY */
    uint16_t engine_held = (key(0x49) < 0) ? SBX2_HELD_ENGINE_TOGGLE : 0; /* 'I': engine on/off toggle */
    uint16_t extra_held = salvo_held | flare_held | engine_held;
    Vector direction = {0, 0, 0};
#ifdef SOLBREAKER_DLL
    if (jet) {
        /* Don't drop a short press between the 40 ms pilot reports. */
        s->jet_pending |= engine_held;
        if (fire) s->jet_pending |= SBX2_HELD_FIRE;
        extra_held |= s->jet_pending;
        if (key('Q') < 0) extra_held |= SBX2_HELD_RUDDER_LEFT;
        if (key('E') < 0) extra_held |= SBX2_HELD_RUDDER_RIGHT;
        if (key('B') < 0) extra_held |= SBX2_HELD_AIRBRAKE;
        if (key('C') < 0) extra_held |= SBX2_HELD_FREE_LOOK;
        direction = jet_camera_direction(delta, s);
    }
#endif
    if ((s->toggles & MISSILE_VIEW) && s->shot && now-s->missile_tick < 350) {
        if (!__atomic_load_n(&s->active_view, __ATOMIC_RELAXED)) {
            s->heading = normalized(s->velocity);
            s->view_tick = 0;
            __atomic_store_n(&s->active_view, 1, __ATOMIC_RELAXED);
        }
        float yaw = limit((float)__atomic_exchange_n(&s->mouse_x, 0, __ATOMIC_RELAXED)*.0028f, .7f);
        float pitch = limit((float)__atomic_exchange_n(&s->mouse_y, 0, __ATOMIC_RELAXED)*.0028f, .7f);
        float vertical = limit(s->heading.y-pitch, .92f);
        direction = normalized((Vector){s->heading.x+yaw*s->heading.z,
                                        0, s->heading.z-yaw*s->heading.x});
        float horizontal = root(1.f-vertical*vertical);
        direction = (Vector){direction.x*horizontal, vertical, direction.z*horizontal};
        s->heading = direction;
        flags |= MISSILE_VIEW;
    } else if (__atomic_load_n(&s->active_view, __ATOMIC_RELAXED)) {
        clear_view(s);
    }
    flags |= s->pending_actions;
    uint32_t interval = jet ? 40 : ((flags & (MISSILE_VIEW | ONE_SHOT_ACTIONS)) || extra_held) ? 55 : 170;
    if ((jet || flags || extra_held || s->sent_flags) && (!s->last_report || now-s->last_report >= interval)) {
        s->last_report = now ? now : 1;
        uint32_t consumed = 0;
        uint8_t op = flag_to_op_v2(flags, &consumed);
        uint16_t held = pack_held_v2(flags) | extra_held;
        if (send_control_op(delta, s, op, held, direction, flags & MISSILE_VIEW ? s->shot : 0)) {
#ifdef SOLBREAKER_DLL
            s->jet_pending = 0;
            s->jet_fire_sent = jet && (held & SBX2_HELD_FIRE);
#endif
            s->sent_flags = (flags & ~ONE_SHOT_ACTIONS) | (extra_held ? 0x80000000u : 0u);
            s->pending_actions &= ~consumed;
        }
    }
    send_range_abilities(delta, s, changes, now);
}

void sandbox_frame(uint32_t delta, uint32_t *rotator) {
    tfs_recon_aim_end(delta, rotator);
    Sandbox *s = rotator ? battle_state(delta, FIELD(rotator, 0x10)) : 0;
    if (!s) return;
    uint32_t now = clock_ms(delta);
    s->aim_frame_tick = now;
    uint32_t consumer = FIELD(rotator, 0x13c);
    s->scene = s->battle_layer = 0;
    if (consumer && FIELD(consumer, 0) == 0x038bfef0u + delta) {
        uint32_t battle_layer = consumer-0x160;
        s->battle_layer = battle_layer;
        uint32_t link = FIELD(battle_layer, 0x144);
        if (link) s->scene = FIELD(link, 0xc);
        /* BattleUILayer -> BattleHUD -> Screen. The game can reuse this
         * screen in the next battle without calling UIPackage::GetControl. */
        uint32_t hud = FIELD(battle_layer, 0x38);
        uint32_t root = hud ? FIELD(hud, 0x38) : 0;
        uint32_t screen = root ? FIELD(root, 0x38) : 0;
        if (screen && FIELD(screen, 0) == 0x386a678u+delta)
            bind_battle_controls(delta, s, (void *)root);
    }
    // Hide the native ring before the first UI layout, not just at draw time.
    if (s->magazine_status > 0x1ffu && !s->magazine_stock)
        magazine_hud(delta, s, now);
    poll_controls(delta, s, now);
}

static inline Vector marker_mix(Vector a, Vector b, float weight) {
    return (Vector){a.x + (b.x-a.x)*weight, a.y + (b.y-a.y)*weight,
                    a.z + (b.z-a.z)*weight};
}

__attribute__((section(".late_sandbox"), noinline))
static AimRay marker_ray_at(const Sandbox *s, uint32_t now) {
    const uint32_t blend_ms = 32;
    uint32_t elapsed = now - s->marker_tick;
    if (elapsed >= blend_ms) return s->marker_ray;
    float weight = (float)elapsed / (float)blend_ms;
    return (AimRay){marker_mix(s->marker_from.origin, s->marker_ray.origin, weight),
                    marker_mix(s->marker_from.velocity, s->marker_ray.velocity, weight)};
}

/* Some gun controllers bypass the local aim hook. The periodic server
 * gun-marker update still runs on the local AvatarGameLogic. */
__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_gun_marker(void *avatar, const Vector *origin,
                                const Vector *velocity, const float *extra) {
    typedef void (THISCALL *Update)(void *, const Vector *, const Vector *, const float *);
    uint32_t delta = sandbox_delta();
    ((Update)(0x173bf70u + delta))(avatar, origin, velocity, extra);
    Sandbox *s = battle_state(delta, (uint32_t)avatar);
    if (s) {
        uint32_t now = clock_ms(delta);
        if (*extra > 0.f && __builtin_isfinite(*extra)) {
            /* BigWorld packets are Y-up. The native trace is DAVA Z-up. */
            AimRay incoming = {{origin->x, origin->z, origin->y},
                               {velocity->x, velocity->z, velocity->y}};
            void *rotator = (void *)FIELD(avatar, 0x1fc);
            Vector previous = s->marker_ray.origin;
            float dx = incoming.origin.x - previous.x;
            float dy = incoming.origin.y - previous.y;
            float dz = incoming.origin.z - previous.z;
            s->marker_from = rotator && s->marker_rotator == rotator && now - s->marker_tick <= 100u
                && dx*dx + dy*dy + dz*dz < 64.f ? marker_ray_at(s, now) : incoming;
            s->marker_ray = incoming;
            s->marker_tick = now;
            s->marker_dispersion = *extra;
            s->marker_rotator = rotator;
        } else s->marker_rotator = 0;
        if (!s->aim_frame_tick || now - s->aim_frame_tick > 100)
            poll_controls(delta, s, now);
    }
}

static float marker_distance_squared(Vector a, Vector b) {
    float x = a.x-b.x, y = a.y-b.y, z = a.z-b.z;
    return x*x + y*y + z*z;
}

/* The level runway and clear shoulders stop short of the lights. */
enum { RUNWAY_WEST = -393, RUNWAY_EAST = 393, RUNWAY_SOUTH = 399, RUNWAY_NORTH = 442 };

static int inside_runway(Vector point) {
    return point.x >= RUNWAY_WEST && point.x <= RUNWAY_EAST
        && point.y >= RUNWAY_SOUTH && point.y <= RUNWAY_NORTH;
}

static float runway_exit(Vector from, Vector to) {
    float x = 1.f, y = 1.f;
    if (to.x < RUNWAY_WEST || to.x > RUNWAY_EAST)
        x = ((to.x < RUNWAY_WEST ? RUNWAY_WEST : RUNWAY_EAST) - from.x) / (to.x - from.x);
    if (to.y < RUNWAY_SOUTH || to.y > RUNWAY_NORTH)
        y = ((to.y < RUNWAY_SOUTH ? RUNWAY_SOUTH : RUNWAY_NORTH) - from.y) / (to.y - from.y);
    return x < y ? x : y;
}

static uint8_t camera_probe(void *world, const Vector *from, const Vector *to, Vector *point,
                            int *crossings, const void *filter, int center) {
    typedef uint8_t (THISCALL *Query)(void *, const Vector *, const Vector *, Vector *, int *, const void *);
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    int proving = s && s->thread == thread_id() && s->token && s->ground_marker_enabled;
    int from_runway = proving && from->z >= 40.f && inside_runway(*from);
    if (from_runway) {
        /* Bound a descending probe by the pavement and the end of the
         * verified clear strip. The nearer limit changes continuously as
         * the camera turns along a shoulder. */
        if (to->z < 40.f) {
            float floor = (from->z - 40.f) / (from->z - to->z);
            float edge = runway_exit(*from, *to);
            *point = marker_mix(*from, *to, floor < edge ? floor : edge);
            *crossings = 1;
            return 1;
        } else if (inside_runway(*to)) {
            *crossings = 0;
            return 0;
        }
    }
    Query query = (Query)(0x772bd0u + delta);
    uint8_t hit = query(world, from, to, point, crossings, filter);
    if (from_runway && hit && point->z >= 40.f && inside_runway(*point)) {
        /* Discard a false hit on the clear side of the shoulder. Keep the
         * native query for the remaining segment, beyond the runway. */
        Vector edge = marker_mix(*from, *to, runway_exit(*from, *to));
        hit = query(world, &edge, to, point, crossings, filter);
    }
    /* The stock corner probes already disregard exit-only hits. */
    if (proving && center && hit && *crossings < 0 && to->z >= from->z)
        return 0;
    return hit;
}

__attribute__((section(".late_sandbox"), noinline))
uint8_t THISCALL sandbox_camera_center_ray(void *world, const Vector *from, const Vector *to,
                                         Vector *point, int *crossings, const void *filter) {
    return camera_probe(world, from, to, point, crossings, filter, 1);
}

__attribute__((section(".late_sandbox"), noinline))
uint8_t THISCALL sandbox_camera_corner_ray(void *world, const Vector *from, const Vector *to,
                                         Vector *point, int *crossings, const void *filter) {
    return camera_probe(world, from, to, point, crossings, filter, 0);
}

/* Stock returns the safe arcade orbit position. Its collision history drops
 * the oldest limit all at once, causing a sudden zoom-out at terrain edges. */
__attribute__((section(".late_sandbox"), noinline))
Vector *THISCALL sandbox_arcade_camera(void *camera, Vector *position) {
    typedef Vector *(THISCALL *Solve)(void *, Vector *);
    uint32_t delta = sandbox_delta();
    Vector *result = ((Solve)(0x1c98b30u + delta))(camera, position);
    Sandbox *s = state(delta, 0);
    if (!s || s->thread != thread_id() || !s->token || !s->ground_marker_enabled) return result;
    const uint8_t *native = camera;
    const Vector pivot = *(const Vector *)(native+0x3b0);
    const Vector axis = *(const Vector *)(native+0x3d0);
    const int blocked = native[0x588];
    float distance = (pivot.x-position->x)*axis.x + (pivot.y-position->y)*axis.y
                   + (pivot.z-position->z)*axis.z;
    uint32_t now = clock_ms(delta), elapsed = now - s->ground_camera_tick;
    if (s->ground_camera != camera || elapsed > 150u || !(distance >= 0.f && distance < 200.f)
            || marker_distance_squared(pivot, s->ground_camera_pivot) > 36.f) {
        s->ground_camera_contact = 0;
    } else {
        float previous = s->ground_camera_distance;
        if (blocked && distance < previous - .2f)
            s->ground_camera_contact = now ? now : 1;
        if (s->ground_camera_contact && distance > previous) {
            uint32_t since_contact = now - s->ground_camera_contact;
            float outward = since_contact < 80u ? 0.f : .016f * (float)elapsed;
            float shorten = distance - previous - outward;
            if (shorten > 0.f) {
                position->x += axis.x * shorten;
                position->y += axis.y * shorten;
                position->z += axis.z * shorten;
                distance -= shorten;
            } else if (!blocked) {
                s->ground_camera_contact = 0;
            }
        }
    }
    if (blocked && !s->ground_camera_contact)
        s->ground_camera_contact = now ? now : 1;
    s->ground_camera = camera;
    s->ground_camera_tick = now;
    s->ground_camera_pivot = pivot;
    s->ground_camera_distance = distance;
    return result;
}

__attribute__((section(".late_sandbox"), noinline))
static void smooth_ground_marker(Sandbox *s, void *rotator, const AimRay *ray, Vector *point, uint32_t now) {
    if (!point) return;
    Vector raw = *point, direction = normalized(ray->velocity);
    float agreement = direction.x*s->ground_marker_direction.x +
                      direction.y*s->ground_marker_direction.y +
                      direction.z*s->ground_marker_direction.z;
    unsigned continuous = s->ground_marker_rotator == rotator && now - s->ground_marker_tick <= 100u
        && agreement > .9994f && marker_distance_squared(ray->origin, s->ground_marker_origin) < 1.f;
    if (!continuous) s->ground_marker_started = 0;
    else if (!s->ground_marker_started && marker_distance_squared(raw, s->ground_marker_raw) > 100.f) {
        s->ground_marker_from = s->ground_marker_drawn;
        s->ground_marker_started = now ? now : 1;
    }
    s->ground_marker_raw = raw;
    unsigned elapsed = now - s->ground_marker_started;
    if (s->ground_marker_started && elapsed < 90u)
        *point = marker_mix(s->ground_marker_from, raw, (float)elapsed / 90.f);
    else s->ground_marker_started = 0;
    s->ground_marker_drawn = *point;
    s->ground_marker_rotator = rotator;
    s->ground_marker_origin = ray->origin;
    s->ground_marker_direction = direction;
    s->ground_marker_tick = now;
}

#ifdef SOLBREAKER_DLL
/* GetGunMarkerPosition is a thiscall with two stack arguments. Give Recon
 * a stable return address for this wrapper, regardless of compiler inlining.
 * The native frame records this address at [ebp+4] after stack alignment. */
extern void *THISCALL sb_marker_position(void *, const AimRay *, float);
__asm__(
    ".text\n"
    ".globl _sb_marker_position\n"
    "_sb_marker_position:\n"
    "pushl 8(%esp)\n"  /* dispersion */
    "pushl 8(%esp)\n"  /* ray */
    "movl _g_sb_game_delta, %eax\n"
    "addl $0x01e205d0, %eax\n"
    "call *%eax\n"
    ".globl _sb_marker_position_return\n"
    "_sb_marker_position_return:\n"
    "ret $8\n"
);
#endif

__attribute__((section(".late_sandbox"), noinline))
void *THISCALL sandbox_compute_marker(void *rotator, const AimRay *ray, float dispersion) {
    typedef void *(THISCALL *Compute)(void *, const AimRay *, float);
    uint32_t delta = sandbox_delta();
#ifdef SOLBREAKER_DLL
    Compute compute = sb_marker_position;
#else
    Compute compute = (Compute)(0x1e205d0u + delta);
#endif
    Sandbox *s = state(delta, 0);
    if (!s || s->thread != thread_id()) return compute(rotator, ray, dispersion);
    uint32_t now = clock_ms(delta);
    AimRay rendered;
    if (s->marker_rotator == rotator && now - s->marker_tick <= 500u) {
        rendered = marker_ray_at(s, now);
        ray = &rendered;
        /* Show bloom immediately, even while the center is interpolated. */
        dispersion = s->marker_dispersion;
    }
    void *result = compute(rotator, ray, dispersion);
    if (s->token && s->ground_marker_enabled)
        smooth_ground_marker(s, rotator, ray, result, now);
    return result;
}

__attribute__((section(".late_sandbox"), used, noinline))
SB_ASM_USED static void spread_ring_layout(void *layer, float dx, float dy) {
    float radius = .5f * root(dx*dx + dy*dy);
    if (!__builtin_isfinite(radius)) return;

    uint32_t delta = sandbox_delta();
    typedef void (THISCALL *SetPoint)(void *, const Point *);
    SetPoint set_scale = (SetPoint)(0xd616f0u + delta);
    SetPoint set_pivot = (SetPoint)(0xd612e0u + delta);
    void **const segments = (void **)FIELD(layer, 0x210);
    const float stroke = 1.25f;
    /* The 32 native controls already rotate around a common center.
       Adjacent tangents overlap slightly to make a continuous outline. */
    Point scale = {(.2f * radius + .25f) / 6.f, stroke / 6.f};
    Point pivot = {3.f, radius / scale.y + 3.f};
    for (uint32_t i = 0; i < 32; ++i) {
        set_scale(segments[i], &scale);
        set_pivot(segments[i], &pivot);
    }
}

#ifdef SOLBREAKER_DLL
__asm__(
    ".text\n"
    ".intel_syntax noprefix\n"
    ".globl _sandbox_spread_ring\n"
    "_sandbox_spread_ring:\n"
    "sub esp, 8\n"
    "movss [esp], xmm2\n"
    "movss [esp+4], xmm1\n"
    "push esi\n"
    "call _spread_ring_layout\n"
    "add esp, 12\n"
    SB_JMP_INTEL(0x1cbb11a)
    ".att_syntax prefix\n"
);
#else
__asm__(
    ".pushsection .late_sandbox,\"ax\"\n"
    ".intel_syntax noprefix\n"
    ".globl sandbox_spread_ring\n"
    "sandbox_spread_ring:\n"
    /* The projection just produced the screen-space offset of a full
       world-space diameter in XMM2/XMM1. Keep the native reload styling. */
    "sub esp, 8\n"
    "movss [esp], xmm2\n"
    "movss [esp+4], xmm1\n"
    "push esi\n"
    "call spread_ring_layout\n"
    "add esp, 12\n"
    "jmp 0x1cbb11a\n"
    ".att_syntax prefix\n"
    ".popsection\n");
#endif

void THISCALL sandbox_move(void *logic, const uint32_t *shooter, const uint32_t *shot,
        const Vector *position, const Vector *aux, const Vector *velocity,
        const float *speed, const uint8_t *effect, const float *extra) {
    typedef void (THISCALL *Move)(void *, const uint32_t *, const uint32_t *, const Vector *,
                                  const Vector *, const Vector *, const float *, const uint8_t *, const float *);
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    if (s && s->thread == thread_id() && s->avatar == (uint32_t)logic
            && *shooter == FIELD(s->owner, 0x28)
            && (!s->temporal_end || *shot >= BRANCH_SHOT_BASE)) {
        if (s->shot != *shot) clear_view(s);
        s->shot = *shot;
        s->position = *position;
        s->velocity = *velocity;
        s->missile_tick = clock_ms(delta);
    }
    ((Move)(0x01735b90u + delta))(logic, shooter, shot, position, aux, velocity, speed, effect, extra);
}

void THISCALL sandbox_stop(void *logic, const uint32_t *shot, const Vector *position, const uint8_t *kind) {
    typedef void (THISCALL *Stop)(void *, const uint32_t *, const Vector *, const uint8_t *);
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    if (s && s->thread == thread_id() && s->avatar == (uint32_t)logic && s->shot == *shot) {
        s->shot = 0;
        clear_view(s);
    }
    ((Stop)(0x0173b980u + delta))(logic, shot, position, kind);
}

static CameraPose aim_missile_camera(Sandbox *s, uint32_t now) {
    Vector axis = normalized(s->velocity);
    float ahead = (float)(now-s->missile_tick)*.001f;
    if (ahead > .12f) ahead = .12f;
    Vector point = {s->position.x+s->velocity.x*ahead-axis.x*1.25f,
                    s->position.y+s->velocity.y*ahead-axis.y*1.25f+.38f,
                    s->position.z+s->velocity.z*ahead-axis.z*1.25f};
    if (!s->view_tick) {
        s->view = point;
    } else {
        float mix = (float)(now-s->view_tick)*.025f;
        if (mix > 1) mix = 1;
        s->view.x += mix*(point.x-s->view.x);
        s->view.y += mix*(point.y-s->view.y);
        s->view.z += mix*(point.z-s->view.z);
    }
    s->view_tick = now ? now : 1;
    Vector view = s->view, heading = s->heading;
    return (CameraPose){{view.x, view.z, view.y},
                        {view.x+heading.x, view.z+heading.z, view.y+heading.y}};
}

static uint32_t battle_camera(uint32_t delta, uint32_t scene) {
    uint32_t camera = FIELD(scene, 0x120);
    if (camera && (FIELD(camera, 0) == 0x037bb31cu+delta ||
                   FIELD(camera, 0) == 0x038bfb8cu+delta)) return camera;
    return 0;
}

/* The battle camera keeps the undistorted native angle at +0x32c.
 * Feed the adjusted angle to the native projection setter so world markers,
 * frustum culling and pointer projection all use the same camera. */
#ifdef SOLBREAKER_DLL
extern void sb_flight_hud_set_sniper(int sniper);
#endif
__attribute__((section(".late_sandbox"), noinline))
static void set_battle_fov(uint32_t delta, Sandbox *s, uint32_t camera, float stock) {
    typedef void (THISCALL *Set)(void *, float);
    float angle = stock;
#ifdef SOLBREAKER_DLL
    /* The zoom animation lags behind the actual switch by up to a second.
     * The native mode bit changes with the pose, even on consecutive frames. */
    sb_flight_hud_set_sniper(camera && (FIELD(camera, 0x320) == 0 ||
                             (!sb_flight_hud_is_jet() && stock < 40.f)));
#endif
    if (s && FIELD(camera, 0x320) != 0 && stock >= 40.f &&
            !__atomic_load_n(&s->active_view, __ATOMIC_RELAXED))
        angle += (float)s->fov - *(const float *)(camera+0x334);
    ((Set)(0x13546f0u + delta))((void *)camera, angle);
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_battle_fov(void *camera, float stock) {
    uint32_t delta = sandbox_delta();
    set_battle_fov(delta, state(delta, 0), (uint32_t)camera, stock);
}

__attribute__((section(".late_sandbox"), noinline))
static void refresh_battle_fov(uint32_t delta, Sandbox *s, uint32_t camera) {
    if (camera && FIELD(camera, 0) == 0x038bfb8cu+delta)
        set_battle_fov(delta, s, camera, *(const float *)(camera+0x32c));
}

static CameraPose swap_pose(uint32_t camera, CameraPose pose) {
    CameraPose *current = (CameraPose *)(camera+0x38);
    CameraPose previous = *current;
    *current = pose;
    FIELD(camera, 0x248) |= 1;
    return previous;
}

__attribute__((section(".late_sandbox"), noinline))
static float temporal_project(uint32_t delta, uint32_t camera, Vector p, Point *point, float far) {
    typedef const float *(THISCALL *ViewProj)(uint32_t, uint32_t);
    const float *m = ((ViewProj)(0xa80660u + delta))(camera, 0);
    float depth = p.x*m[3]+p.y*m[7]+p.z*m[11]+m[15];
    if (!(depth > .5f && depth < far)) return 0;
    float x = (p.x*m[0]+p.y*m[4]+p.z*m[8]+m[12])/depth;
    float y = (p.x*m[1]+p.y*m[5]+p.z*m[9]+m[13])/depth;
    if (!(x > -1.25f && x < 1.25f && y > -1.35f && y < 1.15f)) return 0;
    *point = (Point){.5f + .5f*x, .5f - .5f*y};
    return depth;
}

__attribute__((section(".late_sandbox"), noinline))
static void vote_number(uint32_t delta, void *label, unsigned number, int timer) {
    if (!label) return;
    NativeString text = {{0}, 0, 15};
    if (timer) {
        unsigned minutes = number / 60;
        if (minutes > 9) text.text[text.size++] = '0' + minutes / 10;
        text.text[text.size++] = '0' + minutes % 10;
        text.text[text.size++] = ':';
        number %= 60;
    }
    if (timer || number >= 10) text.text[text.size++] = '0' + number / 10;
    text.text[text.size++] = '0' + number % 10;
    ((void (THISCALL *)(void *, const NativeString *))(SB_SYM_UI_SET_TEXT + delta))(label, &text);
}

__attribute__((section(".late_sandbox"), noinline))
static void *hud_opacity(uint32_t delta, void *control) {
    if (!control) return 0;
    const char *type = "UIOpacityComponent";
    NativeString component_name = {{0}, 18, 18};
    __builtin_memcpy(component_name.text, &type, sizeof(type));
    typedef void *(THISCALL *Component)(void *, const NativeString *, uint32_t);
    void *opacity = ((Component)(0xd4c860u + delta))(control, &component_name, 0);
    return opacity && FIELD(opacity, 0) == 0x3803138u + delta ? opacity : 0;
}

#define DRAW_CODE __attribute__((section(".sense_effects"), noinline))
#define DRAW_INTRO 0x80000000u

DRAW_CODE static void sense_draw_message(uint32_t delta, const uint32_t *words,
                                         const uint32_t *values, unsigned count) {
    Sandbox *s = state(delta, 0);
    if (!s || s->thread != thread_id() || !words[2] || (s->token && words[2] != s->token))
        return;
    SenseDraw *draw = &s->draw;
    uint32_t now = clock_ms(delta);
    if (!words[3]) {
        if (draw->token == words[2] && draw->generation && !draw->closing) {
            draw->closing = 1;
            draw->fade_started = now;
        }
        return;
    }
    if (count != 6 || !values[0] || values[0] > 5000u) return;
    for (unsigned i = 1; i < count; ++i)
        if (!values[i] || values[i] > 255u) return;
    if (draw->token == words[2] && draw->generation == words[3]) {
        uint32_t deadline = now + values[0];
        if ((int32_t)(deadline - draw->deadline) < 0) draw->deadline = deadline;
        return;
    }
    uint32_t duration = words[3] & DRAW_INTRO ? 2800u : 5000u;
    uint32_t left = values[0] > duration ? duration : values[0];
    draw->token = words[2];
    draw->generation = words[3];
    draw->started = now - (duration - left);
    draw->deadline = now + left;
    draw->closing = 0;
    draw->pending = 1;
    for (unsigned i = 0; i < 5; ++i) draw->ids[i] = (uint8_t)values[i+1];
}

DRAW_CODE static void sense_draw_bind(uint32_t delta, SenseDraw *draw, void *root) {
    draw->control = find_control(root, "SolSenseDraw", delta);
    draw->visible = 0;
    draw->pending = 1;
    __builtin_memset(draw->cards, 0, sizeof(draw->cards));
    if (!draw->control) return;
    draw->opacity = hud_opacity(delta, draw->control);
    void *body = find_control(draw->control, "Body", delta);
    if (!body) {
        draw->control = 0;
        return;
    }
    draw->count = find_control(body, "Count", delta);
    draw->timer = find_control(body, "Count/Timer", delta);
    draw->passive_title = find_control(body, "Passives", delta);
    boss_visible(draw->control, 0, delta);
    for (unsigned i = 0; i < 5; ++i) {
        char path[] = "Card0";
        path[4] += i;
        DrawCard *card = &draw->cards[i];
        card->control = find_control(body, path, delta);
        if (card->control) {
            card->opacity = hud_opacity(delta, card->control);
            card->reel = i < 3 ? find_control(card->control, "Reel", delta) : card->control;
        }
    }
}

DRAW_CODE static void *draw_variant(uint32_t delta, void *root, unsigned ident, int fact) {
    if (!root || !ident) return 0;
    char name[11] = "Ability";
    unsigned n = 7;
    if (fact) {
        __builtin_memcpy(name, "Fact", 4);
        n = 4;
    }
    if (ident >= 100) name[n++] = '0' + ident/100;
    if (ident >= 10) name[n++] = '0' + ident/10%10;
    name[n++] = '0' + ident%10;
    name[n] = 0;
    return find_control(root, name, delta);
}

DRAW_CODE static void draw_set_opacity(uint32_t delta, void *opacity, float value) {
    if (opacity)
        ((void (THISCALL *)(void *, float))(0x1034c10u + delta))(opacity, value);
}

DRAW_CODE static void draw_set_icon_y(uint32_t delta, void *control, float y) {
    if (!control) return;
    Point position = {69.f, y};
    ((void (THISCALL *)(void *, const Point *))(0xd61370u + delta))(control, &position);
}

DRAW_CODE static void draw_icons(uint32_t delta, DrawCard *card, unsigned ident,
                                 unsigned previous, unsigned step) {
    if (card->shown == ident && card->step == step) return;
    boss_visible(card->icon, 0, delta);
    boss_visible(card->previous, 0, delta);
    card->icon = draw_variant(delta, card->reel, ident, 0);
    card->previous = previous == ident ? 0 : draw_variant(delta, card->reel, previous, 0);
    card->shown = ident;
    card->step = step;
    boss_visible(card->icon, 1, delta);
    boss_visible(card->previous, 1, delta);
}

DRAW_CODE static void draw_card(uint32_t delta, SenseDraw *draw, unsigned index,
                                unsigned age, unsigned intro) {
    DrawCard *card = &draw->cards[index];
    if (!card->reel) return;
    unsigned id = draw->ids[index];
    unsigned stop = intro ? 950u + 285u*index : 1670u + 365u*index;
    if (index >= 3) {
        if (age < stop) return;
        if (!card->shown) {
            draw_icons(delta, card, id, 0, UINT32_MAX);
            boss_visible(draw->passive_title, 1, delta);
            boss_visible(card->control, 1, delta);
        }
        unsigned settle = age - stop;
        if (settle <= 220u || card->step == UINT32_MAX) {
            draw_set_opacity(delta, card->opacity, settle >= 220u ? 1.f : (float)settle/220.f);
            if (settle >= 220u) card->step = 0;
        }
        return;
    }
    if (age >= stop) {
        if (card->step != UINT32_MAX) {
            draw_icons(delta, card, id, 0, UINT32_MAX);
            draw_set_icon_y(delta, card->icon, 12.f);
            card->fact = draw_variant(delta, card->control, id, 1);
            boss_visible(card->fact, 1, delta);
        }
        return;
    }

    // Reserve the last reel cell for the server's result. It moves to the
    // same center position used by the settled card.
    static const uint8_t previews[] = {44, 75, 43, 62, 21, 67, 25, 74, 46, 37, 24};
    float remaining = 1.f - (float)age/(float)stop;
    float travel = 13.f*(1.f-remaining*remaining);
    unsigned step = travel >= 12.f ? 12u : (unsigned)travel;
    unsigned n = (draw->generation + 3u*index + 5u*step) % sizeof(previews);
    unsigned previous = (n+sizeof(previews)-5u)%sizeof(previews);
    unsigned preview = previews[n] == id ? previews[(n+1u)%sizeof(previews)] : previews[n];
    unsigned old = previews[previous] == id ? previews[(previous+1u)%sizeof(previews)] : previews[previous];
    draw_icons(delta, card, step == 12u ? id : preview, step ? old : 0, step);
    float y = (1.f - (travel - (float)step))*78.f;
    draw_set_icon_y(delta, card->icon, 12.f + y);
    draw_set_icon_y(delta, card->previous, y - 66.f);
}

DRAW_CODE static void sense_draw_hud(uint32_t delta, Sandbox *s, uint32_t now) {
    SenseDraw *draw = &s->draw;
    if (!draw->control) return;
    unsigned alive = s->token && draw->token == s->token && draw->generation;
    int32_t left = (int32_t)(draw->deadline - now);
    if (!alive || left <= 0 || (draw->closing && now - draw->fade_started >= 190u)) {
        if (draw->visible) boss_visible(draw->control, 0, delta);
        draw->visible = 0;
        return;
    }
    unsigned intro = !!(draw->generation & DRAW_INTRO);
    if (draw->pending) {
        draw->pending = 0;
        draw->seconds = UINT32_MAX;
        boss_visible(draw->count, !intro, delta);
        boss_visible(draw->passive_title, 0, delta);
        for (unsigned i = 0; i < 5; ++i) {
            DrawCard *card = &draw->cards[i];
            boss_visible(card->icon, 0, delta);
            boss_visible(card->previous, 0, delta);
            boss_visible(card->fact, 0, delta);
            card->icon = card->previous = card->fact = 0;
            card->shown = card->step = 0;
            boss_visible(card->control, i < 3, delta);
        }
    }

    uint32_t age = now - draw->started;
    float in = age < 300u ? 1.f - (float)age/300.f : 0.f;
    float out = left < 220 ? (float)left/220.f : 1.f;
    if (draw->closing) {
        float closing = 1.f - (float)(now - draw->fade_started)/190.f;
        if (closing < out) out = closing;
    }
    draw_set_opacity(delta, draw->opacity, (1.f - in*in*in)*out*out);
    if (!draw->visible) {
        boss_visible(draw->control, 1, delta);
        draw->visible = 1;
    }
    unsigned seconds = ((unsigned)left + 999u) / 1000u;
    if (!intro && seconds != draw->seconds) {
        vote_number(delta, draw->timer, seconds, 1);
        draw->seconds = seconds;
    }
    for (unsigned i = 0; i < 5; ++i) draw_card(delta, draw, i, age, intro);
}

__attribute__((section(".late_sandbox"), noinline))
static void lobby_vote_hud(uint32_t delta, Sandbox *s, uint32_t camera, uint32_t now) {
    LobbyVote *vote = &s->vote;
    void *screen = s->battle_controls_root;
    if (screen != vote->equipment_root) {
        vote->equipment_root = screen;
        vote->equipment_retry = 0;
        vote->equipment_opacity[0] = vote->equipment_opacity[1] = 0;
        vote->hidden = 2;
    }
    if (screen && vote->active && (!vote->equipment_opacity[0] || !vote->equipment_opacity[1])
            && (int32_t)(now - vote->equipment_retry) >= 0) {
        vote->equipment_retry = now + 250;
        vote->equipment_opacity[0] = hud_opacity(delta, find_control(screen, "**/Ammo", delta));
        vote->equipment_opacity[1] = hud_opacity(delta, find_control(screen, "**/ConsumablesPanel", delta));
        vote->hidden = 2;
    }
    if (screen && vote->hidden != vote->active) {
        for (unsigned i = 0; i < 2; i++)
            if (vote->equipment_opacity[i])
                ((void (THISCALL *)(void *, float))(0x1034c10u + delta))(vote->equipment_opacity[i],
                                                                        vote->active ? 0.f : 1.f);
        vote->hidden = vote->active;
    }
    if (!vote->control || (!vote->active && !vote->visible)) return;
    if (vote->active != vote->visible) {
        boss_visible(vote->control, vote->active, delta);
        vote->visible = vote->active;
    }
    if (!vote->active) return;
    int32_t left = (int32_t)(vote->deadline - now);
    unsigned seconds = left > 0 ? ((unsigned)left + 999u) / 1000u : 0;
    if (seconds != vote->seconds) {
        vote_number(delta, vote->timer, seconds, 1);
        vote->seconds = seconds;
    }
    Rect bounds;
    ((Rect *(THISCALL *)(void *, Rect *))(0xd4bd20u + delta))(vote->control, &bounds);
    for (unsigned i = 0; i < 3; i++) {
        VotePad *pad = &vote->pads[i];
        if (!pad->control) continue;
        if (vote->previous_selection != vote->selected) {
            boss_visible(pad->winner, vote->selected == i + 1, delta);
            boss_visible(pad->caption, vote->selected != i + 1, delta);
        }
        unsigned id = pad->choice & 0xffu;
        if ((pad->shown & 0xffu) != id) {
            boss_visible(pad->map, 0, delta);
            char path[7] = "Map";
            unsigned pos = 3;
            if (id >= 100) path[pos++] = '0' + id / 100;
            if (id >= 10) path[pos++] = '0' + id / 10 % 10;
            path[pos] = '0' + id % 10;
            pad->map = find_control(pad->control, path, delta);
            boss_visible(pad->map, 1, delta);
        }
        if (pad->shown != pad->choice) vote_number(delta, pad->count, pad->choice >> 16, 0);
        pad->shown = pad->choice;
        Point screen;
        Vector anchor = {(float)((int)i - 1) * 24.f, 35.f, 5.f};
        float depth = camera ? temporal_project(delta, camera, anchor, &screen, 260.f) : 0.f;
        unsigned visible = !!depth && !!pad->map;
        if (visible) {
            typedef void (THISCALL *SetPoint)(void *, const Point *);
            screen = (Point){screen.x * bounds.width, screen.y * bounds.height};
            ((SetPoint)(0xd61370u + delta))(pad->control, &screen);
            float scale = 48.f / depth;
            if (scale > 1.18f) scale = 1.18f;
            if (scale < .46f) scale = .46f;
            Point size = {scale, scale};
            ((SetPoint)(0xd616f0u + delta))(pad->control, &size);
        }
        if (visible != pad->visible) {
            boss_visible(pad->control, visible, delta);
            pad->visible = visible;
        }
    }
    vote->previous_selection = vote->selected;
}

__attribute__((section(".late_sandbox"), noinline))
static void supplier_pulses(uint32_t delta, Sandbox *s, uint32_t camera, uint32_t now) {
    if (!s->supply_pulse_activity || !s->battle_controls_root || !camera) return;
    s->supply_pulse_activity = 0;
    typedef Rect *(THISCALL *GetRect)(void *, Rect *);
    typedef void (THISCALL *SetPoint)(void *, const Point *);
    typedef void (THISCALL *SetFloat)(void *, float);
    Rect bounds;
    ((GetRect)(0xd4bd20u + delta))(s->battle_controls_root, &bounds);
    for (unsigned i = 0; i < SUPPLY_PULSES; ++i) {
        SupplyPulse *pulse = &s->supply_pulses[i];
        if (!pulse->control) continue;
        unsigned age = now - pulse->started;
        if (!pulse->started || age >= 1100) {
            pulse->started = 0;
            if (*(uint8_t *)((uintptr_t)pulse->control + 0x4c) & 2u)
                ((void (THISCALL *)(void *, uint32_t))(0xd66ee0u + delta))(pulse->control, 0);
            continue;
        }
        s->supply_pulse_activity = 1;
        Point point;
        Vector origin = pulse->position;
        origin.z += age * .0008f;
        float depth = temporal_project(delta, camera, origin, &point, 180.f);
        if (depth) {
            point = (Point){point.x * bounds.width, point.y * bounds.height};
            ((SetPoint)(0xd61370u + delta))(pulse->control, &point);
            if (pulse->opacity) {
                static const float fade = 1.f / 420.f;
                float strength = age < 140 ? (float)age / 140.f :
                                 age < 680 ? 1.f : (1100u - age) * fade;
                ((SetFloat)(0x1034c10u + delta))(pulse->opacity, strength);
            }
        }
        ((void (THISCALL *)(void *, uint32_t))(0xd66ee0u + delta))(pulse->control, !!depth);
    }
}

__attribute__((section(".late_sandbox"), noinline))
static void supplier_team_hud(uint32_t delta, Sandbox *s, uint32_t camera, unsigned now) {
    if (!s->battle_controls_root || (!s->supplier_count && !s->supplier_drawn)) return;
    typedef Rect *(THISCALL *GetRect)(void *, Rect *);
    typedef void (THISCALL *SetPoint)(void *, const Point *);
    typedef void (THISCALL *Visible)(void *, uint32_t);
    unsigned count = camera && s->battle_layer && now-s->supplier_time < 500
        ? s->supplier_count : 0;
    typedef void *(THISCALL *VehicleUI)(uint32_t, uint32_t);
    Rect bounds;
    ((GetRect)(0xd4bd20u + delta))(s->battle_controls_root, &bounds);
    unsigned limit = count > s->supplier_drawn ? count : s->supplier_drawn;
    for (unsigned i = 0; i < limit; ++i) {
        void *control = s->supplier_controls[i];
        if (!control) continue;
        Point point;
        /* VehicleUIObject owns the scene entity used by the stock overhead marker. */
        void *vehicle = i < count
            ? ((VehicleUI)(0x1c986b0u + delta))(s->battle_layer, s->supplier_entities[i]) : 0;
        uint32_t entity = vehicle ? FIELD(vehicle, 0x90) : 0;
        uint32_t transform = entity ? FIELD(entity, 0x3c) : 0;
        float depth = 0;
        if (transform) {
            Vector p = *(const Vector *)(transform+0x38);
#ifdef SOLBREAKER_DLL
            if (!(p.x <= -2048.f && p.y <= -2048.f))
#else
            if (p.x != -4096.f || p.y != -4096.f)
#endif
                depth = temporal_project(delta, camera, p, &point, 540.f);
        }
        if (depth) {
            /* The native tier rises farther above the anchor as the tank approaches. */
            float lift = 82.f + 800.f / (depth + 8.f);
            point = (Point){point.x*bounds.width, point.y*bounds.height-lift};
            ((SetPoint)(0xd61370u + delta))(control, &point);
        }
        ((Visible)(0xd66ee0u + delta))(control, !!depth);
    }
    s->supplier_drawn = count;
}

/* The clock faces the camera and scales with its distance from the viewer. */
__attribute__((section(".late_sandbox"), noinline))
static void temporal_clock(uint32_t delta, Sandbox *s, uint32_t camera, uint32_t now) {
    if (!s->peer_clock || !s->peer_started) return;
    typedef void (THISCALL *Visible)(void *, uint32_t);
    Visible visible = (Visible)(0xd66ee0u + delta);
    if (s->peer_merge && now-s->peer_merge >= 420u) {
        visible(s->peer_clock, 0);
        s->peer_started = 0;
        return;
    }
    Point point;
    float depth = temporal_project(delta, camera, s->peer_origin, &point, 260.f);
    if (!depth) {
        visible(s->peer_clock, 0);
        return;
    }
    typedef Rect *(THISCALL *GetRect)(void *, Rect *);
    Rect bounds;
    ((GetRect)(0xd4bd20u + delta))(s->peer_root, &bounds);
    point.x *= bounds.width;
    point.y *= bounds.height;
    uint32_t elapsed = now-s->peer_started;
    float entrance = elapsed < 280u ? 1.f-(float)elapsed/280.f : 0.f;
    float reveal = 1.f-entrance*entrance*entrance;
    float cycle = (float)(elapsed % 2600u)/1300.f-1.f;
    float opacity = reveal*(.95f+.05f*cycle*cycle);
    float shrink = 1.f;
    if (s->peer_merge) {
        float remaining = 1.f-(float)(now-s->peer_merge)/420.f;
        opacity *= remaining*remaining;
        shrink = .55f+.45f*remaining;
    }
    float scale = .037f*bounds.width/depth;
    if (scale < .155f) scale = .155f;
    if (scale > .65f) scale = .65f;
    Point scaling = {scale*(.91f+.09f*reveal), scale*shrink*(.48f+.52f*reveal)};
    typedef void (THISCALL *SetPoint)(void *, const Point *);
    typedef void (THISCALL *SetFloat)(void *, float);
    ((SetPoint)(0xd61370u + delta))(s->peer_clock, &point);
    ((SetPoint)(0xd616f0u + delta))(s->peer_clock, &scaling);
    if (s->peer_opacity) ((SetFloat)(0x1034c10u + delta))(s->peer_opacity, opacity);
    /* The branch can wait for a safe hull placement after the timer ends. */
    float travel = elapsed < s->peer_duration ? (float)elapsed/s->peer_duration : 1.f;
    SetFloat angle = (SetFloat)(0xd5f2e0u + delta);
    if (s->peer_hand) angle(s->peer_hand, .890118f+6.2831853f*travel);
    if (s->peer_hour) angle(s->peer_hour, -1.012291f+.5235988f*travel);
    visible(s->peer_clock, 1);
}

/* MarkerSystem already hides the control when this predicate is false.
 * The client's world transform uses XY for the ground plane. A parked
 * enemy copy (battle.chameleon_pose) has both coordinates set to -4096. */
__attribute__((section(".late_sandbox"), noinline))
uint8_t THISCALL sandbox_marker_visible(void *marker) {
    if (!*(const uint8_t *)((uintptr_t)marker + 0x1d)) return 0;
    uint32_t entity = FIELD(marker, 8);
    uint32_t transform = entity ? FIELD(entity, 0x3c) : 0;
    if (!transform) return 1;
    const Vector *position = (const Vector *)(transform + 0x38);
#ifdef SOLBREAKER_DLL
    return !(position->x <= -2048.f && position->y <= -2048.f);
#else
    return position->x != -4096.f || position->y != -4096.f;
#endif
}

/* MarkerSystem projects the world positions during the scene update, before
 * the draw hook runs. Use the same pose in both passes. */
void THISCALL sandbox_project_markers(void *system, float elapsed) {
    typedef void (THISCALL *Update)(void *, float);
    uint32_t delta = sandbox_delta();
    Update update = (Update)(0x8231e0u + delta);
    Sandbox *s = state(delta, 0);
    uint32_t scene = FIELD(system, 0x28);
    uint32_t camera = 0;
    if (s && s->thread == thread_id() && scene && scene == s->scene)
        camera = battle_camera(delta, scene);
    refresh_battle_fov(delta, s, camera);
#ifdef SOLBREAKER_DLL
    if (camera && sb_flight_hud_in_seeker()) {
        extern void sb_flight_hud_track(float x, float y);
        Point screen;
        if (s->jet_has_target && temporal_project(delta, camera, s->jet_target, &screen, 1100.f))
            sb_flight_hud_track(screen.x, screen.y);
        else
            sb_flight_hud_track(-1.f, -1.f);
    }
#endif
    if (!camera || !__atomic_load_n(&s->active_view, __ATOMIC_RELAXED)) {
        update(system, elapsed);
        return;
    }
    s->marker_pose = aim_missile_camera(s, clock_ms(delta));
    s->marker_pose_ready = 1;
    CameraPose previous = swap_pose(camera, s->marker_pose);
    update(system, elapsed);
    swap_pose(camera, previous);
}

/* The replay camera toggle (C) cycles three HUD states:
 *   0: full HUD
 *   1: markers/nicknames only (HUD hidden, markers kept visible)
 *   2: clean screen (original Blitz behaviour — HUD and markers both hidden)
 */
void THISCALL sandbox_keep_replay_markers(void *controller, uint32_t hud_visible, uint32_t replay) {
    uint32_t delta = sandbox_delta();
    typedef void (THISCALL *SetHud)(void *, uint32_t, uint32_t);
    typedef void (THISCALL *SetVisible)(void *, uint32_t);
    if (!replay) {
        ((SetHud)(0x1678e80u + delta))(controller, hud_visible, replay);
        return;
    }
    Sandbox *s = state(delta, 0);
    uint8_t arg = hud_visible ? 1u : 0u;
    uint8_t mode = arg ? 0u : 1u;
    if (s) {
        if (!s->replay_hud_seen) {
            s->replay_hud_seen = 1u;
            s->replay_hud_last = arg;
            s->replay_hud_mode = arg ? 0u : 1u;
        } else if (arg != s->replay_hud_last) {
            s->replay_hud_last = arg;
            s->replay_hud_mode = (uint8_t)((s->replay_hud_mode + 1u) % 3u);
        }
        mode = s->replay_hud_mode;
    }
    ((SetHud)(0x1678e80u + delta))(controller, mode == 0u ? 1u : 0u, replay);
    if (mode == 0u) return;
    uint32_t context = FIELD(controller, 0x150);
    uint32_t layers = FIELD(context, 0x38);
    void *markers = (void *)FIELD(layers, 0x5c);
    if (markers && FIELD(markers, 0) == 0x38bfd78u + delta)
        ((SetVisible)(0xd66ee0u + delta))(markers, mode == 1u ? 1u : 0u);
}

static void sample_camera_blur(Sandbox *s, uint32_t camera, uint32_t now) {
    const Vector position = *(Vector *)(camera+0x38);
    const Vector target = *(Vector *)(camera+0x44);
    Vector direction = normalized((Vector){target.x-position.x, target.y-position.y,
                                           target.z-position.z});
    uint32_t elapsed = now-s->blur_tick;
    s->blur_offset[0] = s->blur_offset[1] = 0;
    if (s->blur_camera == camera && s->blur_tick && elapsed && elapsed < 100) {
        Vector previous = s->blur_direction;
        float horizontal = root(direction.x*direction.x + direction.y*direction.y);
        float agreement = previous.x*direction.x + previous.y*direction.y + previous.z*direction.z;
        if (horizontal > .1f && agreement > .94f) {
            float yaw = (previous.x*direction.y-previous.y*direction.x)/horizontal;
            float pitch = previous.z-direction.z;
            float exposure = 18.f/(float)elapsed;
            s->blur_offset[0] = limit(yaw*exposure*.75f, .045f) * (s->blur_percent*.0005f);
            s->blur_offset[1] = limit(pitch*exposure, .045f) * (s->blur_percent*.0005f);
        }
    }
    s->blur_camera = camera;
    s->blur_direction = direction;
    s->blur_tick = now;
}

__attribute__((section(".late_sandbox"), noinline))
static void sample_temporal_glitch(uint32_t delta, Sandbox *s, uint32_t camera, uint32_t now) {
    s->temporal_glitch[2] = 0;
    uint32_t elapsed = now-s->temporal_transition_tick;
    uint32_t duration = s->temporal_returning ? 230u : 180u;
    if (!s->temporal_transition_tick || !camera || elapsed >= duration) return;
    Point point;
    float depth = temporal_project(delta, camera, s->temporal_transition_position, &point, 260.f);
    if (!depth) return;
    float radius = 2.5f/depth;
    if (radius > .19f) radius = .19f;
    s->temporal_glitch[0] = point.x;
    s->temporal_glitch[1] = point.y;
    s->temporal_glitch[2] = radius;
    float progress = (float)elapsed/duration + .001f;
    s->temporal_glitch[3] = s->temporal_returning ? -progress : progress;
}

/* UISceneSystem selects the material that composites the scene before the HUD. */
__attribute__((section(".late_sandbox"), noinline))
void *sandbox_blur_material(int alpha, int upscale, int grading) {
    typedef void *(*Select)(int, int, int);
    typedef void (THISCALL *Intern)(uint32_t *, const char *);
    typedef void (THISCALL *Property)(void *, const uint32_t *, const float *, int, int, int);
    uint32_t delta = sandbox_delta();
    void *material = ((Select)(0xa89f90u + delta))(alpha, upscale, grading);
    Sandbox *s = state(delta, 0);
    if (material && s && s->thread == thread_id()) {
        float offset[4] = {0};
        uint32_t now = clock_ms(delta);
        if (s->blur_percent && s->blur_scene && s->blur_scene == s->scene &&
                now-s->blur_tick < 100) {
            offset[0] = s->blur_offset[0];
            offset[1] = s->blur_offset[1];
        }
        if (s->temporal_end) {
            float p = (float)(now-s->temporal_started)/260.f;
            if (p > 1.f) p = 1.f;
            offset[2] = .70f * (1.f-(1.f-p)*(1.f-p)*(1.f-p));
            offset[3] = .20f + .48f*(1.f-p)*(1.f-p);
        } else if (s->temporal_merge && now-s->temporal_merge < 420u) {
            float p = 1.f-(float)(now-s->temporal_merge)/420.f;
            offset[2] = .70f*p*p;
            offset[3] = .72f*p*p;
        }
        uint32_t property;
        ((Intern)(0x9343e0u + delta))(&property, "solbreakerCameraBlur");
        ((Property)(0xd091a0u + delta))(material, &property, offset, 3, 1, 0);
        s->blur_scene = 0;
    }
    return material;
}

/* Project into the sampled UV rectangle, which can use only part of the texture. */
__attribute__((section(".late_sandbox"), noinline))
static void apply_temporal_glitch(void *material, const Rect *uv, uint32_t delta) {
    Sandbox *s = state(delta, 0);
    if (!material || !s || s->thread != thread_id()) return;
    float radius = s->temporal_glitch[2];
    if (radius && !s->temporal_glitch_property) {
        typedef void (THISCALL *Intern)(uint32_t *, const char *);
        ((Intern)(0x9343e0u + delta))(&s->temporal_glitch_property, "solbreakerTemporalGlitch");
    }
    if (s->temporal_glitch_property) {
        float effect[4] = {
            uv->x + uv->width*s->temporal_glitch[0],
            uv->y + uv->height*s->temporal_glitch[1],
            radius*uv->width, s->temporal_glitch[3],
        };
        typedef void (THISCALL *Property)(void *, const uint32_t *, const float *, int, int, int);
        ((Property)(0xd091a0u + delta))(material, &s->temporal_glitch_property, effect, 3, 1, 0);
        s->temporal_glitch[2] = 0;
    }
}

typedef void (THISCALL *SceneBlit)(void *, void *, void *, const void *, const Rect *, const Rect *);

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_scene_blit(void *draw, void *texture, void *material, const void *color,
                               const Rect *destination, const Rect *uv) {
    uint32_t delta = sandbox_delta();
    apply_temporal_glitch(material, uv, delta);
    ((SceneBlit)(0xa71d10u + delta))(draw, texture, material, color, destination, uv);
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_scene_graded_blit(void *draw, void *texture, void *material, const void *color,
                                      const Rect *destination, const Rect *uv) {
    uint32_t delta = sandbox_delta();
    apply_temporal_glitch(material, uv, delta);
    ((SceneBlit)(0xa70230u + delta))(draw, texture, material, color, destination, uv);
}

void THISCALL sandbox_draw(void *scene) {
    typedef void (THISCALL *Draw)(void *);
    uint32_t delta = sandbox_delta();
    Draw draw = (Draw)(0x00c81940u + delta);
    Sandbox *s = state(delta, 0);
    if (s && (s->temporal_end || s->temporal_gain) && s->thread == thread_id()) {
        uint32_t now = clock_ms(delta);
        temporal_audio_update(delta, s, now);
        temporal_update_hud(delta, s, now);
    }
    if (s && s->autocannon_active && s->autocannon_hud && s->thread == thread_id())
        autocannon_hud_frame(delta, s, clock_ms(delta));
    if (s && s->magazine_hud && s->magazine_status > 0x1ffu && s->thread == thread_id()) {
        uint32_t now = clock_ms(delta);
        if (!s->magazine_stock || now - s->magazine_checked >= 250u) magazine_hud(delta, s, now);
    }
    if (s && s->salvo_duration && s->salvo_arc && s->thread == thread_id()) {
        uint32_t now = clock_ms(delta);
        uint32_t elapsed = now - s->salvo_start;
        float pct = elapsed >= s->salvo_duration ? 100.0f : (float)elapsed * 100.0f / (float)s->salvo_duration;
        salvo_sound_progress(delta, s, pct);
        if (!s->salvo_fx_fired && s->salvo_duration > 1050u && elapsed + 1050u >= s->salvo_duration) {
            s->salvo_fx_fired = 1;
            /* Match WoT PC gun_rld_dual_charge_FX action 239296037: 1000ms linear fade-out on 01
             * as 05 (1.0s surge) starts and builds to its 0.8-1.0s climax. */
            if (s->salvo_playing) {
                typedef void (*StopPlaying)(uint32_t, int32_t, uint32_t);
                ((StopPlaying)(0x26641e0u + delta))(s->salvo_playing, 1000, 4);
                s->salvo_playing = 0;
            }
            s->salvo_fx_playing = salvo_sound_cue(delta, 0x852434c6u); /* salvo_charge_fx (05) */
        }
        uint32_t lit = elapsed >= s->salvo_duration ? 55u : (elapsed * 55u) / s->salvo_duration + 1u;
        if (lit > 55u) lit = 55u;
        if (lit != s->salvo_lit) {
            s->salvo_lit = lit;
            for (unsigned i = 0; i < 55u; ++i)
                if (s->salvo_steps[i]) boss_visible(s->salvo_steps[i], i < lit, delta);
        }
    }
    if (s && s->owner && s->thread == thread_id()
            && (s->role_state || s->swap_token || s->picker.menu || s->quick.root))
        boss_picker_update(delta, s);
    if (!s || s->thread != thread_id() || s->scene != (uint32_t)scene) {
        draw(scene);
        return;
    }
    if (s->peer_hidden_entity) temporal_roster(delta, s, s->peer_hidden_entity);
    uint32_t camera = battle_camera(delta, (uint32_t)scene);
    refresh_battle_fov(delta, s, camera);
    int missile_view = camera && __atomic_load_n(&s->active_view, __ATOMIC_RELAXED);
    CameraPose previous;
    if (missile_view) {
        CameraPose pose = s->marker_pose_ready ? s->marker_pose : aim_missile_camera(s, clock_ms(delta));
        previous = swap_pose(camera, pose);
        s->marker_pose_ready = 0;
    }
    if (camera && s->blur_percent) {
        sample_camera_blur(s, camera, clock_ms(delta));
        s->blur_scene = (uint32_t)scene;
    }
    uint32_t now = clock_ms(delta);
#ifdef SOLBREAKER_DLL
    int cutscene_view = 0;
    if (s->cutscene_end && (int32_t)(now - s->cutscene_end) < 0) {
        uint32_t total = s->cutscene_end - s->cutscene_start;
        float t = total ? (float)(now - s->cutscene_start) / (float)total : 1.f;
        if (t < 0.f) t = 0.f; else if (t > 1.f) t = 1.f;
        float lb = t < 0.06f ? t / 0.06f : (t > 0.92f ? (1.f - t) / 0.08f : 1.f);
        /* Speedlines during accelerating flash-step rush (t = 0.16..0.58) */
        float rush = (t > 0.16f && t < 0.58f) ? 1.f : 0.f;
        /* Impact flash on final rear mega-slap at t = 2.45/3.55 = 0.69 */
        float flash = (t >= 0.69f && t <= 0.75f) ? (1.f - (t - 0.69f) / 0.06f) : 0.f;
        sb_shader_pack_set_cutscene(lb, rush, flash);
        if (camera && !missile_view) {
            Vector tgt = s->cutscene_target;
            float lx, lz;
            __asm__ volatile ("fsincos" : "=t"(lz), "=u"(lx) : "0"(s->cutscene_launch_yaw));
            float rx = -lz, rz = lx;
            float shake_s, shake_c;
            float shake_amp = 0.f;
            float fov_punch = 0.f;
            /* Hit pulses at t = 0.00, 0.20, 0.32, 0.42, 0.51 and big hit at 0.69 */
            if (t >= 0.69f && t <= 0.80f) {
                shake_amp = 0.65f * (1.f - (t - 0.69f) / 0.11f);
            } else if (t <= 0.05f || (t >= 0.19f && t <= 0.24f) || (t >= 0.31f && t <= 0.36f)
                       || (t >= 0.41f && t <= 0.46f) || (t >= 0.50f && t <= 0.55f)) {
                shake_amp = 0.30f;
                fov_punch = -6.0f;
            }
            __asm__ volatile ("fsincos" : "=t"(shake_c), "=u"(shake_s) : "0"(t * 175.f));
            Vector cam, look;
            float desired_fov = 66.f + fov_punch;
            if (t < 0.58f) {
                /* Phases 1-2: accelerating dynamic orbit around the action with hit punches */
                float p = t / 0.58f;
                float accel_p = p * p * 0.55f + p * 0.45f;
                float angle = 0.35f + accel_p * 2.55f;
                float sa, ca;
                __asm__ volatile ("fsincos" : "=t"(ca), "=u"(sa) : "0"(angle));
                float dist = t < 0.16f ? (8.6f + (t / 0.16f) * 2.4f) : (11.2f - accel_p * 1.6f);
                float height = t < 0.16f ? 1.95f : (3.4f + sa * 0.7f);
                float dir_x = rx * ca + lx * sa;
                float dir_z = rz * ca + lz * sa;
                cam = (Vector){
                    tgt.x + dir_x * dist + rx * (shake_s * shake_amp),
                    tgt.y + height + shake_c * (shake_amp * 0.6f),
                    tgt.z + dir_z * dist + rz * (shake_s * shake_amp),
                };
                look = (Vector){tgt.x, tgt.y + 1.35f, tgt.z};
            } else if (t < 0.69f) {
                /* Phase 3: dramatic quiet zoom-in behind attacker ("nothing personnel...") */
                float zp = (t - 0.58f) / 0.11f;
                float ease = zp * zp * (3.f - 2.f * zp);
                desired_fov = 66.f - ease * 22.f; /* 66 -> 44 deg zoom */
                float dist = 10.6f - ease * 1.8f;
                cam = (Vector){
                    tgt.x - lx * dist + rx * (2.6f - ease * 0.7f),
                    tgt.y + 1.75f + ease * 0.25f,
                    tgt.z - lz * dist + rz * (2.6f - ease * 0.7f),
                };
                look = (Vector){tgt.x, tgt.y + 1.40f, tgt.z};
            } else {
                /* Phase 4: explosive FOV pop (44 -> 82 deg) + track victim flying into the sky! */
                float air_t = (t - 0.69f) * ((float)total * 0.001f);
                float pop = air_t < 0.14f ? (air_t / 0.14f) : 1.f;
                desired_fov = 44.f + pop * 38.f;
                cam = (Vector){
                    tgt.x - lx * (9.2f + air_t * 2.0f) + rx * (2.4f + shake_s * shake_amp),
                    tgt.y + 1.85f + air_t * 0.6f + shake_c * (shake_amp * 0.65f),
                    tgt.z - lz * (9.2f + air_t * 2.0f) + rz * (2.4f + shake_s * shake_amp),
                };
                look = (Vector){
                    tgt.x + lx * (46.f * air_t),
                    tgt.y + 1.45f + 27.f * air_t - 4.9f * air_t * air_t,
                    tgt.z + lz * (46.f * air_t),
                };
            }
            if (FIELD(camera, 0) == 0x038bfb8cu + delta) {
                typedef void (THISCALL *SetFov)(void *, float);
                ((SetFov)(0x013546f0u + delta))((void *)camera, desired_fov);
            }
            CameraPose cpose = {{cam.x, cam.z, cam.y}, {look.x, look.z, look.y}};
            previous = swap_pose(camera, cpose);
            cutscene_view = 1;
        }
    } else if (s->cutscene_end) {
        s->cutscene_end = 0;
        sb_shader_pack_set_cutscene(0.f, 0.f, 0.f);
    }
#endif
    sample_temporal_glitch(delta, s, camera, now);
    if (camera && s->peer_started) temporal_clock(delta, s, camera, now);
    supplier_pulses(delta, s, camera, now);
    supplier_team_hud(delta, s, camera, now);
    if (camera) {
        sense_attachment_draw(delta, s, now);
        sense_vfx_frame(delta, s, now);
    }
    sense_audio_frame(delta, s, now);
    lobby_vote_hud(delta, s, camera, now);
    sense_draw_hud(delta, s, now);
    draw(scene);
#ifdef SOLBREAKER_DLL
    if (missile_view || cutscene_view) swap_pose(camera, previous);
#else
    if (missile_view) swap_pose(camera, previous);
#endif
}

void sandbox_mouse(uint32_t delta, int32_t x, int32_t y) {
    Sandbox *s = state(delta, 0);
#ifdef SOLBREAKER_DLL
    if (s && (x || y) && sb_flight_hud_is_jet()) {
        __atomic_store_n(&s->jet_mouse_tick, clock_ms(delta), __ATOMIC_RELAXED);
        __atomic_fetch_add(&s->jet_mouse_y, y, __ATOMIC_RELAXED);
    }
#endif
    if (s && __atomic_load_n(&s->active_view, __ATOMIC_RELAXED)) {
        __atomic_fetch_add(&s->mouse_x, x, __ATOMIC_RELAXED);
        __atomic_fetch_add(&s->mouse_y, y, __ATOMIC_RELAXED);
    }
}

__attribute__((section(".boss_exit")))
void THISCALL sandbox_boss_menu_open(void *menu, uint32_t action) {
    typedef void *(THISCALL *Get)(void *);
    typedef void (THISCALL *Open)(void *, uint32_t);
    typedef void (THISCALL *ShowExit)(void *);
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    if (s && s->thread == thread_id()) quick_targets_close(delta, s, 0);
    void *context = (void *)FIELD(menu, 0x164);
    void *logic = context ? ((Get)FIELD(FIELD(context, 0), 0xa0))(context) : 0;
    void *avatar = logic && FIELD(logic, 0) == 0x03870b5cu + delta
                   ? ((Get)FIELD(FIELD(logic, 0), 4))(logic) : 0;
    /* Restore the stock Leave button for local modes, including Training
     * (Proving Ground and the voting lobby) and virtual (Sense FFA). */
    if (avatar) {
        uint8_t mode = *(const uint8_t *)((uintptr_t)avatar + 0xd9);
        if (mode == 1 || mode == 2 || mode == 8 || mode == 21 || mode == 23 || mode == 24 || mode == 27 || mode == 42)
            ((ShowExit)(0x01656770u + delta))(menu);
    }
    boss_respawn_menu(menu, delta);
    ((Open)(0x019efbc0u + delta))(menu, action);
}

#ifdef SOLBREAKER_DLL
uint32_t sandbox_delta(void) {
    return g_sb_game_delta;
}
__asm__(
    ".text\n"
    ".intel_syntax noprefix\n"
    ".globl _sandbox_mouse_hook\n"
    "_sandbox_mouse_hook:\n"
    "push ecx\n"
    "push dword ptr [ebp+12]\n"
    "push dword ptr [ebp+8]\n"
    "push dword ptr [_g_sb_game_delta]\n"
    "call _sandbox_mouse\n"
    "add esp, 12\n"
    "pop ecx\n"
    SB_JMP_INTEL(0xabeb00)
    ".att_syntax prefix\n");
#else
__asm__(
    ".intel_syntax noprefix\n"
    ".globl sandbox_delta\n"
    "sandbox_delta:\n"
    "call .Lsandbox_pc\n"
    ".Lsandbox_pc: pop eax\n"
    "sub eax, offset .Lsandbox_pc\n"
    "ret\n"
    ".globl sandbox_mouse_hook\n"
    "sandbox_mouse_hook:\n"
    "push ecx\n"
    "push dword ptr [ebp+12]\n"
    "push dword ptr [ebp+8]\n"
    "call sandbox_delta\n"
    "push eax\n"
    "call sandbox_mouse\n"
    "add esp, 12\n"
    "pop ecx\n"
    "jmp 0xabeb00\n"
    ".att_syntax prefix\n");
#endif

/* Keep the wire options outside the editable description. The view's stock
 * setter receives the canonical room comment before it fills the text field. */
static int room_prefix(const char *value, const char *prefix) {
    while (*prefix && *value == *prefix) { ++value; ++prefix; }
    return !*prefix;
}

static const char *room_text(const NativeString *value) {
    return value->capacity < 16 ? value->text : *(const char * const *)value->text;
}

static void room_parameter(void *view, const char *name, int value) {
    extern void bs_set_int(void *view, const char *name, int32_t value);
    bs_set_int(view, name, (int32_t)value);
}

typedef struct { int mode, lives, minutes, bots1, bots2, ammo, large_teams, difficulty; } RoomOptions;

static const char *room_parse_options(const NativeString *value, RoomOptions *settings) {
    const char *text = setup_read_room_tag(room_text(value), 0);
    int mode = *text ? 1 : -1, lives = 0, minutes = -1, ammo = 0, large_teams = 0, difficulty = 1;
    while (room_prefix(text, "[mode ") || room_prefix(text, "[lives ") ||
           room_prefix(text, "[time ") || room_prefix(text, "[ammo ") || room_prefix(text, "[teams ") ||
           room_prefix(text, "[difficulty ")) {
        if (room_prefix(text, "[mode ")) {
            if (room_prefix(text + 6, "elimination]")) mode = 0;
            if (room_prefix(text + 6, "supremacy]")) mode = 2;
            if (room_prefix(text + 6, "gravity]")) mode = 3;
            if (room_prefix(text + 6, "big_boss]")) mode = 4;
            if (room_prefix(text + 6, "mad_games]")) mode = 5;
            if (room_prefix(text + 6, "uprising]")) mode = 6;
            if (room_prefix(text + 6, "gravitizing]")) mode = 7;
            if (room_prefix(text + 6, "sense_leakage]")) mode = 8;
            if (room_prefix(text + 6, "sense_watch]")) mode = 9;
        } else if (room_prefix(text, "[lives ")) {
            lives = room_prefix(text + 7, "unlimited]");
        } else if (room_prefix(text, "[ammo ")) {
            ammo = room_prefix(text + 6, "unlimited]");
        } else if (room_prefix(text, "[teams ")) {
            large_teams = room_prefix(text + 7, "15]");
        } else if (room_prefix(text, "[difficulty ")) {
            difficulty = room_prefix(text + 12, "easy]") ? 0 :
                         room_prefix(text + 12, "hard]") ? 2 :
                         room_prefix(text + 12, "unicum]") ? 3 : 1;
        } else {
            const char *digits = text + 6;
            minutes = room_prefix(digits, "default]") ? -1 : 0;
            while (*digits >= '0' && *digits <= '9' && minutes <= 60)
                minutes = minutes * 10 + *digits++ - '0';
        }
        while (*text && *text != ']') ++text;
        if (*text) ++text;
        while (*text == ' ') ++text;
    }
    *settings = (RoomOptions){mode, lives, minutes, 0, 0, ammo, large_teams, difficulty};
    if (room_prefix(text, "[bots ")) {
        const char *digits = text + 6;
        int counts[2] = {0, 0};
        for (unsigned team = 0; team < 2; ++team) {
            if (*digits < '0' || *digits > '9') return text;
            counts[team] = *digits++ - '0';
            if (*digits >= '0' && *digits <= '9')
                counts[team] = 10 * counts[team] + *digits++ - '0';
            if (counts[team] > 29 || *digits != (team ? ']' : ':')) return text;
            ++digits;
        }
        settings->bots1 = counts[0];
        settings->bots2 = counts[1];
        text = digits;
        while (*text == ' ') ++text;
    }
    if (room_prefix(text, "[notes]")) {
        text += 7;
        if (*text == ' ') ++text;
    }
    return text;
}

void THISCALL room_load_description(void *view, const NativeString *value) {
    typedef void (THISCALL *Set)(void *, const NativeString *);
    typedef void (THISCALL *String)(NativeString *, const char *);
    typedef void (THISCALL *Destroy)(NativeString *);
    uint32_t delta = sandbox_delta();
    RoomOptions options;
    const char *text = room_parse_options(value, &options);
    room_parameter(view, "roomInitialMode", options.mode);
    room_parameter(view, "roomInitialLives", options.lives);
    room_parameter(view, "roomInitialAmmo", options.ammo);
    room_parameter(view, "roomInitialLargeTeams", options.large_teams);
    room_parameter(view, "roomInitialDifficulty", options.difficulty);
    room_parameter(view, "roomInitialMinutes", options.minutes);
    room_parameter(view, "roomInitialBots1", options.bots1);
    room_parameter(view, "roomInitialBots2", options.bots2);
    RoomLineup lineup = {0};
    const char *encoded = room_text(value);
    int has_lineup = setup_read_room_tag(encoded, &lineup) != encoded;
    setup_load_room(delta, view, &lineup, has_lineup ? -1 : options.bots1, options.bots2);
    NativeString clean;
    ((String)(0x69cd90u + delta))(&clean, text);
    ((Set)(0x1e6e240u + delta))(view, &clean);
    ((Destroy)(0x69cce0u + delta))(&clean);
}

void THISCALL room_header_description(void *view, const NativeString *value) {
    typedef void (THISCALL *Set)(void *, const NativeString *);
    typedef void (THISCALL *String)(NativeString *, const char *);
    typedef void (THISCALL *Destroy)(NativeString *);
    uint32_t delta = sandbox_delta();
    RoomOptions options;
    const char *text = room_parse_options(value, &options);
    room_parameter(view, "roomHeaderMode", options.mode);
    room_parameter(view, "roomHeaderMinutes", options.minutes);
    room_parameter(view, "roomHeaderDifficulty", options.difficulty);
    RoomLineup lineup;
    const char *encoded = room_text(value);
    if (!options.large_teams && setup_read_room_tag(encoded, &lineup) != encoded && lineup.custom) {
        options.bots1 = options.bots2 = 0;
        for (unsigned i = 0; i < 7; ++i) {
            options.bots1 += lineup.slots[i] != UINT32_MAX;
            options.bots2 += lineup.slots[i+7] != UINT32_MAX;
        }
    }
    room_parameter(view, "roomHeaderBots1", options.bots1);
    room_parameter(view, "roomHeaderBots2", options.bots2);
    NativeString clean;
    ((String)(0x69cd90u + delta))(&clean, text);
    ((Set)(0x1e6e250u + delta))(view, &clean);
    ((Destroy)(0x69cce0u + delta))(&clean);
}

NativeString *THISCALL room_get_description(void *view, NativeString *result) {
    typedef NativeString *(THISCALL *Get)(void *, NativeString *);
    typedef void *(THISCALL *Find)(void *, const NativeString *);
    typedef void (THISCALL *String)(NativeString *, const char *);
    typedef void (THISCALL *Destroy)(NativeString *);
    typedef void (THISCALL *Assign)(NativeString *, const char *, uint32_t);
    uint32_t delta = sandbox_delta();
    ((Get)(0x1e60590u + delta))(view, result);
    NativeString path;
    ((String)(0x69cd90u + delta))(&path, "Settings/**/LocalRoomOptions");
    void *field = ((Find)(SB_SYM_UI_FIND_CONTROL + delta))((void *)FIELD(view, 4), &path);
    ((Destroy)(0x69cce0u + delta))(&path);
    if (result->size > 4096) return result;
    const char *description = room_text(result);
    if (room_prefix(description, "SolbreakerBots/")) {
        setup_save_description(delta, view, result);
        return result;
    }
    if (!field) return result;
    NativeString options;
    ((Get)(0xbddb90u + delta))(field, &options);
    const char *tags = room_text(&options);
    /* The same stock view also submits the solo bot recipe. */
    if (options.size > 0 && options.size < 128) {
        static const char marker[] = "[room-form] ";
        char combined[4096 + 128 + sizeof(marker) + 10 + 2*sizeof(RoomLineup)];
        uint32_t length = setup_room_tag(delta, view, combined);
        for (uint32_t i = 0; i < sizeof(marker)-1; ++i) combined[length++] = marker[i];
        for (uint32_t i = 0; i < options.size; ++i) combined[length++] = tags[i];
        for (uint32_t i = 0; i < result->size; ++i) combined[length++] = description[i];
        ((Assign)(0x6a63e0u + delta))(result, combined, length);
    }
    ((Destroy)(0x69cce0u + delta))(&options);
    return result;
}

/* GraphicsOptionsPage's slider uses the native input handler, with a local
 * percentage receipt so changing the render preset cannot overwrite it. */
static void update_blur_label(void *label, uint32_t percent, uint32_t delta) {
    typedef void (THISCALL *Set)(void *, const NativeString *);
    NativeString text = {{0}, 0, 15};
    if (percent == 100) text.text[text.size++] = '1';
    if (percent >= 10) text.text[text.size++] = '0' + (percent / 10) % 10;
    text.text[text.size++] = '0' + percent % 10;
    text.text[text.size++] = '%';
    ((Set)(SB_SYM_UI_SET_TEXT + delta))(label, &text);
}

static void *find_control(void *root, const char *name, uint32_t delta) {
    typedef void *(THISCALL *Find)(void *, const NativeString *);
    typedef void (THISCALL *String)(NativeString *, const char *);
    typedef void (THISCALL *Destroy)(NativeString *);
    NativeString path;
    ((String)(0x69cd90u + delta))(&path, name);
    void *control = ((Find)(SB_SYM_UI_FIND_CONTROL + delta))(root, &path);
    ((Destroy)(0x69cce0u + delta))(&path);
    return control;
}

#define BOSS_UI __attribute__((section(".boss_ui"), noinline))
#define BOSS_DATA __attribute__((section(".boss_rodata")))

static const char boss_picker_path[] BOSS_DATA = "SolBossPicker";
static const char boss_role_path[] BOSS_DATA = "SolRoleValue";
static const char boss_level_path[] BOSS_DATA = "SolRoleLevel";
static const char stock_boss_path[] BOSS_DATA = "AbilityPanel";
static const char respawn_button_path[] BOSS_DATA = "menuDialog/**/SolRespawnButton";
static const char respawn_value_path[] BOSS_DATA = "SolRespawnValue";
static const char swap_button_path[] BOSS_DATA = "menuDialog/**/SolChangeTankButton";
static const char swap_value_path[] BOSS_DATA = "SolChangeTankValue";

BOSS_UI static unsigned picker_value(void *field, uint32_t delta) {
    typedef NativeString *(THISCALL *Get)(void *, NativeString *);
    typedef void (THISCALL *Destroy)(NativeString *);
    NativeString value;
    ((Get)(0xbddb90u + delta))(field, &value);
    unsigned number = 0;
    const char *text = room_text(&value);
    if (value.size && value.size <= 5)
        for (unsigned i = 0; i < value.size && text[i] >= '0' && text[i] <= '9'; ++i)
            number = number * 10 + text[i] - '0';
    ((Destroy)(0x69cce0u + delta))(&value);
    return number;
}

BOSS_UI static void boss_visible(void *control, uint32_t visible, uint32_t delta) {
    typedef void (THISCALL *Visible)(void *, uint32_t);
    if (control) ((Visible)(0xd66ee0u + delta))(control, visible);
}

__attribute__((section(".late_sandbox"), noinline))
static void range_ability_message(uint32_t delta, const uint32_t *words, uint32_t ident) {
    Sandbox *s = state(delta, 0);
    unsigned slot = words[3] & 63u;
    unsigned independent = words[3] & 64u;
    unsigned passive = words[3] & 128u;
    unsigned status = (words[3] >> 8) & 255u;
    unsigned remaining = words[3] >> 16;
    if (!s || s->thread != thread_id() || !words[2] || slot > 4 || status > (slot == 4 ? 5u : 3u)) return;
    if ((independent && slot >= (passive ? 2u : 3u)) || (s->token && s->token != words[2])) return;
    s->ability_token = words[2];
    if (slot == 4) {
        s->supply_level = status;
        return;
    }
    if (slot < 3) {
        if (!independent) s->abilities[slot + (passive ? 0 : 4)].state = 0;
        if (passive) slot += 4;
    }
    AbilitySlot *item = &s->abilities[slot];
    uint32_t now = clock_ms(delta);
    item->ident = ident;
    item->state = status;
    item->ends = now + 1000u * remaining;
    item->shown = UINT32_MAX;
    if (s->temporal_end) range_ability_hud(delta, s, now);
}

__attribute__((section(".late_sandbox"), noinline))
static void supplier_hud(uint32_t delta, Sandbox *s, unsigned level) {
    if (s->supply_badge && s->supply_displayed != level) {
        typedef void (THISCALL *SetText)(void *, const NativeString *);
        NativeString text = {{0}, 1, 15};
        text.text[0] = '0' + level;
        if (level && s->supply_badge_level)
            ((SetText)(SB_SYM_UI_SET_TEXT + delta))(s->supply_badge_level, &text);
        boss_visible(s->supply_badge, !!level, delta);
    }
    if (level && s->stock_boss_panel) boss_visible(s->stock_boss_panel, 0, delta);
    if (s->battle_controls_root && (level || s->supply_displayed)) {
        void *container = find_control(s->battle_controls_root,
            "**/ConsumablesPanel/scalableContent/equipment3/iconContainer", delta);
        void *supply = container ? find_control(container, "SolSupplyIcon", delta) : 0;
        if (supply) {
            boss_visible(find_control(container, "icon", delta), !level, delta);
            boss_visible(supply, !!level, delta);
        }
    }
    s->supply_displayed = level;
}

BOSS_UI static void target_text(uint32_t delta, void *label, const char *text, int localize);

/* Compact HUD captions use the same keyboard element IDs as the native settings page. */
BOSS_UI static void append_key_text(NativeString *out, const char *part) {
    while (*part && out->size < sizeof(out->text) - 1) out->text[out->size++] = *part++;
}

BOSS_UI static void ability_key_caption(NativeString *out, KeyBinding key) {
    if (key.device != 0x400 || !key.key) return;
    if (key.modifiers & 5) append_key_text(out, "Alt+");
    if (key.modifiers & 10) append_key_text(out, "Ctrl+");
    unsigned code = key.key;
    if (code <= 25) {
        const char *label = "Esc\0Back\0Tab\0Enter\0Space\0Shift\0Ctrl\0Alt\0Cmd\0Cmd\0Menu\0Pause\0Caps\0Num\0Scroll\0PgUp\0PgDn\0Home\0End\0Ins\0Del\0Left\0Up\0Right\0Down";
        for (unsigned i = 1; i < code; ++i) while (*label++) {}
        append_key_text(out, label);
    } else if (code <= 72) {
        static const char keys[] = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ`-=\\[];',./";
        out->text[out->size++] = keys[code - 26];
    } else if (code <= 87) {
        append_key_text(out, "Num");
        out->text[out->size++] = "0123456789*/+-."[code - 73];
    } else {
        const char *key_name = 0;
        if (code >= 88 && code <= 99) { append_key_text(out, "F"); code -= 87; }
        else if (code >= 108 && code <= 114) { append_key_text(out, "F"); code -= 95; }
        else if (code == 103) key_name = "NumEnter";
        else if (code == 104) key_name = "PrtSc";
        else if (code == 105) key_name = "Shift";
        else if (code == 106) key_name = "Ctrl";
        else if (code == 107) key_name = "Alt";
        else append_key_text(out, "K");
        if (key_name) { append_key_text(out, key_name); return; }
        if (code >= 100) out->text[out->size++] = '0' + code / 100;
        if (code >= 10) out->text[out->size++] = '0' + (code / 10) % 10;
        out->text[out->size++] = '0' + code % 10;
    }
}

BOSS_UI static void sense_objective(uint32_t delta, Sandbox *s) {
    void *mission = s->battle_layer ? find_control((void *)s->battle_layer,
                                "BeforeBattleCountdown/CombatMission", delta) : 0;
    if (!mission && s->battle_controls_root) mission = find_control(s->battle_controls_root,
                                "BattleHUD/HUDLayer/BeforeBattleCountdown/CombatMission", delta);
    target_text(delta, mission, "Local/Sense/Objective", 1);
}

__attribute__((section(".late_sandbox"), noinline))
static void range_ability_hud(uint32_t delta, Sandbox *s, uint32_t now) {
    typedef void (THISCALL *SetText)(void *, const NativeString *);
    SetText set_text = (SetText)(SB_SYM_UI_SET_TEXT + delta);
    unsigned active = s->token && s->ability_token == s->token;
    if (s->sense_objective_end && (int32_t)(s->sense_objective_end - now) > 0 && s->battle_controls_root
            && (!s->sense_objective_tick || now - s->sense_objective_tick >= 200)) {
        s->sense_objective_tick = now;
        sense_objective(delta, s);
    }
    supplier_hud(delta, s, active ? s->supply_level : 0);
    if (!s->abilities[0].row) return;
    for (unsigned slot = 0; slot < 7; slot++) {
        AbilitySlot *item = &s->abilities[slot];
        unsigned status = active ? item->state : 0;
        int32_t duration = item->ends-now;
        unsigned seconds = status > 1 && duration > 0 ? ((unsigned)duration+999u)/1000u : 0;
        unsigned update = (seconds << 8) | status;
        if (item->shown == update) continue;
        item->shown = update;
        boss_visible(item->row, !!status, delta);
        if (slot != 3) {
            boss_visible(item->assigned_icon, 0, delta);
            item->assigned_icon = 0;
            if (status && item->ident) {
                char path[11] = "Ability";
                unsigned id = item->ident, pos = 7;
                if (id >= 100) path[pos++] = '0' + id / 100;
                if (id >= 10) path[pos++] = '0' + id / 10 % 10;
                path[pos] = '0' + id % 10;
                item->assigned_icon = find_control(item->row, path, delta);
                boss_visible(item->assigned_icon, 1, delta);
            }
            boss_visible(item->icon, !item->assigned_icon, delta);
            boss_visible(item->ready_frame, status == 1, delta);
            boss_visible(item->busy_frame, status > 1, delta);
        }
        boss_visible(item->dim, status == 3, delta);
        if (item->time) {
            NativeString text = {{0}, 0, 15};
            if (seconds && seconds <= 99) {
                if (seconds >= 10) text.text[text.size++] = '0' + seconds/10;
                text.text[text.size++] = '0' + seconds%10;
            }
            set_text(item->time, &text);
        }
        if (status && item->key) {
            void *layout = keyboard_layout(delta);
            unsigned action = slot ? ABILITY_TWO_ACTION + slot - 1 : ABILITY_ONE_ACTION;
            KeyBinding key = layout ? get_binding(delta, layout, action) : (KeyBinding){0};
            NativeString text = {{0}, 0, 15};
            ability_key_caption(&text, key);
            set_text(item->key, &text);
        }
    }
}

__attribute__((section(".late_sandbox"), noinline))
static void send_range_abilities(uint32_t delta, Sandbox *s, uint32_t changes, uint32_t now) {
    s->pending_abilities |= (changes & ABILITY_KEYS) >> ABILITY_SHIFT;
    if (!s->pending_abilities || (s->last_report && now-s->last_report < 35)) return;
    for (unsigned slot = 0; slot < 3; slot++) {
        unsigned mask = 1u << slot;
        if (!(s->pending_abilities & mask)) continue;
        if (s->abilities[slot].state != 1
                && !(s->sense_item_own && s->abilities[slot].ident == s->sense_item_own)) {
            s->pending_abilities &= ~mask;
            continue;
        }
#ifdef SOLBREAKER_DLL
        Vector origin = {0, 0, 0};
        uint32_t value = slot;
        uint32_t camera = s->scene ? battle_camera(delta, s->scene) : 0;
        if (camera) {
            const CameraPose *pose = (const CameraPose *)(camera + 0x38);
            Vector bw_pos = {pose->position.x, pose->position.z, pose->position.y};
            Vector bw_delta = {pose->target.x - pose->position.x,
                               pose->target.z - pose->position.z,
                               pose->target.y - pose->position.y};
            float pos_len = root(bw_pos.x*bw_pos.x + bw_pos.y*bw_pos.y + bw_pos.z*bw_pos.z);
            float dir_len = root(bw_delta.x*bw_delta.x + bw_delta.y*bw_delta.y + bw_delta.z*bw_delta.z);
            if (__builtin_isfinite(pos_len) && pos_len <= 10000.f
                    && __builtin_isfinite(dir_len) && dir_len > 1e-5f) {
                float dx = bw_delta.x / dir_len;
                float dy = bw_delta.y / dir_len;
                float dz = bw_delta.z / dir_len;
                float adx = dx < 0.f ? -dx : dx;
                float ady = dy < 0.f ? -dy : dy;
                float adz = dz < 0.f ? -dz : dz;
                float l1 = adx + ady + adz;
                if (l1 > 1e-6f) {
                    float ox = dx / l1;
                    float oz = dz / l1;
                    if (dy < 0.f) {
                        float aox = ox < 0.f ? -ox : ox;
                        float aoz = oz < 0.f ? -oz : oz;
                        float nx = (1.f - aoz) * (ox >= 0.f ? 1.f : -1.f);
                        float nz = (1.f - aox) * (oz >= 0.f ? 1.f : -1.f);
                        ox = nx;
                        oz = nz;
                    }
                    int iu = (int)((ox * .5f + .5f) * 16383.f + .5f);
                    int iv = (int)((oz * .5f + .5f) * 16383.f + .5f);
                    if (iu < 0) iu = 0; else if (iu > 16383) iu = 16383;
                    if (iv < 0) iv = 0; else if (iv > 16383) iv = 16383;
                    origin = bw_pos;
                    value = slot | 4u | ((uint32_t)iu << 3) | ((uint32_t)iv << 17);
                }
            }
        }
        if (send_control_value(delta, s, USE_ABILITY, origin, value)) {
#else
        if (send_control_value(delta, s, USE_ABILITY, (Vector){0, 0, 0}, slot)) {
#endif
            s->pending_abilities &= ~mask;
            s->last_report = now ? now : 1;
        }
        break;
    }
}

BOSS_UI static void target_text(uint32_t delta, void *label, const char *text, int localize) {
    typedef void (THISCALL *String)(NativeString *, const char *);
    typedef void (THISCALL *Localize)(void *, NativeString *, const NativeString *);
    typedef void (THISCALL *Set)(void *, const NativeString *);
    typedef void (THISCALL *Destroy)(NativeString *);
    if (!label) return;
    NativeString key, translated;
    ((String)(0x69cd90u + delta))(&key, text);
    void *localization = (void *)FIELD(0x47d4138u + delta, 0);
    if (localize && localization) {
        ((Localize)(0x9c5620u + delta))(localization, &translated, &key);
        ((Set)(SB_SYM_UI_SET_TEXT + delta))(label, &translated);
        ((Destroy)(0x69cce0u + delta))(&translated);
    } else {
        ((Set)(SB_SYM_UI_SET_TEXT + delta))(label, &key);
    }
    ((Destroy)(0x69cce0u + delta))(&key);
}

BOSS_UI static int target_catalog(uint32_t delta, TargetPicker *p) {
    if (!p->catalog) {
        typedef void *(STDCALL *Allocate)(void *, uint32_t, uint32_t, uint32_t);
        p->catalog = (*(Allocate *)(0x0376f278u + delta))(0, sizeof(*p->catalog), 0x3000, 4);
        if (!p->catalog) return 0;
    }
    if (p->catalog->magic != PICKER_MAGIC && p->catalog->magic != PICKER_MAGIC_V3 &&
            !read_setting(delta, "..\\documents\\solbreaker-targets.bin",
                          p->catalog, sizeof(*p->catalog)))
        p->catalog->magic = 0;
    return (p->catalog->magic == PICKER_MAGIC || p->catalog->magic == PICKER_MAGIC_V3)
        && p->catalog->count <= PICKER_RECORDS
        && p->catalog->modules_count <= PICKER_MODULES;
}

__attribute__((section(".late_sandbox"), noinline))
static void bind_stats(uint32_t delta, Sandbox *s, void *menu) {
    TargetPicker *p = &s->picker;
    p->stats = find_control(menu, "SolTankStats", delta);
    boss_visible(p->stats, 0, delta);
    if (!p->stats || !p->hub) return;
    boss_visible(find_control(p->hub, "Middle/VerticalBox/Stats", delta),
                 (s->allowed_keys & TANK_STATS) && !s->temporal_end, delta);
    static const char paths[TANK_STAT_COUNT][2][40] BOSS_DATA = {
        {"Middle/VerticalBox/Boost", "Middle/VerticalBox/BoostAmount"},
        {"Middle/VerticalBox/Reload", "Middle/VerticalBox/ReloadAmount"},
        {"Middle/VerticalBox/Aim", "Middle/VerticalBox/AimAmount"},
        {"Middle/VerticalBox/Accuracy", "Middle/VerticalBox/AccuracyAmount"},
        {"Middle/VerticalBox/Turret", "Middle/VerticalBox/TurretAmount"},
        {"Middle/VerticalBox/Hull", "Middle/VerticalBox/HullAmount"},
        {"Middle/VerticalBox/Damage", "Middle/VerticalBox/DamageAmount"},
        {"Middle/VerticalBox/Health", "Middle/VerticalBox/HealthAmount"},
        {"Middle/VerticalBox/Brake", "Middle/VerticalBox/BrakeAmount"},
        {"Middle/VerticalBox/Reverse", "Middle/VerticalBox/ReverseAmount"},
        {"Middle/VerticalBox/Grip", "Middle/VerticalBox/GripAmount"},
    };
    for (unsigned i = 0; i < TANK_STAT_COUNT; ++i) {
        void *slider = find_control(p->stats, paths[i][0], delta);
        p->stat_slider[i] = slider;
        p->stat_amount[i] = find_control(p->stats, paths[i][1], delta);
        if (!slider) continue;
        *(float *)((uintptr_t)slider + 0x15c) = (float)s->stats[i];
        ((void (THISCALL *)(void *))(0xbf2550u + delta))(slider);
        if (p->stat_amount[i]) update_blur_label(p->stat_amount[i], s->stats[i], delta);
    }
}

__attribute__((noinline))
static int stats_slider(uint32_t delta, Sandbox *s, void *slider, unsigned phase) {
    if (!s || !s->picker.menu) return 0;
    unsigned i = 0;
    while (i < TANK_STAT_COUNT && s->picker.stat_slider[i] != slider) ++i;
    if (i == TANK_STAT_COUNT) return 0;
    float value = *(float *)((uintptr_t)slider + 0x15c);
    if (value >= 0 && value <= 100) {
        unsigned percent = (unsigned)(value+.5f);
        if (phase == 3 && percent != s->stats[i] &&
                send_control_value(delta,s,TANK_STATS,(Vector){0,0,0},(i<<8)|percent))
            s->stats[i] = percent;
        void *label = s->picker.stat_amount[i];
        if (label) update_blur_label(label,phase == 3 ? s->stats[i] : percent,delta);
    }
    return 1;
}

BOSS_UI static int bind_picker_controls(uint32_t delta, TargetPicker *p) {
    if (!p->panel) return 0;
    p->search = find_control(p->panel, "Middle/VerticalBox/Search/Query", delta);
    if (!p->search) return 0;
    p->filter[0] = find_control(p->panel, "Middle/VerticalBox/Nation/Caption", delta);
    p->filter[1] = find_control(p->panel, "Middle/VerticalBox/Tier/Caption", delta);
    p->filter[2] = find_control(p->panel, "Middle/VerticalBox/Class/Caption", delta);
    p->marker[0] = find_control(p->panel, "Middle/VerticalBox/NationActive", delta);
    p->marker[1] = find_control(p->panel, "Middle/VerticalBox/TierActive", delta);
    p->marker[2] = find_control(p->panel, "Middle/VerticalBox/ClassActive", delta);
    p->status = find_control(p->panel, "Middle/VerticalBox/Status", delta);
    p->hint = find_control(p->panel, "Middle/VerticalBox/Search/Hint", delta);
    p->previous = find_control(p->panel, "Middle/VerticalBox/Prev", delta);
    p->next = find_control(p->panel, "Middle/VerticalBox/Next", delta);
    char path[] = "Middle/VerticalBox/Row0";
    for (unsigned index = 0; index < PICKER_ROWS; ++index) {
        path[sizeof(path)-2] = '0' + index;
        p->row[index] = find_control(p->panel, path, delta);
    }
    if (p->modules_panel) {
        void *list = find_control(p->modules_panel, "Middle/VerticalBox", delta);
        p->module_vehicle = find_control(list, "Vehicle", delta);
        char branch[] = "Branch0", name[] = "Card0";
        for (unsigned slot = 0; slot < PICKER_SLOTS; ++slot) {
            branch[6] = '0' + slot;
            void *row = find_control(list, branch, delta);
            for (unsigned column = 0; column < MODULE_COLUMNS; ++column) {
                name[4] = '0' + column;
                p->module_card[slot][column] = find_control(row, name, delta);
            }
        }
    }
    return 1;
}

BOSS_UI static void bind_target_picker(uint32_t delta, Sandbox *s, void *menu) {
    TargetPicker *p = &s->picker;
    void *button = find_control(menu, "menuDialog/**/SolTargetButton", delta);
    p->panel = find_control(menu, "SolTargetPicker", delta);
    boss_visible(p->panel, 0, delta);
    p->modules_panel = find_control(menu, "SolTargetModules", delta);
    boss_visible(p->modules_panel, 0, delta);
    p->hub = find_control(menu, "SolSandboxHub", delta);
    p->ai = find_control(menu, "SolTargetAI", delta);
    p->target_menu = find_control(menu, "SolTargetMenu", delta);
    boss_visible(p->target_menu, 0, delta);
    if (p->target_menu)
        boss_visible(find_control(p->target_menu, "Middle/VerticalBox/Choose", delta),
                     !!(s->allowed_keys & PICK_TARGET), delta);
    bind_stats(delta,s,menu);
    boss_visible(p->hub, 0, delta);
    boss_visible(p->ai, 0, delta);
    p->module_entry = 0;
    p->stock = find_control(menu, "menuDialog", delta);
    boss_visible(p->stock, 1, delta);
    p->menu = 0;
    p->open = 0;
    int available = p->hub && (s->allowed_keys & (PICK_TARGET | TARGET_AI | TOGGLE_MAP_BORDER | TANK_STATS | PRACTICE_MENU));
    boss_visible(button, available, delta);
    if (!available) return;
    boss_visible(find_control(p->hub, "Middle/VerticalBox/Targets", delta), !!(s->allowed_keys & (PICK_TARGET | PRACTICE_MENU)), delta);
    boss_visible(find_control(p->hub, "Middle/VerticalBox/AI", delta), !!(s->allowed_keys & TARGET_AI), delta);
    boss_visible(find_control(p->hub, "Middle/VerticalBox/Borders", delta), !!(s->allowed_keys & TOGGLE_MAP_BORDER), delta);
    p->command = find_control(menu, "SolTargetCommand", delta);
    if (!p->command || !p->stock || !bind_picker_controls(delta, p)) return;
    p->last = picker_value(p->command, delta);
    p->menu = menu;
}

BOSS_UI static int target_query(uint32_t delta, TargetPicker *p) {
    typedef NativeString *(THISCALL *Get)(void *, NativeString *);
    typedef void (THISCALL *Destroy)(NativeString *);
    NativeString value;
    ((Get)(0xbddb90u + delta))(p->search, &value);
    const uint8_t *input = (const uint8_t *)room_text(&value);
    char folded[sizeof(p->query)];
    unsigned length = value.size;
    if (length >= sizeof(folded)) length = sizeof(folded)-1;
    for (unsigned i = 0; i < length; ++i) {
        uint8_t ch = input[i];
        if (ch == 0xd0 && i+1 < length) {
            uint8_t next = input[i+1];
            if (next >= 0x90 && next <= 0x9f) {
                folded[i++] = 0xd0;
                ch = next + 0x20;
            } else if (next >= 0xa0 && next <= 0xaf) {
                folded[i++] = 0xd1;
                ch = next - 0x20;
            } else if (next == 0x81) {
                folded[i++] = 0xd1;
                ch = 0x91;
            }
        }
        folded[i] = ch >= 'A' && ch <= 'Z' ? ch + 32 : ch;
    }
    folded[length] = 0;
    int changed = 0;
    for (unsigned i = 0; i <= length; ++i) {
        if (p->query[i] != folded[i]) changed = 1;
        p->query[i] = folded[i];
    }
    ((Destroy)(0x69cce0u + delta))(&value);
    return changed;
}

BOSS_UI static int target_matches(const char *text, const char *query) {
    if (!*query) return 1;
    for (; *text; ++text) {
        const char *candidate = text, *match = query;
        while (*match && *candidate == *match) {
            ++candidate;
            ++match;
        }
        if (!*match) return 1;
    }
    return 0;
}

BOSS_UI static void target_collect(TargetPicker *p) {
    p->count = p->page = 0;
    if (!p->catalog || p->catalog->magic != PICKER_MAGIC || p->catalog->count > PICKER_RECORDS)
        return;
    for (unsigned i = 0; i < p->catalog->count; ++i) {
        PickerEntry *row = &p->catalog->entry[i];
        if (row->id && !row->key[sizeof(row->key)-1] && !row->search[sizeof(row->search)-1] &&
                (!p->selected[0] || p->selected[0] == row->nation) &&
                (!p->selected[1] || p->selected[1] == row->tier) &&
                (!p->selected[2] || p->selected[2] == row->kind) &&
                target_matches(row->search, p->query))
            p->matches[p->count++] = i;
    }
}

BOSS_UI static void target_icons(uint32_t delta, void *button, const PickerEntry *entry) {
    char flag[] = "Flag0", type[] = "Type0";
    for (unsigned i = 1; i <= 9; ++i) {
        flag[4] = '0'+i;
        boss_visible(find_control(button, flag, delta), entry->nation == i, delta);
    }
    for (unsigned i = 1; i <= 4; ++i) {
        type[4] = '0'+i;
        boss_visible(find_control(button, type, delta), entry->kind == i, delta);
    }
}

BOSS_UI static void target_render(uint32_t delta, TargetPicker *p) {
    static const char tiers[11][5] BOSS_DATA = {
        "", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X",
    };
    char nation[] = "Local/SbPickNation0", kind[] = "Local/SbPickClass0";
    nation[sizeof(nation)-2] += p->selected[0];
    kind[sizeof(kind)-2] += p->selected[2];
    target_text(delta, p->filter[0], nation, 1);
    target_text(delta, p->filter[1], p->selected[1] ? tiers[p->selected[1]] : "Local/SbPickTier",
                p->selected[1] == 0);
    target_text(delta, p->filter[2], kind, 1);
    for (unsigned i = 0; i < 3; ++i)
        boss_visible(p->marker[i], p->selected[i] != 0, delta);
    boss_visible(p->hint, !p->query[0], delta);
    unsigned start = p->page*PICKER_ROWS;
    for (unsigned i = 0; i < PICKER_ROWS; ++i) {
        void *button = p->row[i];
        if (!button) continue;
        boss_visible(button, start+i < p->count, delta);
        if (start+i < p->count) {
            const PickerEntry *entry = &p->catalog->entry[p->matches[start+i]];
            target_text(delta, find_control(button, "Caption", delta), entry->key, entry->key[0] == '#');
            target_text(delta, find_control(button, "Rank", delta),
                        entry->tier <= 10 ? tiers[entry->tier] : "", 0);
            target_icons(delta, button, entry);
        }
    }
    boss_visible(p->previous, p->page != 0, delta);
    boss_visible(p->next, start+PICKER_ROWS < p->count, delta);
    const char *empty = (p->catalog && p->catalog->magic == PICKER_MAGIC)
        ? "Local/SbPickEmpty" : "Local/SbPickUnavailable";
    target_text(delta, p->status, p->count ? "Local/SbPickHow" : empty, 1);
}

BOSS_UI static unsigned target_modules(const TargetPicker *p, unsigned slot,
                                       const PickerModule **options) {
    const PickerEntry *entry = p->module_entry;
    unsigned count = 0, end = entry->modules_start + entry->modules_count;
    if (end > p->catalog->modules_count || end > PICKER_MODULES) return 0;
    for (unsigned i = entry->modules_start; i < end && count < MODULE_COLUMNS; ++i) {
        const PickerModule *option = p->catalog->module + i;
        if (option->slot != slot || (slot == 2 && option->turret != p->module_selected[1]))
            continue;
        if (options) options[count] = option;
        ++count;
    }
    return count;
}

BOSS_UI static void target_render_modules(uint32_t delta, const TargetPicker *p) {
    for (unsigned slot = 0; slot < PICKER_SLOTS; ++slot) {
        const PickerModule *options[MODULE_COLUMNS];
        unsigned count = target_modules(p, slot, options);
        for (unsigned column = 0; column < MODULE_COLUMNS; ++column) {
            void *card = p->module_card[slot][column];
            if (!card) continue;
            int shown = column < count || column == 0;
            boss_visible(card, shown, delta);
            if (!shown) continue;
            const PickerModule *option = column < count ? options[column] : 0;
            if (option && option->key[sizeof(option->key)-1]) option = 0;
            const char *key = option ? option->key : "Local/SbPickStock";
            target_text(delta, find_control(card, "Caption", delta), key, !option || key[0] == '#');
            int selected = column == p->module_selected[slot];
            boss_visible(find_control(card, "Selected", delta), selected, delta);
            if (slot == 1) boss_visible(find_control(card, "GunLink", delta), selected, delta);
        }
    }
}

BOSS_UI static void quick_capture(uint32_t delta, void *window, unsigned mode) {
    /* Window::SetCursorCapture also updates DAVA's mouse event routing. */
    typedef void (THISCALL *SetCapture)(void *, unsigned);
    ((SetCapture)(0xabe920u + delta))(window, mode);
}

BOSS_UI static void bind_quick_targets(uint32_t delta, Sandbox *s, void *root) {
    QuickTargets *q = &s->quick;
    if (q->open) {
        if (s->picker.menu == q->root) s->picker.menu = 0;
        if (q->capture_window && q->capture_window == battle_window(delta)
                && FIELD(q->capture_window, 0xb0) == 0)
            quick_capture(delta, q->capture_window, 2);
        q->open = q->ready = 0;
        q->capture_window = 0;
    }
    q->root = find_control(root, "SolQuickTargets", delta);
    q->command = 0;
    if (!q->root) return;
    q->dock = find_control(q->root, "Dock", delta);
    q->panel = find_control(q->root, "Panel", delta);
    q->command = find_control(q->root, "SolTargetCommand", delta);
    q->selected = find_control(q->panel, "Selected", delta);
    q->aimed = find_control(q->panel, "Aimed", delta);
    q->choose = find_control(q->panel, "Choose", delta);
    q->place = find_control(q->panel, "Place", delta);
    q->repair = find_control(q->panel, "Repair", delta);
    q->remove = find_control(q->panel, "Remove", delta);
    q->fire = find_control(q->panel, "Fire", delta);
    q->fire_label = find_control(q->fire, "Caption", delta);
    q->last = q->command ? picker_value(q->command, delta) : 0;
    q->shown = 0;
}

BOSS_UI static void quick_targets_show_panel(uint32_t delta, Sandbox *s) {
    QuickTargets *q = &s->quick;
    TargetPicker *p = &s->picker;
    if (p->menu == q->root) {
        boss_visible(p->panel, 0, delta);
        boss_visible(p->modules_panel, 0, delta);
        p->menu = 0;
        p->module_entry = 0;
        p->open = 0;
    }
    boss_visible(q->dock, 1, delta);
    boss_visible(q->panel, q->open, delta);
}

BOSS_UI static void quick_targets_close(uint32_t delta, Sandbox *s, int recapture) {
    QuickTargets *q = &s->quick;
    if (!q->open) return;
    q->open = q->ready = 0;
    quick_targets_show_panel(delta, s);
    if (recapture && q->capture_window && q->capture_window == battle_window(delta)
            && FIELD(q->capture_window, 0xb0) == 0)
        quick_capture(delta, q->capture_window, 2);
    q->capture_window = 0;
}

BOSS_UI static void quick_target_name(uint32_t delta, TargetPicker *p, void *label,
                                      unsigned id, const char *fallback) {
    if (id && target_catalog(delta, p)) {
        for (unsigned i = 0; i < p->catalog->count; ++i) {
            const PickerEntry *entry = &p->catalog->entry[i];
            if (entry->id != id) continue;
            target_text(delta, label, entry->key, entry->key[0] == '#');
            return;
        }
    }
    target_text(delta, label, fallback, 1);
}

BOSS_UI static int quick_request(uint32_t delta, Sandbox *s, unsigned action) {
    return send_control_value(delta, s, PRACTICE_MENU, (Vector){0, 0, 0},
                              (s->quick.serial << 8) | action);
}

BOSS_UI static void quick_targets_update(uint32_t delta, Sandbox *s) {
    typedef int16_t (STDCALL *Key)(int);
    QuickTargets *q = &s->quick;
    if (!q->command) return;
    unsigned available = s->token && (s->allowed_keys & QUICK_TARGETS_CAP);
    if (q->shown != available) {
        q->shown = available;
        if (!available) quick_targets_close(delta, s, 1);
        boss_visible(q->root, available, delta);
    }
    unsigned pressed = available && s->key_state && foreground(delta, s)
                       && ((Key)s->key_state)(0x76) < 0; /* F7 */
    unsigned toggle = pressed && !q->hotkey;
    q->hotkey = pressed;
    unsigned value = picker_value(q->command, delta);
    unsigned action = value != q->last ? value % 64 : 0;
    q->last = value;
    if (!available) return;
    if (toggle || action == 40) {
        if (q->open) {
            quick_targets_close(delta, s, 1);
        } else if (battle_input_active(delta) || !s->picker.menu) {
            q->requested_at = clock_ms(delta);
            unsigned serial = q->requested_at & 0xffffffu;
            q->serial = serial && serial != q->serial ? serial : q->serial % 0xffffffu + 1;
            if (!quick_request(delta, s, QUICK_OPEN)) return;
            q->capture_window = battle_input_active(delta) ? battle_window(delta) : 0;
            q->open = q->dirty = 1;
            q->ready = 0;
            quick_targets_show_panel(delta, s);
            if (q->capture_window) quick_capture(delta, q->capture_window, 0);
        }
        action = 0;
    }
    if (!q->open) return;
    uint32_t now = clock_ms(delta);
    if (!q->ready && now - q->requested_at >= 1500u) {
        q->requested_at = now;
        quick_request(delta, s, QUICK_OPEN);
    }
    if (q->dirty) {
        q->dirty = 0;
        quick_target_name(delta, &s->picker, q->selected, q->ready ? q->model : 0,
                          q->ready ? "Local/SbQuickDefault" : "Local/SbQuickWait");
        quick_target_name(delta, &s->picker, q->aimed, q->ready ? q->target : 0,
                          q->ready ? "Local/SbQuickMiss" : "Local/SbQuickWait");
        boss_visible(q->choose, !!(s->allowed_keys & PICK_TARGET), delta);
        boss_visible(q->place, q->ready, delta);
        unsigned aimed = q->ready && q->target;
        boss_visible(q->repair, aimed, delta);
        boss_visible(q->remove, aimed, delta);
        boss_visible(q->fire, aimed, delta);
        if (aimed)
            target_text(delta, q->fire_label, q->returns_fire ? "Local/SbQuickFire1" :
                        "Local/SbQuickFire0", 1);
    }
    TargetPicker *p = &s->picker;
    if (p->menu == q->root) {
        if (action == 52) quick_targets_show_panel(delta, s);
        return;
    }
    if (action == 1 && (s->allowed_keys & PICK_TARGET)) {
        p->panel = find_control(q->root, "SolTargetPicker", delta);
        p->modules_panel = find_control(q->root, "SolTargetModules", delta);
        if (!bind_picker_controls(delta, p)) return;
        p->menu = q->root;
        p->command = q->command;
        p->stock = p->hub = p->ai = p->stats = p->target_menu = 0;
        p->module_entry = 0;
        p->last = 0; /* update_target_picker consumes the current catalog-open event. */
        boss_visible(q->dock, 0, delta);
        boss_visible(q->panel, 0, delta);
    } else if (q->ready) {
        unsigned op = action == 53 ? QUICK_SPAWN :
                      action == 54 && q->target ? QUICK_HEAL :
                      action == 56 && q->target ? QUICK_REMOVE :
                      action == 58 && q->target ? QUICK_RETURN_FIRE : 0;
        if (op) quick_request(delta, s, op);
    }
}

BOSS_UI static int target_confirm(uint32_t delta, Sandbox *s, unsigned flags, unsigned selection) {
    uint32_t now = clock_ms(delta);
    if ((s->last_report && now - s->last_report < 55) ||
            !send_control_value(delta, s, flags, (Vector){0, 0, 0}, selection))
        return 0;
    s->last_report = now ? now : 1;
    TargetPicker *p = &s->picker;
    if (s->quick.open && p->menu == s->quick.root) {
        quick_targets_show_panel(delta, s);
        return 1;
    }
    void *menu = p->menu;
    boss_visible(p->panel, 0, delta);
    boss_visible(p->modules_panel, 0, delta);
    boss_visible(p->ai, 0, delta);
    boss_visible(p->target_menu, 0, delta);
    boss_visible(p->stock, 1, delta);
    p->menu = 0;
    p->module_entry = 0;
    s->respawn_menu = s->respawn_value = s->swap_value = 0;
    typedef void (THISCALL *Close)(void *);
    ((Close)(0x19e7580u + delta))(menu);
    return 1;
}

BOSS_UI static void update_target_picker(uint32_t delta, Sandbox *s) {
    TargetPicker *p = &s->picker;
    if (!p->menu) return;
    if (battle_input_active(delta) && p->menu != s->quick.root) {
        p->menu = 0;
        return;
    }
    unsigned value = picker_value(p->command, delta);
    unsigned action = value != p->last ? value % 64 : 0;
    if (p->module_entry) {
        if (action == 16) {
            p->module_entry = 0;
            boss_visible(p->modules_panel, 0, delta);
            boss_visible(p->panel, 1, delta);
        } else if (action == 17) {
            unsigned selection = p->module_entry->id;
            for (unsigned slot = 0; slot < PICKER_SLOTS; ++slot)
                selection |= p->module_selected[slot] << (16 + 4 * slot);
            if (!target_confirm(delta, s, PICK_TARGET, selection)) return;
        } else if (action >= 18 && action < 18+MODULE_COLUMNS*PICKER_SLOTS) {
            unsigned slot = (action-18)/MODULE_COLUMNS, column = (action-18)%MODULE_COLUMNS;
            if (column != p->module_selected[slot] && column < target_modules(p, slot, 0)) {
                p->module_selected[slot] = column;
                if (slot == 1) p->module_selected[2] = 0;
                target_render_modules(delta, p);
            }
        }
        p->last = value;
        return;
    }
    if (action == 52 && !(s->allowed_keys & PRACTICE_MENU)) action = p->open ? 2 : 1;
    if (action == 1) {
        p->open = 1;
        boss_visible(p->target_menu, 0, delta);
        boss_visible(p->hub, 0, delta);
        boss_visible(p->panel, 1, delta);
        target_catalog(delta, p);
    } else if (action == 2) {
        p->open = 0;
        boss_visible(p->panel, 0, delta);
        boss_visible(p->ai, 0, delta);
        boss_visible(p->stats, 0, delta);
        boss_visible(p->target_menu, 0, delta);
        boss_visible(p->hub, 1, delta);
    } else if (action == 39) {
        boss_visible(p->hub, 0, delta);
        boss_visible(p->stock, 1, delta);
    } else if (action == 40) {
        boss_visible(p->stock, 0, delta);
        boss_visible(p->hub, 1, delta);
    } else if (action == 41 || action == 51) {
        boss_visible(p->hub, 0, delta);
        boss_visible(action == 41 ? p->ai : p->stats, 1, delta);
    } else if (action >= 42 && action < 50) {
        if (!target_confirm(delta, s, TARGET_AI, action - 42)) return;
    } else if (action == 59 || action == 60) {
        /* Preserve 0..7 (including 4 = disable all). Unicum uses 8/9. */
        if (!target_confirm(delta, s, TARGET_AI, 8 + action - 59)) return;
    } else if (action == 50) {
        if (!target_confirm(delta, s, TOGGLE_MAP_BORDER, 0)) return;
    } else if (action == 52) {
        p->open = 0;
        boss_visible(p->panel, 0, delta);
        boss_visible(p->hub, 0, delta);
        boss_visible(p->target_menu, 1, delta);
    } else if (action >= 53 && action <= 58 && (s->allowed_keys & PRACTICE_MENU)) {
        if (!target_confirm(delta, s, PRACTICE_MENU, action - 53)) return;
    }
    if (p->open) {
        int changed = target_query(delta, p);
        static const unsigned sizes[3] BOSS_DATA = {10, 11, 5};
        if (action >= 5 && action <= 7) {
            unsigned filter = action-5;
            p->selected[filter] = (p->selected[filter]+1) % sizes[filter];
            changed = 1;
        }
        if (changed || action == 1) target_collect(p);
        if (action == 3 && p->page) --p->page;
        if (action == 4 && (p->page+1)*PICKER_ROWS < p->count) ++p->page;
        if (changed || (action && action <= 7)) target_render(delta, p);
        if (action >= 8 && action < 8+PICKER_ROWS) {
            unsigned index = p->page*PICKER_ROWS + action-8;
            if (index < p->count) {
                const PickerEntry *entry = &p->catalog->entry[p->matches[index]];
                if (p->modules_panel) {
                    p->module_entry = entry;
                    __builtin_memset(p->module_selected, 0, sizeof(p->module_selected));
                    boss_visible(p->panel, 0, delta);
                    boss_visible(p->modules_panel, 1, delta);
                    target_text(delta, p->module_vehicle, entry->key, entry->key[0] == '#');
                    target_render_modules(delta, p);
                } else if (!target_confirm(delta, s, PICK_TARGET, entry->id)) {
                    return;
                }
            }
        }
    }
    p->last = value;
}

/* Both team controls own an ordered map of vehicle IDs to row controls.
 * Resolve the current row on each use. A native update may replace a row. */
BOSS_UI static uint32_t team_row_map(uint32_t delta, void *control) {
    if (!control) return 0;
    uint32_t vtable = FIELD(control, 0)-delta;
    if (vtable == 0x38cf870u) return FIELD(control, 0x168);  /* UITeamPanel */
    if (vtable == 0x38d27b8u) return FIELD(control, 0x148);  /* ShortTeamPanel */
    return 0;
}

BOSS_UI static void *entity_map_value(uint32_t head, uint32_t entity) {
    for (uint32_t node = head ? FIELD(head, 4) : 0; node && node != head;) {
        uint32_t id = FIELD(node, 0x10);
        if (id == entity) return (void *)FIELD(node, 0x14);
        node = FIELD(node, entity < id ? 0 : 8);
    }
    return 0;
}

BOSS_UI static void *temporal_team_row(uint32_t delta, void *control, uint32_t entity) {
    return entity_map_value(team_row_map(delta, control), entity);
}

BOSS_UI static void bind_team_panels(uint32_t delta, Sandbox *s) {
    void *root = s->battle_controls_root;
    if (!root) return;
    void *hud = find_control(root, "BattleHUD/HUDLayer", delta);
    if (!hud) return;
    s->team_panels[0].control = find_control(hud, "AllyTeamPanelContainer/AllyTeamPanel", delta);
    s->team_panels[1].control = find_control(hud, "EnemyTeamPanelContainer/EnemyTeamPanel", delta);
    void *score = find_control(hud,
        "PanelsContainerLayoutProtector/PanelsContainer/Top/Content/BattleStatusControl/ScoreBg", delta);
    if (score) {
        s->team_panels[2].control = find_control(score, "left/allyPanel", delta);
        s->team_panels[3].control = find_control(score, "right/enemyPanel", delta);
    }
}

/* TeamPanelLogic::OnVehicleAdded replaces the ID lookup, but appends
 * to the ordered list even when the ID is already in use. Retire that one
 * list entry before rebuilding the row through the stock listeners. */
BOSS_UI static void retire_training_panel(void *listener, uint32_t entity) {
    void *old = entity_map_value(FIELD(listener, 0x18), entity);
    if (!old) return;
    void **begin = (void **)FIELD(listener, 0x20);
    void **end = (void **)FIELD(listener, 0x24);
    for (void **slot = begin; slot < end; ++slot) {
        if (*slot != old) continue;
        for (void **next = slot + 1; next < end; ++next) next[-1] = *next;
        FIELD(listener, 0x24) = (uint32_t)(end - 1);
        return;
    }
}

BOSS_UI void THISCALL sandbox_training_roster_added(void *listener, void *info, uint32_t late) {
    typedef void (THISCALL *Original)(void *, void *, uint32_t);
    uint32_t delta = sandbox_delta();
    Sandbox *s = state(delta, 0);
    if (s && s->training_refresh_entity && FIELD(info, 0x18) == s->training_refresh_entity)
        retire_training_panel(listener, s->training_refresh_entity);
    ((Original)(0x1dcdc40u + delta))(listener, info, late);
}

BOSS_UI static void refresh_training_row(uint32_t delta, Sandbox *s, uint32_t entity) {
    typedef void *(THISCALL *GetArena)(void *);
    typedef void (THISCALL *RemoveControl)(void *, void *);
    typedef void (THISCALL *NotifyAdded)(void *, void *, uint32_t);
    if (!s->avatar) return;
    void *context = (void *)FIELD(s->avatar, 0x1f8);
    if (!context) return;
    void *arena = ((GetArena)FIELD(FIELD(context, 0), 0x28))(context);
    if (!arena) return;
    void *info = entity_map_value(FIELD(arena, 0x110), entity);
    if (!info) return;

    if (!s->team_panels[0].control || !s->team_panels[1].control
            || !s->team_panels[2].control || !s->team_panels[3].control)
        bind_team_panels(delta, s);
    int removed = 0;
    for (unsigned i = 0; i < sizeof(s->team_panels)/sizeof(*s->team_panels); ++i) {
        void *row = temporal_team_row(delta, s->team_panels[i].control, entity);
        if (!row) continue;
        void *parent = (void *)FIELD(row, 0x38);
        if (!parent) continue;
        ((RemoveControl)FIELD(FIELD(parent, 0), 0x30))(parent, row);
        removed = 1;
    }
    // Notify the existing listeners using the updated record already owned
    // by ClientArena. The entity ID and its statistics remain stable.
    if (!removed) return;
    s->training_refresh_entity = entity;
    ((NotifyAdded)(0x16151b0u + delta))(arena, info, 0);
    s->training_refresh_entity = 0;
}

/* Polygon is a solo mode. Its enemy panels contain only practice targets. */
BOSS_UI static void hide_replaced_rows(uint32_t delta, uint32_t head, uint32_t node,
                                      const uint32_t *ids, const uint32_t *end, unsigned depth) {
    if (!node || node == head || !depth) return;
    const uint32_t *id = ids;
    while (id != end && *id != FIELD(node, 0x10)) ++id;
    void *row = (void *)FIELD(node, 0x14);
    if (id == end && row && (*(uint8_t *)((uintptr_t)row + 0x4c) & 2u))
        boss_visible(row, 0, delta);
    hide_replaced_rows(delta, head, FIELD(node, 0), ids, end, depth-1);
    hide_replaced_rows(delta, head, FIELD(node, 8), ids, end, depth-1);
}

BOSS_UI static void practice_roster(uint32_t delta, Sandbox *s, const uint32_t *ids, const uint32_t *end) {
    if (!s->team_panels[1].control || !s->team_panels[3].control)
        bind_team_panels(delta, s);
    for (unsigned i = 1; i < 4; i += 2) {
        uint32_t head = team_row_map(delta, s->team_panels[i].control);
        if (head) hide_replaced_rows(delta, head, FIELD(head, 4), ids, end, 32);
    }
}

BOSS_UI static void temporal_roster(uint32_t delta, Sandbox *s, uint32_t entity) {
    uint32_t previous = s->peer_hidden_entity;
    s->peer_hidden_entity = entity;
    if (entity && (!s->team_panels[0].control || !s->team_panels[1].control
            || !s->team_panels[2].control || !s->team_panels[3].control))
        bind_team_panels(delta, s);
    for (unsigned i = 0; i < sizeof(s->team_panels)/sizeof(*s->team_panels); ++i) {
        TeamPanel *panel = &s->team_panels[i];
        if (previous != entity && panel->hidden_row) {
            void *old_row = temporal_team_row(delta, panel->control, previous);
            if (old_row == panel->hidden_row) boss_visible(old_row, 1, delta);
            panel->hidden_row = 0;
        }
        void *row = entity ? temporal_team_row(delta, panel->control, entity) : 0;
        if (row != panel->hidden_row) panel->hidden_row = 0;
        if (row && (*(uint8_t *)((uintptr_t)row + 0x4c) & 2u)) {
            boss_visible(row, 0, delta);
            panel->hidden_row = row;
        }
    }
}

BOSS_UI static void bind_battle_controls(uint32_t delta, Sandbox *s, void *root) {
    if (s->battle_controls_root == root) return;
    s->battle_controls_root = root;
    bind_quick_targets(delta, s, root);
    sense_draw_bind(delta, &s->draw, root);
    s->vote.control = find_control(root, "SolSenseVote", delta);
    s->vote.timer = s->vote.control ? find_control(s->vote.control, "Instruction/Timer", delta) : 0;
    s->vote.seconds = (unsigned)-1;
    s->vote.previous_selection = (unsigned)-1;
    s->vote.visible = 0;
    boss_visible(s->vote.control, 0, delta);
    for (unsigned i = 0; i < 3; i++) {
        VotePad *pad = &s->vote.pads[i];
        char path[] = "Pad0";
        path[3] += i;
        pad->control = s->vote.control ? find_control(s->vote.control, path, delta) : 0;
        pad->count = pad->control ? find_control(pad->control, "Count", delta) : 0;
        pad->caption = pad->control ? find_control(pad->control, "Caption", delta) : 0;
        pad->winner = pad->control ? find_control(pad->control, "Winner", delta) : 0;
        pad->map = 0;
        pad->shown = (unsigned)-1;
        pad->visible = 0;
        boss_visible(pad->control, 0, delta);
    }
    s->sense_objective_tick = 0;
    s->supply_badge = find_control(root, "SolSupplierBadge", delta);
    s->supply_badge_level = s->supply_badge ? find_control(s->supply_badge, "Level", delta) : 0;
    s->supply_displayed = 0;
    void *pulses = find_control(root, "SolSupplyPulses", delta);
    void *suppliers = find_control(root, "SolSupplierTeam", delta);
    s->supplier_drawn = 0;
    for (unsigned i = 0; i < SUPPLY_PULSES; ++i) {
        char mark[] = "Supplier00";
        mark[8] += i / 10;
        mark[9] += i % 10;
        s->supplier_controls[i] = suppliers ? find_control(suppliers, mark, delta) : 0;
        char name[] = "Pulse00";
        name[5] += i / 10;
        name[6] += i % 10;
        SupplyPulse *pulse = &s->supply_pulses[i];
        pulse->control = pulses ? find_control(pulses, name, delta) : 0;
        pulse->opacity = hud_opacity(delta, pulse->control);
    }
    void *abilities = find_control(root, "SolRangeAbilities", delta);
    void *passives = find_control(root, "SolSensePassives", delta);
    for (unsigned slot = 0; slot < 7; slot++) {
        char name[] = "Slot0";
        name[4] += slot < 4 ? slot : slot - 4;
        void *panel = slot < 4 ? abilities : passives;
        AbilitySlot *item = &s->abilities[slot];
        item->row = panel ? find_control(panel, name, delta) : 0;
        item->assigned_icon = 0;
        item->time = item->row ? find_control(item->row, "Time", delta) : 0;
        item->dim = item->row ? find_control(item->row, "Dim", delta) : 0;
        item->ready_frame = item->row ? find_control(item->row, "ReadyFrame", delta) : 0;
        item->busy_frame = item->row ? find_control(item->row, "BusyFrame", delta) : 0;
        item->key = item->row ? find_control(item->row, "Key", delta) : 0;
        item->icon = item->row ? find_control(item->row, "Icon", delta) : 0;
        item->shown = UINT32_MAX;
    }
    s->aim_time_label = find_control(root, "SolAimTime", delta);
    s->aim_tenths = 0;
    s->autocannon_hud = find_control(root, "SolAutocannonHeat", delta);
    for (unsigned layer = 0; layer < 2u; ++layer) {
        void *fill = s->autocannon_hud
            ? find_control(s->autocannon_hud, layer ? "Locked" : "Warm", delta) : 0;
        s->autocannon_fill[layer] = fill;
        for (unsigned i = 0; i < HEAT_ARC_SEGMENTS; ++i) {
            char name[] = "Segment00";
            name[7] += i / 10u;
            name[8] += i % 10u;
            void *segment = fill ? find_control(fill, name, delta) : 0;
            s->autocannon_bars[layer][i] = segment;
            boss_visible(segment, 0, delta);
        }
        s->autocannon_heat_drawn[layer] = 0.f;
    }
    autocannon_hud(delta, s);
    s->magazine_hud = find_control(root, "SolMagazine", delta);
    s->magazine_fill = s->magazine_hud ? find_control(s->magazine_hud, "Track/Fill", delta) : 0;
    s->magazine_count = s->magazine_hud ? find_control(s->magazine_hud, "Count", delta) : 0;
    s->magazine_stock = 0;
    s->magazine_applied = 0;
    magazine_hud(delta, s, clock_ms(delta));
    s->hydro_hud = find_control(root, "SolHydroHUD", delta);
    s->hydro_active_layer = s->hydro_hud ? find_control(s->hydro_hud, "Active", delta) : 0;
    s->hydro_idle_layer = s->hydro_hud ? find_control(s->hydro_hud, "Idle", delta) : 0;
    s->hydro_left_deg = s->hydro_hud ? find_control(s->hydro_hud, "LeftDeg", delta) : 0;
    s->hydro_right_deg = s->hydro_hud ? find_control(s->hydro_hud, "RightDeg", delta) : 0;
    s->hydro_applied = UINT32_MAX;
    hydro_hud(delta, s);
    s->salvo_arc = find_control(root, "SolSalvoArc", delta);
    s->salvo_duration = s->salvo_lit = 0;
    if (s->salvo_arc) {
        boss_visible(s->salvo_arc, 0, delta);
        for (unsigned i = 0; i < 55u; ++i) {
            char name[8] = "Step0";
            if (i < 10u) {
                name[4] = (char)('0' + i);
                name[5] = 0;
            } else {
                name[4] = (char)('0' + (i / 10u));
                name[5] = (char)('0' + (i % 10u));
                name[6] = 0;
            }
            s->salvo_steps[i] = find_control(s->salvo_arc, name, delta);
            if (s->salvo_steps[i]) boss_visible(s->salvo_steps[i], 0, delta);
        }
    } else {
        __builtin_memset(s->salvo_steps, 0, sizeof(s->salvo_steps));
    }
    s->temporal_panel = find_control(root, "SolTimeHUD", delta);
    s->temporal_label = s->temporal_panel ? find_control(s->temporal_panel, "SolTimeValue", delta) : 0;
    s->temporal_hud = 0;
    boss_visible(s->temporal_panel, 0, delta);
    s->recovery_panel = find_control(root, "SolAutoRecovery", delta);
    s->recovery_label = s->recovery_panel ? find_control(s->recovery_panel, "Time", delta) : 0;
    for (unsigned i = 0; i < 3; ++i) {
        char name[] = "Ring1";
        name[4] += i;
        s->recovery_rings[i] = s->recovery_panel ? find_control(s->recovery_panel, name, delta) : 0;
    }
    update_recovery_warning(delta, s);
    s->peer_root = root;
    s->peer_clock = find_control(root, "SolTimeClock", delta);
    s->peer_hand = s->peer_hour = s->peer_opacity = 0;
    if (s->peer_clock) {
        s->peer_hand = find_control(s->peer_clock, "Hand", delta);
        s->peer_hour = find_control(s->peer_clock, "Hour", delta);
        s->peer_opacity = hud_opacity(delta, s->peer_clock);
        boss_visible(s->peer_clock, 0, delta);
    }
    __builtin_memset(s->team_panels, 0, sizeof(s->team_panels));
    if (s->peer_hidden_entity) temporal_roster(delta, s, s->peer_hidden_entity);
    s->role_picker = find_control(root, boss_picker_path, delta);
    s->role_value = s->role_picker ? find_control(s->role_picker, boss_role_path, delta) : 0;
    s->role_sent = s->role_value ? picker_value(s->role_value, delta) : 0;
    boss_visible(s->role_picker, s->role_state == 2, delta);
}

/* Bind early for the role picker during battle loading. */
BOSS_UI void *THISCALL boss_screen_root(void *package, void *result, const NativeString *name) {
    typedef void *(THISCALL *Get)(void *, void *, const NativeString *);
    uint32_t delta = sandbox_delta();
    void *returned = ((Get)(0xbd9410u + delta))(package, result, name);
    Sandbox *s = state(delta, 1);
    void *root = (void *)FIELD(result, 0);
    if (s && root) bind_battle_controls(delta, s, root);
    return returned;
}

/* Track the native read-only cards to give the interactive cards their own
 * panel during training selection. The regular countdown can use them again. */
BOSS_UI void *THISCALL boss_stock_panel(void *view, void *result, const NativeString *name) {
    typedef void *(THISCALL *Get)(void *, void *, const NativeString *);
    uint32_t delta = sandbox_delta();
    void *returned = ((Get)(0x1d3c640u + delta))(view, result, name);
    Sandbox *s = state(delta, 1);
    void *root = (void *)FIELD(result, 0);
    if (s && root && room_prefix(room_text(name), stock_boss_path)) {
        s->stock_boss_panel = root;
        if (s->role_state == 2) boss_visible(root, 0, delta);
    }
    return returned;
}

BOSS_UI static void boss_picker_message(uint32_t delta, const uint32_t *message) {
    Sandbox *s = state(delta, 1);
    if (!s || (s->thread && s->thread != thread_id()) || message[3] > 2) return;
    if (!s->thread) s->thread = thread_id();
    // Countdown can arrive before the local gun controller binds the Avatar.
    uint32_t token = message[3] ? message[2] : 0;
    if (s->role_token != token || s->role_state != message[3]) {
        s->role_token = token;
        s->role_state = message[3];
        s->role_keys = 0x3e; /* Require a fresh press after the picker opens. */
        s->role_sent = s->role_value ? picker_value(s->role_value, delta) : 0;
    }
    boss_visible(s->role_picker, s->role_state == 2, delta);
    boss_visible(s->stock_boss_panel, s->role_state != 2, delta);
}

BOSS_UI static void boss_respawn_menu(void *menu, uint32_t delta) {
    Sandbox *s = state(delta, 0);
    if (!s) return;
    void *button = find_control(menu, respawn_button_path, delta);
    if (!button) return;
    s->respawn_menu = menu;
    s->respawn_value = find_control(menu, respawn_value_path, delta);
    s->respawn_sent = s->respawn_value ? picker_value(s->respawn_value, delta) : 0;
    void *swap_button = find_control(menu, swap_button_path, delta);
    s->swap_value = swap_button && s->swap_token ? find_control(menu, swap_value_path, delta) : 0;
    s->swap_sent = s->swap_value ? picker_value(s->swap_value, delta) : 0;
    boss_visible(swap_button, s->swap_value != 0, delta);
    boss_visible(button, s->role_state == 1, delta);
    bind_target_picker(delta, s, menu);
}

BOSS_UI static void boss_picker_update(uint32_t delta, Sandbox *s) {
    typedef int16_t (STDCALL *Key)(int);
    quick_targets_update(delta, s);
    update_target_picker(delta, s);
    if (s->swap_value && picker_value(s->swap_value, delta) != s->swap_sent &&
            send_control_value(delta, s, CHANGE_TANK, (Vector){0, 0, 0}, 0)) {
        typedef void (THISCALL *Close)(void *);
        ((Close)(0x19e7580u + delta))(s->respawn_menu);
        s->swap_value = s->respawn_value = s->respawn_menu = 0;
        return;
    }
    if (s->role_state == 2 && foreground(delta, s)) {
        uint32_t value = s->role_value ? picker_value(s->role_value, delta) : 0;
        uint32_t choice = value != s->role_sent ? value % 10 : 0;
        uint32_t keys = 0;
        Key key = (Key)s->key_state;
        for (uint32_t number = 1; key && number <= 6; ++number) {
            uint32_t bit = 1u << number;
            if (key('0' + number) < 0) {
                keys |= bit;
                if (!choice && !(s->role_keys & bit)) choice = number;
            }
        }
        uint32_t encoded = choice == 6 ? 31 : choice;
        if (choice > 1 && s->role_picker) {
            void *field = find_control(s->role_picker, boss_level_path, delta);
            uint32_t level = field ? picker_value(field, delta) : 1;
            if (level >= 1 && level <= 5) encoded += choice == 6 ? level : level * 5;
        }
        if (!choice || (choice <= 6 &&
                send_control_value(delta, s, BOSS_PICK_ROLE, (Vector){0, 0, 0}, encoded))) {
            s->role_keys = keys;
            s->role_sent = value;
        }
    } else if (s->role_state == 1 && s->respawn_value) {
        uint32_t value = picker_value(s->respawn_value, delta);
        if (value != s->respawn_sent &&
                send_control_value(delta, s, BOSS_RESPAWN, (Vector){0, 0, 0}, 0)) {
            s->respawn_sent = value;
            typedef void (THISCALL *Close)(void *);
            ((Close)(0x19e7580u + delta))(s->respawn_menu);
            s->swap_value = s->respawn_menu = s->respawn_value = 0;
        }
    }
}

__attribute__((section(".late_sandbox"), noinline))
static void update_fov_label(void *label, uint8_t fov, uint32_t delta) {
    typedef void (THISCALL *Set)(void *, const NativeString *);
    NativeString text = {{0}, 0, 15};
    text.text[text.size++] = ' ';
    if (fov == 100) text.text[text.size++] = '1';
    text.text[text.size++] = '0' + (fov / 10) % 10;
    text.text[text.size++] = '0' + fov % 10;
    text.text[text.size++] = (char)0xc2;
    text.text[text.size++] = (char)0xb0;
    ((Set)(SB_SYM_UI_SET_TEXT + delta))(label, &text);
}

void *THISCALL sandbox_graphics_page(void *package, const NativeString *name) {
    typedef void *(THISCALL *Get)(void *, const NativeString *);
    typedef void (THISCALL *Refresh)(void *);
    uint32_t delta = sandbox_delta();
    void *page = ((Get)(0xbdcb30u + delta))(package, name);
    if (!page) return page;
    void *slider = find_control(page,
        "ScrollView/scrollContainerControl/SolbreakerMotionBlur/Background/Editor/SolbreakerBlurSlider", delta);
    void *label = slider ? find_control(slider, "SolbreakerBlurPercent", delta) : 0;
    Sandbox *s = state(delta, 1);
    if (slider && label && s) {
        s->settings_thread = thread_id();
        *(float *)((uintptr_t)slider + 0x15c) = (float)s->blur_percent;
        ((Refresh)(0xbf2550u + delta))(slider);
        update_blur_label(label, s->blur_percent, delta);
    }
    return page;
}

__attribute__((section(".late_sandbox"), noinline))
void *THISCALL sandbox_controls_page(void *package, const NativeString *name) {
    typedef void *(THISCALL *Get)(void *, const NativeString *);
    typedef void (THISCALL *Refresh)(void *);
    uint32_t delta = sandbox_delta();
    void *page = ((Get)(0xbdcb30u + delta))(package, name);
    if (!page) return page;
    void *row = find_control(page, "ScrollView/scrollContainerControl/SolbreakerFieldOfView", delta);
    void *slider = row ? find_control(row, "Slider", delta) : 0;
    void *label = row ? find_control(row, "ValueAndCaption/Value", delta) : 0;
    Sandbox *s = state(delta, 1);
    if (slider && label && s) {
        s->settings_thread = thread_id();
        *(float *)((uintptr_t)slider + 0x15c) = (float)s->fov;
        ((Refresh)(0xbf2550u + delta))(slider);
        update_fov_label(label, s->fov, delta);
    }
    return page;
}

__attribute__((section(".late_sandbox"), noinline))
static int fov_input(uint32_t delta, Sandbox *s, void *slider, unsigned phase) {
    if (!find_control(slider, "SolbreakerFovValue", delta)) return 0;
    void *row = (void *)FIELD(slider, 0x38);
    void *label = row ? find_control(row, "ValueAndCaption/Value", delta) : 0;
    if (!label) return 1;
    float value = *(float *)((uintptr_t)slider + 0x15c);
    if (!(value >= 40 && value <= 100)) return 1;
    uint8_t fov = (uint8_t)(value+.5f);
    if (phase == 3) {
        if (write_setting(delta, fov_path, fov_temp, &fov, sizeof(fov))) s->saved_fov = fov;
        else fov = s->saved_fov;
    }
    s->fov = fov;
    update_fov_label(label, fov, delta);
    return 1;
}

static void save_mouse_sensitivity(uint32_t delta, void *slider);

void THISCALL sandbox_blur_slider(void *slider, void *event) {
    typedef void (THISCALL *Input)(void *, void *);
    uint32_t delta = sandbox_delta();
    ((Input)(0xbe0b10u + delta))(slider, event);
    if (!event || (FIELD(event, 0x38) != 1 && FIELD(event, 0x38) != 2 &&
                   FIELD(event, 0x38) != 3)) return;
    if (FIELD(event, 0x38) == 3) save_mouse_sensitivity(delta, slider);
    if (setup_slider(delta, slider, FIELD(event, 0x38))) return;
    Sandbox *s = state(delta, 0);
    if (stats_slider(delta,s,slider,FIELD(event, 0x38))) return;
    if (!s || s->settings_thread != thread_id() || fov_input(delta, s, slider, FIELD(event, 0x38))) return;
    void *label = find_control(slider, "SolbreakerBlurPercent", delta);
    if (!label) return;
    float value = *(float *)((uintptr_t)slider + 0x15c);
    if (!(value >= 0 && value <= 100)) return;
    uint8_t percent = (uint8_t)(value+.5f);
    if (FIELD(event, 0x38) == 3 &&
        !write_setting(delta, blur_path, blur_temp, &percent, sizeof(percent)))
        percent = (uint8_t)s->blur_percent;
    if (FIELD(event, 0x38) == 3)
        s->blur_percent = percent;
    update_blur_label(label, percent, delta);
}

__attribute__((section(".late_sandbox"), noinline))
static void setup_save_description(uint32_t delta, void *view, NativeString *description) {
    Sandbox *s = state(delta, 0);
    if (!s || !s->setup.identity || description->size > 250) return;
    void *identity = find_control((void *)FIELD(view, 4), "**/SolSetupIdentity", delta);
    if (identity != s->setup.identity) return;
    static const char marker[] BOSS_DATA = "/custom1/";
    static const char hex[] BOSS_DATA = "0123456789abcdef";
    const char *original = room_text(description);
    char output[250+sizeof(marker)+2*sizeof(SetupProfile)];
    uint32_t length = 0;
    for (; length < description->size; ++length) output[length] = original[length];
    for (unsigned i = 0; i < sizeof(marker)-1; ++i) output[length++] = marker[i];
    const uint8_t *bytes = (const uint8_t *)&s->setup.profile;
    unsigned size = LEGACY_PROFILE_BYTES;
    for (unsigned i = 0; i < 2*EXTRA_TEAM_SLOTS; ++i)
        if (s->setup.profile.extra[i]) size = sizeof(SetupProfile);
    for (unsigned i = 0; i < size; ++i) {
        output[length++] = hex[bytes[i] >> 4];
        output[length++] = hex[bytes[i] & 15];
    }
    typedef void (THISCALL *Assign)(NativeString *, const char *, uint32_t);
    ((Assign)(0x6a63e0u + delta))(description, output, length);

}

static const char room_lineup_marker[] BOSS_DATA = "[lineup ";
static const char setup_hex_digits[] BOSS_DATA = "0123456789abcdef";

__attribute__((section(".late_sandbox"), noinline))
static const char *setup_read_room_tag(const char *text, RoomLineup *lineup) {
    if (!room_prefix(text, room_lineup_marker)) return text;
    const char *cursor = text + sizeof(room_lineup_marker)-1;
    RoomLineup decoded;
    __builtin_memset(&decoded, 255, sizeof(decoded));
    uint8_t *bytes = (uint8_t *)&decoded;
    unsigned i = 0;
    for (; i < sizeof(decoded) && *cursor != ']'; ++i) {
        unsigned value = 0;
        for (unsigned digit = 0; digit < 2; ++digit) {
            unsigned j = 0;
            while (j < 16 && setup_hex_digits[j] != *cursor) ++j;
            if (j == 16) return text;
            value = 16*value + j;
            ++cursor;
        }
        bytes[i] = value;
    }
    if ((i != LEGACY_ROOM_BYTES && i != sizeof(decoded)) || decoded.custom > 1 || *cursor != ']') return text;
    if (lineup) *lineup = decoded;
    ++cursor;
    return *cursor == ' ' ? cursor+1 : cursor;
}

__attribute__((section(".late_sandbox"), noinline))
static void setup_load_room(uint32_t delta, void *view, const RoomLineup *lineup, int bots1, int bots2) {
    void *form = (void *)FIELD(view, 4);
    void *identity = form ? find_control(form, "**/SolSetupIdentity", delta) : 0;
    if (!identity) return;
    Sandbox *s = state(delta, 1);
    if (!s) return;
    SetupEditor *e = &s->setup;
    e->room_identity = identity;
    if (bots1 >= 0) {
        __builtin_memset(&e->lineup, 255, sizeof(e->lineup));
        e->lineup.custom = 0;
        for (unsigned i = 0; i < 14; ++i) {
            unsigned count = i < 7 ? (unsigned)bots1 : (unsigned)bots2;
            e->lineup.slots[i] = i%7 < count ? 0 : UINT32_MAX;
        }
    } else e->lineup = *lineup;
}

__attribute__((section(".late_sandbox"), noinline))
static unsigned setup_room_tag(uint32_t delta, void *view, char *output) {
    Sandbox *s = state(delta, 0);
    void *form = (void *)FIELD(view, 4);
    if (!s || !s->setup.room_identity || !form ||
        find_control(form, "**/SolSetupIdentity", delta) != s->setup.room_identity) return 0;
    unsigned length = 0;
    for (; length < sizeof(room_lineup_marker)-1; ++length)
        output[length] = room_lineup_marker[length];
    const uint8_t *bytes = (const uint8_t *)&s->setup.lineup;
    unsigned size = LEGACY_ROOM_BYTES;
    for (unsigned i = 0; i < 2*EXTRA_TEAM_SLOTS; ++i)
        if (s->setup.lineup.extra[i] != UINT32_MAX) size = sizeof(RoomLineup);
    for (unsigned i = 0; i < size; ++i) {
        output[length++] = setup_hex_digits[bytes[i] >> 4];
        output[length++] = setup_hex_digits[bytes[i] & 15];
    }
    output[length++] = ']';
    output[length++] = ' ';
    return length;
}

static unsigned setup_slot_index(const SetupEditor *e, unsigned team, unsigned index) {
    unsigned split = e->room ? 7 : 6;
    unsigned count = team ? 7 : split;
    return index < count ? team*split + index : split+7 + team*EXTRA_TEAM_SLOTS + index-count;
}

static uint32_t setup_get_slot(const SetupEditor *e, unsigned index) {
    if (e->room) return index < 14 ? e->lineup.slots[index] : e->lineup.extra[index-14];
    return index < 13 ? e->profile.slots[index] : e->profile.extra[index-13];
}

static void setup_set_slot(SetupEditor *e, unsigned index, uint32_t value) {
    if (e->room) {
        if (index < 14) e->lineup.slots[index] = value;
        else e->lineup.extra[index-14] = value;
    } else if (index < 13) e->profile.slots[index] = value;
    else e->profile.extra[index-13] = value;
}

__attribute__((section(".late_sandbox"), noinline))
static void *setup_body(uint32_t delta, void *form, const char *name) {
    void *panel = find_control(form, name, delta);
    return panel ? find_control(panel, "Middle/VerticalBox", delta) : 0;
}

__attribute__((section(".late_sandbox"), noinline))
static void setup_panel(uint32_t delta, void *form, unsigned which) {
    static const char names[][20] BOSS_DATA = {"SolSetupRoster", "SolSetupSlot", "SolSetupPresets",
                                              "SolTargetPicker", "SolTargetModules"};
    for (unsigned i = 0; i < sizeof(names)/sizeof(*names); ++i)
        boss_visible(find_control(form, names[i], delta), i+1 == which, delta);
}

__attribute__((section(".late_sandbox"), noinline))
static void setup_roster_labels(uint32_t delta, void *form, SetupEditor *editor) {
    void *body = setup_body(delta, form, "SolSetupRoster");
    if (!body) return;
    boss_visible(find_control(body, "AlliesSelected", delta), !editor->team, delta);
    boss_visible(find_control(body, "EnemiesSelected", delta), editor->team, delta);
    boss_visible(find_control(body, "YourTank", delta), !editor->team && !editor->room, delta);
    unsigned count = editor->limits[editor->team];
    boss_visible(find_control(body, "FillAllies", delta), count && !editor->team, delta);
    boss_visible(find_control(body, "FillEnemies", delta), count && editor->team, delta);
    target_text(delta, find_control(body, "Allies/Caption", delta),
                editor->room ? "Local/SbSetupTeam1" : "Local/SbSetupAllies", 1);
    target_text(delta, find_control(body, "Enemies/Caption", delta),
                editor->room ? "Local/SbSetupTeam2" : "Local/SbSetupEnemies", 1);
    unsigned custom = editor->room ? editor->lineup.custom : editor->profile.custom;
    target_text(delta, find_control(body, "Mode/Caption", delta),
                custom ? "Local/SbSetupCustom" : "Local/SbSetupAuto", 1);
    TargetPicker *p = &editor->picker;
    int loaded = target_catalog(delta, p);
    unsigned pages = count ? (count+LINEUP_PAGE_SIZE-1)/LINEUP_PAGE_SIZE : 1;
    char page_label[] = "1 / 1";
    page_label[0] += editor->page;
    page_label[4] += pages-1;
    void *label = find_control(body, "Page", delta);
    boss_visible(label, pages > 1, delta);
    if (pages > 1) target_text(delta, label, page_label, 0);
    boss_visible(find_control(body, "PrevPage", delta), editor->page > 0, delta);
    boss_visible(find_control(body, "NextPage", delta), editor->page+1 < pages, delta);
    char path[] = "Slot00";
    for (unsigned i = 0; i < LINEUP_PAGE_SIZE; ++i) {
        path[5] = '0' + i%10;
        void *button = find_control(body, path, delta);
        unsigned slot = editor->page*LINEUP_PAGE_SIZE+i;
        int show = slot < count;
        boss_visible(button, show, delta);
        if (!show || !button) continue;
        uint32_t value = setup_get_slot(editor, setup_slot_index(editor, editor->team, slot));
        if (editor->large && value == UINT32_MAX) value = 0;
        const char *key = value == UINT32_MAX ? "Local/SbSetupEmpty" :
            value == 0 ? "Local/SbSetupAutomatic" : "Local/SbSetupRandom";
        if (loaded && (value & 15) == 1) {
            for (unsigned j = 0; j < p->catalog->count; ++j) {
                const PickerEntry *row = &p->catalog->entry[j];
                if (row->id == (value & 65535) && !row->key[sizeof(row->key)-1]) {
                    key = row->key;
                    break;
                }
            }
        }
        target_text(delta, find_control(button, "Caption", delta), key, 1);
    }
}

__attribute__((section(".late_sandbox"), noinline))
static void setup_slot_labels(uint32_t delta, void *form, SetupEditor *editor) {
    void *body = setup_body(delta, form, "SolSetupSlot");
    if (!body) return;
    boss_visible(find_control(body, "Empty", delta), !editor->large, delta);
    char kind[] = "Local/SbSetupClass0";
    kind[sizeof(kind)-2] += editor->kind;
    target_text(delta, find_control(body, "Class/Caption", delta), kind, 1);
    char number[] = "10";
    const unsigned value = editor->tier;
    if (value < 10) {
        number[0] = '0' + value;
        number[1] = 0;
    }
    target_text(delta, find_control(body, "Tier/Caption", delta),
                value ? number : "Local/SbSetupTierAny", !value);
}

static const char setup_stat_names[TANK_STAT_COUNT][10] BOSS_DATA = {
    "Boost", "Reload", "Aim", "Accuracy", "Turret", "Hull", "Damage", "Health", "Brake", "Reverse", "Grip"
};

__attribute__((section(".late_sandbox"), noinline))
static void *setup_stat_control(uint32_t delta, void *body, unsigned index, const char *suffix) {
    char name[16];
    unsigned n = 0;
    while (setup_stat_names[index][n]) {
        name[n] = setup_stat_names[index][n];
        ++n;
    }
    unsigned j = 0;
    do { name[n+j] = suffix[j]; } while (suffix[j++]);
    return find_control(body, name, delta);
}

__attribute__((section(".late_sandbox"), noinline))
static void setup_preset_labels(uint32_t delta, void *form, SetupEditor *editor) {
    void *body = setup_body(delta, form, "SolSetupPresets");
    if (!body) return;
    unsigned selected = editor->preset;
    unsigned on = editor->profile.active == selected+1;
    target_text(delta, find_control(body, "State", delta),
                on ? "Local/SbSetupPresetOn" : "Local/SbSetupPresetOff", 1);
    target_text(delta, find_control(body, "Activate/Caption", delta),
                on ? "Local/SbSetupDeactivate" : "Local/SbSetupActivate", 1);
    target_text(delta, find_control(body, "Bots/Caption", delta),
                editor->profile.values[selected][TANK_STAT_COUNT] ?
                "Local/SbSetupBotsOn" : "Local/SbSetupBotsOff", 1);
    char path[] = "Preset0/Caption";
    for (unsigned i = 0; i < 4; ++i) {
        path[6] = '0'+i;
        char number[] = {'1'+i, 0, 0, 0};
        if (selected == i) {
            number[0] = '[';
            number[1] = '1'+i;
            number[2] = ']';
        }
        target_text(delta, find_control(body, path, delta), number, 0);
    }
    char group[] = "StatsGroup0";
    for (unsigned i = 0; i < 3; ++i) {
        group[sizeof(group)-2] = '0'+i;
        boss_visible(find_control(body, group, delta), i == editor->stat_group, delta);
    }
    static const uint8_t groups[TANK_STAT_COUNT] BOSS_DATA = {1, 0, 0, 0, 0, 1, 0, 2, 1, 1, 1};
    for (unsigned i = 0; i < TANK_STAT_COUNT; ++i) {
        int show = groups[i] == editor->stat_group;
        unsigned value = editor->profile.values[selected][i];
        void *slider = find_control(body, setup_stat_names[i], delta);
        boss_visible(slider, show, delta);
        if (show && slider) {
            *(float *)((uintptr_t)slider + 0x15c) = (float)value;
            ((void (THISCALL *)(void *))(0xbf2550u + delta))(slider);
        }
        void *label = setup_stat_control(delta, body, i, "Value");
        boss_visible(setup_stat_control(delta, body, i, "Label"), show, delta);
        boss_visible(label, show, delta);
        if (show && label) update_blur_label(label, value, delta);
    }
}

__attribute__((section(".late_sandbox"), noinline))
static void setup_assign(uint32_t delta, void *form, SetupEditor *e, uint32_t value) {
    if (e->room) e->lineup.custom = 1;
    else e->profile.custom = 1;
    setup_set_slot(e, e->slot, value);
    setup_roster_labels(delta, form, e);
    setup_panel(delta, form, 1);
}

__attribute__((section(".late_sandbox"), noinline))
static void setup_catalog_event(uint32_t delta, void *form, SetupEditor *e, unsigned action) {
    TargetPicker *p = &e->picker;
    if (action == 52) {
        setup_panel(delta, form, 2);
        return;
    }
    if (p->module_entry && ((action >= 16 && action < 38) || action == 155)) {
        if (action == 16) {
            p->module_entry = 0;
            setup_panel(delta, form, 4);
        } else if (action == 17 || action == 155) {
            uint32_t value = p->module_entry->id;
            for (unsigned slot = 0; slot < PICKER_SLOTS; ++slot)
                value |= p->module_selected[slot] << (16+4*slot);
            p->module_entry = 0;
            if (action == 155) {
                for (unsigned i = 0; i < e->limits[e->team]; ++i)
                    setup_set_slot(e, setup_slot_index(e, e->team, i), value);
                if (e->room) e->lineup.custom = 1;
                else e->profile.custom = 1;
                setup_roster_labels(delta, form, e);
                setup_panel(delta, form, 1);
            } else {
                setup_assign(delta, form, e, value);
            }
        } else {
            unsigned slot = (action-18)/MODULE_COLUMNS, column = (action-18)%MODULE_COLUMNS;
            if (column < target_modules(p, slot, 0)) {
                p->module_selected[slot] = column;
                if (slot == 1) p->module_selected[2] = 0;
                target_render_modules(delta, p);
            }
        }
        return;
    }
    if (!p->search || !target_catalog(delta, p)) return;
    int changed = target_query(delta, p);
    if (action >= 5 && action <= 7) {
        static const unsigned sizes[] BOSS_DATA = {10, 11, 5};
        unsigned i = action-5;
        if (i == 1) p->selected[1] = p->selected[1] ? p->selected[1]-1 : 10;
        else p->selected[i] = (p->selected[i]+1) % sizes[i];
        changed = 1;
    }
    if (changed) target_collect(p);
    if (action == 3 && p->page) --p->page;
    if (action == 4 && (p->page+1)*PICKER_ROWS < p->count) ++p->page;
    if (action >= 8 && action < 16 && !changed) {
        unsigned index = p->page*PICKER_ROWS + action-8;
        if (index < p->count) {
            p->module_entry = &p->catalog->entry[p->matches[index]];
            __builtin_memset(p->module_selected, 0, sizeof(p->module_selected));
            for (unsigned slot = 0; slot < PICKER_SLOTS; ++slot) {
                unsigned n = target_modules(p, slot, 0);
                if (n > 1) p->module_selected[slot] = n - 1;
            }
            target_text(delta, p->module_vehicle, p->module_entry->key, 1);
            target_render_modules(delta, p);
            setup_panel(delta, form, 5);
            return;
        }
    }
    target_render(delta, p);
}

__attribute__((section(".late_sandbox"), noinline))
static int setup_slider(uint32_t delta, void *slider, unsigned phase) {
    void *marker = find_control(slider, "SolSetupAction", delta);
    if (!marker) return 0;
    void *form = slider, *identity = 0;
    for (unsigned depth = 0; form && depth < 18 && !identity; ++depth) {
        form = (void *)FIELD(form, 0x38);
        if (form) identity = find_control(form, "SolSetupIdentity", delta);
    }
    if (!identity) return 1;
    Sandbox *s = state(delta, 1);
    if (!s) return 1;
    SetupEditor *e = &s->setup;
    unsigned action = picker_value(marker, delta);
    if (phase == 3 && (action == 101 || action == 103 || action == 106)) {
        e->room = action == 106;
        e->picker.module_entry = 0;
        if (e->room && e->room_identity != identity) {
            e->room_identity = identity;
            __builtin_memset(&e->lineup, 255, sizeof(e->lineup));
            e->lineup.custom = 0;
        }
    }
    if (!e->room && e->identity != identity) {
        e->identity = identity;
        __builtin_memset(&e->profile, 0, sizeof(e->profile));
        e->preset = e->profile.active ? e->profile.active-1 : 0;
        e->picker.module_entry = 0;
    }
    if (action >= 180 && action < 180+TANK_STAT_COUNT) {
        const unsigned index = action-180;
        float raw = *(float *)((uintptr_t)slider + 0x15c);
        if (raw >= 0 && raw <= 100) {
            unsigned value = (unsigned)(raw+.5f);
            if (phase == 3) e->profile.values[e->preset][index] = value;
            void *body = setup_body(delta, form, "SolSetupPresets");
            void *label = body ? setup_stat_control(delta, body, index, "Value") : 0;
            if (label) update_blur_label(label, value, delta);
        }
        return 1;
    }
    if (phase != 3) return 1;
    if (action == 101 || action == 106) {
        void *large = find_control(form, "SolSetupLarge", delta);
        e->large = large && picker_value(large, delta) == 1;
        e->limits[0] = e->room ? 7 : 6;
        e->limits[1] = 7;
        if (e->large) {
            void *allies = find_control(form, "SolSetupAllies", delta);
            void *enemies = find_control(form, "SolSetupEnemies", delta);
            unsigned first = allies ? picker_value(allies, delta) : 0;
            unsigned second = enemies ? picker_value(enemies, delta) : 0;
            e->limits[0] = first <= 28u+e->room ? first : 28u+e->room;
            e->limits[1] = second <= 29u ? second : 29u;
        }
        e->page = 0;
        setup_roster_labels(delta, form, e);
        setup_panel(delta, form, 1);
    } else if (action == 103) {
        setup_preset_labels(delta, form, e);
        setup_panel(delta, form, 3);
    } else if (action == 102) {
        setup_panel(delta, form, 0);
    } else if (action == 100) {
        if (e->room) e->lineup.custom ^= 1;
        else e->profile.custom ^= 1;
        setup_roster_labels(delta, form, e);
    } else if (action == 104 || action == 105) {
        unsigned team = action-104;
        for (unsigned i = 0; i < e->limits[team]; ++i)
            setup_set_slot(e, setup_slot_index(e, team, i), 2);
        if (e->room) e->lineup.custom = 1;
        else e->profile.custom = 1;
        setup_roster_labels(delta, form, e);
    } else if (action == 115 || action == 116) {
        if (e->team != action-115) {
            e->team = action-115;
            e->page = 0;
        }
        setup_roster_labels(delta, form, e);
    } else if (action == 117 || action == 118) {
        if (action == 117 && e->page) --e->page;
        if (action == 118 && (e->page+1)*LINEUP_PAGE_SIZE < e->limits[e->team]) ++e->page;
        setup_roster_labels(delta, form, e);
    } else if (action >= 120 && action < 120+LINEUP_PAGE_SIZE) {
        unsigned slot = e->page*LINEUP_PAGE_SIZE+action-120;
        if (slot >= e->limits[e->team]) return 1;
        e->slot = setup_slot_index(e, e->team, slot);
        uint32_t value = setup_get_slot(e, e->slot);
        unsigned random = (value & 15) == 2;
        e->tier = random ? (value>>4)&15 : 0;
        e->kind = random ? (value>>8)&15 : 0;
        if (e->tier > 10) e->tier = 0;
        if (e->kind > 4) e->kind = 0;
        setup_slot_labels(delta, form, e);
        setup_panel(delta, form, 2);
    } else if (action == 109) {
        TargetPicker *p = &e->picker;
        p->panel = find_control(form, "SolTargetPicker", delta);
        p->modules_panel = find_control(form, "SolTargetModules", delta);
        if (p->panel && p->modules_panel && bind_picker_controls(delta,p)) {
            p->module_entry = 0;
            target_catalog(delta, p);
            target_query(delta,p);
            target_collect(p);
            target_render(delta,p);
            setup_panel(delta, form, 4);
        }
    } else if (action == 110 || action == 111) {
        if (action == 110) e->tier = e->tier ? e->tier-1 : 10;
        else e->kind = (e->kind+1) % 5;
        setup_slot_labels(delta, form, e);
    } else if (action == 108 || action == 112 || action == 113) {
        if (action == 113 && e->large) return 1;
        uint32_t value = action == 108 ? 0 : action == 113 ? UINT32_MAX :
                         2 | e->tier<<4 | e->kind<<8;
        setup_assign(delta, form, e, value);
    } else if (action == 114) {
        setup_panel(delta, form, 1);
    } else if (action >= 140 && action <= 147) {
        if (action < 144) e->preset = action-140;
        else if (action == 145) e->profile.active = e->profile.active == e->preset+1 ? 0 : e->preset+1;
        else if (action == 146) e->profile.values[e->preset][TANK_STAT_COUNT] ^= 1;
        else if (action == 147)
            __builtin_memset(e->profile.values[e->preset], 0, sizeof(e->profile.values[e->preset]));
        setup_preset_labels(delta, form, e);
    } else if (action >= 150 && action <= 152) {
        e->stat_group = action-150;
        setup_preset_labels(delta, form, e);
    } else {
        setup_catalog_event(delta, form, e, action);
    }
    return 1;
}

__attribute__((section(".late_sandbox"), used, noinline))
#ifdef SOLBREAKER_DLL
SB_ASM_USED void setup_receive(void *view, uint32_t index, uint32_t word) {
#else
SB_ASM_USED static void setup_receive(void *view, uint32_t index, uint32_t word) {
#endif
    uint32_t delta = sandbox_delta();
    if (!view) return;
    void *form = (void *)FIELD(view, 4);
    void *identity = form ? find_control(form, "**/SolSetupIdentity", delta) : 0;
    if (!identity) return;
    Sandbox *s = state(delta, 1);
    if (!s) return;
    SetupEditor *e = &s->setup;
    if (!index) {
        __builtin_memset(&e->profile, 0, sizeof(e->profile));
        e->identity = identity;
        e->received = 0;
        e->picker.module_entry = 0;
    }
    if (e->identity != identity || index != e->received) return;
    unsigned offset = index*4;
    uint8_t *data = (uint8_t *)&e->profile;
    for (unsigned i = 0; i < 4 && offset+i < sizeof(SetupProfile); ++i)
        data[offset+i] = word >> (8*i);
    ++e->received;
    if (e->received == (LEGACY_PROFILE_BYTES+3)/4 || e->received == (sizeof(SetupProfile)+3)/4) {
        if (e->profile.active > 4 || e->profile.custom > 1)
            __builtin_memset(&e->profile, 0, sizeof(e->profile));
        e->preset = e->profile.active ? e->profile.active-1 : 0;
    }
}

/* Keep the stock PC controls local even if the account options are rebuilt. */
#define CONTROL_TOGGLES 4
#define CONTROL_SLIDERS 2
#define CONTROLS_MAGIC 0x31434253u /* SBC1 */
typedef struct {
    uint32_t magic, valid, toggles;
    float sensitivity[CONTROL_SLIDERS];
} SavedControls;

static const char controls_path[] BOSS_DATA = "..\\documents\\solbreaker-controls.bin";
static const char controls_temp[] BOSS_DATA = "..\\documents\\solbreaker-controls.tmp";
static const char zoom_path[] BOSS_DATA = "..\\documents\\solbreaker-sniper-zoom.bin";
static const char control_names[][30] BOSS_DATA = {
    "SmartZoom", "InvertedZoom", "InvertedMouse", "BackwardZoom",
    "MouseSensitivity", "MouseSensitivityInSnipperMode",
};

__attribute__((section(".late_sandbox"), noinline))
static int control_index(void *control) {
    for (unsigned depth = 0; control && depth < 5; depth++, control = (void *)FIELD(control, 0x38)) {
        const char *name = (const char *)FIELD(control, 0x30);
        if (!name) continue;
        for (unsigned index = 0; index < CONTROL_TOGGLES+CONTROL_SLIDERS; index++) {
            const char *expected = control_names[index];
            unsigned i = 0;
            while (expected[i] && expected[i] == name[i]) i++;
            if (!expected[i] && !name[i]) return (int)index;
        }
    }
    return -1;
}

__attribute__((section(".late_sandbox"), noinline))
static void load_controls(uint32_t delta, SavedControls *settings) {
    if (read_setting(delta, controls_path, settings, sizeof(*settings)) &&
            settings->magic == CONTROLS_MAGIC) return;
    *settings = (SavedControls){.magic = CONTROLS_MAGIC};
    uint8_t value;
    if (read_setting(delta, zoom_path, &value, sizeof(value)) && value <= 1) {
        settings->valid = 1;
        settings->toggles = value;
    }
}

__attribute__((section(".late_sandbox"), noinline))
static void save_mouse_sensitivity(uint32_t delta, void *slider) {
    int index = control_index(slider);
    if (index < CONTROL_TOGGLES) return;
    float value = *(const float *)((uintptr_t)slider + 0x15c);
    if (!(value >= .049f && value <= 1.501f)) return;
    SavedControls settings;
    load_controls(delta, &settings);
    settings.valid |= 1u << index;
    settings.sensitivity[index-CONTROL_TOGGLES] = value;
    write_setting(delta, controls_path, controls_temp, &settings, sizeof(settings));
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_zoom_changed(void *toggle, unsigned event, void *input) {
    uint32_t delta = sandbox_delta();
    typedef void (THISCALL *SendEvent)(void *, unsigned, void *);
    int index = control_index(toggle);
    uint8_t value = *(const uint8_t *)((uintptr_t)toggle + 0x14c);
    if (index >= 0 && index < CONTROL_TOGGLES && value <= 1) {
        SavedControls settings;
        load_controls(delta, &settings);
        uint32_t bit = 1u << index;
        settings.valid |= bit;
        /* Native switch position is the inverse of its boolean option. */
        settings.toggles = (settings.toggles & ~bit) | (value ? 0 : bit);
        write_setting(delta, controls_path, controls_temp, &settings, sizeof(settings));
    }
    ((SendEvent)(0xbeae50u + delta))(toggle, event, input);
}

__attribute__((section(".late_sandbox"), used, noinline))
SB_ASM_USED static int zoom_migrate(void *options) {
    uint32_t delta = sandbox_delta();
    SavedControls settings;
    load_controls(delta, &settings);
    typedef void (THISCALL *SetBool)(void *, const NativeString *, unsigned);
    typedef void (THISCALL *SetFloat)(void *, const NativeString *, float);
    typedef void (THISCALL *String)(NativeString *, const char *);
    typedef void (THISCALL *Destroy)(NativeString *);
    for (unsigned i = 0; i < CONTROL_TOGGLES+CONTROL_SLIDERS; i++) {
        if (!(settings.valid & (1u << i))) continue;
        NativeString key;
        ((String)(0x69cd90u + delta))(&key, control_names[i]);
        if (i < CONTROL_TOGGLES) {
            ((SetBool)(0x123e310u + delta))(options, &key, (settings.toggles >> i) & 1);
        } else {
            float value = settings.sensitivity[i-CONTROL_TOGGLES];
            if (value >= .05f && value <= 1.5f)
                ((SetFloat)(0x123edd0u + delta))(options, &key, value);
        }
        ((Destroy)(0x69cce0u + delta))(&key);
    }
    return settings.valid & 1;
}

/* Account method 41 has finished notifying its native options listeners.
 * Keep the local PC controls authoritative across a reconnect or server swap. */
__attribute__((section(".late_sandbox"), used, noinline))
SB_ASM_USED static void restore_session_controls(void) {
    uint32_t delta = sandbox_delta();
    void *layout = keyboard_layout(delta);
    if (layout) {
        restore_keyboard(delta, layout);
        seed_bindings(delta, layout, 1);
    }
    uint32_t game = FIELD(0x0478a10cu + delta, 0);
    uint32_t desktop = game ? FIELD(game, 0x48) : 0;
    if (desktop && FIELD(desktop, 0) == 0x38b8fa8u + delta)
        zoom_migrate((void *)desktop);
}

#ifdef SOLBREAKER_DLL
__asm__(
    ".text\n"
    ".globl _sandbox_options_loaded\n"
    "_sandbox_options_loaded:\n"
    "pushal\n"
    "call _restore_session_controls\n"
    "popal\n"
    "movb $0x2e, -0x4(%ebp)\n"
    SB_JMP_ATT(0x16a5e6b)
);

__asm__(
    ".text\n"
    ".globl _sandbox_zoom_migration\n"
    "_sandbox_zoom_migration:\n"
    "pushal\n"
    "pushl %edi\n"
    "call _zoom_migrate\n"
    "addl $4, %esp\n"
    "testl %eax, %eax\n"
    "jz 1f\n"
    "movb $0, -0x5d(%ebp)\n"
    "1: popal\n"
    "cmpb $0, -0x5d(%ebp)\n"
    "movl $0, -0x18(%ebp)\n"
    SB_JMP_ATT(0x1c5f672)
);

static const float g_minimap_1024[2] __attribute__((used)) = {1024.0f, 1024.0f};
__asm__(
    ".text\n"
    ".globl _sandbox_minimap_extent\n"
    "_sandbox_minimap_extent:\n"
    "pushfl\n"
    "pushal\n"
    "movl _g_sb_game_delta, %eax\n"
    "leal 0x1676b1f(%eax), %ecx\n"
    "cmpl %ecx, 4(%ebp)\n"
    "jne 2f\n"
    "movl (%ebp), %edx\n"
    "movl -0x64(%edx), %edx\n"
    "testl %edx, %edx\n"
    "jz 2f\n"
    "movl 0x120(%edx), %edx\n"
    "testl %edx, %edx\n"
    "jz 2f\n"
    "leal 0x3869cb4(%eax), %ecx\n"
    "cmpl %ecx, (%edx)\n"
    "jne 2f\n"
    "movl 0x2c(%edx), %edx\n"
    "testl %edx, %edx\n"
    "jz 2f\n"
    "leal 0x385fa3c(%eax), %ecx\n"
    "cmpl %ecx, (%edx)\n"
    "jne 2f\n"
    "cmpw $107, 0x14c(%edx)\n"
    "jne 2f\n"
    "movl $_g_minimap_1024, 52(%esp)\n"
    "2: popal\n"
    "popfl\n"
    SB_JMP_ATT(0x1de2110)
);
#else
__asm__(
    ".section .late_sandbox,\"ax\"\n"
    ".globl sandbox_options_loaded\n"
    "sandbox_options_loaded:\n"
    "pushal\n"
    "call restore_session_controls\n"
    "popal\n"
    "movb $0x2e, -0x4(%ebp)\n"
    "jmp 0x16a5e6b\n"
    ".text\n"
);

__asm__(
    ".section .late_sandbox,\"ax\"\n"
    ".globl sandbox_zoom_migration\n"
    "sandbox_zoom_migration:\n"
    "pushal\n"
    "pushl %edi\n"
    "call zoom_migrate\n"
    "addl $4, %esp\n"
    "testl %eax, %eax\n"
    "jz 1f\n"
    "movb $0, -0x5d(%ebp)\n"
    "1: popal\n"
    "cmpb $0, -0x5d(%ebp)\n"
    "movl $0, -0x18(%ebp)\n"
    "jmp 0x1c5f672\n"
    ".text\n"
);

/* The HUD passes a fixed 600 m world size to MinimapObjectsViewImpl.
 * At this call site the parent frame supplies AvatarContextBattle through
 * its +0x120 field. Substitute the larger extent only for the local range. */
__asm__(
    ".section .late_sandbox,\"ax\"\n"
    ".globl sandbox_minimap_extent\n"
    "sandbox_minimap_extent:\n"
    "pushfl\n"
    "pushal\n"
    "call sandbox_delta\n"
    "leal 0x1676b1f(%eax), %ecx\n"
    "cmpl %ecx, 4(%ebp)\n"
    "jne 2f\n"
    "movl (%ebp), %edx\n"
    "movl -0x64(%edx), %edx\n"
    "testl %edx, %edx\n"
    "jz 2f\n"
    "movl 0x120(%edx), %edx\n"
    "testl %edx, %edx\n"
    "jz 2f\n"
    "leal 0x3869cb4(%eax), %ecx\n"
    "cmpl %ecx, (%edx)\n"
    "jne 2f\n"
    "movl 0x2c(%edx), %edx\n"
    "testl %edx, %edx\n"
    "jz 2f\n"
    "leal 0x385fa3c(%eax), %ecx\n"
    "cmpl %ecx, (%edx)\n"
    "jne 2f\n"
    "cmpw $107, 0x14c(%edx)\n"
    "jne 2f\n"
    "call 1f\n"
    "1: popl %edx\n"
    "addl $(3f-1b), %edx\n"
    "movl %edx, 52(%esp)\n"
    "2: popal\n"
    "popfl\n"
    "jmp 0x1de2110\n"
    ".balign 4\n"
    "3: .float 1024.0, 1024.0\n"
    ".text\n"
);
#endif


/* Lightning (3, 4) and Laser (5) have separate prototype loaders.
 * Sense can use them outside the events that normally load them. */
__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_prepare_tracer_effects(void *system) {
    typedef void (THISCALL *Prepare)(void *);
    typedef void (THISCALL *PrepareOne)(void *, unsigned);
    uint32_t delta = sandbox_delta();
    ((Prepare)(0x1322240u + delta))(system);
    ((PrepareOne)(0x1321e70u + delta))(system, 3);
    ((PrepareOne)(0x1321e70u + delta))(system, 4);
    ((PrepareOne)(0x1321e70u + delta))(system, 5);
}

#ifdef SOLBREAKER_DLL
__asm__(
    ".text\n"
    ".globl _sandbox_optional_tracer_particle\n"
    "_sandbox_optional_tracer_particle:\n"
    "movl 0xc(%edi), %ecx\n"
    "testl %ecx, %ecx\n"
    "jnz 1f\n"
    SB_JMP_ATT(0x1324140)
    "1: pushl $0\n"
    SB_JMP_ATT(0x1324128)
);
#else
__asm__(
    ".pushsection .sense_effects,\"ax\"\n"
    ".globl sandbox_optional_tracer_particle\n"
    "sandbox_optional_tracer_particle:\n"
    /* A missing visual prototype must not abort a native impact. */
    "movl 0xc(%edi), %ecx\n"
    "testl %ecx, %ecx\n"
    "jz 0x1324140\n"
    "pushl $0\n"
    "jmp 0x1324128\n"
    ".popsection\n"
);
#endif

/* Both auras use the native 0x1c attachment list. Each modifier owns one
 * particle and its attached Wwise events for the lifetime of the aura. */
__attribute__((section(".late_sandbox"), noinline))
static void set_boss_aura(void *logic, unsigned index, int active) {
    typedef void **(THISCALL *EffectList)(void *, const int *);
    typedef void *(THISCALL *Component)(void *, uint32_t, int);
    typedef uint8_t (THISCALL *IsReady)(void *);
    typedef void (*EffectAction)(void *, int);
    uint32_t delta = sandbox_delta();
    void *vehicle = (void *)FIELD(logic, 0x74);
    if (!vehicle)
        return;
    int category = 0x1c;
    void *manager = (void *)FIELD(vehicle, 0x1b8);
    if (!manager)
        return;
    void **entries = ((EffectList)(0x6fd6a0u + delta))(manager, &category);
    const uint32_t *begin = entries[0], *end = entries[1];
    if (!begin || end - begin < (int)(3 * (index + 1)))
        return;
    void *node = (void *)begin[3 * index];
    ((EffectAction)(0x6edba0u + delta))(node, 1);
    if (!active)
        return;
    void *component = ((Component)(0xdb22e0u + delta))(node, FIELD(delta, 0x4726ac0), 0);
    if (component && ((IsReady)(0xe20160u + delta))(component))
        ((EffectAction)(0x6eda20u + delta))(node, 0);
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_start_healing_aura(void *logic) {
    set_boss_aura(logic, 0, 1);
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_start_supply_aura(void *logic) {
    set_boss_aura(logic, 1, 1);
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_stop_healing_aura(void *logic) {
    set_boss_aura(logic, 0, 0);
}

__attribute__((section(".late_sandbox"), noinline))
void THISCALL sandbox_stop_supply_aura(void *logic) {
    set_boss_aura(logic, 1, 0);
}


static inline uint32_t sense_sound_name(uint32_t delta, void *sound) {
    const uint32_t wwise_vtable = 0x3a2a5f4u + delta;
    if (!sound)
        return 0;
    if (FIELD(sound, 0) == 0x3a2a794u + delta) {
        /* Hybrid events retain separate Wwise and FMOD children. */
        void *child = (void *)FIELD(sound, 0x24);
        sound = child && FIELD(child, 0) == wwise_vtable ? child : (void *)FIELD(sound, 0x28);
    }
    return sound && FIELD(sound, 0) == wwise_vtable ? FIELD(sound, 0x34) : 0;
}

/* The stock boost handlers reuse the first entry in the vehicle sound
 * component. Sense can roll both boosts, so bind one event per cue and
 * start or stop that event without changing the other boost's sound. */
__attribute__((section(".sense_effects"), noinline))
static void sense_boost_effect(uint32_t delta, void *model, void *sound_template,
        unsigned category, int active) {
    typedef void (THISCALL *Particles)(void *, unsigned, int);
    typedef void *(THISCALL *Component)(void *, uint32_t, int);
    typedef void *(THISCALL *SoundFactory)(void *, const void *, const void *);
    typedef void (THISCALL *AddSound)(void *, void *, unsigned, const void *);
    typedef void (THISCALL *Trigger)(void *);
    typedef void (THISCALL *Stop)(void *, int);
    ((Particles)((active ? 0x7cae60u : 0x7cb260u) + delta))(model, category, 0);
    uint32_t sound_name = sense_sound_name(delta, sound_template);
    if (!sound_name)
        return;
    void *sound_component = ((Component)((active ? 0xdb7680u : 0xdb22e0u) + delta))(
        model, FIELD(delta, 0x47299b0u), 0);
    if (!sound_component)
        return;
    const uint32_t *begin = (const uint32_t *)FIELD(sound_component, 0x10);
    const uint32_t *end = (const uint32_t *)FIELD(sound_component, 0x14);
    for (const uint32_t *entry = begin; entry && entry < end; entry += 6) {
        void *sound = (void *)entry[1];
        if (sense_sound_name(delta, sound) != sound_name)
            continue;
        uint32_t sound_vtable = FIELD(sound, 0);
        if (active)
            ((Trigger)FIELD(sound_vtable, 0x14))(sound);
        else
            ((Stop)FIELD(sound_vtable, 0x18))(sound, 0);
        return;
    }
    if (!active)
        return;
    void *factory = (void *)FIELD(delta, 0x4729940u);
    if (!factory)
        return;
    const void *name = (void *)((category == 16 ? 0x479943cu : 0x47993f8u) + delta);
    void *sound = ((SoundFactory)FIELD(FIELD(factory, 0), 0x0c))(
        factory, name, (const void *)(0x472671cu + delta));
    if (!sound)
        return;
    if (sense_sound_name(delta, sound) == sound_name) {
        ((AddSound)(0xd92240u + delta))(sound_component, sound, FIELD(delta, 0x37e79d4u),
                                      (const void *)(0x41e53b0u + delta));
        ((Trigger)FIELD(FIELD(sound, 0), 0x14))(sound);
    }
    ((Trigger)(0x941a80u + delta))(sound);
}

/* These stock handlers expose separate start and stop methods. The short
 * effect event carries Sense's explicit edge and is also recorded in replays. */
__attribute__((section(".sense_effects"), noinline))
void THISCALL sense_timed_equipment_effect(void *handler, const uint32_t *entity,
        const uint32_t *compact_id, const int32_t *argument) {
    typedef void *(THISCALL *Repository)(void *);
    typedef void *(THISCALL *FindVehicle)(void *, uint32_t);
    typedef void (THISCALL *Effect)(void *, void *);
    if (*argument == 2 || *argument == 3) {
        uint32_t delta = sandbox_delta();
        Sandbox *s = state(delta, 0);
        /* Fake Death and Sacrifice capture the battle context. Boost
         * handlers capture audio, so use AvatarGameLogic's battle context
         * at +0x1f8, as the stock lookup at 0x1739a1b does. */
        int captures_avatar = *compact_id == 0x26fbu || *compact_id == 0x16fbu;
        void *context = captures_avatar ? (void *)FIELD(handler, 4)
                                        : (s && s->avatar ? (void *)FIELD(s->avatar, 0x1f8) : 0);
        if (!context)
            return;
        void *repository = ((Repository)FIELD(FIELD(context, 0), 0x30))(context);
        void *vehicle = repository ? ((FindVehicle)(0x16f1d70u + delta))(repository, *entity) : 0;
        if (!vehicle || !FIELD(vehicle, 0x74))
            return;
        if (!captures_avatar) {
            unsigned category = *compact_id == 0x15fbu ? 16 : 17;
            sense_boost_effect(delta, (void *)FIELD(vehicle, 0x74), (void *)FIELD(handler, 4),
                               category, *argument == 2);
            return;
        }
        uintptr_t methods = FIELD(handler, 0);
        ((Effect)FIELD(methods, 4 * (*argument - 2)))(handler, vehicle);
    }
}

#ifdef SOLBREAKER_DLL
void THISCALL sense_sacrifice_effect(void *handler, const uint32_t *entity,
        const uint32_t *compact_id, const int32_t *argument) {
    sense_timed_equipment_effect(handler, entity, compact_id, argument);
}

__asm__(
    ".text\n"
    ".globl _sense_lightning_effect\n"
    "_sense_lightning_effect:\n"
    "cmpl $21, 0x158(%eax)\n"
    "jne 1f\n"
    "cmpl $1, 0x194(%eax)\n"
    "jne 1f\n"
    SB_JMP_ATT(0x1ca9e50)
    "1: leal 0x15c(%eax), %ecx\n"
    "movl _g_sb_game_delta, %eax\n"
    "addl $0x1613e70, %eax\n"
    "call *%eax\n"
    "testb %al, %al\n"
    "jnz 2f\n"
    SB_JMP_ATT(0x1ca9e7f)
    "2:\n"
    SB_JMP_ATT(0x1ca9e50)

    ".globl _sense_hell_effects\n"
    "_sense_hell_effects:\n"
    "cmpl $21, 0x158(%eax)\n"
    "jne 1f\n"
    "cmpl $1, 0x194(%eax)\n"
    "jne 1f\n"
    SB_JMP_ATT(0x1623625)
    "1: cmpl $2, 0x194(%eax)\n"
    SB_JMP_ATT(0x162361f)

    ".globl _sense_lunar_effects\n"
    "_sense_lunar_effects:\n"
    "cmpl $21, 0x158(%eax)\n"
    "jne 1f\n"
    "cmpl $1, 0x194(%eax)\n"
    "jne 1f\n"
    SB_JMP_ATT(0x16246c9)
    "1: cmpl $3, 0x194(%eax)\n"
    SB_JMP_ATT(0x16246c3)

    ".globl _sense_boss_effects\n"
    "_sense_boss_effects:\n"
    "cmpl $21, 0x158(%eax)\n"
    "jne 1f\n"
    "cmpl $1, 0x194(%eax)\n"
    "jne 1f\n"
    SB_JMP_ATT(0x16247d6)
    "1: pushl $0x0ae4f8d1\n"
    SB_JMP_ATT(0x16247a2)
);
#else
void THISCALL sense_sacrifice_effect(void *handler, const uint32_t *entity,
        const uint32_t *compact_id, const int32_t *argument)
        __attribute__((alias("sense_timed_equipment_effect")));

/* ClientArena stores Avatar.gameMode at +0x158 (0x160eafb, 0x160468e).
 * Sense announces virtual (21) with the arcade catalogue (1). Extend only
 * that combination in the stock extra-effect registry. Its remaining mode
 * consumers, including the match/results HUD, keep their original values. */
__asm__(
    ".pushsection .sense_effects,\"ax\"\n"
    ".globl sense_lightning_effect\n"
    "sense_lightning_effect:\n"
    /* TracerManager normally accepts lightning only with the original
     * event capability. Sense uses the same scene under virtual/arcade. */
    "cmpl $21, 0x158(%eax)\n"
    "jne 1f\n"
    "cmpl $1, 0x194(%eax)\n"
    "je 0x1ca9e50\n"
    "1: leal 0x15c(%eax), %ecx\n"
    "call 0x1613e70\n"
    "testb %al, %al\n"
    "jz 0x1ca9e7f\n"
    "jmp 0x1ca9e50\n"
    ".popsection\n"
);

__asm__(
    ".pushsection .sense_effects,\"ax\"\n"
    ".globl sense_hell_effects\n"
    "sense_hell_effects:\n"
    "cmpl $21, 0x158(%eax)\n"
    "jne 1f\n"
    "cmpl $1, 0x194(%eax)\n"
    "je 0x1623625\n"
    "1: cmpl $2, 0x194(%eax)\n"
    "jmp 0x162361f\n"

    ".globl sense_lunar_effects\n"
    "sense_lunar_effects:\n"
    "cmpl $21, 0x158(%eax)\n"
    "jne 1f\n"
    "cmpl $1, 0x194(%eax)\n"
    "je 0x16246c9\n"
    "1: cmpl $3, 0x194(%eax)\n"
    "jmp 0x16246c3\n"

    ".globl sense_boss_effects\n"
    "sense_boss_effects:\n"
    "cmpl $21, 0x158(%eax)\n"
    "jne 1f\n"
    "cmpl $1, 0x194(%eax)\n"
    "je 0x16247d6\n"
    "1: pushl $0x0ae4f8d1\n"
    "jmp 0x16247a2\n"
    ".popsection\n"
);
#endif

#include "sense_item_input.inc"
#include "sense_attachment.inc"
#include "sense_vfx.inc"
#include "sense_audio.inc"

#ifdef SOLBREAKER_DLL
/* Use the native 1P/3P gun. Post the separate launch sound just once per
 * missile or pod pair. Other aircraft must never change the pilot's mix. */
static void jet_weapon_sound(uint32_t delta, uint32_t shot, uint32_t flags, Vector origin) {
    typedef uint32_t (*Register)(uint64_t);
    typedef uint32_t (*SetPosition)(uint64_t, const SenseAudioTransform *);
    typedef uint32_t (*Post)(uint32_t, uint64_t, uint32_t, void *, void *, uint32_t, void *, uint32_t);
    typedef uint32_t (*Unregister)(uint64_t);
    if (!((SenseAudioInitialized)(0x265e5a0u + delta))()) return;
    if (flags == 5u) {
        sb_a10_weapon_mix(0);
        return;
    }
    uint64_t object = UINT64_C(0x53424a5400000000) | shot;
    if (((Register)(0x2661190u + delta))(object) != 1u) return;
    SenseAudioTransform pose = {.front = {0, 1, 0}, .top = {0, 0, -1},
                                .position = {origin.x, origin.z, -origin.y}};
    if (flags & 1u) {
        /* Don't pan or attenuate the pilot's weapon as the sniper camera
         * pulls back after a launch. Keep other aircraft at the hardpoint. */
        typedef uint32_t (*Listeners)(uint64_t, uint64_t *, uint32_t *);
        typedef uint32_t (*ListenerPosition)(uint64_t, SenseAudioTransform *);
        uint64_t listener = 0;
        uint32_t count = 1;
        if (((Listeners)(0x2665710u + delta))(object, &listener, &count) == 1u && count)
            ((ListenerPosition)(0x2665630u + delta))(listener, &pose);
    }
    ((SetPosition)(0x2663310u + delta))(object, &pose);
    /* Wwise FNV-1 of guns/tow/a10_pc and guns/tow/a10_npc. */
    uint32_t event = (flags & 1u) ? 0x4367827cu : 0x6f2842c0u;
    uint32_t playing = ((Post)(0x265f1b0u + delta))(event, object, 0, 0, 0, 0, 0, 0);
    if (playing && (flags & 1u)) sb_a10_weapon_mix(1);
    ((Unregister)(0x2664b70u + delta))(object);
}
#endif
