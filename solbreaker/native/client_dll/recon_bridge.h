#ifndef SOLBREAKER_RECON_BRIDGE_H
#define SOLBREAKER_RECON_BRIDGE_H

#include "win32_min.h"

/* Install all 14 recon runtime JMP hooks (minimap, 3D markers, silhouettes,
 * armor overlay, sixth-sense lamp, reticle target, and TFS method-37 dispatch)
 * directly into wotblitz.exe memory. */
int sb_recon_bridge_verify(void);
void sb_recon_bridge_install(void);

#endif
