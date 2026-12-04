#ifndef SOLBREAKER_CORE_PATCHES_H
#define SOLBREAKER_CORE_PATCHES_H

#include "win32_min.h"

/* Install all core runtime patches (region picker, damage timing, battle stats,
 * ATGM autoaim, TLS CAINFO/VERIFYPEER, private documents path, marker ray,
 * hold-fire, and replay controls) directly in memory on stock or legacy exe. */
void sb_core_patches_install(void);

#endif
