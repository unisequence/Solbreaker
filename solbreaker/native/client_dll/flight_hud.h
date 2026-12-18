#ifndef SOLBREAKER_FLIGHT_HUD_H
#define SOLBREAKER_FLIGHT_HUD_H

#include "win32_min.h"

/* Called from sandbox_client.c when TFS1FLHT arrives (9 uint32 words after header). */
void sb_flight_hud_update(const uint32_t *words);

/* Called from sandbox_client.c to hide HUD while pause/settings/quick menus are open. */
void sb_flight_hud_set_visible(int visible);

/* Called from sandbox_client.c set_battle_fov with live native sniper camera state. */
void sb_flight_hud_set_sniper(int sniper);

/* Called from dx11_hook.c during Present before flipping the swap chain. */
void sb_flight_hud_render(void *context, void *swapchain, UINT width, UINT height);

/* Called from dx11_hook.c on resize/reset to release cached RTVs if needed. */
void sb_flight_hud_on_resize(void);

/* Returns 1 while live flight telemetry is active (helicopter/aircraft in battle). */
int sb_flight_hud_is_active(void);

/* Returns smoothed helicopter yaw rate in deg/s (positive = turning right). */
float sb_flight_hud_yaw_rate(void);

#endif
