"""Low-gravity ballistics. The available 11.22 captures are all mode 42."""

import math
from dataclasses import replace

MODE = 'gravity'
CLIENT_GAME_MODE = 24
GRAVITY = 3.53
PITCH_ACCELERATION = 5.
SHELL_SPEED_FACTOR = .8
RECOIL_FACTOR = .016
HIT_FACTOR = .053
THRUSTER_COOLDOWN = 25.
PRACTICE_COOLDOWN = 20.


def projectile(shell):
    """Apply the arcade scale after equipment, once, to an unmodified shell."""
    if shell is None or shell.missile is not None:
        return shell
    # Avatar29 carries 6.2784 m/s² for standard 9.81 m/s² rounds.
    # Scaling the drop by the square preserves the nominal firing arc.
    return replace(shell, speed=shell.speed * SHELL_SPEED_FACTOR,
                   gravity=shell.gravity * SHELL_SPEED_FACTOR ** 2)


def impulse_speed(caliber, speed, mass, *, recoil):
    """Airborne change of speed in m/s, for millimetres, m/s and kg."""
    return (RECOIL_FACTOR if recoil else HIT_FACTOR) * caliber ** 2 * speed / mass


def jump_velocity(speed, yaw, mass, *, low_gravity):
    # No Thruster events in official Gravitizing. Preserve the previous
    # Solbreaker launch apex under the fitted g. Other modes keep their
    # own trajectory. Lunar's acceleration=4 is not a delta-v in m/s.
    scale = 2.25 * max(.65, min(1.4, math.sqrt(25000. / mass)))
    lift = (5.8 + min(1.7, abs(speed) * .085)) * scale
    if low_gravity:
        lift *= math.sqrt(GRAVITY / 2.5)
    forward = (5.0 + min(6., abs(speed) * .25)) * scale
    return forward * math.sin(yaw), lift, forward * math.cos(yaw)
