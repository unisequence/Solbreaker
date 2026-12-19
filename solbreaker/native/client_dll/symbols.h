/* Named 11.21.0.1235_7376187 game function and vtable addresses (ImageBase 0x400000). */
#ifndef SOLBREAKER_SYMBOLS_H
#define SOLBREAKER_SYMBOLS_H

/* Core string & input / keyboard layout functions */
#define SB_SYM_STRING_COPY           0x006A5120u
#define SB_SYM_LOAD_KEYBOARD         0x011DE9F0u
#define SB_SYM_SAVE_KEYBOARD         0x0120EBE0u
#define SB_SYM_CONTROLS_MIGRATE      0x01232A20u
#define SB_SYM_CONTROLS_RESET        0x01232AB0u
#define SB_SYM_BIND_ACTION           0x0123C830u
#define SB_SYM_CONTROLS_SET_VERSION  0x0123DD70u

/* Graphics / UI helpers */
#define SB_SYM_UI_FIND_CONTROL       0x00921D50u
#define SB_SYM_UI_SET_TEXT           0x00AB01F0u

/* Avatar base mailbox / Mercury stream */
#define SB_SYM_MAILBOX_BEGIN         0x0280DC00u
#define SB_SYM_STREAM_RESERVE        0x0282E650u
#define SB_SYM_CHANNEL_VTABLE        0x039DE150u
#define SB_SYM_CHANNEL_SEND          0x028097B0u
#define SB_SYM_STREAM_VTABLE         0x039E2FB8u

/* Kernel32 IAT slots */
#define SB_SYM_IAT_GET_MODULE_HANDLE 0x036EF08Cu
#define SB_SYM_IAT_GET_PROC_ADDRESS  0x036EF1C0u

/* Tank chassis wheel animation / DAVA SkeletonComponent */
#define SB_SYM_CHASSIS_VT_PROC       0x0371EFA8u
#define SB_SYM_CHASSIS_PROCESS       0x00876130u
#define SB_SYM_CHASSIS_VISIBLE_TYPE  0x04671AF4u
#define SB_SYM_CHASSIS_MOTION_TYPE   0x04672FC0u
#define SB_SYM_WHEELS_UPDATE_CALL    0x00876311u
#define SB_SYM_WHEELS_UPDATE_FN      0x007C4E20u
#define SB_SYM_ENTITY_GET_COMP       0x00D55CB0u
#define SB_SYM_SKEL_COMP_TYPE_PTR    0x04671F74u

/* Player engine loop, before the auto-trigger in TankSoundController */
#define SB_SYM_ENGINE_PLAYING_CALL   0x007D3019u
#define SB_SYM_SOUND_IS_PLAYING_FN   0x007BECB0u
#define SB_SYM_WWISE_HYBRID_VT       0x03992774u
#define SB_SYM_WWISE_EVENT_VT        0x039925D4u
#define SB_SYM_WWISE_REQUESTER_VT    0x039923F8u
#define SB_SYM_AK_SET_RTPC_VALUE     0x026279B0u

/* Tank gun recoil / alternating twin-barrel recoil */
#define SB_SYM_GUN_RECOIL_VT_PROC    0x03719DA4u
#define SB_SYM_GUN_RECOIL_PROCESS    0x0082BD00u
#define SB_SYM_GUN_RECOIL_LOOKUP     0x00821C80u
#define SB_SYM_GUN_RECOIL_COMP_TYPE  0x04672F70u
#define SB_SYM_TANK_PARTS_COMP_TYPE  0x04671AF8u
#define SB_SYM_LOCALIZATION_SYS_PTR  0x0471EEA0u

#endif /* SOLBREAKER_SYMBOLS_H */
