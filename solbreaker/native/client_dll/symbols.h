/* Named 11.22.0.1379_7407169 game function and vtable addresses (ImageBase 0x400000). */
#ifndef SOLBREAKER_SYMBOLS_H
#define SOLBREAKER_SYMBOLS_H

/* Core string & input / keyboard layout functions */
#define SB_SYM_STRING_COPY           0x006A6610u
#define SB_SYM_LOAD_KEYBOARD         0x011E4080u
#define SB_SYM_SAVE_KEYBOARD         0x01C2BF10u
#define SB_SYM_CONTROLS_MIGRATE      0x01239D70u
#define SB_SYM_CONTROLS_RESET        0x01C5AFC0u
#define SB_SYM_BIND_ACTION           0x01C617B0u
#define SB_SYM_CONTROLS_SET_VERSION  0x0123FDB0u

/* Graphics / UI helpers */
#define SB_SYM_BATTLE_STATUS_VTABLE  0x038D25DCu
#define SB_SYM_UI_TEXT_COMPONENT_VTABLE 0x037E3D58u
#define SB_SYM_UI_FIND_CONTROL       0x00D4A950u
#define SB_SYM_UI_SET_TEXT           0x00BFB030u

/* Avatar base mailbox / Mercury stream */
#define SB_SYM_MAILBOX_BEGIN         0x0283CC70u
#define SB_SYM_STREAM_RESERVE        0x0285EEC0u
#define SB_SYM_CHANNEL_VTABLE        0x03A7532Cu
#define SB_SYM_CHANNEL_SEND          0x02838670u
#define SB_SYM_STREAM_VTABLE         0x03A7A51Cu

/* Kernel32 IAT slots */
#define SB_SYM_IAT_GET_MODULE_HANDLE 0x0376F13Cu
#define SB_SYM_IAT_GET_PROC_ADDRESS  0x0376F238u

/* Tank chassis wheel animation / DAVA SkeletonComponent */
#define SB_SYM_CHASSIS_VT_PROC       0x0379D768u
#define SB_SYM_CHASSIS_PROCESS       0x0086a2c0u
#define SB_SYM_CHASSIS_VISIBLE_TYPE  0x04726674u
#define SB_SYM_CHASSIS_MOTION_TYPE   0x04727AD8u
#define SB_SYM_WHEELS_UPDATE_CALL    0x0086a4a1u
#define SB_SYM_WHEELS_UPDATE_FN      0x007CBF40u
#define SB_SYM_ENTITY_GET_COMP       0x00DB22E0u
#define SB_SYM_SKEL_COMP_TYPE_PTR    0x04726AC8u

/* Player engine loop, before the auto-trigger in TankSoundController */
#define SB_SYM_ENGINE_PLAYING_CALL   0x0086E719u
#define SB_SYM_SOUND_IS_PLAYING_FN   0x007C5DE0u
#define SB_SYM_WWISE_HYBRID_VT       0x03a2a794u
#define SB_SYM_WWISE_EVENT_VT        0x03A2A5F4u
#define SB_SYM_WWISE_REQUESTER_VT    0x03A2A418u
#define SB_SYM_AK_SET_RTPC_VALUE     0x02663510u

/* Tank gun recoil / alternating twin-barrel recoil */
#define SB_SYM_GUN_RECOIL_VT_PROC    0x037991DCu
#define SB_SYM_GUN_RECOIL_PROCESS    0x00822C60u
#define SB_SYM_GUN_RECOIL_LOOKUP     0x008176D0u
#define SB_SYM_GUN_RECOIL_COMP_TYPE  0x04727A88u
#define SB_SYM_TANK_PARTS_COMP_TYPE  0x04726678u
#define SB_SYM_LOCALIZATION_SYS_PTR  0x047D4138u

#endif /* SOLBREAKER_SYMBOLS_H */
