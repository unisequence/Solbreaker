"""Paint follows the owned tank through persistent and native battle state."""
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from solbreaker.account import account_sync_response, command_response
from solbreaker.arena import Arena
from solbreaker.base import BaseEndpoint
from solbreaker.battle import pb_int, spawn_message_parts
from solbreaker.camouflage import ATTACHMENT_SLOT, _paint_catalog, compatible_paints, unlocked_paints
from solbreaker.garage import GarageStore, SINGLE_CAMO_MODE
from solbreaker.profile import account_profile_parts, account_snapshot
from solbreaker import results
from solbreaker.storage import AccountStore


class CamouflageTests(unittest.TestCase):
    def test_hidden_legendary_paint_is_unlocked_only_for_compatible_tanks(self):
        game = Path('/test-game')
        catalog = b'''<root><camouflages>
            <glitch><id>648</id><script>Camouflage</script>
                <kind>desert summer winter</kind><group>legendary</group><notInShop>true</notInShop>
                <vehicleFilter><include><vehicle><name>european:Carro</name></vehicle></include></vehicleFilter>
            </glitch>
            <shop><id>10</id><script>Camouflage</script>
                <kind>desert summer winter</kind><notInShop>false</notInShop>
            </shop>
            <hidden><id>11</id><script>Camouflage</script>
                <kind>desert summer winter</kind><group>legendary</group><notInShop>true</notInShop>
            </hidden>
            <event_epic><id>13</id><script>Camouflage</script>
                <kind>desert summer winter</kind><group>improved</group><notInShop>true</notInShop>
            </event_epic>
            <clan_std><id>14</id><script>Camouflage</script>
                <kind>desert summer winter</kind><group>standard</group><notInShop>true</notInShop>
            </clan_std>
            <attachment><id>12</id><script>Camouflage</script>
                <kind>customization</kind><group>legendary</group><notInShop>true</notInShop>
                <vehicleFilter><include><vehicle><name>european:Carro</name></vehicle></include></vehicleFilter>
            </attachment>
        </camouflages></root>'''
        vehicles = b'<root><Carro><level>10</level></Carro><Other><level>10</level></Other></root>'
        glitch = (648 << 8) | 0xf8
        shop = (10 << 8) | 0xf8
        attach = (12 << 8) | 0xf8
        event_epic = (13 << 8) | 0xf8
        clan_std = (14 << 8) | 0xf8
        self.addCleanup(_paint_catalog.cache_clear)
        with patch('solbreaker.camouflage.read', side_effect=[catalog, vehicles, vehicles, vehicles, vehicles]), \
             patch('solbreaker.camouflage.vehicle_key',
                   side_effect=[('european', 'Carro'), ('european', 'Other'),
                                ('european', 'Carro'), ('european', 'Other')]):
            self.assertEqual(unlocked_paints(game), [attach, clan_std, event_epic, glitch, shop])
            self.assertEqual(compatible_paints(game, 1),
                             {'clan_std': clan_std, 'event_epic': event_epic, 'glitch': glitch, 'shop': shop})
            self.assertEqual(compatible_paints(game, 2),
                             {'clan_std': clan_std, 'event_epic': event_epic, 'shop': shop})
            self.assertEqual(compatible_paints(game, 1, slot=ATTACHMENT_SLOT), {'attachment': attach})
            self.assertEqual(compatible_paints(game, 2, slot=ATTACHMENT_SLOT), {})

    def test_native_request_equips_removes_and_rejects_incompatible_paint(self):
        paint = (60 << 8) | 0xf8
        endpoint = BaseEndpoint.__new__(BaseEndpoint)
        endpoint.server = SimpleNamespace(manifest={'game': '/game'}, event=Mock())
        endpoint.progression = Mock()
        endpoint.progression.prepare.return_value = {'vehicles': [{'id': 306, 'type_cd': 0x4f21}]}
        endpoint.progression_catalog = {'rev': 13}
        endpoint.require_vehicle_available = Mock()
        endpoint.progression_update = Mock(return_value=b'update')
        client = SimpleNamespace(phase='account', account_created=True, arena_id=None, account_id=2)

        def request(value):
            body = struct.pack('<HHqiii', 239, 112, 13, 306, 1, value)
            return endpoint.vehicle_camouflage(client, 141, body, 239)

        with patch('solbreaker.base.compatible_paints', return_value={'inferno': paint}):
            self.assertEqual(request(paint), b'update' + command_response(239, 0))
            endpoint.progression.garage.set_camouflage.assert_called_once_with(2, 306, paint, slot=1)
            endpoint.progression.garage.set_camouflage.reset_mock()
            self.assertEqual(request(0), b'update' + command_response(239, 0))
            endpoint.progression.garage.set_camouflage.assert_called_once_with(2, 306, 0, slot=1)
            endpoint.progression.garage.set_camouflage.reset_mock()
            self.assertEqual(request(0xffff), command_response(
                239, -1, message='This paint is incompatible with the vehicle'))
            endpoint.progression.garage.set_camouflage.assert_not_called()

    def test_paint_survives_reopen_and_can_be_cleared(self):
        paint = (60 << 8) | 0xf8
        with TemporaryDirectory() as directory:
            private = Path(directory)
            store = AccountStore(private)
            try:
                descriptor = (b'\x01\x01' + bytes(13)).hex()
                with store.db:
                    store.db.execute('UPDATE accounts SET inventory=? WHERE id=1', (
                        json.dumps(dict(descriptor=descriptor, shells=[10, 4])),))
                garage = GarageStore(store)
                garage.ensure(1)
                start = store.get(1).progress
                garage.set_camouflage(1, 1, paint)
                garage.set_camouflage(1, 1, paint)
                updated = store.get(1).progress
                self.assertEqual(updated['revision'], start['revision'] + 1)
                self.assertEqual(updated['credits'], start['credits'])
            finally:
                store.close()

            store = AccountStore(private)
            try:
                garage = GarageStore(store)
                snapshot = garage.snapshot(1)
                self.assertEqual(snapshot['vehicles'][0]['camouflage'], paint)
                with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
                    profile = account_snapshot(None, private, updated, garage=snapshot)
                self.assertEqual(profile['inventory'][1]['camos'][1], [paint, paint, paint, 0, 0, 0])
                garage.set_camouflage(1, 1, 0)
                self.assertEqual(garage.snapshot(1)['vehicles'][0]['camouflage'], 0)
            finally:
                store.close()

    def test_battle_uses_descriptor_in_native_vehicle_info(self):
        paint = (60 << 8) | 0xf8
        accounts = [dict(id=1, nickname='Painted', camouflage=paint), dict(id=2, nickname='Stock')]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.), now=1., solo=False)
        self.addCleanup(arena.close)
        self.assertEqual(arena.vehicle_for(1).camouflage, paint)
        self.assertEqual(arena.vehicle_for(2).camouflage, 0)
        for player in arena.players.values():
            roster = spawn_message_parts(arena, player)[0]
            self.assertEqual(roster.count(pb_int(13, paint)), 1)

    def test_attachment_survives_respawn_and_is_replaced_on_tank_change(self):
        attachment = (12 << 8) | 0xf8
        accounts = [dict(id=1, nickname='Driver', custom_set=attachment), dict(id=2, nickname='Observer')]
        arena = Arena(accounts, b'first', SimpleNamespace(height=lambda x, z: 0.), now=1., solo=False)
        self.addCleanup(arena.close)
        tank = arena.vehicle_for(1)
        arena.world = Mock()
        arena.world.assets.destructibles = {}
        with patch.object(arena, '_configure_battle_vehicle'):
            restored = arena._restore_vehicle(tank.entity_id, tank.pose)
            self.assertEqual(restored.custom_set, attachment)
            roster = spawn_message_parts(arena, arena.players[2])[0]
            self.assertIn(pb_int(16, attachment), roster)
            swapped = arena._restore_vehicle(tank.entity_id, tank.pose, replacement=(b'second', None, (), 0))
            self.assertEqual(swapped.custom_set, 0)

    def test_native_single_camo_syncs_seasons_without_touching_attachment_or_ammo(self):
        with TemporaryDirectory() as directory:
            store = AccountStore(Path(directory))
            try:
                with store.db:
                    descriptor = (b'\x01\x01' + bytes(13)).hex()
                    store.db.execute('UPDATE accounts SET inventory=? WHERE id=1', (
                        json.dumps(dict(descriptor=descriptor, shells=[10, 4])),))
                garage = GarageStore(store)
                garage.ensure(1)
                garage.set_camouflage(1, 1, 166136)
                garage.set_camouflage(1, 1, 168440, slot=1)
                garage.set_attachment(1, 1, 266232)
                endpoint = BaseEndpoint.__new__(BaseEndpoint)
                endpoint.server = SimpleNamespace(event=Mock())
                endpoint.progression = SimpleNamespace(garage=garage)
                endpoint.require_vehicle_available = Mock()
                endpoint.progression_update = Mock(return_value=b'update')
                client = SimpleNamespace(phase='account', account_created=True, arena_id=None, account_id=1)
                # Native 11.21 cmd11351 with the fixture's inventory id.
                for enabled, request in (
                        (True, bytes.fromhex('f4 00 57 2c 08 2a 06 08 01 10 01 18 01')),
                        (False, bytes.fromhex('f4 00 57 2c 06 2a 04 08 01 18 04'))):
                    response = endpoint.vehicle_single_camouflage(client, 143, request, 244)
                    self.assertEqual(response, b'update' + command_response(244, 0))
                    vehicle = garage.snapshot(1)['vehicles'][0]
                    self.assertEqual(vehicle['ammo_settings'], 0x44 if enabled else 4)
                    self.assertEqual(vehicle['camouflage_slots'], [168440] * 3)
                    self.assertEqual(vehicle['attachment'], 266232)
                    with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
                        profile = account_snapshot(None, Path(directory), store.get(1).progress, garage=garage.snapshot(1))
                    slots = profile['inventory'][1]['camos'][1]
                    self.assertEqual(slots, [168440] * 3 + [266232, 168440 if enabled else 0, 0])
            finally:
                store.close()

    def test_large_garage_bootstrap_keeps_camos_and_single_camo_settings(self):
        paint = (60 << 8) | 0xf8
        attachment = (12 << 8) | 0xf8
        vehicles = [
            dict(
                id=i,
                type_cd=100 + i,
                descriptor=('01' * 17),
                shells=[10001, 20, 10002, 10, 10003, 5],
                ammo_settings=4 | (SINGLE_CAMO_MODE if i <= 200 else 0),
                camouflage_slots=[paint, paint, paint] if i <= 200 else [0, 0, 0],
                camouflage=paint if i <= 200 else 0,
                attachment=attachment if i <= 50 else 0,
                xp=0,
            )
            for i in range(1, 791)
        ]
        garage = dict(selected_id=1, free_xp=0, researched=[v['type_cd'] for v in vehicles], vehicles=vehicles)
        with patch('solbreaker.loadouts.native_inventory', return_value=({}, {})):
            snap = account_snapshot(None, Path('/game'), {'revision': 1, 'credits': 0, 'gold': 0}, garage=garage)
        snap['unlocks'] = {'fullUnlocks': [(i << 8) | 0xf8 for i in range(1, 1114)], 'vehUnlocks': {}}

        baseline, deltas = account_profile_parts(snap, ammo_only=True, defer_extras=True)
        inv = baseline['inventory'][1]
        self.assertIn('serialized', inv)
        self.assertIn('camos', inv)
        self.assertIn('settings', inv)
        self.assertNotIn('shells', inv)
        self.assertEqual(inv['settings'][1] & SINGLE_CAMO_MODE, SINGLE_CAMO_MODE)
        self.assertEqual(inv['camos'][1], [paint, paint, paint, attachment, paint, 0])
        self.assertTrue(deltas)
        # Full wire encoding must succeed without dropping camos/settings from the first message.
        wire = account_sync_response(1, snap)
        self.assertTrue(wire)

    def test_battle_results_include_camouflage_and_attachment(self):
        paint = (60 << 8) | 0xf8
        attachment = (12 << 8) | 0xf8
        accounts = [
            dict(id=1, nickname='Painted', camouflage=paint, custom_set=attachment),
            dict(id=2, nickname='Enemy', camouflage=paint + 256),
        ]
        arena = Arena(accounts, b'\x01\x01' + bytes(13), SimpleNamespace(height=lambda x, z: 0.), now=1., solo=False)
        self.addCleanup(arena.close)
        arena.started = 1.
        arena.finished_at = 61.
        arena.winner = 1
        arena.finish_reason = 'annihilation'
        report = results.snapshot(arena, 1)
        own = next(v for v in report['vehicles'] if v['account_id'] == 1)
        enemy = next(v for v in report['vehicles'] if v['account_id'] == 2)
        self.assertEqual(own['camouflage'], paint)
        self.assertEqual(own['custom_set'], attachment)
        self.assertEqual(enemy['camouflage'], paint + 256)
        self.assertEqual(enemy['custom_set'], 0)
        blob = results.protobuf(report)
        self.assertIn(pb_int(106, paint), blob)
        self.assertIn(pb_int(116, attachment), blob)
        self.assertIn(pb_int(106, paint + 256), blob)
