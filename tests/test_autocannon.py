from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from solbreaker import sandbox
from solbreaker.arena import Arena
from solbreaker.battle import (autocannon_hud_message, event_messages, magazine_hud_message,
                                shooting_message, spawn_message_parts)
from solbreaker.vehicle_data import Shell, Weapon


class AutocannonTests(unittest.TestCase):
    def setUp(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        self.arena = Arena([dict(id=1, nickname='One'), dict(id=2, nickname='Two')],
                           b'', terrain, now=1., solo=False)
        self.addCleanup(self.arena.close)
        self.vehicle = self.arena.vehicle_for(1)
        shell = Shell(1, 150., 25., (180., 170.), 0., 1., 750., 0., 500.)
        self.vehicle.definition = SimpleNamespace(
            name='Cz24_Vz_64_Blesk', optional_devices=(),
            weapon=Weapon(48, 24, .1, 3., (shell,), heat_per_round=.35))
        self.arena._configure_ammunition(self.vehicle)
        for account in self.arena.players:
            self.arena.ready(account, 1.)
        self.arena.drain_events()

    def control(self, held):
        return sandbox.Control(sandbox.token(self.arena), 1, sandbox.OP_AUTOCANNON, 0,
                               int(held), 0., 0., 0.)

    def tick(self, i):
        self.arena.step(1. + i / 60.)

    def test_held_trigger_fires_once_per_interval_and_releases_without_partners(self):
        self.arena.sandbox_control(1, self.control(True))
        for i in range(1, 9):
            self.tick(i)
        self.arena.sandbox_control(1, self.control(False))
        for i in range(9, 20):
            self.tick(i)
        events = self.arena.drain_events()
        shots = [event for event in events if event.kind == 'shot']
        self.assertEqual(len(shots), 2)
        self.assertAlmostEqual(shots[1].data['at'] - shots[0].data['at'], .1)
        self.assertEqual((self.vehicle.ammo, self.vehicle.clip), (46, 22))
        self.assertFalse(self.vehicle.burst_pending)
        self.assertIn(shooting_message(self.vehicle.entity_id, unpredicted=True),
                      event_messages(self.arena, self.arena.players[1], events))
        self.assertIn(shooting_message(self.vehicle.entity_id),
                      event_messages(self.arena, self.arena.players[2], events))
        magazine = magazine_hud_message(self.vehicle, 22)
        self.assertIn(magazine, event_messages(self.arena, self.arena.players[1], events))
        self.assertNotIn(magazine, event_messages(self.arena, self.arena.players[2], events))

    def test_magazine_in_owner_spawn_before_countdown(self):
        message = magazine_hud_message(self.vehicle, self.vehicle.clip)
        self.assertTrue(message)
        self.assertIn(message, spawn_message_parts(self.arena, self.arena.players[1]))
        self.assertNotIn(message, spawn_message_parts(self.arena, self.arena.players[2]))

    def test_regular_magazine_keeps_native_shells_indicator(self):
        regular = SimpleNamespace(definition=SimpleNamespace(weapon=SimpleNamespace(clip=4, heat_per_round=0.)))
        self.assertEqual(magazine_hud_message(regular, 4), b'')
        self.assertTrue(magazine_hud_message(self.vehicle, 24))

    def test_overheat_locks_and_cools_with_trigger_held(self):
        cold = self.vehicle.autocannon.dispersion
        self.arena.sandbox_control(1, self.control(True))
        for i in range(1, 20):
            if i % 6 == 0:
                self.arena.sandbox_control(1, self.control(True))
            self.tick(i)
        barrel = self.vehicle.autocannon
        self.assertEqual(self.vehicle.shots, 3)
        self.assertTrue(barrel.locked)
        self.assertGreater(barrel.dispersion, cold)
        events = self.arena.drain_events()
        heat = autocannon_hud_message(0x10a)
        self.assertIn(heat, event_messages(self.arena, self.arena.players[1], events))
        self.assertNotIn(heat, event_messages(self.arena, self.arena.players[2], events))
        clip = self.vehicle.clip
        shots = self.vehicle.shots
        for i in range(20, 131):
            if i % 6 == 0:
                self.arena.sandbox_control(1, self.control(True))
            self.tick(i)
            self.arena.fire(1, 1. + i / 60.)
        self.assertTrue(barrel.locked)
        self.assertEqual(self.vehicle.shots, shots)
        self.assertEqual(self.vehicle.clip, clip)
        for i in range(131, 135):
            self.tick(i)
        self.assertFalse(barrel.locked)
        self.assertEqual(self.vehicle.shots, shots + 1)
        self.assertEqual(self.vehicle.clip, clip - 1)

    def test_trigger_expires_and_cannot_activate_an_ordinary_gun(self):
        self.vehicle.autocannon.per_round = .03
        self.arena.sandbox_control(1, self.control(True))
        self.arena.sandbox_control(2, self.control(True))
        for i in range(1, 115):
            self.tick(i)
        self.assertEqual(self.vehicle.shots, 9)
        self.assertEqual(self.arena.vehicle_for(2).shots, 0)
        self.assertEqual(self.vehicle.autocannon.heat, 0.)

    def test_production_autocannons_hold_a_long_burst_and_unlock_at_quarter_heat(self):
        from solbreaker.autocannon import (AVENGER_GUN, AVENGER_INTERVAL, HEAT_PER_ROUND,
                                            ROUND_INTERVAL, UNLOCK_HEAT, Barrel)

        for gun, heat in HEAT_PER_ROUND.items():
            with self.subTest(gun=gun):
                barrel = Barrel(heat)
                avenger = gun == AVENGER_GUN
                for shot in range(1, 68 if avenger else 25):
                    barrel.fired(shot * (AVENGER_INTERVAL if avenger else ROUND_INTERVAL))
                    if barrel.locked:
                        break
                self.assertTrue(barrel.locked)
                if avenger:
                    self.assertEqual(shot, 67)
                    self.assertEqual(AVENGER_INTERVAL, .045)
                else:
                    self.assertGreaterEqual(shot, 19)
                    self.assertLessEqual(shot, 23)
                for _ in range(119):
                    barrel.cool(1 / 60)
                self.assertTrue(barrel.locked)
                self.assertGreater(barrel.heat, UNLOCK_HEAT)
                barrel.cool(1 / 60)
                self.assertFalse(barrel.locked)
                self.assertAlmostEqual(barrel.heat, UNLOCK_HEAT)

    def test_heat_arc_uses_controls_blitz_can_load(self):
        import yaml
        from solbreaker.client_motion_blur import _autocannon_hud

        arc = _autocannon_hud()
        serialized = yaml.safe_dump(arc)
        self.assertFalse(any(isinstance(token, yaml.tokens.AliasToken) for token in yaml.scan(serialized)))
        self.assertEqual([layer['name'] for layer in arc['children']], ['Background', 'Warm', 'Locked'])
        for layer in arc['children'][1:]:
            self.assertEqual([segment['name'] for segment in layer['children']],
                             [f'Segment{i:02d}' for i in range(40)])
            self.assertTrue(all(not segment['visible'] and segment['pivot'] == [1., .5]
                                for segment in layer['children']))

    def test_bots_fire_only_with_a_visible_target_and_a_cool_barrel(self):
        target = self.arena.vehicle_for(2)
        bot = self.vehicle
        bot.account_id = None
        ai = Mock()
        with patch.object(self.arena, 'world', object()), \
                patch.object(self.arena, 'shot_ray', return_value=((0., 0., 0.), (0., 0., 1.))), \
                patch.object(self.arena, 'aim_hit', return_value=(target.entity_id, None)) as sight:
            self.arena._training_bot_fire(bot, target, 1., ai)
            self.assertEqual(bot.shots, 1)
            bot.reload_at = 0.
            sight.return_value = (None, None)
            ai.sight_confirmed.return_value = False
            self.arena._training_bot_fire(bot, target, 1.1, ai)
            self.assertEqual(bot.shots, 1)
            bot.autocannon.locked = True
            sight.reset_mock()
            self.arena._training_bot_fire(bot, target, 1.2, ai)
            sight.assert_not_called()

    def test_control_and_weapon_validation(self):
        self.assertEqual(sandbox.Control.decode(self.control(True).encode()), self.control(True))
        for heat in (True, float('nan'), -.5, 1.5):
            with self.subTest(heat=heat), self.assertRaisesRegex(ValueError, 'automatic gun'):
                Weapon(48, 24, .1, 3., (), heat_per_round=heat)
        with self.assertRaisesRegex(ValueError, 'automatic gun'):
            Weapon(48, 24, .1, 3., (), burst_count=2, burst_interval=.1, heat_per_round=.2)
