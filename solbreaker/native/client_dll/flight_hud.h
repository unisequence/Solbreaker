#ifndef SOLBREAKER_FLIGHT_HUD_H
#define SOLBREAKER_FLIGHT_HUD_H

#include "win32_min.h"

/* Called from sandbox_client.c when TFS1FLHT arrives (9 uint32 words after header). */
void sb_flight_hud_update(const uint32_t *words);

/* Called from sandbox_client.c when TFS1RADR arrives (6 header words + up to 12 contacts). */
void sb_radar_hud_update(const uint32_t *words, uint32_t nwords);

/* Called from sandbox_client.c when TFS1APSH arrives (4 uint32 words after header). */
void sb_aps_hud_update(const uint32_t *words);

/* Called from sandbox_client.c to hide HUD while pause/settings/quick menus are open. */
void sb_flight_hud_set_visible(int visible);

/* Called from sandbox_client.c set_battle_fov with live native sniper camera state. */
void sb_flight_hud_set_sniper(int sniper);
void sb_flight_hud_track(float x, float y);

/* Called from dx11_hook.c during Present before flipping the swap chain. */
void sb_flight_hud_render(void *context, void *swapchain, UINT width, UINT height);

/* Called from dx11_hook.c on resize/reset to release cached RTVs if needed. */
void sb_flight_hud_on_resize(void);

/* Returns 1 while live flight telemetry is active (helicopter/aircraft in battle). */
int sb_flight_hud_is_active(void);
int sb_flight_hud_is_jet(void);

/* Returns smoothed helicopter yaw rate in deg/s (positive = turning right). */
float sb_flight_hud_yaw_rate(void);

/* The pilot and remote observers use the same normalized spool curve. */
static inline float sb_rotor_step_rpm(float rpm, int stopped, float dt) {
    rpm += stopped ? -dt * (0.12f + 0.30f * rpm) : dt * 0.32f;
    return rpm < 0.0f ? 0.0f : (rpm > 1.0f ? 1.0f : rpm);
}

/* Shared normalized rotor speed for the chassis and the player engine event. */
float sb_flight_hud_rotor_rpm(void);

/* Returns 1 when helicopter/aircraft engine is shut down via 'I'. */
int sb_flight_hud_engine_off(void);

/* A launch acknowledgement is consumed only in the focused battle view. */
int sb_flight_hud_in_seeker(void);
void sb_flight_hud_leave_seeker(void);

#endif
