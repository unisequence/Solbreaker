#ifndef SOLBREAKER_DX11_HOOK_H
#define SOLBREAKER_DX11_HOOK_H

#include "win32_min.h"

void sb_dx11_on_device_created(void *device, void *context, void *swapchain, int shaders_enabled);

#endif
