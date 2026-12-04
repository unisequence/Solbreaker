#ifndef SOLBREAKER_BATTLE_SETTINGS_BRIDGE_H
#define SOLBREAKER_BATTLE_SETTINGS_BRIDGE_H

#include "win32_min.h"

/* Install the standalone battle-settings navigation hook (0x1A5DA50) and
 * save/setup reply hook (0x1E92B0D) directly in memory. */
void sb_battle_settings_install(void);

#endif
