#ifndef SOLBREAKER_FPS_UNLOCK_H
#define SOLBREAKER_FPS_UNLOCK_H

#include "win32_min.h"

/* Extend in-game Graphics -> FPSLimit selector with 144/165/180/240/360/MAX
 * and replace DAVA's coarse 1ms-quantized Sleep loop with a QPC frame pacer. */
void sb_fps_unlock_install(void);

/* Keep the game's SyncInterval. Test and nonblocking presents must never wait. */
#define SB_PRESENT_TEST        0x01u
#define SB_PRESENT_DO_NOT_WAIT 0x08u
void sb_fps_unlock_on_present(UINT flags, HRESULT result);
void sb_fps_unlock_reset(void);

#endif /* SOLBREAKER_FPS_UNLOCK_H */
