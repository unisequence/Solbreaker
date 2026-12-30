"""Targeted regression tests for Big Boss aura respawn (SB-07) and ammo-rack/fire respawn cleanup (SB-08)."""
from types import SimpleNamespace
from unittest import TestCase

from solbreaker import battle, big_boss
from solbreaker.arena import Arena
from solbreaker.collision import Pose
from solbreaker.fire import FirePolicy
from solbreaker.modules import AmmoRackSpec
from solbreaker.training_config import RoomBattleSettings


class BigBossAndRespawnVfxTests(TestCase):
    def _mock_world(self, vehicles, *, fire_policy=None, ammo_rack_spec=None):
        definition = SimpleNamespace(
            aiming=None,
            weapon=SimpleNamespace(clip=1, shells=(), ammo=60, ammunition=(), reload=6.,
                                   interval=1., reload_time=1., pump_times=(), burst=1),
            optional_devices=(),
            track_spec=None,
            gun_spec=None,
            module_protection=None,
            movable_armor_states=(),
        )
        return SimpleNamespace(
            supports_flight=False,
            training_placement=lambda entity, x, z, yaw: Pose((x, 0., z), yaw),
            relocate_training_body=lambda entity, pose: None,
            set_turret=lambda yaw, entity: None,
            _dynamic_rotation=lambda entity: None,
            advance_close=lambda: True,
            move=lambda entity, pose, speed, dt, **kw: (pose, False),
            assets_for=lambda entity: SimpleNamespace(
                armor=SimpleNamespace(health=1350),
                definition=vehicles[entity].definition or definition,
                fire_policy=fire_policy,
                fire_min_damage=1.0 if fire_policy is not None else None,
                ammo_rack_spec=ammo_rack_spec,
            ),
        )

    def test_boss_aura_is_cleared_on_respawn_and_explicitly_reapplied_after_settle(self):
        accounts = [dict(id=i, nickname=f'P{i}', team=i) for i in (1, 2)]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.), now=1.,
                      solo=False, room_mode=big_boss.MODE, result_id='a' * 32)
        self.addCleanup(arena.close)
        for account in arena.players:
            arena.ready(account, 1.)
        boss_id = next(iter(arena.big_boss.bosses))
        boss = arena.vehicles[boss_id]
        enemy = next(v for v in arena.vehicles.values() if v.team != boss.team)
        arena.world = self._mock_world(arena.vehicles)
        arena.drain_events()

        # Kill the boss (simulating ammo-rack death).
        arena._damage_health(boss, boss.health, enemy.entity_id, 5., shell_hit=False, ammo_bay_exploded=True)
        death_events = arena.drain_events()
        self.assertIn(boss_id, arena.respawn_at)
        self.assertIn(
            battle.state_modifiers_message(boss_id, ()),
            battle.event_messages(arena, arena.players[1], death_events),
        )

        # Advance past respawn delay (3 s).
        respawn_time = arena.respawn_at[boss_id]
        arena._advance_respawns(respawn_time)
        respawn_events = arena.drain_events()
        self.assertIn(boss_id, arena.boss_aura_at)
        self.assertGreaterEqual(arena.boss_aura_at[boss_id], respawn_time + 1.0)
        revived = arena.vehicles[boss_id]
        for player in arena.players.values():
            wire = battle.event_messages(arena, player, respawn_events)
            self.assertIn(battle.health_changed(boss_id, revived.health, 0, reason=9), wire)
            self.assertIn(battle.state_modifiers_message(boss_id, ()), wire)
            self.assertNotIn(battle.state_modifiers_message(boss_id, (big_boss.BOSS_AURA_MODIFIER,)), wire)

        # Before settle window expires, aura is not yet published.
        arena.world = None
        arena._fixed_step(respawn_time + 0.5)
        self.assertIn(boss_id, arena.boss_aura_at)

        # After settle window expires, aura is explicitly cleared then re-applied so DAVA restarts extra 23.
        arena.drain_events()
        arena._fixed_step(respawn_time + 1.05)
        self.assertNotIn(boss_id, arena.boss_aura_at)
        aura_events = arena.drain_events()
        reapply = (battle.state_modifiers_message(boss_id, ())
                   + battle.state_modifiers_message(boss_id, (big_boss.BOSS_AURA_MODIFIER,)))
        for player in arena.players.values():
            self.assertIn(reapply, battle.event_messages(arena, player, aura_events))

    def test_ammo_rack_and_fire_respawn_sends_respawn_reason_and_clears_effects(self):
        accounts = [dict(id=1, nickname='Attacker', team=1), dict(id=2, nickname='T29', team=2)]
        arena = Arena(accounts, b'', SimpleNamespace(height=lambda x, z: 0.), now=1.,
                      solo=False, room_mode='encounter',
                      room_settings=RoomBattleSettings(unlimited_lives=True))
        self.addCleanup(arena.close)
        for account in arena.players:
            arena.ready(account, 1.)
        attacker, t29 = arena.vehicle_for(1), arena.vehicle_for(2)
        policy = FirePolicy(initial_hp_damage_per_second=10., initial_module_damage_per_second=20.,
                            duration=8., tick_interval=0.5)
        rack_spec = AmmoRackSpec(max_health=10., critical_health=5., projectile_chance=1., extra_index=32)
        arena.world = self._mock_world(arena.vehicles, fire_policy=policy, ammo_rack_spec=rack_spec)
        arena._configure_ammo_rack(t29, arena.world.assets_for(t29.entity_id))
        arena._configure_fuel_fire(t29, arena.world.assets_for(t29.entity_id))
        arena.drain_events()

        # Start fire and let a fire tick detonate the ammo rack (also tests arena.py:1665 ammo_bay_exploded kwarg).
        arena._queue_ignition(t29, attacker.entity_id, 2., 'engine')
        arena._start_pending_fire(t29)
        arena._advance_fire(t29, 3.5)
        self.assertFalse(t29.alive)
        self.assertIn(t29.entity_id, arena.respawn_at)
        death_events = arena.drain_events()
        self.assertTrue(any(e.kind == 'ammo_bay_exploded' for e in death_events))

        # Respawn must emit reason=9 (RESPAWN), empty state_modifiers, and empty clientEffects for all viewers.
        respawn_time = arena.respawn_at[t29.entity_id]
        arena._advance_respawns(respawn_time)
        respawn_events = arena.drain_events()
        revived = arena.vehicles[t29.entity_id]
        self.assertTrue(revived.alive)
        self.assertFalse(arena._fire_active(revived))
        for player in arena.players.values():
            wire = battle.event_messages(arena, player, respawn_events)
            self.assertIn(battle.health_changed(t29.entity_id, revived.health, 0, reason=9), wire)
            self.assertIn(battle.state_modifiers_message(t29.entity_id, ()), wire)
            self.assertIn(battle.vehicle_client_effects_message(arena, t29.entity_id, ()), wire)
