import struct
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from solbreaker import battle, big_boss, client_sandbox, mad_games, uprising
from solbreaker.arena import Arena
from solbreaker.arena_owner_game import GameArenaHandler
from solbreaker.arena_time_stop import BattleTimeStop
from solbreaker.armor import ShotResult
from solbreaker.ballistics import Impact
from solbreaker.consumables import ACTIVE, COOLDOWN, GRAVITY_JUMP_SPEC, ConsumableState
from solbreaker.entities import BattleEvent
from solbreaker.sense_leakage.abilities import TIME_STOP
from solbreaker.sense_leakage.match import CAPACITY, MODE
from solbreaker.sense_leakage.hellgames import branch_impact
from solbreaker.time_stop import Entity, TimelineSimulation
from solbreaker.training_config import PROVING_GROUND_KEY, RoomBattleSettings


class SenseEffectTests(TestCase):
    def setUp(self):
        self.arena = arena = Arena(
            [dict(id=1, nickname='One', team=1), dict(id=2, nickname='Two', team=2)],
            b'', SimpleNamespace(height=lambda x,z: 0.), now=1., solo=False, room_mode=MODE,
            map_spec=SimpleNamespace(key=PROVING_GROUND_KEY, map_id=107),
            room_settings=RoomBattleSettings(), result_id='1234567890abcdef'*2)
        self.addCleanup(arena.close)
        for aid in arena.players:
            arena.ready(aid, 1.)
        self.owner, self.peer = (arena.vehicle_for(aid) for aid in (1, 2))

    def test_virtual_ffa_initializes_arcade_fx_without_boss_gameplay(self):
        result = battle.initial_messages(self.arena, self.arena.players[1])
        mode = battle.pb_blob(5, b'virtual') + battle.pb_blob(8, b'arcade')
        self.assertIn(battle.arena_update(18, battle.pb_blob(17, mode)), result)
        self.assertNotIn(b'bossmode', result)

    def test_owner_backend_keeps_cloaked_vehicle_motion_private(self):
        arena = self.arena
        arena.team_spotting = arena.sense_spotting = False
        self.owner.mad_cloaked = True
        frame = SimpleNamespace(tick=1, samples={
            tank.entity_id: SimpleNamespace(pose=tank.pose, gun_packed=tank.gun.packed(),
                                             gun_yaw=tank.gun.yaw, engine_mode=(0, 0), marker=None)
            for tank in (self.owner, self.peer)
        })
        own, opponent = GameArenaHandler(arena, None)._motions((1, 2), frame)
        pose = self.owner.pose
        snapshot = battle.vehicle_snapshot(self.owner.entity_id, pose.position, pose.yaw, pose.pitch, pose.roll)
        self.assertIn(snapshot, own.body)
        self.assertNotIn(snapshot, opponent.body)
        pose = self.peer.pose
        snapshot = battle.vehicle_snapshot(self.peer.entity_id, pose.position, pose.yaw, pose.pitch, pose.roll)
        self.assertIn(snapshot, own.body)
        self.assertIn(snapshot, opponent.body)

    def test_play_dead_owner_keeps_real_health_and_receives_both_native_edges(self):
        arena, vehicle = self.arena, self.owner
        own, enemy = arena.players[1], arena.players[2]
        slot = ConsumableState(uprising.PLAY_DEAD)
        vehicle.consumables = (None, None, None, slot)
        original_health = vehicle.health
        arena.drain_events()
        self.assertTrue(arena.sense_abilities.activate(arena, vehicle, 0, 1.))
        events = arena.drain_events()
        begin = battle.sense_timed_ability_fx_message(vehicle.entity_id, slot.spec.compact_id, True)
        end = battle.sense_timed_ability_fx_message(vehicle.entity_id, slot.spec.compact_id, False)
        fake_hp = battle.vehicle_property(vehicle.entity_id, 3, b'\0\0')
        self.assertIn(begin, battle.event_messages(arena, own, events))
        self.assertIn(begin, battle.reconnect_message_parts(arena, own))
        self.assertNotIn(fake_hp, battle.event_messages(arena, own, events))
        self.assertIn(fake_hp, battle.event_messages(arena, enemy, events))
        self.assertTrue(arena._end_uprising_play_dead(vehicle, 2.))
        events = arena.drain_events()
        self.assertIn(end, battle.event_messages(arena, own, events))
        self.assertNotIn(end, battle.event_messages(arena, enemy, events))
        self.assertEqual(vehicle.health, original_health)

    def test_respawn_requests_aim_resume_for_the_owner_only(self):
        arena = self.arena
        token = arena.unique_id & 0xffffffff or 1
        resume = b'TFS1SBOX' + struct.pack('<IBI', token, 1, 0x800)
        spawn = BattleEvent('ready', self.owner.entity_id)
        respawn = BattleEvent('ready', self.owner.entity_id, data={'respawn': True})
        self.assertNotIn(resume, battle.event_messages(arena, arena.players[1], (spawn,)))
        self.assertIn(resume, battle.event_messages(arena, arena.players[1], (respawn,)))
        self.assertNotIn(resume, battle.event_messages(arena, arena.players[2], (respawn,)))

    def test_assigned_mad_ability_emits_genuine_public_indicator_without_synthetic_ids(self):
        arena, vehicle = self.arena, self.owner
        fuel, time_stop = map(ConsumableState, (mad_games.HIGH_OCTANE, TIME_STOP))
        vehicle.consumables = (None, None, None, fuel, time_stop)
        arena.drain_events()
        time_stop.activate(1.)
        self.assertTrue(arena.sense_abilities.activate(arena, vehicle, 0, 1.))
        rows = arena.equipment_state(vehicle, 1.)
        self.assertEqual(rows, ((fuel.spec.ident, ACTIVE, 1., fuel.spec.duration),))
        peer = arena.players[2]
        start = battle.active_equipment_message(arena, vehicle, rows)
        self.assertIn(start, battle.event_messages(arena, peer, arena.drain_events()))
        arena._consumables(vehicle, fuel.active_until)
        rows = arena.equipment_state(vehicle, fuel.active_until)
        self.assertEqual(rows[0][1], COOLDOWN)
        self.assertIn(battle.active_equipment_message(arena, vehicle, rows),
                      battle.event_messages(arena, peer, arena.drain_events()))

    def test_traps_and_personal_marks_share_one_complete_property(self):
        arena, owner, other = self.arena, self.owner, self.peer
        owner.mad_revenge[(other.entity_id, other.generation)] = 100.
        trap = big_boss.GravityTrap(other.entity_id, owner.entity_id, owner.team,
                                    (1., 0., 2.), 4, 51.)
        arena.boss_effects.traps.append(trap)
        marked = battle._revenge_target_effect(other.entity_id, other.entity_id - arena.entity_base - 199)
        visible_trap = battle._gravity_trap_effect(trap._replace(ident=CAPACITY + trap.ident))
        complete = battle._avatar_effects_message((visible_trap, marked))
        trap_only = battle._avatar_effects_message((visible_trap,))
        for events in ((BattleEvent('gravitrap'),), (BattleEvent('mad_revenge_targets', owner.entity_id),),
                       (BattleEvent('gravitrap'), BattleEvent('mad_revenge_targets', owner.entity_id))):
            self.assertEqual(battle.event_messages(arena, arena.players[1], events), complete)
        self.assertEqual(battle.event_messages(arena, arena.players[2], (BattleEvent('gravitrap'),)), trap_only)
        self.assertIn(complete, battle.reconnect_message_parts(arena, arena.players[1]))
        arena.boss_effects.traps.clear()
        self.assertEqual(battle.event_messages(arena, arena.players[1], (BattleEvent('gravitrap_expired'),)),
                         battle._avatar_effects_message((marked,)))

    def test_reconnect_restores_active_reflector_and_cloak_on_visible_models(self):
        arena, vehicle = self.arena, self.owner
        reflector, cloak = map(ConsumableState, (mad_games.REFLECTOR, mad_games.CHAMELEON))
        vehicle.consumables = (None, None, None, reflector, cloak)
        now = arena.simulation_time
        reflector.activate(now)
        effect = battle.provision_effect_message(vehicle.entity_id, reflector.spec.compact_id)
        self.assertIn(effect, battle.reconnect_message_parts(arena, arena.players[2]))
        cloak.activate(now)
        arena.sense_hell.update_cloak(arena, vehicle, now)
        shimmer = battle.provision_effect_message(vehicle.entity_id, cloak.spec.compact_id, argument=1)
        owner = battle.reconnect_message_parts(arena, arena.players[1])
        self.assertIn(effect, owner)
        self.assertIn(shimmer, owner)
        hidden = battle.reconnect_message_parts(arena, arena.players[2])
        self.assertNotIn(effect, hidden)
        self.assertNotIn(shimmer, hidden)

    def test_private_jump_particles_play_once_for_the_jumper(self):
        arena, vehicle = self.arena, self.owner
        jump = ConsumableState(GRAVITY_JUMP_SPEC)
        jump.activate(arena.simulation_time)
        vehicle.consumables = (None, None, None, jump)
        timeline = SimpleNamespace(arena=arena, entity=vehicle.entity_id,
                                   snapshot=SimpleNamespace(consumables=(jump,)), _timed_fx=set())
        fx = battle.provision_effect_message(vehicle.entity_id, jump.spec.compact_id)
        arena.drain_events()
        previous = None
        for uses, remaining, play in ((1, 1, False), (2, 5, True), (2, 4, False)):
            frame = SimpleNamespace(ability_views=((jump.spec.compact_id, COOLDOWN, remaining, 5, uses),),
                                    abilities_used=0, traps=(), owner_shield_until=0.,
                                    seconds=1., heal_wave=None)
            BattleTimeStop._present_abilities(timeline, frame, previous)
            events = arena.drain_events()
            self.assertEqual(battle.event_messages(arena, arena.players[1], events).count(fx), int(play))
            self.assertNotIn(fx, battle.event_messages(arena, arena.players[2], events))
            previous = frame

    def test_play_dead_in_time_stop_sends_one_private_start_and_stop(self):
        arena, vehicle = self.arena, self.owner
        slot = ConsumableState(uprising.PLAY_DEAD)
        vehicle.consumables = (None, None, None, slot)
        timeline = SimpleNamespace(arena=arena, entity=vehicle.entity_id, _timed_fx=frozenset(),
                                   snapshot=SimpleNamespace(consumables=(slot,)))
        ident = slot.spec.compact_id
        start = battle.sense_timed_ability_fx_message(vehicle.entity_id, ident, True)
        stop = battle.sense_timed_ability_fx_message(vehicle.entity_id, ident, False)
        previous = None
        arena.drain_events()
        for state, remaining, expected in ((ACTIVE, 15, start), (ACTIVE, 14, None), (COOLDOWN, 20, stop)):
            frame = SimpleNamespace(ability_views=((ident, state, remaining, 35, 1),),
                                    abilities_used=0, traps=(), owner_shield_until=0.,
                                    seconds=1., heal_wave=None)
            BattleTimeStop._present_abilities(timeline, frame, previous)
            events = arena.drain_events()
            own = battle.event_messages(arena, arena.players[1], events)
            peer = battle.event_messages(arena, arena.players[2], events)
            self.assertEqual((own.count(start), own.count(stop)), (int(expected == start), int(expected == stop)))
            self.assertNotIn(start, peer)
            self.assertNotIn(stop, peer)
            previous = frame

    def test_timed_equipment_fx_emits_native_start_and_stop_to_both_views(self):
        arena, vehicle = self.arena, self.owner
        for spec, start in ((mad_games.HIGH_OCTANE, 2), (mad_games.ACCELERATOR, 2), (uprising.BERSERK, 0)):
            with self.subTest(spec=spec.tag):
                slot = ConsumableState(spec)
                vehicle.consumables = (None, None, None, slot)
                now = vehicle.consumable_clock
                arena.drain_events()
                self.assertTrue(arena._activate_consumable(vehicle, slot, now))
                began = arena.drain_events()
                arena._consumables(vehicle, slot.active_until)
                ended = arena.drain_events()
                for player in arena.players.values():
                    self.assertIn(battle.provision_effect_message(vehicle.entity_id, spec.compact_id, argument=start),
                                  battle.event_messages(arena, player, began))
                    self.assertIn(battle.provision_effect_message(vehicle.entity_id, spec.compact_id, argument=start + 1),
                                  battle.event_messages(arena, player, ended))

    def test_rewind_fx_is_a_pulse_and_preserves_other_vehicle_modifiers(self):
        arena, vehicle = self.arena, self.owner
        modifier = big_boss.HEAL_AURA_MODIFIERS[4]
        start = battle.state_modifiers_message(vehicle.entity_id, (modifier, uprising.REWIND_FX_MODIFIER))
        stop = battle.state_modifiers_message(vehicle.entity_id, (modifier,))
        events = (BattleEvent('uprising_rewind_fx', vehicle.entity_id, data={'modifiers': (modifier,)}),)
        for player in arena.players.values():
            self.assertEqual(battle.event_messages(arena, player, events), start + stop)
        events = (BattleEvent('time_stop_rewind_fx', vehicle.entity_id, data={'modifiers': (modifier,)}),)
        self.assertEqual(battle.event_messages(arena, arena.players[1], events), start + stop)
        self.assertEqual(battle.event_messages(arena, arena.players[2], events), b'')

    def test_discharge_ignition_uses_native_start_in_battle_and_in_branch(self):
        arena, vehicle = self.arena, self.owner
        slot = ConsumableState(mad_games.DISCHARGE)
        vehicle.consumables = (None, None, None, slot)
        now = arena.simulation_time
        arena.drain_events()
        self.assertTrue(arena._activate_consumable(vehicle, slot, now))
        fx = battle.provision_effect_message(vehicle.entity_id, slot.spec.compact_id, argument=2)
        events = arena.drain_events()
        for player in arena.players.values():
            self.assertIn(fx, battle.event_messages(arena, player, events))

        timeline = SimpleNamespace(arena=arena, entity=vehicle.entity_id, _timed_fx=frozenset(),
                                   sense_one_shot_fx=set(), snapshot=SimpleNamespace(consumables=(slot,)))
        frame = SimpleNamespace(ability_views=((slot.spec.compact_id, ACTIVE, 10, 10, slot.uses + 1),),
                                abilities_used=0, traps=(), owner_shield_until=0., seconds=1., heal_wave=None)
        BattleTimeStop._present_abilities(timeline, frame, None)
        events = arena.drain_events()
        self.assertEqual(battle.event_messages(arena, arena.players[1], events).count(fx), 1)
        self.assertNotIn(fx, battle.event_messages(arena, arena.players[2], events))
        self.assertIn(slot.spec.compact_id, timeline.sense_one_shot_fx)

    def test_branch_inferno_and_lightning_show_first_to_owner_and_then_to_observers(self):
        arena = self.arena
        shots = TimelineSimulation.__new__(TimelineSimulation)
        shots.entity = self.owner.entity_id
        shots.steps = round(3. / shots.STEP)
        shots.pending_shot_visuals, shots.merge_visuals = [], []
        shots.play_dead_shots = set()
        shots.health = {shots.entity: 100}
        shots.level = SimpleNamespace(cooldown_multiplier=1.)
        shots._damage = lambda *args: None
        shots.consumables = {ident: ConsumableState(arena.sense_abilities.by_id[ident].spec)
                             for ident in (193, 195)}
        shots.tanks = {
            eid: SimpleNamespace(identity=Entity(eid, 1), team=team, alive=True, attached=True,
                                 sandbox_god_mode=False, body=SimpleNamespace(
                                     pose=SimpleNamespace(position=(x, 0., 0.))))
            for eid, team, x in ((shots.entity, 1, 0.), (self.peer.entity_id, 2, 20.), (202, 3, 25.))
        }
        impact = Impact(3., 1, ShotResult('penetrated', None, damage=100), (19., 1., 0.),
                        None, (1., 0., 0.), shots.entity, self.peer.entity_id,
                        shell=SimpleNamespace(damage=100), collision=True)
        branch_impact(shots, 1, impact, shots.tanks[self.peer.entity_id])
        first, = shots.take_shot_visuals()
        self.assertEqual(first.kind, 'uprising_inferno_fx')
        self.assertEqual(first.data['point'], impact.point)
        if_merged_early = tuple(v.event for v in shots.return_visuals())
        self.assertTrue(if_merged_early[0].data['skip_owner'])
        self.assertNotIn('skip_owner', if_merged_early[1].data)

        shots.steps += round(uprising.CHAIN_HOP_SECONDS / shots.STEP)
        second, = shots.take_shot_visuals()
        self.assertEqual((second.kind, second.target), ('uprising_lightning_fx', 202))
        self.assertEqual(second.data['start_entity'], self.peer.entity_id)
        self.assertEqual(second.data['end'], (25., 1., 0.))
        with patch.object(BattleTimeStop, '_warm'):
            timeline = BattleTimeStop(arena)
        timeline._emit_shot_visual(second, private=True)
        timeline._emit_shot_visual(second, private=True)
        flashes = [event for event in arena.drain_events()
                   if event.kind == 'time_stop_uprising_lightning_fx']
        self.assertEqual([event.data['arc'] for event in flashes], [0x68000001, 0x68000002])
        lightning = battle.uprising_lightning_effect_message(second.data['start_entity'], flashes[0].data)
        self.assertEqual(struct.unpack_from('<6f', lightning, len(lightning) - 24),
                         (19., 1., 0., 6., 0., 0.))
        inferno = BattleEvent('time_stop_' + first.kind, first.actor, first.target, first.data)
        for private, fx in ((inferno, battle.uprising_inferno_effect_message(impact.point)),
                            (flashes[0], lightning)):
            self.assertEqual(battle.event_messages(arena, arena.players[1], (private,)), fx)
            self.assertEqual(battle.event_messages(arena, arena.players[2], (private,)), b'')
        self.assertTrue(all(visual.event.data['skip_owner'] for visual in shots.return_visuals()))

    def test_native_registry_retains_stock_branches_and_checks_mode_and_catalog(self):
        # Each guard runs in the stock registry with eax = ClientArena. All
        # six rel32 exits are decoded against their actual executable addresses.
        for name, stock, skip, success in (
            ('sense_hell_effects', bytes.fromhex('83b89401000002'), 0x1d64c0b, 0x1d64c11),
            ('sense_lunar_effects', bytes.fromhex('83b89401000003'), 0x1d65c0a, 0x1d65c10),
            ('sense_boss_effects', bytes.fromhex('68d1f8e40a'), 0x1d65ce9, 0x1d65d1d),
        ):
            address = client_sandbox.ENTRIES[name]
            start = address - client_sandbox.VA
            code = client_sandbox.BLOB[start:start+36]
            self.assertEqual(code[:7], bytes.fromhex('83b85801000015'))
            self.assertEqual(code[7:9], bytes.fromhex('750d'))
            self.assertEqual(code[9:18], bytes.fromhex('83b894010000010f84'))
            self.assertEqual(address + 22 + struct.unpack_from('<i', code, 18)[0], success)
            self.assertEqual(code[22:22+len(stock)], stock)
            self.assertEqual(code[22+len(stock)], 0xe9)
            self.assertEqual(address + 27 + len(stock) + struct.unpack_from('<i', code, 23+len(stock))[0], skip)
