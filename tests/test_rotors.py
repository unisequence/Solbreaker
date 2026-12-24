"""Rotor observers receive the visible entity's engine state, never the pilot HUD."""

import struct
from types import SimpleNamespace as NS
from unittest import TestCase

from solbreaker.arena import Arena
from solbreaker.battle import event_messages
from solbreaker.flight import FlightState


class RotorStateTests(TestCase):
    def setUp(self):
        self.arena = arena = object.__new__(Arena)
        self.bot = NS(entity_id=201, account_id=None, alive=True, team=2)
        arena.vehicles = {201: self.bot}
        arena.observer_entities = set()
        arena.practice_slots = set()
        arena.practice_spawned = set()
        arena.practice_client_ids = {}
        arena.engines = {}
        arena.events = []

    def packet(self, entity=200, team=1):
        player = NS(vehicle_id=entity, team=team)
        return event_messages(self.arena, player, self.arena.events)

    def test_only_pilot_gets_optional_tv_lock_and_aircraft_flags(self):
        point = (17., 3., -71.)
        fields = dict(speed_kmh=193., alt_agl=37., vspeed_ms=0., yaw_deg=12.,
                      pitch_deg=-4., roll_deg=5., cannon_ammo=558, missile_ammo=6,
                      rocket_ammo=36, hud_flags=2, coll_pct=78, cd_tenths=0,
                      aircraft_flags=1 | 2 | 4 | 8, seeker_range=311)
        self.arena.emit('flight_hud', 201, seeker_point=point, **fields)
        payload = struct.pack('<6fIII', 193., 37., 0., 12., -4., 5., 558 | (6 << 16),
                              2 | (78 << 8) | (15 << 24), 36 | (311 << 16))
        prefix = b'\x0bTFS1FLHT' + payload
        self.assertIn(prefix + b'\x03' + struct.pack('<3f', *point), self.packet(201, 2))
        for team in (1, 2):
            self.assertNotIn(b'TFS1FLHT', self.packet(200, team))
        self.arena.events.clear()
        self.arena.emit('flight_hud', 201, **fields)
        self.assertIn(prefix + b'\0', self.packet(201, 2))

    def test_bot_refresh_and_transitions(self):
        self.arena._emit_rotor_state(self.bot, 2.)
        self.arena._emit_rotor_state(self.bot, 2.98)
        self.assertEqual(len(self.arena.events), 1)
        self.arena._emit_rotor_state(self.bot, 3.)
        self.bot._engine_off = True
        self.arena._emit_rotor_state(self.bot, 3.01)
        self.bot._engine_off = False
        self.arena._emit_rotor_state(self.bot, 3.02)
        self.arena.engines[201] = NS(destroyed=True)
        self.arena._emit_rotor_state(self.bot, 3.03)
        self.bot.alive = False
        self.arena.engines.clear()
        self.arena._emit_rotor_state(self.bot, 3.04)
        self.assertEqual([e.data['stopped'] for e in self.arena.events],
                         [False, False, True, False, True])

    def test_pilot_flag_remote_flag_and_reused_practice_slot(self):
        self.arena.practice_client_ids[201] = wire_id = (1 << 29) + 77
        self.bot._engine_off = True
        self.arena._emit_rotor_state(self.bot, 3.)
        self.arena.practice_client_ids[201] += 1
        for viewer, team, flags in ((200, 1, 2), (203, 2, 2), (201, 2, 3)):
            packet = self.packet(viewer, team)
            self.assertIn(b'\x04TFS1ROTR' + struct.pack('<II', wire_id, flags) + b'\0', packet)
            self.assertNotIn(b'TFS1FLHT', packet)

    def test_no_hidden_or_unspawned_vehicles(self):
        self.arena.practice_slots.add(201)
        self.arena._emit_rotor_state(self.bot, 1.)
        self.assertFalse(self.arena.events)
        self.arena.practice_spawned.add(201)
        self.bot.mad_cloaked = True
        self.arena._emit_rotor_state(self.bot, 2.)
        self.bot.mad_cloaked = False
        self.assertNotIn(b'TFS1ROTR', self.packet())
        self.assertIn(b'TFS1ROTR', self.packet(202, 2))
        self.arena._emit_rotor_state(self.bot, 3.)
        self.bot.mad_cloaked = True
        self.assertNotIn(b'TFS1ROTR', self.packet())

    def test_remote_jet_uses_its_own_axes_and_missile_count(self):
        arena, jet = self.arena, self.bot
        missile = NS(tag='_30mm_GAU_8A_ATGM', compact_id=4151)
        jet.definition = NS(weapon=NS(shells=(missile,)))
        jet.ammo_by_shell = {4151: 6}
        jet.shell_id, jet.ammo, jet.clip = 4151, 6, 4
        jet.pose = NS(position=(0., 20., 0.))
        jet._avenger_until = 3.
        arena.terrain = NS(height=lambda x, z: 10.)
        arena.world = NS(flight_height=arena.terrain.height, motion={})
        state = FlightState(surfaces=(-1., .48, .25), throttle=.75, airspeed=61., braking=True)
        arena._aircraft_flights = {201: NS(state=state)}
        arena.practice_client_ids[201] = wire_id = (1 << 29) + 77
        arena._emit_jet_state(jet, 2.)
        arena._emit_jet_state(jet, 2.01)
        self.assertEqual(len(arena.events), 1)
        # Flaps below 12 m, gear already up, speed brakes and gun active.
        body = struct.pack('<IbbbBBB2x', wire_id, -100, 48, 25, 75, 2|8|16, 4)
        for viewer in (201, 202):
            packet = self.packet(viewer, 2)
            self.assertIn(b'\x05TFS1JET1' + body + b'\0', packet)
            self.assertNotIn(b'TFS1FLHT', packet)
        # A separate viewer needs the damaged jet's own travel and sink,
        # even without their own aircraft. Only three rails survive the lost wing.
        jet.pose.yaw = 0.
        jet._a10_damage = 9
        state.landing = True
        arena.world.motion[201] = NS(grounded=False, velocity=(4., -4., 31.))
        arena._emit_jet_state(jet, 2.2)
        body = struct.pack('<IbbbBBBBB', wire_id, -100, 48, 25, 75, 2|4|8|16|128, 3, 9, 0)
        self.assertIn(b'\x05TFS1JET1' + body + b'\0', self.packet(202, 2))
        arena.world.motion[201] = NS(grounded=True, velocity=(8., 0., -6.))
        arena._emit_jet_state(jet, 2.4)
        self.assertEqual(arena.events[-1].data['travel'], 116)
        jet._a10_damage, jet._a10_empty_wings = 0, 1
        arena._emit_jet_state(jet, 2.6)
        body = struct.pack('<IbbbBBBBB', wire_id, -100, 48, 25, 75, 2|4|8|16, 3|64, 0, 116)
        self.assertIn(b'\x05TFS1JET1' + body + b'\0', self.packet(202, 2))
        jet.mad_cloaked = True
        self.assertNotIn(b'TFS1JET1', self.packet())
        jet._engine_off = True
        state.landing = True
        arena._emit_jet_state(jet, 3.1)
        self.assertEqual(arena.events[-1].data['flags'], 1|2|4|8)
        self.assertEqual(arena.events[-1].data['throttle'], 0)
