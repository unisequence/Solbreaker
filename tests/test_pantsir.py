"""Solbreaker radar telemetry and the opt-in proximity effect."""

import math
import struct
from types import SimpleNamespace as NS
import unittest

from solbreaker.arena import Arena
from solbreaker.ballistics import Projectile
from solbreaker.battle import event_messages
from solbreaker.collision import Pose
from solbreaker.entities import BattleEvent
from solbreaker.vehicle_data import MissileFlight, Shell


def vehicle(eid, pos, *, air=False, team=2, yaw=0.0):
    return NS(
        entity_id=eid,
        team=team,
        alive=True,
        pose=Pose(pos, yaw),
        gun=NS(yaw=0.0),
        autoaim_target=0,
        definition=NS(flight_kind="helicopter" if air else ""),
    )


class RadarTests(unittest.TestCase):
    def setUp(self):
        self.own = vehicle(200, (0.0, 20.0, 0.0), team=1, yaw=math.pi / 2)
        self.air = vehicle(201, (100.0, 20.0, 0.0), air=True)
        self.arena = object.__new__(Arena)
        self.arena.vehicles = {200: self.own, 201: self.air}
        self.arena.terrain = NS(height=lambda x, z: 5.0)
        self.arena.world = NS(motion={200: NS(velocity=(9.0, 0.0, 0.0)), 201: NS(velocity=(2.0, 0.0, 0.0))})
        self.events = []
        self.arena.emit = lambda kind, actor, **d: self.events.append(BattleEvent(kind, actor, 0, d))

    def test_world_heading_relative_speed_agl_and_owner_only_wire(self):
        self.arena._emit_radar_hud(self.own, 600.0, 1.0)
        self.arena._emit_radar_hud(self.own, 600.0, 1.05)
        (event,) = self.events
        data = event.data
        self.assertAlmostEqual(data["yaw_deg"], 90.0)
        self.assertEqual(data["contacts"][0] & 4095, 0)
        self.assertEqual(data["contacts"][0] >> 24, 3)
        self.assertEqual(data["lock_vrad_ms"], -7.0)
        self.assertEqual(data["lock_alt_m"], 15.0)
        wire = event_messages(self.arena, NS(vehicle_id=200, team=1), self.events)
        begin = wire.index(b"TFS1RADR")
        self.assertEqual(wire[begin - 1], 9)
        self.assertEqual(
            struct.unpack_from("<2fI3fI", wire, begin + 8),
            (90.0, 180.0, 600 + (1 << 16), 100.0, -7.0, 15.0, data["contacts"][0]),
        )
        self.assertNotIn(b"TFS1RADR", event_messages(self.arena, NS(vehicle_id=201, team=2), self.events))

    def test_manual_track_survives_twelve_contact_cutoff(self):
        self.arena.vehicles.update((k, vehicle(k, (k, 20.0, 0.0))) for k in range(202, 216))
        self.own.autoaim_target = 215
        self.own.gun.yaw = math.pi / 2
        self.arena._emit_radar_hud(self.own, 600.0, 1.0)
        data = self.events[0].data
        self.assertEqual(len(data["contacts"]), 12)
        self.assertEqual(data["lock_dist_m"], 215.0)
        self.assertEqual(data["contacts"][data["locked_idx"]] & 4095, 2700)
        self.assertEqual(sum(bool(c & (1 << 25)) for c in data["contacts"]), 1)

    def test_no_phantom_lock(self):
        self.air.alive = False
        self.arena.vehicles[202] = vehicle(202, (20.0, 42.0, 0.0), team=1, air=True)
        self.arena.vehicles[203] = vehicle(203, (601.0, 20.0, 0.0), air=True)
        self.arena._emit_radar_hud(self.own, 600.0, 1.0)
        self.assertEqual(self.events[0].data["contacts"], [])
        self.assertEqual(self.events[0].data["locked_idx"], 255)

    def burst(self, *, tag="_30mm_2A38M_ATGM", radius=6.5):
        shell = Shell(
            553226,
            170.0,
            580.0,
            (180.0, 180.0),
            None,
            None,
            220.0,
            0.0,
            900.0,
            kind="HIGH_EXPLOSIVE",
            tag=tag,
            explosion_radius=radius,
            missile=MissileFlight(260.0, 35.0, 1.45, 0.0),
        )
        p = Projectile(1, 200, shell, (109.0, 25.0, 0.0), (220.0, 0.0, 0.0), 1.1)
        return self.arena._airburst(p, (91.0, 25.0, 0.0), 1.0, {201: self.air}, {201: self.air})

    def test_airburst_between_frames_is_a_real_he_collision(self):
        result = self.burst()
        self.assertTrue(result.collision)
        self.assertAlmostEqual(result.at, 1.05)
        self.assertEqual(result.point, (100.0, 25.0, 0.0))
        self.assertEqual(result.result.outcome, "miss")
        self.assertIsNone(result.target)
        self.assertIsNone(self.burst(radius=4.0))
        self.assertIsNone(self.burst(tag="another_missile"))
        self.air.team = 1
        self.assertIsNone(self.burst())
        self.air.team = 2
        self.air.definition.flight_kind = ""
        self.assertIsNone(self.burst())
