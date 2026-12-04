"""Private server fixture. The ability catalog and public Sense queues need no additions."""
from .media import Keyframe, Mount, Sound, Visual

from .custom_audio import DEMO_BANK as BANK, DEMO_CHIME as PULSE, DEMO_LOOP as LOOP
from .vfx_assets import DEMO_BEACON as BEACON, DEMO_RING as WORLD_RING


class Demo:
    """Emit short moving/fading signals on every live tank and a world marker."""

    def __init__(self):
        self._next = 0.
        self._round_cue = None

    def tick(self, arena, now):
        if now < self._next:
            return
        self._next = now + 5.
        if self._round_cue is None:
            self._round_cue = arena.sense_media.cue(arena, now=now, duration_ms=11000,
                sounds=(Sound(BANK, LOOP, gain=.12, pitch=-300, clip_duration_ms=400, music=True, spatial=False, loop=True),))
        for vehicle in arena.vehicles.values():
            if not vehicle.alive or not arena._player_attached(vehicle):
                continue
            anchor = (Mount.ITEM if arena.sense_equipment.equipped(vehicle)
                      else Mount.TURRET if vehicle.entity_id % 2 else Mount.HULL)
            height = .6 if anchor is Mount.ITEM else 3.
            visual = Visual(BEACON, (
                Keyframe(position=(0., height, 0.), scale=(.3, .3, .3), opacity=.25),
                Keyframe(450, (0., height + .6, 0.), (0., 1., 0.), (1.7, 1.7, 1.7), .95),
                Keyframe(2350, (0., height + 1.1, 0.), (0., 2.8, 0.), (.15, .15, .15), 0.),
            ), anchor)
            sound = Sound(BANK, PULSE, at_ms=450, lifetime_ms=750, mount=anchor,
                          position=(0., height, 0.), gain=.30, clip_duration_ms=280,
                          pitch=float((vehicle.entity_id % 9 - 4) * 100))
            arena.sense_media.cue(arena, owner=vehicle, visual=visual, sounds=(sound,),
                                  duration_ms=2350, now=now)
        if pilot := next((vehicle for vehicle in arena.vehicles.values()
                          if vehicle.alive and vehicle.account_id is not None), None):
            x, _, z = pilot.pose.position
            z += 8.
            y = arena.terrain.height(x, z)
            frames = (Keyframe(position=(x, y + 1., z), opacity=.9),
                      Keyframe(2600, (x, y + 2.5, z), (0., 3., 0.), (1.3, 1.3, 1.3), .05))
            arena.sense_media.cue(arena, visual=Visual(WORLD_RING, frames), duration_ms=2600, now=now)
