"""Rotor observers receive the visible entity's engine state, never the pilot HUD."""

import struct
from types import SimpleNamespace as NS
from unittest import TestCase

from solbreaker.arena import Arena
from solbreaker.battle import event_messages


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
