import struct
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from solbreaker import battle, big_boss as boss
from solbreaker.arena import Arena
from solbreaker.collision import Pose
from solbreaker.consumables import ConsumableState
from solbreaker.entities import BattleEvent
from solbreaker.sense_leakage.boss import ABILITIES
from solbreaker.sense_leakage.match import MODE
from solbreaker.training_config import PROVING_GROUND_KEY, RoomBattleSettings
from solbreaker.vehicle_data import Shell


class BossLoadoutTests(TestCase):
    def setUp(self):
        accounts = [dict(id=i, nickname=f'Pilot{i}', team=i) for i in (1, 2)]
        self.shell = Shell(1, 76., 200., (100., 80.), 0., 1., 500., 9.81, 500., effect_index=7)
        self.arena = arena = Arena(accounts, b'', SimpleNamespace(height=lambda x,z: 0.),
            map_spec=SimpleNamespace(key=PROVING_GROUND_KEY, map_id=107), shell=self.shell,
            now=1., solo=False, room_mode=MODE, result_id='1234567890abcdef'*2,
            room_settings=RoomBattleSettings())
        self.addCleanup(arena.close)
        for account in arena.players:
            arena.ready(account, now=1.)
        self.owner, self.enemy = (arena.vehicle_for(i) for i in (1, 2))
        for index, tank in enumerate((self.owner, self.enemy)):
            arena.sense_abilities.remove(arena, tank, 1.)
            tank.consumables = (None,) * 3
            tank.pose = Pose((index*10., 0., 0.), 0.)
            tank.max_health, tank.health = 1000, 900

    def assign(self, *specs):
        self.owner.consumables = (None,) * 3 + tuple(ConsumableState(spec) for spec in specs)

    def test_respawn_replaces_the_health_cap_for_owner_and_observer(self):
        tank = self.enemy
        for health in (4000, 1000):
            event = BattleEvent('practice_spawn', tank.entity_id, 0, dict(first=False, repaired=(),
                                                                        max_health=health, health=health))
            for player in self.arena.players.values():
                with self.subTest(health=health, viewer=player.vehicle_id):
                    messages = battle.event_messages(self.arena, player, (event,))
                    cap = battle.vehicle_property(tank.entity_id, 13, struct.pack('<h', health))
                    hp = battle.vehicle_property(tank.entity_id, 3, struct.pack('<h', health))
                    self.assertIn(cap + hp, messages)

    def test_self_aura_hits_foes(self):
        self.assign(boss.ROLE_ACTIVE[boss.REGENERATOR][-1])
        self.arena.world = Mock()
        self.assertTrue(self.arena.sense_abilities.activate(self.arena, self.owner, 0, 1.))
        self.arena._advance_boss_roles(4.)
        self.assertEqual((self.owner.health, self.enemy.health), (920, 880))
        self.assertIsNone(self.arena.big_boss)
        self.assertFalse(self.arena.finished_at)

    def test_supply_is_personal_and_restores_base_rate_on_expiry(self):
        self.assign(boss.ROLE_ACTIVE[boss.SUPPLIER][-1], boss.RANKED_PROVISIONS[boss.CATALYST_BOOST][-1])
        self.arena.world = Mock()
        self.assertTrue(self.arena.sense_abilities.activate(self.arena, self.owner, 0, 1.))
        self.assertEqual(self.arena.boss_effects.supply_bonuses, {self.owner.entity_id: 4})
        base_rate = 1. / boss.CATALYST_RELOAD[4]
        self.assertAlmostEqual(self.owner.reload_speed_factor, base_rate / boss.SUPPLY_RELOAD[4])
        self.arena._advance_boss_roles(14.)
        self.assertAlmostEqual(self.owner.reload_speed_factor, base_rate)
        self.assertFalse(self.arena.boss_effects.supply_bonuses)

    def test_impact_status_and_trap_cleanup_at_death(self):
        self.assign(boss.ROLE_ACTIVE[boss.GRAVITON][-1])
        self.arena.world = Mock()
        self.arena.world.static_segment.return_value = (1, 0., (3., 0., 0.))
        with patch.object(self.arena, '_ability_ray', return_value=((0., 1., 0.), (0., -1., 0.))):
            self.assertTrue(self.arena.sense_abilities.activate(self.arena, self.owner, 0, 1.))
        effects = self.arena.boss_effects
        self.assertIsNone(effects.pull(self.owner.team, self.owner.pose.position, 20000.))
        self.assertIsNotNone(effects.pull(self.enemy.team, self.enemy.pose.position, 20000.))
        self.arena._boss_poison(self.owner, self.enemy, 0, 1.)
        self.arena._advance_boss_roles(3.)
        self.assertEqual(self.enemy.health, 850)
        self.arena._damage_health(self.owner, self.owner.health, self.enemy.entity_id, 3.5, shell_hit=False)
        self.assertFalse(effects.poison)
        self.assertFalse(effects.traps)
        self.assertEqual(self.enemy.kills, 1)
        self.assertEqual(self.arena.respawn_at[self.owner.entity_id], 8.5)

    def test_poison_healing_and_railgun_stack_on_carrier_round(self):
        self.assign(boss.ROLE_ACTIVE[boss.CATALYST][-1], boss.RANKED_PROVISIONS[boss.HEALING_SHOT][-1],
                    boss.MEGASHOT)
        self.owner.consumables[3].activate(1.)
        self.arena._consumables(self.owner, 1.)
        self.assertIn(boss.MEGASHOT_CHARGED_MODIFIER, self.arena.state_modifiers(self.owner))
        self.arena._fire_vehicle(self.owner, 2.)
        projectile = self.arena.projectiles[self.arena.next_shot]
        self.assertTrue(projectile.shell.railgun)
        self.assertEqual((projectile.shell.healing_level, projectile.shell.poison_level, projectile.shell.effect_index),
                         (4, 4, 7))
        self.assertEqual(projectile.trace_effect, boss.MEGASHOT_EFFECT)
        self.arena._consumables(self.owner, 2.)
        self.assertNotIn(boss.MEGASHOT_CHARGED_MODIFIER, self.arena.state_modifiers(self.owner))

    def test_pool_has_only_the_maximum_grade_of_each_boss_ability(self):
        from solbreaker.sense_leakage.abilities import CATALOG

        families = (*boss.ROLE_ACTIVE.values(), *boss.RANKED_PROVISIONS.values())
        expected = {boss.BLAST_WAVE, boss.MEGASHOT, boss.TECH_AMPLIFIER,
                    *(family[-1] for family in families)}
        self.assertEqual({ability.spec for ability in ABILITIES}, expected)
        self.assertEqual(len(ABILITIES), 12)
        self.assertEqual(len({ability.name_key for ability in ABILITIES}), len(expected))
        registered = {ability.spec for ability in CATALOG}
        self.assertTrue(expected <= registered)
        self.assertFalse(registered.intersection(spec for family in families for spec in family[:-1]))
        self.assertTrue(registered.isdisjoint(boss.SHIELD_SPECS))

    def test_private_world_transfers_ranked_supply(self):
        import random
        from tests.test_time_stop import TimeStopTests
        from solbreaker.sense_leakage.hellgames import Effects
        from solbreaker.sense_leakage.abilities import TIME_STOP
        from solbreaker.sense_leakage.match import Match
        from solbreaker.time_stop import merge_frame
        from solbreaker.time_stop_worker import _frame
        fixture = TimeStopTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        arena, owner = fixture.arena, fixture.owner
        arena.sense_match, arena._sense_boss_effects = Match('world'), boss.Effects()
        arena.sense_hell = Effects(arena.vehicles, random.Random(1))
        supply = boss.ROLE_ACTIVE[boss.SUPPLIER][4]
        owner.consumables = (None,) * 3 + tuple(ConsumableState(s) for s in (TIME_STOP, supply))
        branch = fixture.fork()
        self.assertTrue(branch.fire(3, fixture.shell, cooldown=6.))
        self.assertTrue(branch.activate(1, supply.ident))
        branch.tick(30. + branch.STEP)
        self.assertAlmostEqual(branch.supply_rate, boss.SUPPLY_RELOAD[4])
        self.assertFalse(arena.boss_effects.supply_bonuses)
        self.assertFalse(arena.boss_effects.shields)
        branch.finish()
        frame = _frame(branch)
        self.assertIsNotNone(merge_frame(arena, branch.snapshot, frame))
        now = arena.simulation_time
        self.assertAlmostEqual(owner.reload_at - now, frame.reload_remaining)
        self.assertAlmostEqual(owner.reload_total, frame.reload_total)
        aura = arena.boss_effects.supply_auras[owner.entity_id]
        self.assertEqual(aura.level, 4)
        self.assertAlmostEqual(aura.ends - now, boss.SUPPLY_DURATION - frame.seconds)


if __name__ == '__main__':
    import unittest
    unittest.main()
